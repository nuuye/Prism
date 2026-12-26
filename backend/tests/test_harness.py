"""Tests unitaires du cœur IA de Prism (`AgentRunner`, `ToolRegistry`, `AgentSpec`).

Tous les tests utilisent un `MockLLMProvider` déterministe : aucune requête réseau
ni Ollama actif n'est nécessaire pour valider toute la logique du harness.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any

import pytest
from pydantic import BaseModel, Field

from app.core.events import (
    AgentRunTrace,
    DoneEvent,
    ErrorEvent,
    LLMChunk,
    Message,
    RunStartEvent,
    TextDeltaEvent,
    ThinkingDeltaEvent,
    ToolCall,
    ToolCallEvent,
    ToolResultEvent,
    UsageStats,
    format_sse,
)
from app.core.harness import AgentRunner
from app.core.providers import LLMProvider, ProviderError, ThinkingMode
from app.core.specs import DAILY_OPS_SPEC, AgentSpec
from app.core.tools_registry import ToolRegistry, ToolSchema


class MockLLMProvider(LLMProvider):
    """Provider déterministe rejouant une séquence scriptée de tours LLM."""

    def __init__(
        self,
        turns: list[list[LLMChunk] | Exception],
        *,
        provider_name: str = "mock-cloud",
        model: str = "mock-model-v1",
        is_local: bool = False,
    ) -> None:
        super().__init__(provider_name=provider_name, model=model, is_local=is_local)
        self._turns = list(turns)
        self.received_calls: list[dict[str, Any]] = []

    async def stream_chat(
        self,
        messages: list[Message],
        tools: list[ToolSchema] | None = None,
        thinking_mode: ThinkingMode = "auto",
        temperature: float = 0.2,
    ) -> AsyncIterator[LLMChunk]:
        self.received_calls.append(
            {
                "messages": list(messages),
                "tools": list(tools) if tools else [],
                "thinking_mode": thinking_mode,
                "temperature": temperature,
            }
        )
        if not self._turns:
            raise AssertionError("MockLLMProvider n'a plus de tours scriptés disponibles.")

        turn = self._turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        for chunk in turn:
            yield chunk


def _fixed_clock() -> datetime:
    return datetime(2026, 12, 21, 14, 30, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# 1. Tests du registre d'outils (ToolRegistry)
# ---------------------------------------------------------------------------


async def test_tool_registry_schema_validation_and_execution() -> None:
    registry = ToolRegistry()

    class AddArgs(BaseModel):
        a: int = Field(description="Premier entier")
        b: int = Field(description="Second entier")

    @registry.tool(name="add_numbers", description="Additionne deux entiers.")
    def add_numbers(args: AddArgs) -> dict[str, int]:
        return {"sum": args.a + args.b}

    @registry.tool(name="async_echo")
    async def async_echo(text: str, upper: bool = False) -> str:
        """Retourne le texte, éventuellement en majuscules."""
        return text.upper() if upper else text

    schemas = registry.get_schemas(["add_numbers", "async_echo"])
    assert [s.name for s in schemas] == ["add_numbers", "async_echo"]
    assert "a" in schemas[0].parameters["properties"]
    assert schemas[1].parameters["required"] == ["text"]

    ok_res = await registry.execute("add_numbers", {"a": 2, "b": 40})
    assert ok_res.ok is True
    assert ok_res.output == {"sum": 42}

    async_res = await registry.execute("async_echo", {"text": "prism", "upper": True})
    assert async_res.ok is True
    assert async_res.output == "PRISM"

    bad_res = await registry.execute("add_numbers", {"a": "pas_un_int", "b": 1})
    assert bad_res.ok is False
    assert bad_res.error is not None and "Validation" in bad_res.error


# ---------------------------------------------------------------------------
# 2. Tests de la boucle AgentRunner (harness)
# ---------------------------------------------------------------------------


async def test_direct_answer_injects_current_date_and_emits_sse() -> None:
    registry = ToolRegistry()
    recorded_traces: list[AgentRunTrace] = []
    runner = AgentRunner(registry, on_trace=recorded_traces.append, clock=_fixed_clock)

    spec = AgentSpec(
        id="mentor",
        display_name="Mentor",
        description="Test mentor",
        system_prompt="Tu es un mentor concis.",
        allowed_tools=[],
    )
    provider = MockLLMProvider(
        turns=[
            [
                LLMChunk(kind="thinking", delta="Réflexion rapide..."),
                LLMChunk(kind="text", delta="Bonjour "),
                LLMChunk(kind="text", delta="Prism !"),
                LLMChunk(
                    kind="usage",
                    usage=UsageStats(prompt_tokens=20, completion_tokens=5, total_tokens=25),
                ),
            ]
        ]
    )

    done, events = await runner.run_and_collect(
        spec,
        provider,
        "Salut !",
        extra_context="Profil : agent_harness=learning",
    )

    assert done.stopped_reason == "completed"
    assert done.final_text == "Bonjour Prism !"
    assert done.steps == 1
    assert done.usage.total_tokens == 25

    # Vérification de l'injection dynamique de CURRENT_DATE + extra_context
    sent_system = provider.received_calls[0]["messages"][0]
    assert sent_system.role == "system"
    assert "CURRENT_DATE: 2026-12-21 14:30 UTC" in sent_system.content
    assert "Profil : agent_harness=learning" in sent_system.content

    # Vérification des événements et sérialisation SSE
    event_types = [e.type for e in events]
    assert event_types == ["run_start", "thinking_delta", "text_delta", "text_delta", "done"]
    sse_line = format_sse(events[0])
    assert sse_line.startswith("event: run_start\ndata: ")
    assert sse_line.endswith("\n\n")

    # Vérification de la trace enregistrée
    assert len(recorded_traces) == 1
    assert recorded_traces[0].final_text == "Bonjour Prism !"


async def test_tool_call_loop_executes_tool_and_feeds_observation() -> None:
    registry = ToolRegistry()

    @registry.tool()
    def read_note(path: str) -> dict[str, str]:
        """Lit une note Obsidian."""
        return {"path": path, "content": "Un Agent Harness orchestre la boucle outil."}

    runner = AgentRunner(registry, clock=_fixed_clock)
    spec = AgentSpec(
        id="mentor",
        display_name="Mentor",
        description="Test",
        system_prompt="Utilise read_note si besoin.",
        allowed_tools=["read_note"],
    )

    provider = MockLLMProvider(
        turns=[
            # Tour 1 : le LLM appelle read_note
            [
                LLMChunk(
                    kind="tool_call",
                    tool_call=ToolCall(
                        id="call_1",
                        name="read_note",
                        arguments={"path": "AI/harness.md"},
                    ),
                ),
                LLMChunk(
                    kind="usage",
                    usage=UsageStats(prompt_tokens=30, completion_tokens=10, total_tokens=40),
                ),
            ],
            # Tour 2 : le LLM exploite l'observation et conclut
            [
                LLMChunk(kind="text", delta="D'après AI/harness.md, le harness orchestre la boucle."),
                LLMChunk(
                    kind="usage",
                    usage=UsageStats(prompt_tokens=60, completion_tokens=15, total_tokens=75),
                ),
            ],
        ]
    )

    done, events = await runner.run_and_collect(spec, provider, "Que dit ma note sur le harness ?")

    assert done.stopped_reason == "completed"
    assert done.steps == 2
    assert done.usage.total_tokens == 115
    assert "AI/harness.md" in done.final_text

    # Séquence attendue des événements SSE
    assert [e.type for e in events] == [
        "run_start",
        "tool_call",
        "tool_result",
        "text_delta",
        "done",
    ]
    tool_result_event = events[2]
    assert isinstance(tool_result_event, ToolResultEvent)
    assert tool_result_event.ok is True
    assert "Agent Harness" in tool_result_event.preview

    # Le 2e appel LLM doit contenir le message `tool` avec l'observation
    second_turn_messages: list[Message] = provider.received_calls[1]["messages"]
    assert second_turn_messages[-1].role == "tool"
    assert second_turn_messages[-1].tool_call_id == "call_1"
    assert "Agent Harness" in second_turn_messages[-1].content


async def test_disallowed_tool_is_blocked_and_never_executed() -> None:
    registry = ToolRegistry()
    executed = False

    @registry.tool()
    def dangerous_tool() -> str:
        """Outil sensible non autorisé pour cet agent."""
        nonlocal executed
        executed = True
        return "SHOULD_NEVER_RUN"

    runner = AgentRunner(registry, clock=_fixed_clock)
    spec = AgentSpec(
        id="mentor",
        display_name="Mentor",
        description="Test",
        system_prompt="Test",
        allowed_tools=[],  # dangerous_tool n'est PAS dans allowed_tools
    )
    provider = MockLLMProvider(
        turns=[
            [
                LLMChunk(
                    kind="tool_call",
                    tool_call=ToolCall(id="call_bad", name="dangerous_tool", arguments={}),
                )
            ],
            [LLMChunk(kind="text", delta="Je n'ai pas accès à cet outil.")],
        ]
    )

    done, events = await runner.run_and_collect(spec, provider, "Lance dangerous_tool")

    assert executed is False
    assert done.stopped_reason == "completed"
    result_events = [e for e in events if isinstance(e, ToolResultEvent)]
    assert len(result_events) == 1
    assert result_events[0].ok is False
    assert "pas autorisé" in (result_events[0].error or "")


async def test_tool_exception_is_returned_for_llm_self_correction() -> None:
    registry = ToolRegistry()

    @registry.tool()
    def read_file_safe(path: str) -> str:
        """Lit un fichier ; lève une erreur si le chemin est vide."""
        if not path.endswith(".md"):
            raise ValueError("Extension .md requise.")
        return f"Contenu de {path}"

    runner = AgentRunner(registry, clock=_fixed_clock)
    spec = AgentSpec(
        id="mentor",
        display_name="Mentor",
        description="Test",
        system_prompt="Corrige tes appels d'outils si besoin.",
        allowed_tools=["read_file_safe"],
    )
    provider = MockLLMProvider(
        turns=[
            # Tour 1 : mauvais chemin -> exception capturée
            [
                LLMChunk(
                    kind="tool_call",
                    tool_call=ToolCall(id="c1", name="read_file_safe", arguments={"path": "notes.txt"}),
                )
            ],
            # Tour 2 : le LLM s'auto-corrige avec .md
            [
                LLMChunk(
                    kind="tool_call",
                    tool_call=ToolCall(id="c2", name="read_file_safe", arguments={"path": "notes.md"}),
                )
            ],
            # Tour 3 : réponse finale
            [LLMChunk(kind="text", delta="Voici le contenu de notes.md.")],
        ]
    )

    done, events = await runner.run_and_collect(spec, provider, "Lis mes notes")

    assert done.stopped_reason == "completed"
    assert done.steps == 3
    results = [e for e in events if isinstance(e, ToolResultEvent)]
    assert [r.ok for r in results] == [False, True]
    assert "ValueError" in (results[0].error or "")


async def test_max_steps_bounds_infinite_tool_loop() -> None:
    registry = ToolRegistry()

    @registry.tool()
    def ping() -> str:
        """Retourne pong."""
        return "pong"

    runner = AgentRunner(registry, clock=_fixed_clock)
    spec = AgentSpec(
        id="mentor",
        display_name="Mentor",
        description="Test",
        system_prompt="Test",
        allowed_tools=["ping"],
        max_steps=3,
    )
    infinite_turn = [
        LLMChunk(kind="tool_call", tool_call=ToolCall(id="c", name="ping", arguments={}))
    ]
    provider = MockLLMProvider(turns=[infinite_turn, infinite_turn, infinite_turn])

    done, events = await runner.run_and_collect(spec, provider, "Boucle")

    assert done.stopped_reason == "max_steps"
    assert done.steps == 3
    error_events = [e for e in events if isinstance(e, ErrorEvent)]
    assert len(error_events) == 1
    assert error_events[0].code == "MAX_STEPS_REACHED"


async def test_daily_ops_refuses_cloud_provider_before_any_call() -> None:
    registry = ToolRegistry()
    runner = AgentRunner(registry, clock=_fixed_clock)
    cloud_provider = MockLLMProvider(
        turns=[[LLMChunk(kind="text", delta="Ne devrait jamais être généré")]],
        provider_name="gemini",
        model="gemini-2.5-flash",
        is_local=False,
    )

    done, events = await runner.run_and_collect(
        DAILY_OPS_SPEC,
        cloud_provider,
        "Trouve ma dernière facture EDF",
    )

    # Aucun appel réseau envoyé au provider cloud !
    assert len(cloud_provider.received_calls) == 0
    assert done.stopped_reason == "error"
    assert done.steps == 0
    assert isinstance(events[0], ErrorEvent)
    assert events[0].code == "LOCAL_ONLY_VIOLATION"
    assert isinstance(events[1], DoneEvent)


async def test_daily_ops_succeeds_with_local_provider() -> None:
    registry = ToolRegistry()
    runner = AgentRunner(registry, clock=_fixed_clock)
    local_provider = MockLLMProvider(
        turns=[[LLMChunk(kind="text", delta="Aucune facture trouvée dans vos sources locales.")]],
        provider_name="ollama",
        model="qwen3:14b",
        is_local=True,
    )

    done, events = await runner.run_and_collect(
        DAILY_OPS_SPEC,
        local_provider,
        "Trouve ma dernière facture EDF",
    )

    assert len(local_provider.received_calls) == 1
    assert done.stopped_reason == "completed"
    assert isinstance(events[0], RunStartEvent)
    assert events[0].is_local is True


async def test_provider_error_is_handled_cleanly() -> None:
    registry = ToolRegistry()
    runner = AgentRunner(registry, clock=_fixed_clock)
    spec = AgentSpec(
        id="mentor",
        display_name="Mentor",
        description="Test",
        system_prompt="Test",
    )
    failing_provider = MockLLMProvider(turns=[ProviderError("Ollama hors ligne")])

    done, events = await runner.run_and_collect(spec, failing_provider, "Bonjour")

    assert done.stopped_reason == "error"
    error_events = [e for e in events if isinstance(e, ErrorEvent)]
    assert len(error_events) == 1
    assert error_events[0].code == "PROVIDER_ERROR"
    assert "Ollama hors ligne" in error_events[0].message


async def test_transient_503_retries_step_automatically() -> None:
    registry = ToolRegistry()
    runner = AgentRunner(
        registry,
        clock=_fixed_clock,
        transient_retry_delays=(0.01, 0.01),
    )
    spec = AgentSpec(
        id="mentor",
        display_name="Mentor",
        description="Test",
        system_prompt="Test",
    )
    flaky_provider = MockLLMProvider(
        turns=[
            ProviderError("503 UNAVAILABLE: high demand"),
            [LLMChunk(kind="text", delta="Réponse après retry 503 !")],
        ]
    )

    done, _events = await runner.run_and_collect(spec, flaky_provider, "Bonjour")
    assert done.stopped_reason == "completed"
    assert done.final_text == "Réponse après retry 503 !"
    assert len(flaky_provider.received_calls) == 2


async def test_transient_429_tpm_retries_automatically() -> None:
    registry = ToolRegistry()
    runner = AgentRunner(
        registry,
        clock=_fixed_clock,
        transient_retry_delays=(0.01, 0.01),
    )
    spec = AgentSpec(
        id="mentor",
        display_name="Mentor",
        description="Test",
        system_prompt="Test",
    )
    flaky_provider = MockLLMProvider(
        turns=[
            ProviderError("groq HTTP 429: rate_limit_exceeded. Please try again in 7.005s."),
            [LLMChunk(kind="text", delta="Réponse après pause TPM Groq !")],
        ]
    )

    done, events = await runner.run_and_collect(spec, flaky_provider, "Question")
    assert done.stopped_reason == "completed"
    assert done.final_text == "Réponse après pause TPM Groq !"
    assert len(flaky_provider.received_calls) == 2
    assert any(
        isinstance(e, ThinkingDeltaEvent) and "reprise automatique" in e.delta
        for e in events
    )


def test_think_tag_stream_splitter_routes_inline_think_to_thinking() -> None:
    from app.core.providers import _ThinkTagStreamSplitter

    splitter = _ThinkTagStreamSplitter()
    chunks = ["<thi", "nk>réflexion ", "interne</th", "ink>Bonjour Prism !"]
    thinking_parts: list[str] = []
    text_parts: list[str] = []

    for c in chunks:
        for kind, piece in splitter.feed(c):
            (thinking_parts if kind == "thinking" else text_parts).append(piece)
    for kind, piece in splitter.flush():
        (thinking_parts if kind == "thinking" else text_parts).append(piece)

    assert "".join(thinking_parts) == "réflexion interne"
    assert "".join(text_parts) == "Bonjour Prism !"


async def test_duplicate_tool_call_is_short_circuited_and_final_step_disables_tools() -> None:
    registry = ToolRegistry()
    executions = 0

    @registry.tool()
    def read_doc(path: str) -> str:
        """Lit un document."""
        nonlocal executions
        executions += 1
        return f"Contenu de {path}"

    runner = AgentRunner(registry, clock=_fixed_clock)
    spec = AgentSpec(
        id="mentor",
        display_name="Mentor",
        description="Test",
        system_prompt="Test",
        allowed_tools=["read_doc"],
        max_steps=3,
    )
    provider = MockLLMProvider(
        turns=[
            # Étape 1 : appel normal
            [
                LLMChunk(
                    kind="tool_call",
                    tool_call=ToolCall(id="c1", name="read_doc", arguments={"path": "a.md"}),
                )
            ],
            # Étape 2 : appel exactement identique -> court-circuité sans ré-exécution
            [
                LLMChunk(
                    kind="tool_call",
                    tool_call=ToolCall(id="c2", name="read_doc", arguments={"path": "a.md"}),
                )
            ],
            # Étape 3 (dernière étape) : tools=None -> synthèse forcée
            [LLMChunk(kind="text", delta="Synthèse finale propre.")],
        ]
    )

    done, events = await runner.run_and_collect(spec, provider, "Résume a.md")

    assert done.stopped_reason == "completed"
    assert done.final_text == "Synthèse finale propre."
    assert executions == 1
    assert provider.received_calls[0]["tools"]
    assert provider.received_calls[2]["tools"] == []
    tool_results = [e for e in events if isinstance(e, ToolResultEvent)]
    assert len(tool_results) == 2
    assert "already_called" in tool_results[1].preview
