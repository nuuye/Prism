"""Routes d'exécution d'agents (SSE), conversations et traces (Agent Inspector)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.deps import AppContext, get_ctx
from app.config import ProviderName
from app.core.events import DiagramEvent, DoneEvent, format_sse
from app.core.harness import AgentRunner
from app.core.specs import AGENTS, get_agent_spec

router = APIRouter(prefix="/api", tags=["agents"])


class AgentInfoResponse(BaseModel):
    id: str
    display_name: str
    description: str
    allowed_tools: list[str]
    local_only: bool
    thinking_mode: str
    provider: str
    model: str


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
    conversation_id: str | None = None
    provider: ProviderName | None = None
    model: str | None = None


@router.get("/agents", response_model=list[AgentInfoResponse])
def list_agents(ctx: AppContext = Depends(get_ctx)) -> list[AgentInfoResponse]:
    """Liste les 4 agents Prism avec leur route provider/modèle active."""
    out: list[AgentInfoResponse] = []
    for spec in AGENTS.values():
        route = ctx.settings.default_route_for(spec.id)
        out.append(
            AgentInfoResponse(
                id=spec.id,
                display_name=spec.display_name,
                description=spec.description,
                allowed_tools=spec.allowed_tools,
                local_only=spec.local_only,
                thinking_mode=spec.thinking_mode,
                provider=route.provider,
                model=route.model,
            )
        )
    return out


@router.get("/conversations")
def list_conversations(
    agent_id: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    ctx: AppContext = Depends(get_ctx),
) -> list[dict[str, Any]]:
    return [c.model_dump() for c in ctx.db.list_conversations(agent_id=agent_id, limit=limit)]


@router.get("/conversations/{conversation_id}/messages")
def get_conversation_messages(
    conversation_id: str,
    ctx: AppContext = Depends(get_ctx),
) -> dict[str, Any]:
    conv = ctx.db.get_conversation(conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation introuvable.")
    msgs = ctx.db.get_messages(conversation_id)
    return {
        "conversation": conv.model_dump(),
        "messages": [m.model_dump() for m in msgs],
    }


@router.delete("/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: str,
    ctx: AppContext = Depends(get_ctx),
) -> dict[str, bool]:
    deleted = ctx.db.delete_conversation(conversation_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Conversation introuvable.")
    return {"deleted": True}


@router.post("/agents/{agent_id}/chat")
async def chat_with_agent(
    agent_id: str,
    body: ChatRequest,
    ctx: AppContext = Depends(get_ctx),
) -> StreamingResponse:
    """Lance un agent via `AgentRunner` et streame chaque événement au format SSE."""
    try:
        spec = get_agent_spec(agent_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    # Créer ou reprendre la conversation SQLite
    if body.conversation_id:
        conv = ctx.db.get_conversation(body.conversation_id)
        if conv is None:
            conv = ctx.db.create_conversation(
                agent_id,
                title=body.message[:80],
                conversation_id=body.conversation_id,
            )
    else:
        conv = ctx.db.create_conversation(agent_id, title=body.message[:80])

    history = ctx.db.get_recent_llm_history(conv.id, limit=16)
    ctx.db.append_message(conv.id, "user", body.message)

    provider = ctx.resolve_provider(
        agent_id,
        override_provider=body.provider,
        override_model=body.model,
    )
    registry = ctx.build_registry()

    def _persist_trace(trace: Any) -> None:
        ctx.db.save_trace(trace, conversation_id=conv.id)

    runner = AgentRunner(registry, on_trace=_persist_trace)

    # Injecter un résumé compact du profil pour le Mentor et l'Interviewer
    extra_context: str | None = None
    if agent_id in ("mentor", "interviewer"):
        extra_context = ctx.profile_store.to_compact_prompt_summary()

    async def event_stream() -> AsyncIterator[str]:
        emitted_diagrams: list[dict[str, Any]] = []
        async for event in runner.run(
            spec,
            provider,
            body.message,
            history=history,
            extra_context=extra_context,
        ):
            if isinstance(event, DiagramEvent):
                emitted_diagrams.append({"type": "diagram", "diagram": event.diagram})
            elif isinstance(event, DoneEvent) and (event.final_text or emitted_diagrams):
                ctx.db.append_message(
                    conv.id,
                    "assistant",
                    event.final_text,
                    attachments=emitted_diagrams,
                )
            yield format_sse(event)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "X-Conversation-Id": conv.id,
        },
    )


@router.get("/traces")
def list_traces(
    agent_id: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    ctx: AppContext = Depends(get_ctx),
) -> list[dict[str, Any]]:
    """Retourne les dernières traces persistées pour l'Agent Inspector."""
    return ctx.db.list_traces(agent_id=agent_id, limit=limit)


@router.get("/traces/{run_id}")
def get_trace(run_id: str, ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    trace = ctx.db.get_trace(run_id)
    if trace is None:
        raise HTTPException(status_code=404, detail="Trace introuvable.")
    return trace


@router.delete("/traces/{run_id}")
def delete_trace(run_id: str, ctx: AppContext = Depends(get_ctx)) -> dict[str, bool]:
    deleted = ctx.db.delete_trace(run_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Trace introuvable.")
    return {"deleted": True}


@router.delete("/traces")
def clear_traces(
    agent_id: str | None = Query(default=None),
    ctx: AppContext = Depends(get_ctx),
) -> dict[str, int]:
    deleted_count = ctx.db.clear_traces(agent_id=agent_id)
    return {"deleted_count": deleted_count}
