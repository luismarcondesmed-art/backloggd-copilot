"""Parsers de HTML do Backloggd (funções puras, testáveis sem navegador).

Os seletores seguem a estrutura observada no projeto snekloggd (MIT) e podem quebrar se o
site mudar: por isso ficam isolados aqui.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from bs4 import BeautifulSoup


@dataclass
class Card:
    name: str
    slug: str
    image: str = ""
    game_id: int | None = None
    rating: float | None = None  # nota do usuário (0.5-5), só nas listas "played"


@dataclass
class GameInfo:
    slug: str
    name: str
    game_id: int | None = None
    year: str | None = None
    genres: list[str] = field(default_factory=list)
    platforms: list[str] = field(default_factory=list)
    developers: list[str] = field(default_factory=list)  # estúdio (1º nome do subtítulo)
    publishers: list[str] = field(default_factory=list)
    avg_rating: float | None = None
    rating_count: int | None = None
    description: str = ""
    image: str = ""
    loggable: bool = True
    base_game_slug: str | None = None
    genre_slugs: dict[str, str] = field(default_factory=dict)  # "RPG" → "role-playing-rpg"


def _slug_from_href(href: str) -> str:
    parts = [p for p in href.split("/") if p]
    if len(parts) >= 2 and parts[0] == "games":
        return parts[1]
    return ""


def parse_cards(html: str) -> list[Card]:
    """Extrai os cartões `div.game-cover` (listas de usuário e páginas de populares)."""
    soup = BeautifulSoup(html, "html.parser")
    cards: list[Card] = []
    seen: set[str] = set()
    for el in soup.select("div.game-cover"):
        img = el.select_one("img")
        if img is None:
            continue
        name = str(img.get("alt", "")).strip()
        if not name:
            continue
        link = el.select_one("a[href*='/games/']") or el.find_parent("a", href=re.compile(r"/games/"))
        slug = _slug_from_href(str(link.get("href", ""))) if link else ""
        if not slug or slug in seen:
            continue
        seen.add(slug)
        gid = None
        raw_id = el.get("game_id")
        if raw_id and str(raw_id).isdigit():
            gid = int(str(raw_id))
        rating = None
        raw_rating = el.get("data-rating")
        if raw_rating and str(raw_rating).isdigit():
            rating = int(str(raw_rating)) / 2.0
        cards.append(
            Card(name=name, slug=slug, image=str(img.get("src") or img.get("data-src") or ""),
                 game_id=gid, rating=rating)
        )
    return cards


def parse_game_page(html: str, slug: str) -> GameInfo:
    """Extrai metadados de `/games/<slug>/`."""
    soup = BeautifulSoup(html, "html.parser")
    meta = soup.select_one("#game-page-meta")
    game_id = None
    name = slug
    if meta is not None:
        raw = str(meta.get("data-game-id", ""))
        game_id = int(raw) if raw.isdigit() else None
        name = str(meta.get("data-name") or slug)

    avg = count = None
    description = image = ""
    ld_tag = soup.select_one('script[type="application/ld+json"]')
    if ld_tag is not None and ld_tag.string:
        try:
            ld = json.loads(ld_tag.string)
        except json.JSONDecodeError:
            ld = {}
        try:
            avg = round(float(ld["ratingValue"]), 2)
        except (KeyError, TypeError, ValueError):
            pass
        try:
            count = int(ld["ratingCount"])
        except (KeyError, TypeError, ValueError):
            pass
        item = ld.get("itemReviewed", {}) if isinstance(ld, dict) else {}
        description = item.get("description", "") or ""
        image = item.get("image", "") or ""
    if not description:
        summary = soup.select_one("#collapseSummary")
        if summary is not None:
            description = summary.get_text(strip=True)
    if not image:
        og = soup.select_one("meta[property='og:image']")
        if og is not None:
            image = str(og.get("content", ""))

    year_a = soup.select_one("a.game-year")
    year = year_a.get_text(strip=True) if year_a else None

    def uniq(selector: str) -> list[str]:
        out: list[str] = []
        for a in soup.select(selector):
            text = a.get_text(strip=True)
            if text and text not in out:
                out.append(text)
        return out

    genres = uniq('a[href*="genre:"]')
    genre_slugs: dict[str, str] = {}
    for a in soup.select('a[href*="genre:"]'):
        m = re.search(r"genre:([a-z0-9-]+)", str(a.get("href", "")))
        if m and a.get_text(strip=True):
            genre_slugs.setdefault(a.get_text(strip=True), m.group(1))
    platforms = uniq('a[href*="release_platform:"]')
    # A página mostra "by <estúdio>, <publicadora>" sem rotular os papéis. Em 249 jogos reais o
    # 1º nome foi sempre o estúdio e o resto, a publicadora (nunca mais de dois nomes).
    companies = uniq('.game-subtitle a[href*="/company/"]')
    developers, publishers = companies[:1], companies[1:]

    # Edições e jogos mesclados não aceitam log: o link aponta para o jogo base.
    log_btn = soup.select_one(".side-section .d-none.d-md-flex .log-editor-btn")
    base = soup.select_one(".side-section p a[href^='/games/']")
    base_slug = _slug_from_href(str(base.get("href", ""))) if base is not None else None
    loggable = log_btn is not None or base is None

    return GameInfo(
        slug=slug, name=name, game_id=game_id, year=year, genres=genres, platforms=platforms,
        developers=developers, publishers=publishers, avg_rating=avg, rating_count=count, description=description,
        image=image, loggable=loggable, base_game_slug=None if loggable else base_slug,
        genre_slugs=genre_slugs,
    )


def parse_autocomplete(payload: str | dict) -> list[dict]:
    """Resposta de `/autocomplete.json?query=...`."""
    data = json.loads(payload) if isinstance(payload, str) else payload
    out = []
    for s in data.get("suggestions", []):
        d = s.get("data", {})
        if d.get("slug"):
            out.append({"slug": d["slug"], "title": d.get("title", ""), "year": d.get("year"),
                        "game_id": d.get("id")})
    return out


def looks_blocked(html: str) -> bool:
    """Heurística: a página é um desafio/bloqueio anti-bot e não o site de verdade."""
    head = html[:6000].lower()
    markers = ("checking your browser", "bunny shield", "just a moment", "captcha", "access denied",
               "anubis", "botstopper", "within.website")
    return any(m in head for m in markers) and "game-cover" not in html and "welcome-banner" not in html
