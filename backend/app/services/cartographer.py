"""Service d'orchestration du Cartographe (scan incrémental Obsidian + Dev Projects).

Sépare clairement :
1. Le scan déterministe des projets locaux (`run_dev_projects_scan`, 0 token).
2. Le scan Obsidian incrémental par lots bornés via `AgentRunner` :
   - `run_obsidian_scan` : exécute un lot (pratique pour les tests / API REST).
   - `stream_obsidian_scan` : enchaîne automatiquement TOUS les lots en streaming SSE
     (événements `scan_progress` + événements `AgentEvent` en direct pour l'Agent Inspector).

Règle de sûreté : une note n'est marquée dans `vault_index` qu'une fois son lot terminé
avec succès (`stopped_reason == "completed"`). En cas d'erreur provider ou d'arrêt manuel,
les lots précédents restent sauvegardés et le scan reprendra exactement où il s'est arrêté.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator
from typing import Literal

from pydantic import BaseModel, Field

from app.connectors.dev_projects import DevProjectsScanner
from app.connectors.obsidian import ObsidianConnector, ObsidianNoteMeta
from app.core.events import DoneEvent, ErrorEvent, UsageStats, format_sse
from app.core.harness import AgentRunner, TraceCallback
from app.core.providers import LLMProvider
from app.core.specs import CARTOGRAPHER_SPEC
from app.core.tools_registry import ToolRegistry
from app.memory.profile_store import (
    DevProjectSummary,
    ProfileStore,
    VaultNoteIndexEntry,
)
from app.memory.taxonomy import Taxonomy
from app.tools.obsidian_tools import register_obsidian_and_profile_tools


class ObsidianScanReport(BaseModel):
    """Résumé structuré d'un scan incrémental Obsidian."""

    total_vault_notes: int
    unchanged_notes: int
    deleted_notes: list[str] = Field(default_factory=list)
    skipped_unreadable_notes: list[str] = Field(default_factory=list)
    processed_notes: list[str] = Field(default_factory=list)
    remaining_changed_notes: int = 0
    extracted_concepts: list[str] = Field(default_factory=list)
    used_llm: bool = False
    run_id: str | None = None
    stopped_reason: str = "completed"
    error_message: str | None = None
    duration_ms: int = 0
    usage: UsageStats = Field(default_factory=UsageStats)


class ScanProgressEvent(BaseModel):
    """Événement SSE dédié à l'avancement global du scan multi-lots."""

    type: Literal["scan_progress"] = "scan_progress"
    status: Literal["running", "completed", "error"]
    batch_index: int
    total_batches: int
    processed_count: int
    total_to_process: int
    unchanged_count: int
    total_vault_notes: int
    skipped_unreadable_count: int = 0
    extracted_concepts: list[str] = Field(default_factory=list)
    current_batch_notes: list[str] = Field(default_factory=list)
    message: str | None = None


class DevProjectsScanReport(BaseModel):
    """Résumé structuré d'un scan des projets locaux."""

    projects_count: int
    projects: list[DevProjectSummary] = Field(default_factory=list)


def _format_taxonomy_hint(taxonomy: Taxonomy) -> str:
    lines = ["IDs canoniques de la taxonomie IA (à privilégier quand la note correspond) :"]
    for node in taxonomy.concepts:
        lines.append(f"- {node.id} ({node.category}) : {node.label}")
    return "\n".join(lines)


def _index_batch_notes(
    obsidian: ObsidianConnector,
    profile_store: ProfileStore,
    batch: list[ObsidianNoteMeta],
) -> list[str]:
    """Enregistre les SHA-256 + concepts associés pour un lot terminé avec succès."""
    profile = profile_store.load()
    # Retrouver tous les concept_ids qui citent chacune des notes du lot
    concepts_by_note: dict[str, list[str]] = {}
    for cid, concept in profile.concepts.items():
        for src in concept.obsidian_sources:
            concepts_by_note.setdefault(src, []).append(cid)

    extracted_in_batch: list[str] = []
    seen: set[str] = set()

    for meta in batch:
        note = obsidian.read_note(meta.rel_path)
        cids = concepts_by_note.get(meta.rel_path, [])
        for cid in cids:
            if cid not in seen:
                seen.add(cid)
                extracted_in_batch.append(cid)

        profile.vault_index[meta.rel_path] = VaultNoteIndexEntry(
            sha256=note.sha256,
            title=note.title,
            category=note.category,
            tags=note.tags,
            wikilinks=note.wikilinks,
            extracted_concepts=cids,
        )

    profile_store.save(profile)
    return extracted_in_batch


