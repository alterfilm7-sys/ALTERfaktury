"""Minimalny klient API KSeF 2.0: logowanie tokenem KSeF, lista faktur, pobieranie XML.

Tylko odczyt. Program nigdy nie wysyła faktur do KSeF.
"""
from __future__ import annotations

import base64
import time
from datetime import datetime, timezone

import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ENVIRONMENTS = {
    "prod": "https://api.ksef.mf.gov.pl",
    "test": "https://api-test.ksef.mf.gov.pl",
    "demo": "https://api-demo.ksef.mf.gov.pl",
}
# Ścieżki API bywają podawane jako /v2/... albo /api/v2/... — próbujemy obu.
PREFIXES = ("/v2", "/api/v2")

SUBJECT_BUYER = "Subject2"   # faktury zakupowe (jestem nabywcą)
SUBJECT_SELLER = "Subject1"  # faktury wystawione (jestem sprzedawcą)


class KsefError(Exception):
    pass


def _error_text(resp: requests.Response) -> str:
    try:
        data = resp.json()
    except ValueError:
        return f"HTTP {resp.status_code}: {resp.text[:300]}"
    parts = []
    exc = data.get("exception") if isinstance(data, dict) else None
    if isinstance(exc, dict):
        for d in exc.get("exceptionDetailList") or []:
            desc = d.get("exceptionDescription") or ""
            code = d.get("exceptionCode")
            details = "; ".join(d.get("details") or [])
            parts.append(f"{desc} (kod {code}){' – ' + details if details else ''}")
    if not parts and isinstance(data, dict):
        for k in ("title", "detail", "message", "description"):
            if data.get(k):
                parts.append(str(data[k]))
    return f"HTTP {resp.status_code}: " + (" | ".join(parts) if parts else str(data)[:300])


