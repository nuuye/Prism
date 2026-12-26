"""Abstraction LLMProvider et implémentations (Ollama, Gemini, Groq/OpenRouter).

Principe de conception :
- L'AgentRunner ne connaît jamais les spécificités d'un fournisseur.
- Chaque provider expose un unique flux asynchrone `stream_chat(...) -> AsyncIterator[LLMChunk]`.
- `is_local` indique si les données restent strictement sur la machine (verrou utilisé
  par l'agent `daily_ops` pour garantir la confidentialité).
"""

from __future__ import annotations

import base64
import json
import uuid
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any, Literal

import httpx

from app.config import ProviderName, Settings
from app.core.events import LLMChunk, Message, ToolCall, UsageStats
from app.core.tools_registry import ToolSchema

ThinkingMode = Literal["auto", "on", "off"]


class ProviderError(RuntimeError):
    """Erreur remontée par un fournisseur LLM (réseau, auth, quota, payload invalide)."""


class LLMProvider(ABC):
    """Interface abstraite commune à tous les modèles de langage dans Prism."""

    provider_name: str
    model: str
    is_local: bool

    def __init__(self, *, provider_name: str, model: str, is_local: bool) -> None:
        self.provider_name = provider_name
        self.model = model
        self.is_local = is_local

    @abstractmethod
    def stream_chat(
        self,
        messages: list[Message],
        tools: list[ToolSchema] | None = None,
        thinking_mode: ThinkingMode = "auto",
        temperature: float = 0.2,
    ) -> AsyncIterator[LLMChunk]:
        """Streame la réponse du LLM (pensées, texte, appels d'outils, usage)."""


# ---------------------------------------------------------------------------
# 1. Ollama (100 % local — endpoint natif /api/chat avec contrôle think/no_think)
# ---------------------------------------------------------------------------


class OllamaProvider(LLMProvider):
    """Client natif Ollama (`/api/chat`) optimisé pour Qwen3 en local."""

    def __init__(
        self,
        model: str,
        base_url: str = "http://localhost:11434",
        timeout_seconds: float = 180.0,
    ) -> None:
        super().__init__(provider_name="ollama", model=model, is_local=True)
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    async def stream_chat(
        self,
        messages: list[Message],
        tools: list[ToolSchema] | None = None,
        thinking_mode: ThinkingMode = "auto",
        temperature: float = 0.2,
    ) -> AsyncIterator[LLMChunk]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [_to_ollama_message(m) for m in messages],
            "stream": True,
            "options": {"temperature": temperature},
        }
        if tools:
            payload["tools"] = [_to_openai_tool(t) for t in tools]
        if thinking_mode == "on":
            payload["think"] = True
        elif thinking_mode == "off":
            payload["think"] = False

        url = f"{self.base_url}/api/chat"
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                async with client.stream("POST", url, json=payload) as response:
                    if response.status_code >= 400:
                        body = (await response.aread()).decode("utf-8", errors="replace")
                        raise ProviderError(f"Ollama HTTP {response.status_code}: {body[:400]}")

                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        data = json.loads(line)
                        if "error" in data:
                            raise ProviderError(f"Ollama error: {data['error']}")

                        msg = data.get("message") or {}
                        thinking = msg.get("thinking")
                        if thinking:
                            yield LLMChunk(kind="thinking", delta=thinking)

                        content = msg.get("content")
                        if content:
                            yield LLMChunk(kind="text", delta=content)

                        for raw_call in msg.get("tool_calls") or []:
                            fn = raw_call.get("function") or {}
                            raw_args = fn.get("arguments") or {}
                            if isinstance(raw_args, str):
                                raw_args = _safe_json_loads(raw_args)
                            call = ToolCall(
                                id=raw_call.get("id") or f"call_{uuid.uuid4().hex[:10]}",
                                name=fn.get("name", ""),
                                arguments=raw_args,
                            )
                            yield LLMChunk(kind="tool_call", tool_call=call)

                        if data.get("done"):
                            prompt_toks = int(data.get("prompt_eval_count") or 0)
                            comp_toks = int(data.get("eval_count") or 0)
                            yield LLMChunk(
                                kind="usage",
                                usage=UsageStats(
                                    prompt_tokens=prompt_toks,
                                    completion_tokens=comp_toks,
                                    total_tokens=prompt_toks + comp_toks,
                                ),
                            )
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Impossible de joindre Ollama sur {self.base_url} ({exc}). "
                "Vérifiez qu'Ollama est bien lancé."
            ) from exc


