"""Półautomatyczne wystawianie faktur: szablon = ostatnia faktura danego klienta z archiwum.

Zmieniane są tylko: numer, data wystawienia, data wykonania usługi, kwota i termin płatności.
Cała reszta (dane stron, opis usługi, zwolnienie z VAT, rachunek) jest kopiowana z poprzedniej faktury,
którą KSeF już raz przyjął.
"""
from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as ET

import archive
from fa_pdf import parse_fa, render_pdf
from ksef_client import SUBJECT_SELLER, KsefClient, KsefError

NS = "http://crd.gov.pl/wzor/2025/06/25/13775/"
ET.register_namespace("", NS)
ET.register_namespace("xsi", "http://www.w3.org/2001/XMLSchema-instance")
ET.register_namespace("xsd", "http://www.w3.org/2001/XMLSchema")
Q = lambda tag: f"{{{NS}}}{tag}"


@dataclass
class Client:
    nip: str
    name: str
    address: str
    description: str
    amount: str           # kwota z ostatniej faktury (podpowiedź)
    pay_days: int
    last_number: str
    last_date: str
    template_path: str
    extra_lines: int = 0  # >0: ostatnia faktura miała więcej pozycji
    warnings: list = field(default_factory=list)


@dataclass
class Draft:
    client: Client
    number: str
    issue_date: date
    service_date: date
    pay_date: date
    amount: Decimal
    description: str
    xml: bytes = b""


# ---------------------------------------------------------------- szablony

def _txt(el, path):
    f = el.find(path)
    return (f.text or "").strip() if f is not None and f.text else ""


def clean_address(s: str) -> str:
    s = re.sub(r"^\s*adres\s*:\s*", "", s or "", flags=re.I)
    s = re.sub(r"\s*[\r\n]+\s*", ", ", s)
    s = re.sub(r",\s*,", ",", s)
    return re.sub(r"\s{2,}", " ", s).strip(" ,")


def find_templates(root: str) -> list[Client]:
    """Ostatnia zwykła faktura (nie korekta) dla każdego klienta z folderów Wystawione/XML."""
    best: dict[str, tuple] = {}
    for p in glob.glob(os.path.join(root, "Faktury *", "*", "Wystawione", "XML", "*.xml")):
        try:
            t = ET.parse(p).getroot()
        except ET.ParseError:
            continue
        if t.tag != Q("Faktura"):
            continue
        fa = t.find(Q("Fa"))
        if fa is None or _txt(fa, Q("RodzajFaktury")) != "VAT":
            continue
        nip = _txt(t, f"{Q('Podmiot2')}/{Q('DaneIdentyfikacyjne')}/{Q('NIP')}")
        if not nip:
            continue
        key = (_txt(fa, Q("P_1")), _num_value(_txt(fa, Q("P_2"))))
        if nip not in best or key > best[nip][0]:
            best[nip] = (key, p, t)
    clients = []
    for nip, (key, p, t) in best.items():
        fa = t.find(Q("Fa"))
        lines = fa.findall(Q("FaWiersz"))
        issue = _txt(fa, Q("P_1"))
        term = _txt(fa, f"{Q('Platnosc')}/{Q('TerminPlatnosci')}/{Q('Termin')}")
        try:
            days = (date.fromisoformat(term) - date.fromisoformat(issue)).days if term else 7
        except ValueError:
            days = 7
        c = Client(
            nip=nip,
            name=_txt(t, f"{Q('Podmiot2')}/{Q('DaneIdentyfikacyjne')}/{Q('Nazwa')}"),
            address=clean_address(_txt(t, f"{Q('Podmiot2')}/{Q('Adres')}/{Q('AdresL1')}")),
            description=_txt(lines[0], Q("P_7")) if lines else "",
            amount=_txt(fa, Q("P_15")), pay_days=max(days, 0), last_number=_txt(fa, Q("P_2")),
            last_date=issue, template_path=p, extra_lines=max(len(lines) - 1, 0),
        )
        if _txt(fa, Q("P_13_7")) == "" or any(_txt(fa, Q(f)) for f in ("P_13_1", "P_13_2", "P_13_3")):
            c.warnings.append("Ostatnia faktura nie była „zw.” – program obsługuje tylko faktury ze zwolnieniem z VAT.")
        if c.extra_lines:
            c.warnings.append("Ostatnia faktura miała kilka pozycji – nowa będzie miała jedną.")
        clients.append(c)
    clients.sort(key=lambda c: c.name.lower())
    return clients

# ---------------------------------------------------------------- termin płatności

PAY_DAYS = 5


def _easter(y: int) -> date:
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    month = (h + l_ - 7 * m + 114) // 31
    day = (h + l_ - 7 * m + 114) % 31 + 1
    return date(y, month, day)


def pl_holidays(y: int) -> set[date]:
    e = _easter(y)
    days = {date(y, 1, 1), date(y, 1, 6), date(y, 5, 1), date(y, 5, 3), date(y, 8, 15), date(y, 11, 1),
            date(y, 11, 11), date(y, 12, 25), date(y, 12, 26),
            e, e + timedelta(days=1), e + timedelta(days=49), e + timedelta(days=60)}
    if y >= 2025:
        days.add(date(y, 12, 24))  # Wigilia – dzień wolny od 2025 r.
    return days


