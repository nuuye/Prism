"""Routes Paramètres (chemins, exclusions, routage Agent <-> Modèle) et Santé Ollama."""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import AppContext, get_ctx
from app.config import LOCAL_PROVIDERS, AgentRouteConfig
from app.core.specs import AGENTS

router = APIRouter(prefix="/api", tags=["settings"])


class ProvidersStatus(BaseModel):
    has_gemini_key: bool
    has_groq_key: bool
    has_openrouter_key: bool
    ollama_base_url: str
    ollama_default_model: str
    gemini_default_model: str
    groq_default_model: str
    openrouter_default_model: str


class SettingsResponse(BaseModel):
    obsidian_vault_path: str
    obsidian_inbox_subdir: str
    obsidian_exclude_dirs: str
    obsidian_folders: list[str] = Field(default_factory=list)
    dev_projects_path: str
    dev_projects_exclude: str
    docs_folder_path: str
    running_in_docker: bool = False
    providers: ProvidersStatus
    agent_routes: dict[str, AgentRouteConfig]


class SettingsUpdateRequest(BaseModel):
    obsidian_vault_path: str | None = None
    obsidian_inbox_subdir: str | None = None
    obsidian_exclude_dirs: str | None = None
    dev_projects_path: str | None = None
    dev_projects_exclude: str | None = None
    docs_folder_path: str | None = None
    ollama_base_url: str | None = None
    ollama_default_model: str | None = None
    agent_routes: dict[str, AgentRouteConfig] | None = None


class OllamaHealth(BaseModel):
    reachable: bool
    base_url: str
    models: list[str] = Field(default_factory=list)


class HealthResponse(BaseModel):
    status: str = "ok"
    app: str = "Prism"
    ollama: OllamaHealth
    obsidian_configured: bool
    dev_projects_configured: bool


def _build_settings_response(ctx: AppContext) -> SettingsResponse:
    s = ctx.settings
    effective_routes = {
        agent_id: s.default_route_for(agent_id) for agent_id in AGENTS
    }
    folders: list[str] = []
    obsidian = ctx.get_obsidian_connector()
    if obsidian is not None:
        excluded = {d.lower() for d in s.obsidian_exclude_list()}
        folders = sorted(
            entry.name
            for entry in obsidian.vault_root.iterdir()
            if entry.is_dir()
            and not entry.name.startswith(".")
            and entry.name.lower() not in excluded
        )

    return SettingsResponse(
        obsidian_vault_path=s.obsidian_vault_path,
        obsidian_inbox_subdir=s.obsidian_inbox_subdir,
        obsidian_exclude_dirs=s.obsidian_exclude_dirs,
        obsidian_folders=folders,
        dev_projects_path=s.dev_projects_path,
        dev_projects_exclude=s.dev_projects_exclude,
        docs_folder_path=s.docs_folder_path,
        running_in_docker=s.running_in_docker(),
        providers=ProvidersStatus(
            has_gemini_key=bool(s.gemini_api_key),
            has_groq_key=bool(s.groq_api_key),
            has_openrouter_key=bool(s.openrouter_api_key),
            ollama_base_url=s.ollama_base_url,
            ollama_default_model=s.ollama_default_model,
            gemini_default_model=s.gemini_default_model,
            groq_default_model=s.groq_default_model,
            openrouter_default_model=s.openrouter_default_model,
        ),
        agent_routes=effective_routes,
    )


@router.get("/settings", response_model=SettingsResponse)
def get_settings_view(ctx: AppContext = Depends(get_ctx)) -> SettingsResponse:
    """Retourne les réglages Prism sans jamais exposer les clés API au frontend."""
    return _build_settings_response(ctx)


@router.put("/settings", response_model=SettingsResponse)
def update_settings(
    body: SettingsUpdateRequest,
    ctx: AppContext = Depends(get_ctx),
) -> SettingsResponse:
    """Met à jour les réglages non-secrets et les persiste dans `data/config.json`."""
    updates: dict[str, Any] = {}

    # Vérification stricte du verrou confidentialité sur `daily_ops`
    if body.agent_routes is not None:
        for agent_id, route in body.agent_routes.items():
            if agent_id not in AGENTS:
                raise HTTPException(
                    status_code=400,
                    detail=f"Agent inconnu dans agent_routes : '{agent_id}'.",
                )
            if AGENTS[agent_id].local_only and route.provider not in LOCAL_PROVIDERS:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Verrou confidentialité : l'agent '{agent_id}' ne peut utiliser "
                        "qu'un provider local (ollama)."
                    ),
                )
        ctx.settings.agent_routes.update(body.agent_routes)
        updates["agent_routes"] = {
            k: v.model_dump() for k, v in ctx.settings.agent_routes.items()
        }

    for field_name in (
        "obsidian_vault_path",
        "obsidian_inbox_subdir",
        "obsidian_exclude_dirs",
        "dev_projects_path",
        "dev_projects_exclude",
        "docs_folder_path",
        "ollama_base_url",
        "ollama_default_model",
    ):
        value = getattr(body, field_name)
        if value is not None:
            setattr(ctx.settings, field_name, value)
            updates[field_name] = value

    if updates:
        ctx.save_runtime_config(updates)

    return _build_settings_response(ctx)


@router.get("/health", response_model=HealthResponse)
async def health_check(ctx: AppContext = Depends(get_ctx)) -> HealthResponse:
    """Vérifie la santé de l'API et la disponibilité d'Ollama + modèles locaux installés."""
    base_url = ctx.settings.ollama_base_url.rstrip("/")
    reachable = False
    models: list[str] = []

    try:
        async with httpx.AsyncClient(timeout=1.5) as client:
            resp = await client.get(f"{base_url}/api/tags")
            if resp.status_code == 200:
                reachable = True
                data = resp.json()
                models = [
                    str(m.get("name"))
                    for m in data.get("models", [])
                    if m.get("name")
                ]
    except httpx.HTTPError:
        reachable = False

    return HealthResponse(
        status="ok",
        app="Prism",
        ollama=OllamaHealth(reachable=reachable, base_url=base_url, models=models),
        obsidian_configured=ctx.get_obsidian_connector() is not None,
        dev_projects_configured=bool(ctx.settings.dev_projects_path),
    )
