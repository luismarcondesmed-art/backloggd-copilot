import sys

import pytest

from backloggd_copilot import default_browser as db


def test_exe_from_command():
    cmd = '"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe" --single-argument %1'
    assert db.exe_from_command(cmd) == "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"
    assert db.exe_from_command("/usr/bin/google-chrome-stable %U") == "/usr/bin/google-chrome-stable"


@pytest.mark.parametrize("text,name", [
    ("MSEdgeHTM C:\\...\\msedge.exe", "Microsoft Edge"),
    ("ChromeHTML C:\\...\\chrome.exe", "Google Chrome"),
    ("brave-browser.desktop", "Brave"),
    ("com.vivaldi.vivaldi", "Vivaldi"),
])
def test_classify_chromium_family(text, name):
    assert db.classify(text) == name


@pytest.mark.parametrize("text", ["FirefoxURL-308046B0AF4A39CB", "com.apple.safari"])
def test_classify_unsupported(text):
    with pytest.raises(db.UnsupportedBrowserError):
        db.classify(text)


def test_browser_session_uses_default_browser(monkeypatch):
    """Sem variáveis de ambiente, o lançamento usa o executável do navegador padrão."""
    import asyncio

    from backloggd_copilot.browser import BrowserSession

    monkeypatch.delenv("BACKLOGGD_COPILOT_CHROME", raising=False)
    monkeypatch.delenv("BACKLOGGD_COPILOT_CHANNEL", raising=False)
    monkeypatch.setattr(db, "detect", lambda: db.DefaultBrowser("Microsoft Edge", "C:/edge/msedge.exe"))
    seen = {}

    class FakeChromium:
        async def launch_persistent_context(self, pdir, **opts):
            seen.update(opts)
            return "ctx"

    s = BrowserSession()
    s._pw = type("PW", (), {"chromium": FakeChromium()})()
    assert asyncio.run(s._launch()) == "ctx"
    assert seen["executable_path"] == "C:/edge/msedge.exe" and "channel" not in seen
    assert s.browser_name == "Microsoft Edge"


@pytest.mark.skipif(sys.platform != "win32", reason="detecção real só no Windows desta máquina")
def test_detect_on_this_machine():
    found = db.detect()
    assert found.name in db.CHROMIUM_FAMILY.values() and found.executable
