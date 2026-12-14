"""Cache local em SQLite: biblioteca, jogos, sessões a registrar e listas próprias."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from . import config
from .parse import Card, GameInfo

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
  slug TEXT PRIMARY KEY, game_id INTEGER, name TEXT NOT NULL, image TEXT, year TEXT,
  genres TEXT, platforms TEXT, developers TEXT, publishers TEXT, avg_rating REAL,
  rating_count INTEGER, enriched_at REAL
);
CREATE TABLE IF NOT EXISTS library (
  slug TEXT NOT NULL, list_type TEXT NOT NULL, user_rating REAL, position INTEGER,
  synced_at REAL, PRIMARY KEY (slug, list_type)
);
CREATE TABLE IF NOT EXISTS plays (
  id INTEGER PRIMARY KEY AUTOINCREMENT, slug TEXT, name TEXT, played_on TEXT, minutes INTEGER,
  started INTEGER DEFAULT 0, finished INTEGER DEFAULT 0, note TEXT, tags TEXT, privacy TEXT,
  status TEXT DEFAULT 'pending', error TEXT, created_at REAL
);
CREATE TABLE IF NOT EXISTS lists (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, description TEXT, created_at REAL
);
CREATE TABLE IF NOT EXISTS list_items (
  list_id INTEGER NOT NULL, slug TEXT NOT NULL, note TEXT, position INTEGER,
  PRIMARY KEY (list_id, slug)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


class Store:
    def __init__(self, path: Path | str | None = None):
        self.path = str(path or config.db_path())
        with self._conn() as c:
            c.executescript(SCHEMA)
            cols = {r["name"] for r in c.execute("PRAGMA table_info(plays)")}
            if "privacy" not in cols:  # bancos criados antes desta coluna
                c.execute("ALTER TABLE plays ADD COLUMN privacy TEXT")
            gcols = {r["name"] for r in c.execute("PRAGMA table_info(games)")}
            if "publishers" not in gcols:
                # Antes, "developers" guardava estúdio + publicadora. Separa sem buscar de novo:
                # o 1º nome é o estúdio (ver parse.parse_game_page).
                c.execute("ALTER TABLE games ADD COLUMN publishers TEXT")
                for row in c.execute("SELECT slug, developers FROM games WHERE developers IS NOT NULL").fetchall():
                    names = json.loads(row["developers"] or "[]")
                    c.execute("UPDATE games SET developers=?, publishers=? WHERE slug=?",
                              (json.dumps(names[:1]), json.dumps(names[1:]), row["slug"]))

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # ---- jogos e biblioteca -------------------------------------------------
    def upsert_cards(self, list_type: str, cards: list[Card], start_position: int = 0) -> None:
        now = time.time()
        with self._conn() as c:
            for i, card in enumerate(cards):
                c.execute(
                    "INSERT INTO games (slug, game_id, name, image) VALUES (?,?,?,?) "
                    "ON CONFLICT(slug) DO UPDATE SET name=excluded.name, "
                    "image=COALESCE(NULLIF(excluded.image,''), games.image), "
                    "game_id=COALESCE(excluded.game_id, games.game_id)",
                    (card.slug, card.game_id, card.name, card.image),
                )
                c.execute(
                    "INSERT INTO library (slug, list_type, user_rating, position, synced_at) "
                    "VALUES (?,?,?,?,?) ON CONFLICT(slug, list_type) DO UPDATE SET "
                    "user_rating=excluded.user_rating, position=excluded.position, synced_at=excluded.synced_at",
                    (card.slug, list_type, card.rating, start_position + i, now),
                )

    def prune_list(self, list_type: str, keep_slugs: set[str]) -> int:
        """Remove da lista local jogos que não estão mais na lista do Backloggd."""
        with self._conn() as c:
            rows = c.execute("SELECT slug FROM library WHERE list_type=?", (list_type,)).fetchall()
            gone = [r["slug"] for r in rows if r["slug"] not in keep_slugs]
            for slug in gone:
                c.execute("DELETE FROM library WHERE slug=? AND list_type=?", (slug, list_type))
            return len(gone)

    def set_library_entry(self, slug: str, list_type: str, present: bool, name: str | None = None) -> None:
        """Espelha localmente uma mudança feita no Backloggd (entra no topo, como 'mais recente')."""
        with self._conn() as c:
            if not present:
                c.execute("DELETE FROM library WHERE slug=? AND list_type=?", (slug, list_type))
                return
            c.execute("INSERT INTO games (slug, name) VALUES (?, ?) ON CONFLICT(slug) DO NOTHING",
                      (slug, name or slug))
            top = c.execute("SELECT MIN(position) AS p FROM library WHERE list_type=?", (list_type,)).fetchone()["p"]
            c.execute("INSERT INTO library (slug, list_type, user_rating, position, synced_at) VALUES (?,?,?,?,?) "
                      "ON CONFLICT(slug, list_type) DO NOTHING",
                      (slug, list_type, None, (top or 0) - 1, time.time()))

    def set_user_rating(self, slug: str, rating: float | None) -> None:
        with self._conn() as c:
            c.execute("UPDATE library SET user_rating=? WHERE slug=?", (rating, slug))

    def save_game_info(self, info: GameInfo) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO games (slug, game_id, name, image, year, genres, platforms, developers, "
                "publishers, avg_rating, rating_count, enriched_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(slug) DO UPDATE SET game_id=COALESCE(excluded.game_id, games.game_id), "
                "name=excluded.name, image=COALESCE(NULLIF(excluded.image,''), games.image), "
                "year=excluded.year, genres=excluded.genres, platforms=excluded.platforms, "
                "developers=excluded.developers, publishers=excluded.publishers, "
                "avg_rating=excluded.avg_rating, "
                "rating_count=excluded.rating_count, enriched_at=excluded.enriched_at",
                (info.slug, info.game_id, info.name, info.image, info.year,
                 json.dumps(info.genres), json.dumps(info.platforms), json.dumps(info.developers),
                 json.dumps(info.publishers), info.avg_rating, info.rating_count, time.time()),
            )
        if info.genre_slugs:
            mapping = self.get_meta("genre_slugs", {})
            mapping.update(info.genre_slugs)
            self.set_meta("genre_slugs", mapping)

    def needs_enrichment(self, limit: int = 50, list_types: tuple[str, ...] | None = None) -> list[str]:
        q = ("SELECT DISTINCT g.slug FROM games g JOIN library l ON l.slug=g.slug "
             "WHERE g.enriched_at IS NULL")
        args: list = []
        if list_types:
            q += f" AND l.list_type IN ({','.join('?' * len(list_types))})"
            args += list(list_types)
        q += " ORDER BY l.position LIMIT ?"
        args.append(limit)
        with self._conn() as c:
            return [r["slug"] for r in c.execute(q, args)]

    def get_game(self, slug: str) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM games WHERE slug=?", (slug,)).fetchone()
        return _game_row(row) if row else None

    def library(self, list_type: str | None = None, query: str | None = None,
                sort: str = "added", limit: int = 500) -> list[dict]:
        q = ("SELECT g.*, l.list_type, l.user_rating, l.position FROM library l "
             "JOIN games g ON g.slug=l.slug WHERE 1=1")
        args: list = []
        if list_type:
            q += " AND l.list_type=?"
            args.append(list_type)
        if query:
            q += " AND g.name LIKE ?"
            args.append(f"%{query}%")
        order = {
            "added": "l.position ASC",
            "title": "g.name COLLATE NOCASE ASC",
            "rating": "l.user_rating IS NULL, l.user_rating DESC",
            "year": "g.year DESC",
            "avg": "g.avg_rating IS NULL, g.avg_rating DESC",
        }.get(sort, "l.position ASC")
        q += f" ORDER BY {order} LIMIT ?"
        args.append(limit)
        with self._conn() as c:
            return [_game_row(r) for r in c.execute(q, args)]

    def library_slugs(self) -> set[str]:
        with self._conn() as c:
            return {r["slug"] for r in c.execute("SELECT DISTINCT slug FROM library")}

    def counts(self) -> dict[str, int]:
        with self._conn() as c:
            rows = c.execute("SELECT list_type, COUNT(*) n FROM library GROUP BY list_type").fetchall()
        return {r["list_type"]: r["n"] for r in rows}

    # ---- sessões de jogo ----------------------------------------------------
    def add_play(self, slug: str | None, name: str, played_on: str, minutes: int, started=False,
                 finished=False, note: str | None = None, tags: list[str] | None = None,
                 status: str = "pending", privacy: str | None = None) -> int:
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO plays (slug, name, played_on, minutes, started, finished, note, tags, "
                "privacy, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (slug, name, played_on, minutes, int(started), int(finished), note,
                 json.dumps(tags or []), privacy, status, time.time()),
            )
            return int(cur.lastrowid)

    def delete_play(self, play_id: int) -> bool:
        with self._conn() as c:
            return c.execute("DELETE FROM plays WHERE id=?", (play_id,)).rowcount > 0

    def set_play_status(self, play_id: int, status: str, error: str | None = None) -> None:
        with self._conn() as c:
            c.execute("UPDATE plays SET status=?, error=? WHERE id=?", (status, error, play_id))

    def plays(self, status: str | None = None, limit: int = 100) -> list[dict]:
        q = "SELECT * FROM plays"
        args: list = []
        if status:
            q += " WHERE status=?"
            args.append(status)
        q += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self._conn() as c:
            rows = [dict(r) for r in c.execute(q, args)]
        for r in rows:
            r["tags"] = json.loads(r["tags"] or "[]")
        return rows

    # ---- listas próprias ----------------------------------------------------
    def create_list(self, name: str, description: str = "") -> int:
        with self._conn() as c:
            c.execute("INSERT OR IGNORE INTO lists (name, description, created_at) VALUES (?,?,?)",
                      (name, description, time.time()))
            return int(c.execute("SELECT id FROM lists WHERE name=?", (name,)).fetchone()["id"])

    def add_to_list(self, name: str, items: list[dict]) -> int:
        list_id = self.create_list(name)
        with self._conn() as c:
            pos = c.execute("SELECT COALESCE(MAX(position), -1) p FROM list_items WHERE list_id=?",
                            (list_id,)).fetchone()["p"]
            for item in items:
                pos += 1
                c.execute(
                    "INSERT INTO games (slug, name) VALUES (?,?) ON CONFLICT(slug) DO NOTHING",
                    (item["slug"], item.get("name") or item["slug"]),
                )
                c.execute("INSERT OR REPLACE INTO list_items (list_id, slug, note, position) "
                          "VALUES (?,?,?,?)", (list_id, item["slug"], item.get("note"), pos))
        return list_id

    def get_lists(self) -> list[dict]:
        with self._conn() as c:
            lists = [dict(r) for r in c.execute("SELECT * FROM lists ORDER BY id")]
            for lst in lists:
                lst["items"] = [
                    dict(r) for r in c.execute(
                        "SELECT li.slug, li.note, g.name, g.image FROM list_items li "
                        "LEFT JOIN games g ON g.slug=li.slug WHERE li.list_id=? ORDER BY li.position",
                        (lst["id"],))
                ]
        return lists

    def remove_from_list(self, name: str, slug: str) -> bool:
        with self._conn() as c:
            row = c.execute("SELECT id FROM lists WHERE name=?", (name,)).fetchone()
            if not row:
                return False
            return c.execute("DELETE FROM list_items WHERE list_id=? AND slug=?",
                             (row["id"], slug)).rowcount > 0

    def delete_list(self, name: str) -> bool:
        with self._conn() as c:
            row = c.execute("SELECT id FROM lists WHERE name=?", (name,)).fetchone()
            if not row:
                return False
            c.execute("DELETE FROM list_items WHERE list_id=?", (row["id"],))
            c.execute("DELETE FROM lists WHERE id=?", (row["id"],))
            return True

    # ---- meta ---------------------------------------------------------------
    def set_meta(self, key: str, value) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?,?)", (key, json.dumps(value)))

    def get_meta(self, key: str, default=None):
        with self._conn() as c:
            row = c.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default


def _game_row(row: sqlite3.Row) -> dict:
    d = dict(row)
    for key in ("genres", "platforms", "developers", "publishers"):
        d[key] = json.loads(d[key]) if d.get(key) else []
    return d
