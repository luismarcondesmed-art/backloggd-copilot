from fastapi.testclient import TestClient

from backloggd_copilot.service import Copilot
from backloggd_copilot.web.app import create_app

from .conftest import FakeSession, seed


def client(store, **kw) -> TestClient:
    fake = FakeSession(**kw)
    return TestClient(create_app(Copilot(store=store, session_factory=lambda: fake, progress=None)))


def test_index_and_status(store):
    seed(store)
    c = client(store)
    assert "Backloggd Copilot" in c.get("/").text
    s = c.get("/api/status").json()
    assert s["counts"]["played"] == 4 and s["pending_logs"] == 0


def test_library_summary_profile_picks(store):
    seed(store)
    c = client(store)
    lib = c.get("/api/library", params={"list_type": "backlog", "sort": "title"}).json()
    assert [g["name"] for g in lib][:2] == ["Dead Cells", "Final Fantasy VII"]
    assert c.get("/api/summary").json()["rated"] == 4
    assert c.get("/api/profile").json()["genres"]
    assert c.get("/api/picks").json()["picks"][0]["name"] == "Dead Cells"


def test_sync_requires_login(store):
    r = client(store, user="").post("/api/sync", json={"details": 0})
    assert r.status_code == 401


def test_log_validation_and_pending(store):
    seed(store)
    c = client(store, user="")
    assert c.post("/api/log", json={"game": "Celeste", "minutes": 0}).status_code == 422
    r = c.post("/api/log", json={"game": "Celeste", "minutes": 20}).json()
    assert r["status"] == "pending"
    plays = c.get("/api/plays", params={"status": "pending"}).json()
    assert len(plays) == 1
    assert c.delete(f"/api/plays/{plays[0]['id']}").json() == {"ok": True}


def test_lists_flow(store):
    seed(store)
    c = client(store)
    assert c.post("/api/lists", json={"name": "Férias"}).status_code == 200
    r = c.post("/api/lists/Férias/items", json={"games": ["celeste"]}).json()
    assert r["added"] == ["Celeste"]
    assert "Celeste" in c.get("/api/lists/Férias/export").text
    assert c.delete("/api/lists/Férias/items/celeste").status_code == 200
    assert c.delete("/api/lists/Férias").status_code == 200
    assert c.get("/api/lists/Férias/export").status_code == 404
