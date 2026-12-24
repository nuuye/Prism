"""Connecteurs de sources locales pour Prism (Obsidian, Dev Projects, et plus tard Docs/Gmail)."""

from app.connectors.dev_projects import DevProjectsScanner
from app.connectors.obsidian import (
    ChangedNotesReport,
    ObsidianConnector,
    ObsidianNote,
    ObsidianNoteMeta,
    ObsidianSearchHit,
    ObsidianSecurityError,
)

__all__ = [
    "ChangedNotesReport",
    "DevProjectsScanner",
    "ObsidianConnector",
    "ObsidianNote",
    "ObsidianNoteMeta",
    "ObsidianSearchHit",
    "ObsidianSecurityError",
]
