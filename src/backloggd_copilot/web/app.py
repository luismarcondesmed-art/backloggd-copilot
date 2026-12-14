"""Interface web local (FastAPI). Rode com `backloggd-copilot web`."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..actions import ActionError
from ..browser import BlockedError, NotLoggedInError
from ..logger import LogError
from ..service import Copilot

STATIC = Path(__file__).parent / "static"


class LogIn(BaseModel):
    game: str
    minutes: int = Field(gt=0)
    date: str | None = None
    started: bool = False
    finished: bool = False
    note: str | None = None
    tags: list[str] | None = None
    privacy: str | None = None


class ListIn(BaseModel):
    name: str
    description: str = ""


class ListItemsIn(BaseModel):
    games: list[str]
    notes: list[str] | None = None


class StatusIn(BaseModel):
    status: str
    on: bool = True
    played_type: str | None = None


class RatingIn(BaseModel):
    stars: float | None = None


class ToggleIn(BaseModel):
    on: bool = True


class PublishIn(BaseModel):
    ranked: bool = False


class SyncIn(BaseModel):
    details: int = 40
    lists: list[str] | None = None


def create_app(copilot: Copilot | None = None) -> FastAPI:
    app = FastAPI(title="Backloggd Copilot", docs_url="/api/docs")
    state = {"cp": copilot}

    def cp() -> Copilot:
        if state["cp"] is None:
            state["cp"] = Copilot()
        return state["cp"]

    async def guarded(coro):
        try:
            return await coro
        except NotLoggedInError as e:
            raise HTTPException(401, str(e)) from e
        except BlockedError as e:
            raise HTTPException(503, str(e)) from e
        except (LogError, ActionError, ValueError) as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/status")
    def status():
        return cp().status()

    @app.post("/api/sync")
    async def sync(body: SyncIn | None = None):
        body = body or SyncIn()
        return await guarded(cp().sync(details=body.details, lists=body.lists))

    @app.get("/api/summary")
    def summary():
        return cp().summary()

    @app.get("/api/library")
    def library(list_type: str | None = None, q: str | None = None, sort: str = "added",
                limit: int = Query(200, le=5000)):
        return cp().library(list_type or None, q or None, sort, limit)

    @app.get("/api/search")
    async def search(q: str, online: bool = True):
        return await guarded(cp().search(q, online=online))

    @app.get("/api/game/{slug}")
    async def game(slug: str, refresh: bool = False):
        return await guarded(cp().game(slug, refresh=refresh))

    @app.post("/api/log")
    async def log(body: LogIn):
        try:
            return await cp().log_play(body.game, body.minutes, when=body.date, started=body.started,
                                       finished=body.finished, note=body.note, tags=body.tags,
                                       privacy=body.privacy)
        except LogError as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/plays")
    def plays(status: str | None = None, limit: int = 50):
        return cp().plays(status=status or None, limit=limit)

    @app.post("/api/plays/retry")
    async def retry():
        return await guarded(cp().retry_pending())

    @app.delete("/api/plays/{play_id}")
    def discard(play_id: int):
        if not cp().discard_play(play_id):
            raise HTTPException(404, "Sessão não encontrada.")
        return {"ok": True}

    @app.get("/api/profile")
    def profile():
        return cp().taste_profile()

    @app.get("/api/picks")
    def picks(limit: int = 12, wishlist: bool = False):
        return cp().backlog_picks(limit=limit, include_wishlist=wishlist)

    @app.get("/api/discover")
    async def discover(genres: str | None = None, obscurity: int | None = None, limit: int = 12):
        names = [g.strip() for g in genres.split(",") if g.strip()] if genres else None
        return await guarded(cp().discover(genres=names, obscurity=obscurity, limit=limit))

    # ---- conta e ações no Backloggd ----------------------------------------
    @app.get("/api/account")
    def account():
        return cp().account_status()

    @app.post("/api/account/connect")
    async def account_connect():
        return await guarded(cp().connect_account())

    @app.delete("/api/account")
    def account_forget():
        return cp().forget_account()

    @app.get("/api/game/{slug}/state")
    async def game_state(slug: str):
        return await guarded(cp().game_state(slug))

    @app.post("/api/game/{slug}/status")
    async def game_status(slug: str, body: StatusIn):
        return await guarded(cp().set_status(slug, body.status, body.on, body.played_type))

    @app.post("/api/game/{slug}/rating")
    async def game_rating(slug: str, body: RatingIn):
        return await guarded(cp().rate(slug, body.stars))

    @app.post("/api/game/{slug}/like")
    async def game_like(slug: str, body: ToggleIn):
        return await guarded(cp().like(slug, body.on))

    @app.post("/api/lists/{name}/publish")
    async def publish(name: str, body: PublishIn | None = None):
        try:
            return await guarded(cp().publish_list(name, ranked=(body or PublishIn()).ranked))
        except KeyError as e:
            raise HTTPException(404, str(e)) from e

    @app.get("/api/lists")
    def lists():
        return cp().lists()

    @app.post("/api/lists")
    def create_list(body: ListIn):
        return cp().create_list(body.name, body.description)

    @app.post("/api/lists/{name}/items")
    async def add_items(name: str, body: ListItemsIn):
        return await guarded(cp().add_to_list(name, body.games, body.notes))

    @app.delete("/api/lists/{name}/items/{slug}")
    def remove_item(name: str, slug: str):
        if not cp().remove_from_list(name, slug):
            raise HTTPException(404, "Item não encontrado.")
        return {"ok": True}

    @app.delete("/api/lists/{name}")
    def delete_list(name: str):
        if not cp().delete_list(name):
            raise HTTPException(404, "Lista não encontrada.")
        return {"ok": True}

    @app.get("/api/lists/{name}/export", response_class=PlainTextResponse)
    def export(name: str, format: str = "markdown"):
        try:
            return cp().export_list(name, format)
        except KeyError as e:
            raise HTTPException(404, str(e)) from e

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
