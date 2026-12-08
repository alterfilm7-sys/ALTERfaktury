"""ALTERfaktury — okno w HTML/CSS (pywebview + WebView2). Logika programu jak w app.py."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import uuid
from datetime import date, datetime

import webview

import archive
import reminders
import settings
import updater
from archive import MONTHS, MONTHS_GEN
from gmail_source import Gmail, MailError, parse_services
from ksef_client import KsefClient
from version import VERSION

HERE = os.path.dirname(os.path.abspath(__file__))


def open_path(p: str):
    if sys.platform.startswith("win"):
        os.startfile(p)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p])


def _err(e: Exception) -> str:
    return str(e) or type(e).__name__


class Api:
    def __init__(self):
        self._cfg = settings.load()
        self._window = None
        self._asks: dict[str, tuple[threading.Event, dict]] = {}
        self._worker: threading.Thread | None = None
        self._stop_flag = False
        self._clients = []
        self._known: list[str] = []
        self._from_ksef = False
        self._issuing = False

    # ---------------------------------------------------------------- most do JS
    def _emit(self, obj: dict):
        if self._window:
            try:
                self._window.evaluate_js(f"window.ui && ui.on({json.dumps(obj)})")
            except Exception:  # noqa: BLE001
                pass

    def _log(self, text: str, target: str = "collect"):
        self._emit({"type": "log", "target": target, "text": text})

    def _ask(self, kind: str, payload: dict) -> dict:
        rid = uuid.uuid4().hex
        ev, holder = threading.Event(), {}
        self._asks[rid] = (ev, holder)
        self._emit({"type": "ask", "kind": kind, "id": rid, "payload": payload})
        ev.wait()
        self._asks.pop(rid, None)
        return holder

    def answer(self, rid, data):
        if rid in self._asks:
            ev, holder = self._asks[rid]
            holder.update(data or {})
            ev.set()
        return True

    # ---------------------------------------------------------------- start
    def init(self):
        y, m = archive.previous_month()
        threading.Thread(target=self._check_update, daemon=True).start()
        due = []
        if settings.is_configured(self._cfg) and not reminders.shown_today():
            due = self._reminders_due()
            if due:
                reminders.set_shown()
        return {"version": VERSION, "months": MONTHS, "year": y, "month": m,
                "years": list(range(2026, date.today().year + 1)),
                "kinds": self._cfg.get("kinds", ["zakupowe", "wystawione"]),
                "configured": settings.is_configured(self._cfg), "root": self._cfg.get("root", ""),
                "issue_env": self._cfg.get("issue_env", "test"), "reminders": due}

    def _check_update(self):
        info = updater.check()
        if info:
            self._emit({"type": "update", "info": info})

    # ---------------------------------------------------------------- zbieranie
    def set_kinds(self, kinds):
        self._cfg["kinds"] = [k for k in kinds if k in ("zakupowe", "wystawione")]
        settings.save(self._cfg)
        return True

    def month_info(self, y, m):
        y, m = int(y), int(m)
        root = self._cfg["root"]
        st = archive.load_state(root, y)
        entries = [e for _, e in archive._month_entries(st, y, m) if archive._exists(root, y, e.get("pdf", ""))]
        recent = sorted(entries, key=lambda e: e.get("saved", ""), reverse=True)[:4]
        files = archive.accountant_files(root, y, m)
        subject, body = archive.accountant_mail_text(self._cfg, y, m, files)
        dl = archive.deadline(y, m)
        left = (dl - date.today()).days
        sent = archive.sent_info(root, y, m)
        return {
            "count": len(entries),
            "by_kind": {"zakupowe": sum(e.get("kind") == "zakupowe" for e in entries),
                        "wystawione": sum(e.get("kind") == "wystawione" for e in entries)},
            "recent": [{"name": os.path.splitext(os.path.basename(e["pdf"]))[0], "source": e.get("source", "ksef"),
                        "kind": e.get("kind", "")} for e in recent],
            "mail": {"subject": subject, "body": body, "files": [os.path.basename(f) for f in files],
                     "deadline": f"{dl.day} {MONTHS_GEN[dl.month - 1]}", "left": left,
                     "sent": sent["at"].replace("T", ", ") if sent else ""},
            "non_ksef": [{"key": e["key"], "name": os.path.basename(e["path"]), "source": e.get("source"),
                          "date": e.get("issue_date", ""), "subject": e.get("mail_subject", ""),
                          "path": e["path"]} for e in archive.non_ksef_entries(root, y, m)],
        }

    def collect(self, y, m, kinds):
        if self._worker and self._worker.is_alive():
            return {"ok": False, "msg": "Zbieranie już trwa."}
        if not settings.is_configured(self._cfg):
            return {"ok": False, "msg": "Najpierw uzupełnij NIP i token KSeF w zakładce Więcej."}
        y, m = int(y), int(m)
        self._stop_flag = False
        secrets = settings.secrets(self._cfg)
        cfg = dict(self._cfg)

        def ask_name(path, when):
            return self._ask("scan", {"path": path, "name": os.path.basename(path),
                                      "when": when.strftime("%d.%m.%Y, %H:%M")}).get("name", "")

        def run():
            self._log(f"── {MONTHS[m - 1]} {y} ──")
            try:
                archive.collect(cfg, secrets, y, m, kinds, log=self._log,
                                progress=lambda d, t: self._emit({"type": "progress", "done": d, "total": t}),
                                should_stop=lambda: self._stop_flag, ask_name=ask_name,
                                ask_unknown=lambda info: self._ask("unknown", info))
            except Exception as e:  # noqa: BLE001
                self._log(f"✗ Nieoczekiwany błąd: {type(e).__name__}: {e}")
            self._emit({"type": "collect_done"})

        self._worker = threading.Thread(target=run, daemon=True)
        self._worker.start()
        return {"ok": True}

    def stop(self):
        self._stop_flag = True
        self._log("! Zatrzymuję po bieżącej fakturze…")
        return True

    def open_month(self, y, m):
        y, m = int(y), int(m)
        p = archive.month_dir(self._cfg["root"], y, m)
        if not os.path.isdir(p):
            p = os.path.join(self._cfg["root"], f"Faktury {y}")
        if not os.path.isdir(p):
            return {"ok": False, "msg": "Ten folder jeszcze nie istnieje. Najpierw zbierz faktury."}
        open_path(p)
        return {"ok": True}

    def open_file(self, path):
        if path and os.path.exists(path):
            open_path(path)
        return True

    # ---------------------------------------------------------------- księgowa
    def mail_ready(self):
        c = self._cfg
        return bool(c.get("gmail") and settings.get_gmail_password(c) and c.get("accountant"))

    def mail_preview(self, y, m):
        y, m = int(y), int(m)
        files = archive.accountant_files(self._cfg["root"], y, m)
        subject, body = archive.accountant_mail_text(self._cfg, y, m, files)
        size = sum(os.path.getsize(f) for f in files) / 1024 / 1024
        sent = archive.sent_info(self._cfg["root"], y, m)
        return {"to": self._cfg.get("accountant", ""), "from": self._cfg.get("gmail", ""), "subject": subject,
                "body": body, "files": [os.path.basename(f) for f in files], "size": f"{size:.1f}".replace(".", ","),
                "sent": sent["at"].replace("T", ", ") if sent else "", "ready": self.mail_ready()}

    def send_mail(self, y, m, body):
        y, m = int(y), int(m)
        cfg = self._cfg
        files = archive.accountant_files(cfg["root"], y, m)
        try:
            msg = archive.build_accountant_mail(cfg, y, m, files, body=body.rstrip() + "\n")
            Gmail(cfg["gmail"], settings.get_gmail_password(cfg)).send(msg)
            archive.mark_sent(cfg["root"], y, m, cfg["accountant"], files)
        except (MailError, OSError, KeyError) as e:
            return {"ok": False, "msg": _err(e)}
        att = f"załączniki: {len(files)}" if files else "bez załączników"
        self._log(f"✓ Wysłano mail do księgowej ({cfg['accountant']}, {att}).")
        return {"ok": True, "time": datetime.now().strftime("%H:%M"), "to": cfg["accountant"], "att": att}

    def remove_entry(self, y, key, mark_ksef, sender_or_party):
        if mark_ksef and sender_or_party:
            from email.utils import parseaddr
            addr = parseaddr(sender_or_party)[1] if "@" in sender_or_party else sender_or_party
            settings.add_ksef_sender(addr)
        name = archive.remove_entry(self._cfg["root"], int(y), key)
        self._log(f"Usunięto {name} (Kosz)." + (" Nadawca oznaczony jako wystawiający w KSeF." if mark_ksef else ""))
        return {"ok": True, "name": name}

    def entry_sender(self, y, key):
        e = archive.load_state(self._cfg["root"], int(y))["invoices"].get(key, {})
        return e.get("sender") or e.get("party", "")

    # ---------------------------------------------------------------- wystawianie
    def issue_load(self):
        import issue as im
        cfg = self._cfg
        self._clients = im.find_templates(cfg["root"])
        year = date.today().year
        nums, from_ksef, warn = [], False, ""
        try:
            token = settings.get_token(cfg)
            client = KsefClient(cfg["nip"], token, cfg.get("env", "prod"), log=lambda t: None) if token else None
            if client:
                client.login()
            nums = im.issued_numbers(cfg["root"], year, client)
            from_ksef = bool(client)
        except Exception as e:  # noqa: BLE001
            nums = im.issued_numbers(cfg["root"], year, None)
            warn = f"Nie sprawdziłem numeracji w KSeF ({_err(e)}). Numery z archiwum – sprawdź je."
        self._known = list(nums) + [c.last_number for c in self._clients]
        self._from_ksef = from_ksef
        return {"env": cfg.get("issue_env", "test"), "from_ksef": from_ksef, "warn": warn,
                "has_token": bool(settings.get_issue_token(cfg)), "today": date.today().isoformat(),
                "clients": [{"i": i, "name": c.name, "nip": c.nip, "last_number": c.last_number,
                             "last_date": c.last_date, "amount": c.amount, "description": c.description,
                             "warnings": c.warnings} for i, c in enumerate(self._clients)]}

    def _drafts(self, items, issue_date, service_date):
        import issue as im
        sel = [it for it in items if str(it.get("amount", "")).strip()]
        if not sel:
            raise ValueError("Wpisz kwotę przy co najmniej jednym kliencie.")
        issue_d, service_d = date.fromisoformat(issue_date), date.fromisoformat(service_date)
        latest = max(self._clients, key=lambda c: (c.last_date, im._num_value(c.last_number)))
        nums = im.next_numbers(latest.last_number, issue_d.year, self._known, len(sel))
        return im.make_drafts([(self._clients[int(it["i"])], it["amount"], it.get("desc", "")) for it in sel],
                              nums, issue_d, service_d)

    def issue_compute(self, items, issue_date, service_date):
        import issue as im
        try:
            issue_d = date.fromisoformat(issue_date)
            date.fromisoformat(service_date)
        except ValueError:
            return {"ok": False, "msg": "Popraw datę."}
        due = im.payment_due(issue_d)
        out = {"ok": True, "due": due.strftime("%d.%m.%Y"),
               "due_day": ["pon.", "wt.", "śr.", "czw.", "pt.", "sob.", "niedz."][due.weekday()], "numbers": {}}
        if not self._clients:
            return out
        latest = max(self._clients, key=lambda c: (c.last_date, im._num_value(c.last_number)))
        sel = [it for it in items if str(it.get("amount", "")).strip()]
        try:
            nums = im.next_numbers(latest.last_number, issue_d.year, self._known, max(len(sel), 1))
        except ValueError as e:
            return {"ok": False, "msg": _err(e)}
        out["next"] = nums[0]
        out["numbers"] = {str(it["i"]): n for it, n in zip(sel, nums)}
        bad = []
        for it in sel:
            try:
                im.parse_amount(str(it["amount"]))
            except ValueError as e:
                bad.append({"i": it["i"], "msg": _err(e)})
        out["bad"] = bad
        return out

    def issue_preview(self, items, issue_date, service_date):
        import issue as im
        try:
            drafts = self._drafts(items, issue_date, service_date)
        except ValueError as e:
            return {"ok": False, "msg": _err(e)}
        folder = os.path.join(tempfile.gettempdir(), "ALTERfaktury-podglad")
        for f in os.listdir(folder) if os.path.isdir(folder) else []:
            try:
                os.remove(os.path.join(folder, f))
            except OSError:
                pass
        for p in im.preview_pdfs(drafts, folder):
            open_path(p)
        return {"ok": True, "count": len(drafts)}

    def issue_summary(self, items, issue_date, service_date):
        try:
            drafts = self._drafts(items, issue_date, service_date)
        except ValueError as e:
            return {"ok": False, "msg": _err(e)}
        if not settings.get_issue_token(self._cfg):
            return {"ok": False, "msg": "Brak tokenu do wystawiania (Więcej → Wystawianie).", "settings": True}
        return {"ok": True, "env": self._cfg.get("issue_env", "test"),
                "rows": [{"number": d.number, "client": d.client.name, "amount": float(d.amount),
                          "issue": d.issue_date.isoformat(), "service": d.service_date.isoformat(),
                          "due": d.pay_date.isoformat()} for d in drafts]}

    def issue_send(self, items, issue_date, service_date):
        import issue as im
        if self._issuing:
            return {"ok": False, "msg": "Wystawianie już trwa."}
        try:
            drafts = self._drafts(items, issue_date, service_date)
        except ValueError as e:
            return {"ok": False, "msg": _err(e)}
        self._issuing = True
        cfg = dict(self._cfg)
        try:
            res = im.issue(cfg, settings.get_issue_token(cfg), cfg.get("issue_env", "test"), drafts,
                           log=lambda t: self._log(t, "issue"))
        except Exception as e:  # noqa: BLE001
            self._log(f"✗ {type(e).__name__}: {e}", "issue")
            res = []
        finally:
            self._issuing = False
        ok = [r for r in res if r["ok"]]
        for r in ok:
            self._known.append(r["draft"].number)
        folder = os.path.dirname(ok[0]["pdf"]) if ok else ""
        return {"ok": bool(ok), "done": [str(self._clients.index(r["draft"].client)) for r in ok],
                "count": len(ok), "folder": folder, "test": cfg.get("issue_env", "test") != "prod"}

    # ---------------------------------------------------------------- ustawienia
    def settings_get(self):
        c = self._cfg
        return {"nip": c.get("nip", ""), "root": c.get("root", ""), "env": c.get("env", "prod"),
                "gmail": c.get("gmail", ""), "accountant": c.get("accountant", ""), "scans": c.get("scans", ""),
                "services": c.get("services", ""), "mail_body": c.get("mail_body") or archive.DEFAULT_MAIL_BODY,
                "mail_extra": c.get("mail_extra") or archive.DEFAULT_MAIL_EXTRA, "issue_env": c.get("issue_env", "test"),
                "has_token": bool(settings.get_token(c)), "has_gpwd": bool(settings.get_gmail_password(c)),
                "has_itoken": bool(settings.get_issue_token(c))}

    def settings_save(self, d):
        nip = "".join(ch for ch in d.get("nip", "") if ch.isdigit())
        if len(nip) != 10:
            return {"ok": False, "msg": "NIP musi mieć 10 cyfr."}
        if not d.get("root", "").strip():
            return {"ok": False, "msg": "Wybierz folder archiwum."}
        c = self._cfg
        c.update(nip=nip, root=d["root"].strip(), env=d.get("env", "prod"), gmail=d.get("gmail", "").strip(),
                 accountant=d.get("accountant", "").strip(), scans=d.get("scans", "").strip(),
                 services=d.get("services", "").strip(), mail_body=d.get("mail_body", "").strip(),
                 mail_extra=d.get("mail_extra", "").strip(), issue_env=d.get("issue_env", "test"))
        if d.get("token", "").strip() and not settings.set_token(c, d["token"]):
            return {"ok": False, "msg": "Nie udało się zapisać tokenu w Menedżerze poświadczeń."}
        if d.get("gpwd", "").strip():
            if not c["gmail"]:
                return {"ok": False, "msg": "Najpierw wpisz adres Gmail."}
            settings.set_gmail_password(c, d["gpwd"])
        if d.get("itoken", "").strip():
            settings.set_issue_token(c, d["itoken"])
        if not settings.get_token(c):
            return {"ok": False, "msg": "Wklej token KSeF."}
        settings.save(c)
        return {"ok": True, "msg": "✓ Ustawienia zapisane."}

    def pick_folder(self, start=""):
        try:
            res = self._window.create_file_dialog(webview.FOLDER_DIALOG, directory=start or os.path.expanduser("~"))
        except Exception:  # noqa: BLE001
            return ""
        if not res:
            return ""
        return os.path.normpath(res[0] if isinstance(res, (list, tuple)) else res)

    def test_ksef(self):
        c = self._cfg
        try:
            KsefClient(c["nip"], settings.get_token(c), c.get("env", "prod"), log=lambda t: None).login()
            return {"ok": True, "msg": "✓ KSeF działa. Token jest poprawny."}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "msg": f"✗ {_err(e)}"}

    def test_gmail(self):
        c = self._cfg
        pwd = settings.get_gmail_password(c)
        if not c.get("gmail") or not pwd:
            return {"ok": False, "msg": "Wpisz adres Gmail i hasło aplikacji, potem Zapisz."}
        try:
            g = Gmail(c["gmail"], pwd)
            g.connect()
            g.close()
            g.check_smtp()
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "msg": f"✗ {_err(e)}"}
        names = ", ".join(n for n, _ in parse_services(c.get("services", ""))) or "brak usług"
        return {"ok": True, "msg": f"✓ Gmail działa (odczyt i wysyłka). Usługi: {names}."}

    # ---------------------------------------------------------------- przypomnienia
    def _reminders_due(self):
        return [{"name": r["name"], "due": r["due"].strftime("%d.%m.%Y"), "last": r["last"], "days": r["days_left"]}
                for r in reminders.due()]

    def reminders_list(self):
        return [{"name": r["name"], "due": r["due"].strftime("%d.%m.%Y")} for r in reminders.items()]

    def reminder_add(self, name, d):
        try:
            reminders.add_yearly(name.strip(), date.fromisoformat(d))
        except ValueError:
            return {"ok": False, "msg": "Podaj datę ostatniej płatności."}
        return {"ok": True}

    def reminder_remove(self, name):
        reminders.remove(name)
        return True

    def reminder_done(self, name):
        reminders.mark_done(name)
        return True

    # ---------------------------------------------------------------- aktualizacja
    def apply_update(self, url):
        if self._worker and self._worker.is_alive():
            return {"ok": False, "msg": "Poczekaj, aż skończy się zbieranie faktur."}
        try:
            updater.apply(url, log=lambda t: self._emit({"type": "update_log", "text": t}))
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "msg": f"Aktualizacja nie wyszła: {_err(e)}"}
        threading.Timer(0.6, updater.restart).start()
        return {"ok": True}

    def close_window(self):
        if self._window:
            self._window.destroy()
        return True


def run(view: str = ""):
    api = Api()
    url = os.path.join(HERE, "ui.html") + (f"#{view}" if view else "")
    small = view == "reminders"
    api._window = webview.create_window(
        "ALTERfaktury", url=url, js_api=api, width=440 if not small else 420, height=880 if not small else 420,
        min_size=(400, 600) if not small else (380, 320), background_color="#06080b", on_top=small)
    webview.start(gui="edgechromium" if sys.platform.startswith("win") else None,
                  icon=os.path.join(HERE, "ikona.ico"))
