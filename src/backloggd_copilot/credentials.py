"""Usuário e senha do Backloggd para o login automático.

A senha fica no cofre do sistema (Gerenciador de Credenciais do Windows, Keychain no macOS, Secret
Service no Linux) via `keyring`, nunca em arquivo do projeto nem no chat. O usuário de login fica em
settings.json. Para máquinas sem cofre, `BACKLOGGD_LOGIN` e `BACKLOGGD_PASSWORD` também funcionam.

A janela de entrada (`python -m backloggd_copilot.credentials`) existe para o assistente pedir a
senha sem que ela passe pela conversa: quem digita é o dono, direto no cofre.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass

from . import config

SERVICE = "backloggd-copilot"


@dataclass
class Credentials:
    login: str  # usuário ou e-mail, como no formulário do Backloggd
    password: str


def _keyring():
    import keyring

    return keyring


def saved_login() -> str | None:
    return os.environ.get("BACKLOGGD_LOGIN") or config.load_settings().get("login")


def load() -> Credentials | None:
    login = saved_login()
    if not login:
        return None
    password = os.environ.get("BACKLOGGD_PASSWORD")
    if not password:
        try:
            password = _keyring().get_password(SERVICE, login)
        except Exception:  # noqa: BLE001 — sem cofre disponível: segue sem login automático
            password = None
    return Credentials(login, password) if password else None


def save(login: str, password: str) -> None:
    login = login.strip()
    if not login or not password:
        raise ValueError("Usuário e senha são obrigatórios.")
    old = saved_login()
    _keyring().set_password(SERVICE, login, password)
    if old and old != login:
        _delete(old)
    config.save_settings(login=login)
    config.clear_settings("login_error")  # credencial nova: libera o login automático


def forget() -> bool:
    login = saved_login()
    if not login:
        return False
    _delete(login)
    config.clear_settings("login", "login_error")
    return True


def _delete(login: str) -> None:
    try:
        _keyring().delete_password(SERVICE, login)
    except Exception:  # noqa: BLE001 — já não existia
        pass


def status() -> dict:
    return {"login": saved_login(), "password_saved": load() is not None,
            "last_error": config.load_settings().get("login_error"),
            "storage": "variáveis de ambiente" if os.environ.get("BACKLOGGD_PASSWORD") else "cofre do sistema"}


# ---- janela local para digitar a senha --------------------------------------
def ask_dialog(prefill: str | None = None) -> bool:
    """Abre uma janela (tkinter) para o dono digitar usuário e senha. Devolve True se salvou."""
    import tkinter as tk
    from tkinter import ttk

    saved = {"ok": False}
    root = tk.Tk()
    root.title("Backloggd Copilot — conectar conta")
    root.resizable(False, False)
    root.attributes("-topmost", True)
    frm = ttk.Frame(root, padding=16)
    frm.grid()
    ttk.Label(frm, text="Entre com sua conta do Backloggd.\nA senha vai para o cofre do sistema, "
                        "não para o chat.").grid(column=0, row=0, columnspan=2, pady=(0, 10), sticky="w")
    ttk.Label(frm, text="Usuário ou e-mail").grid(column=0, row=1, sticky="w")
    user = ttk.Entry(frm, width=32)
    user.grid(column=1, row=1, pady=3)
    if prefill:
        user.insert(0, prefill)
    ttk.Label(frm, text="Senha").grid(column=0, row=2, sticky="w")
    pwd = ttk.Entry(frm, width=32, show="•")
    pwd.grid(column=1, row=2, pady=3)
    msg = ttk.Label(frm, text="", foreground="#c0392b")
    msg.grid(column=0, row=3, columnspan=2, sticky="w")

    def submit(*_):
        try:
            save(user.get(), pwd.get())
        except Exception as exc:  # noqa: BLE001
            msg.config(text=str(exc))
            return
        saved["ok"] = True
        root.destroy()

    btns = ttk.Frame(frm)
    btns.grid(column=0, row=4, columnspan=2, pady=(10, 0), sticky="e")
    ttk.Button(btns, text="Cancelar", command=root.destroy).grid(column=0, row=0, padx=4)
    ttk.Button(btns, text="Salvar", command=submit).grid(column=1, row=0)
    root.bind("<Return>", submit)
    (pwd if prefill else user).focus_force()
    root.lift()
    root.mainloop()
    return saved["ok"]


def ask_in_subprocess(timeout: float = 600) -> bool:
    """Abre a janela em outro processo (o servidor MCP não tem loop de interface)."""
    try:
        proc = subprocess.run([sys.executable, "-m", "backloggd_copilot.credentials"],
                              timeout=timeout, capture_output=True, text=True)
    except subprocess.TimeoutExpired:
        return False
    return proc.returncode == 0


if __name__ == "__main__":
    sys.exit(0 if ask_dialog(saved_login() or config.username()) else 1)
