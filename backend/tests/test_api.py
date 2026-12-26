"""Tests bout-en-bout de l'API FastAPI Prism (REST + streaming SSE + persistance SQLite)."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.deps import AppContext
from app.config import ProviderName, Settings
from app.core.events import LLMChunk, ToolCall, UsageStats
from app.core.providers import LLMProvider
from app.main import create_app
from app.memory.db import Database
from app.memory.profile_store import ProfileStore
from app.memory.taxonomy import load_taxonomy
from tests.test_harness import MockLLMProvider


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    """Parse une réponse `text/event-stream` en paires (event_name, json_data)."""
    events: list[tuple[str, dict]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_line = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_line = line[len("data:") :].strip()
        if event_name and data_line:
            events.append((event_name, json.loads(data_line)))
    return events


def _build_test_client(
    tmp_path: Path,
    mock_provider: LLMProvider | None = None,
) -> tuple[TestClient, Path]:
    vault = tmp_path / "vault"
    (vault / "IA").mkdir(parents=True)
    (vault / "IA" / "Local models.md").write_text(
        "# Modèles locaux\nOllama Q4_K_M ~8-9 Go.\n",
        encoding="utf-8",
    )

    dev_dir = tmp_path / "dev"
    (dev_dir / "Prism").mkdir(parents=True)
    (dev_dir / "Prism" / "pyproject.toml").write_text(
        '[project]\nname = "prism"\ndependencies = ["fastapi"]\n',
        encoding="utf-8",
    )

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        obsidian_vault_path=str(vault),
        dev_projects_path=str(dev_dir),
        gemini_api_key="fake-secret-key-must-never-leak",
    )

    def _factory(provider_name: ProviderName, model: str, _s: Settings) -> LLMProvider:
        if mock_provider is not None:
            return mock_provider
        return MockLLMProvider(
            turns=[[LLMChunk(kind="text", delta="Réponse par défaut")]],
            provider_name=provider_name,
            model=model,
            is_local=(provider_name == "ollama"),
        )

    ctx = AppContext(
        settings=settings,
        db=Database(tmp_path / "test.db"),
        profile_store=ProfileStore(tmp_path / "knowledge_profile.json"),
        taxonomy=load_taxonomy(),
        config_path=tmp_path / "config.json",
        provider_factory=_factory,
    )
    app = create_app(ctx)
    return TestClient(app), vault


def test_settings_hides_api_keys_and_enforces_daily_ops_local_lock(tmp_path: Path) -> None:
    client, _ = _build_test_client(tmp_path)

    resp = client.get("/api/settings")
    assert resp.status_code == 200
    body = resp.json()
    assert body["providers"]["has_gemini_key"] is True
    assert "fake-secret-key-must-never-leak" not in resp.text
    assert body["agent_routes"]["daily_ops"]["provider"] == "ollama"

    # Tentative de router daily_ops vers un provider cloud -> HTTP 400
    bad = client.put(
        "/api/settings",
        json={
            "agent_routes": {
                "daily_ops": {"provider": "gemini", "model": "gemini-2.5-flash"}
            }
        },
    )
    assert bad.status_code == 400
    assert "Verrou confidentialité" in bad.json()["detail"]

    # Routage valide sur mentor -> persisté dans config.json
    good = client.put(
        "/api/settings",
        json={
            "agent_routes": {
                "mentor": {"provider": "groq", "model": "llama-3.3-70b-versatile"}
            }
        },
    )
    assert good.status_code == 200
    assert good.json()["agent_routes"]["mentor"]["provider"] == "groq"
    assert (tmp_path / "config.json").exists()


def test_scan_projects_obsidian_metadata_and_draft_inbox(tmp_path: Path) -> None:
    client, vault = _build_test_client(tmp_path)

    proj_resp = client.post("/api/scan/projects")
    assert proj_resp.status_code == 200
    assert proj_resp.json()["projects_count"] == 1
    assert "FastAPI" in proj_resp.json()["projects"][0]["stack"]

    scan_resp = client.post("/api/scan/obsidian", json={"use_llm": False})
    assert scan_resp.status_code == 200
    assert scan_resp.json()["processed_notes"] == ["IA/Local models.md"]

    roadmap_resp = client.get("/api/roadmap")
    assert roadmap_resp.status_code == 200
    assert len(roadmap_resp.json()["categories"]) == 6
    assert len(roadmap_resp.json()["recommendations"]) >= 1

    # Création d'un brouillon dans Inbox/
    draft_ok = client.post(
        "/api/obsidian/draft",
        json={"filename": "notes-mcp", "content": "# MCP\nFiche synthèse"},
    )
    assert draft_ok.status_code == 200
    assert draft_ok.json()["rel_path"] == "Inbox/notes-mcp.md"
    assert (vault / "Inbox" / "notes-mcp.md").exists()

    # Path traversal refusé
    draft_bad = client.post(
        "/api/obsidian/draft",
        json={"filename": "../evil.md", "content": "hack"},
    )
    assert draft_bad.status_code == 400


def test_mentor_chat_sse_stream_persists_conversation_and_traces(tmp_path: Path) -> None:
    mock_provider = MockLLMProvider(
        turns=[
            [
                LLMChunk(
                    kind="tool_call",
                    tool_call=ToolCall(
                        id="c_search",
                        name="search_obsidian_notes",
                        arguments={"query": "Ollama"},
                    ),
                )
            ],
            [
                LLMChunk(kind="thinking", delta="Je consulte la note trouvée..."),
                LLMChunk(kind="text", delta="Ta note IA/Local models.md "),
                LLMChunk(kind="text", delta="couvre Ollama en Q4."),
                LLMChunk(
                    kind="usage",
                    usage=UsageStats(prompt_tokens=80, completion_tokens=20, total_tokens=100),
                ),
            ],
        ],
        provider_name="gemini",
        model="gemini-2.5-flash",
        is_local=False,
    )
    client, _ = _build_test_client(tmp_path, mock_provider=mock_provider)

    resp = client.post(
        "/api/agents/mentor/chat",
        json={"message": "Qu'est-ce que j'ai noté sur Ollama ?"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    conv_id = resp.headers["x-conversation-id"]
    assert conv_id.startswith("conv_")

    events = _parse_sse(resp.text)
    event_names = [name for name, _ in events]
    assert event_names == [
        "run_start",
        "tool_call",
        "tool_result",
        "thinking_delta",
        "text_delta",
        "text_delta",
        "done",
    ]
    assert events[-1][1]["final_text"] == "Ta note IA/Local models.md couvre Ollama en Q4."

    # Vérifier la persistance SQLite de la conversation et des messages
    hist_resp = client.get(f"/api/conversations/{conv_id}/messages")
    assert hist_resp.status_code == 200
    msgs = hist_resp.json()["messages"]
    assert len(msgs) == 2
    assert msgs[0]["role"] == "user"
    assert msgs[1]["role"] == "assistant"
    assert "Ollama" in msgs[1]["content"]

    # Vérifier la persistance de la trace pour l'Agent Inspector
    traces_resp = client.get("/api/traces")
    assert traces_resp.status_code == 200
    traces = traces_resp.json()
    assert len(traces) == 1
    assert traces[0]["agent_id"] == "mentor"
    assert traces[0]["tool_traces"][0]["tool_name"] == "search_obsidian_notes"
    assert traces[0]["usage"]["total_tokens"] == 100


def test_mentor_render_diagram_emits_sse_and_persists_attachment(tmp_path: Path) -> None:
    mock_provider = MockLLMProvider(
        turns=[
            [
                LLMChunk(
                    kind="tool_call",
                    tool_call=ToolCall(
                        id="c_diag",
                        name="render_diagram",
                        arguments={
                            "diagram_type": "flow",
                            "title": "Boucle Agent Harness",
                            "direction": "LR",
                            "nodes": [
                                {
                                    "id": "prompt",
                                    "label": "Prompt + Contexte",
                                    "detail": "Injecte CURRENT_DATE et le profil.",
                                    "tone": "info",
                                },
                                {
                                    "id": "llm",
                                    "label": "LLM",
                                    "detail": "Décide d'appeler un outil ou de répondre.",
                                    "tone": "accent",
                                },
                            ],
                            "edges": [
                                {"source": "prompt", "target": "llm", "label": "messages"}
                            ],
                        },
                    ),
                )
            ],
            [LLMChunk(kind="text", delta="Voici le schéma interactif de la boucle.")],
        ],
        provider_name="gemini",
        model="gemini-3.5-flash-lite",
        is_local=False,
    )
    client, _ = _build_test_client(tmp_path, mock_provider=mock_provider)

    resp = client.post(
        "/api/agents/mentor/chat",
        json={"message": "Fais-moi un schéma de l'Agent Harness"},
    )
    assert resp.status_code == 200
    conv_id = resp.headers["x-conversation-id"]

    events = _parse_sse(resp.text)
    diagram_events = [data for name, data in events if name == "diagram"]
    assert len(diagram_events) == 1
    assert diagram_events[0]["diagram"]["title"] == "Boucle Agent Harness"
    assert len(diagram_events[0]["diagram"]["nodes"]) == 2

    # Vérifie que le schéma est bien persisté dans SQLite pour les rechargements
    hist = client.get(f"/api/conversations/{conv_id}/messages").json()
    assistant_msg = hist["messages"][1]
    assert len(assistant_msg["attachments"]) == 1
    assert assistant_msg["attachments"][0]["type"] == "diagram"
    assert assistant_msg["attachments"][0]["diagram"]["title"] == "Boucle Agent Harness"
