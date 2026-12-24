"""Configuration centralisée de Prism (variables .env + surcharges config.json)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Racine du dossier backend/ et du projet Prism/
BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
DATA_DIR = BACKEND_DIR / "data"

ProviderName = Literal["ollama", "gemini", "groq", "openrouter"]
LOCAL_PROVIDERS: frozenset[str] = frozenset({"ollama"})


class AgentRouteConfig(BaseModel):
    """Routage provider + modèle pour un agent donné."""

    provider: ProviderName
    model: str


class Settings(BaseSettings):
    """Paramètres globaux chargés depuis .env (à la racine Prism/.env)."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Chemins locaux autorisés (whitelist)
    obsidian_vault_path: str = ""
    obsidian_inbox_subdir: str = "Inbox"
    obsidian_exclude_dirs: str = "backups,Pictures,Advanced Schema,tmp"
    dev_projects_path: str = ""
    dev_projects_exclude: str = (
        "certificats,project backups,obsidian-agent-plugin backup,thc-hydra"
    )
    docs_folder_path: str = ""

    # Surcharges de points de montage utilisées uniquement sous Docker Compose
    prism_docker_obsidian_path: str = ""
    prism_docker_dev_path: str = ""

    # Ollama (100% local)
    ollama_base_url: str = "http://localhost:11434"
    ollama_default_model: str = "qwen3:14b"

    # Gemini (Google AI Studio)
    gemini_api_key: str = ""
    gemini_default_model: str = "gemini-3.5-flash-lite"

    # Groq (OpenAI-compatible)
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_default_model: str = "openai/gpt-oss-120b"

    # OpenRouter (OpenAI-compatible)
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_default_model: str = "openrouter/free"

    # Serveur API
    prism_host: str = "127.0.0.1"
    prism_port: int = 8000

    # Routage par défaut de chaque agent (surchargeable via data/config.json)
    agent_routes: dict[str, AgentRouteConfig] = Field(default_factory=dict)

    def default_route_for(self, agent_id: str) -> AgentRouteConfig:
        """Retourne le couple (provider, model) effectif pour un agent.

        Règle de sécurité : `daily_ops` est toujours forcé sur `ollama` (100% local).
        """
        if agent_id == "daily_ops":
            custom = self.agent_routes.get("daily_ops")
            model = custom.model if (custom and custom.provider in LOCAL_PROVIDERS) else self.ollama_default_model
            return AgentRouteConfig(provider="ollama", model=model)

        if agent_id in self.agent_routes:
            return self.agent_routes[agent_id]

        # Par défaut pour les agents Obsidian : Gemini si clé présente, sinon Ollama local
        if self.gemini_api_key:
            return AgentRouteConfig(provider="gemini", model=self.gemini_default_model)
        if self.groq_api_key:
            return AgentRouteConfig(provider="groq", model=self.groq_default_model)
        if self.openrouter_api_key:
            return AgentRouteConfig(provider="openrouter", model=self.openrouter_default_model)
        return AgentRouteConfig(provider="ollama", model=self.ollama_default_model)

    def obsidian_exclude_list(self) -> list[str]:
        """Retourne la liste nettoyée des dossiers exclus du scan Obsidian."""
        return [item.strip() for item in self.obsidian_exclude_dirs.split(",") if item.strip()]

    def dev_projects_exclude_list(self) -> list[str]:
        """Retourne la liste nettoyée des dossiers exclus du scan Dev Projects."""
        return [item.strip() for item in self.dev_projects_exclude.split(",") if item.strip()]

    def load_runtime_overrides(self) -> None:
        """Charge les surcharges non-secrètes sauvegardées par l'UI dans data/config.json."""
        config_path = DATA_DIR / "config.json"
        if not config_path.exists():
            return
        raw = json.loads(config_path.read_text(encoding="utf-8"))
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
            if field_name in raw:
                setattr(self, field_name, raw[field_name])
        if "agent_routes" in raw and isinstance(raw["agent_routes"], dict):
            self.agent_routes = {
                agent_id: AgentRouteConfig.model_validate(route)
                for agent_id, route in raw["agent_routes"].items()
            }


    def running_in_docker(self) -> bool:
        """Indique si le backend tourne dans le conteneur Docker Compose."""
        return bool(self.prism_docker_obsidian_path or self.prism_docker_dev_path)

    def effective_obsidian_vault_path(self) -> str:
        """Chemin système réellement lu par Python (point de montage Docker si actif)."""
        if self.prism_docker_obsidian_path and Path(self.prism_docker_obsidian_path).is_dir():
            return self.prism_docker_obsidian_path
        return self.obsidian_vault_path

    def effective_dev_projects_path(self) -> str:
        """Chemin système réellement lu pour les projets dev (point de montage Docker si actif)."""
        if self.prism_docker_dev_path and Path(self.prism_docker_dev_path).is_dir():
            return self.prism_docker_dev_path
        return self.dev_projects_path


def get_settings() -> Settings:
    """Instancie Settings en combinant .env et data/config.json."""
    settings = Settings()
    settings.load_runtime_overrides()
    return settings
