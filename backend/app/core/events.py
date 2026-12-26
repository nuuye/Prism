"""Contrats de données internes et événements SSE émis par l'AgentRunner.

Ces schémas Pydantic constituent le contrat strict entre le backend Python
et le frontend React (`frontend/src/types/`).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    """Retourne l'horodatage UTC courant au format ISO-8601."""
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Primitives de conversation LLM (indépendantes du provider)
# ---------------------------------------------------------------------------


class ToolCall(BaseModel):
    """Demande d'appel d'outil générée par un LLM."""

    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    # Signature opaque de raisonnement requise par Gemini 3.x lors du tool-calling multi-tours
    thought_signature: str | None = None


class Message(BaseModel):
    """Message normalisé dans l'historique d'une exécution d'agent."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_call_id: str | None = None
    tool_name: str | None = None


class UsageStats(BaseModel):
    """Compteurs de tokens agrégés sur un appel ou un run complet."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def add(self, other: UsageStats) -> None:
        """Accumule les tokens d'un tour supplémentaire."""
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.total_tokens += other.total_tokens


class LLMChunk(BaseModel):
    """Unité élémentaire retournée par un LLMProvider lors du streaming."""

    kind: Literal["thinking", "text", "tool_call", "usage"]
    delta: str = ""
    tool_call: ToolCall | None = None
    usage: UsageStats | None = None


# ---------------------------------------------------------------------------
# Événements SSE (flux temps réel vers le Chat + l'Agent Inspector)
# ---------------------------------------------------------------------------


class RunStartEvent(BaseModel):
    type: Literal["run_start"] = "run_start"
    run_id: str
    agent_id: str
    provider: str
    model: str
    is_local: bool
    timestamp: str = Field(default_factory=utc_now_iso)


class ThinkingDeltaEvent(BaseModel):
    type: Literal["thinking_delta"] = "thinking_delta"
    step: int
    delta: str


class TextDeltaEvent(BaseModel):
    type: Literal["text_delta"] = "text_delta"
    step: int
    delta: str


class ToolCallEvent(BaseModel):
    type: Literal["tool_call"] = "tool_call"
    step: int
    call_id: str
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolResultEvent(BaseModel):
    type: Literal["tool_result"] = "tool_result"
    step: int
    call_id: str
    tool_name: str
    ok: bool
    duration_ms: int
    preview: str
    error: str | None = None


class ProfileUpdatedEvent(BaseModel):
    type: Literal["profile_updated"] = "profile_updated"
    summary: str
    changed_concepts: list[str] = Field(default_factory=list)


class DiagramEvent(BaseModel):
    """Schéma visuel structuré émis par l'outil `render_diagram` pour rendu React."""

    type: Literal["diagram"] = "diagram"
    step: int
    call_id: str
    diagram: dict[str, Any]


class ErrorEvent(BaseModel):
    type: Literal["error"] = "error"
    code: str
    message: str


class DoneEvent(BaseModel):
    type: Literal["done"] = "done"
    run_id: str
    agent_id: str
    final_text: str
    steps: int
    duration_ms: int
    usage: UsageStats = Field(default_factory=UsageStats)
    stopped_reason: Literal["completed", "max_steps", "error"] = "completed"


AgentEvent = Annotated[
    Union[
        RunStartEvent,
        ThinkingDeltaEvent,
        TextDeltaEvent,
        ToolCallEvent,
        ToolResultEvent,
        ProfileUpdatedEvent,
        DiagramEvent,
        ErrorEvent,
        DoneEvent,
    ],
    Field(discriminator="type"),
]


def format_sse(event: AgentEvent) -> str:
    """Sérialise un événement typé au format Server-Sent Events standard."""
    return f"event: {event.type}\ndata: {event.model_dump_json()}\n\n"


# ---------------------------------------------------------------------------
# Traces structurées (stockables en SQLite et inspectables dans l'UI)
# ---------------------------------------------------------------------------


class ToolTrace(BaseModel):
    """Trace d'un appel d'outil individuel au sein d'un run."""

    step: int
    call_id: str
    tool_name: str
    arguments: dict[str, Any]
    ok: bool
    duration_ms: int
    preview: str
    error: str | None = None


class AgentRunTrace(BaseModel):
    """Résumé complet d'une exécution d'agent."""

    run_id: str
    agent_id: str
    provider: str
    model: str
    is_local: bool
    started_at: str
    duration_ms: int
    steps: int
    final_text: str
    stopped_reason: Literal["completed", "max_steps", "error"]
    usage: UsageStats
    tool_traces: list[ToolTrace] = Field(default_factory=list)
