"""Scanner léger de « fiches projets » pour `/Users/thomas/dev`.

Objectif : donner au Mentor et à l'Interviewer une vision fidèle de ce que
l'utilisateur a réellement codé (stack, dépendances, README, derniers commits)
SANS jamais indexer de code source complet ni lire de secrets.

Garanties de sécurité :
- Ignore les fichiers isolés à la racine (configs, vidéos, images).
- Ignore les dossiers exclus + tout dossier contenant `backup` ou `certificat`.
- Ne lit JAMAIS de fichiers `.env*`, clés privées, certificats ou credentials.
"""

from __future__ import annotations

import json
import re
import subprocess
import tomllib
from pathlib import Path

from app.core.events import utc_now_iso
from app.memory.profile_store import DevProjectSummary

IGNORED_SUBDIRS: frozenset[str] = frozenset(
    {
        "node_modules",
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "dist",
        "build",
        "target",
        ".next",
        ".nuxt",
        ".idea",
        ".vscode",
        "coverage",
        ".pytest_cache",
    }
)

SENSITIVE_NAME_PATTERNS: tuple[str, ...] = (
    ".env",
    ".pem",
    ".key",
    ".p12",
    ".crt",
    "secret",
    "credential",
    "id_rsa",
)

MAX_README_CHARS = 900
MAX_TOP_LEVEL_ENTRIES = 20
MAX_DEPENDENCIES = 25


