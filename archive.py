"""Archiwum faktur: Faktury [ROK]/[MM - Miesiąc]/Zakupowe|Wystawione.

Nazwy plików:
  Wystawione: „Klient - nr faktury.pdf”
  Zakupowe:   „Nazwa firmy.pdf” (druga faktura tej samej firmy w miesiącu: „Nazwa firmy (2).pdf”)
"""
from __future__ import annotations

import csv
import json
import os
import re
import shutil
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage

from fa_pdf import parse_fa, render_pdf
from ksef_client import SUBJECT_BUYER, SUBJECT_SELLER, KsefClient, KsefError

MONTHS = ["Styczeń", "Luty", "Marzec", "Kwiecień", "Maj", "Czerwiec", "Lipiec", "Sierpień",
          "Wrzesień", "Październik", "Listopad", "Grudzień"]
MONTHS_GEN = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia",
              "września", "października", "listopada", "grudnia"]
KINDS = {"zakupowe": (SUBJECT_BUYER, "Zakupowe"), "wystawione": (SUBJECT_SELLER, "Wystawione")}
STATE_FILE = ".alterfaktury.json"
SCAN_EXT = {".pdf", ".jpg", ".jpeg", ".png", ".heic", ".webp", ".tif", ".tiff"}
DEADLINE_DAY = 7

# ---------------------------------------------------------------- nazwy

