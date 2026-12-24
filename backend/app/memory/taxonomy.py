"""Taxonomie IA (DAG `ai_roadmap_taxonomy.json`) et moteur de recommandations.

Croise le référentiel des notions IA avec `knowledge_profile.json` pour :
1. Produire la matrice visuelle du Radar IA (statut par concept + compteurs par catégorie).
2. Calculer les « 3 Prochaines Notions Recommandées » en respectant les prérequis du DAG.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from app.config import DATA_DIR
from app.memory.profile_store import (
    ConceptStatus,
    KnowledgeProfile,
    compute_effective_status,
)

DEFAULT_TAXONOMY_PATH = DATA_DIR / "ai_roadmap_taxonomy.json"
SATISFIED_PREREQ_STATUSES: frozenset[ConceptStatus] = frozenset(
    {"noted_only", "learning", "verified", "stale"}
)


class TaxonomyCategory(BaseModel):
    id: str
    label: str
    description: str = ""


class TaxonomyNode(BaseModel):
    id: str
    label: str
    category: str
    difficulty: int = Field(ge=1, le=3)
    prerequisites: list[str] = Field(default_factory=list)
    summary: str = ""


class Taxonomy(BaseModel):
    version: str = "1.0"
    categories: list[TaxonomyCategory] = Field(default_factory=list)
    concepts: list[TaxonomyNode] = Field(default_factory=list)

    def node_map(self) -> dict[str, TaxonomyNode]:
        return {node.id: node for node in self.concepts}


class RoadmapConceptView(BaseModel):
    """Un nœud de la roadmap enrichi par le profil réel de l'utilisateur."""

    id: str
    label: str
    category: str
    difficulty: int
    prerequisites: list[str]
    summary: str
    status: ConceptStatus
    has_obsidian_notes: bool = False
    obsidian_sources: list[str] = Field(default_factory=list)
    understanding_score: int = 0
    test_count: int = 0
    last_tested_at: str | None = None
    identified_gaps: list[str] = Field(default_factory=list)
    key_takeaways: list[str] = Field(default_factory=list)
    prerequisites_met: bool = False


class RecommendedConcept(BaseModel):
    """Notion prioritaire proposée dans le bloc « Prochaines notions recommandées »."""

    id: str
    label: str
    category: str
    difficulty: int
    status: ConceptStatus
    reason: str
    summary: str


class RoadmapOverview(BaseModel):
    """Réponse complète pour la Vue Radar & Mentor IA."""

    categories: list[TaxonomyCategory]
    concepts: list[RoadmapConceptView]
    recommendations: list[RecommendedConcept]
    stats: dict[ConceptStatus, int]


def load_taxonomy(path: Path | None = None) -> Taxonomy:
    """Charge et valide `ai_roadmap_taxonomy.json`."""
    target = path or DEFAULT_TAXONOMY_PATH
    raw = json.loads(target.read_text(encoding="utf-8"))
    return Taxonomy.model_validate(raw)


def compute_roadmap_overview(
    taxonomy: Taxonomy,
    profile: KnowledgeProfile,
    *,
    recommendation_limit: int = 3,
    now: datetime | None = None,
) -> RoadmapOverview:
    """Croise la taxonomie IA avec le profil utilisateur et calcule les recommandations."""
    # 1. Calculer le statut effectif de chaque nœud de la taxonomie
    effective_statuses: dict[str, ConceptStatus] = {}
    for node in taxonomy.concepts:
        prof = profile.concepts.get(node.id)
        if prof is None:
            effective_statuses[node.id] = "unexplored"
        else:
            effective_statuses[node.id] = compute_effective_status(prof, now=now)

    # 2. Construire les vues enrichies
    views: list[RoadmapConceptView] = []
    stats: dict[ConceptStatus, int] = {
        "unexplored": 0,
        "noted_only": 0,
        "learning": 0,
        "verified": 0,
        "stale": 0,
    }

    for node in taxonomy.concepts:
        status = effective_statuses[node.id]
        stats[status] += 1
        prof = profile.concepts.get(node.id)
        prereqs_met = all(
            effective_statuses.get(prereq, "unexplored") in SATISFIED_PREREQ_STATUSES
            for prereq in node.prerequisites
        )

        views.append(
            RoadmapConceptView(
                id=node.id,
                label=node.label,
                category=node.category,
                difficulty=node.difficulty,
                prerequisites=node.prerequisites,
                summary=node.summary,
                status=status,
                has_obsidian_notes=prof.has_obsidian_notes if prof else False,
                obsidian_sources=prof.obsidian_sources if prof else [],
                understanding_score=prof.understanding_score if prof else 0,
                test_count=prof.test_count if prof else 0,
                last_tested_at=prof.last_tested_at if prof else None,
                identified_gaps=prof.identified_gaps if prof else [],
                key_takeaways=prof.key_takeaways if prof else [],
                prerequisites_met=prereqs_met,
            )
        )

    # 3. Calculer les prochaines notions recommandées :
    #    - Priorité aux concepts `noted_only` (déjà notés mais jamais testés) ou `unexplored`
    #      dont les prérequis sont satisfaits, puis tri par difficulté croissante.
    candidates = [
        v for v in views if v.status in ("unexplored", "noted_only") and v.prerequisites_met
    ]
    candidates.sort(
        key=lambda v: (
            0 if v.status == "noted_only" else 1,
            v.difficulty,
            len(v.prerequisites),
            v.id,
        )
    )

    recommendations: list[RecommendedConcept] = []
    for item in candidates[:recommendation_limit]:
        if item.status == "noted_only":
            reason = (
                "Déjà présent dans tes notes Obsidian mais jamais validé en Active Recall."
            )
        elif not item.prerequisites:
            reason = "Fondamental sans prérequis : idéal pour poser les bases."
        else:
            prereq_labels = ", ".join(item.prerequisites)
            reason = f"Prérequis déjà amorcés ({prereq_labels}) — prochaine marche logique."

        recommendations.append(
            RecommendedConcept(
                id=item.id,
                label=item.label,
                category=item.category,
                difficulty=item.difficulty,
                status=item.status,
                reason=reason,
                summary=item.summary,
            )
        )

    return RoadmapOverview(
        categories=taxonomy.categories,
        concepts=views,
        recommendations=recommendations,
        stats=stats,
    )
