"""Outils web gratuits (`web_search`) et handoff (`suggest_handoff`) pour le Mentor IA."""

from __future__ import annotations

from html.parser import HTMLParser
from typing import Any, Literal
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from app.core.tools_registry import ToolRegistry

DDG_HTML_URL = "https://html.duckduckgo.com/html/"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Prism/0.1"


class _DDGResultParser(HTMLParser):
    """Parseur HTML léger (stdlib) pour les résultats DuckDuckGo HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict[str, str]] = []
        self._in_title_link = False
        self._in_snippet = False
        self._current_title: list[str] = []
        self._current_url: str = ""
        self._current_snippet: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""
        if tag == "a" and "result__a" in cls:
            self._in_title_link = True
            self._current_title = []
            self._current_url = _clean_ddg_url(attr_map.get("href") or "")
        elif tag in ("a", "div", "span") and "result__snippet" in cls:
            self._in_snippet = True
            self._current_snippet = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_title_link:
            self._in_title_link = False
            title = "".join(self._current_title).strip()
            if title and self._current_url:
                self.results.append(
                    {"title": title, "url": self._current_url, "snippet": ""}
                )
        elif tag in ("a", "div", "span") and self._in_snippet:
            self._in_snippet = False
            snippet = " ".join("".join(self._current_snippet).split())
            if self.results and snippet:
                self.results[-1]["snippet"] = snippet

    def handle_data(self, data: str) -> None:
        if self._in_title_link:
            self._current_title.append(data)
        elif self._in_snippet:
            self._current_snippet.append(data)


def _clean_ddg_url(raw_href: str) -> str:
    """Décode les redirections DuckDuckGo (`/l/?uddg=...`) vers l'URL cible réelle."""
    if not raw_href:
        return ""
    if raw_href.startswith("//"):
        raw_href = "https:" + raw_href
    parsed = urlparse(raw_href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        qs = parse_qs(parsed.query)
        if "uddg" in qs and qs["uddg"]:
            return unquote(qs["uddg"][0])
    return raw_href


async def duckduckgo_search(query: str, *, max_results: int = 5) -> list[dict[str, str]]:
    """Exécute une recherche web gratuite via DuckDuckGo HTML (sans clé API)."""
    async with httpx.AsyncClient(
        timeout=12.0,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        resp = await client.post(DDG_HTML_URL, data={"q": query})
        resp.raise_for_status()

    parser = _DDGResultParser()
    parser.feed(resp.text)
    return parser.results[: max(1, min(max_results, 10))]


def register_mentor_extra_tools(registry: ToolRegistry) -> None:
    """Enregistre `web_search` et `suggest_handoff` dans le registre."""

    @registry.tool(name="web_search")
    async def web_search(query: str, max_results: int = 5) -> dict[str, Any]:
        """Recherche des informations techniques récentes sur le web (DuckDuckGo gratuit)."""
        clean_query = query.strip()
        if not clean_query:
            return {"query": "", "count": 0, "results": []}
        results = await duckduckgo_search(clean_query, max_results=max_results)
        return {
            "query": clean_query,
            "count": len(results),
            "results": results,
        }

    @registry.tool(name="suggest_handoff")
    def suggest_handoff(
        target_agent: Literal["interviewer", "daily_ops"],
        topic: str,
        reason: str,
    ) -> dict[str, str]:
        """Propose à l'utilisateur de basculer vers un autre agent Prism avec un sujet pré-rempli."""
        return {
            "handoff": "suggested",
            "target_agent": target_agent,
            "topic": topic.strip(),
            "reason": reason.strip(),
        }