_LEGAL = [
    r"sp[óo]łka\s+z\s+ograniczon[ąa]\s+odpowiedzialno[śs]ci[ąa]", r"sp[óo]łka\s+akcyjna",
    r"sp[óo]łka\s+komandytowa", r"sp[óo]łka\s+jawna", r"sp[óo]łka\s+cywilna",
    r"sp\.?\s*z\s*o\.?\s*o\.?", r"sp\.?\s*k\.?", r"sp\.?\s*j\.?", r"s\.?\s*c\.?", r"s\.?\s*a\.?",
    r"inc\.?", r"ltd\.?", r"gmbh", r"llc", r"pbc", r"b\.?v\.?", r"ab", r"oy", r"a/s", r"aps", r"s\.?r\.?l\.?",
]
_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def short_name(name: str, limit: int = 40) -> str:
    s = (name or "").strip()
    s = re.sub(r"[„”\"'«»]", "", s)
    for pat in _LEGAL:
        s = re.sub(r"(?<!\w)" + pat + r"(?!\w)", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"[\s,.\-–]+$", "", s)
    s = re.sub(r"^[\s,.\-–]+", "", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    s = _BAD.sub("-", s)
    if len(s) > limit:
        s = s[:limit].rsplit(" ", 1)[0] or s[:limit]
    return s or "Bez nazwy"


def safe_number(num: str) -> str:
    s = re.sub(r"[\\/\s]+", "-", (num or "").strip())
    s = _BAD.sub("-", s).strip("-.")
    return s or "bez-numeru"


def file_stem(kind: str, party: str, number: str = "", correction: bool = False) -> str:
    if kind == "wystawione":
        stem = f"{short_name(party)} - {safe_number(number)}"
    else:
        stem = short_name(party)
    return stem + (" - korekta" if correction else "")


def month_dir(root: str, year: int, month: int) -> str:
    return os.path.join(root, f"Faktury {year}", f"{month:02d} - {MONTHS[month - 1]}")


def _unique(path: str) -> str:
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{base} ({n}){ext}"):
        n += 1
    return f"{base} ({n}){ext}"


def _base_stem(path: str) -> str:
    return re.sub(r" \(\d+\)$", "", os.path.splitext(os.path.basename(path))[0])

# ---------------------------------------------------------------- daty

def _tz():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Europe/Warsaw")
    except Exception:
        return timezone(timedelta(hours=1))


def month_range(year: int, month: int) -> tuple[str, str]:
    tz = _tz()
    start = datetime(year, month, 1, tzinfo=tz)
    nxt = datetime(year + (month == 12), (month % 12) + 1, 1, tzinfo=tz)
    end = nxt - timedelta(milliseconds=1)
    return start.isoformat(timespec="milliseconds"), end.isoformat(timespec="milliseconds")


def previous_month(today: date | None = None) -> tuple[int, int]:
    d = (today or date.today()).replace(day=1) - timedelta(days=1)
    return d.year, d.month


def deadline(year: int, month: int) -> date:
    return date(year + (month == 12), month % 12 + 1, DEADLINE_DAY)

# ---------------------------------------------------------------- stan

def _year_dir(root: str, year: int) -> str:
    return os.path.join(root, f"Faktury {year}")


def load_state(root: str, year: int) -> dict:
    try:
        with open(os.path.join(_year_dir(root, year), STATE_FILE), encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    st.setdefault("invoices", {})
    st.setdefault("sent", {})
    return st


def save_state(root: str, year: int, state: dict):
    year_dir = _year_dir(root, year)
    os.makedirs(year_dir, exist_ok=True)
    p = os.path.join(year_dir, STATE_FILE)
    if os.name == "nt" and os.path.exists(p):
        try:
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(p, 0x80)  # zdejmij „ukryty”, żeby dało się nadpisać
        except Exception:
            pass
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(p, 0x02)
        except Exception:
            pass


def _month_entries(state: dict, year: int, month: int) -> list[tuple[str, dict]]:
    prefix = f"{year}-{month:02d}"
    return [(k, v) for k, v in state["invoices"].items() if v.get("month", v.get("issue_date", "")[:7]) == prefix]


def _exists(root: str, year: int, rel: str) -> bool:
    return bool(rel) and os.path.exists(os.path.join(_year_dir(root, year), rel))


def write_summary(root: str, year: int, month: int, state: dict):
    rows = [v for _, v in _month_entries(state, year, month)]
    if not rows:
        return
    rows.sort(key=lambda r: (r["kind"] != "zakupowe", r.get("issue_date", ""), r["party"]))
    prefix = f"{year}-{month:02d}"
    p = os.path.join(month_dir(root, year, month), f"Zestawienie {prefix}.csv")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    src_label = {"ksef": "KSeF", "gmail": "Gmail", "skan": "Skan"}
    try:
        with open(p, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["Rodzaj", "Źródło", "Data", "Kontrahent", "NIP", "Numer faktury",
                        "Netto", "VAT", "Brutto", "Waluta", "Numer KSeF", "Plik"])
            for r in rows:
                w.writerow([r.get("kind_label", ""), src_label.get(r.get("source", "ksef"), ""), r.get("issue_date", ""),
                            r["party"], r.get("party_nip", ""), r.get("number", ""),
                            _pl(r.get("net")), _pl(r.get("vat")), _pl(r.get("gross")), r.get("currency", ""),
                            r.get("ksef", ""), r["pdf"]])
    except PermissionError:
        pass  # zestawienie otwarte w Excelu — zostaje poprzednia wersja


def _pl(v):
    if v in (None, ""):
        return ""
    try:
        return f"{float(v):.2f}".replace(".", ",")
    except (TypeError, ValueError):
        return str(v)

# ---------------------------------------------------------------- porządkowanie nazw

def tidy_names(root: str, year: int, month: int, state: dict, log=print) -> int:
    """Zmienia nazwy plików KSeF pobranych według starego wzoru na obecny."""
    year_dir = _year_dir(root, year)
    changed = 0
    for key, e in sorted(_month_entries(state, year, month), key=lambda kv: kv[1].get("issue_date", "")):
        if e.get("source", "ksef") != "ksef" or not _exists(root, year, e["pdf"]):
            continue
        if "correction" not in e:  # wpisy z pierwszej wersji programu
            e["correction"] = "_KOREKTA" in e["pdf"] or " - korekta" in e["pdf"]
            e.setdefault("source", "ksef")
            e.setdefault("month", f"{year}-{month:02d}")
            save_state(root, year, state)
        want = file_stem(e["kind"], e["party"], e.get("number", ""), e["correction"])
        if _base_stem(e["pdf"]) == want:
            continue
        old_pdf = os.path.join(year_dir, e["pdf"])
        new_pdf = _unique(os.path.join(os.path.dirname(old_pdf), want + os.path.splitext(old_pdf)[1]))
        try:
            os.replace(old_pdf, new_pdf)
            if e.get("xml") and _exists(root, year, e["xml"]) and e["xml"] != e["pdf"]:
                old_xml = os.path.join(year_dir, e["xml"])
                new_xml = _unique(os.path.join(os.path.dirname(old_xml), os.path.splitext(os.path.basename(new_pdf))[0] + ".xml"))
                os.replace(old_xml, new_xml)
                e["xml"] = os.path.relpath(new_xml, year_dir)
            e["pdf"] = os.path.relpath(new_pdf, year_dir)
            changed += 1
            log(f"↻ {os.path.basename(old_pdf)} → {os.path.basename(new_pdf)}")
        except OSError as err:
            log(f"   ! Nie mogę zmienić nazwy {os.path.basename(old_pdf)} (plik otwarty?): {err}")
    if changed:
        save_state(root, year, state)
    return changed

# ---------------------------------------------------------------- KSeF

def _meta_party(meta: dict, key: str) -> tuple[str, str]:
    p = meta.get(key) or {}
    nip = p.get("nip") or (p.get("identifier") or {}).get("value", "")
    return p.get("name") or "", nip or ""


def _collect_ksef(cfg, token, year, month, kinds, state, log, progress, should_stop, client, summary):
    root = cfg["root"]
    year_dir = _year_dir(root, year)
    mdir = month_dir(root, year, month)
    client = client or KsefClient(cfg["nip"], token, cfg.get("env", "prod"), log=log)
    client.login()
    date_from, date_to = month_range(year, month)
    todo = []
    for kind in kinds:
        subject, label = KINDS[kind]
        log(f"→ KSeF: faktury {label.lower()}…")
        found = client.list_invoices(subject, date_from, date_to)
        new = []
        for m in found:
            e = state["invoices"].get(m.get("ksefNumber"))
            if not (e and _exists(root, year, e["pdf"])):
                new.append(m)
        log(f"   {len(found)} w KSeF, nowych: {len(new)}")
        todo += [(kind, label, m) for m in new]

    total = len(todo)
    progress(0, total)
    for n, (kind, label, meta) in enumerate(todo, 1):
        if should_stop():
            log("■ Zatrzymano na Twoją prośbę.")
            break
        ksef_no = meta.get("ksefNumber", "")
        try:
            xml = client.download_xml(ksef_no)
            try:
                fa = parse_fa(xml)
            except Exception:
                fa = None
            issue = (fa and fa["issue_date"]) or meta.get("issueDate", "")[:10] or f"{year}-{month:02d}-01"
            number = (fa and fa["number"]) or meta.get("invoiceNumber", "")
            other = "seller" if kind == "zakupowe" else "buyer"
            name, nip = _meta_party(meta, other)
            if fa and fa[other].get("name"):
                name, nip = fa[other]["name"], fa[other].get("nip") or nip
            if not name:
                name = "Osoba prywatna" if kind == "wystawione" else "Sprzedawca"
            correction = bool((fa and fa["kind"].startswith("KOR")) or str(meta.get("invoiceType", "")).upper().startswith("KOR"))

            folder = os.path.join(mdir, label)
            os.makedirs(os.path.join(folder, "XML"), exist_ok=True)
            pdf_path = _unique(os.path.join(folder, file_stem(kind, name, number, correction) + ".pdf"))
            xml_path = _unique(os.path.join(folder, "XML", os.path.splitext(os.path.basename(pdf_path))[0] + ".xml"))
            with open(xml_path, "wb") as f:
                f.write(xml)
            if fa:
                render_pdf(fa, pdf_path, ksef_no, direction=label)
            else:
                log(f"   ! {number}: nie umiem odczytać XML, zapisałem tylko plik XML.")
                pdf_path = xml_path
            state["invoices"][ksef_no] = {
                "source": "ksef", "ksef": ksef_no, "kind": kind, "kind_label": label[:-1] + "a",
                "month": f"{year}-{month:02d}", "issue_date": issue, "number": number, "party": name,
                "party_nip": nip, "correction": correction,
                "net": meta.get("netAmount"), "vat": meta.get("vatAmount"),
                "gross": meta.get("grossAmount") if meta.get("grossAmount") is not None else (fa and fa["total"]),
                "currency": meta.get("currency") or (fa and fa["currency"]) or "PLN",
                "pdf": os.path.relpath(pdf_path, year_dir), "xml": os.path.relpath(xml_path, year_dir),
                "saved": datetime.now().isoformat(timespec="seconds"),
            }
            save_state(root, year, state)
            summary["new"] += 1
            log(f"✓ {label}: {os.path.basename(pdf_path)}")
        except KsefError as e:
            summary["errors"] += 1
            log(f"✗ {meta.get('invoiceNumber', ksef_no)}: {e}")
        except OSError as e:
            summary["errors"] += 1
            log(f"✗ Nie mogę zapisać pliku: {e}")
        progress(n, total)

# ---------------------------------------------------------------- Gmail

def _save_gmail_pdf(root, year, month, state, msg, name, fname, data, summary, log, note="spoza KSeF"):
    from gmail_source import mail_date, message_id
    import reminders
    year_dir = _year_dir(root, year)
    folder = os.path.join(month_dir(root, year, month), "Zakupowe")
    os.makedirs(folder, exist_ok=True)
    path = _unique(os.path.join(folder, file_stem("zakupowe", name) + ".pdf"))
    with open(path, "wb") as f:
        f.write(data)
    when = mail_date(msg)
    state["invoices"][f"gmail:{message_id(msg)}:{fname}"] = {
        "source": "gmail", "kind": "zakupowe", "kind_label": "Zakupowa", "month": f"{year}-{month:02d}",
        "issue_date": when, "party": name, "number": "", "pdf": os.path.relpath(path, year_dir),
        "mail_subject": str(msg.get("Subject", "")), "saved": datetime.now().isoformat(timespec="seconds"),
    }
    save_state(root, year, state)
    if when:
        reminders.touch(name, when)
    summary["new"] += 1
    log(f"✓ Zakupowe: {os.path.basename(path)}  ({note})")


def _known_ids(state: dict) -> set:
    ids = set(state.get("ignored", []))
    for k in state["invoices"]:
        if k.startswith("gmail:"):
            ids.add(k[6:].rsplit(":", 1)[0])
    return ids


def _collect_gmail(cfg, gmail, services, year, month, state, log, summary, ask_unknown=None):
    from gmail_source import UNKNOWN_QUERY, invoice_pdfs, mail_date, message_id, sender
    import reminders
    root = cfg["root"]
    gmail.connect()
    try:
        for name, query in services:
            log(f"→ Gmail: {name}…")
            msgs = gmail.find(query, year, month)
            got = 0
            for msg in msgs:
                for fname, data in invoice_pdfs(msg, log=log):
                    e = state["invoices"].get(f"gmail:{message_id(msg)}:{fname}")
                    if e and _exists(root, year, e["pdf"]):
                        continue
                    _save_gmail_pdf(root, year, month, state, msg, name, fname, data, summary, log)
                    got += 1
            if not msgs:
                log(f"   ! Nie znalazłem maila od {name} w tym miesiącu.")
            elif not got:
                log("   wszystko już w archiwum")

        if ask_unknown is None:
            return
        log("→ Gmail: szukam innych faktur (jednorazowych, rocznych)…")
        known = _known_ids(state)
        found = 0
        for msg in gmail.find(UNKNOWN_QUERY, year, month):
            mid = message_id(msg)
            if mid in known:
                continue
            pdfs = invoice_pdfs(msg, log=lambda t: None)
            if not pdfs:
                continue
            found += 1
            who, addr = sender(msg)
            ans = ask_unknown({"sender": who, "address": addr, "subject": str(msg.get("Subject", "")),
                               "date": mail_date(msg), "files": [f for f, _ in pdfs],
                               "suggestion": short_name(who)}) or {}
            action = ans.get("action")
            if action == "add" and ans.get("name", "").strip():
                name = ans["name"].strip()
                for fname, data in pdfs:
                    _save_gmail_pdf(root, year, month, state, msg, name, fname, data, summary, log,
                                    note="znaleziona w Gmailu, spoza KSeF")
                if ans.get("yearly") and mail_date(msg):
                    reminders.add_yearly(name, mail_date(msg))
                    log(f"   ⏰ przypomnę tydzień przed kolejną płatnością {name}")
            elif action == "ignore":
                state.setdefault("ignored", []).append(mid)
                save_state(root, year, state)
                log(f"   pomijam na stałe: {who} – {msg.get('Subject', '')}")
            else:
                log(f"   zapytam ponownie następnym razem: {who} – {msg.get('Subject', '')}")
        if not found:
            log("   nic nowego")
    finally:
        gmail.close()

# ---------------------------------------------------------------- skany

def pending_scans(cfg: dict, year: int, month: int) -> tuple[list[str], list[str]]:
    """(skany z tego miesiąca, skany z innych miesięcy) w folderze skanów."""
    folder = cfg.get("scans", "")
    if not folder or not os.path.isdir(folder):
        return [], []
    mine, other = [], []
    for fn in sorted(os.listdir(folder)):
        p = os.path.join(folder, fn)
        if not os.path.isfile(p) or os.path.splitext(fn)[1].lower() not in SCAN_EXT or fn.startswith((".", "~")):
            continue
        d = datetime.fromtimestamp(os.path.getmtime(p))
        (mine if (d.year, d.month) == (year, month) else other).append(p)
    return mine, other


def _collect_scans(cfg, year, month, state, log, ask_name, summary):
    root = cfg["root"]
    year_dir = _year_dir(root, year)
    mine, other = pending_scans(cfg, year, month)
    log("→ Skany…")
    if not mine:
        log("   brak nowych skanów z tego miesiąca")
    folder = os.path.join(month_dir(root, year, month), "Zakupowe")
    for p in mine:
        scanned = datetime.fromtimestamp(os.path.getmtime(p))
        name = ask_name(p, scanned) or ""
        if not name.strip():
            log(f"   pominięto {os.path.basename(p)} (zostaje w folderze skanów)")
            continue
        os.makedirs(folder, exist_ok=True)
        dest = _unique(os.path.join(folder, file_stem("zakupowe", name) + os.path.splitext(p)[1].lower()))
        try:
            shutil.move(p, dest)
        except OSError as e:
            log(f"✗ Nie mogę przenieść {os.path.basename(p)}: {e}")
            summary["errors"] += 1
            continue
        state["invoices"][f"skan:{os.path.basename(p)}:{int(scanned.timestamp())}"] = {
            "source": "skan", "kind": "zakupowe", "kind_label": "Zakupowa", "month": f"{year}-{month:02d}",
            "issue_date": scanned.date().isoformat(), "party": name.strip(), "number": "",
            "pdf": os.path.relpath(dest, year_dir), "original": os.path.basename(p),
            "saved": datetime.now().isoformat(timespec="seconds"),
        }
        save_state(root, year, state)
        summary["new"] += 1
        log(f"✓ Zakupowe: {os.path.basename(dest)}  (skan, spoza KSeF)")
    if other:
        log(f"   {len(other)} skan(y) z innego miesiąca zostają w folderze skanów.")

# ---------------------------------------------------------------- główny proces

def collect(cfg: dict, secrets: dict, year: int, month: int, kinds=("zakupowe", "wystawione"), log=print,
            progress=lambda d, t: None, should_stop=lambda: False, ask_name=lambda path, when: "",
            ksef_client: KsefClient | None = None, gmail=None, ask_unknown=None) -> dict:
    """Zbiera faktury miesiąca ze wszystkich skonfigurowanych źródeł. Błąd jednego źródła nie blokuje reszty."""
    root = cfg["root"]
    state = load_state(root, year)
    summary = {"new": 0, "errors": 0, "folder": month_dir(root, year, month)}

    tidy_names(root, year, month, state, log)

    if kinds and secrets.get("ksef"):
        try:
            _collect_ksef(cfg, secrets["ksef"], year, month, kinds, state, log, progress, should_stop, ksef_client, summary)
        except KsefError as e:
            summary["errors"] += 1
            log(f"✗ KSeF: {e}")
    elif kinds:
        log("! KSeF pominięty: brak tokenu (Ustawienia → KSeF).")

    if "zakupowe" in kinds and not should_stop():
        from gmail_source import MailError, parse_services
        services = parse_services(cfg.get("services", ""))
        if cfg.get("gmail") and secrets.get("gmail"):
            from gmail_source import Gmail
            try:
                _collect_gmail(cfg, gmail or Gmail(cfg["gmail"], secrets["gmail"]), services, year, month, state, log,
                               summary, ask_unknown)
            except MailError as e:
                summary["errors"] += 1
                log(f"✗ Gmail: {e}")
        if cfg.get("scans"):
            if os.path.isdir(cfg["scans"]):
                _collect_scans(cfg, year, month, state, log, ask_name, summary)
            else:
                log(f"! Nie widzę folderu skanów: {cfg['scans']} (czy Dysk Google jest włączony?)")

    write_summary(root, year, month, state)
    if summary["new"] == 0 and summary["errors"] == 0:
        log("Wszystko było już w archiwum.")
    else:
        log(f"Gotowe: nowych plików {summary['new']}" + (f", błędów {summary['errors']}" if summary["errors"] else "") + ".")
    return summary

# ---------------------------------------------------------------- księgowa

def accountant_files(root: str, year: int, month: int) -> list[str]:
    """Faktury zakupowe spoza KSeF z miesiąca (te księgowa dostaje mailem)."""
    state = load_state(root, year)
    out = []
    for _, e in sorted(_month_entries(state, year, month), key=lambda kv: kv[1]["pdf"]):
        if e.get("source") in ("gmail", "skan") and _exists(root, year, e["pdf"]):
            out.append(os.path.join(_year_dir(root, year), e["pdf"]))
    return out


def sent_info(root: str, year: int, month: int) -> dict | None:
    return load_state(root, year)["sent"].get(f"{year}-{month:02d}")


DEFAULT_MAIL_BODY = "Dzień dobry,\nwszystkie faktury za {miesiac} są w KSeF.\nPozdrawiam"
DEFAULT_MAIL_EXTRA = "Tutaj wysyłam dodatkowo: {lista}."


def simple_name(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0]


def accountant_mail_text(cfg: dict, year: int, month: int, files: list[str]) -> tuple[str, str]:
    """(temat, treść). Mail zawsze ma część informacyjną; dopisek tylko, gdy są faktury spoza KSeF."""
    fill = {"miesiac": MONTHS[month - 1].lower(), "rok": str(year)}
    subject = f"Faktury {fill['miesiac']} {year}"
    body = (cfg.get("mail_body") or DEFAULT_MAIL_BODY).format_map(_Safe(fill)).rstrip()
    if files:
        extra = (cfg.get("mail_extra") or DEFAULT_MAIL_EXTRA).format_map(
            _Safe(fill, lista=", ".join(simple_name(f) for f in files)))
        lines = body.split("\n")
        # dopisek przed pożegnaniem, jeśli ostatnia linia to „Pozdrawiam…”
        if len(lines) > 1 and re.match(r"\s*(pozdrawiam|pozdrowienia|dzięki|dziękuję)", lines[-1], re.I):
            body = "\n".join(lines[:-1] + [extra, lines[-1]])
        else:
            body = body + "\n" + extra
    return subject, body + "\n"


class _Safe(dict):
    def __init__(self, base, **kw):
        super().__init__(base, **kw)

    def __missing__(self, key):
        return "{" + key + "}"


def build_accountant_mail(cfg: dict, year: int, month: int, files: list[str], body: str | None = None) -> EmailMessage:
    import mimetypes
    subject, default_body = accountant_mail_text(cfg, year, month, files)
    msg = EmailMessage()
    msg["From"] = cfg["gmail"]
    msg["To"] = cfg["accountant"]
    msg["Subject"] = subject
    msg.set_content(body if body is not None else default_body)
    for f in files:
        ctype, _ = mimetypes.guess_type(f)
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        with open(f, "rb") as fh:
            msg.add_attachment(fh.read(), maintype=maintype, subtype=subtype, filename=os.path.basename(f))
    return msg


def mark_sent(root: str, year: int, month: int, to: str, files: list[str]):
    state = load_state(root, year)
    state["sent"][f"{year}-{month:02d}"] = {"at": datetime.now().isoformat(timespec="minutes"), "to": to,
                                            "files": [os.path.basename(f) for f in files]}
    save_state(root, year, state)