def _to_ollama_message(msg: Message) -> dict[str, Any]:
    out: dict[str, Any] = {"role": msg.role, "content": msg.content}
    if msg.role == "assistant" and msg.tool_calls:
        out["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.name, "arguments": tc.arguments},
            }
            for tc in msg.tool_calls
        ]
    if msg.role == "tool" and msg.tool_name:
        out["tool_name"] = msg.tool_name
    return out


# ---------------------------------------------------------------------------
# 2. Providers OpenAI-compatibles (Groq, OpenRouter, etc.)
# ---------------------------------------------------------------------------


class OpenAICompatibleProvider(LLMProvider):
    """Client SSE `/chat/completions` compatible Groq et OpenRouter."""

    def __init__(
        self,
        *,
        provider_name: str,
        model: str,
        base_url: str,
        api_key: str,
        is_local: bool = False,
        extra_headers: dict[str, str] | None = None,
        timeout_seconds: float = 120.0,
    ) -> None:
        super().__init__(provider_name=provider_name, model=model, is_local=is_local)
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.extra_headers = extra_headers or {}
        self.timeout_seconds = timeout_seconds

    async def stream_chat(
        self,
        messages: list[Message],
        tools: list[ToolSchema] | None = None,
        thinking_mode: ThinkingMode = "auto",  # noqa: ARG002
        temperature: float = 0.2,
    ) -> AsyncIterator[LLMChunk]:
        if not self.api_key and not self.is_local:
            raise ProviderError(
                f"Clé API manquante pour le provider '{self.provider_name}'. "
                "Ajoutez-la dans votre fichier .env."
            )

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            **self.extra_headers,
        }
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [_to_openai_message(m) for m in messages],
            "temperature": temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            payload["tools"] = [_to_openai_tool(t) for t in tools]
            payload["tool_choice"] = "auto"

        # Accumulation des appels d'outils fragmentés par index en streaming SSE
        pending_calls: dict[int, dict[str, str]] = {}
        think_splitter = _ThinkTagStreamSplitter()
        url = f"{self.base_url}/chat/completions"

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                async with client.stream("POST", url, headers=headers, json=payload) as response:
                    if response.status_code >= 400:
                        body = (await response.aread()).decode("utf-8", errors="replace")
                        raise ProviderError(
                            f"{self.provider_name} HTTP {response.status_code}: {body[:400]}"
                        )

                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        raw_data = line[len("data:") :].strip()
                        if not raw_data or raw_data == "[DONE]":
                            continue

                        chunk = json.loads(raw_data)

                        usage_raw = chunk.get("usage")
                        if usage_raw:
                            prompt_t = int(usage_raw.get("prompt_tokens") or 0)
                            comp_t = int(usage_raw.get("completion_tokens") or 0)
                            total_t = int(usage_raw.get("total_tokens") or (prompt_t + comp_t))
                            yield LLMChunk(
                                kind="usage",
                                usage=UsageStats(
                                    prompt_tokens=prompt_t,
                                    completion_tokens=comp_t,
                                    total_tokens=total_t,
                                ),
                            )

                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}

                        reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                        if reasoning:
                            yield LLMChunk(kind="thinking", delta=reasoning)

                        content = delta.get("content")
                        if content:
                            for kind, piece in think_splitter.feed(content):
                                yield LLMChunk(kind=kind, delta=piece)

                        for tc_delta in delta.get("tool_calls") or []:
                            idx = int(tc_delta.get("index", 0))
                            entry = pending_calls.setdefault(
                                idx,
                                {"id": "", "name": "", "arguments": ""},
                            )
                            if tc_delta.get("id"):
                                entry["id"] = tc_delta["id"]
                            fn = tc_delta.get("function") or {}
                            if fn.get("name"):
                                entry["name"] += fn["name"]
                            if fn.get("arguments"):
                                entry["arguments"] += fn["arguments"]
        except httpx.HTTPError as exc:
            raise ProviderError(f"Erreur réseau {self.provider_name}: {exc}") from exc

        for kind, piece in think_splitter.flush():
            yield LLMChunk(kind=kind, delta=piece)

        # Une fois le stream terminé, on émet les appels d'outils reconstitués dans l'ordre
        for idx in sorted(pending_calls.keys()):
            entry = pending_calls[idx]
            if not entry["name"]:
                continue
            call = ToolCall(
                id=entry["id"] or f"call_{uuid.uuid4().hex[:10]}",
                name=entry["name"],
                arguments=_safe_json_loads(entry["arguments"]),
            )
            yield LLMChunk(kind="tool_call", tool_call=call)


