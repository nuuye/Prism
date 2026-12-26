"""Outils Obsidian, Profil de Connaissances, Roadmap IA & Projets Dev.

Enregistrés dans le `ToolRegistry` et filtrés dynamiquement par `AgentSpec.allowed_tools`
(moindres privilèges : ex. seul le Cartographe peut appeler `upsert_concept_profile`,
seul le Mentor peut appeler `draft_obsidian_note`).
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from app.connectors.dev_projects import DevProjectsScanner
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
    dev_scanner: DevProjectsScanner | None = None,
) -> None:
    """Enregistre tous les outils liés au profil, à la roadmap, aux projets dev et à Obsidian."""

    # ------------------------------------------------------------------
    # Outils Mémoire / Taxonomie / Dev Projects (toujours disponibles)
    # ------------------------------------------------------------------

    @registry.tool(name="get_knowledge_profile")
    def get_knowledge_profile(
        category: str | None = None,
        query: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Retourne une vue compacte et filtrable du profil de connaissances.

        - Sans filtre : retourne les compteurs par catégorie + les concepts IA / testés.
        - Avec `category` ou `query` : retourne jusqu'à `limit` concepts détaillés correspondants.
        """
        profile = profile_store.load()
        taxonomy_ids = {node.id for node in taxonomy.concepts}
        max_items = max(1, min(limit, 40))

        categories_counts: dict[str, int] = {}
        for concept in profile.concepts.values():
            cat_key = concept.category.lower()
            categories_counts[cat_key] = categories_counts.get(cat_key, 0) + 1

        q_terms = [t.lower() for t in re.findall(r"[A-Za-zÀ-ÿ0-9_-]{2,}", query or "")]
        cat_lower = (category or "").strip().lower()

        matched: list[tuple[int, str, dict[str, Any]]] = []
        for cid, concept in profile.concepts.items():
            if cat_lower and concept.category.lower() != cat_lower:
                continue
            hit_score = 0
            if q_terms:
                haystack = " ".join(
                    [
                        cid,
                        concept.label,
                        concept.category,
                        *concept.obsidian_sources,
                        *concept.key_takeaways,
                    ]
                ).lower()
                hit_score = sum(1 for term in q_terms if term in haystack)
                if hit_score == 0:
                    continue
            elif not cat_lower:
                # Sans filtre explicite : privilégier les concepts IA et ceux déjà testés
                if cid not in taxonomy_ids and concept.test_count == 0:
                    continue

            data = concept.model_dump()
            data["status"] = compute_effective_status(concept)
            data["key_takeaways"] = data["key_takeaways"][:4]
            matched.append((hit_score, cid, data))

        matched.sort(
            key=lambda item: (
                -item[0],
                0 if item[1] in taxonomy_ids else 1,
                -int(item[2].get("test_count", 0)),
                item[1],
            )
        )
        capped = {cid: data for _score, cid, data in matched[:max_items]}

        return {
            "updated_at": profile.updated_at,
            "indexed_notes_count": len(profile.vault_index),
            "dev_projects_count": len(profile.dev_projects),
            "total_concepts_count": len(profile.concepts),
            "categories_summary": dict(
                sorted(categories_counts.items(), key=lambda kv: -kv[1])
            ),
            "returned_concepts_count": len(capped),
            "concepts": capped,
            "hint": (
                "Utilise `category` ou `query` pour inspecter d'autres domaines précis "
                "sans charger les 160+ concepts d'un coup."
                if not (cat_lower or q_terms)
                else ""
            ),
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
        all_projects = list(profile.dev_projects.values())
        available_names = sorted(p.name for p in all_projects)

        terms = [t.lower() for t in re.findall(r"[A-Za-zÀ-ÿ0-9_-]{2,}", query or "")]
        q_clean = (query or "").strip().lower()
        exact_matches = [
            p
            for p in all_projects
            if q_clean and (p.name.lower() == q_clean or p.path_name.lower() == q_clean)
        ]
        if exact_matches:
            projects = exact_matches
        elif terms:
            scored: list[tuple[int, Any]] = []
            for p in all_projects:
                name_l = p.name.lower()
                body_l = " ".join(
                    [*p.stack, *p.dependencies, p.readme_excerpt, *p.top_level_entries, *p.recent_commits]
                ).lower()
                score = 0
                for term in terms:
                    if term in name_l:
                        score += 5
                    if term in body_l:
                        score += 1
                if score > 0:
                    scored.append((score, p))
            scored.sort(key=lambda item: (-item[0], item[1].name.lower()))
            projects = [p for _s, p in scored]
        else:
            projects = all_projects

        return {
            "count": len(projects),
            "available_projects": available_names,
            "projects": [p.model_dump() for p in projects],
        }

    @registry.tool(name="read_dev_project_doc")
    def read_dev_project_doc(
        project_name: str,
        rel_path: str | None = None,
        section_query: str | None = None,
        max_chars: int = 8000,
    ) -> dict[str, Any]:
        """Lit la documentation Markdown (README.md, plan.md, etc.) d'un projet local précis.

        Utilise `section_query` (ex: 'harness', 'architecture') pour cibler directement les
        sections pertinentes d'un long document. Lecture seule, fichiers `.md` uniquement.
        """
        if dev_scanner is None:
            raise RuntimeError(
                "Dossier projets dev non configuré : renseignez DEV_PROJECTS_PATH."
            )
        return dev_scanner.read_project_doc(
            project_name,
            rel_path=rel_path,
            section_query=section_query,
            max_chars=max_chars,
        )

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
