"""Tests unitaires des connecteurs Obsidian (sécurité, parsing, incrémental) et DevProjects."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.connectors.dev_projects import DevProjectsScanner
from app.connectors.obsidian import ObsidianConnector, ObsidianSecurityError
from app.memory.profile_store import VaultNoteIndexEntry


def _make_sample_vault(tmp_path: Path) -> Path:
    vault = tmp_path / "code vault"
    (vault / "IA").mkdir(parents=True)
    (vault / "Python").mkdir(parents=True)
    (vault / "Frontend").mkdir(parents=True)
    (vault / "backups").mkdir(parents=True)
    (vault / "Advanced Schema").mkdir(parents=True)
    (vault / ".obsidian").mkdir(parents=True)

    (vault / "IA" / "Local models.md").write_text(
        "# Modèles Locaux\n\nOllama utilise [[Quantification]] en #ollama #q4.\n"
        "```python\n# not_a_tag\n```\n",
        encoding="utf-8",
    )
    (vault / "Python" / "python-self.md").write_text(
        "---\naliases:\n  - Python\n  - OOP\ntags:\n  - python\n---\n"
        "## #self\n\n`self` référence l'instance courante.\n",
        encoding="utf-8",
    )
    # Note style export Discord avec séparateur `---` (sans YAML frontmatter)
    (vault / "Frontend" / "hooks.md").write_text(
        "## #hooks — exported\n\n---\n\n**Nuye** · 01:57\nUseContext et useCallback.\n",
        encoding="utf-8",
    )
    # Fichiers qui DOIVENT être exclus
    (vault / "backups" / "old_backup.md").write_text("doublon", encoding="utf-8")
    (vault / "Advanced Schema" / "entretien.md").write_text("confidentiel", encoding="utf-8")
    (vault / ".obsidian" / "workspace.md").write_text("interne", encoding="utf-8")
    return vault


def test_obsidian_excludes_hidden_and_configured_dirs(tmp_path: Path) -> None:
    vault = _make_sample_vault(tmp_path)
    conn = ObsidianConnector(
        vault,
        exclude_dirs=["backups", "Pictures", "Advanced Schema"],
    )

    notes = conn.list_notes()
    paths = [n.rel_path for n in notes]
    assert paths == [
        "Frontend/hooks.md",
        "IA/Local models.md",
        "Python/python-self.md",
    ]


def test_obsidian_parsing_frontmatter_tags_wikilinks_and_discord_exports(tmp_path: Path) -> None:
    vault = _make_sample_vault(tmp_path)
    conn = ObsidianConnector(vault, exclude_dirs=["backups", "Advanced Schema"])

    ia_note = conn.read_note("IA/Local models.md")
    assert ia_note.category == "IA"
    assert ia_note.wikilinks == ["Quantification"]
    assert "ollama" in ia_note.tags
    assert "not_a_tag" not in ia_note.tags  # ignoré car dans un bloc de code !

    py_note = conn.read_note("Python/python-self.md")
    assert py_note.aliases == ["Python", "OOP"]
    assert "python" in py_note.tags
    assert "self" in py_note.tags

    hooks_note = conn.read_note("Frontend/hooks.md")
    assert hooks_note.frontmatter == {}
    assert "UseContext" in hooks_note.content


def test_obsidian_security_blocks_path_traversal_and_excluded_dirs(tmp_path: Path) -> None:
    vault = _make_sample_vault(tmp_path)
    outside = tmp_path / "secret.md"
    outside.write_text("TOP SECRET", encoding="utf-8")

    # Symlink malveillant pointant hors du vault
    (vault / "IA" / "escape.md").symlink_to(outside)

    conn = ObsidianConnector(vault, exclude_dirs=["backups", "Advanced Schema"])

    with pytest.raises(ObsidianSecurityError):
        conn.read_note("../secret.md")

    with pytest.raises(ObsidianSecurityError):
        conn.read_note(str(outside))

    with pytest.raises(ObsidianSecurityError):
        conn.read_note("IA/escape.md")

    with pytest.raises(ObsidianSecurityError):
        conn.read_note("Advanced Schema/entretien.md")

    with pytest.raises(ObsidianSecurityError):
        conn.read_note("backups/old_backup.md")


def test_obsidian_incremental_sha256_diff_and_search(tmp_path: Path) -> None:
    vault = _make_sample_vault(tmp_path)
    conn = ObsidianConnector(vault, exclude_dirs=["backups", "Advanced Schema"])

    notes = conn.list_notes()
    index = {
        n.rel_path: VaultNoteIndexEntry(sha256=n.sha256, title=n.title, category=n.category)
        for n in notes
    }
    index["Old/deleted.md"] = VaultNoteIndexEntry(sha256="deadbeef")

    # Modifier une note et en ajouter une nouvelle
    (vault / "IA" / "Local models.md").write_text("Contenu mis à jour Ollama Q6", encoding="utf-8")
    (vault / "IA" / "MCP.md").write_text("# Model Context Protocol\nMCP stdio", encoding="utf-8")

    diff = conn.list_changed_notes(index)
    assert [n.rel_path for n in diff.added] == ["IA/MCP.md"]
    assert [n.rel_path for n in diff.modified] == ["IA/Local models.md"]
    assert diff.deleted == ["Old/deleted.md"]
    assert diff.unchanged_count == 2

    hits = conn.search_notes("Model Context Protocol")
    assert len(hits) >= 1
    assert hits[0].rel_path == "IA/MCP.md"


def test_obsidian_write_draft_confined_to_inbox(tmp_path: Path) -> None:
    vault = _make_sample_vault(tmp_path)
    conn = ObsidianConnector(vault, inbox_subdir="Inbox")

    rel = conn.write_draft("fiche-mcp", "# MCP\nBrouillon généré.")
    assert rel == "Inbox/fiche-mcp.md"
    assert (vault / "Inbox" / "fiche-mcp.md").exists()

    # Refus d'écrasement par défaut
    with pytest.raises(FileExistsError):
        conn.write_draft("fiche-mcp.md", "autre contenu")

    # Refus de sortie d'Inbox/
    with pytest.raises(ObsidianSecurityError):
        conn.write_draft("../IA/hack.md", "interdit")


def test_dev_projects_scanner_extracts_stack_and_hides_secrets(tmp_path: Path) -> None:
    dev_root = tmp_path / "dev"
    dev_root.mkdir()

    # Fichier isolé à la racine -> doit être ignoré
    (dev_root / "nginx_config").write_text("server {}", encoding="utf-8")

    # Dossiers sensibles/backups -> doivent être exclus
    (dev_root / "certificats").mkdir()
    (dev_root / "my-app backup").mkdir()
    (dev_root / "thc-hydra").mkdir()

    # Vrai projet fullstack
    proj = dev_root / "Prism"
    (proj / "backend").mkdir(parents=True)
    (proj / "frontend").mkdir(parents=True)
    (proj / "node_modules").mkdir(parents=True)
    (proj / ".env").write_text("GEMINI_API_KEY=super_secret", encoding="utf-8")
    (proj / "README.md").write_text("# Prism\nSecond brain multi-agents.", encoding="utf-8")
    (proj / "backend" / "pyproject.toml").write_text(
        '[project]\nname = "prism"\ndependencies = ["fastapi>=0.115", "pydantic>=2.9"]\n',
        encoding="utf-8",
    )
    (proj / "frontend" / "package.json").write_text(
        '{"dependencies": {"react": "^18.0.0"}, "devDependencies": {"typescript": "^5.0", "vite": "^6.0"}}',
        encoding="utf-8",
    )

    scanner = DevProjectsScanner(dev_root, exclude_names=["thc-hydra"])
    summaries = scanner.scan_all()

    assert [s.name for s in summaries] == ["Prism"]
    p = summaries[0]
    assert "Python" in p.stack
    assert "FastAPI" in p.stack
    assert "React" in p.stack
    assert "TypeScript" in p.stack
    assert p.has_readme is True
    assert "Second brain" in p.readme_excerpt
    assert ".env" not in p.top_level_entries
    assert "node_modules/" not in p.top_level_entries


def test_obsidian_skips_unreadable_icloud_files_without_crashing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vault = _make_sample_vault(tmp_path)
    conn = ObsidianConnector(vault, exclude_dirs=["backups", "Advanced Schema"])

    original_read_bytes = Path.read_bytes

    def flaky_read_bytes(self: Path) -> bytes:
        if self.name == "hooks.md":
            raise OSError(35, "Resource deadlock avoided")
        return original_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", flaky_read_bytes)

    report = conn.list_changed_notes({})
    assert [n.rel_path for n in report.added] == [
        "IA/Local models.md",
        "Python/python-self.md",
    ]
    assert report.skipped_unreadable == ["Frontend/hooks.md"]


def test_obsidian_search_reports_project_scope_and_missing_terms(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    (vault / "Projects" / "Note Manager (Agent)").mkdir(parents=True)
    (vault / "Projects" / "Note Manager (Agent)" / "Road map.md").write_text(
        "# Road map\nAgent de gestion de notes Markdown avec Change Planner.\n",
        encoding="utf-8",
    )

    conn = ObsidianConnector(vault)
    hits = conn.search_notes("agent harness Prism")
    assert len(hits) == 1
    hit = hits[0]
    assert hit.project_scope == "Note Manager (Agent)"
    assert "agent" in hit.matched_terms
    assert "prism" in hit.missing_terms
    assert "harness" in hit.missing_terms


def test_dev_projects_read_project_doc_targets_section_and_blocks_secrets(tmp_path: Path) -> None:
    dev_root = tmp_path / "dev"
    prism = dev_root / "Prism"
    prism.mkdir(parents=True)
    (prism / ".env").write_text("SECRET=should-never-be-read\n", encoding="utf-8")
    (prism / "plan.md").write_text(
        "# Prism\n\n## Intro\nPrésentation.\n\n## Agent Harness\nAgentRunner exécute la boucle Think -> Tool -> Observe.\n",
        encoding="utf-8",
    )

    scanner = DevProjectsScanner(dev_root)
    doc = scanner.read_project_doc("Prism", section_query="harness")
    assert doc["found"] is True
    assert doc["doc_path"] == "plan.md"
    assert "AgentRunner" in str(doc["content"])

    with pytest.raises(PermissionError):
        scanner.read_project_doc("Prism", rel_path=".env")
    with pytest.raises(PermissionError):
        scanner.read_project_doc("Prism", rel_path="../secret.md")