def is_working_day(d: date) -> bool:
    return d.weekday() < 5 and d not in pl_holidays(d.year)


def payment_due(issue_date: date, days: int = PAY_DAYS) -> date:
    """Najwyżej `days` dni od wystawienia; jeśli wypada w weekend lub święto – ostatni dzień roboczy wcześniej."""
    due = issue_date + timedelta(days=days)
    while not is_working_day(due) and due > issue_date:
        due -= timedelta(days=1)
    return due

# ---------------------------------------------------------------- numeracja

_NUM = re.compile(r"^(?P<pre>\D*?)(?P<n>\d+)(?P<post>\D.*)?$")


def _num_value(s: str) -> int:
    m = _NUM.match(s or "")
    return int(m.group("n")) if m else 0


def _shape(number: str, year: int) -> tuple[str, str] | None:
    m = _NUM.match(number or "")
    if not m:
        return None
    post = m.group("post") or ""
    post = re.sub(r"(19|20)\d{2}", str(year), post)
    return m.group("pre"), post


def next_numbers(pattern_example: str, year: int, existing: list[str], count: int) -> list[str]:
    """Kolejne numery w tym samym formacie co przykład, np. „12/2026” → „13/2026”."""
    shape = _shape(pattern_example, year)
    if not shape:
        raise ValueError(f"Nie rozpoznaję wzoru numeru „{pattern_example}”.")
    pre, post = shape
    used = 0
    for num in existing:
        m = _NUM.match(num or "")
        if m and m.group("pre") == pre and (m.group("post") or "") == post:
            used = max(used, int(m.group("n")))
    return [f"{pre}{used + i}{post}" for i in range(1, count + 1)]


def issued_numbers(root: str, year: int, client: KsefClient | None = None, log=print) -> list[str]:
    """Numery faktur wystawionych w danym roku: z archiwum i (jeśli podano klienta KSeF) z KSeF."""
    nums = set()
    st = archive.load_state(root, year)
    for e in st["invoices"].values():
        if e.get("kind") == "wystawione" and e.get("number"):
            nums.add(e["number"])
    if client:
        tz = archive._tz()
        start = datetime(year, 1, 1, tzinfo=tz)
        end = min(datetime(year + 1, 1, 1, tzinfo=tz), datetime.now(tz) + timedelta(days=1))
        while start < end:
            stop = min(start + timedelta(days=88), end)
            for m in client.list_invoices(SUBJECT_SELLER, start.isoformat(timespec="milliseconds"),
                                          (stop - timedelta(milliseconds=1)).isoformat(timespec="milliseconds")):
                if m.get("invoiceNumber"):
                    nums.add(m["invoiceNumber"])
            start = stop
    return sorted(nums)

# ---------------------------------------------------------------- budowa XML

def parse_amount(s: str) -> Decimal:
    try:
        d = Decimal((s or "").replace(" ", "").replace(" ", "").replace(",", "."))
    except InvalidOperation:
        raise ValueError(f"„{s}” to nie jest kwota.")
    if d <= 0:
        raise ValueError("Kwota musi być większa od zera.")
    if d != d.quantize(Decimal("0.01")):
        raise ValueError("Kwota może mieć najwyżej 2 miejsca po przecinku.")
    return d


def _fmt(d: Decimal) -> str:
    d = d.quantize(Decimal("0.01"))
    return str(d.to_integral()) if d == d.to_integral() else f"{d:.2f}"


def _set(parent, tag, value):
    el = parent.find(Q(tag))
    if el is None:
        raise ValueError(f"W szablonie brakuje pola {tag}.")
    el.text = value


