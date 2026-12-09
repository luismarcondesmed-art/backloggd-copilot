"""Registra uma sessão de jogo no diário do Backloggd dirigindo a interface real.

O fluxo (botão de log → aba Journal → dia no calendário → modal de sessão → salvar) segue o que o
projeto apploggd (GPL-3.0) automatiza e usa os mesmos IDs de elementos do site. Isso depende do HTML
atual do Backloggd: se algo mudar, o erro aponta o seletor que falhou.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta

LOG_BUTTON = ".side-section .d-none.d-md-flex .log-editor-btn"
BASE_GAME_LINK = ".side-section p a[href^='/games/']"
MODAL = "#playthrough-modal-content"


class LogError(RuntimeError):
    pass


def split_minutes(existing_h: int, existing_m: int, add_minutes: int) -> tuple[int, int]:
    """Soma minutos novos ao total já registrado no dia e devolve (horas, minutos)."""
    total = existing_h * 60 + existing_m + add_minutes
    return total // 60, total % 60


def _int(value: str) -> int:
    try:
        return int(value.strip())
    except (ValueError, AttributeError):
        return 0


async def log_play(session, slug: str, minutes: int, on: date | None = None, started: bool = False,
                   finished: bool = False, note: str | None = None, tags: list[str] | None = None,
                   privacy: str | None = None) -> dict:
    """Soma `minutes` ao dia `on` (hoje por padrão) do jogo `slug`. Devolve o total do dia."""
    if minutes <= 0:
        raise LogError("minutes deve ser maior que zero.")
    page = session.page
    today = date.today()
    day = on or today
    if day > today:
        raise LogError("Não é possível registrar sessões no futuro.")

    await session.get_html(f"/games/{slug}/")
    for _ in range(3):  # edições/jogos mesclados apontam para o jogo base
        await page.wait_for_selector(f"{LOG_BUTTON}, {BASE_GAME_LINK}", timeout=30000)
        if await page.locator(LOG_BUTTON).count() > 0:
            break
        href = await page.locator(BASE_GAME_LINK).first.get_attribute("href")
        await session.get_html(href)
    else:
        raise LogError(f"{slug} não pode ser logado (sem botão de log nem jogo base).")

    await page.click(LOG_BUTTON)
    await page.click("#journal-nav")
    await page.click("#jump-to-today")

    if day == today:
        sel = ".fc-day-today"
    else:
        sel = f"td.fc-daygrid-day[data-date='{day.isoformat()}']:not(.fc-day-other)"
        months_back = (today.year - day.year) * 12 + today.month - day.month
        for _ in range(months_back):
            await page.click("#month-prev")
    await page.wait_for_selector(sel, state="visible")

    await _open_day_modal(page, sel)

    hours, mins = split_minutes(
        _int(await page.input_value("#play_date_hours")),
        _int(await page.input_value("#play_date_minutes")),
        minutes,
    )
    await page.fill("#play_date_hours", str(hours))
    await page.fill("#play_date_minutes", str(mins))

    if started:
        await _tick(page, "is_start_session")
    if finished:
        await _tick(page, "is_finish_session")
    if note is not None or tags is not None or privacy is not None:
        await _write_extras(page, note, tags, privacy)

    await page.click("#play-date-update")
    await page.wait_for_selector(MODAL, state="hidden")
    await page.click("#btn-save-log")
    await page.wait_for_selector("#journal-game-modal", state="hidden")
    return {"slug": slug, "date": day.isoformat(), "day_total_minutes": hours * 60 + mins}


async def _open_day_modal(page, sel: str) -> None:
    """Num dia vazio o 1º clique cria a entrada 'Played'; o seguinte abre o modal."""
    day = page.locator(sel)
    if await page.locator(f"{sel} .fc-event").count() == 0:
        await day.click(force=True)
        await page.locator(f"{sel} .fc-event").first.wait_for()
        await asyncio.sleep(0.5)
    for attempt in range(3):
        try:
            async with page.expect_request(lambda r: "/open-date-modal/" in r.url, timeout=5000):
                await day.click(force=True)
            break
        except Exception:
            if attempt == 2:
                raise LogError("O clique no dia não abriu o modal de sessão.")
    await page.wait_for_selector(MODAL, state="visible", timeout=30000)


async def _tick(page, mark_id: str) -> None:
    """Marca 'Started'/'Finished' (checkbox oculto: o clique é no label)."""
    if not await page.is_checked(f"#{mark_id}") and await page.is_enabled(f"#{mark_id}"):
        await page.click(f"label[for='{mark_id}']")


_PRIVACY = {"public": "2", "friends": "1", "private": "0", "default": ""}


async def _write_extras(page, note: str | None, tags: list[str] | None, privacy: str | None) -> None:
    if note is not None:
        await page.fill(f"{MODAL} #note", note)
    if privacy is not None:
        value = _PRIVACY.get(privacy.lower(), "")
        current = page.locator(f"{MODAL} #note-privacy-dropdown .nav-link.current-sort")
        cur = await current.first.get_attribute("privacy") if await current.count() else None
        if (cur or "") != value:
            await page.click(f"{MODAL} #date-privacy-form .dropdown-toggle")
            await page.click(f"{MODAL} #note-privacy-dropdown .nav-link[privacy='{value}']")
    if tags is not None:
        await page.evaluate(
            "tags => { const t = document.querySelector('#play-session-tags').__tagify;"
            " t.removeAllTags(); t.addTags(tags); }", tags)


def parse_when(text: str | None) -> date | None:
    """'hoje', 'ontem', 'YYYY-MM-DD' ou 'DD/MM/YYYY' → date."""
    if not text:
        return None
    t = text.strip().lower()
    if t in ("hoje", "today"):
        return date.today()
    if t in ("ontem", "yesterday"):
        return date.today() - timedelta(days=1)
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    raise LogError(f"Data inválida: {text!r}. Use YYYY-MM-DD, DD/MM/AAAA, 'hoje' ou 'ontem'.")
