from __future__ import annotations

import json
from pathlib import Path

import pytest

from backloggd_copilot.parse import Card, GameInfo
from backloggd_copilot.store import Store

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Nunca toca em ~/.backloggd-copilot durante os testes."""
    monkeypatch.setenv("BACKLOGGD_COPILOT_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("BACKLOGGD_USERNAME", raising=False)
    return tmp_path / "home"


@pytest.fixture
def store(tmp_path) -> Store:
    return Store(tmp_path / "test.db")


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


GAMES = {
    # slug: (nome, ano, gêneros, estúdio, média)
    "hollow-knight": ("Hollow Knight", "2017", ["Platform", "Adventure", "Indie"], "Team Cherry", 4.4),
    "celeste": ("Celeste", "2018", ["Platform", "Indie"], "Maddy Makes Games", 4.3),
    "fifa-21": ("FIFA 21", "2020", ["Sport", "Simulator"], "EA", 2.3),
    "persona-5": ("Persona 5", "2016", ["RPG", "Turn Based Strategy"], "Atlus", 4.4),
    "dead-cells": ("Dead Cells", "2018", ["Platform", "Indie", "Adventure"], "Motion Twin", 4.0),
    "nba-2k": ("NBA 2K", "2021", ["Sport"], "2K", 2.0),
    "ff7": ("Final Fantasy VII", "1997", ["RPG"], "Square", 4.2),
    "unenriched": ("Sem Detalhes", None, [], None, None),
}

SLUGS = {"Platform": "platform", "Adventure": "adventure", "Indie": "indie", "Sport": "sport",
         "Simulator": "simulator", "RPG": "role-playing-rpg",
         "Turn Based Strategy": "turn-based-strategy-tbs"}


def seed(store: Store) -> None:
    """Biblioteca de exemplo: gosta de plataforma/indie, não gosta de esporte."""
    played = [("hollow-knight", 5.0), ("celeste", 4.5), ("fifa-21", 1.5), ("persona-5", 4.0)]
    store.upsert_cards("played", [Card(name=GAMES[s][0], slug=s, rating=r) for s, r in played])
    store.upsert_cards("backlog", [Card(name=GAMES[s][0], slug=s)
                                   for s in ("dead-cells", "nba-2k", "ff7", "unenriched")])
    store.upsert_cards("playing", [Card(name="Celeste", slug="celeste")])
    for slug, (name, year, genres, dev, avg) in GAMES.items():
        if slug == "unenriched":
            continue
        store.save_game_info(GameInfo(
            slug=slug, name=name, year=year, genres=genres, platforms=["Windows PC"],
            developers=[dev] if dev else [], avg_rating=avg, rating_count=100,
            genre_slugs={g: SLUGS[g] for g in genres}))


class FakeSession:
    """Substitui BrowserSession: devolve HTML pronto por caminho e registra as chamadas."""

    def __init__(self, pages: dict[str, str] | None = None, user: str = "luis",
                 autocomplete: list[dict] | None = None):
        self.pages = pages or {}
        self.user = user
        self.autocomplete = autocomplete or []
        self.visited: list[str] = []
        self.page = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def require_login(self) -> str:
        if not self.user:
            from backloggd_copilot.browser import NotLoggedInError

            raise NotLoggedInError("sem sessão")
        return self.user

    async def get_html(self, path: str) -> str:
        self.visited.append(path)
        for prefix, html in self.pages.items():
            if path.startswith(prefix):
                return html
        return "<html><body></body></html>"

    async def fetch_text(self, path: str) -> str:
        self.visited.append(path)
        return json.dumps({"suggestions": [{"value": a["title"], "data": a} for a in self.autocomplete]})
