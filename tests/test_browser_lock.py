"""Regressão: duas sessões seguidas no mesmo processo (como no servidor MCP e na web)."""

import asyncio
import sys
import types

from backloggd_copilot.browser import BrowserSession


class _FakeCtx:
    pages = ["page"]

    async def close(self):
        pass


class _FakePW:
    async def stop(self):
        pass


def _fake_playwright(monkeypatch):
    class Starter:
        async def start(self):
            return _FakePW()

    mod = types.ModuleType("playwright.async_api")
    mod.async_playwright = lambda: Starter()
    monkeypatch.setitem(sys.modules, "playwright.async_api", mod)

    async def launch(self):
        return _FakeCtx()

    monkeypatch.setattr(BrowserSession, "_launch", launch)
    monkeypatch.setattr("backloggd_copilot.browser.BrowserSession.page", None, raising=False)


def test_lock_is_released_between_sessions(monkeypatch):
    _fake_playwright(monkeypatch)

    class Page:
        def set_default_timeout(self, ms):
            pass

    _FakeCtx.pages = [Page()]

    async def two_sessions():
        for _ in range(2):
            s = BrowserSession()
            s._lock.timeout = 3  # sem a correção, a 2ª sessão esperaria aqui até estourar
            async with s:
                assert s._lock.is_locked
            assert not s._lock.is_locked

    asyncio.run(asyncio.wait_for(two_sessions(), timeout=10))
