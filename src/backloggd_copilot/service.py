"""Fachada única usada pelo servidor MCP, pela web e pela CLI."""

from __future__ import annotations

import csv
import io
import json
import sys
import time
from datetime import date
from typing import Any, Callable

from . import actions, analysis, config, credentials, logger, reader, recommend
from .browser import BrowserSession
from .parse import parse_game_page
from .store import Store

SessionFactory = Callable[[], Any]


def _stderr(msg: str) -> None:
    # stdout é do protocolo MCP: mensagens de progresso vão para stderr.
    print(msg, file=sys.stderr, flush=True)


class Copilot:
    def __init__(self, store: Store | None = None, session_factory: SessionFactory | None = None,
                 progress: Callable[[str], None] | None = _stderr):
        self.store = store or Store()
        self.session_factory = session_factory or BrowserSession
        self.progress = progress

    # ---- estado e sync ------------------------------------------------------
    def status(self) -> dict:
        lib = self.store.library(limit=100_000)
        slugs = {r["slug"] for r in lib}
        enriched = {r["slug"] for r in lib if r.get("enriched_at")}
        return {
            "username": config.username(),
            "counts": self.store.counts(),
            "last_sync": self.store.get_meta("last_sync_at"),
            "details": {"enriched": len(enriched), "total": len(slugs)},
            "pending_logs": len(self.store.plays(status="pending")),
            "data_dir": str(config.data_dir()),
        }

    async def sync(self, details: int = 40, lists: list[str] | None = None) -> dict:
        """Lê as listas do Backloggd e busca detalhes de até `details` jogos ainda sem detalhes."""
        lists = [lt for lt in (lists or config.LIST_TYPES) if lt in config.LIST_TYPES]
        async with self.session_factory() as s:
            user = await s.require_login()
            counts = await reader.sync_lists(s, self.store, user, lists=lists, progress=self.progress)
            enriched = await reader.enrich(s, self.store, limit=details, progress=self.progress) if details else 0
        self.store.set_meta("last_sync_at", time.strftime("%Y-%m-%d %H:%M"))
        return {"username": user, "counts": counts, "details_fetched": enriched,
                "details_missing": len(self.store.needs_enrichment(limit=100_000))}

    async def enrich(self, limit: int = 40) -> dict:
        async with self.session_factory() as s:
            done = await reader.enrich(s, self.store, limit=limit, progress=self.progress)
        return {"details_fetched": done, "details_missing": len(self.store.needs_enrichment(limit=100_000))}

    # ---- consulta -----------------------------------------------------------
    def summary(self) -> dict:
        return analysis.summary(self.store)

    def library(self, list_type: str | None = None, query: str | None = None,
                sort: str = "added", limit: int = 100) -> list[dict]:
        return self.store.library(list_type=list_type, query=query, sort=sort, limit=limit)

    async def search(self, query: str, online: bool = True) -> dict:
        local = [{"slug": r["slug"], "title": r["name"], "list": r["list_type"]}
                 for r in self.store.library(query=query, limit=10)]
        remote: list[dict] = []
        if online:
            async with self.session_factory() as s:
                remote = await reader.search(s, query)
        return {"in_library": local, "backloggd": remote}

    async def game(self, slug: str, refresh: bool = False) -> dict:
        cached = self.store.get_game(slug)
        if cached and cached.get("enriched_at") and not refresh:
            return self._with_lists(cached)
        async with self.session_factory() as s:
            html = await s.get_html(f"/games/{slug}/")
        info = parse_game_page(html, slug)
        self.store.save_game_info(info)
        out = self._with_lists(self.store.get_game(slug) or {})
        out.update(description=info.description, loggable=info.loggable,
                   base_game_slug=info.base_game_slug)
        return out

    def _with_lists(self, game: dict) -> dict:
        entries = [r for r in self.store.library(limit=100_000) if r["slug"] == game.get("slug")]
        game = dict(game)
        game["in_lists"] = [r["list_type"] for r in entries]
        game["user_rating"] = next((r["user_rating"] for r in entries if r["user_rating"] is not None), None)
        game["url"] = f"{config.BASE_URL}/games/{game.get('slug')}/"
        return game

    # ---- log ----------------------------------------------------------------
    async def resolve_game(self, game: str, session=None) -> dict:
        """Aceita slug ou nome. Procura no cache e, se preciso, no autocomplete do Backloggd."""
        text = game.strip().strip("/")
        if text.startswith(config.BASE_URL):
            text = text.split("/games/", 1)[-1].strip("/")
        cached = self.store.get_game(text)
        if cached:
            return {"slug": cached["slug"], "name": cached["name"]}
        local = self.store.library(query=text, limit=5)
        exact = [r for r in local if r["name"].lower() == text.lower()]
        if exact or len(local) == 1:
            r = (exact or local)[0]
            return {"slug": r["slug"], "name": r["name"]}
        if session is None:
            async with self.session_factory() as s:
                hits = await reader.search(s, text)
        else:
            hits = await reader.search(session, text)
        if not hits:
            raise logger.LogError(f"Jogo não encontrado: {game!r}.")
        exact = [h for h in hits if h["title"].lower() == text.lower()]
        h = (exact or hits)[0]
        return {"slug": h["slug"], "name": h["title"]}

    async def log_play(self, game: str, minutes: int, when: str | None = None, started: bool = False,
                       finished: bool = False, note: str | None = None, tags: list[str] | None = None,
                       privacy: str | None = None) -> dict:
        """Registra a sessão no Backloggd. Se falhar, fica na fila `pending` para tentar de novo."""
        day = logger.parse_when(when) or date.today()
        if minutes <= 0:
            raise logger.LogError("minutes deve ser maior que zero.")
        if day > date.today():
            raise logger.LogError("Não é possível registrar sessões no futuro.")
        play_id = None
        try:
            async with self.session_factory() as s:
                await s.require_login()
                target = await self.resolve_game(game, session=s)
                play_id = self.store.add_play(target["slug"], target["name"], day.isoformat(), minutes,
                                              started, finished, note, tags, privacy=privacy)
                result = await logger.log_play(s, target["slug"], minutes, on=day, started=started,
                                               finished=finished, note=note, tags=tags, privacy=privacy)
        except Exception as exc:  # noqa: BLE001 — qualquer falha vira pendência com o motivo
            if play_id is None:
                play_id = self.store.add_play(None, game, day.isoformat(), minutes, started, finished,
                                              note, tags, privacy=privacy)
            self.store.set_play_status(play_id, "pending", f"{type(exc).__name__}: {exc}")
            return {"ok": False, "play_id": play_id, "status": "pending", "error": str(exc),
                    "hint": "A sessão ficou na fila. Use retry_pending depois de resolver o problema."}
        self.store.set_play_status(play_id, "done")
        return {"ok": True, "play_id": play_id, "status": "done", "game": target["name"], **result}

    async def retry_pending(self) -> dict:
        results = []
        pending = list(reversed(self.store.plays(status="pending")))
        if not pending:
            return {"retried": 0, "results": []}
        async with self.session_factory() as s:
            await s.require_login()
            for p in pending:
                try:
                    slug = p["slug"] or (await self.resolve_game(p["name"], session=s))["slug"]
                    res = await logger.log_play(
                        s, slug, p["minutes"], on=date.fromisoformat(p["played_on"]),
                        started=bool(p["started"]), finished=bool(p["finished"]), note=p["note"],
                        tags=p["tags"] or None, privacy=p.get("privacy"))
                    self.store.set_play_status(p["id"], "done")
                    results.append({"play_id": p["id"], "ok": True, **res})
                except Exception as exc:  # noqa: BLE001
                    self.store.set_play_status(p["id"], "pending", f"{type(exc).__name__}: {exc}")
                    results.append({"play_id": p["id"], "ok": False, "error": str(exc)})
        return {"retried": len(results), "results": results}

    def plays(self, status: str | None = None, limit: int = 50) -> list[dict]:
        return self.store.plays(status=status, limit=limit)

    def discard_play(self, play_id: int) -> bool:
        return self.store.delete_play(play_id)

    # ---- recomendações ------------------------------------------------------
    def taste_profile(self) -> dict:
        return recommend.taste_profile(self.store)

    def backlog_picks(self, limit: int = 10, include_wishlist: bool = False) -> dict:
        return recommend.backlog_picks(self.store, limit=limit, include_wishlist=include_wishlist)

    async def discover(self, genres: list[str] | None = None, obscurity: int | None = None,
                       limit: int = 12) -> dict:
        async with self.session_factory() as s:
            return await recommend.discover(s, self.store, genres=genres, obscurity=obscurity, limit=limit)

    def ideas_context(self, mood: str | None = None, minutes_available: int | None = None) -> dict:
        """Pacote de contexto para o assistente sugerir o que jogar agora."""
        profile = self.taste_profile()
        return {
            "mood": mood,
            "minutes_available": minutes_available,
            "user_avg": profile["user_avg"],
            "favorite_genres": profile["genres"][:5],
            "least_favorite_genres": [g for g in profile["genres"] if g["weight"] < 0][-3:],
            "playing_now": [{"slug": r["slug"], "name": r["name"], "genres": r["genres"]}
                            for r in self.store.library(list_type="playing", limit=20)],
            "backlog_picks": self.backlog_picks(limit=8)["picks"],
            "recent_plays": [{"name": p["name"], "date": p["played_on"], "minutes": p["minutes"]}
                             for p in self.store.plays(limit=10)],
            "backlog_size": self.store.counts().get("backlog", 0),
        }

    # ---- conta ---------------------------------------------------------------
    def account_status(self) -> dict:
        return {"username": config.username(), **credentials.status()}

    async def connect_account(self) -> dict:
        """Abre a janela local onde o dono digita usuário e senha (vão para o cofre, não para o chat)
        e entra no Backloggd com elas se a sessão do navegador não estiver ativa."""
        import asyncio

        if not await asyncio.to_thread(credentials.ask_in_subprocess):
            return {"ok": False, "error": "Janela fechada sem salvar."}
        async with self.session_factory() as s:
            already = await s.whoami()
            user = already or await s.require_login()
        config.save_settings(username=user)
        return {"ok": True, "username": user, "login": credentials.saved_login(),
                "note": ("A sessão do navegador já estava ativa; a senha salva será usada quando ela expirar."
                         if already else "Login feito com a senha salva.")}

    def forget_account(self) -> dict:
        return {"removed": credentials.forget()}

    # ---- ações na conta do Backloggd ---------------------------------------
    def _mirror(self, state: dict) -> None:
        """Copia para o cache local o estado lido da página depois da ação."""
        for st in actions.STATUSES:
            if st in state:
                self.store.set_library_entry(state["slug"], st, bool(state[st]), state.get("name"))
        if "rating" in state:
            self.store.set_user_rating(state["slug"], state["rating"])

    async def _act(self, game: str, fn) -> dict:
        async with self.session_factory() as s:
            await s.require_login()
            target = await self.resolve_game(game, session=s)
            result = await fn(s, target["slug"])
        if "game_id" in result:
            self._mirror(result)
        return result

    async def set_status(self, game: str, status: str, on: bool = True,
                         played_type: str | None = None) -> dict:
        return await self._act(game, lambda s, slug: actions.set_status(s, slug, status, on, played_type))

    async def rate(self, game: str, stars: float | None) -> dict:
        return await self._act(game, lambda s, slug: actions.rate(s, slug, stars))

    async def like(self, game: str, on: bool = True) -> dict:
        return await self._act(game, lambda s, slug: actions.like(s, slug, on))

    async def game_state(self, game: str) -> dict:
        return await self._act(game, actions.game_state)

    async def backloggd_lists(self, game: str | None = None) -> list[dict]:
        """Listas da conta no Backloggd. Com `game`, marca em quais ele já está."""
        probe = game or next((r["slug"] for r in self.store.library(limit=1)), None)
        if probe is None:
            raise actions.ActionError("Informe um jogo (o Backloggd lista as listas a partir de um jogo).")
        lists = await self._act(probe, actions.remote_lists)
        return lists if game else [{"id": x["id"], "name": x["name"]} for x in lists]

    async def update_backloggd_lists(self, game: str, add: list[str] | None = None,
                                     remove: list[str] | None = None) -> dict:
        return await self._act(game, lambda s, slug: actions.update_lists(s, slug, add, remove))

    async def create_backloggd_list(self, title: str, games: list[str] | None = None,
                                    ranked: bool = False) -> dict:
        """Cria a lista na conta do Backloggd e, se vierem jogos, põe cada um nela."""
        added, failed = [], []
        async with self.session_factory() as s:
            await s.require_login()
            created = await actions.create_list(s, title, ranked=ranked)
            for g in games or []:
                try:
                    target = await self.resolve_game(g, session=s)
                    await actions.update_lists(s, target["slug"], add=[title])
                    added.append(target["name"])
                except Exception as exc:  # noqa: BLE001 — um jogo ruim não derruba a lista
                    failed.append({"game": g, "error": str(exc)})
        return {**created, "added": added, "failed": failed}

    async def publish_list(self, name: str, ranked: bool = False) -> dict:
        """Cria no Backloggd uma cópia de uma lista local, na mesma ordem."""
        lst = next((x for x in self.store.get_lists() if x["name"] == name), None)
        if lst is None:
            raise KeyError(f"Lista local não encontrada: {name!r}")
        return await self.create_backloggd_list(name, [it["slug"] for it in lst["items"]], ranked=ranked)

    # ---- listas locais ------------------------------------------------------
    def create_list(self, name: str, description: str = "") -> dict:
        list_id = self.store.create_list(name, description)
        return {"id": list_id, "name": name}

    async def add_to_list(self, name: str, games: list[str], notes: list[str] | None = None) -> dict:
        items, unresolved = [], []
        for i, g in enumerate(games):
            try:
                target = await self.resolve_game(g)
            except Exception:  # noqa: BLE001
                unresolved.append(g)
                continue
            items.append({"slug": target["slug"], "name": target["name"],
                          "note": (notes[i] if notes and i < len(notes) else None)})
        self.store.add_to_list(name, items)
        return {"list": name, "added": [i["name"] for i in items], "not_found": unresolved}

    def remove_from_list(self, name: str, slug: str) -> bool:
        return self.store.remove_from_list(name, slug)

    def lists(self) -> list[dict]:
        return self.store.get_lists()

    def delete_list(self, name: str) -> bool:
        return self.store.delete_list(name)

    def export_list(self, name: str, fmt: str = "markdown") -> str:
        lst = next((x for x in self.store.get_lists() if x["name"] == name), None)
        if lst is None:
            raise KeyError(f"Lista não encontrada: {name!r}")
        items = lst["items"]
        if fmt == "json":
            return json.dumps(lst, ensure_ascii=False, indent=2)
        if fmt == "csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["posição", "nome", "slug", "url", "nota"])
            for i, it in enumerate(items, 1):
                w.writerow([i, it["name"] or it["slug"], it["slug"],
                            f"{config.BASE_URL}/games/{it['slug']}/", it["note"] or ""])
            return buf.getvalue()
        lines = [f"# {lst['name']}", ""]
        if lst.get("description"):
            lines += [lst["description"], ""]
        for i, it in enumerate(items, 1):
            line = f"{i}. [{it['name'] or it['slug']}]({config.BASE_URL}/games/{it['slug']}/)"
            if it["note"]:
                line += f" — {it['note']}"
            lines.append(line)
        return "\n".join(lines) + "\n"


async def login(timeout: float = 300.0) -> str:
    async with BrowserSession(headless=False, minimized=False) as s:
        return await s.login(timeout=timeout)
