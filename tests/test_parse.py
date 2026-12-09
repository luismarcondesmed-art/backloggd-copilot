from backloggd_copilot.parse import looks_blocked, parse_autocomplete, parse_cards, parse_game_page

from .conftest import fixture_text


def test_game_page_real_fixture():
    """HTML real de https://backloggd.com/games/hades--1/ (salvo deslogado)."""
    info = parse_game_page(fixture_text("game_hades.html"), "hades--1")
    assert info.name == "Hades"
    assert info.game_id == 113112
    assert info.year == "2020"
    assert {"Adventure", "Indie", "RPG"} <= set(info.genres)
    assert info.genre_slugs["RPG"] == "role-playing-rpg"
    assert info.genre_slugs["Brawler"] == "hack-and-slash-beat-em-up"
    assert "Nintendo Switch" in info.platforms
    assert info.developers[0] == "Supergiant Games"
    assert 3.5 < info.avg_rating <= 5
    assert info.rating_count > 1000
    assert info.description
    assert info.image.startswith("https://")
    assert info.loggable and info.base_game_slug is None


def test_real_game_page_is_not_blocked():
    assert not looks_blocked(fixture_text("game_hades.html"))


def test_anubis_rejection_is_detected():
    """HTML real devolvido pelo BotStopper/Anubis para /games/lib/popular/... sem login."""
    assert looks_blocked(fixture_text("blocked_anubis.html"))


def test_cards_synthetic_list_markup():
    # Marcação sintética no formato observado no snekloggd; troque por fixture real de lista
    # (scripts/save_fixtures.py <usuario>) na verificação ao vivo.
    html = """
    <div class="rating-hover">
      <div class="card mx-auto game-cover" game_id="42" data-rating="9">
        <a href="/games/hollow-knight/"><img class="card-img" src="https://img/hk.jpg" alt="Hollow Knight"></a>
      </div>
      <div class="card mx-auto game-cover" game_id="43">
        <a href="/games/celeste/"><img class="card-img" data-src="https://img/c.jpg" alt="Celeste"></a>
      </div>
      <div class="card mx-auto game-cover" game_id="42" data-rating="9">
        <a href="/games/hollow-knight/"><img alt="Hollow Knight"></a>
      </div>
      <div class="game-cover"><img alt=""></div>
    </div>"""
    cards = parse_cards(html)
    assert [c.slug for c in cards] == ["hollow-knight", "celeste"]
    assert cards[0].rating == 4.5 and cards[0].game_id == 42
    assert cards[1].rating is None and cards[1].image == "https://img/c.jpg"


def test_autocomplete():
    payload = {"suggestions": [
        {"value": "Hades", "data": {"slug": "hades--1", "title": "Hades", "year": 2020, "id": 113112}},
        {"value": "x", "data": {}},
    ]}
    assert parse_autocomplete(payload) == [
        {"slug": "hades--1", "title": "Hades", "year": 2020, "game_id": 113112}]