def _build_batch_prompt(batch: list[ObsidianNoteMeta]) -> str:
    notes_list_text = "\n".join(
        f"- {m.rel_path} (catégorie: {m.category})" for m in batch
    )
    return (
        "Analyse chacune des notes Obsidian suivantes en appelant `read_note`, puis "
        "enregistre les concepts techniques et IA réellement couverts avec "
        "`upsert_concept_profile` :\n"
        f"{notes_list_text}\n\n"
        "Quand toutes ces notes sont traitées, résume brièvement les concepts ajoutés ou mis à jour."
    )


def _filter_changed_notes(
    changed: list[ObsidianNoteMeta],
    folder_filter: str | None,
    excluded_notes: list[str] | None = None,
) -> list[ObsidianNoteMeta]:
    excluded_set = set(excluded_notes or [])
    filtered = [n for n in changed if n.rel_path not in excluded_set]
    if not folder_filter or not folder_filter.strip():
        return filtered
    prefix = folder_filter.strip().strip("/").lower()
    return [
        n
        for n in filtered
        if n.rel_path.lower().startswith(f"{prefix}/") or n.category.lower() == prefix
    ]


async def run_obsidian_scan(
    *,
    obsidian: ObsidianConnector,
    profile_store: ProfileStore,
    taxonomy: Taxonomy,
    provider: LLMProvider | None = None,
    max_notes: int = 8,
    folder_filter: str | None = None,
    on_trace: TraceCallback | None = None,
) -> ObsidianScanReport:
    """Exécute un lot de scan Obsidian (utilisé par l'API REST simple et les tests)."""
    profile = profile_store.load()
    diff = obsidian.list_changed_notes(profile.vault_index)

    if diff.deleted:
        remaining_paths = set(profile.vault_index.keys()) - set(diff.deleted)
        deleted = profile_store.prune_deleted_notes(remaining_paths)
    else:
        deleted = []

    changed = _filter_changed_notes(
        diff.added + diff.modified,
        folder_filter,
        profile.excluded_notes,
    )

    if not changed:
        return ObsidianScanReport(
            total_vault_notes=diff.total_notes,
            unchanged_notes=diff.unchanged_count,
            deleted_notes=deleted,
            skipped_unreadable_notes=diff.skipped_unreadable,
            processed_notes=[],
            remaining_changed_notes=0,
            used_llm=False,
        )

    if provider is None:
        _index_batch_notes(obsidian, profile_store, changed)
        return ObsidianScanReport(
            total_vault_notes=diff.total_notes,
            unchanged_notes=diff.unchanged_count,
            deleted_notes=deleted,
            skipped_unreadable_notes=diff.skipped_unreadable,
            processed_notes=[m.rel_path for m in changed],
            remaining_changed_notes=0,
            used_llm=False,
        )

    batch = changed[: max(1, max_notes)]
    remaining = max(0, len(changed) - len(batch))

    registry = ToolRegistry()
    register_obsidian_and_profile_tools(
        registry,
        profile_store=profile_store,
        taxonomy=taxonomy,
        obsidian=obsidian,
    )

    batch_spec = CARTOGRAPHER_SPEC.model_copy(
        update={"max_steps": max(CARTOGRAPHER_SPEC.max_steps, len(batch) * 3 + 2)}
    )
    runner = AgentRunner(registry, on_trace=on_trace)

    done, events = await runner.run_and_collect(
        batch_spec,
        provider,
        _build_batch_prompt(batch),
        extra_context=_format_taxonomy_hint(taxonomy),
    )

    error_event = next((e for e in events if isinstance(e, ErrorEvent)), None)
    extracted_concepts: list[str] = []
    processed_paths: list[str] = []

    # On ne marque le lot comme indexé QUE s'il a abouti sans erreur fatale
    if done.stopped_reason == "completed":
        extracted_concepts = _index_batch_notes(obsidian, profile_store, batch)
        processed_paths = [m.rel_path for m in batch]
    else:
        remaining = len(changed)

    return ObsidianScanReport(
        total_vault_notes=diff.total_notes,
        unchanged_notes=diff.unchanged_count,
        deleted_notes=deleted,
        skipped_unreadable_notes=diff.skipped_unreadable,
        processed_notes=processed_paths,
        remaining_changed_notes=remaining,
        extracted_concepts=extracted_concepts,
        used_llm=True,
        run_id=done.run_id,
        stopped_reason=done.stopped_reason,
        error_message=error_event.message if error_event else None,
        duration_ms=done.duration_ms,
        usage=done.usage,
    )


