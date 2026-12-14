"""Caminhos e configuração local. Tudo fica em ~/.backloggd-copilot (ou $BACKLOGGD_COPILOT_HOME)."""

from __future__ import annotations

import json
import os
from pathlib import Path

BASE_URL = "https://backloggd.com"
LIST_TYPES = ("played", "playing", "backlog", "wishlist")

GENRES = [
    "adventure", "arcade", "hack-and-slash-beat-em-up", "card-and-board-game", "fighting",
    "indie", "moba", "music", "pinball", "platform", "point-and-click", "puzzle",
    "quiz-trivia", "racing", "real-time-strategy-rts", "role-playing-rpg", "shooter",
    "simulator", "sport", "strategy", "tactical", "turn-based-strategy-tbs", "visual-novel",
]


def data_dir() -> Path:
    path = Path(os.environ.get("BACKLOGGD_COPILOT_HOME", Path.home() / ".backloggd-copilot"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def profile_dir() -> Path:
    path = data_dir() / "browser-profile"
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    return data_dir() / "library.db"


def lock_path() -> Path:
    return data_dir() / "browser.lock"


def settings_path() -> Path:
    return data_dir() / "settings.json"


def load_settings() -> dict:
    try:
        return json.loads(settings_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_settings(**values) -> dict:
    current = load_settings()
    current.update({k: v for k, v in values.items() if v is not None})
    settings_path().write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8")
    return current


def username() -> str | None:
    return os.environ.get("BACKLOGGD_USERNAME") or load_settings().get("username")


def clear_settings(*keys: str) -> dict:
    current = load_settings()
    for key in keys:
        current.pop(key, None)
    settings_path().write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8")
    return current
