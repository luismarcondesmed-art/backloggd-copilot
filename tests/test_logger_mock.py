"""Roda o fluxo de `logger.log_play` no navegador padrão contra uma página-mock local.

A página imita só os IDs/classes que o logger usa (botão de log → Journal → calendário → modal →
salvar). Não prova que o site real ainda tem esses seletores — isso é a verificação ao vivo.
"""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from backloggd_copilot import logger

MOCK = """<!doctype html><html><body>
<div class="side-section"><div class="d-none d-md-flex"><button class="log-editor-btn" id="logbtn">Log</button></div></div>
<div id="journal-game-modal" style="display:none">
  <button id="journal-nav">Journal</button><button id="jump-to-today">Hoje</button>
  <button id="month-prev">&lt;</button>
  <table><tr id="days"></tr></table>
  <button id="btn-save-log">Save</button>
</div>
<div id="playthrough-modal-content" style="display:none">
  <input id="play_date_hours"><input id="play_date_minutes">
  <input type="checkbox" id="is_start_session" style="display:none"><label for="is_start_session">Started</label>
  <input type="checkbox" id="is_finish_session" style="display:none"><label for="is_finish_session">Finished</label>
  <textarea id="note"></textarea>
  <button id="play-date-update">Update</button>
</div>
<script>
const TODAY = "__TODAY__";
const existing = __EXISTING__;           // { "AAAA-MM-DD": [h, m] }
window.saved = null; window.sessions = {};
let month = new Date(TODAY + "T12:00:00"); let current = null;
const iso = d => d.toISOString().slice(0, 10);
function render() {
  const row = document.getElementById("days"); row.innerHTML = "";
  const y = month.getFullYear(), m = month.getMonth();
  const last = new Date(y, m + 1, 0).getDate();
  for (let d = 1; d <= last; d++) {
    const ds = iso(new Date(Date.UTC(y, m, d)));
    const td = document.createElement("td");
    td.className = "fc-daygrid-day" + (ds === TODAY ? " fc-day-today" : "");
    td.dataset.date = ds; td.textContent = d;
    if (existing[ds] || window.sessions[ds]) td.innerHTML += '<div class="fc-event">Played</div>';
    td.onclick = () => clickDay(td, ds);
    row.appendChild(td);
  }
}
function clickDay(td, ds) {
  if (!td.querySelector(".fc-event")) { window.sessions[ds] = existing[ds] || [0, 0]; td.innerHTML += '<div class="fc-event">Played</div>'; return; }
  current = ds;
  fetch("/open-date-modal/?date=" + ds).then(() => {
    const [h, m] = window.sessions[ds] || existing[ds] || [0, 0];
    document.getElementById("play_date_hours").value = h;
    document.getElementById("play_date_minutes").value = m;
    document.getElementById("playthrough-modal-content").style.display = "block";
  });
}
document.getElementById("logbtn").onclick = () => document.getElementById("journal-game-modal").style.display = "block";
document.getElementById("journal-nav").onclick = render;
document.getElementById("jump-to-today").onclick = () => { month = new Date(TODAY + "T12:00:00"); render(); };
document.getElementById("month-prev").onclick = () => { month = new Date(month.getFullYear(), month.getMonth() - 1, 15); render(); };
document.getElementById("play-date-update").onclick = () => {
  window.sessions[current] = [+document.getElementById("play_date_hours").value, +document.getElementById("play_date_minutes").value];
  window.lastFlags = {start: document.getElementById("is_start_session").checked, finish: document.getElementById("is_finish_session").checked,
                      note: document.getElementById("note").value};
  document.getElementById("playthrough-modal-content").style.display = "none";
};
document.getElementById("btn-save-log").onclick = () => { window.saved = JSON.parse(JSON.stringify(window.sessions));
  document.getElementById("journal-game-modal").style.display = "none"; };
</script></body></html>"""


class MockSession:
    def __init__(self, page):
        self.page = page

    async def get_html(self, path: str) -> str:
        await self.page.goto("https://backloggd.com" + path)
        return await self.page.content()


@pytest.fixture
async def browser():
    playwright = pytest.importorskip("playwright.async_api")
    from backloggd_copilot import default_browser

    try:
        found = default_browser.detect()
    except default_browser.UnsupportedBrowserError as e:
        pytest.skip(str(e))
    async with playwright.async_playwright() as p:
        try:
            b = await p.chromium.launch(executable_path=found.executable)
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"Não consegui abrir o {found.name}: {e}")
        yield b
        await b.close()


async def run_flow(browser, existing: dict, **kwargs):
    page = await browser.new_page()
    html = MOCK.replace("__TODAY__", date.today().isoformat()).replace("__EXISTING__", json.dumps(existing))

    async def handle(route):
        if "/open-date-modal/" in route.request.url:
            await route.fulfill(status=200, body="ok")
        else:
            await route.fulfill(status=200, content_type="text/html", body=html)

    await page.route("https://backloggd.com/**", handle)
    page.set_default_timeout(30000)  # igual ao BrowserSession: o Edge às vezes demora a responder
    result = await logger.log_play(MockSession(page), "test-game", **kwargs)
    saved = await page.evaluate("window.saved")
    flags = await page.evaluate("window.lastFlags")
    await page.close()
    return result, saved, flags


async def test_log_today_on_empty_day(browser):
    result, saved, flags = await run_flow(browser, {}, minutes=95, started=True, note="boa sessão")
    today = date.today().isoformat()
    assert result == {"slug": "test-game", "date": today, "day_total_minutes": 95}
    assert saved[today] == [1, 35]
    assert flags == {"start": True, "finish": False, "note": "boa sessão"}


async def test_log_adds_to_existing_day_in_previous_month(browser):
    day = date.today().replace(day=1) - timedelta(days=3)  # sempre no mês anterior
    result, saved, _ = await run_flow(browser, {day.isoformat(): [1, 40]}, minutes=30, on=day, finished=True)
    assert result["day_total_minutes"] == 130
    assert saved[day.isoformat()] == [2, 10]
