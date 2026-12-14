"""Ações na conta do Backloggd: status (played/playing/backlog/wishlist), nota, curtir e listas.

Cada botão da página do jogo é um *toggle* que chama uma rota do próprio site (lidas do JavaScript
do Backloggd em 14/12/2026):

    status ........ POST  /log/            type=play|playing|backlog|wishlist, game_id
    tipo de played  PATCH /log/status/     game_id, status_id
    nota .......... POST  /rate/<game_id>  rating=1..10 (meias estrelas)
    tirar nota .... DELETE /delete-rating/<game_log_id>
    curtir ........ POST  /like/game/<id>  |  DELETE /unlike/game/<id>
    listas ........ GET   /render/user_lists?game_id=  |  POST /api/list/quick/<game_id>
    nova lista .... POST  /api/new-list/   type=unranked|ranked, title

Aqui primeiro se lê o estado da página e só se chama a rota quando algo precisa mudar, então
"coloca no backlog" nunca vira "tira do backlog". As chamadas saem do navegador logado, com o token
CSRF da própria página, como o JavaScript do site faz.
"""

from __future__ import annotations

import json
import re

from bs4 import BeautifulSoup

STATUSES = ("played", "playing", "backlog", "wishlist")
# id → status_id do modal "Set your played status"
PLAYED_TYPES = {"played": 5, "completed": 0, "retired": 3, "shelved": 4, "abandoned": 2}
BASE_GAME_LINK = ".side-section p a[href^='/games/']"


class ActionError(RuntimeError):
    pass


_STATE_JS = """
() => {
  const box = n => document.querySelector(`#buttons.small-log-btns .${n}-btn-container`)
                || document.querySelector(`.${n}-btn-container`);
  const played = box('played');
  if (!played) return null;
  const id = played.getAttribute('game_id');
  const filled = n => !!box(n) && box(n).classList.contains('btn-play-fill');
  const checked = document.querySelector(`.star-rating-field.rating-log input[name="rating_${id}"]:checked`);
  const del = document.querySelector(`#delete_rating_${id}`);
  const like = document.querySelector(`.like-game-btn[game_id="${id}"]`);
  const title = document.querySelector('.game-title-section h1, h1');
  return {
    game_id: id,
    name: title ? title.textContent.trim() : null,
    played: filled('played'),
    played_type: filled('played') ? (played.querySelector('button')?.getAttribute('play_type') || 'played') : null,
    playing: filled('playing'), backlog: filled('backlog'), wishlist: filled('wishlist'),
    rating: checked ? Number(checked.value) / 2 : null,
    game_log_id: del ? del.getAttribute('game_log_id') : null,
    liked: like ? like.classList.contains('toggled') : null,
  };
}
"""

_AJAX_JS = """
async ({method, url, data}) => {
  const token = document.querySelector('meta[name="csrf-token"]')?.content || '';
  const body = new URLSearchParams();
  for (const [k, v] of Object.entries(data || {})) {
    if (Array.isArray(v)) v.forEach(x => body.append(k + '[]', x));
    else if (v !== null && v !== undefined) body.append(k, v);
  }
  const opts = {method, credentials: 'same-origin', headers: {
    'X-CSRF-Token': token, 'X-Requested-With': 'XMLHttpRequest',
    'Accept': 'application/json, text/javascript, */*; q=0.01'}};
  if (method !== 'GET') {
    opts.headers['Content-Type'] = 'application/x-www-form-urlencoded; charset=UTF-8';
    opts.body = body.toString();
  }
  const r = await fetch(url, opts);
  return {status: r.status, text: await r.text()};
}
"""


async def ajax(session, method: str, url: str, data: dict | None = None) -> str:
    res = await session.page.evaluate(_AJAX_JS, {"method": method, "url": url, "data": data or {}})
    if res["status"] >= 400:
        hint = {401: "confirme seu e-mail no Backloggd", 403: "ação não permitida para este jogo",
                422: "sessão expirada (token CSRF)"}.get(res["status"], "")
        raise ActionError(f"{method} {url} → HTTP {res['status']}{': ' + hint if hint else ''}")
    return res["text"]


async def game_state(session, slug: str) -> dict:
    """Abre a página do jogo (seguindo para o jogo base, se for edição) e lê o seu estado."""
    await session.get_html(f"/games/{slug}/")
    for _ in range(3):
        state = await session.page.evaluate(_STATE_JS)
        if state:
            m = re.search(r"/games/([^/]+)/", session.page.url)
            state["slug"] = m.group(1) if m else slug
            return state
        base = session.page.locator(BASE_GAME_LINK)
        if await base.count() == 0:
            break
        await session.get_html(await base.first.get_attribute("href"))
    raise ActionError(f"{slug}: a página não tem os botões de status (jogo inexistente ou sem login?).")