TRANSIENT_ERROR_MARKERS: tuple[str, ...] = (
    "429",
    "503",
    "unavailable",
    "high demand",
    "overloaded",
    "resource_exhausted",
    "rate limit",
    "rate_limit",
    "too many requests",
    "quota",
)
RETRY_IN_RE = re.compile(r"retry\s+(?:in|after)\s+(\d+(?:\.\d+)?)\s*s", re.IGNORECASE)
MAX_RATE_LIMIT_RETRIES = 3


def _is_retryable_provider_error(message: str | None) -> bool:
    if not message:
        return False
    low = message.lower()
    return any(marker in low for marker in TRANSIENT_ERROR_MARKERS)


def _compute_retry_wait_seconds(message: str | None, attempt: int) -> int:
    """Extrait le délai suggéré par l'API (ex: 'retry in 24.3s') ou applique un backoff."""
    if message:
        match = RETRY_IN_RE.search(message)
        if match:
            return max(5, min(120, int(float(match.group(1))) + 2))
    fallback = (15, 35, 65)
    return fallback[min(attempt - 1, len(fallback) - 1)]


def _compute_cloud_pacing_seconds(prompt_tokens: int) -> float:
    """Lisse le débit TPM/RPM sur les free tiers cloud selon les tokens input du lot."""
    return round(max(2.0, min(12.0, prompt_tokens / 4000.0)), 1)


