"""Sincroniza a biblioteca do Backloggd (played/playing/backlog/wishlist) para o SQLite local."""

from __future__ import annotations

from typing import Callable

from . import config
from .parse import parse_autocomplete, parse_cards, parse_game_page
from .store import Store

Progress = Callable[[str], None]


def list_path(username: str, list_type: str, page: int = 1) -> str:
    """URL atual das listas (verificada em 09/12/2026). O formato antigo
    `/u/<user>/<lista>/added/?page=N` redireciona para este, mas perde o `?page=`."""
    return f"/u/{username}/games/{list_type}/by/added/" + (f"?page={page}" if page > 1 else "")


async def sync_lists(session, store: Store, username: str, lists=config.LIST_TYPES,
                     max_pages: int = 60, progress: Progress | None = None) -> dict[str, int]:
    """Lê as listas do usuário página a página. Para quando uma página não traz jogos novos."""
    result: dict[str, int] = {}
    for list_type in lists:
        seen: set[str] = set()
        position = 0
        for page_no in range(1, max_pages + 1):
            html = await session.get_html(list_path(username, list_type, page_no))
            cards = [c for c in parse_cards(html) if c.slug not in seen]
            if not cards:
                break
            store.upsert_cards(list_type, cards, start_position=position)
            seen.update(c.slug for c in cards)
            position += len(cards)
            if progress:
                progress(f"{list_type}: página {page_no}, {len(seen)} jogos")
        if seen:
            store.prune_list(list_type, seen)
        result[list_type] = len(seen)
    store.set_meta("last_sync_counts", result)
    return result


async def enrich(session, store: Store, limit: int = 40, progress: Progress | None = None) -> int:
    """Busca gêneros/plataformas/nota média dos jogos da biblioteca ainda sem detalhes."""
    done = 0
    for slug in store.needs_enrichment(limit=limit):
        html = await session.get_html(f"/games/{slug}/")
        info = parse_game_page(html, slug)
        store.save_game_info(info)
        done += 1
        if progress:
            progress(f"detalhes: {info.name} ({done}/{limit})")
    return done


async def search(session, query: str) -> list[dict]:
    return parse_autocomplete(await session.fetch_text(f"/autocomplete.json?query={_q(query)}"))


def _q(text: str) -> str:
    from urllib.parse import quote

    return quote(text, safe="")
