"""AgentRunner : moteur d'exécution (harness) maison de Prism.

Ce fichier est le cœur pédagogique du projet : toute exécution d'agent suit
la même boucle explicite, inspectable et bornée :
1. Vérification du verrou de confidentialité (`spec.local_only`).
2. Construction dynamique du system prompt (date/heure courante + contexte).
3. Boucle `Think -> Tool Call -> Observation -> Answer` bornée par `max_steps`.
4. Émission d'événements SSE typés à chaque micro-étape pour le streaming UI
   et l'Agent Inspector.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import re
import time
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import datetime, timezone
from typing import Any

from app.core.events import (
    AgentEvent,
    AgentRunTrace,
    DiagramEvent,
    DoneEvent,
    ErrorEvent,
    Message,
    RunStartEvent,
    TextDeltaEvent,
    ThinkingDeltaEvent,
    ToolCall,
    ToolCallEvent,
    ToolResultEvent,
    ToolTrace,
    UsageStats,
    utc_now_iso,
)
from app.core.providers import LLMProvider, ProviderError
from app.core.specs import AgentSpec
from app.core.tools_registry import ToolExecutionResult, ToolRegistry

TraceCallback = Callable[[AgentRunTrace], Any]
ClockFn = Callable[[], datetime]
TRANSIENT_STEP_MARKERS: tuple[str, ...] = (
    "503",
    "unavailable",
    "overloaded",
    "high demand",
    "429",
    "rate_limit_exceeded",
    "rate limit",
    "resource_exhausted",
)
RETRY_AFTER_RE = re.compile(
    r"try again in\s+(\d+(?:\.\d+)?)\s*s|retry\s+(?:in|after)\s+(\d+(?:\.\d+)?)\s*s",
    re.IGNORECASE,
)
MAX_INLINE_RETRY_SECONDS = 25.0


def _is_transient_step_error(exc: ProviderError) -> bool:
    low = str(exc).lower()
    return any(m in low for m in TRANSIENT_STEP_MARKERS)


def _extract_step_retry_delay(exc: ProviderError, default_delay: float) -> float | None:
    """Calcule le délai d'attente pour un 429/503 ; retourne None si le délai dépasse 25s."""
    match = RETRY_AFTER_RE.search(str(exc))
    if match:
        raw_val = match.group(1) or match.group(2)
        seconds = float(raw_val) + 0.8
        if seconds > MAX_INLINE_RETRY_SECONDS:
            return None
        return min(MAX_INLINE_RETRY_SECONDS, max(1.0, seconds))
    return default_delay