async def stream_obsidian_scan(
    *,
    obsidian: ObsidianConnector,
    profile_store: ProfileStore,
    taxonomy: Taxonomy,
    provider: LLMProvider,
    batch_size: int = 3,
    folder_filter: str | None = None,
    on_trace: TraceCallback | None = None,
    retry_wait_override: float | None = None,
) -> AsyncIterator[str]:
    """Enchaîne automatiquement TOUS les lots de notes à scanner en streaming SSE.

    Protections anti rate-limit (TPM & RPM) :
    - Petits lots (3 notes par défaut) pour limiter l'accumulation quadratique de contexte.
    - Pacing préventif entre lots sur providers cloud (0s sur Ollama local).
    - Auto-retry (jusqu'à 3 tentatives) avec pause visible dans l'UI en cas de 429.
    """
    profile = profile_store.load()
    diff = obsidian.list_changed_notes(profile.vault_index)

    if diff.deleted:
        remaining_paths = set(profile.vault_index.keys()) - set(diff.deleted)
        profile_store.prune_deleted_notes(remaining_paths)

    changed = _filter_changed_notes(
        diff.added + diff.modified,
        folder_filter,
        profile.excluded_notes,
    )
    total_to_process = len(changed)

    if total_to_process == 0:
        evt = ScanProgressEvent(
            status="completed",
            batch_index=0,
            total_batches=0,
            processed_count=0,
            total_to_process=0,
            unchanged_count=diff.unchanged_count,
            total_vault_notes=diff.total_notes,
            skipped_unreadable_count=len(diff.skipped_unreadable),
            message="Toutes les notes de ce périmètre sont déjà à jour.",
        )
        yield _format_scan_event(evt)
        return

    step_size = max(1, min(batch_size, 10))
    batches = [changed[i : i + step_size] for i in range(0, total_to_process, step_size)]
    total_batches = len(batches)
    processed_count = 0
    all_extracted: list[str] = []
    seen_concepts: set[str] = set()

    registry = ToolRegistry()
    register_obsidian_and_profile_tools(
        registry,
        profile_store=profile_store,
        taxonomy=taxonomy,
        obsidian=obsidian,
    )
    # stream_obsidian_scan gère déjà les retries 429/503 au niveau du lot avec
    # événements `scan_progress` dédiés pour l'UI : on désactive le retry interne du runner.
    runner = AgentRunner(registry, on_trace=on_trace, transient_retry_delays=())
    taxonomy_hint = _format_taxonomy_hint(taxonomy)

    for idx, batch in enumerate(batches, start=1):
        batch_spec = CARTOGRAPHER_SPEC.model_copy(
            update={"max_steps": max(CARTOGRAPHER_SPEC.max_steps, len(batch) * 3 + 2)}
        )

        done_event: DoneEvent | None = None
        last_error: str | None = None

        for attempt in range(1, MAX_RATE_LIMIT_RETRIES + 2):
            yield _format_scan_event(
                ScanProgressEvent(
                    status="running",
                    batch_index=idx,
                    total_batches=total_batches,
                    processed_count=processed_count,
                    total_to_process=total_to_process,
                    unchanged_count=diff.unchanged_count,
                    total_vault_notes=diff.total_notes,
                    skipped_unreadable_count=len(diff.skipped_unreadable),
                    extracted_concepts=all_extracted,
                    current_batch_notes=[m.rel_path for m in batch],
                    message=(
                        f"Reprise du lot {idx}/{total_batches} (tentative {attempt})…"
                        if attempt > 1
                        else None
                    ),
                )
            )

            done_event = None
            last_error = None

            async for event in runner.run(
                batch_spec,
                provider,
                _build_batch_prompt(batch),
                extra_context=taxonomy_hint,
            ):
                if isinstance(event, ErrorEvent):
                    last_error = f"[{event.code}] {event.message}"
                elif isinstance(event, DoneEvent):
                    done_event = event
                yield format_sse(event)

            if done_event is not None and done_event.stopped_reason == "completed":
                break

            # Si c'est un rate limit (429) ou une surcharge temporaire (503), on temporise et on relance
            if _is_retryable_provider_error(last_error) and attempt <= MAX_RATE_LIMIT_RETRIES:
                wait_seconds = (
                    retry_wait_override
                    if retry_wait_override is not None
                    else float(_compute_retry_wait_seconds(last_error, attempt))
                )
                yield _format_scan_event(
                    ScanProgressEvent(
                        status="running",
                        batch_index=idx,
                        total_batches=total_batches,
                        processed_count=processed_count,
                        total_to_process=total_to_process,
                        unchanged_count=diff.unchanged_count,
                        total_vault_notes=diff.total_notes,
                        skipped_unreadable_count=len(diff.skipped_unreadable),
                        extracted_concepts=all_extracted,
                        current_batch_notes=[m.rel_path for m in batch],
                        message=(
                            f"API temporairement surchargée ou limitée — pause automatique de "
                            f"{int(wait_seconds)}s avant reprise du lot {idx}/{total_batches}…"
                        ),
                    )
                )
                await asyncio.sleep(wait_seconds)
                continue

            # Erreur non-récupérable ou retries épuisés : on arrête sans marquer ce lot
            yield _format_scan_event(
                ScanProgressEvent(
                    status="error",
                    batch_index=idx,
                    total_batches=total_batches,
                    processed_count=processed_count,
                    total_to_process=total_to_process,
                    unchanged_count=diff.unchanged_count,
                    total_vault_notes=diff.total_notes,
                    skipped_unreadable_count=len(diff.skipped_unreadable),
                    extracted_concepts=all_extracted,
                    message=(
                        last_error
                        or f"Scan interrompu au lot {idx}/{total_batches}. "
                        "Les lots précédents restent sauvegardés."
                    ),
                )
            )
            return

        # Lot réussi : persister les SHA-256 et concepts extraits
        batch_concepts = _index_batch_notes(obsidian, profile_store, batch)
        for cid in batch_concepts:
            if cid not in seen_concepts:
                seen_concepts.add(cid)
                all_extracted.append(cid)
        processed_count += len(batch)

        pacing_s = (
            0.0
            if (provider.is_local or idx == total_batches)
            else (
                retry_wait_override
                if retry_wait_override is not None
                else _compute_cloud_pacing_seconds(
                    done_event.usage.prompt_tokens if done_event else 0
                )
            )
        )

        yield _format_scan_event(
            ScanProgressEvent(
                status="completed" if idx == total_batches else "running",
                batch_index=idx,
                total_batches=total_batches,
                processed_count=processed_count,
                total_to_process=total_to_process,
                unchanged_count=diff.unchanged_count,
                total_vault_notes=diff.total_notes,
                skipped_unreadable_count=len(diff.skipped_unreadable),
                extracted_concepts=all_extracted,
                current_batch_notes=[m.rel_path for m in batch],
                message=(
                    f"Scan terminé : {processed_count} note(s) analysée(s), "
                    f"{len(all_extracted)} concept(s) extrait(s)."
                    if idx == total_batches
                    else (
                        f"Pause anti rate-limit ({pacing_s}s) avant le lot {idx + 1}/{total_batches}…"
                        if pacing_s > 0
                        else None
                    )
                ),
            )
        )

        if pacing_s > 0:
            await asyncio.sleep(pacing_s)


def _format_scan_event(evt: ScanProgressEvent) -> str:
    return f"event: {evt.type}\ndata: {json.dumps(evt.model_dump(), ensure_ascii=False)}\n\n"


def run_dev_projects_scan(
    *,
    scanner: DevProjectsScanner,
    profile_store: ProfileStore,
) -> DevProjectsScanReport:
    """Scanne les projets locaux (instantané, 0 token LLM) et met à jour le profil."""
    summaries = scanner.scan_all()
    profile_store.update_dev_projects(summaries)
    return DevProjectsScanReport(
        projects_count=len(summaries),
        projects=summaries,
    )
