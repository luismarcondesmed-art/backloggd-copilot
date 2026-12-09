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


def test_genre_slug():
    assert recommend.genre_slug("Role-playing (RPG)") == "role-playing-rpg"
    assert recommend.genre_slug("Hack and slash/Beat 'em up") == "hack-and-slash-beat-em-up"
    assert recommend.genre_slug("RPG", {"RPG": "role-playing-rpg"}) == "role-playing-rpg"
    assert recommend.genre_slug("Nada") is None


def test_popular_path():
    assert recommend.popular_path() == "/games/lib/popular/"
    assert recommend.popular_path("indie", 150, 2) == "/games/lib/popular/genre:indie;obscurity:100/?page=2"