async def set_status(session, slug: str, status: str, on: bool = True,
                     played_type: str | None = None) -> dict:
    status = status.lower()
    if status not in STATUSES:
        raise ActionError(f"Status inválido: {status!r}. Use: {', '.join(STATUSES)}.")
    if played_type is not None:
        played_type = played_type.lower()
        if status != "played" or played_type not in PLAYED_TYPES:
            raise ActionError(f"played_type vale só com status 'played': {', '.join(PLAYED_TYPES)}.")
    state = await game_state(session, slug)
    gid = state["game_id"]
    changed = False
    if state[status] != on:
        await ajax(session, "POST", "/log/", {"type": "play" if status == "played" else status, "game_id": gid})
        changed = True
    if status == "played" and on and played_type and state.get("played_type") != played_type:
        await ajax(session, "PATCH", "/log/status/", {"game_id": gid, "status_id": PLAYED_TYPES[played_type]})
        changed = True
    after = await game_state(session, state["slug"]) if changed else state
    if after[status] != on:
        raise ActionError(f"O Backloggd não confirmou a mudança de {status} em {state['slug']}.")
    return {"changed": changed, **after}


async def rate(session, slug: str, stars: float | None) -> dict:
    """Dá nota de 0,5 a 5 estrelas (passos de 0,5). `None`/0 remove a nota."""
    state = await game_state(session, slug)
    if not stars:
        if state["rating"] is None:
            return {"changed": False, **state}
        if not state["game_log_id"]:
            raise ActionError("Não achei o registro da nota para remover.")
        await ajax(session, "DELETE", f"/delete-rating/{state['game_log_id']}")
    else:
        half = round(float(stars) * 2)
        if not 1 <= half <= 10 or abs(float(stars) * 2 - half) > 1e-6:
            raise ActionError("A nota vai de 0,5 a 5, em passos de 0,5.")
        if state["rating"] == half / 2:
            return {"changed": False, **state}
        await ajax(session, "POST", f"/rate/{state['game_id']}", {"rating": half})
    after = await game_state(session, state["slug"])
    if (after["rating"] or 0) != (float(stars or 0)):
        raise ActionError(f"O Backloggd não confirmou a nota de {state['slug']}.")
    return {"changed": True, **after}


async def like(session, slug: str, on: bool = True) -> dict:
    state = await game_state(session, slug)
    if state["liked"] == on:
        return {"changed": False, **state}
    if on:
        await ajax(session, "POST", f"/like/game/{state['game_id']}")
    else:
        await ajax(session, "DELETE", f"/unlike/game/{state['game_id']}")
    state["liked"] = on
    return {"changed": True, **state}


# ---- listas do Backloggd -----------------------------------------------------
def parse_user_lists(fragment: str) -> list[dict]:
    """Lê o HTML de /render/user_lists (as listas do usuário com a marca de 'já está na lista')."""
    soup = BeautifulSoup(fragment, "html.parser")
    out = []
    for box in soup.select("input.add_list_checkbox"):
        lid = box.get("list_id")
        if not lid:
            continue
        row = soup.select_one(f"#list_{lid}") or box.parent
        label = soup.select_one(f"label[for='{box.get('id')}']") if box.get("id") else None
        node = label or row
        name = ""
        if node is not None:
            clone = BeautifulSoup(str(node), "html.parser")
            for small in clone.select("small"):
                small.decompose()
            name = " ".join(clone.get_text(" ", strip=True).split())
        out.append({"id": lid, "name": name, "has_game": box.get("existing") == "true"})
    return out


async def remote_lists(session, slug: str) -> list[dict]:
    state = await game_state(session, slug)
    frag = await ajax(session, "GET", f"/render/user_lists?game_id={state['game_id']}")
    return parse_user_lists(frag)


async def create_list(session, title: str, ranked: bool = False) -> dict:
    title = title.strip()
    if not title:
        raise ActionError("A lista precisa de um título.")
    if not session.page.url.startswith("https://backloggd.com"):
        await session.get_html("/")
    text = await ajax(session, "POST", "/api/new-list/",
                      {"type": "ranked" if ranked else "unranked", "title": title})
    try:
        url = json.loads(text).get("new_url")
    except (json.JSONDecodeError, AttributeError):
        url = None
    return {"title": title, "ranked": ranked, "url": url}


def _match(lists: list[dict], wanted: list[str]) -> list[dict]:
    found = []
    for w in wanted:
        key = str(w).strip().lower()
        hit = next((lst for lst in lists if lst["id"] == key or lst["name"].lower() == key), None)
        if hit is None:
            names = ", ".join(lst["name"] for lst in lists) or "nenhuma"
            raise ActionError(f"Lista {w!r} não existe no Backloggd (suas listas: {names}).")
        found.append(hit)
    return found


async def update_lists(session, slug: str, add: list[str] | None = None,
                       remove: list[str] | None = None) -> dict:
    """Põe/tira o jogo das listas do Backloggd, pelo nome (ou id) da lista."""
    state = await game_state(session, slug)
    lists = parse_user_lists(await ajax(session, "GET", f"/render/user_lists?game_id={state['game_id']}"))
    to_add = [lst["id"] for lst in _match(lists, add or []) if not lst["has_game"]]
    to_remove = [lst["id"] for lst in _match(lists, remove or []) if lst["has_game"]]
    if to_add or to_remove:
        await ajax(session, "POST", f"/api/list/quick/{state['game_id']}",
                   {"to_add_ids": to_add, "to_remove_ids": to_remove})
    after = parse_user_lists(await ajax(session, "GET", f"/render/user_lists?game_id={state['game_id']}"))
    return {"slug": state["slug"], "name": state["name"], "added": len(to_add), "removed": len(to_remove),
            "lists": [lst["name"] for lst in after if lst["has_game"]]}
