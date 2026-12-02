"""Ustawienia programu i bezpieczne przechowywanie haseł (Menedżer poświadczeń Windows)."""
from __future__ import annotations

import json
import os

APP = "ALTERfaktury"
CONFIG_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~/.config"), APP)
CONFIG_PATH = os.path.join(CONFIG_DIR, "ustawienia.json")

DEFAULTS = {
    "nip": "",
    "env": "prod",
    "root": os.path.join(os.path.expanduser("~"), "Documents"),
    "kinds": ["zakupowe", "wystawione"],
    "gmail": "",
    "accountant": "",
    "scans": "",
    "services": "Claude = from:anthropic",
    "issue_env": "test",
}


def load() -> dict:
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


def save(cfg: dict):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def is_configured(cfg: dict) -> bool:
    return bool(cfg.get("nip")) and bool(get_token(cfg))


def _account(cfg: dict) -> str:
    return f"{cfg.get('env', 'prod')}:{''.join(c for c in cfg.get('nip', '') if c.isdigit())}"


def _get(account: str) -> str:
    try:
        import keyring
        return keyring.get_password(APP, account) or ""
    except Exception:
        return ""


def _set(account: str, value: str) -> bool:
    try:
        import keyring
        keyring.set_password(APP, account, value.strip())
        return True
    except Exception:
        return False


def get_token(cfg: dict) -> str:
    return _get(_account(cfg))


def set_token(cfg: dict, token: str) -> bool:
    return _set(_account(cfg), token)


def get_gmail_password(cfg: dict) -> str:
    return _get(f"gmail:{cfg.get('gmail', '').strip().lower()}") if cfg.get("gmail") else ""


def set_gmail_password(cfg: dict, pwd: str) -> bool:
    return _set(f"gmail:{cfg.get('gmail', '').strip().lower()}", pwd.replace(" ", ""))


def _issue_account(cfg: dict) -> str:
    return f"wystawianie:{cfg.get('issue_env', 'test')}:{''.join(c for c in cfg.get('nip', '') if c.isdigit())}"


def get_issue_token(cfg: dict) -> str:
    return _get(_issue_account(cfg))


def set_issue_token(cfg: dict, token: str) -> bool:
    return _set(_issue_account(cfg), token)


def secrets(cfg: dict) -> dict:
    return {"ksef": get_token(cfg), "gmail": get_gmail_password(cfg)}


KSEF_SENDERS_PATH = os.path.join(CONFIG_DIR, "nadawcy_w_ksef.json")


def ksef_senders() -> list[str]:
    """Adresy/domeny nadawców, których faktury są w KSeF (nie pobierać ich z maila)."""
    try:
        with open(KSEF_SENDERS_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def add_ksef_sender(addr: str):
    addr = (addr or "").strip().lower()
    if not addr:
        return
    cur = ksef_senders()
    if addr not in cur:
        cur.append(addr)
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(KSEF_SENDERS_PATH, "w", encoding="utf-8") as f:
            json.dump(cur, f, ensure_ascii=False, indent=1)
