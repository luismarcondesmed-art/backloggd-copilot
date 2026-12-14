"""Login automático e ações na conta contra um Backloggd falso, no navegador padrão.

O "site" aqui é um handler de rotas do Playwright que guarda o estado de um jogo e das listas e
responde às mesmas rotas que o JavaScript do Backloggd chama (ver actions.py). Prova que o código
lê o estado, só chama o que precisa e confere o resultado; não prova que o site real não mudou —
isso é a verificação ao vivo.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, urlparse

import pytest

from backloggd_copilot import actions, config, credentials
from backloggd_copilot.browser import BrowserSession, LoginFailedError, NotLoggedInError
from backloggd_copilot.parse import Card
from backloggd_copilot.service import Copilot

from .test_logger_mock import browser  # noqa: F401 — fixture do navegador padrão

TOKEN = "tok-123"
PLAY_STATUS = {"5": "played", "0": "completed", "3": "retired", "4": "shelved", "2": "abandoned"}


class FakeBackloggd:
    def __init__(self, password: str = "certa"):
        self.password = password
        self.logged = False
        self.calls: list[tuple[str, str]] = []
        self.game = {"played": False, "played_type": "", "playing": False, "backlog": True,
                     "wishlist": False, "rating": 0, "liked": False}
        self.lists = {"101": {"name": "Favoritos", "has": False}}

    # ---- páginas -----------------------------------------------------------
    def home(self) -> str:
        banner = '<div id="welcome-banner"><a href="/u/Tester/">Oi</a></div>' if self.logged else ""
        return f'<html><head><meta name="csrf-token" content="{TOKEN}"></head><body>{banner}</body></html>'

    def login_page(self, error: str = "") -> str:
        alert = f'<div class="alert">{error}</div>' if error else ""
        return f"""<html><body>{alert}<form id="log-in-form" method="post" action="/users/sign_in/">
          <input id="user_login" name="user[login]"><input id="user_password" type="password" name="user[password]">
          <input id="user_remember_me" type="checkbox" name="user[remember_me]" value="1">
          <button id="log-in-btn" type="submit">Log in</button></form></body></html>"""

    def game_page(self) -> str:
        g = self.game

        def box(name, extra=""):
            fill = " btn-play-fill" if g[name] else ""
            return (f'<div class="{name}-btn-container{fill} col" game_id="1">'
                    f'<button class="button-link btn-play" play_type="{extra}">{name}</button></div>')

        stars = "".join(
            f'<input class="star-radio" game_id="1" id="rating_{v}_1" name="rating_1" type="radio" value="{v}"'
            f'{" checked" if g["rating"] == v else ""}><label for="rating_{v}_1"></label>' for v in range(10, 0, -1))
        liked = " toggled" if g["liked"] else ""
        return f"""<html><head><meta name="csrf-token" content="{TOKEN}"></head><body>
          <div class="game-title-section"><h1>Jogo Teste</h1></div>
          <div class="side-section"><div class="star-rating-field rating-log">{stars}
            <button class="cancel-rating" id="delete_rating_1" game_log_id="55"></button></div>
          <div class="row logging-btns small-log-btns" id="buttons">
            {box("played", g["played_type"] if g["played"] else "")}{box("playing")}{box("backlog")}{box("wishlist")}
          </div>
          <button class="btn like-game-btn{liked}" game_id="1">♥</button></div></body></html>"""

    def lists_fragment(self) -> str:
        rows = "".join(
            f'<div id="list_{i}"><input type="checkbox" class="add_list_checkbox" id="add_list_checkbox_{i}" '
            f'list_id="{i}" existing="{str(lst["has"]).lower()}"><label for="add_list_checkbox_{i}">'
            f'{lst["name"]} <small>{"(in list)" if lst["has"] else ""}</small></label></div>'
            for i, lst in self.lists.items())
        return f'<div class="col">{rows}</div>'

    # ---- rotas -------------------------------------------------------------
    async def handle(self, route):
        req = route.request
        url = urlparse(req.url)
        path, method = url.path, req.method
        if url.netloc != "backloggd.com":
            return await route.abort()
        form = parse_qs(req.post_data or "")
        html = lambda body: route.fulfill(status=200, content_type="text/html", body=body)  # noqa: E731
        ok = lambda data=None: route.fulfill(status=200, content_type="application/json",  # noqa: E731
                                             body=json.dumps(data or {}))
        if method in ("POST", "PATCH", "DELETE") and path != "/users/sign_in/":
            if req.headers.get("x-csrf-token") != TOKEN:
                return await route.fulfill(status=422, body="bad token")
            self.calls.append((method, path))
        if path == "/":
            return await html(self.home())
        if path == "/login/":
            return await html(self.home() if self.logged else self.login_page())
        if path == "/users/sign_in/":
            if form.get("user[password]", [""])[0] == self.password and form.get("user[remember_me]"):
                self.logged = True
                return await route.fulfill(status=302, headers={"Location": "https://backloggd.com/"})
            return await html(self.login_page("Invalid Login or password."))
        if not self.logged:
            return await route.fulfill(status=401, body="login")
        g = self.game
        if path == "/games/jogo-teste/":
            return await html(self.game_page())
        if path == "/log/" and method == "POST":
            kind = form["type"][0]
            key = "played" if kind == "play" else kind
            g[key] = not g[key]
            if key == "played":
                g["played_type"] = "played" if g["played"] else ""
            return await ok({"status": g["played_type"]})
        if path == "/log/status/" and method == "PATCH":
            g["played_type"] = PLAY_STATUS[form["status_id"][0]]
            return await ok({"status": g["played_type"]})
        if path == "/rate/1":
            g["rating"] = int(form["rating"][0])
            g["played"], g["played_type"] = True, g["played_type"] or "played"
            return await ok({"game_id": 1})
        if path == "/delete-rating/55":
            g["rating"] = 0
            return await ok()
        if path == "/like/game/1":
            g["liked"] = True
            return await ok()
        if path == "/unlike/game/1":
            g["liked"] = False
            return await ok()
        if path == "/render/user_lists":
            return await html(self.lists_fragment())
        if path == "/api/list/quick/1":
            for lid in form.get("to_add_ids[]", []):
                self.lists[lid]["has"] = True
            for lid in form.get("to_remove_ids[]", []):
                self.lists[lid]["has"] = False
            return await ok()
        if path == "/api/new-list/":
            lid = str(100 + len(self.lists) + 1)
            self.lists[lid] = {"name": form["title"][0], "has": False}
            return await ok({"new_url": f"/u/Tester/list/{lid}/"})
        return await route.fulfill(status=404, body="404")


@pytest.fixture
async def site(browser):  # noqa: F811
    fake = FakeBackloggd()
    page = await browser.new_page()
    page.set_default_timeout(30000)
    await page.route("**/*", fake.handle)
    session = BrowserSession(delay=0)
    session.page = page
    fake.session = session
    yield fake
    await page.close()


class FakeKeyring:
    def __init__(self):
        self.data = {}

    def set_password(self, service, user, pwd):
        self.data[(service, user)] = pwd

    def get_password(self, service, user):
        return self.data.get((service, user))

    def delete_password(self, service, user):
        self.data.pop((service, user), None)


@pytest.fixture
def keyring(monkeypatch):
    fake = FakeKeyring()
    monkeypatch.setattr(credentials, "_keyring", lambda: fake)
    monkeypatch.delenv("BACKLOGGD_LOGIN", raising=False)
    monkeypatch.delenv("BACKLOGGD_PASSWORD", raising=False)
    return fake


# ---- credenciais ---------------------------------------------------------------
def test_credentials_go_to_keyring_not_settings(keyring):
    credentials.save(" tester ", "s3nha")
    assert keyring.data == {("backloggd-copilot", "tester"): "s3nha"}
    assert "s3nha" not in config.settings_path().read_text(encoding="utf-8")
    assert credentials.load() == credentials.Credentials("tester", "s3nha")
    credentials.save("outro", "x")  # trocar de conta apaga a senha antiga
    assert list(keyring.data) == [("backloggd-copilot", "outro")]
    assert credentials.forget() and credentials.load() is None and keyring.data == {}


def test_credentials_from_env(keyring, monkeypatch):
    monkeypatch.setenv("BACKLOGGD_LOGIN", "envuser")
    monkeypatch.setenv("BACKLOGGD_PASSWORD", "envpass")
    assert credentials.load() == credentials.Credentials("envuser", "envpass")


def test_saving_clears_login_error(keyring):
    config.save_settings(login_error="Invalid")
    credentials.save("tester", "nova")
    assert "login_error" not in config.load_settings()


# ---- login automático ----------------------------------------------------------
async def test_require_login_uses_saved_password(site, keyring):
    credentials.save("tester", "certa")
    assert await site.session.require_login() == "Tester"
    assert site.logged and config.load_settings()["username"] == "Tester"


async def test_wrong_password_is_not_retried(site, keyring):
    credentials.save("tester", "errada")
    with pytest.raises(LoginFailedError, match="Invalid Login"):
        await site.session.require_login()
    assert config.load_settings()["login_error"]
    with pytest.raises(LoginFailedError, match="Reconecte"):  # segunda vez nem tenta
        await site.session.require_login()


async def test_without_credentials_asks_to_connect(site, keyring):
    with pytest.raises(NotLoggedInError, match="connect_account"):
        await site.session.require_login()


# ---- ações -----------------------------------------------------------------------
async def test_status_is_idempotent(site):
    site.logged = True
    r = await actions.set_status(site.session, "jogo-teste", "backlog", on=True)
    assert r["changed"] is False and r["backlog"] is True and site.calls == []
    r = await actions.set_status(site.session, "jogo-teste", "backlog", on=False)
    assert r["changed"] and r["backlog"] is False and site.calls == [("POST", "/log/")]


async def test_played_with_type(site):
    site.logged = True
    r = await actions.set_status(site.session, "jogo-teste", "played", played_type="completed")
    assert r["played"] and r["played_type"] == "completed"
    assert site.calls == [("POST", "/log/"), ("PATCH", "/log/status/")]
    with pytest.raises(actions.ActionError):
        await actions.set_status(site.session, "jogo-teste", "backlog", played_type="completed")


async def test_rate_and_unrate(site):
    site.logged = True
    r = await actions.rate(site.session, "jogo-teste", 4.5)
    assert r["rating"] == 4.5 and site.game["rating"] == 9
    assert (await actions.rate(site.session, "jogo-teste", 4.5))["changed"] is False
    r = await actions.rate(site.session, "jogo-teste", 0)
    assert r["rating"] is None and site.calls[-1] == ("DELETE", "/delete-rating/55")
    with pytest.raises(actions.ActionError, match="0,5 a 5"):
        await actions.rate(site.session, "jogo-teste", 4.3)


async def test_like_toggle(site):
    site.logged = True
    assert (await actions.like(site.session, "jogo-teste", True))["liked"] is True
    assert (await actions.like(site.session, "jogo-teste", True))["changed"] is False
    assert (await actions.like(site.session, "jogo-teste", False))["liked"] is False


async def test_lists_create_add_remove(site):
    site.logged = True
    created = await actions.create_list(site.session, "RPGs curtos")
    assert created["url"].startswith("/u/Tester/list/")
    r = await actions.update_lists(site.session, "jogo-teste", add=["rpgs curtos", "Favoritos"])
    assert r["added"] == 2 and sorted(r["lists"]) == ["Favoritos", "RPGs curtos"]
    r = await actions.update_lists(site.session, "jogo-teste", add=["Favoritos"], remove=["RPGs curtos"])
    assert (r["added"], r["removed"], r["lists"]) == (0, 1, ["Favoritos"])
    with pytest.raises(actions.ActionError, match="não existe"):
        await actions.update_lists(site.session, "jogo-teste", add=["Inexistente"])


async def test_service_mirrors_changes_in_cache(site, keyring, store):
    credentials.save("tester", "certa")
    store.upsert_cards("backlog", [Card(name="Jogo Teste", slug="jogo-teste")])

    @asynccontextmanager
    async def factory():
        yield site.session

    cp = Copilot(store=store, session_factory=factory, progress=None)
    await cp.set_status("Jogo Teste", "backlog", on=False)
    await cp.rate("jogo-teste", 4)
    rows = {(r["list_type"], r["user_rating"]) for r in store.library(limit=100) if r["slug"] == "jogo-teste"}
    assert rows == {("played", 4.0)}
