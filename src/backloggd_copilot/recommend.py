"""Perfil de gosto e recomendações.

Perfil: para cada gênero, peso = média de (nota − média do usuário) × log(1 + n), usando os jogos
"played" com nota e detalhes. Gêneros que você avalia acima da sua média ganham peso positivo, e
quanto mais jogos no gênero, mais confiável o peso.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from statistics import mean

from . import config
from .parse import parse_cards
from .store import Store

COMMUNITY_WEIGHT = 0.4  # peso da nota média da comunidade (0-5) em torno de 3.0
MIN_EVIDENCE = 3  # nº mínimo de jogos avaliados para um gênero guiar o "descobrir"
MIN_STUDIO_GAMES = 2  # um estúdio só conta como "que você curte" com ≥ 2 jogos avaliados


def genre_slug(name: str, mapping: dict[str, str] | None = None) -> str | None:
    """Nome exibido → slug do filtro ('RPG' → 'role-playing-rpg').

    Usa o mapeamento colhido dos links das páginas de jogo; sem ele, tenta derivar do nome.
    Devolve None se não for um gênero conhecido.
    """
    if mapping and name in mapping:
        return mapping[name]
    if name in config.GENRES:
        return name
    s = name.lower().replace("&", " and ").replace("'", "")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s if s in config.GENRES else None


def taste_profile(store: Store, min_count: int = 1) -> dict:
    played = [r for r in store.library(list_type="played", limit=100_000)
              if r["user_rating"] is not None and r["genres"]]
    if not played:
        return {"user_avg": None, "rated_with_details": 0, "genres": [], "developers": []}
    user_avg = mean(r["user_rating"] for r in played)

    def weights(key: str) -> list[dict]:
        deltas: dict[str, list[float]] = defaultdict(list)
        for r in played:
            for item in r[key]:
                deltas[item].append(r["user_rating"] - user_avg)
        out = []
        for item, ds in deltas.items():
            if len(ds) < min_count:
                continue
            out.append({
                "name": item,
                "weight": round(mean(ds) * math.log1p(len(ds)), 3),
                "avg_delta": round(mean(ds), 2),
                "count": len(ds),
            })
        return sorted(out, key=lambda x: -x["weight"])

    return {
        "user_avg": round(user_avg, 2),
        "rated_with_details": len(played),
        "genres": weights("genres"),
        "developers": weights("developers"),
    }


def _score(game: dict, genre_w: dict[str, float], dev_w: dict[str, float]) -> tuple[float, list[str]]:
    reasons: list[str] = []
    score = 0.0
    hits = [(g, genre_w[g]) for g in game.get("genres", []) if g in genre_w]
    if hits:
        score += sum(w for _, w in hits) / math.sqrt(len(game["genres"]))
        good = [g for g, w in sorted(hits, key=lambda x: -x[1]) if w > 0]
        bad = [g for g, w in sorted(hits, key=lambda x: x[1]) if w < 0]
        if good:
            reasons.append("gêneros que você avalia bem: " + ", ".join(good[:3]))
        if bad:
            reasons.append("gêneros que você costuma avaliar abaixo da média: " + ", ".join(bad[:2]))
    devs = [(d, dev_w[d]) for d in game.get("developers", []) if d in dev_w and dev_w[d] > 0]
    if devs:
        score += max(w for _, w in devs) * 0.5
        reasons.append("estúdio que você curte: " + ", ".join(d for d, _ in devs[:2]))
    avg = game.get("avg_rating")
    if avg is not None:
        score += (avg - 3.0) * COMMUNITY_WEIGHT
        reasons.append(f"média da comunidade {avg:.1f}")
    return round(score, 3), reasons


def backlog_picks(store: Store, limit: int = 10, include_wishlist: bool = False) -> dict:
    """Backlog (e wishlist) por afinidade. Jogos que também estão em "played" (rejogar, terminar
    outra versão…) saem do ranking principal e vêm à parte em `already_played`."""
    profile = taste_profile(store)
    genre_w = {g["name"]: g["weight"] for g in profile["genres"]}
    dev_w = {d["name"]: d["weight"] for d in profile["developers"] if d["count"] >= MIN_STUDIO_GAMES}
    played = {g["slug"]: g["user_rating"] for g in store.library(list_type="played", limit=100_000)}
    lists = ["backlog"] + (["wishlist"] if include_wishlist else [])
    picks, replays, missing = [], [], 0
    seen: set[str] = set()
    for list_type in lists:
        for game in store.library(list_type=list_type, limit=100_000):
            if game["slug"] in seen:
                continue
            seen.add(game["slug"])
            if not game.get("enriched_at"):
                missing += 1
                continue
            score, reasons = _score(game, genre_w, dev_w)
            entry = {"slug": game["slug"], "name": game["name"], "list": list_type,
                     "year": game.get("year"), "genres": game["genres"],
                     "score": score, "reasons": reasons}
            if game["slug"] in played:
                entry["your_rating"] = played[game["slug"]]
                replays.append(entry)
            else:
                picks.append(entry)
    picks.sort(key=lambda p: -p["score"])
    replays.sort(key=lambda p: -p["score"])
    return {"picks": picks[:limit], "already_played": replays, "without_details": missing,
            "profile_ready": bool(genre_w)}


def popular_path(genre: str | None = None, obscurity: int | None = None, page: int = 1) -> str:
    """URL da página de populares do Backloggd com filtros (estrutura usada pelo snekloggd)."""
    filters = []
    if genre:
        filters.append(f"genre:{genre}")
    if obscurity is not None:
        filters.append(f"obscurity:{max(0, min(100, int(obscurity)))}")
    path = "/games/lib/popular/" + (";".join(filters) + "/" if filters else "")
    return path + (f"?page={page}" if page > 1 else "")


async def discover(session, store: Store, genres: list[str] | None = None,
                   obscurity: int | None = None, limit: int = 12, per_genre_pages: int = 1) -> dict:
    """Busca jogos populares nos seus gêneros favoritos que ainda não estão na sua biblioteca."""
    profile = taste_profile(store)
    mapping = store.get_meta("genre_slugs", {})
    lower = {k.lower(): k for k in mapping}
    by_name = {g["name"]: g for g in profile["genres"]}
    targets: list[tuple[str, str, dict | None]] = []  # (slug, nome exibido, dados do perfil)
    if genres:
        for g in genres:
            g = lower.get(g.strip().lower(), g.strip())
            slug = genre_slug(g, mapping)
            if slug:
                name = next((n for n in by_name if genre_slug(n, mapping) == slug), g)
                targets.append((slug, name, by_name.get(name)))
    else:
        # Prefere gêneros com evidência (≥ MIN_EVIDENCE jogos avaliados); se não houver, aceita menos.
        for min_count in (MIN_EVIDENCE, 1):
            for g in profile["genres"]:
                slug = genre_slug(g["name"], mapping)
                if slug and g["weight"] > 0 and g["count"] >= min_count:
                    targets.append((slug, g["name"], g))
                if len(targets) >= 3:
                    break
            if targets:
                break
    if not targets:
        targets = [("", "populares em geral", None)]

    owned = store.library_slugs()
    found: dict[str, dict] = {}
    for slug, name, data in targets:
        for page in range(1, per_genre_pages + 1):
            html = await session.get_html(popular_path(slug or None, obscurity, page))
            for card in parse_cards(html):
                if card.slug in owned:
                    continue
                entry = found.setdefault(card.slug, {"slug": card.slug, "name": card.name,
                                                     "image": card.image, "genres_matched": [],
                                                     "reasons": [], "score": 0.0})
                entry["genres_matched"].append(name)
                if data:
                    entry["score"] += data["weight"]
                    n = data["count"]
                    entry["reasons"].append(
                        f"popular em {name}, gênero que você avalia {data['avg_delta']:+.1f} "
                        f"em relação à sua média ({n} {'jogo' if n == 1 else 'jogos'})")
                else:
                    entry["reasons"].append(f"popular em {name}")
    results = sorted(found.values(), key=lambda e: (-len(e["genres_matched"]), -e["score"]))
    return {"genres": [n for _, n, _ in targets], "obscurity": obscurity, "results": results[:limit]}
