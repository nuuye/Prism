"""Test d'intégration du Cartographe (Obsidian -> AgentRunner -> knowledge_profile.json)."""

from __future__ import annotations

import json
from pathlib import Path

from app.connectors.obsidian import ObsidianConnector
from app.core.events import LLMChunk, ToolCall, UsageStats
from app.core.providers import ProviderError
from app.memory.profile_store import ProfileStore
from app.memory.taxonomy import load_taxonomy
from app.services.cartographer import run_obsidian_scan, stream_obsidian_scan
from tests.test_harness import MockLLMProvider


async def test_cartographer_scan_end_to_end_with_mock_llm(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    (vault / "IA").mkdir(parents=True)
    (vault / "IA" / "Local models.md").write_text(
        "# Modèles locaux\nOllama Q4_K_M et quantification FP16 vs Q4.\n",
        encoding="utf-8",
    )

    obsidian = ObsidianConnector(vault)
    store = ProfileStore(tmp_path / "knowledge_profile.json")
    taxonomy = load_taxonomy()

    mock_provider = MockLLMProvider(
        turns=[
            # Tour 1 : le Cartographe lit la note modifiée
            [
                LLMChunk(
                    kind="tool_call",
                    tool_call=ToolCall(
                        id="c1",
                        name="read_note",
                        arguments={"rel_path": "IA/Local models.md"},
                    ),
                )
            ],
            # Tour 2 : le Cartographe enregistre le concept sur l'ID canonique de la taxonomie
            [
                LLMChunk(
                    kind="tool_call",
                    tool_call=ToolCall(
                        id="c2",
                        name="upsert_concept_profile",
                        arguments={
                            "concept_id": "llm_local_quantization",
                            "label": "Modèles Locaux, Poids & Quantification",
                            "category": "llm_fundamentals",
                            "source_note": "IA/Local models.md",
                            "key_takeaways": ["Quantification Q4 vs FP16 avec Ollama"],
                        },
                    ),
                )
            ],
            # Tour 3 : résumé final
            [
                LLMChunk(kind="text", delta="1 note analysée, 1 concept enregistré."),
                LLMChunk(
                    kind="usage",
                    usage=UsageStats(prompt_tokens=100, completion_tokens=20, total_tokens=120),
                ),
            ],
        ]
    )

    report = await run_obsidian_scan(
        obsidian=obsidian,
        profile_store=store,
        taxonomy=taxonomy,
        provider=mock_provider,
        max_notes=5,
    )

    assert report.used_llm is True
    assert report.stopped_reason == "completed"
    assert report.processed_notes == ["IA/Local models.md"]
    assert report.extracted_concepts == ["llm_local_quantization"]
    assert report.remaining_changed_notes == 0
    assert report.usage.total_tokens == 120

    # Vérifier la persistance dans knowledge_profile.json
    profile = store.load()
    assert "IA/Local models.md" in profile.vault_index
    assert profile.vault_index["IA/Local models.md"].extracted_concepts == ["llm_local_quantization"]
    assert "llm_local_quantization" in profile.concepts
    assert profile.concepts["llm_local_quantization"].status == "noted_only"

    # Un second scan immédiat doit détecter 0 note modifiée et faire 0 appel LLM !
    report_2 = await run_obsidian_scan(
        obsidian=obsidian,
        profile_store=store,
        taxonomy=taxonomy,
        provider=mock_provider,
        max_notes=5,
    )
    assert report_2.processed_notes == []
    assert report_2.unchanged_notes == 1
    assert report_2.used_llm is False


async def test_stream_obsidian_scan_retries_automatically_on_429(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    (vault / "IA").mkdir(parents=True)
    (vault / "IA" / "note1.md").write_text("# Note 1\nTokens et contexte.\n", encoding="utf-8")

    obsidian = ObsidianConnector(vault)
    store = ProfileStore(tmp_path / "knowledge_profile.json")
    taxonomy = load_taxonomy()

    flaky_provider = MockLLMProvider(
        turns=[
            # 1re tentative -> 429 rate limit
            ProviderError("429 RESOURCE_EXHAUSTED: Please retry in 12s"),
            # 2e tentative après pause -> succès
            [
                LLMChunk(
                    kind="tool_call",
                    tool_call=ToolCall(
                        id="c1",
                        name="upsert_concept_profile",
                        arguments={
                            "concept_id": "llm_tokens_context",
                            "label": "Tokens & Contexte",
                            "category": "llm_fundamentals",
                            "source_note": "IA/note1.md",
                            "key_takeaways": ["BPE tokenization"],
                        },
                    ),
                )
            ],
            [LLMChunk(kind="text", delta="Terminé.")],
        ]
    )

    progress_events: list[dict] = []
    async for raw_frame in stream_obsidian_scan(
        obsidian=obsidian,
        profile_store=store,
        taxonomy=taxonomy,
        provider=flaky_provider,
        batch_size=3,
        retry_wait_override=0.01,
    ):
        if raw_frame.startswith("event: scan_progress"):
            data_line = [l for l in raw_frame.splitlines() if l.startswith("data:")][0]
            progress_events.append(json.loads(data_line[5:].strip()))

    assert any("pause automatique" in (e.get("message") or "") for e in progress_events)
    assert progress_events[-1]["status"] == "completed"
    assert progress_events[-1]["processed_count"] == 1
    assert "llm_tokens_context" in store.load().concepts