def build_xml(d: Draft) -> bytes:
    tree = ET.parse(d.client.template_path)
    t = tree.getroot()
    nag = t.find(Q("Naglowek"))
    now = datetime.now(timezone.utc)
    _set(nag, "DataWytworzeniaFa", now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z")
    if nag.find(Q("SystemInfo")) is not None:
        _set(nag, "SystemInfo", "ALTERfaktury")
    adr = t.find(f"{Q('Podmiot2')}/{Q('Adres')}/{Q('AdresL1')}")
    if adr is not None:
        adr.text = d.client.address
    fa = t.find(Q("Fa"))
    amount = _fmt(d.amount)
    _set(fa, "P_1", d.issue_date.isoformat())
    _set(fa, "P_2", d.number)
    if fa.find(Q("P_6")) is not None:
        _set(fa, "P_6", d.service_date.isoformat())
    _set(fa, "P_13_7", amount)
    _set(fa, "P_15", amount)
    lines = fa.findall(Q("FaWiersz"))
    for extra in lines[1:]:
        fa.remove(extra)
    w = lines[0]
    _set(w, "NrWierszaFa", "1")
    _set(w, "P_7", d.description)
    for tag in ("P_8B",):
        if w.find(Q(tag)) is not None:
            _set(w, tag, "1")
    for tag in ("P_9A", "P_9B", "P_11", "P_11A"):
        if w.find(Q(tag)) is not None:
            _set(w, tag, amount)
    term = fa.find(f"{Q('Platnosc')}/{Q('TerminPlatnosci')}/{Q('Termin')}")
    if term is not None:
        term.text = d.pay_date.isoformat()
    for tag in ("Zaplacono", "DataZaplaty"):
        el = fa.find(f"{Q('Platnosc')}/{Q(tag)}")
        if el is not None:
            fa.find(Q("Platnosc")).remove(el)
    return b'<?xml version="1.0" encoding="utf-8"?>' + ET.tostring(t, encoding="utf-8", xml_declaration=False)


def make_drafts(clients_amounts: list[tuple[Client, str, str]], numbers: list[str], issue_date: date,
                service_date: date) -> list[Draft]:
    drafts = []
    for (c, amount, desc), num in zip(clients_amounts, numbers):
        d = Draft(client=c, number=num, issue_date=issue_date, service_date=service_date,
                  pay_date=payment_due(issue_date), amount=parse_amount(amount),
                  description=(desc or c.description).strip())
        d.xml = build_xml(d)
        drafts.append(d)
    return drafts


def preview_pdfs(drafts: list[Draft], folder: str) -> list[str]:
    os.makedirs(folder, exist_ok=True)
    out = []
    for d in drafts:
        p = os.path.join(folder, f"PODGLĄD {archive.file_stem('wystawione', d.client.name, d.number)}.pdf")
        render_pdf(parse_fa(d.xml), p, "", direction="PODGLĄD – jeszcze nie wystawiona")
        out.append(p)
    return out

# ---------------------------------------------------------------- wysyłka

def issue(cfg: dict, token: str, env: str, drafts: list[Draft], log=print, client: KsefClient | None = None) -> list[dict]:
    """Wysyła faktury do KSeF i zapisuje je w archiwum. Zwraca listę wyników."""
    root = cfg["root"]
    test = env != "prod"
    client = client or KsefClient(cfg["nip"], token, env, log=log)
    client.login()
    session = client.open_session()
    log("→ Otwarto sesję wysyłki w KSeF.")
    results = []
    try:
        sent = []
        for d in drafts:
            try:
                ref = session.send(d.xml)
                sent.append((d, ref))
                log(f"   wysłano {d.number} ({d.client.name}), czekam na numer KSeF…")
            except KsefError as e:
                results.append({"draft": d, "ok": False, "error": str(e)})
                log(f"✗ {d.number}: {e}")
        for d, ref in sent:
            try:
                ksef_no = session.wait_for_ksef_number(ref)
                results.append({"draft": d, "ok": True, "ksef": ksef_no, "ref": ref})
                log(f"✓ Wystawiono {d.number} dla {d.client.name}: numer KSeF {ksef_no}")
            except KsefError as e:
                results.append({"draft": d, "ok": False, "error": str(e)})
                log(f"✗ {d.number}: {e}")
    finally:
        session.close()

    for r in results:
        if not r["ok"]:
            continue
        d = r["draft"]
        y, m = d.issue_date.year, d.issue_date.month
        if test:
            folder = os.path.join(root, "Faktury TEST KSeF", f"{y}-{m:02d}")
        else:
            folder = os.path.join(archive.month_dir(root, y, m), "Wystawione")
        os.makedirs(os.path.join(folder, "XML"), exist_ok=True)
        stem = archive.file_stem("wystawione", d.client.name, d.number)
        pdf = archive._unique(os.path.join(folder, stem + ".pdf"))
        xml = archive._unique(os.path.join(folder, "XML", os.path.splitext(os.path.basename(pdf))[0] + ".xml"))
        with open(xml, "wb") as f:
            f.write(d.xml)
        render_pdf(parse_fa(d.xml), pdf, r["ksef"], direction="Wystawione")
        upo = session.upo(r["ksef"])
        if upo:
            with open(os.path.splitext(xml)[0] + " UPO.xml", "wb") as f:
                f.write(upo)
        r["pdf"] = pdf
        if not test:
            st = archive.load_state(root, y)
            year_dir = os.path.join(root, f"Faktury {y}")
            st["invoices"][r["ksef"]] = {
                "source": "ksef", "ksef": r["ksef"], "kind": "wystawione", "kind_label": "Wystawiona",
                "month": f"{y}-{m:02d}", "issue_date": d.issue_date.isoformat(), "number": d.number,
                "party": d.client.name, "party_nip": d.client.nip, "correction": False,
                "net": float(d.amount), "vat": 0.0, "gross": float(d.amount), "currency": "PLN",
                "pdf": os.path.relpath(pdf, year_dir), "xml": os.path.relpath(xml, year_dir),
                "saved": datetime.now().isoformat(timespec="seconds"), "issued_by_app": True,
            }
            archive.save_state(root, y, st)
            archive.write_summary(root, y, m, st)
    return results
