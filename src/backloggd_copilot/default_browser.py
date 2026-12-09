"""Descobre o navegador padrão do sistema para o Playwright usar no lugar do Chromium embutido.

Só navegadores baseados em Chromium (Edge, Chrome, Brave, Vivaldi, Opera, Chromium) podem ser
dirigidos pelo Playwright a partir do executável instalado. Firefox e Safari não.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# trecho do nome do executável / ProgId / .desktop → nome amigável
CHROMIUM_FAMILY = {
    "msedge": "Microsoft Edge", "edge": "Microsoft Edge",
    "chrome": "Google Chrome", "chromium": "Chromium",
    "brave": "Brave", "vivaldi": "Vivaldi", "opera": "Opera",
}
UNSUPPORTED = {"firefox": "Firefox", "safari": "Safari", "librewolf": "LibreWolf", "waterfox": "Waterfox"}


class UnsupportedBrowserError(RuntimeError):
    """O navegador padrão não pode ser dirigido pelo Playwright."""


@dataclass
class DefaultBrowser:
    name: str
    executable: str | None  # None = não foi possível achar o executável


def classify(text: str) -> str | None:
    """Nome amigável a partir do caminho/ProgId. Levanta erro se for um navegador não suportado."""
    t = text.lower()
    for key, name in UNSUPPORTED.items():
        if key in t:
            raise UnsupportedBrowserError(
                f"Seu navegador padrão é o {name}, que o Playwright não consegue controlar. "
                "Defina BACKLOGGD_COPILOT_CHROME com o caminho de um navegador baseado em Chromium "
                "(Edge, Chrome, Brave…).")
    for key, name in CHROMIUM_FAMILY.items():
        if key in t:
            return name
    return None


def exe_from_command(command: str) -> str | None:
    """'"C:\\...\\msedge.exe" --single-argument %1' → 'C:\\...\\msedge.exe'."""
    m = re.match(r'\s*"([^"]+)"', command)
    if m:
        return m.group(1)
    parts = command.strip().split()
    return parts[0] if parts else None


def _windows() -> DefaultBrowser:
    import winreg

    key = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
        prog_id = winreg.QueryValueEx(k, "ProgId")[0]
    with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{prog_id}\shell\open\command") as k:
        command = winreg.QueryValueEx(k, "")[0]
    exe = exe_from_command(command)
    name = classify(f"{prog_id} {exe}") or prog_id
    return DefaultBrowser(name=name, executable=exe)


def _linux() -> DefaultBrowser:
    desktop = subprocess.run(["xdg-settings", "get", "default-web-browser"], capture_output=True,
                             text=True, check=True).stdout.strip()
    name = classify(desktop) or desktop
    exe = None
    for base in (Path.home() / ".local/share/applications", Path("/usr/share/applications")):
        f = base / desktop
        if f.exists():
            m = re.search(r"^Exec=(.+)$", f.read_text(errors="ignore"), re.M)
            if m:
                exe = shutil.which(shlex.split(m.group(1))[0])
            break
    return DefaultBrowser(name=name, executable=exe)


def _macos() -> DefaultBrowser:
    plist = Path.home() / "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist"
    out = subprocess.run(["plutil", "-convert", "json", "-o", "-", str(plist)], capture_output=True,
                         text=True, check=True).stdout
    m = re.search(r'"LSHandlerRoleAll"\s*:\s*"([^"]+)"\s*,\s*"LSHandlerURLScheme"\s*:\s*"https"', out) or \
        re.search(r'"LSHandlerURLScheme"\s*:\s*"https"[^}]*"LSHandlerRoleAll"\s*:\s*"([^"]+)"', out)
    bundle = m.group(1) if m else "com.apple.safari"
    name = classify(bundle) or bundle
    apps = {"Google Chrome": "Google Chrome", "Microsoft Edge": "Microsoft Edge", "Brave": "Brave Browser",
            "Vivaldi": "Vivaldi", "Opera": "Opera", "Chromium": "Chromium"}
    exe = None
    if name in apps:
        cand = Path(f"/Applications/{apps[name]}.app/Contents/MacOS/{apps[name]}")
        exe = str(cand) if cand.exists() else None
    return DefaultBrowser(name=name, executable=exe)


def detect() -> DefaultBrowser:
    """Navegador padrão do sistema. Levanta UnsupportedBrowserError se não for baseado em Chromium."""
    try:
        if sys.platform == "win32":
            found = _windows()
        elif sys.platform == "darwin":
            found = _macos()
        else:
            found = _linux()
    except UnsupportedBrowserError:
        raise
    except Exception as e:  # noqa: BLE001
        raise UnsupportedBrowserError(
            f"Não consegui descobrir o navegador padrão ({e}). "
            "Defina BACKLOGGD_COPILOT_CHROME com o caminho do navegador.") from e
    if found.name not in CHROMIUM_FAMILY.values():
        raise UnsupportedBrowserError(
            f"O navegador padrão ({found.name}) não parece ser baseado em Chromium. "
            "Defina BACKLOGGD_COPILOT_CHROME com o caminho de um navegador compatível.")
    if not found.executable or not os.path.exists(found.executable):
        raise UnsupportedBrowserError(
            f"Achei o {found.name} como padrão, mas não o executável. "
            "Defina BACKLOGGD_COPILOT_CHROME com o caminho dele.")
    return found