def _to_openai_tool(tool: ToolSchema) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.parameters,
        },
    }


def _to_openai_message(msg: Message) -> dict[str, Any]:
    if msg.role == "tool":
        return {
            "role": "tool",
            "tool_call_id": msg.tool_call_id or "call_unknown",
            "content": msg.content,
        }
    if msg.role == "assistant" and msg.tool_calls:
        return {
            "role": "assistant",
            "content": msg.content or None,
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.name,
                        "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                    },
                }
                for tc in msg.tool_calls
            ],
        }
    return {"role": msg.role, "content": msg.content}


# ---------------------------------------------------------------------------
# 3. Google AI Studio (Gemini API via SDK officiel google-genai)
# ---------------------------------------------------------------------------


class GeminiProvider(LLMProvider):
    """Client asynchrone Google Gemini utilisant le SDK officiel `google-genai`."""

    def __init__(self, model: str, api_key: str) -> None:
        super().__init__(provider_name="gemini", model=model, is_local=False)
        self.api_key = api_key

    async def stream_chat(
        self,
        messages: list[Message],
        tools: list[ToolSchema] | None = None,
        thinking_mode: ThinkingMode = "auto",
        temperature: float = 0.2,
    ) -> AsyncIterator[LLMChunk]:
        if not self.api_key:
            raise ProviderError(
                "Clé GEMINI_API_KEY manquante. Ajoutez-la dans votre fichier .env."
            )

        from google import genai
        from google.genai import types

        system_parts: list[str] = []
        contents: list[types.Content] = []

        for msg in messages:
            if msg.role == "system":
                system_parts.append(msg.content)
            elif msg.role == "user":
                contents.append(
                    types.Content(role="user", parts=[types.Part.from_text(text=msg.content)])
                )
            elif msg.role == "assistant":
                parts: list[types.Part] = []
                if msg.content:
                    parts.append(types.Part.from_text(text=msg.content))
                for tc in msg.tool_calls:
                    fc_part = types.Part.from_function_call(name=tc.name, args=tc.arguments)
                    if tc.thought_signature:
                        fc_part.thought_signature = base64.b64decode(tc.thought_signature)
                    parts.append(fc_part)
                if parts:
                    contents.append(types.Content(role="model", parts=parts))
            elif msg.role == "tool":
                response_data = _safe_json_loads(msg.content, wrap_raw=True)
                contents.append(
                    types.Content(
                        role="user",
                        parts=[
                            types.Part.from_function_response(
                                name=msg.tool_name or "tool",
                                response=response_data,
                            )
                        ],
                    )
                )

        gemini_tools: list[types.Tool] | None = None
        if tools:
            declarations = [
                types.FunctionDeclaration(
                    name=t.name,
                    description=t.description,
                    parameters_json_schema=t.parameters,
                )
                for t in tools
            ]
            gemini_tools = [types.Tool(function_declarations=declarations)]

        config_kwargs: dict[str, Any] = {
            "temperature": temperature,
        }
        if system_parts:
            config_kwargs["system_instruction"] = "\n\n".join(system_parts)
        if gemini_tools:
            config_kwargs["tools"] = gemini_tools
        if thinking_mode == "off":
            config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
        elif thinking_mode == "on":
            config_kwargs["thinking_config"] = types.ThinkingConfig(include_thoughts=True)

        config = types.GenerateContentConfig(**config_kwargs)
        client = genai.Client(api_key=self.api_key)

        last_usage: UsageStats | None = None
        try:
            stream = await client.aio.models.generate_content_stream(
                model=self.model,
                contents=contents,
                config=config,
            )
            async for chunk in stream:
                if chunk.usage_metadata:
                    prompt_t = int(chunk.usage_metadata.prompt_token_count or 0)
                    comp_t = int(chunk.usage_metadata.candidates_token_count or 0)
                    total_t = int(chunk.usage_metadata.total_token_count or (prompt_t + comp_t))
                    last_usage = UsageStats(
                        prompt_tokens=prompt_t,
                        completion_tokens=comp_t,
                        total_tokens=total_t,
                    )

                candidates = chunk.candidates or []
                if not candidates or not candidates[0].content:
                    continue

                for part in candidates[0].content.parts or []:
                    if getattr(part, "function_call", None):
                        fc = part.function_call
                        raw_sig = getattr(part, "thought_signature", None)
                        encoded_sig: str | None = None
                        if isinstance(raw_sig, bytes):
                            encoded_sig = base64.b64encode(raw_sig).decode("ascii")
                        elif isinstance(raw_sig, str) and raw_sig:
                            encoded_sig = raw_sig
                        call = ToolCall(
                            id=getattr(fc, "id", None) or f"call_{uuid.uuid4().hex[:10]}",
                            name=fc.name or "",
                            arguments=dict(fc.args or {}),
                            thought_signature=encoded_sig,
                        )
                        yield LLMChunk(kind="tool_call", tool_call=call)
                    elif getattr(part, "text", None):
                        if getattr(part, "thought", False):
                            yield LLMChunk(kind="thinking", delta=part.text)
                        else:
                            yield LLMChunk(kind="text", delta=part.text)
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"Erreur Gemini ({self.model}): {exc}") from exc

        if last_usage is not None:
            yield LLMChunk(kind="usage", usage=last_usage)


