"""Routes Profil de connaissances, Roadmap IA, Scans (Obsidian / Dev Projects) et Brouillons."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.deps import AppContext, get_ctx
from app.connectors.obsidian import ObsidianSecurityError
from app.memory.profile_store import KnowledgeProfile
from app.memory.taxonomy import RoadmapOverview, compute_roadmap_overview
from app.services.cartographer import (
    DevProjectsScanReport,
    ObsidianScanReport,
    run_dev_projects_scan,
    run_obsidian_scan,
    stream_obsidian_scan,
)

router = APIRouter(prefix="/api", tags=["profile"])


class ObsidianScanRequest(BaseModel):
    max_notes: int = Field(default=8, ge=1, le=50)
    folder_filter: str | None = None
    use_llm: bool = True


class DraftNoteRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=160)
    content: str = Field(min_length=1, max_length=100000)
    overwrite: bool = False


class DraftNoteResponse(BaseModel):
    saved: bool
    rel_path: str


@router.get("/profile", response_model=KnowledgeProfile)
def get_profile(ctx: AppContext = Depends(get_ctx)) -> KnowledgeProfile:
    """Retourne l'état complet de `knowledge_profile.json`."""
    return ctx.profile_store.load()


@router.get("/roadmap", response_model=RoadmapOverview)
def get_roadmap(
    limit: int = Query(default=3, ge=1, le=10),
    ctx: AppContext = Depends(get_ctx),
) -> RoadmapOverview:
    """Croise `ai_roadmap_taxonomy.json` avec le profil pour alimenter la Vue Radar."""
    profile = ctx.profile_store.load()
    return compute_roadmap_overview(
        ctx.taxonomy,
        profile,
        recommendation_limit=limit,
    )


@router.post("/scan/obsidian", response_model=ObsidianScanReport)
async def scan_obsidian(
    body: ObsidianScanRequest | None = None,
    ctx: AppContext = Depends(get_ctx),
) -> ObsidianScanReport:
    """Déclenche un lot de scan incrémental SHA-256 + extraction Cartographe."""
    req = body or ObsidianScanRequest()
    obsidian = ctx.require_obsidian_connector()
    provider = ctx.resolve_provider("cartographer") if req.use_llm else None

    return await run_obsidian_scan(
        obsidian=obsidian,
        profile_store=ctx.profile_store,
        taxonomy=ctx.taxonomy,
        provider=provider,
        max_notes=req.max_notes,
        folder_filter=req.folder_filter,
        on_trace=lambda trace: ctx.db.save_trace(trace),
    )


class ObsidianStreamScanRequest(BaseModel):
    batch_size: int = Field(default=3, ge=1, le=10)
    folder_filter: str | None = None


@router.post("/scan/obsidian/stream")
async def scan_obsidian_stream(
    body: ObsidianStreamScanRequest | None = None,
    ctx: AppContext = Depends(get_ctx),
) -> StreamingResponse:
    """Scanne automatiquement TOUTES les notes modifiées par lots avec streaming SSE live."""
    req = body or ObsidianStreamScanRequest()
    obsidian = ctx.require_obsidian_connector()
    provider = ctx.resolve_provider("cartographer")

    return StreamingResponse(
        stream_obsidian_scan(
            obsidian=obsidian,
            profile_store=ctx.profile_store,
            taxonomy=ctx.taxonomy,
            provider=provider,
            batch_size=req.batch_size,
            folder_filter=req.folder_filter,
            on_trace=lambda trace: ctx.db.save_trace(trace),
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/scan/projects", response_model=DevProjectsScanReport)
def scan_dev_projects(ctx: AppContext = Depends(get_ctx)) -> DevProjectsScanReport:
    """Scanne les empreintes légères des projets dans `DEV_PROJECTS_PATH` (instantané)."""
    scanner = ctx.require_dev_projects_scanner()
    return run_dev_projects_scan(scanner=scanner, profile_store=ctx.profile_store)


@router.post("/obsidian/draft", response_model=DraftNoteResponse)
def create_obsidian_draft(
    body: DraftNoteRequest,
    ctx: AppContext = Depends(get_ctx),
) -> DraftNoteResponse:
    """Écrit un brouillon Markdown uniquement dans `Inbox/` suite à une action explicite UI."""
    obsidian = ctx.require_obsidian_connector()
    try:
        rel_path = obsidian.write_draft(
            body.filename,
            body.content,
            overwrite=body.overwrite,
        )
    except ObsidianSecurityError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return DraftNoteResponse(saved=True, rel_path=rel_path)