class AgentRunner:
    """Harness générique exécutant n'importe quelle `AgentSpec` sur un `LLMProvider`."""

    def __init__(
        self,
        registry: ToolRegistry,
        *,
        on_trace: TraceCallback | None = None,
        clock: ClockFn | None = None,
        transient_retry_delays: tuple[float, ...] = (2.0, 5.0),
    ) -> None:
        self.registry = registry
        self.on_trace = on_trace
        self._clock = clock or (lambda: datetime.now().astimezone())
        self._transient_retry_delays = transient_retry_delays

    def build_system_prompt(
        self,
        spec: AgentSpec,
        extra_context: str | None = None,
    ) -> str:
        """Assemble le system prompt dynamique avec la date réelle et le contexte agent."""
        now = self._clock()
        current_date = now.strftime("%Y-%m-%d %H:%M %Z (%A)").strip()

        sections = [
            f"CURRENT_DATE: {current_date}",
            f"AGENT_ID: {spec.id} ({spec.display_name})",
            spec.system_prompt.strip(),
        ]
        if extra_context and extra_context.strip():
            sections.append(f"CONTEXTE INJECTÉ:\n{extra_context.strip()}")

        return "\n\n".join(sections)

    async def run(
        self,
        spec: AgentSpec,
        provider: LLMProvider,
        user_message: str,
        *,
        history: list[Message] | None = None,
        extra_context: str | None = None,
    ) -> AsyncIterator[AgentEvent]:
        """Exécute la boucle agentique et streame chaque événement SSE."""
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        started_at = utc_now_iso()
        started_perf = time.perf_counter()
        total_usage = UsageStats()
        tool_traces: list[ToolTrace] = []

        # 1. Garde-fou confidentialité strict (bloquant avant tout appel réseau)
        if spec.local_only and not provider.is_local:
            msg = (
                f"Sécurité confidentialité : l'agent '{spec.id}' est strictement verrouillé "
                f"sur un provider local (Ollama), mais '{provider.provider_name}' est un "
                "provider cloud."
            )
            yield ErrorEvent(code="LOCAL_ONLY_VIOLATION", message=msg)
            yield DoneEvent(
                run_id=run_id,
                agent_id=spec.id,
                final_text="",
                steps=0,
                duration_ms=_elapsed_ms(started_perf),
                usage=total_usage,
                stopped_reason="error",
            )
            return

        yield RunStartEvent(
            run_id=run_id,
            agent_id=spec.id,
            provider=provider.provider_name,
            model=provider.model,
            is_local=provider.is_local,
            timestamp=started_at,
        )

        # 2. Construction des messages initiaux + filtrage strict des outils exposés
        messages: list[Message] = [
            Message(role="system", content=self.build_system_prompt(spec, extra_context)),
        ]
        if history:
            messages.extend(m for m in history if m.role != "system")
        messages.append(Message(role="user", content=user_message))

        allowed_set = set(spec.allowed_tools)
        tool_schemas = self.registry.get_schemas(spec.allowed_tools)

        # 3. Boucle bornée : LLM -> (optionnel) Tool Calls -> Observations -> LLM
        last_text = ""
        steps_executed = 0
        seen_tool_calls: set[str] = set()

        for step in range(1, spec.max_steps + 1):
            steps_executed = step
            step_text_parts: list[str] = []
            step_tool_calls: list[ToolCall] = []

            # Sur la dernière étape d'un run multi-étapes, on retire les outils pour
            # forcer une synthèse finale propre au lieu d'échouer en MAX_STEPS_REACHED.
            is_final_synthesis_step = step == spec.max_steps and spec.max_steps > 1
            step_tools = None if is_final_synthesis_step else (tool_schemas or None)
            if is_final_synthesis_step and len(messages) > 2:
                messages.append(
                    Message(
                        role="user",
                        content=(
                            "[Système] Dernière étape atteinte : n'appelle plus aucun outil "
                            "et rédige maintenant ta réponse finale complète à partir des "
                            "éléments déjà collectés."
                        ),
                    )
                )

            retry_index = 0
            while True:
                step_text_parts = []
                step_tool_calls = []
                emitted_output = False
                try:
                    async for chunk in provider.stream_chat(
                        messages=messages,
                        tools=step_tools,
                        thinking_mode=spec.thinking_mode,
                        temperature=spec.temperature,
                    ):
                        if chunk.kind == "thinking" and chunk.delta:
                            emitted_output = True
                            yield ThinkingDeltaEvent(step=step, delta=chunk.delta)
                        elif chunk.kind == "text" and chunk.delta:
                            emitted_output = True
                            step_text_parts.append(chunk.delta)
                            yield TextDeltaEvent(step=step, delta=chunk.delta)
                        elif chunk.kind == "tool_call" and chunk.tool_call is not None:
                            emitted_output = True
                            step_tool_calls.append(chunk.tool_call)
                        elif chunk.kind == "usage" and chunk.usage is not None:
                            total_usage.add(chunk.usage)
                    break
                except ProviderError as exc:
                    if (
                        not emitted_output
                        and _is_transient_step_error(exc)
                        and retry_index < len(self._transient_retry_delays)
                    ):
                        default_delay = self._transient_retry_delays[retry_index]
                        delay = (
                            default_delay
                            if default_delay <= 0.1
                            else _extract_step_retry_delay(exc, default_delay)
                        )
                        if delay is not None:
                            retry_index += 1
                            yield ThinkingDeltaEvent(
                                step=step,
                                delta=(
                                    f"\n[Limite temporaire API — reprise automatique dans "
                                    f"{delay:.1f}s…]\n"
                                ),
                            )
                            await asyncio.sleep(delay)
                            continue

                    duration_ms = _elapsed_ms(started_perf)
                    await self._emit_trace(
                        AgentRunTrace(
                            run_id=run_id,
                            agent_id=spec.id,
                            provider=provider.provider_name,
                            model=provider.model,
                            is_local=provider.is_local,
                            started_at=started_at,
                            duration_ms=duration_ms,
                            steps=steps_executed,
                            final_text="".join(step_text_parts),
                            stopped_reason="error",
                            usage=total_usage,
                            tool_traces=tool_traces,
                        )
                    )
                    yield ErrorEvent(code="PROVIDER_ERROR", message=str(exc))
                    yield DoneEvent(
                        run_id=run_id,
                        agent_id=spec.id,
                        final_text="".join(step_text_parts),
                        steps=steps_executed,
                        duration_ms=duration_ms,
                        usage=total_usage,
                        stopped_reason="error",
                    )
                    return

            step_text = "".join(step_text_parts)
            last_text = step_text

            # Cas A : aucun appel d'outil -> réponse finale atteinte
            if not step_tool_calls:
                duration_ms = _elapsed_ms(started_perf)
                await self._emit_trace(
                    AgentRunTrace(
                        run_id=run_id,
                        agent_id=spec.id,
                        provider=provider.provider_name,
                        model=provider.model,
                        is_local=provider.is_local,
                        started_at=started_at,
                        duration_ms=duration_ms,
                        steps=steps_executed,
                        final_text=step_text,
                        stopped_reason="completed",
                        usage=total_usage,
                        tool_traces=tool_traces,
                    )
                )
                yield DoneEvent(
                    run_id=run_id,
                    agent_id=spec.id,
                    final_text=step_text,
                    steps=steps_executed,
                    duration_ms=duration_ms,
                    usage=total_usage,
                    stopped_reason="completed",
                )
                return

            # Cas B : le LLM demande un ou plusieurs outils -> exécution + observation
            messages.append(
                Message(role="assistant", content=step_text, tool_calls=step_tool_calls)
            )

            for call in step_tool_calls:
                yield ToolCallEvent(
                    step=step,
                    call_id=call.id,
                    tool_name=call.name,
                    arguments=call.arguments,
                )

                call_signature = json.dumps(
                    {"name": call.name, "arguments": call.arguments},
                    sort_keys=True,
                    ensure_ascii=False,
                )

                if call.name not in allowed_set:
                    result = ToolExecutionResult(
                        ok=False,
                        error=(
                            f"Accès refusé : l'outil '{call.name}' n'est pas autorisé pour "
                            f"l'agent '{spec.id}'."
                        ),
                        duration_ms=0,
                    )
                elif call_signature in seen_tool_calls:
                    result = ToolExecutionResult(
                        ok=True,
                        output={
                            "already_called": True,
                            "hint": (
                                f"Tu as déjà appelé `{call.name}` avec ces mêmes arguments "
                                "dans cette session. Ne répète pas cet appel : utilise les "
                                "résultats déjà présents dans ton contexte pour répondre."
                            ),
                        },
                        duration_ms=0,
                    )
                else:
                    result = await self.registry.execute(call.name, call.arguments)
                    if result.ok:
                        seen_tool_calls.add(call_signature)

                preview = result.preview()
                tool_traces.append(
                    ToolTrace(
                        step=step,
                        call_id=call.id,
                        tool_name=call.name,
                        arguments=call.arguments,
                        ok=result.ok,
                        duration_ms=result.duration_ms,
                        preview=preview,
                        error=result.error,
                    )
                )
                yield ToolResultEvent(
                    step=step,
                    call_id=call.id,
                    tool_name=call.name,
                    ok=result.ok,
                    duration_ms=result.duration_ms,
                    preview=preview,
                    error=result.error,
                )

                observation_text = result.to_observation_text()
                if (
                    result.ok
                    and isinstance(result.output, dict)
                    and result.output.get("__prism_diagram__")
                    and isinstance(result.output.get("diagram"), dict)
                ):
                    yield DiagramEvent(
                        step=step,
                        call_id=call.id,
                        diagram=result.output["diagram"],
                    )
                    llm_obs = result.output.get("llm_observation")
                    if llm_obs is not None:
                        observation_text = json.dumps(llm_obs, ensure_ascii=False)

                messages.append(
                    Message(
                        role="tool",
                        content=observation_text,
                        tool_call_id=call.id,
                        tool_name=call.name,
                    )
                )

        # 4. Budget d'itérations atteint sans réponse finale
        duration_ms = _elapsed_ms(started_perf)
        await self._emit_trace(
            AgentRunTrace(
                run_id=run_id,
                agent_id=spec.id,
                provider=provider.provider_name,
                model=provider.model,
                is_local=provider.is_local,
                started_at=started_at,
                duration_ms=duration_ms,
                steps=steps_executed,
                final_text=last_text,
                stopped_reason="max_steps",
                usage=total_usage,
                tool_traces=tool_traces,
            )
        )
        yield ErrorEvent(
            code="MAX_STEPS_REACHED",
            message=(
                f"L'agent '{spec.id}' a atteint la limite de {spec.max_steps} étapes "
                "sans conclure."
            ),
        )
        yield DoneEvent(
            run_id=run_id,
            agent_id=spec.id,
            final_text=last_text,
            steps=steps_executed,
            duration_ms=duration_ms,
            usage=total_usage,
            stopped_reason="max_steps",
        )

    async def run_and_collect(
        self,
        spec: AgentSpec,
        provider: LLMProvider,
        user_message: str,
        *,
        history: list[Message] | None = None,
        extra_context: str | None = None,
    ) -> tuple[DoneEvent, list[AgentEvent]]:
        """Exécute un run jusqu'au bout et retourne (DoneEvent, tous les événements).

        Pratique pour les agents en tâche de fond (ex: Cartographe) et les tests.
        """
        events: list[AgentEvent] = []
        done_event: DoneEvent | None = None
        async for event in self.run(
            spec,
            provider,
            user_message,
            history=history,
            extra_context=extra_context,
        ):
            events.append(event)
            if isinstance(event, DoneEvent):
                done_event = event
        assert done_event is not None, "AgentRunner.run doit toujours terminer par un DoneEvent."
        return done_event, events

    async def _emit_trace(self, trace: AgentRunTrace) -> None:
        if self.on_trace is None:
            return
        res = self.on_trace(trace)
        if inspect.isawaitable(res):
            await res


def _elapsed_ms(started_perf: float) -> int:
    return max(0, int((time.perf_counter() - started_perf) * 1000))
