"""Outils Obsidian, Profil de Connaissances, Roadmap IA & Projets Dev.

Enregistrés dans le `ToolRegistry` et filtrés dynamiquement par `AgentSpec.allowed_tools`
(moindres privilèges : ex. seul le Cartographe peut appeler `upsert_concept_profile`,
seul le Mentor peut appeler `draft_obsidian_note`).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.connectors.obsidian import ObsidianConnector
from app.core.tools_registry import ToolRegistry
from app.memory.profile_store import ProfileStore, compute_effective_status
from app.memory.taxonomy import Taxonomy, compute_roadmap_overview

MAX_NOTE_CONTENT_CHARS = 8000


class UpsertConceptArgs(BaseModel):
    """Contrat Pydantic strict pour la création/mise à jour d'un concept par le Cartographe."""

    concept_id: str = Field(
        description=(
            "Identifiant snake_case du concept. Utiliser de préférence un ID existant "
            "de la taxonomie IA (ex: 'llm_local_quantization', 'agent_harness_loop'), "
            "sinon créer un ID clair (ex: 'spring_boot_controllers', 'react_hooks')."
        )
    )
    label: str = Field(description="Libellé lisible du concept en français.")
    category: str = Field(
        description=(
            "Catégorie du concept (ID de catégorie de la taxonomie IA ou domaine dev "
            "comme 'frontend', 'backend', 'devops', 'python', 'cybersecurity')."
        )
    )
    source_note: str = Field(
        description="Chemin relatif exact de la note Obsidian source (ex: 'IA/Local models, General informations.md')."
    )
    key_takeaways: list[str] = Field(
        default_factory=list,
        description="2 à 5 points clés factuels tirés de la note.",
    )
    identified_gaps: list[str] = Field(
        default_factory=list,
        description=(
            "Lacunes, imprécisions ou points importants manquants repérés dans la note "
            "(optionnel, rester concis et factuel)."
        ),
    )


