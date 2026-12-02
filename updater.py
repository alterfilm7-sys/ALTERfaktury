"""Automatyczne aktualizacje z wydań (Releases) repozytorium GitHub."""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

import requests

from version import UPDATE_REPO, VERSION

HERE = os.path.dirname(os.path.abspath(__file__))
API = "https://api.github.com/repos/{repo}/releases/latest"
KEEP = {"__pycache__", "_poprzednia_wersja"}


def _v(s: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", s or "0")[:3]) or (0,)


def check(timeout=10, get=requests.get) -> dict | None:
    """Zwraca {"version", "notes", "url"} jeśli jest nowsza wersja, inaczej None. Nigdy nie rzuca wyjątku."""
    if not UPDATE_REPO:
        return None
    try:
        r = get(API.format(repo=UPDATE_REPO), timeout=timeout, headers={"Accept": "application/vnd.github+json"})
        if r.status_code != 200:
            return None
        rel = r.json()
        tag = rel.get("tag_name", "")
        if _v(tag) <= _v(VERSION):
            return None
        asset = next((a for a in rel.get("assets", []) if a.get("name", "").lower().endswith(".zip")), None)
        if not asset:
            return None
        return {"version": tag.lstrip("vV"), "notes": (rel.get("body") or "").strip(),
                "url": asset["browser_download_url"]}
    except Exception:  # noqa: BLE001
        return None


def apply(url: str, log=print, get=requests.get, target: str = HERE) -> bool:
    """Pobiera ZIP, podmienia pliki programu (stare idą do _poprzednia_wersja). Ustawienia i hasła zostają."""
    log("Pobieram aktualizację…")
    r = get(url, timeout=120)
    r.raise_for_status()
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            for n in z.namelist():
                if n.startswith("/") or ".." in n.replace("\\", "/").split("/"):
                    raise RuntimeError("Podejrzany plik w aktualizacji, przerywam.")
            z.extractall(tmp)
        src = tmp
        entries = [e for e in os.listdir(tmp) if not e.startswith("__MACOSX")]
        if len(entries) == 1 and os.path.isdir(os.path.join(tmp, entries[0])):
            src = os.path.join(tmp, entries[0])
        if not os.path.exists(os.path.join(src, "app.py")):
            raise RuntimeError("Paczka aktualizacji nie zawiera programu.")
        old_req = _read(os.path.join(target, "requirements.txt"))
        backup = os.path.join(target, "_poprzednia_wersja")
        shutil.rmtree(backup, ignore_errors=True)
        os.makedirs(backup)
        for name in os.listdir(target):
            if name in KEEP:
                continue
            p = os.path.join(target, name)
            if os.path.isfile(p):
                shutil.copy2(p, os.path.join(backup, name))
        for name in os.listdir(src):
            s = os.path.join(src, name)
            if os.path.isfile(s):
                shutil.copy2(s, os.path.join(target, name))
        shutil.rmtree(os.path.join(target, "__pycache__"), ignore_errors=True)
        new_req = _read(os.path.join(target, "requirements.txt"))
    if new_req != old_req:
        log("Instaluję nowe biblioteki…")
        subprocess.run([_python(), "-m", "pip", "install", "--user", "-q", "-r",
                        os.path.join(target, "requirements.txt")], creationflags=_no_window())
    log("Gotowe.")
    return True


def restart():
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    exe = pyw if os.path.exists(pyw) else sys.executable
    subprocess.Popen([exe, os.path.join(HERE, "app.py")], cwd=HERE)
    os._exit(0)


def _python() -> str:
    p = os.path.join(os.path.dirname(sys.executable), "python.exe")
    return p if os.path.exists(p) else sys.executable


def _no_window() -> int:
    return 0x08000000 if sys.platform.startswith("win") else 0


def _read(p):
    try:
        with open(p, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""
