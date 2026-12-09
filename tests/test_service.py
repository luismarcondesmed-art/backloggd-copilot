from datetime import date, timedelta

import pytest

from backloggd_copilot import logger
from backloggd_copilot.logger import LogError, parse_when, split_minutes
from backloggd_copilot.service import Copilot

from .conftest import FakeSession, fixture_text, seed

POPULAR = """
<div class="game-cover"><a href="/games/dead-cells/"><img alt="Dead Cells"></a></div>
<div class="game-cover"><a href="/games/hollow-knight-silksong/"><img alt="Hollow Knight: Silksong" src="s.jpg"></a></div>
<div class="game-cover"><a href="/games/celeste/"><img alt="Celeste"></a></div>
"""


def make(store, **kw) -> tuple[Copilot, FakeSession]:
    fake = FakeSession(**kw)
    return Copilot(store=store, session_factory=lambda: fake, progress=None), fake


# ---- aritmética e datas do log ---------------------------------------------
def test_split_minutes():
    assert split_minutes(0, 0, 90) == (1, 30)
    assert split_minutes(1, 45, 30) == (2, 15)
    assert split_minutes(0, 0, 59) == (0, 59)


def test_parse_when():
    assert parse_when("hoje") == date.today()
    assert parse_when("Ontem") == date.today() - timedelta(days=1)
    assert parse_when("2026-01-31") == date(2026, 1, 31)
    assert parse_when("31/01/2026") == date(2026, 1, 31)
    assert parse_when(None) is None
    with pytest.raises(LogError):
        parse_when("semana passada")


# ---- sync e consulta ---------------------------------------------------------
async def test_sync_reads_lists_and_enriches(store):
    played = ('<div class="game-cover" data-rating="10"><a href="/games/hades--1/">'
              '<img alt="Hades"></a></div>')
    cp, fake = make(store, pages={"/u/luis/games/played/by/added/?page=2": "<html></html>",
                                  "/u/luis/games/played/by/added/": played,
                                  "/games/hades--1/": fixture_text("game_hades.html")})
    r = await cp.sync(details=5)
    assert r["counts"]["played"] == 1 and r["details_fetched"] == 1
    g = cp.library("played")[0]
    assert g["user_rating"] == 5.0 and "RPG" in g["genres"]
    assert store.get_meta("genre_slugs")["RPG"] == "role-playing-rpg"
    assert "/u/luis/games/played/by/added/?page=2" in fake.visited  # parou na página vazia


async def test_game_uses_cache(store):
    seed(store)
    cp, fake = make(store)
    g = await cp.game("celeste")
    assert g["in_lists"] == ["played", "playing"] or set(g["in_lists"]) == {"played", "playing"}
    assert g["user_rating"] == 4.5 and fake.visited == []


async def test_resolve_game_local_then_remote(store):
    seed(store)
    cp, fake = make(store, autocomplete=[{"slug": "hades--1", "title": "Hades", "id": 1}])
    assert (await cp.resolve_game("celeste"))["name"] == "Celeste"
    assert (await cp.resolve_game("hollow knight"))["slug"] == "hollow-knight"
    assert (await cp.resolve_game("https://backloggd.com/games/ff7/"))["slug"] == "ff7"
    assert (await cp.resolve_game("Hades"))["slug"] == "hades--1"
    assert any("autocomplete" in v for v in fake.visited)


# ---- log com fila de pendências ----------------------------------------------
async def test_log_play_success(store, monkeypatch):
    seed(store)
    calls = []

    async def fake_log(session, slug, minutes, **kw):
        calls.append((slug, minutes, kw))
        return {"slug": slug, "date": kw["on"].isoformat(), "day_total_minutes": minutes}

    monkeypatch.setattr(logger, "log_play", fake_log)
    cp, _ = make(store)
    r = await cp.log_play("Celeste", 45, when="ontem", finished=True)
    assert r["ok"] and r["status"] == "done" and r["game"] == "Celeste"
    assert calls[0][0] == "celeste" and calls[0][2]["finished"] is True
    assert store.plays(status="done")[0]["minutes"] == 45


async def test_log_play_failure_goes_pending_then_retry(store, monkeypatch):
    seed(store)

    async def broken(*a, **kw):
        raise RuntimeError("seletor mudou")

    monkeypatch.setattr(logger, "log_play", broken)
    cp, _ = make(store)
    r = await cp.log_play("celeste", 30)
    assert not r["ok"] and r["status"] == "pending" and "seletor" in r["error"]
    assert len(cp.plays(status="pending")) == 1

    async def ok(session, slug, minutes, **kw):
        return {"slug": slug, "date": kw["on"].isoformat(), "day_total_minutes": minutes}

    monkeypatch.setattr(logger, "log_play", ok)
    rr = await cp.retry_pending()
    assert rr["retried"] == 1 and rr["results"][0]["ok"]
    assert cp.plays(status="pending") == []


async def test_log_play_not_logged_in_is_pending(store):
    cp, _ = make(store, user="")
    r = await cp.log_play("Celeste", 30)
    assert not r["ok"] and "NotLoggedIn" in store.plays()[0]["error"]


async def test_log_play_validation(store):
    cp, _ = make(store)
    with pytest.raises(LogError):
        await cp.log_play("x", 0)
    with pytest.raises(LogError):
        await cp.log_play("x", 10, when=(date.today() + timedelta(days=2)).isoformat())


# ---- recomendações e listas --------------------------------------------------
async def test_discover_excludes_library(store):
    seed(store)
    cp, fake = make(store, pages={"/games/lib/popular/": POPULAR})
    r = await cp.discover(limit=5)
    assert [g["slug"] for g in r["results"]] == ["hollow-knight-silksong"]
    assert any(v.startswith("/games/lib/popular/genre:platform") for v in fake.visited)
    assert "Platform" in r["genres"]


async def test_discover_with_named_genre(store):
    seed(store)
    cp, fake = make(store, pages={"/games/lib/popular/": POPULAR})
    await cp.discover(genres=["rpg"], obscurity=70)
    assert fake.visited == ["/games/lib/popular/genre:role-playing-rpg;obscurity:70/"]


def test_ideas_context(store):
    seed(store)
    cp, _ = make(store)
    ctx = cp.ideas_context(mood="relaxar", minutes_available=40)
    assert ctx["playing_now"][0]["name"] == "Celeste"
    assert ctx["backlog_picks"][0]["name"] == "Dead Cells"
    assert ctx["favorite_genres"][0]["weight"] > 0


async def test_lists_and_export(store):
    seed(store)
    cp, _ = make(store, autocomplete=[])
    r = await cp.add_to_list("Curtinhos", ["Celeste", "ff7", "Jogo Que Não Existe"], ["8h", "", ""])
    assert r["added"] == ["Celeste", "Final Fantasy VII"] and r["not_found"] == ["Jogo Que Não Existe"]
    md = cp.export_list("Curtinhos")
    assert md.startswith("# Curtinhos") and "[Celeste](https://backloggd.com/games/celeste/) — 8h" in md
    assert "posição,nome,slug" in cp.export_list("Curtinhos", "csv")
    with pytest.raises(KeyError):
        cp.export_list("Nada")