def _parse_ms(value) -> int:
    """Zamienia znacznik czasu z KSeF (ISO, często z 7 cyframi ułamka) na milisekundy Unix."""
    if isinstance(value, (int, float)):
        return int(value)
    s = str(value).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    tz = ""
    for sign in ("+", "-"):
        idx = s.rfind(sign)
        if idx > 10:  # pomiń myślniki w dacie
            s, tz = s[:idx], s[idx:]
            break
    frac = ""
    if "." in s:
        s, frac = s.split(".", 1)
    frac = (frac + "000000")[:6]
    dt = datetime.fromisoformat(f"{s}.{frac}{tz or '+00:00'}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


class KsefClient:
    def __init__(self, nip: str, token: str, env: str = "prod", log=print, session: requests.Session | None = None):
        self.nip = "".join(ch for ch in nip if ch.isdigit())
        self.token = token.strip()
        self.base = ENVIRONMENTS[env]
        self.prefix = PREFIXES[0]
        self.log = log
        self.s = session or requests.Session()
        self.s.headers["Accept"] = "application/json"
        self.s.headers["User-Agent"] = "ALTERfaktury/1.0"
        self.access_token: str | None = None

    # ---------------- HTTP ----------------
    def _url(self, path: str) -> str:
        return f"{self.base}{self.prefix}{path}"

    def _req(self, method: str, path: str, *, auth: str | None = None, ok=(200, 201, 202), raw=False, **kw):
        headers = kw.pop("headers", {})
        if auth:
            headers["Authorization"] = f"Bearer {auth}"
        for attempt in range(5):
            try:
                resp = self.s.request(method, self._url(path), headers=headers, timeout=60, **kw)
            except requests.RequestException as e:
                if attempt == 4:
                    raise KsefError(f"Brak połączenia z KSeF: {e}") from e
                time.sleep(2 + attempt * 2)
                continue
            if resp.status_code == 429:
                wait = int(resp.headers.get("Retry-After", "10") or 10)
                self.log(f"   KSeF prosi o chwilę przerwy, czekam {wait} s…")
                time.sleep(min(wait, 120))
                continue
            if resp.status_code in (502, 503, 504) and attempt < 4:
                time.sleep(3 + attempt * 3)
                continue
            if resp.status_code not in ok:
                raise KsefError(_error_text(resp))
            return resp if raw else (resp.json() if resp.content else {})
        raise KsefError("KSeF nie odpowiada mimo kilku prób.")

    # ---------------- logowanie ----------------
    def _challenge(self) -> dict:
        last = None
        for prefix in PREFIXES:
            self.prefix = prefix
            try:
                return self._req("POST", "/auth/challenge", json={})
            except KsefError as e:
                last = e
                if "HTTP 404" not in str(e):
                    raise
        raise last  # type: ignore[misc]

    def _token_cert(self):
        certs = self._req("GET", "/security/public-key-certificates")
        now = datetime.now(timezone.utc).timestamp() * 1000
        best = None
        for c in certs if isinstance(certs, list) else certs.get("certificates", []):
            usage = c.get("usage") or []
            if isinstance(usage, str):
                usage = [usage]
            if "KsefTokenEncryption" not in usage:
                continue
            try:
                if c.get("validTo") and _parse_ms(c["validTo"]) < now:
                    continue
                if c.get("validFrom") and _parse_ms(c["validFrom"]) > now:
                    continue
            except ValueError:
                pass
            best = c
        if not best:
            raise KsefError("KSeF nie zwrócił klucza do szyfrowania tokenu.")
        return x509.load_der_x509_certificate(base64.b64decode(best["certificate"]))

    def login(self):
        if not self.nip or len(self.nip) != 10:
            raise KsefError("NIP musi mieć 10 cyfr (Ustawienia).")
        if not self.token:
            raise KsefError("Brak tokenu KSeF (Ustawienia).")
        self.log("→ Łączę się z KSeF…")
        ch = self._challenge()
        ts_ms = ch.get("timestampMs") or _parse_ms(ch["timestamp"])
        cert = self._token_cert()
        key = cert.public_key()
        if not isinstance(key, rsa.RSAPublicKey):
            raise KsefError("Klucz KSeF ma nieobsługiwany typ (oczekiwano RSA). Daj znać, dopiszę obsługę.")
        payload = f"{self.token}|{ts_ms}".encode("utf-8")
        enc = key.encrypt(payload, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
        init = self._req("POST", "/auth/ksef-token", json={
            "challenge": ch["challenge"],
            "contextIdentifier": {"type": "Nip", "value": self.nip},
            "encryptedToken": base64.b64encode(enc).decode("ascii"),
        })
        auth_token = init["authenticationToken"]["token"]
        ref = init["referenceNumber"]
        for _ in range(40):
            st = self._req("GET", f"/auth/{ref}", auth=auth_token)
            code = (st.get("status") or {}).get("code")
            if code == 200:
                break
            if code and code >= 300:
                desc = (st.get("status") or {}).get("description", "")
                details = "; ".join((st.get("status") or {}).get("details") or [])
                raise KsefError(f"Logowanie odrzucone ({code}): {desc} {details}".strip())
            time.sleep(1)
        else:
            raise KsefError("KSeF zbyt długo potwierdza logowanie. Spróbuj za chwilę.")
        tok = self._req("POST", "/auth/token/redeem", auth=auth_token, json={})
        self.access_token = tok["accessToken"]["token"]
        self.log("✓ Zalogowano do KSeF.")

    # ---------------- faktury ----------------
    def list_invoices(self, subject_type: str, date_from: str, date_to: str) -> list[dict]:
        """Metadane faktur z zakresu dat wystawienia (ISO z przesunięciem strefy)."""
        out: list[dict] = []
        page = 0
        while True:
            data = self._req(
                "POST", "/invoices/query/metadata", auth=self.access_token,
                params={"pageOffset": page, "pageSize": 100, "sortOrder": "Asc"},
                json={"subjectType": subject_type,
                      "dateRange": {"dateType": "Issue", "from": date_from, "to": date_to}},
            )
            out.extend(data.get("invoices") or [])
            if data.get("isTruncated"):
                self.log("   ! KSeF przyciął wynik (bardzo dużo faktur). Część może nie zostać pobrana.")
            if not data.get("hasMore"):
                break
            page += 1
        return out

    def download_xml(self, ksef_number: str) -> bytes:
        resp = self._req("GET", f"/invoices/ksef/{ksef_number}", auth=self.access_token,
                         headers={"Accept": "application/xml"}, raw=True)
        return resp.content

    # ---------------- wystawianie (sesja interaktywna) ----------------
    def _cert(self, usage: str):
        certs = self._req("GET", "/security/public-key-certificates")
        for c in certs if isinstance(certs, list) else certs.get("certificates", []):
            u = c.get("usage") or []
            if (usage in u) if isinstance(u, list) else u == usage:
                return x509.load_der_x509_certificate(base64.b64decode(c["certificate"]))
        raise KsefError(f"KSeF nie zwrócił klucza „{usage}”.")

    def open_session(self) -> "OnlineSession":
        import os as _os
        key, iv = _os.urandom(32), _os.urandom(16)
        pub = self._cert("SymmetricKeyEncryption").public_key()
        enc_key = pub.encrypt(key, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
        data = self._req("POST", "/sessions/online", auth=self.access_token, json={
            "formCode": {"systemCode": "FA (3)", "schemaVersion": "1-0E", "value": "FA"},
            "encryption": {"encryptedSymmetricKey": base64.b64encode(enc_key).decode(),
                           "initializationVector": base64.b64encode(iv).decode()},
        })
        return OnlineSession(self, data["referenceNumber"], key, iv)


class OnlineSession:
    """Otwarta sesja wysyłki faktur. Zawsze zamykaj przez close()."""

    def __init__(self, client: KsefClient, ref: str, key: bytes, iv: bytes):
        self.c, self.ref, self.key, self.iv = client, ref, key, iv

    def send(self, xml: bytes) -> str:
        import hashlib

        from cryptography.hazmat.primitives import padding as sym_padding
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        padder = sym_padding.PKCS7(128).padder()
        padded = padder.update(xml) + padder.finalize()
        enc = Cipher(algorithms.AES(self.key), modes.CBC(self.iv)).encryptor()
        encrypted = enc.update(padded) + enc.finalize()
        b64sha = lambda b: base64.b64encode(hashlib.sha256(b).digest()).decode()
        data = self.c._req("POST", f"/sessions/online/{self.ref}/invoices", auth=self.c.access_token, json={
            "invoiceHash": b64sha(xml), "invoiceSize": len(xml),
            "encryptedInvoiceHash": b64sha(encrypted), "encryptedInvoiceSize": len(encrypted),
            "encryptedInvoiceContent": base64.b64encode(encrypted).decode(), "offlineMode": False,
        })
        return data["referenceNumber"]

    def wait_for_ksef_number(self, invoice_ref: str, timeout: int = 120) -> str:
        start = time.time()
        while time.time() - start < timeout:
            st = self.c._req("GET", f"/sessions/{self.ref}/invoices/{invoice_ref}", auth=self.c.access_token)
            status = st.get("status") or {}
            code = status.get("code")
            if code == 200 and st.get("ksefNumber"):
                return st["ksefNumber"]
            if code and code >= 300:
                details = status.get("details") or []
                if isinstance(details, str):
                    details = [details]
                raise KsefError(f"KSeF odrzucił fakturę ({code}): {status.get('description', '')} "
                                + "; ".join(details)).strip()
            time.sleep(2)
        raise KsefError("KSeF nie potwierdził faktury w 2 minuty. Sprawdź w Aplikacji Podatnika, "
                        "czy się pojawiła, zanim wystawisz ją ponownie.")

    def close(self):
        try:
            self.c._req("POST", f"/sessions/online/{self.ref}/close", auth=self.c.access_token, json={})
        except KsefError:
            pass

    def upo(self, ksef_number: str, tries: int = 5) -> bytes | None:
        for _ in range(tries):
            try:
                r = self.c._req("GET", f"/sessions/{self.ref}/invoices/ksef/{ksef_number}/upo",
                                auth=self.c.access_token, headers={"Accept": "application/xml"}, raw=True)
                if r.content:
                    return r.content
            except KsefError:
                pass
            time.sleep(3)
        return None
