"""Contexte applicatif partagé (`AppContext`) et dépendances FastAPI."""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request

from app.config import DATA_DIR, ProviderName, Settings, get_settings
from app.connectors.dev_projects import DevProjectsScanner
from app.connectors.obsidian import ObsidianConnector
from app.core.providers import LLMProvider, create_provider
from app.core.tools_registry import ToolRegistry
from app.memory.db import Database
from app.memory.profile_store import ProfileStore
from app.memory.taxonomy import Taxonomy, load_taxonomy
from app.tools.obsidian_tools import register_obsidian_and_profile_tools
from app.tools.visual_tools import register_visual_tools
from app.tools.web_tools import register_mentor_extra_tools

ProviderFactory = Callable[[ProviderName, str, Settings], LLMProvider]


class AppContext:
    """Conteneur d'état unique initialisé au démarrage de FastAPI."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        db: Database | None = None,
        profile_store: ProfileStore | None = None,
        taxonomy: Taxonomy | None = None,
        config_path: Path | None = None,
        provider_factory: ProviderFactory | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.db = db or Database()
        self.profile_store = profile_store or ProfileStore()
        self.taxonomy = taxonomy or load_taxonomy()
        self.config_path = config_path or (DATA_DIR / "config.json")
        self.provider_factory: ProviderFactory = provider_factory or create_provider

    def get_obsidian_connector(self) -> ObsidianConnector | None:
        """Retourne un `ObsidianConnector` si configuré et accessible, sinon `None`."""
        vault_path = self.settings.effective_obsidian_vault_path()
        if not vault_path:
            return None
        try:
            return ObsidianConnector(
                vault_path,
                inbox_subdir=self.settings.obsidian_inbox_subdir,
                exclude_dirs=self.settings.obsidian_exclude_list(),
            )
        except (ValueError, FileNotFoundError):
            return None

    def require_obsidian_connector(self) -> ObsidianConnector:
        """Comme `get_obsidian_connector`, mais lève HTTP 400 avec un message clair."""
        vault_path = self.settings.effective_obsidian_vault_path()
        if not vault_path:
            raise HTTPException(
                status_code=400,
                detail="OBSIDIAN_VAULT_PATH n'est pas configuré (.env ou Paramètres).",
            )
        try:
            return ObsidianConnector(
                vault_path,
                inbox_subdir=self.settings.obsidian_inbox_subdir,
                exclude_dirs=self.settings.obsidian_exclude_list(),
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def get_dev_projects_scanner(self) -> DevProjectsScanner | None:
        """Retourne un `DevProjectsScanner` si configuré et accessible, sinon `None`."""
        dev_path = self.settings.effective_dev_projects_path()
        if not dev_path:
            return None
        try:
            return DevProjectsScanner(
                dev_path,
                exclude_names=self.settings.dev_projects_exclude_list(),
            )
        except (ValueError, FileNotFoundError):
            return None

    def require_dev_projects_scanner(self) -> DevProjectsScanner:
        dev_path = self.settings.effective_dev_projects_path()
        if not dev_path:
            raise HTTPException(
                status_code=400,
                detail="DEV_PROJECTS_PATH n'est pas configuré (.env ou Paramètres).",
            )
        try:
            return DevProjectsScanner(
                dev_path,
                exclude_names=self.settings.dev_projects_exclude_list(),
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def build_registry(self) -> ToolRegistry:
        """Construit un `ToolRegistry` peuplé de tous les outils actifs de la V1."""
        registry = ToolRegistry()
        register_obsidian_and_profile_tools(
            registry,
            profile_store=self.profile_store,
            taxonomy=self.taxonomy,
            obsidian=self.get_obsidian_connector(),
            dev_scanner=self.get_dev_projects_scanner(),
        )
        register_mentor_extra_tools(registry)
        register_visual_tools(registry)
        return registry

    def resolve_provider(
        self,
        agent_id: str,
        *,
        override_provider: ProviderName | None = None,
        override_model: str | None = None,
    ) -> LLMProvider:
        """Instancie le `LLMProvider` pour un agent (route par défaut ou surcharge)."""
        route = self.settings.default_route_for(agent_id)
        provider_name: ProviderName = override_provider or route.provider
        model_name = (override_model or "").strip() or (
            self._default_model_for(provider_name) if override_provider else route.model
        )
        return self.provider_factory(provider_name, model_name, self.settings)

    def _default_model_for(self, provider_name: ProviderName) -> str:
        if provider_name == "ollama":
            return self.settings.ollama_default_model
        if provider_name == "gemini":
            return self.settings.gemini_default_model
        if provider_name == "groq":
            return self.settings.groq_default_model
        return self.settings.openrouter_default_model

    def save_runtime_config(self, payload: dict[str, Any]) -> None:
        """Écrit atomiquement `data/config.json` (uniquement paramètres non-secrets)."""
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        existing: dict[str, Any] = {}
        if self.config_path.exists():
            try:
                existing = json.loads(self.config_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                existing = {}
        existing.update(payload)

        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.config_path.parent),
            prefix=".config_",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(existing, f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, self.config_path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise


def get_ctx(request: Request) -> AppContext:
    """Dépendance FastAPI récupérant `app.state.ctx`."""
    return request.app.state.ctx
