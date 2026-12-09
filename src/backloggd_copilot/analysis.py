"""Análises da biblioteca a partir do cache local (sem navegador)."""

from __future__ import annotations

from collections import Counter, defaultdict
from statistics import mean

from .store import Store

RATING_STEPS = [x / 2 for x in range(1, 11)]  # 0.5 … 5.0


def decade_of(year: str | None) -> str | None:
    if not year:
        return None
    digits = "".join(ch for ch in str(year)[:4] if ch.isdigit())
    if len(digits) != 4:
        return None
    return f"{int(digits) // 10 * 10}s"


def _top(counter: Counter, n: int) -> list[dict]:
    return [{"name": k, "count": v} for k, v in counter.most_common(n)]


def summary(store: Store, top: int = 10, min_rated: int = 2) -> dict:
    """Resumo da biblioteca: contagens, notas, gêneros, plataformas, décadas e média por gênero."""
    rows = store.library(limit=100_000)
    counts = store.counts()

    unique: dict[str, dict] = {}
    for r in rows:
        unique.setdefault(r["slug"], r)

    rated = [r for r in rows if r["list_type"] == "played" and r["user_rating"] is not None]
    ratings = [r["user_rating"] for r in rated]
    distribution = {str(step): 0 for step in RATING_STEPS}
    for value in ratings:
        key = str(float(value))
        if key in distribution:
            distribution[key] += 1

    genres: Counter = Counter()
    platforms: Counter = Counter()
    decades: Counter = Counter()
    for g in unique.values():
        genres.update(g["genres"])
        platforms.update(g["platforms"])
        dec = decade_of(g.get("year"))
        if dec:
            decades[dec] += 1

    by_genre: dict[str, list[float]] = defaultdict(list)
    for r in rated:
        for genre in r["genres"]:
            by_genre[genre].append(r["user_rating"])
    genre_avg = sorted(
        ({"genre": k, "avg": round(mean(v), 2), "count": len(v)}
         for k, v in by_genre.items() if len(v) >= min_rated),
        key=lambda x: (-x["avg"], -x["count"]),
    )

    enriched = sum(1 for g in unique.values() if g.get("enriched_at"))
    best = sorted(rated, key=lambda r: (-r["user_rating"], r["name"]))[:top]

    return {
        "counts": {k: counts.get(k, 0) for k in ("played", "playing", "backlog", "wishlist")},
        "unique_games": len(unique),
        "rated": len(ratings),
        "avg_rating": round(mean(ratings), 2) if ratings else None,
        "rating_distribution": distribution,
        "top_genres": _top(genres, top),
        "top_platforms": _top(platforms, top),
        "decades": [{"name": k, "count": decades[k]} for k in sorted(decades)],
        "avg_by_genre": genre_avg,
        "best_rated": [{"slug": r["slug"], "name": r["name"], "rating": r["user_rating"]} for r in best],
        "details_coverage": {"enriched": enriched, "total": len(unique)},
        "last_sync": store.get_meta("last_sync_at"),
    }
