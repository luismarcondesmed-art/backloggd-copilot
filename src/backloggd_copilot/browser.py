"""Sessão do seu navegador padrão (via Playwright) com perfil persistente próprio.

Você faz login uma vez (`backloggd-copilot login`) e a sessão fica no perfil local. Nenhuma senha
é guardada por este projeto. Um lock de arquivo serializa o uso do perfil entre processos
(servidor MCP e interface web), já que o Chrome não aceita dois processos no mesmo perfil.
"""

from __future__ import annotations

import asyncio
import os
import re
from typing import Any

from filelock import FileLock

from . import config, default_browser
from .parse import looks_blocked


class BlockedError(RuntimeError):
    """O Backloggd respondeu com um desafio anti-bot em vez da página."""


class NotLoggedInError(RuntimeError):
    """Não há sessão logada no perfil do navegador."""


def _flag(name: str) -> bool:
    return os.environ.get(name, "").lower() in ("1", "true", "yes")


class BrowserSession:
    """Por padrão abre uma janela real minimizada: o Backloggd (BotStopper/Anubis) rejeita o modo
    headless, mas aceita o navegador com janela. BACKLOGGD_COPILOT_HEADED=1 mostra a janela
    normalmente; BACKLOGGD_COPILOT_HEADLESS=1 força o modo sem janela."""

    def __init__(self, headless: bool | None = None, delay: float = 1.0, minimized: bool | None = None):
        if headless is None:
            headless = _flag("BACKLOGGD_COPILOT_HEADLESS")
        if minimized is None:
            minimized = not _flag("BACKLOGGD_COPILOT_HEADED")
        self.headless = headless
        self.minimized = minimized and not headless
        self.delay = delay
        # thread_local=False: o lock é adquirido numa thread (asyncio.to_thread) e liberado no loop;
        # com o padrão thread-local a liberação não acontecia e a 2ª sessão do processo travava.
        self._lock = FileLock(str(config.lock_path()), timeout=300, thread_local=False)
        self.browser_name: str | None = None
        self._pw: Any = None
        self._ctx: Any = None
        self.page: Any = None

    async def __aenter__(self) -> "BrowserSession":
        from playwright.async_api import async_playwright

        await asyncio.to_thread(self._lock.acquire)
        try:
            self._pw = await async_playwright().start()
            self._ctx = await self._launch()
            self.page = self._ctx.pages[0] if self._ctx.pages else await self._ctx.new_page()
            self.page.set_default_timeout(30000)
        except Exception:
            await self._cleanup()
            raise
        return self

    async def __aexit__(self, *exc) -> None:
        await self._cleanup()

    async def _cleanup(self) -> None:
        try:
            if self._ctx:
                await self._ctx.close()
        finally:
            try:
                if self._pw:
                    await self._pw.stop()
            finally:
                self._ctx = self._pw = self.page = None
                if self._lock.is_locked:
                    self._lock.release()

    async def _launch(self):
        opts: dict[str, Any] = {
            "headless": self.headless,
            "viewport": {"width": 1440, "height": 900},
            "locale": "pt-BR",
        }
        if self.minimized:
            opts["args"] = ["--start-minimized"]
        # Sempre o navegador padrão do sistema (nunca o Chromium embutido do Playwright),
        # a menos que você aponte outro explicitamente.
        exe = os.environ.get("BACKLOGGD_COPILOT_CHROME")
        channel = os.environ.get("BACKLOGGD_COPILOT_CHANNEL")
        if exe:
            opts["executable_path"] = exe
            self.browser_name = exe
        elif channel:
            opts["channel"] = channel
            self.browser_name = channel
        else:
            found = default_browser.detect()
            opts["executable_path"] = found.executable
            self.browser_name = found.name
        # Perfil próprio do projeto: não mexe no perfil do seu navegador do dia a dia.
        pdir = str(config.profile_dir())
        try:
            return await self._pw.chromium.launch_persistent_context(pdir, **opts)
        except Exception as e:
            raise RuntimeError(
                f"Não consegui abrir o {self.browser_name}: {e}. Se ele estiver travado, feche as "
                "janelas abertas por este projeto e tente de novo."
            ) from e

    # ---- navegação ----------------------------------------------------------
    async def _dismiss_consent(self) -> None:
        try:
            btn = self.page.get_by_role("button", name=re.compile(r"^(accept|agree|i accept|consent)", re.I))
            if await btn.count() > 0:
                await btn.first.click(timeout=2000)
        except Exception:
            pass

    async def get_html(self, path: str, wait_challenge: float = 45.0) -> str:
        url = path if path.startswith("http") else config.BASE_URL + path
        await self.page.goto(url, wait_until="domcontentloaded")
        waited = 0.0
        html = await self.page.content()
        while looks_blocked(html) and waited < wait_challenge:
            await asyncio.sleep(2)
            waited += 2
            html = await self.page.content()
        if looks_blocked(html):
            raise BlockedError(
                f"Desafio anti-bot em {url}. Tente de novo ou rode com BACKLOGGD_COPILOT_HEADED=1."
            )
        await self._dismiss_consent()
        await asyncio.sleep(self.delay)
        return html

    async def fetch_text(self, path: str) -> str:
        """Faz um fetch() dentro da página (cookies e fingerprint do navegador real)."""
        if not self.page.url.startswith(config.BASE_URL):
            await self.get_html("/")
        return await self.page.evaluate(
            "async (u) => { const r = await fetch(u, {headers: {'X-Requested-With': 'XMLHttpRequest',"
            " 'Accept': 'application/json, text/javascript, */*'}}); return await r.text(); }",
            path,
        )

    async def whoami(self) -> str | None:
        await self.get_html("/")
        href = await self.page.get_attribute("#welcome-banner a", "href")
        if not href:
            return None
        m = re.search(r"/u/([^/]+)", href)
        return m.group(1) if m else None

    async def login(self, timeout: float = 300.0) -> str:
        """Abre a página de login (use headless=False) e espera você entrar."""
        await self.get_html("/login/")
        await self.page.wait_for_selector("#welcome-banner", timeout=timeout * 1000)
        user = await self.whoami()
        if not user:
            raise NotLoggedInError("Login não confirmado.")
        config.save_settings(username=user)
        return user

    async def require_login(self) -> str:
        user = await self.whoami()
        if not user:
            raise NotLoggedInError("Sem sessão logada. Rode `backloggd-copilot login` uma vez.")
        config.save_settings(username=user)
        return user