class DevProjectsScanner:
    """Produit des empreintes légères (`DevProjectSummary`) des dépôts locaux."""

    def __init__(
        self,
        projects_path: str | Path,
        *,
        exclude_names: list[str] | None = None,
    ) -> None:
        if not projects_path:
            raise ValueError("DEV_PROJECTS_PATH n'est pas configuré.")
        self.projects_root = Path(projects_path).expanduser().resolve()
        if not self.projects_root.exists() or not self.projects_root.is_dir():
            raise FileNotFoundError(f"Dossier projets dev introuvable : {self.projects_root}")
        self.exclude_lower = {
            name.strip().lower() for name in (exclude_names or []) if name.strip()
        }

    def _is_excluded_project(self, folder_name: str) -> bool:
        low = folder_name.lower()
        if folder_name.startswith("."):
            return True
        if low in self.exclude_lower:
            return True
        if "backup" in low or "certificat" in low:
            return True
        return False

    def scan_all(self) -> list[DevProjectSummary]:
        """Scanne tous les projets de premier niveau autorisés."""
        summaries: list[DevProjectSummary] = []
        for entry in sorted(self.projects_root.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_dir():
                continue
            if self._is_excluded_project(entry.name):
                continue
            resolved = entry.resolve()
            if not resolved.is_relative_to(self.projects_root):
                continue
            summaries.append(self.scan_project(resolved))
        return summaries

    def scan_project(self, project_dir: Path) -> DevProjectSummary:
        """Extrait l'empreinte technique d'un projet individuel."""
        stack: list[str] = []
        dependencies: list[str] = []

        # 1. Inspecter les manifestes (à la racine ou dans backend/ / frontend/)
        manifest_dirs = [project_dir]
        for sub in ("backend", "frontend", "server", "client", "app"):
            candidate = project_dir / sub
            if candidate.is_dir():
                manifest_dirs.append(candidate)

        for folder in manifest_dirs:
            _inspect_package_json(folder / "package.json", stack, dependencies)
            _inspect_pyproject(folder / "pyproject.toml", stack, dependencies)
            _inspect_requirements(folder / "requirements.txt", stack, dependencies)
            _inspect_java_manifests(folder, stack, dependencies)
            _inspect_cargo(folder / "Cargo.toml", stack, dependencies)
            if (folder / "Dockerfile").is_file() or (folder / "docker-compose.yml").is_file():
                _add_unique(stack, "Docker")

        # 2. README éventuel (borné en taille)
        has_readme = False
        readme_excerpt = ""
        for readme_name in ("README.md", "readme.md", "Readme.md", "PLAN.md", "plan.md"):
            readme_file = project_dir / readme_name
            if readme_file.is_file():
                has_readme = True
                raw = readme_file.read_text(encoding="utf-8", errors="replace").strip()
                readme_excerpt = raw[:MAX_README_CHARS]
                if len(raw) > MAX_README_CHARS:
                    readme_excerpt += "…"
                break

        # 3. Arborescence superficielle sécurisée (jamais de fichiers sensibles)
        top_entries: list[str] = []
        for child in sorted(project_dir.iterdir(), key=lambda p: p.name.lower()):
            if child.name in IGNORED_SUBDIRS or child.name.startswith("."):
                continue
            if _looks_sensitive(child.name):
                continue
            label = f"{child.name}/" if child.is_dir() else child.name
            top_entries.append(label)
            if len(top_entries) >= MAX_TOP_LEVEL_ENTRIES:
                break

        # 4. 5 derniers commits Git si dépôt initialisé
        recent_commits = _read_recent_commits(project_dir)

        return DevProjectSummary(
            name=project_dir.name,
            path_name=project_dir.name,
            stack=stack,
            dependencies=dependencies[:MAX_DEPENDENCIES],
            has_readme=has_readme,
            readme_excerpt=readme_excerpt,
            top_level_entries=top_entries,
            recent_commits=recent_commits,
            last_scanned_at=utc_now_iso(),
        )

    def read_project_doc(
        self,
        project_name: str,
        *,
        rel_path: str | None = None,
        section_query: str | None = None,
        max_chars: int = 8000,
    ) -> dict[str, object]:
        """Lit en lecture seule un fichier Markdown de documentation d'un projet local.

        Sécurité stricte :
        - Projet obligatoirement non exclu et contenu sous `projects_root`.
        - Uniquement des fichiers `.md` (jamais de `.env`, clés, configs ou code sensible).
        - Si `section_query` est fourni, extrait en priorité les sections Markdown correspondantes.
        """
        clean_project = project_name.strip()
        if not clean_project or "/" in clean_project or "\\" in clean_project:
            raise ValueError(f"Nom de projet invalide : '{project_name}'.")

        # Résolution tolérante à la casse parmi les dossiers autorisés
        project_dir: Path | None = None
        for entry in self.projects_root.iterdir():
            if not entry.is_dir() or self._is_excluded_project(entry.name):
                continue
            if entry.name.lower() == clean_project.lower():
                resolved = entry.resolve()
                if resolved.is_relative_to(self.projects_root):
                    project_dir = resolved
                break
        if project_dir is None:
            raise FileNotFoundError(f"Projet local introuvable ou exclu : '{project_name}'.")

        target: Path | None = None
        if rel_path and rel_path.strip():
            candidate = (project_dir / rel_path.strip()).resolve()
            if not candidate.is_relative_to(project_dir):
                raise PermissionError("Chemin hors du dossier du projet refusé.")
            if candidate.suffix.lower() != ".md":
                raise PermissionError("Seuls les fichiers Markdown (.md) peuvent être lus.")
            if _looks_sensitive(candidate.name):
                raise PermissionError("Fichier sensible refusé.")
            if not candidate.is_file():
                raise FileNotFoundError(
                    f"Documentation '{rel_path}' introuvable dans le projet '{project_dir.name}'."
                )
            target = candidate
        else:
            files_by_lower = {
                p.name.lower(): p
                for p in project_dir.iterdir()
                if p.is_file() and p.suffix.lower() == ".md" and not _looks_sensitive(p.name)
            }
            for default_name in ("readme.md", "plan.md"):
                cand = files_by_lower.get(default_name)
                if cand is not None:
                    resolved_cand = cand.resolve()
                    if resolved_cand.is_relative_to(project_dir):
                        target = resolved_cand
                        break

        if target is None:
            available_md = sorted(
                p.name
                for p in project_dir.iterdir()
                if p.is_file() and p.suffix.lower() == ".md" and not _looks_sensitive(p.name)
            )
            return {
                "project": project_dir.name,
                "found": False,
                "available_docs": available_md,
                "content": "",
            }

        raw = target.read_text(encoding="utf-8", errors="replace").strip()
        headings = [
            m.group(2).strip()
            for m in re.finditer(r"^(#{1,4})\s+(.+?)\s*$", raw, re.MULTILINE)
        ]

        limit = max(1000, min(max_chars, 16000))
        content = raw
        if section_query and section_query.strip():
            q_terms = [
                t.lower() for t in re.findall(r"[A-Za-zÀ-ÿ0-9_-]{2,}", section_query)
            ]
            # Découper par titres de niveau 1-3 et sélectionner les sections qui matchent
            sections = re.split(r"(?m)(?=^#{1,3}\s+)", raw)
            matched_sections: list[tuple[int, str]] = []
            for sec in sections:
                sec_l = sec.lower()
                hits = sum(1 for t in q_terms if t in sec_l)
                if hits > 0:
                    matched_sections.append((hits, sec.strip()))
            if matched_sections:
                matched_sections.sort(key=lambda item: -item[0])
                selected_parts: list[str] = []
                total_len = 0
                for _hits, sec_text in matched_sections:
                    if total_len + len(sec_text) > limit and selected_parts:
                        break
                    selected_parts.append(sec_text)
                    total_len += len(sec_text)
                content = "\n\n---\n\n".join(selected_parts)

        truncated = len(content) > limit
        if truncated:
            content = content[:limit] + "\n\n[... documentation tronquée ...]"

        return {
            "project": project_dir.name,
            "found": True,
            "doc_path": target.relative_to(project_dir).as_posix(),
            "headings": headings[:40],
            "truncated": truncated,
            "content": content,
        }


def _add_unique(target: list[str], value: str) -> None:
    clean = value.strip()
    if clean and clean not in target:
        target.append(clean)


def _looks_sensitive(filename: str) -> bool:
    low = filename.lower()
    return any(pattern in low for pattern in SENSITIVE_NAME_PATTERNS)


def _inspect_package_json(path: Path, stack: list[str], deps: list[str]) -> None:
    if not path.is_file():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except json.JSONDecodeError:
        return

    _add_unique(stack, "Node.js / JS")
    all_deps: dict[str, str] = {}
    for key in ("dependencies", "devDependencies"):
        section = data.get(key)
        if isinstance(section, dict):
            all_deps.update(section)

    if "typescript" in all_deps:
        _add_unique(stack, "TypeScript")
    if "react" in all_deps:
        _add_unique(stack, "React")
    if "next" in all_deps:
        _add_unique(stack, "Next.js")
    if "vite" in all_deps:
        _add_unique(stack, "Vite")
    if "tailwindcss" in all_deps:
        _add_unique(stack, "Tailwind CSS")
    if "express" in all_deps:
        _add_unique(stack, "Express")
    if "obsidian" in all_deps:
        _add_unique(stack, "Obsidian Plugin")

    for dep_name in sorted(all_deps.keys()):
        _add_unique(deps, dep_name)


def _inspect_pyproject(path: Path, stack: list[str], deps: list[str]) -> None:
    if not path.is_file():
        return
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8", errors="replace"))
    except tomllib.TOMLDecodeError:
        return

    _add_unique(stack, "Python")
    raw_deps = data.get("project", {}).get("dependencies", [])
    if isinstance(raw_deps, list):
        for item in raw_deps:
            pkg = re.split(r"[<>=!~;\[\s]", str(item), maxsplit=1)[0].strip()
            if pkg:
                _add_unique(deps, pkg)
                low = pkg.lower()
                if low == "fastapi":
                    _add_unique(stack, "FastAPI")
                elif low == "pydantic":
                    _add_unique(stack, "Pydantic")
                elif low == "google-genai":
                    _add_unique(stack, "Gemini SDK")


def _inspect_requirements(path: Path, stack: list[str], deps: list[str]) -> None:
    if not path.is_file():
        return
    _add_unique(stack, "Python")
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        clean = line.strip()
        if not clean or clean.startswith("#"):
            continue
        pkg = re.split(r"[<>=!~;\[\s]", clean, maxsplit=1)[0].strip()
        if pkg:
            _add_unique(deps, pkg)


def _inspect_java_manifests(folder: Path, stack: list[str], deps: list[str]) -> None:
    pom = folder / "pom.xml"
    gradle = folder / "build.gradle"
    for manifest in (pom, gradle):
        if not manifest.is_file():
            continue
        _add_unique(stack, "Java")
        text = manifest.read_text(encoding="utf-8", errors="replace").lower()
        if "spring-boot" in text or "springframework" in text:
            _add_unique(stack, "Spring Boot")
            _add_unique(deps, "spring-boot")


def _inspect_cargo(path: Path, stack: list[str], deps: list[str]) -> None:
    if not path.is_file():
        return
    _add_unique(stack, "Rust")
    text = path.read_text(encoding="utf-8", errors="replace").lower()
    if "tauri" in text:
        _add_unique(stack, "Tauri")
        _add_unique(deps, "tauri")


def _read_recent_commits(project_dir: Path, limit: int = 5) -> list[str]:
    if not (project_dir / ".git").exists():
        return []
    try:
        proc = subprocess.run(
            ["git", "log", f"-n{limit}", "--format=%cs %s"],
            cwd=str(project_dir),
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode != 0:
            return []
        return [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError):
        return []
