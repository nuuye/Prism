"""Tests unitaires pour `ProfileStore` et le moteur de taxonomie IA (`taxonomy.py`)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.memory.profile_store import (
    DevProjectSummary,
    ProfileStore,
    compute_effective_status,
)
from app.memory.taxonomy import compute_roadmap_overview, load_taxonomy


def test_profile_store_atomic_persistence_and_no_downgrade(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "knowledge_profile.json")

    # 1. Profil vierge au départ
    initial = store.load()
    assert initial.concepts == {}
    assert initial.vault_index == {}

    # 2. Découverte par Obsidian -> statut `noted_only`
    c1 = store.upsert_concept_from_obsidian(
        concept_id="llm_local_quantization",
        label="Modèles Locaux & Quantification",
        category="llm_fundamentals",
        source_note="IA/Local models, General informations.md",
        key_takeaways=["Q4 ~8-9 Go pour 14B"],
    )
    assert c1.status == "noted_only"
    assert c1.has_obsidian_notes is True

    # 3. Validation par l'Interviewer -> statut `verified`
    c2 = store.update_concept_mastery(
        concept_id="llm_local_quantization",
        understanding_score=5,
        identified_gaps=[],
        tested_at="2026-12-20T10:00:00+00:00",
    )
    assert c2.status == "verified"
    assert c2.test_count == 1

    # 4. Un re-scan Obsidian NE DOIT PAS rétrograder `verified` en `noted_only`
    c3 = store.upsert_concept_from_obsidian(
        concept_id="llm_local_quantization",
        label="Modèles Locaux & Quantification",
        category="llm_fundamentals",
        source_note="IA/Ollama tips.md",
        key_takeaways=["GGUF supporte Q4_K_M et Q6_K"],
    )
    assert c3.status == "verified"
    assert len(c3.obsidian_sources) == 2
    assert len(c3.key_takeaways) == 2


def test_stale_status_after_30_days(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "knowledge_profile.json")
    tested_at = datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc)
    concept = store.update_concept_mastery(
        concept_id="agent_harness_loop",
        understanding_score=4,
        identified_gaps=[],
        tested_at=tested_at.isoformat(),
    )

    assert compute_effective_status(concept, now=tested_at + timedelta(days=10)) == "verified"
    assert compute_effective_status(concept, now=tested_at + timedelta(days=31)) == "stale"


def test_taxonomy_loading_and_dag_recommendations(tmp_path: Path) -> None:
    taxonomy = load_taxonomy()
    assert len(taxonomy.categories) == 6
    assert len(taxonomy.concepts) >= 15

    store = ProfileStore(tmp_path / "knowledge_profile.json")
    # Profil vide : seules les notions sans prérequis doivent être recommandées
    overview_empty = compute_roadmap_overview(taxonomy, store.load(), recommendation_limit=3)
    assert overview_empty.stats["unexplored"] == len(taxonomy.concepts)
    assert len(overview_empty.recommendations) == 2  # llm_tokens_context & llm_local_quantization
    assert {r.id for r in overview_empty.recommendations} == {
        "llm_tokens_context",
        "llm_local_quantization",
    }

    # On ajoute une note Obsidian sur `llm_tokens_context` et `llm_local_quantization`
    store.upsert_concept_from_obsidian(
        concept_id="llm_tokens_context",
        label="Tokens & Contexte",
        category="llm_fundamentals",
        source_note="IA/tokens.md",
    )
    store.update_concept_mastery(
        concept_id="llm_local_quantization",
        understanding_score=5,
        identified_gaps=[],
    )

    overview_progressed = compute_roadmap_overview(taxonomy, store.load(), recommendation_limit=3)
    rec_ids = [r.id for r in overview_progressed.recommendations]
    # `llm_tokens_context` est `noted_only` -> prioritaire pour validation Active Recall
    assert rec_ids[0] == "llm_tokens_context"
    # Les notions dépendant de `llm_tokens_context` sont maintenant débloquées !
    assert any(
        cid in rec_ids
        for cid in ("llm_structured_outputs", "rag_chunking_embeddings", "llm_reasoning_thinking")
    )


def test_compact_prompt_summary_includes_projects(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "knowledge_profile.json")
    store.update_dev_projects(
        [
            DevProjectSummary(
                name="Prism",
                path_name="Prism",
                stack=["Python", "FastAPI", "React"],
            )
        ]
    )
    summary = store.to_compact_prompt_summary()
    assert "Projets dev scannés : 1" in summary
    assert "Prism [Python, FastAPI, React]" in summary


async def test_get_knowledge_profile_tool_stays_compact_and_supports_query(tmp_path: Path) -> None:
    from app.core.tools_registry import ToolRegistry
    from app.tools.obsidian_tools import register_obsidian_and_profile_tools

    store = ProfileStore(tmp_path / "knowledge_profile.json")
    taxonomy = load_taxonomy()

    # Peupler 40 concepts hors IA + 1 concept IA de la taxonomie
    for idx in range(40):
        store.upsert_concept_from_obsidian(
            concept_id=f"linux_cmd_{idx}",
            label=f"Commande Linux {idx}",
            category="linux",
            source_note=f"Linux/cmd_{idx}.md",
            key_takeaways=[f"Détail {idx}"],
        )
    store.upsert_concept_from_obsidian(
        concept_id="llm_local_quantization",
        label="Modèles Locaux & Quantification",
        category="llm_fundamentals",
        source_note="IA/Local models.md",
        key_takeaways=["Q4 vs FP16"],
    )

    registry = ToolRegistry()
    register_obsidian_and_profile_tools(registry, profile_store=store, taxonomy=taxonomy)

    # Sans filtre : uniquement les concepts IA / testés + résumé des catégories
    res_default = await registry.execute("get_knowledge_profile", {})
    assert res_default.ok is True
    assert res_default.output["total_concepts_count"] == 41
    assert res_default.output["categories_summary"]["linux"] == 40
    assert list(res_default.output["concepts"].keys()) == ["llm_local_quantization"]

    # Avec filtre `query` : retrouve précisément le concept ciblé
    res_query = await registry.execute("get_knowledge_profile", {"query": "cmd_12"})
    assert res_query.ok is True
    assert list(res_query.output["concepts"].keys()) == ["linux_cmd_12"]

    # Filtre multi-mots sur `get_dev_projects` (ex: 'Prism harness agent' doit trouver 'Prism')
    store.update_dev_projects(
        [
            DevProjectSummary(
                name="Prism",
                path_name="Prism",
                stack=["Python", "FastAPI", "React"],
                readme_excerpt="Second Brain multi-agents avec Agent Harness.",
            )
        ]
    )
    res_proj = await registry.execute("get_dev_projects", {"query": "Prism harness agent"})
    assert res_proj.ok is True
    assert res_proj.output["count"] == 1
    assert res_proj.output["projects"][0]["name"] == "Prism"
