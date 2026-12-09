"""Salva HTML real de páginas públicas do Backloggd em tests/fixtures/ (uso de desenvolvimento).

    uv run python scripts/save_fixtures.py [usuario]

Com um usuário, salva também a 1ª página da lista "played" dele. Usa um perfil temporário,
separado do perfil logado.
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "tests" / "fixtures"

PAGES = {
    "game_hades.html": "/games/hades--1/",
    "popular_rpg.html": "/games/lib/popular/genre:role-playing-rpg/",
    "popular_rpg_obscure.html": "/games/lib/popular/genre:role-playing-rpg;obscurity:80/",
}


async def main() -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        os.environ["BACKLOGGD_COPILOT_HOME"] = tmp
        from backloggd_copilot.browser import BlockedError, BrowserSession

        pages = dict(PAGES)
        if len(sys.argv) > 1:
            pages["list_played.html"] = f"/u/{sys.argv[1]}/games/played/by/added/"
        OUT.mkdir(parents=True, exist_ok=True)
        async with BrowserSession() as s:
            for name, path in pages.items():
                try:
                    html = await s.get_html(path)
                except BlockedError as e:
                    print(f"{name}: bloqueado ({e})")
                    continue
                (OUT / name).write_text(html, encoding="utf-8")
                print(f"{name}: {len(html)} bytes ({s.page.url}, {s.browser_name})")


if __name__ == "__main__":
    asyncio.run(main())
