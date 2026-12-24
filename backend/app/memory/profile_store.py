"""Gestion atomique de `knowledge_profile.json` (mémoire structurée partagée).

Ce fichier évite aux agents de relire des centaines de notes Markdown à chaque requête.
Il stocke :
- `vault_index` : index incrémental SHA-256 de chaque note Obsidian scannée.
- `concepts` : état de maîtrise de chaque notion (cycle `unexplored` -> `noted_only` ->
  `learning` -> `verified` -> `stale`).
- `dev_projects` : empreintes légères des projets de code locaux (`/Users/thomas/dev`).
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.config import DATA_DIR
from app.core.events import utc_now_iso

ConceptStatus = Literal["unexplored", "noted_only", "learning", "verified", "stale"]

STALE_AFTER_DAYS = 30
DEFAULT_PROFILE_PATH = DATA_DIR / "knowledge_profile.json"


class VaultNoteIndexEntry(BaseModel):
    """Entrée d'indexation incrémentale pour une note Markdown Obsidian."""

    sha256: str
    last_indexed_at: str = Field(default_factory=utc_now_iso)
    title: str = ""
    category: str = ""
    tags: list[str] = Field(default_factory=list)
    wikilinks: list[str] = Field(default_factory=list)
    extracted_concepts: list[str] = Field(default_factory=list)


class ConceptProfile(BaseModel):
    """État de connaissance consolidé pour un concept donné."""

    label: str
    category: str = "general"
    status: ConceptStatus = "noted_only"
    has_obsidian_notes: bool = False
    obsidian_sources: list[str] = Field(default_factory=list)
    understanding_score: int = Field(default=0, ge=0, le=5)
    last_tested_at: str | None = None
    test_count: int = 0
    identified_gaps: list[str] = Field(default_factory=list)
    key_takeaways: list[str] = Field(default_factory=list)


class DevProjectSummary(BaseModel):
    """Empreinte légère (Project Fingerprint) d'un dépôt local dans DEV_PROJECTS_PATH."""

    name: str
    path_name: str
    stack: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    has_readme: bool = False
    readme_excerpt: str = ""
    top_level_entries: list[str] = Field(default_factory=list)
    recent_commits: list[str] = Field(default_factory=list)
    last_scanned_at: str = Field(default_factory=utc_now_iso)


class KnowledgeProfile(BaseModel):
    """Schéma racine de `knowledge_profile.json`."""

    version: str = "1.0"
    updated_at: str = Field(default_factory=utc_now_iso)
    vault_index: dict[str, VaultNoteIndexEntry] = Field(default_factory=dict)
    concepts: dict[str, ConceptProfile] = Field(default_factory=dict)
    dev_projects: dict[str, DevProjectSummary] = Field(default_factory=dict)


def compute_effective_status(
    concept: ConceptProfile,
    *,
    now: datetime | None = None,
) -> ConceptStatus:
    """Calcule le statut effectif d'un concept (incluant la règle `stale` > 30 jours)."""
    if concept.status == "verified" and concept.last_tested_at:
        ref_now = now or datetime.now(timezone.utc)
        try:
            tested_at = datetime.fromisoformat(concept.last_tested_at.replace("Z", "+00:00"))
            if tested_at.tzinfo is None:
                tested_at = tested_at.replace(tzinfo=timezone.utc)
            if ref_now - tested_at > timedelta(days=STALE_AFTER_DAYS):
                return "stale"
        except ValueError:
            pass
    return concept.status


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        clean = item.strip()
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out


