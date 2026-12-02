"""Przypomnienia o płatnościach rocznych (np. Epidemic Sound): tydzień przed kolejną fakturą."""
from __future__ import annotations

import json
import os
from datetime import date, timedelta

from settings import CONFIG_DIR

PATH = os.path.join(CONFIG_DIR, "przypomnienia.json")
DAYS_BEFORE = 7
DAYS_AFTER = 14  # jak długo przypominać po terminie, jeśli nic nie przyszło


def _load() -> dict:
    try:
        with open(PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    data.setdefault("items", {})
    data.setdefault("shown", "")
    return data


def _save(data: dict):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PATH)


def _plus_year(d: date) -> date:
    try:
        return d.replace(year=d.year + 1)
    except ValueError:  # 29 lutego
        return d.replace(year=d.year + 1, day=28)


def next_due(item: dict) -> date:
    return _plus_year(date.fromisoformat(item["last"]))


def items() -> list[dict]:
    out = []
    for name, it in _load()["items"].items():
        out.append(dict(it, name=name, due=next_due(it)))
    return sorted(out, key=lambda i: i["due"])


def add_yearly(name: str, last_paid: date | str):
    data = _load()
    last = last_paid if isinstance(last_paid, str) else last_paid.isoformat()
    data["items"][name] = {"last": last, "done_for": ""}
    _save(data)


def touch(name: str, paid: date | str):
    """Przyszła nowa faktura tej usługi → kolejne przypomnienie za rok od niej."""
    data = _load()
    paid = paid if isinstance(paid, str) else paid.isoformat()
    for key, it in data["items"].items():
        if key.lower() == name.lower() and paid > it["last"]:
            it["last"], it["done_for"] = paid, ""
            _save(data)


def remove(name: str):
    data = _load()
    data["items"].pop(name, None)
    _save(data)


def mark_done(name: str):
    """„Opłacę / pamiętam” – nie przypominaj więcej w tym cyklu."""
    data = _load()
    it = data["items"].get(name)
    if it:
        it["done_for"] = next_due(it).isoformat()
        _save(data)


def due(today: date | None = None) -> list[dict]:
    today = today or date.today()
    out = []
    for it in items():
        if it.get("done_for") == it["due"].isoformat():
            continue
        if it["due"] - timedelta(days=DAYS_BEFORE) <= today <= it["due"] + timedelta(days=DAYS_AFTER):
            out.append(dict(it, days_left=(it["due"] - today).days))
    return out


def shown_today(today: date | None = None) -> bool:
    return _load()["shown"] == (today or date.today()).isoformat()


def set_shown(today: date | None = None):
    data = _load()
    data["shown"] = (today or date.today()).isoformat()
    _save(data)