def register_obsidian_and_profile_tools(
    registry: ToolRegistry,
    *,
    profile_store: ProfileStore,
    taxonomy: Taxonomy,
    obsidian: ObsidianConnector | None = None,
) -> None:
    """Enregistre tous les outils liés au profil, à la roadmap, aux projets dev et à Obsidian."""

    # ------------------------------------------------------------------
    # Outils Mémoire / Taxonomie / Dev Projects (toujours disponibles)
    # ------------------------------------------------------------------

    @registry.tool(name="get_knowledge_profile")
    def get_knowledge_profile(category: str | None = None) -> dict[str, Any]:
        """Retourne le profil de connaissances actuel (concepts, statuts, scores, lacunes)."""
        profile = profile_store.load()
        concepts_out: dict[str, Any] = {}
        for cid, concept in profile.concepts.items():
            if category and concept.category.lower() != category.lower():
                continue
            data = concept.model_dump()
            data["status"] = compute_effective_status(concept)
            concepts_out[cid] = data

        return {
            "updated_at": profile.updated_at,
            "indexed_notes_count": len(profile.vault_index),
            "dev_projects_count": len(profile.dev_projects),
            "concepts_count": len(concepts_out),
            "concepts": concepts_out,
        }

    @registry.tool(name="get_roadmap_gaps")
    def get_roadmap_gaps(limit: int = 3) -> dict[str, Any]:
        """Calcule les lacunes par rapport à la taxonomie IA et les prochaines notions recommandées."""
        profile = profile_store.load()
        overview = compute_roadmap_overview(
            taxonomy,
            profile,
            recommendation_limit=max(1, min(limit, 10)),
        )
        return {
            "stats": overview.stats,
            "recommendations": [r.model_dump() for r in overview.recommendations],
            "unexplored_ids": [c.id for c in overview.concepts if c.status == "unexplored"],
            "noted_only_ids": [c.id for c in overview.concepts if c.status == "noted_only"],
            "stale_ids": [c.id for c in overview.concepts if c.status == "stale"],
        }

    @registry.tool(name="get_dev_projects")
    def get_dev_projects(query: str | None = None) -> dict[str, Any]:
        """Liste les projets de code locaux scannés (stack, dépendances, README, derniers commits)."""
        profile = profile_store.load()
        projects = list(profile.dev_projects.values())
        if query and query.strip():
            q = query.strip().lower()
            projects = [
                p
                for p in projects
                if q in p.name.lower()
                or any(q in s.lower() for s in p.stack)
                or any(q in d.lower() for d in p.dependencies)
                or q in p.readme_excerpt.lower()
            ]
        return {
            "count": len(projects),
            "projects": [p.model_dump() for p in projects],
        }

    @registry.tool(
        name="upsert_concept_profile",
        description=(
            "Enregistre ou met à jour un concept extrait d'une note Obsidian dans "
            "knowledge_profile.json sans rétrograder un concept déjà vérifié."
        ),
        args_model=UpsertConceptArgs,
    )
    def upsert_concept_profile(args: UpsertConceptArgs) -> dict[str, Any]:
        updated = profile_store.upsert_concept_from_obsidian(
            concept_id=args.concept_id,
            label=args.label,
            category=args.category,
            source_note=args.source_note,
            key_takeaways=args.key_takeaways,
            identified_gaps=args.identified_gaps,
        )
        return {"concept_id": args.concept_id, "concept": updated.model_dump()}

    # ------------------------------------------------------------------
    # Outils Obsidian (nécessitent un vault configuré)
    # ------------------------------------------------------------------

    def _require_obsidian() -> ObsidianConnector:
        if obsidian is None:
            raise RuntimeError(
                "Vault Obsidian non configuré : renseignez OBSIDIAN_VAULT_PATH dans .env "
                "ou dans les Paramètres."
            )
        return obsidian

    @registry.tool(name="list_changed_notes")
    def list_changed_notes(limit: int = 15, folder: str | None = None) -> dict[str, Any]:
        """Liste les notes Obsidian nouvelles ou modifiées depuis le dernier scan SHA-256."""
        conn = _require_obsidian()
        profile = profile_store.load()
        report = conn.list_changed_notes(profile.vault_index)
        changed = report.added + report.modified
        if folder and folder.strip():
            prefix = folder.strip().strip("/").lower()
            changed = [
                n
                for n in changed
                if n.rel_path.lower().startswith(f"{prefix}/")
                or n.category.lower() == prefix
            ]
        capped = changed[: max(1, min(limit, 50))]
        return {
            "total_changed": len(changed),
            "returned": len(capped),
            "unchanged_count": report.unchanged_count,
            "deleted_count": len(report.deleted),
            "notes": [n.model_dump() for n in capped],
        }

    @registry.tool(name="read_note")
    def read_note(rel_path: str, max_chars: int = MAX_NOTE_CONTENT_CHARS) -> dict[str, Any]:
        """Lit le contenu complet et les métadonnées (tags, wikilinks, titres) d'une note Obsidian."""
        conn = _require_obsidian()
        note = conn.read_note(rel_path)
        limit = max(500, min(max_chars, 20000))
        truncated = len(note.content) > limit
        content = note.content[:limit] + ("\n\n[... note tronquée ...]" if truncated else "")
        return {
            "rel_path": note.rel_path,
            "title": note.title,
            "category": note.category,
            "aliases": note.aliases,
            "tags": note.tags,
            "wikilinks": note.wikilinks,
            "headings": note.headings,
            "truncated": truncated,
            "content": content,
        }

    @registry.tool(name="search_obsidian_notes")
    def search_obsidian_notes(query: str, limit: int = 8) -> dict[str, Any]:
        """Recherche des notes Obsidian par mots-clés (titre, chemin, tags, contenu)."""
        conn = _require_obsidian()
        hits = conn.search_notes(query, limit=max(1, min(limit, 20)))
        return {
            "query": query,
            "count": len(hits),
            "hits": [h.model_dump() for h in hits],
        }

    @registry.tool(name="draft_obsidian_note")
    def draft_obsidian_note(
        filename: str,
        content: str,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """Crée une note brouillon UNIQUEMENT dans le dossier Inbox/ du vault Obsidian."""
        conn = _require_obsidian()
        saved_rel_path = conn.write_draft(filename, content, overwrite=overwrite)
        return {
            "saved": True,
            "rel_path": saved_rel_path,
        }