class ProfileStore:
    """Accès thread/crash-safe (écriture atomique) à `knowledge_profile.json`."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or DEFAULT_PROFILE_PATH

    def load(self) -> KnowledgeProfile:
        """Charge le profil depuis le disque, ou retourne un profil vierge s'il n'existe pas."""
        if not self.path.exists():
            return KnowledgeProfile()
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        return KnowledgeProfile.model_validate(raw)

    def save(self, profile: KnowledgeProfile) -> KnowledgeProfile:
        """Écrit atomiquement le profil (fichier temporaire + `os.replace`)."""
        profile.updated_at = utc_now_iso()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = profile.model_dump_json(indent=2)

        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.path.parent),
            prefix=".knowledge_profile_",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
                tmp_file.write(payload)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_name, self.path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
        return profile

    def upsert_concept_from_obsidian(
        self,
        *,
        concept_id: str,
        label: str,
        category: str,
        source_note: str,
        key_takeaways: list[str] | None = None,
        identified_gaps: list[str] | None = None,
    ) -> ConceptProfile:
        """Crée ou enrichit un concept découvert dans Obsidian sans écraser sa maîtrise.

        Règle clé : si un concept est déjà `learning` ou `verified`, un nouveau scan
        Obsidian enrichit ses sources et takeaways mais ne rétrograde jamais son `status`.
        """
        profile = self.load()
        cid = concept_id.strip().lower().replace(" ", "_")
        existing = profile.concepts.get(cid)

        if existing is None:
            concept = ConceptProfile(
                label=label.strip() or cid,
                category=category.strip().lower() or "general",
                status="noted_only",
                has_obsidian_notes=True,
                obsidian_sources=[source_note] if source_note else [],
                understanding_score=0,
                test_count=0,
                identified_gaps=_dedupe_preserve_order(identified_gaps or []),
                key_takeaways=_dedupe_preserve_order(key_takeaways or []),
            )
        else:
            merged_sources = _dedupe_preserve_order(
                existing.obsidian_sources + ([source_note] if source_note else [])
            )
            merged_takeaways = _dedupe_preserve_order(
                existing.key_takeaways + (key_takeaways or [])
            )
            merged_gaps = _dedupe_preserve_order(
                existing.identified_gaps + (identified_gaps or [])
            )
            new_status: ConceptStatus = existing.status
            if existing.status == "unexplored":
                new_status = "noted_only"

            concept = existing.model_copy(
                update={
                    "label": label.strip() or existing.label,
                    "category": category.strip().lower() or existing.category.lower(),
                    "status": new_status,
                    "has_obsidian_notes": True,
                    "obsidian_sources": merged_sources,
                    "key_takeaways": merged_takeaways,
                    "identified_gaps": merged_gaps,
                }
            )

        profile.concepts[cid] = concept
        if source_note and source_note in profile.vault_index:
            note_entry = profile.vault_index[source_note]
            note_entry.extracted_concepts = _dedupe_preserve_order(
                note_entry.extracted_concepts + [cid]
            )
        self.save(profile)
        return concept

    def update_concept_mastery(
        self,
        *,
        concept_id: str,
        understanding_score: int,
        identified_gaps: list[str] | None = None,
        key_takeaways: list[str] | None = None,
        label: str | None = None,
        category: str | None = None,
        tested_at: str | None = None,
    ) -> ConceptProfile:
        """Met à jour le niveau réel de maîtrise suite à un quiz de l'Interviewer."""
        profile = self.load()
        cid = concept_id.strip().lower().replace(" ", "_")
        existing = profile.concepts.get(cid)
        score = max(0, min(5, understanding_score))
        gaps = _dedupe_preserve_order(identified_gaps or [])
        now_iso = tested_at or utc_now_iso()

        new_status: ConceptStatus = "verified" if (score >= 4 and not gaps) else "learning"

        if existing is None:
            concept = ConceptProfile(
                label=(label or cid).strip(),
                category=(category or "general").strip(),
                status=new_status,
                has_obsidian_notes=False,
                understanding_score=score,
                last_tested_at=now_iso,
                test_count=1,
                identified_gaps=gaps,
                key_takeaways=_dedupe_preserve_order(key_takeaways or []),
            )
        else:
            concept = existing.model_copy(
                update={
                    "label": (label or existing.label).strip(),
                    "category": (category or existing.category).strip(),
                    "status": new_status,
                    "understanding_score": score,
                    "last_tested_at": now_iso,
                    "test_count": existing.test_count + 1,
                    "identified_gaps": gaps,
                    "key_takeaways": _dedupe_preserve_order(
                        existing.key_takeaways + (key_takeaways or [])
                    ),
                }
            )

        profile.concepts[cid] = concept
        self.save(profile)
        return concept

    def mark_note_indexed(self, rel_path: str, entry: VaultNoteIndexEntry) -> None:
        """Enregistre ou met à jour l'empreinte SHA-256 d'une note dans `vault_index`."""
        profile = self.load()
        profile.vault_index[rel_path] = entry
        self.save(profile)

    def prune_deleted_notes(self, existing_rel_paths: set[str]) -> list[str]:
        """Supprime de `vault_index` les notes qui n'existent plus dans le vault."""
        profile = self.load()
        removed = [p for p in profile.vault_index if p not in existing_rel_paths]
        if not removed:
            return []
        for path in removed:
            del profile.vault_index[path]
        self.save(profile)
        return removed

    def update_dev_projects(self, projects: list[DevProjectSummary]) -> dict[str, DevProjectSummary]:
        """Remplace la section `dev_projects` avec le dernier scan de `/Users/thomas/dev`."""
        profile = self.load()
        profile.dev_projects = {proj.path_name: proj for proj in projects}
        self.save(profile)
        return profile.dev_projects

    def to_compact_prompt_summary(self, *, max_concepts: int = 30) -> str:
        """Produit un résumé compact à injecter dans le system prompt du Mentor/Interviewer."""
        profile = self.load()
        lines: list[str] = [
            f"Notes Obsidian indexées : {len(profile.vault_index)}",
            f"Concepts suivis : {len(profile.concepts)}",
            f"Projets dev scannés : {len(profile.dev_projects)}",
        ]

        if profile.concepts:
            lines.append("\nConcepts connus / en cours :")
            for cid, concept in list(profile.concepts.items())[:max_concepts]:
                status = compute_effective_status(concept)
                gaps_hint = f" | lacunes: {', '.join(concept.identified_gaps[:2])}" if concept.identified_gaps else ""
                lines.append(
                    f"- {cid} ({concept.label}) : status={status}, "
                    f"score={concept.understanding_score}/5{gaps_hint}"
                )

        if profile.dev_projects:
            lines.append("\nProjets dev récents / actifs :")
            for proj in list(profile.dev_projects.values())[:12]:
                stack_str = ", ".join(proj.stack) if proj.stack else "inconnu"
                lines.append(f"- {proj.name} [{stack_str}]")

        return "\n".join(lines)