# ---------------------------------------------------------------------------
# Factory & utilitaires
# ---------------------------------------------------------------------------


def create_provider(
    provider_name: ProviderName,
    model: str,
    settings: Settings,
) -> LLMProvider:
    """Instancie le LLMProvider correspondant à la configuration Prism."""
    if provider_name == "ollama":
        return OllamaProvider(model=model, base_url=settings.ollama_base_url)

    if provider_name == "gemini":
        return GeminiProvider(model=model, api_key=settings.gemini_api_key)

    if provider_name == "groq":
        return OpenAICompatibleProvider(
            provider_name="groq",
            model=model,
            base_url=settings.groq_base_url,
            api_key=settings.groq_api_key,
            is_local=False,
        )

    if provider_name == "openrouter":
        return OpenAICompatibleProvider(
            provider_name="openrouter",
            model=model,
            base_url=settings.openrouter_base_url,
            api_key=settings.openrouter_api_key,
            is_local=False,
            extra_headers={
                "HTTP-Referer": "http://localhost:5173",
                "X-Title": "Prism Second Brain",
            },
        )

    raise ValueError(f"Provider inconnu : {provider_name}")


class _ThinkTagStreamSplitter:
    """Sépare proprement les balises `<think>...</think>` émises dans `content` en streaming.

    Certains modèles OpenRouter / Groq / Ollama incluent leur raisonnement dans
    `<think>...</think>` au lieu du champ `reasoning`. Ce parseur incrémental
    route automatiquement ce bloc vers `kind="thinking"` (Agent Inspector).
    """

    OPEN_TAG = "<think>"
    CLOSE_TAG = "</think>"

    def __init__(self) -> None:
        self._in_think = False
        self._buf = ""

    def feed(self, text: str) -> list[tuple[Literal["thinking", "text"], str]]:
        self._buf += text
        out: list[tuple[Literal["thinking", "text"], str]] = []

        while self._buf:
            tag = self.CLOSE_TAG if self._in_think else self.OPEN_TAG
            idx = self._buf.find(tag)
            if idx != -1:
                if idx > 0:
                    out.append(("thinking" if self._in_think else "text", self._buf[:idx]))
                self._buf = self._buf[idx + len(tag) :]
                self._in_think = not self._in_think
                continue

            # Garder un petit suffixe si la fin du buffer pourrait être un début de balise
            keep = 0
            for k in range(min(len(tag) - 1, len(self._buf)), 0, -1):
                if self._buf.endswith(tag[:k]):
                    keep = k
                    break
            emit_len = len(self._buf) - keep
            if emit_len > 0:
                out.append(("thinking" if self._in_think else "text", self._buf[:emit_len]))
                self._buf = self._buf[emit_len:]
            break

        return out

    def flush(self) -> list[tuple[Literal["thinking", "text"], str]]:
        if not self._buf:
            return []
        kind: Literal["thinking", "text"] = "thinking" if self._in_think else "text"
        rest = self._buf
        self._buf = ""
        return [(kind, rest)]


def _safe_json_loads(raw: str, *, wrap_raw: bool = False) -> dict[str, Any]:
    """Parse défensivement une chaîne JSON en dict (utile pour les réponses LLM/outils)."""
    if not raw or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
        return {"result": parsed}
    except json.JSONDecodeError:
        return {"result": raw} if wrap_raw else {}
