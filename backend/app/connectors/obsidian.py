"""Connecteur sécurisé pour un vault Obsidian local (lecture + brouillons Inbox/).

Garanties de sécurité :
1. Tous les chemins sont résolus et validés contre `vault_root` (anti path-traversal & symlinks).
2. Les dossiers cachés (`.obsidian`, `.trash`) et `exclude_dirs` (ex: `backups`,
   `Pictures`, `Advanced Schema`) ne sont jamais scannés ni lus.
3. L'écriture est strictement confinée au sous-dossier `inbox_subdir` (défaut `Inbox/`).
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

import frontmatter
from pydantic import BaseModel, Field

from app.memory.profile_store import VaultNoteIndexEntry

WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]+)?\]\]")
INLINE_TAG_RE = re.compile(r"(?<!\w)#([A-Za-z][A-Za-z0-9_/-]{1,48})")
HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$", re.MULTILINE)
FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)


class ObsidianSecurityError(PermissionError):
    """Levée lorsqu'un chemin tente de sortir du vault ou d'accéder à une zone exclue."""


class ObsidianNoteMeta(BaseModel):
    """Métadonnées légères d'une note Obsidian sans son corps complet."""

    rel_path: str
    title: str
    category: str
    sha256: str
    size_bytes: int


class ObsidianNote(BaseModel):
    """Contenu parsé et métadonnées d'une note Markdown Obsidian."""

    rel_path: str
    title: str
    category: str
    sha256: str
    frontmatter: dict[str, Any] = Field(default_factory=dict)
    aliases: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    wikilinks: list[str] = Field(default_factory=list)
    headings: list[str] = Field(default_factory=list)
    content: str


class ObsidianSearchHit(BaseModel):
    """Résultat de recherche textuelle dans le vault Obsidian."""

    rel_path: str
    title: str
    category: str
    score: float
    snippet: str
    tags: list[str] = Field(default_factory=list)
    matched_terms: list[str] = Field(default_factory=list)
    missing_terms: list[str] = Field(default_factory=list)
    project_scope: str | None = None


class ChangedNotesReport(BaseModel):
    """Différentiel incrémental calculé par SHA-256 par rapport à `vault_index`."""

    added: list[ObsidianNoteMeta] = Field(default_factory=list)
    modified: list[ObsidianNoteMeta] = Field(default_factory=list)
    deleted: list[str] = Field(default_factory=list)
    skipped_unreadable: list[str] = Field(default_factory=list)
    unchanged_count: int = 0
    total_notes: int = 0


