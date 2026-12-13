import math

from backloggd_copilot import analysis, recommend
from backloggd_copilot.parse import Card

from .conftest import seed


def test_upsert_and_prune(store):
    store.upsert_cards("backlog", [Card(name="A", slug="a"), Card(name="B", slug="b")])
    assert store.counts() == {"backlog": 2}
    assert store.prune_list("backlog", {"a"}) == 1
    assert [g["slug"] for g in store.library("backlog")] == ["a"]


def test_plays_queue(store):
    pid = store.add_play("celeste", "Celeste", "2026-12-01", 90, tags=["x"], privacy="private")
    assert store.plays(status="pending")[0]["tags"] == ["x"]
    store.set_play_status(pid, "done")
    assert store.plays(status="pending") == []
    assert store.delete_play(pid) and not store.delete_play(pid)


def test_lists(store):
    store.add_to_list("Curtas", [{"slug": "celeste", "name": "Celeste", "note": "8h"}])
    store.add_to_list("Curtas", [{"slug": "inside", "name": "Inside"}])
    lists = store.get_lists()
    assert [i["slug"] for i in lists[0]["items"]] == ["celeste", "inside"]
    assert store.remove_from_list("Curtas", "inside")
    assert store.delete_list("Curtas") and store.get_lists() == []


def test_summary(store):
    seed(store)
    s = analysis.summary(store)
    assert s["counts"] == {"played": 4, "playing": 1, "backlog": 4, "wishlist": 0}
    assert s["unique_games"] == 8
    assert s["rated"] == 4 and s["avg_rating"] == 3.75
    assert s["rating_distribution"]["5.0"] == 1 and s["rating_distribution"]["1.5"] == 1
    assert s["best_rated"][0]["name"] == "Hollow Knight"
    assert {"name": "1990s", "count": 1} in s["decades"]
    platform = next(g for g in s["avg_by_genre"] if g["genre"] == "Platform")
    assert platform == {"genre": "Platform", "avg": 4.75, "count": 2}
    assert s["details_coverage"] == {"enriched": 7, "total": 8}


def test_decade_of():
    assert analysis.decade_of("2017") == "2010s"
    assert analysis.decade_of("TBD") is None and analysis.decade_of(None) is None


def test_taste_profile_formula(store):
    seed(store)
    p = recommend.taste_profile(store)
    assert p["user_avg"] == 3.75
    w = {g["name"]: g for g in p["genres"]}
    # Platform: notas 5.0 e 4.5 → deltas 1.25 e 0.75 → média 1.0 × log(3)
    assert math.isclose(w["Platform"]["weight"], round(1.0 * math.log(3), 3))
    assert w["Sport"]["weight"] < 0
    assert p["genres"][0]["name"] in {"Platform", "Indie"}


def test_backlog_picks_order(store):
    seed(store)
    r = recommend.backlog_picks(store)
    names = [p["name"] for p in r["picks"]]
    assert names[0] == "Dead Cells"
    assert names[-1] == "NBA 2K"
    assert r["without_details"] == 1
    assert any("Platform" in reason for reason in r["picks"][0]["reasons"])


def test_backlog_picks_separates_already_played(store):
    seed(store)
    store.upsert_cards("backlog", [Card(name="Celeste", slug="celeste")], start_position=10)
    r = recommend.backlog_picks(store)
    assert "celeste" not in [p["slug"] for p in r["picks"]]
    assert [p["slug"] for p in r["already_played"]] == ["celeste"]
    assert r["already_played"][0]["your_rating"] == 4.5


def test_studio_needs_two_rated_games(store):
    from backloggd_copilot.parse import GameInfo

    seed(store)
    # Team Cherry tem 1 jogo avaliado (Hollow Knight, nota 5): não basta para virar "estúdio que você curte".
    store.upsert_cards("backlog", [Card(name="Silksong", slug="silksong")])
    store.save_game_info(GameInfo(slug="silksong", name="Silksong", genres=["Platform"],
                                  developers=["Team Cherry"]))
    pick = next(p for p in recommend.backlog_picks(store)["picks"] if p["slug"] == "silksong")
    assert not any("estúdio" in r for r in pick["reasons"])
    store.upsert_cards("played", [Card(name="HK Voidheart", slug="hk2", rating=5.0)], start_position=50)
    store.save_game_info(GameInfo(slug="hk2", name="HK Voidheart", genres=["Platform"],
                                  developers=["Team Cherry"]))
    pick = next(p for p in recommend.backlog_picks(store)["picks"] if p["slug"] == "silksong")
    assert any("Team Cherry" in r for r in pick["reasons"])


def test_migration_splits_old_developers_column(tmp_path):
    """Bancos antigos guardavam estúdio + publicadora juntos em `developers`."""
    import json
    import sqlite3

    from backloggd_copilot.store import Store

    db = tmp_path / "old.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE games (slug TEXT PRIMARY KEY, game_id INTEGER, name TEXT NOT NULL, image TEXT,"
        " year TEXT, genres TEXT, platforms TEXT, developers TEXT, avg_rating REAL,"
        " rating_count INTEGER, enriched_at REAL);")
    conn.execute("INSERT INTO games (slug, name, developers) VALUES (?,?,?)",
                 ("hfw", "Horizon Forbidden West", json.dumps(["Guerrilla Games", "Sony Interactive Entertainment"])))
    conn.execute("INSERT INTO games (slug, name, developers) VALUES (?,?,?)",
                 ("obra", "Return of the Obra Dinn", json.dumps(["Lucas Pope"])))
    conn.commit()
    conn.close()
    s = Store(db)
    assert s.get_game("hfw")["developers"] == ["Guerrilla Games"]
    assert s.get_game("hfw")["publishers"] == ["Sony Interactive Entertainment"]
    assert s.get_game("obra")["publishers"] == []
    Store(db)  # rodar de novo não pode cortar outra vez
    assert s.get_game("hfw")["developers"] == ["Guerrilla Games"]


def test_genre_slug():
    assert recommend.genre_slug("Role-playing (RPG)") == "role-playing-rpg"
    assert recommend.genre_slug("Hack and slash/Beat 'em up") == "hack-and-slash-beat-em-up"
    assert recommend.genre_slug("RPG", {"RPG": "role-playing-rpg"}) == "role-playing-rpg"
    assert recommend.genre_slug("Nada") is None


def test_popular_path():
    assert recommend.popular_path() == "/games/lib/popular/"
    assert recommend.popular_path("indie", 150, 2) == "/games/lib/popular/genre:indie;obscurity:100/?page=2"
