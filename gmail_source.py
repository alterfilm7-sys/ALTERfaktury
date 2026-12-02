"""Faktury z Gmaila (np. Claude): IMAP z hasłem aplikacji, wyszukiwanie po regułach, załączniki PDF."""
from __future__ import annotations

import email
import imaplib
import re
import smtplib
from datetime import date
from email.message import EmailMessage
from email.policy import default as default_policy
from email.utils import parsedate_to_datetime

import requests

IMAP_HOST = "imap.gmail.com"
SMTP_HOST = "smtp.gmail.com"

DEFAULT_SERVICES = "Claude = from:anthropic"
UNKNOWN_QUERY = ('has:attachment filename:pdf (invoice OR faktura OR receipt OR rachunek OR "tax invoice" OR paragon) '
                 '-in:sent -from:me')


class MailError(Exception):
    pass


def parse_services(text: str) -> list[tuple[str, str]]:
    """Linie „Nazwa = zapytanie Gmail”."""
    out = []
    for line in (text or "").splitlines():
        if "=" not in line or line.strip().startswith("#"):
            continue
        name, query = line.split("=", 1)
        if name.strip() and query.strip():
            out.append((name.strip(), query.strip()))
    return out


class Gmail:
    def __init__(self, address: str, app_password: str, imap_cls=imaplib.IMAP4_SSL, smtp_cls=smtplib.SMTP_SSL,
                 imap_host=IMAP_HOST, smtp_host=SMTP_HOST, imap_port=993, smtp_port=465):
        self.address = address.strip()
        self.password = app_password.replace(" ", "").strip()
        self._imap_cls, self._smtp_cls = imap_cls, smtp_cls
        self._imap_host, self._smtp_host = imap_host, smtp_host
        self._imap_port, self._smtp_port = imap_port, smtp_port
        self.M = None

    # ---------------- odczyt ----------------
    def connect(self):
        try:
            self.M = self._imap_cls(self._imap_host, self._imap_port)
            self.M.login(self.address, self.password)
        except imaplib.IMAP4.error as e:
            raise MailError("Gmail odrzucił logowanie. Sprawdź adres i hasło aplikacji (Ustawienia → Poczta).") from e
        except OSError as e:
            raise MailError(f"Brak połączenia z Gmailem: {e}") from e
        self.M.select(self._all_mail(), readonly=True)

    def _all_mail(self) -> str:
        typ, data = self.M.list()
        for raw in data or []:
            line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
            if "\\All" in line:
                m = re.search(r'"([^"]+)"\s*$', line) or re.search(r"\s(\S+)\s*$", line)
                if m:
                    return f'"{m.group(1)}"'
        return "INBOX"

    def close(self):
        try:
            if self.M:
                self.M.logout()
        except Exception:
            pass

    def find(self, query: str, year: int, month: int) -> list[EmailMessage]:
        start = date(year, month, 1)
        end = date(year + (month == 12), month % 12 + 1, 1)
        q = f"{query} after:{start:%Y/%m/%d} before:{end:%Y/%m/%d}"
        typ, data = self.M.search(None, "X-GM-RAW", '"' + q.replace('"', "") + '"')
        if typ != "OK":
            raise MailError(f"Gmail nie przyjął wyszukiwania: {q}")
        msgs = []
        for num in (data[0] or b"").split():
            typ, parts = self.M.fetch(num, "(RFC822)")
            for p in parts:
                if isinstance(p, tuple):
                    msgs.append(email.message_from_bytes(p[1], policy=default_policy))
        return msgs

    # ---------------- wysyłka ----------------
    def check_smtp(self):
        try:
            with self._smtp_cls(self._smtp_host, self._smtp_port, timeout=30) as s:
                s.login(self.address, self.password)
        except smtplib.SMTPAuthenticationError as e:
            raise MailError("Gmail odrzucił logowanie do wysyłki. Sprawdź hasło aplikacji.") from e
        except OSError as e:
            raise MailError(f"Brak połączenia z Gmailem: {e}") from e

    def send(self, msg: EmailMessage):
        try:
            with self._smtp_cls(self._smtp_host, self._smtp_port, timeout=60) as s:
                s.login(self.address, self.password)
                s.send_message(msg)
        except smtplib.SMTPException as e:
            raise MailError(f"Nie udało się wysłać maila: {e}") from e
        except OSError as e:
            raise MailError(f"Brak połączenia z Gmailem: {e}") from e


def invoice_pdfs(msg: EmailMessage, log=print, http_get=requests.get) -> list[tuple[str, bytes]]:
    """Zwraca PDF-y faktur z maila. Woli pliki „invoice/faktura” od „receipt/paragon”."""
    pdfs = []
    for part in msg.iter_attachments():
        name = part.get_filename() or ""
        ctype = part.get_content_type()
        if name.lower().endswith(".pdf") or ctype == "application/pdf":
            data = part.get_payload(decode=True)
            if data:
                pdfs.append((name or "faktura.pdf", data))
    if not pdfs:
        # Stripe (np. Anthropic) czasem daje tylko link do PDF faktury
        body = msg.get_body(preferencelist=("html", "plain"))
        text = body.get_content() if body else ""
        links = re.findall(r"https://pay\.stripe\.com/invoice/[^\s\"'<>]+?/pdf[^\s\"'<>]*", text)
        for url in dict.fromkeys(links):
            try:
                r = http_get(url.replace("&amp;", "&"), timeout=60)
                if r.ok and r.content[:4] == b"%PDF":
                    pdfs.append(("Invoice.pdf", r.content))
                    break
            except requests.RequestException:
                pass
        if not pdfs:
            log(f"   ! Mail „{msg.get('Subject', '')}” nie ma PDF-a. Pobierz fakturę ręcznie z linku w mailu.")
    preferred = [p for p in pdfs if re.search(r"invoice|faktur", p[0], re.I)]
    return preferred or pdfs


def mail_date(msg: EmailMessage) -> str:
    try:
        return parsedate_to_datetime(msg["Date"]).date().isoformat()
    except (TypeError, ValueError):
        return ""


def sender(msg: EmailMessage) -> tuple[str, str]:
    from email.utils import parseaddr
    name, addr = parseaddr(str(msg.get("From", "")))
    if not name:
        name = addr.split("@")[-1].split(".")[-2] if "@" in addr and addr.count(".") else addr
    return name.strip().strip('"'), addr


def message_id(msg: EmailMessage) -> str:
    return (msg.get("Message-ID") or "").strip() or f"{msg.get('Date')}|{msg.get('Subject')}"