class ObsidianConnector:
    """Accès lecture-seule (hors `Inbox/`) à un vault Obsidian."""

    def __init__(
        self,
        vault_path: str | Path,
        *,
        inbox_subdir: str = "Inbox",
        exclude_dirs: list[str] | None = None,
    ) -> None:
        if not vault_path:
            raise ValueError("OBSIDIAN_VAULT_PATH n'est pas configuré.")
        self.vault_root = Path(vault_path).expanduser().resolve()
        if not self.vault_root.exists() or not self.vault_root.is_dir():
            raise FileNotFoundError(f"Vault Obsidian introuvable : {self.vault_root}")
        self.inbox_subdir = inbox_subdir.strip("/\\") or "Inbox"
        self.exclude_dirs_lower = {
            d.strip().lower() for d in (exclude_dirs or []) if d.strip()
        }

    # ------------------------------------------------------------------
    # Sécurité des chemins
    # ------------------------------------------------------------------

    def _is_excluded_rel(self, rel_path: Path) -> bool:
        for part in rel_path.parts:
            if part.startswith("."):
                return True
            if part.lower() in self.exclude_dirs_lower:
                return True
        return False

    def resolve_safe_note(self, rel_path: str) -> Path:
        """Valide qu'un chemin relatif pointe vers un `.md` autorisé dans le vault."""
        raw = Path(rel_path)
        if raw.is_absolute():
            raise ObsidianSecurityError(
                f"Chemin absolu interdit : '{rel_path}'. Utilisez un chemin relatif au vault."
            )

        candidate = (self.vault_root / raw).resolve()
        if not candidate.is_relative_to(self.vault_root):
            raise ObsidianSecurityError(
                f"Accès refusé (path traversal détecté) : '{rel_path}'."
            )

        rel_resolved = candidate.relative_to(self.vault_root)
        if self._is_excluded_rel(rel_resolved):
            raise ObsidianSecurityError(
                f"Accès refusé : '{rel_path}' appartient à un dossier exclu ou caché."
            )
        if candidate.suffix.lower() != ".md":
            raise ObsidianSecurityError(
                f"Seuls les fichiers Markdown (.md) peuvent être lus : '{rel_path}'."
            )
        if not candidate.exists() or not candidate.is_file():
            raise FileNotFoundError(f"Note Obsidian introuvable : '{rel_path}'.")

        return candidate

    # ------------------------------------------------------------------
    # Scan & lecture
    # ------------------------------------------------------------------

    def list_notes_with_skipped(self) -> tuple[list[ObsidianNoteMeta], list[str]]:
        """Liste toutes les notes `.md` lisibles avec leur SHA-256 + fichiers illisibles (ex: iCloud)."""
        notes: list[ObsidianNoteMeta] = []
        skipped: list[str] = []
        for path in sorted(self.vault_root.rglob("*.md")):
            if not path.is_file():
                continue
            try:
                resolved = path.resolve()
                if not resolved.is_relative_to(self.vault_root):
                    continue
                rel = resolved.relative_to(self.vault_root)
            except OSError:
                continue

            if self._is_excluded_rel(rel):
                continue

            rel_str = rel.as_posix()
            try:
                raw_bytes = resolved.read_bytes()
            except OSError:
                # Typiquement Errno 35 (EDEADLK) sur un fichier iCloud Drive évincé lu depuis Docker
                skipped.append(rel_str)
                continue

            sha = hashlib.sha256(raw_bytes).hexdigest()
            category = rel.parts[0] if len(rel.parts) > 1 else "Racine"

            notes.append(
                ObsidianNoteMeta(
                    rel_path=rel_str,
                    title=resolved.stem,
                    category=category,
                    sha256=sha,
                    size_bytes=len(raw_bytes),
                )
            )
        return notes, skipped

    def list_notes(self) -> list[ObsidianNoteMeta]:
        """Liste toutes les notes `.md` autorisées et lisibles du vault avec leur SHA-256."""
        notes, _ = self.list_notes_with_skipped()
        return notes

    def list_changed_notes(
        self,
        vault_index: dict[str, VaultNoteIndexEntry],
    ) -> ChangedNotesReport:
        """Compare l'état actuel du vault avec `vault_index` (scan incrémental SHA-256)."""
        current_notes, skipped = self.list_notes_with_skipped()
        current_paths = {n.rel_path for n in current_notes} | set(skipped)

        added: list[ObsidianNoteMeta] = []
        modified: list[ObsidianNoteMeta] = []
        unchanged_count = 0

        for meta in current_notes:
            indexed = vault_index.get(meta.rel_path)
            if indexed is None:
                added.append(meta)
            elif indexed.sha256 != meta.sha256:
                modified.append(meta)
            else:
                unchanged_count += 1

        deleted = sorted(path for path in vault_index if path not in current_paths)
        return ChangedNotesReport(
            added=added,
            modified=modified,
            deleted=deleted,
            skipped_unreadable=skipped,
            unchanged_count=unchanged_count,
            total_notes=len(current_notes),
        )

    def read_note(self, rel_path: str) -> ObsidianNote:
        """Lit et parse une note Markdown (frontmatter tolérant, tags, wikilinks, titres)."""
        target = self.resolve_safe_note(rel_path)
        raw_bytes = target.read_bytes()
        sha = hashlib.sha256(raw_bytes).hexdigest()
        raw_text = raw_bytes.decode("utf-8", errors="replace")

        metadata: dict[str, Any] = {}
        body = raw_text
        if raw_text.startswith("---"):
            try:
                post = frontmatter.loads(raw_text)
                metadata = dict(post.metadata or {})
                body = post.content
            except Exception:  # noqa: BLE001 — notes contenant des séparateurs `---` non YAML
                metadata = {}
                body = raw_text

        clean_for_parse = FENCED_CODE_RE.sub("", body)
        headings = [m.group(2).strip() for m in HEADING_RE.finditer(clean_for_parse)]
        wikilinks = _unique_ordered(
            m.group(1).strip() for m in WIKILINK_RE.finditer(clean_for_parse)
        )

        fm_tags = _normalize_str_list(metadata.get("tags"))
        inline_tags = [m.group(1) for m in INLINE_TAG_RE.finditer(clean_for_parse)]
        tags = _unique_ordered(t.lstrip("#") for t in (fm_tags + inline_tags))

        aliases = _normalize_str_list(metadata.get("aliases"))
        rel = target.relative_to(self.vault_root)
        category = rel.parts[0] if len(rel.parts) > 1 else "Racine"

        title = str(metadata.get("title") or "").strip()
        if not title:
            title = target.stem

        return ObsidianNote(
            rel_path=rel.as_posix(),
            title=title,
            category=category,
            sha256=sha,
            frontmatter=metadata,
            aliases=aliases,
            tags=tags,
            wikilinks=wikilinks,
            headings=headings,
            content=body.strip(),
        )

    def search_notes(self, query: str, *, limit: int = 8) -> list[ObsidianSearchHit]:
        """Recherche lexicale rapide par mots-clés sur le vault (V1 avant RAG hybride)."""
        terms = [t.lower() for t in re.findall(r"[A-Za-zÀ-ÿ0-9_-]{2,}", query)]
        if not terms:
            return []

        hits: list[ObsidianSearchHit] = []
        for meta in self.list_notes():
            try:
                note = self.read_note(meta.rel_path)
            except OSError:
                continue
            score = 0.0
            title_l = note.title.lower()
            path_l = note.rel_path.lower()
            tags_l = " ".join(note.tags + note.aliases).lower()
            headings_l = " ".join(note.headings).lower()
            content_l = note.content.lower()

            matched_terms: list[str] = []
            missing_terms: list[str] = []
            for term in terms:
                term_score = 0.0
                if term in title_l:
                    term_score += 5.0
                if term in path_l:
                    term_score += 3.0
                if term in tags_l:
                    term_score += 4.0
                if term in headings_l:
                    term_score += 2.5
                occurrences = content_l.count(term)
                if occurrences:
                    term_score += min(occurrences, 5) * 1.0
                if term_score > 0:
                    matched_terms.append(term)
                    score += term_score
                else:
                    missing_terms.append(term)

            if score > 0:
                # Pondérer par la proportion de termes couverts pour éviter qu'un seul mot
                # générique ('architecture', 'backend') ne noie les résultats pertinents.
                coverage = len(matched_terms) / len(terms)
                weighted_score = score * (0.35 + 0.65 * coverage)
                parts = Path(note.rel_path).parts
                project_scope = (
                    parts[1]
                    if len(parts) >= 3 and parts[0].lower() in ("projects", "projets")
                    else None
                )
                hits.append(
                    ObsidianSearchHit(
                        rel_path=note.rel_path,
                        title=note.title,
                        category=note.category,
                        score=round(weighted_score, 2),
                        snippet=_extract_snippet(note.content, terms),
                        tags=note.tags[:8],
                        matched_terms=matched_terms,
                        missing_terms=missing_terms,
                        project_scope=project_scope,
                    )
                )

        hits.sort(key=lambda h: (-h.score, h.rel_path))
        return hits[:limit]

    # ------------------------------------------------------------------
    # Écriture strictement confinée à Inbox/
    # ------------------------------------------------------------------

    def write_draft(
        self,
        filename: str,
        content: str,
        *,
        overwrite: bool = False,
    ) -> str:
        """Écrit une note brouillon UNIQUEMENT dans `<vault>/<inbox_subdir>/`."""
        clean_name = Path(filename.strip()).name
        if not clean_name or clean_name in (".", "..") or "/" in filename or "\\" in filename:
            raise ObsidianSecurityError(
                f"Nom de fichier invalide pour un brouillon Inbox : '{filename}'."
            )
        if not clean_name.lower().endswith(".md"):
            clean_name = f"{clean_name}.md"

        inbox_root = (self.vault_root / self.inbox_subdir).resolve()
        if not inbox_root.is_relative_to(self.vault_root):
            raise ObsidianSecurityError("Le sous-dossier Inbox sort du vault Obsidian.")

        target = (inbox_root / clean_name).resolve()
        if not target.is_relative_to(inbox_root):
            raise ObsidianSecurityError(
                f"Accès refusé : le brouillon '{filename}' sort du dossier '{self.inbox_subdir}/'."
            )

        inbox_root.mkdir(parents=True, exist_ok=True)
        if target.exists() and not overwrite:
            raise FileExistsError(
                f"Le brouillon '{self.inbox_subdir}/{clean_name}' existe déjà. "
                "Choisissez un autre nom ou activez overwrite=True."
            )

        target.write_text(content, encoding="utf-8")
        return target.relative_to(self.vault_root).as_posix()


# ---------------------------------------------------------------------------
# Utilitaires internes
# ---------------------------------------------------------------------------


def _unique_ordered(values: Any) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for v in values:
        clean = str(v).strip()
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out


def _normalize_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value).strip()]


def _extract_snippet(content: str, terms: list[str], max_chars: int = 240) -> str:
    """Extrait un court passage centré autour de la première occurrence d'un terme."""
    compact = re.sub(r"\s+", " ", content).strip()
    if not compact:
        return ""
    lower = compact.lower()
    best_idx = -1
    for term in terms:
        idx = lower.find(term)
        if idx != -1 and (best_idx == -1 or idx < best_idx):
            best_idx = idx
    if best_idx == -1:
        return compact[:max_chars] + ("…" if len(compact) > max_chars else "")

    start = max(0, best_idx - 60)
    end = min(len(compact), start + max_chars)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(compact) else ""
    return f"{prefix}{compact[start:end]}{suffix}"
