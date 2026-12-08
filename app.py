"""ALTERfaktury — okno programu. Uruchamiane ręcznie z ikony na pulpicie."""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from datetime import date
from tkinter import filedialog, ttk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import archive  # noqa: E402
import reminders  # noqa: E402
import settings  # noqa: E402
import updater  # noqa: E402
from version import VERSION  # noqa: E402
from archive import MONTHS, MONTHS_GEN, collect, month_dir, previous_month  # noqa: E402
from gmail_source import Gmail, MailError, parse_services  # noqa: E402
from ksef_client import KsefClient, KsefError  # noqa: E402

BG = "#06080b"
PANEL = "#10151a"
PANEL2 = "#1a2128"
BORDER = "#26303a"
LINE = "#1c242c"
LOGBG = "#0a0e12"
FG = "#eef3ef"
MUTE = "#9aa6a0"
DIM = "#66726c"
NEON = "#3dff8a"
NEON_HI = "#7dffb0"
NEON_DIM = "#22c96a"
WARN = "#ffd36b"
BAD = "#ff6b7a"

FONT = ("Segoe UI", 10)
FONT_B = ("Segoe UI Semibold", 10)
SMALL = ("Segoe UI", 8)
LABEL = ("Segoe UI Semibold", 8)
MONO = ("Consolas", 10)
TITLE = ("Segoe UI Black", 16)


def _round_rect(c: tk.Canvas, x1, y1, x2, y2, r, **kw):
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, **kw)


def open_path(p: str):
    if sys.platform.startswith("win"):
        os.startfile(p)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p])


class NeonButton(tk.Canvas):
    """Zaokrąglony przycisk w stylu ALTERcut: neonowy (solid) albo szklany."""

    def __init__(self, master, text, command, solid=False, big=False, **kw):
        import tkinter.font as tkfont
        self._solid, self._cmd, self._enabled, self._hover = solid, command, True, False
        self._text = text
        self._font = tkfont.Font(family="Segoe UI Black" if big else "Segoe UI Semibold", size=11 if big else 10)
        self._padx, self._h = (22, 50) if big else (16, 34)
        bg = kw.pop("bg", None) or master["bg"]
        super().__init__(master, height=self._h, width=self._natural_w(), bg=bg, highlightthickness=0, bd=0,
                         cursor="hand2", **kw)
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", lambda e: self._enabled and self._cmd())
        self._draw()

    def _natural_w(self):
        return self._font.measure(self._text) + 2 * self._padx

    def configure(self, cnf=None, **kw):
        if "text" in kw:
            self._text = kw.pop("text")
            super().configure(width=self._natural_w())
            self._draw()
        if kw or cnf:
            return super().configure(cnf, **kw)
    config = configure

    def cget(self, key):
        return self._text if key == "text" else super().cget(key)

    def _set_hover(self, on):
        self._hover = on
        self._draw()

    def _draw(self):
        self.delete("all")
        w = max(self.winfo_width(), 2) if self.winfo_ismapped() else int(super().cget("width"))
        h = self._h
        r = 14 if self._h > 40 else 11
        if not self._enabled:
            fill, outline, fg = PANEL2, PANEL2, DIM
            super().configure(cursor="arrow")
        else:
            super().configure(cursor="hand2")
            if self._solid:
                fill, outline, fg = (NEON_HI if self._hover else NEON), NEON, BG
            else:
                fill, outline, fg = ("#222b33" if self._hover else PANEL2), (NEON_DIM if self._hover else BORDER), FG
        _round_rect(self, 1, 1, w - 1, h - 1, r, fill=fill, outline=outline, width=1)
        if self._enabled and self._solid:
            _round_rect(self, 4, 3, w - 4, h * 0.45, r - 3, fill=NEON_HI if not self._hover else "#a8ffcb", outline="")
            _round_rect(self, 1, h * 0.35, w - 1, h - 1, r, fill=fill, outline="")
        self.create_text(w / 2, h / 2, text=self._text, fill=fg, font=self._font)

    def set_enabled(self, on: bool):
        self._enabled = on
        self._draw()


class Switch(tk.Frame):
    """Przełącznik jak w ALTERcut (zamiast pola wyboru)."""

    def __init__(self, master, text, variable, command=None, bg=None, font=None):
        bg = bg or master["bg"]
        super().__init__(master, bg=bg, cursor="hand2")
        self.var, self.cmd = variable, command
        self.c = tk.Canvas(self, width=38, height=22, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.c.pack(side="left")
        self.lbl = tk.Label(self, text=text, bg=bg, fg=FG, font=font or FONT, cursor="hand2", justify="left")
        self.lbl.pack(side="left", padx=(8, 0))
        for w in (self, self.c, self.lbl):
            w.bind("<Button-1>", self._toggle)
        variable.trace_add("write", lambda *a: self._draw())
        self._draw()

    def _toggle(self, e=None):
        self.var.set(not self.var.get())
        if self.cmd:
            self.cmd()

    def _draw(self):
        on = bool(self.var.get())
        self.c.delete("all")
        _round_rect(self.c, 1, 1, 37, 21, 10, fill=NEON_DIM if on else "#2a333c", outline="")
        x = 25 if on else 13
        self.c.create_oval(x - 8, 3, x + 8, 19, fill="#ffffff", outline="")


def dark_entry(parent, var, show=None, width=48):
    return tk.Entry(parent, textvariable=var, bg=PANEL2, fg=FG, insertbackground=NEON, relief="flat", font=FONT,
                    highlightthickness=1, highlightbackground=BORDER, highlightcolor=NEON, width=width, show=show)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("ALTERfaktury")
        self.configure(bg=BG)
        self.geometry("660x760")
        self.minsize(580, 620)
        self.ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ikona.ico")
        self._set_icon(self)
        self.cfg = settings.load()
        self.q: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None
        self.stop_flag = False
        self._style()
        self._build()
        self.after(100, self._poll)
        if not settings.is_configured(self.cfg):
            self.after(300, lambda: SettingsDialog(self, first_run=True))
        else:
            self.after(600, self._show_reminders)
        threading.Thread(target=lambda: self.q.put(("update", updater.check())), daemon=True).start()

    def _show_reminders(self):
        due = reminders.due()
        if due and not reminders.shown_today():
            reminders.set_shown()
            ReminderDialog(self, due)

    def _set_icon(self, win):
        if os.path.exists(self.ico) and sys.platform.startswith("win"):
            try:
                win.iconbitmap(self.ico)
            except tk.TclError:
                pass

    # ---------------------------------------------------------------- wygląd
    def _style(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure("TCombobox", fieldbackground=PANEL2, background=PANEL2, foreground=FG, arrowcolor=NEON,
                     bordercolor=NEON_DIM, lightcolor=PANEL2, darkcolor=PANEL2, selectbackground=PANEL2,
                     selectforeground=FG, padding=5)
        st.map("TCombobox", fieldbackground=[("readonly", PANEL2)], foreground=[("readonly", FG)])
        self.option_add("*TCombobox*Listbox.background", PANEL2)
        self.option_add("*TCombobox*Listbox.foreground", FG)
        self.option_add("*TCombobox*Listbox.selectBackground", NEON)
        self.option_add("*TCombobox*Listbox.selectForeground", BG)
        st.configure("Neon.Horizontal.TProgressbar", troughcolor=PANEL2, background=NEON, bordercolor=BG,
                     lightcolor=NEON, darkcolor=NEON, thickness=4)
        st.configure("Dark.TNotebook", background=BG, borderwidth=0, tabmargins=0)
        st.configure("Dark.TNotebook.Tab", background=PANEL, foreground=MUTE, padding=(14, 6), borderwidth=0,
                     font=FONT_B)
        st.map("Dark.TNotebook.Tab", background=[("selected", BG)], foreground=[("selected", NEON)])

    def _build(self):
        top = tk.Frame(self, bg=PANEL, padx=18, pady=12)
        top.pack(fill="x")
        tk.Label(top, text="ALTER", font=TITLE, fg=FG, bg=PANEL).pack(side="left")
        tk.Label(top, text="faktury", font=TITLE, fg=NEON, bg=PANEL).pack(side="left")
        tk.Label(top, text=f" {VERSION} ", font=("Segoe UI Semibold", 8), fg="#dfe7e2", bg="#26303a").pack(
            side="left", padx=(10, 0), pady=(4, 0))
        gear = tk.Label(top, text="Ustawienia", font=FONT, fg=MUTE, bg=PANEL, cursor="hand2")
        gear.pack(side="right")
        gear.bind("<Button-1>", lambda e: SettingsDialog(self))
        gear.bind("<Enter>", lambda e: gear.configure(fg=NEON))
        gear.bind("<Leave>", lambda e: gear.configure(fg=MUTE))
        NeonButton(top, "Wystaw faktury", lambda: IssueWindow(self)).pack(side="right", padx=(0, 16))

        body = tk.Frame(self, bg=BG, padx=18, pady=16)
        body.pack(fill="both", expand=True)

        tk.Label(body, text="MIESIĄC", font=LABEL, fg=DIM, bg=BG).pack(anchor="w")
        row = tk.Frame(body, bg=BG)
        row.pack(fill="x", pady=(4, 12))
        y, m = previous_month()
        self.month = tk.StringVar(value=MONTHS[m - 1])
        self.year = tk.StringVar(value=str(y))
        cb = ttk.Combobox(row, textvariable=self.month, values=MONTHS, state="readonly", width=14, font=FONT)
        cb.pack(side="left")
        years = [str(v) for v in range(2026, date.today().year + 1)]
        cy = ttk.Combobox(row, textvariable=self.year, values=years, state="readonly", width=6, font=FONT)
        cy.pack(side="left", padx=(8, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: self._month_changed())
        cy.bind("<<ComboboxSelected>>", lambda e: self._month_changed())

        kinds = tk.Frame(row, bg=BG)
        kinds.pack(side="right")
        self.k_buy = tk.BooleanVar(value="zakupowe" in self.cfg.get("kinds", []))
        self.k_sell = tk.BooleanVar(value="wystawione" in self.cfg.get("kinds", []))
        for text, var in (("Zakupowe", self.k_buy), ("Wystawione", self.k_sell)):
            Switch(kinds, text, var, command=self._save_kinds, bg=BG).pack(side="left", padx=(12, 0))

        self.go = NeonButton(body, "", self.start, solid=True, big=True)
        self.go.pack(fill="x")

        self.pb = ttk.Progressbar(body, style="Neon.Horizontal.TProgressbar", mode="determinate")
        self.pb.pack(fill="x", pady=(10, 0))

        logf = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        logf.pack(fill="both", expand=True, pady=(12, 12))
        self.log = tk.Text(logf, bg=LOGBG, fg=MUTE, font=MONO, bd=0, padx=10, pady=8, wrap="word",
                           insertbackground=NEON, highlightthickness=0, state="disabled", height=12)
        sb = tk.Scrollbar(logf, command=self.log.yview, bg=PANEL, troughcolor=PANEL, bd=0, width=10)
        self.log.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        for tag, color in (("ok", NEON), ("err", BAD), ("warn", WARN), ("info", FG)):
            self.log.tag_configure(tag, foreground=color)

        # panel księgowej
        self.acc = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=BORDER, padx=12, pady=10)
        self.acc.pack(fill="x", pady=(0, 12))
        head = tk.Frame(self.acc, bg=PANEL)
        head.pack(fill="x")
        tk.Label(head, text="MAIL DO KSIĘGOWEJ", font=LABEL, fg=DIM, bg=PANEL).pack(side="left")
        self.deadline_lbl = tk.Label(head, text="", font=SMALL, fg=MUTE, bg=PANEL)
        self.deadline_lbl.pack(side="right")
        self.acc_files = tk.Label(self.acc, text="", font=FONT, fg=FG, bg=PANEL, justify="left", anchor="w",
                                  wraplength=560)
        self.acc_files.pack(fill="x", pady=(6, 8))
        arow = tk.Frame(self.acc, bg=PANEL)
        arow.pack(fill="x")
        self.send_btn = NeonButton(arow, "Wyślij księgowej…", self.send_dialog)
        self.send_btn.pack(side="left")
        NeonButton(arow, "Faktury spoza KSeF…", lambda: NonKsefWindow(self, *self._ym())).pack(side="left", padx=(8, 0))
        self.sent_lbl = tk.Label(arow, text="", font=SMALL, fg=NEON, bg=PANEL)
        self.sent_lbl.pack(side="left", padx=(10, 0))

        bottom = tk.Frame(body, bg=BG)
        bottom.pack(fill="x")
        self.open_btn = NeonButton(bottom, "Otwórz folder miesiąca", self.open_month)
        self.open_btn.pack(side="left")
        self.stop_btn = NeonButton(bottom, "Zatrzymaj", self.stop)
        self.stop_btn.pack(side="left", padx=(8, 0))
        self.stop_btn.set_enabled(False)
        self.status = tk.Label(bottom, text="", font=("Segoe UI", 9), fg=DIM, bg=BG)
        self.status.pack(side="right")

        self._month_changed()
        self._write(f"Archiwum: {self.cfg['root']}", "info")
        self._write("Wybierz miesiąc i kliknij zielony przycisk. Pobrane wcześniej faktury są pomijane.")

    # ---------------------------------------------------------------- pomocnicze
    def _ym(self) -> tuple[int, int]:
        return int(self.year.get()), MONTHS.index(self.month.get()) + 1

    def _month_changed(self):
        y, m = self._ym()
        self.go.configure(text=f"ZBIERZ FAKTURY ZA {MONTHS[m - 1].upper()} {y}")
        self.refresh_accountant()

    def refresh_accountant(self):
        y, m = self._ym()
        files = archive.accountant_files(self.cfg["root"], y, m)
        subject, body = archive.accountant_mail_text(self.cfg, y, m, files)
        att = ("Załączniki: " + ", ".join(os.path.basename(f) for f in files)) if files else "Bez załączników"
        self.acc_files.configure(text=f"Temat: {subject}\n\n{body.strip()}\n\n{att}", fg=FG)
        dl = archive.deadline(y, m)
        left = (dl - date.today()).days
        when = f"termin: {dl.day} {MONTHS_GEN[dl.month - 1]}"
        if left > 1:
            when += f" (za {left} dni)"
        elif left == 1:
            when += " (jutro)"
        elif left == 0:
            when += " (dziś)"
        else:
            when += " (minął)"
        sent = archive.sent_info(self.cfg["root"], y, m)
        self.deadline_lbl.configure(text=when, fg=WARN if 0 <= left <= 2 and not sent else MUTE)
        if sent:
            d = sent["at"].replace("T", ", ")
            self.sent_lbl.configure(text=f"✓ wysłano {d}")
        else:
            self.sent_lbl.configure(text="")
        self.send_btn.set_enabled(not (self.worker and self.worker.is_alive()))

    def _save_kinds(self):
        self.cfg["kinds"] = [k for k, v in (("zakupowe", self.k_buy), ("wystawione", self.k_sell)) if v.get()]
        settings.save(self.cfg)

    def _write(self, text: str, tag: str | None = None):
        if tag is None:
            s = text.strip()
            tag = "ok" if s.startswith(("✓", "↻")) else "err" if s.startswith("✗") else \
                "warn" if s.startswith(("!", "■")) else None
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n", tag or ())
        self.log.see("end")
        self.log.configure(state="disabled")

    def _poll(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self._write(payload)
                elif kind == "progress":
                    done, total = payload
                    self.pb.configure(maximum=max(total, 1), value=done)
                    self.status.configure(text=f"KSeF {done}/{total}" if total else "")
                elif kind == "ask":
                    ScanNameDialog(self, *payload)
                elif kind == "ask_unknown":
                    UnknownInvoiceDialog(self, *payload)
                elif kind == "update":
                    if payload:
                        UpdateDialog(self, payload)
                elif kind == "done":
                    self._finish()
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def ask_unknown_threadsafe(self, info):
        ev = threading.Event()
        holder: dict = {}
        self.q.put(("ask_unknown", (info, ev, holder)))
        ev.wait()
        return holder

    def ask_name_threadsafe(self, path, when):
        ev = threading.Event()
        holder: dict = {}
        self.q.put(("ask", (path, when, ev, holder)))
        ev.wait()
        return holder.get("name", "")

    # ---------------------------------------------------------------- akcje
    def start(self):
        if self.worker and self.worker.is_alive():
            return
        kinds = [k for k, v in (("zakupowe", self.k_buy), ("wystawione", self.k_sell)) if v.get()]
        if not kinds:
            self._write("! Zaznacz Zakupowe albo Wystawione.")
            return
        if not settings.is_configured(self.cfg):
            SettingsDialog(self, first_run=True)
            return
        y, m = self._ym()
        self.stop_flag = False
        self.go.set_enabled(False)
        self.send_btn.set_enabled(False)
        self.stop_btn.set_enabled(True)
        self.pb.configure(value=0)
        self._write("")
        self._write(f"── {MONTHS[m - 1]} {y} ──", "info")
        secrets = settings.secrets(self.cfg)
        cfg = dict(self.cfg)

        def run():
            try:
                collect(cfg, secrets, y, m, kinds,
                        log=lambda t: self.q.put(("log", t)),
                        progress=lambda d, t: self.q.put(("progress", (d, t))),
                        should_stop=lambda: self.stop_flag,
                        ask_name=self.ask_name_threadsafe,
                        ask_unknown=self.ask_unknown_threadsafe)
            except Exception as e:  # noqa: BLE001
                self.q.put(("log", f"✗ Nieoczekiwany błąd: {type(e).__name__}: {e}"))
            self.q.put(("done", None))

        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    def _finish(self):
        self.go.set_enabled(True)
        self.stop_btn.set_enabled(False)
        self.worker = None
        self.refresh_accountant()

    def stop(self):
        self.stop_flag = True
        self._write("! Zatrzymuję po bieżącej fakturze…")

    def open_month(self):
        y, m = self._ym()
        p = month_dir(self.cfg["root"], y, m)
        if not os.path.isdir(p):
            p = os.path.join(self.cfg["root"], f"Faktury {y}")
        if not os.path.isdir(p):
            self._write("! Ten folder jeszcze nie istnieje. Najpierw zbierz faktury.")
            return
        open_path(p)

    def send_dialog(self):
        if not self.cfg.get("gmail") or not settings.get_gmail_password(self.cfg) or not self.cfg.get("accountant"):
            self._write("! Uzupełnij Gmail, hasło aplikacji i adres księgowej (Ustawienia → Poczta).")
            SettingsDialog(self, tab=1)
            return
        y, m = self._ym()
        SendDialog(self, y, m, archive.accountant_files(self.cfg["root"], y, m))


class UnknownInvoiceDialog(tk.Toplevel):
    """Mail z PDF-em od nieznanego nadawcy: dodać jako fakturę?"""

    def __init__(self, app: App, info: dict, ev: threading.Event, holder: dict):
        super().__init__(app)
        self.ev, self.holder = ev, holder
        app._set_icon(self)
        self.title("Możliwa faktura – ALTERfaktury")
        self.configure(bg=BG, padx=20, pady=16)
        self.resizable(False, False)
        self.transient(app)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", lambda: self.done("skip"))
        tk.Label(self, text="MOŻLIWA FAKTURA W GMAILU", font=LABEL, fg=DIM, bg=BG).pack(anchor="w")
        tk.Label(self, text=info["sender"], font=("Segoe UI Semibold", 13), fg=FG, bg=BG).pack(anchor="w")
        tk.Label(self, text=f"{info['address']} · {info['date']}", font=SMALL, fg=MUTE, bg=BG).pack(anchor="w")
        tk.Label(self, text=info["subject"], font=FONT, fg=FG, bg=BG, wraplength=440, justify="left").pack(anchor="w", pady=(6, 0))
        tk.Label(self, text="Załącznik: " + ", ".join(info["files"]), font=SMALL, fg=MUTE, bg=BG,
                 wraplength=440, justify="left").pack(anchor="w")
        tk.Label(self, text="NAZWA FIRMY (TAK BĘDZIE NAZWANY PLIK)", font=LABEL, fg=DIM, bg=BG).pack(anchor="w", pady=(12, 2))
        self.var = tk.StringVar(value=info["suggestion"])
        e = dark_entry(self, self.var, width=36)
        e.pack(fill="x", ipady=5)
        self.yearly = tk.BooleanVar(value=False)
        Switch(self, "Płacę to co roku – przypomnij tydzień przed kolejną płatnością", self.yearly,
               bg=BG).pack(anchor="w", pady=(8, 0))
        btns = tk.Frame(self, bg=BG)
        btns.pack(fill="x", pady=(14, 0))
        NeonButton(btns, "Dodaj do faktur", lambda: self.done("add"), solid=True).pack(side="right")
        NeonButton(btns, "To nie faktura", lambda: self.done("ignore")).pack(side="right", padx=(0, 8))
        NeonButton(btns, "Jest w KSeF", lambda: self.done("ksef")).pack(side="right", padx=(0, 8))
        NeonButton(btns, "Zapytaj później", lambda: self.done("skip")).pack(side="left")
        tk.Label(self, text="„Jest w KSeF” – ta firma wystawia faktury w KSeF, więc nie pobieram ich z maila (już nigdy).",
                 font=SMALL, fg=DIM, bg=BG, wraplength=460, justify="left").pack(anchor="w", pady=(8, 0))
        self.focus_force()

    def done(self, action):
        if action == "add" and not self.var.get().strip():
            return
        self.holder.update(action=action, name=self.var.get().strip(), yearly=self.yearly.get())
        self.ev.set()
        self.destroy()


class NonKsefWindow(tk.Toplevel):
    """Faktury z Gmaila i skany w danym miesiącu: podgląd i usuwanie."""

    def __init__(self, app: App, year: int, month: int):
        super().__init__(app)
        self.app, self.year, self.month = app, year, month
        app._set_icon(self)
        self.title(f"Faktury spoza KSeF – {MONTHS[month - 1].lower()} {year}")
        self.configure(bg=BG, padx=20, pady=16)
        self.minsize(520, 200)
        self.transient(app)
        tk.Label(self, text=f"FAKTURY SPOZA KSeF · {MONTHS[month - 1].upper()} {year}", font=LABEL, fg=DIM,
                 bg=BG).pack(anchor="w")
        tk.Label(self, text="Te pliki idą do księgowej mailem. Faktur z KSeF tu nie ma, bo księgowa pobiera je sama.",
                 font=SMALL, fg=MUTE, bg=BG, wraplength=500, justify="left").pack(anchor="w", pady=(2, 8))
        self.list = tk.Frame(self, bg=BG)
        self.list.pack(fill="both", expand=True)
        NeonButton(self, "Zamknij", self.destroy).pack(anchor="e", pady=(12, 0))
        self.fill()

    def fill(self):
        for w in self.list.winfo_children():
            w.destroy()
        entries = archive.non_ksef_entries(self.app.cfg["root"], self.year, self.month)
        if not entries:
            tk.Label(self.list, text="Brak faktur spoza KSeF w tym miesiącu.", font=FONT, fg=DIM, bg=BG).pack(anchor="w")
        for e in entries:
            self._row(e)

    def _row(self, e):
        f = tk.Frame(self.list, bg=PANEL, padx=12, pady=8, highlightthickness=1, highlightbackground=BORDER)
        f.pack(fill="x", pady=(0, 6))
        top = tk.Frame(f, bg=PANEL)
        top.pack(fill="x")
        tk.Label(top, text=os.path.basename(e["path"]), font=FONT_B, fg=FG, bg=PANEL).pack(side="left")
        src = "Gmail" if e.get("source") == "gmail" else "skan"
        tk.Label(top, text=f"  {src} · {e.get('issue_date', '')}", font=SMALL, fg=MUTE, bg=PANEL).pack(side="left")
        if e.get("mail_subject"):
            tk.Label(f, text=e["mail_subject"], font=SMALL, fg=DIM, bg=PANEL, wraplength=460, justify="left").pack(anchor="w")
        b = tk.Frame(f, bg=PANEL)
        b.pack(fill="x", pady=(6, 0))
        NeonButton(b, "Podgląd", lambda: open_path(e["path"])).pack(side="left")
        NeonButton(b, "Usuń…", lambda: self._confirm(f, e)).pack(side="left", padx=(8, 0))

    def _confirm(self, f, e):
        for w in f.winfo_children():
            w.destroy()
        tk.Label(f, text=f"Usunąć {os.path.basename(e['path'])}?", font=FONT_B, fg=WARN, bg=PANEL).pack(anchor="w")
        tk.Label(f, text="Plik trafi do Kosza i zniknie z maila do księgowej. Ten mail nie zostanie pobrany ponownie.",
                 font=SMALL, fg=MUTE, bg=PANEL, wraplength=460, justify="left").pack(anchor="w")
        ksef = tk.BooleanVar(value=e.get("source") == "gmail")
        if e.get("source") == "gmail":
            Switch(f, "Ta firma wystawia faktury w KSeF – nie pobieraj jej faktur z maila", ksef,
                   bg=PANEL).pack(anchor="w", pady=(6, 0))
        b = tk.Frame(f, bg=PANEL)
        b.pack(fill="x", pady=(8, 0))

        def go():
            from email.utils import parseaddr
            if ksef.get():
                settings.add_ksef_sender(parseaddr(e["sender"])[1] if e.get("sender") else e["party"])
            name = archive.remove_entry(self.app.cfg["root"], self.year, e["key"])
            self.app._write(f"Usunięto {name} (Kosz)." + (" Nadawca oznaczony jako wystawiający w KSeF." if ksef.get() else ""), "info")
            self.app.refresh_accountant()
            self.fill()

        NeonButton(b, "Usuń", go, solid=True).pack(side="left")
        NeonButton(b, "Anuluj", self.fill).pack(side="left", padx=(8, 0))


class ReminderDialog(tk.Toplevel):
    """Tydzień przed roczną płatnością: opłacić czy zrezygnować."""

    def __init__(self, master, due: list[dict], standalone=False):
        super().__init__(master)
        self.standalone = standalone
        ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ikona.ico")
        if os.path.exists(ico) and sys.platform.startswith("win"):
            try:
                self.iconbitmap(ico)
            except tk.TclError:
                pass
        self.title("Przypomnienie – ALTERfaktury")
        self.configure(bg=BG, padx=20, pady=16)
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self.close)
        tk.Label(self, text="⏰ PŁATNOŚCI ROCZNE", font=LABEL, fg=WARN, bg=BG).pack(anchor="w")
        self.rows = tk.Frame(self, bg=BG)
        self.rows.pack(fill="x")
        for it in due:
            self._row(it)
        NeonButton(self, "Zamknij", self.close).pack(anchor="e", pady=(12, 0))
        self.focus_force()

    def _row(self, it):
        f = tk.Frame(self.rows, bg=PANEL, padx=12, pady=10, highlightthickness=1, highlightbackground=BORDER)
        f.pack(fill="x", pady=(8, 0))
        d = it["days_left"]
        when = ("dziś" if d == 0 else "jutro" if d == 1 else f"za {d} dni" if d > 1 else f"{-d} dni temu")
        tk.Label(f, text=it["name"], font=("Segoe UI Semibold", 12), fg=FG, bg=PANEL).pack(anchor="w")
        tk.Label(f, text=f"Kolejna płatność około {it['due']:%d.%m.%Y} ({when}). Ostatnio: {it['last']}.",
                 font=FONT, fg=MUTE, bg=PANEL).pack(anchor="w")
        tk.Label(f, text="Zdecyduj: opłacasz dalej czy rezygnujesz z subskrypcji?", font=SMALL, fg=DIM,
                 bg=PANEL).pack(anchor="w", pady=(2, 6))
        b = tk.Frame(f, bg=PANEL)
        b.pack(fill="x")

        def act(fn, msg):
            fn(it["name"])
            for w in f.winfo_children():
                w.destroy()
            tk.Label(f, text=f"{it['name']}: {msg}", font=FONT, fg=NEON, bg=PANEL).pack(anchor="w")

        NeonButton(b, "Opłacę / zostaje", lambda: act(reminders.mark_done, "ok, przypomnę za rok")).pack(side="left")
        NeonButton(b, "Rezygnuję", lambda: act(reminders.remove, "usunięto przypomnienie")).pack(side="left", padx=(8, 0))
        NeonButton(b, "Przypomnij jutro", lambda: act(lambda n: None, "przypomnę jutro")).pack(side="left", padx=(8, 0))

    def close(self):
        self.destroy()
        if self.standalone:
            self.master.destroy()


class UpdateDialog(tk.Toplevel):
    def __init__(self, app: App, info: dict):
        super().__init__(app)
        self.app, self.info = app, info
        app._set_icon(self)
        self.title("Aktualizacja – ALTERfaktury")
        self.configure(bg=BG, padx=20, pady=16)
        self.resizable(False, False)
        self.transient(app)
        tk.Label(self, text="NOWA WERSJA", font=LABEL, fg=NEON, bg=BG).pack(anchor="w")
        tk.Label(self, text=f"ALTERfaktury {info['version']}", font=("Segoe UI Black", 15), fg=FG, bg=BG).pack(anchor="w")
        tk.Label(self, text=f"Masz wersję {VERSION}.", font=SMALL, fg=MUTE, bg=BG).pack(anchor="w")
        if info.get("notes"):
            t = tk.Text(self, bg=PANEL2, fg=FG, font=FONT, bd=0, padx=10, pady=8, width=56, height=8, wrap="word",
                        highlightthickness=1, highlightbackground=BORDER)
            t.insert("1.0", info["notes"])
            t.configure(state="disabled")
            t.pack(fill="x", pady=(10, 0))
        self.status = tk.Label(self, text="Ustawienia, hasła i archiwum zostają bez zmian.", font=SMALL, fg=DIM, bg=BG)
        self.status.pack(anchor="w", pady=(8, 0))
        btns = tk.Frame(self, bg=BG)
        btns.pack(fill="x", pady=(12, 0))
        self.go = NeonButton(btns, "Zaktualizuj teraz", self.update_now, solid=True)
        self.go.pack(side="right")
        NeonButton(btns, "Później", self.destroy).pack(side="right", padx=(0, 8))

    def update_now(self):
        if self.app.worker and self.app.worker.is_alive():
            self.status.configure(text="Poczekaj, aż skończy się zbieranie faktur.", fg=WARN)
            return
        self.go.set_enabled(False)

        def run():
            try:
                updater.apply(self.info["url"], log=lambda t: self.after(0, lambda: self.status.configure(text=t, fg=MUTE)))
                self.after(500, updater.restart)
            except Exception as e:  # noqa: BLE001
                err = str(e)
                self.after(0, lambda: (self.status.configure(text=f"✗ Aktualizacja nie wyszła: {err}", fg=BAD),
                                       self.go.set_enabled(True)))

        threading.Thread(target=run, daemon=True).start()


class ScanNameDialog(tk.Toplevel):
    """Pyta o nazwę firmy dla nowego skanu."""

    def __init__(self, app: App, path, when, ev: threading.Event, holder: dict):
        super().__init__(app)
        self.ev, self.holder = ev, holder
        app._set_icon(self)
        self.title("Nowy skan – ALTERfaktury")
        self.configure(bg=BG, padx=20, pady=16)
        self.resizable(False, False)
        self.transient(app)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self.skip)
        tk.Label(self, text="NOWY SKAN", font=LABEL, fg=DIM, bg=BG).pack(anchor="w")
        tk.Label(self, text=os.path.basename(path), font=FONT_B, fg=FG, bg=BG).pack(anchor="w")
        tk.Label(self, text=f"zeskanowano {when:%d.%m.%Y, %H:%M}", font=SMALL, fg=MUTE, bg=BG).pack(anchor="w")
        self.focus_force()
        NeonButton(self, "Podgląd", lambda: open_path(path)).pack(anchor="w", pady=(8, 0))
        tk.Label(self, text="NAZWA FIRMY (TAK BĘDZIE NAZWANY PLIK)", font=LABEL, fg=DIM, bg=BG).pack(anchor="w", pady=(12, 2))
        self.var = tk.StringVar()
        e = dark_entry(self, self.var, width=36)
        e.pack(fill="x", ipady=5)
        e.focus_set()
        e.bind("<Return>", lambda ev_: self.ok())
        btns = tk.Frame(self, bg=BG)
        btns.pack(fill="x", pady=(14, 0))
        NeonButton(btns, "Zapisz", self.ok, solid=True).pack(side="right")
        NeonButton(btns, "Pomiń", self.skip).pack(side="right", padx=(0, 8))

    def ok(self):
        if not self.var.get().strip():
            return
        self.holder["name"] = self.var.get().strip()
        self.ev.set()
        self.destroy()

    def skip(self):
        self.holder["name"] = ""
        self.ev.set()
        self.destroy()


class SendDialog(tk.Toplevel):
    """Podgląd maila do księgowej. Nic nie wychodzi bez kliknięcia „Wyślij”."""

    def __init__(self, app: App, year: int, month: int, files: list[str]):
        super().__init__(app)
        self.app, self.year, self.month, self.files = app, year, month, files
        app._set_icon(self)
        self.title("Mail do księgowej – ALTERfaktury")
        self.configure(bg=BG, padx=20, pady=16)
        self.resizable(False, False)
        self.transient(app)
        self.grab_set()
        cfg = app.cfg
        subject, body = archive.accountant_mail_text(cfg, year, month, files)
        self.subject = subject

        grid = tk.Frame(self, bg=BG)
        grid.pack(fill="x")
        for r, (k, v) in enumerate((("Do", cfg["accountant"]), ("Od", cfg["gmail"]), ("Temat", subject))):
            tk.Label(grid, text=k, font=SMALL, fg=DIM, bg=BG).grid(row=r, column=0, sticky="w", padx=(0, 12), pady=2)
            tk.Label(grid, text=v, font=FONT, fg=FG, bg=BG).grid(row=r, column=1, sticky="w", pady=2)
        txt = tk.Text(self, bg=PANEL2, fg=FG, font=FONT, bd=0, padx=10, pady=8, width=60, height=10, wrap="word",
                      highlightthickness=1, highlightbackground=BORDER, insertbackground=NEON)
        txt.insert("1.0", body)
        txt.pack(fill="x", pady=(10, 6))
        self.txt = txt
        if files:
            size = sum(os.path.getsize(f) for f in files) / 1024 / 1024
            att = f"Załączniki ({size:.1f} MB): ".replace(".", ",") + ", ".join(os.path.basename(f) for f in files)
        else:
            att = "Bez załączników – sama informacja, że faktury są w KSeF."
        tk.Label(self, text=att, font=SMALL, fg=MUTE, bg=BG, wraplength=480, justify="left").pack(anchor="w")

        sent = archive.sent_info(cfg["root"], year, month)
        if sent:
            tk.Label(self, text=f"Uwaga: za ten miesiąc wysłano już maila ({sent['at'].replace('T', ', ')}).",
                     font=FONT, fg=WARN, bg=BG).pack(anchor="w", pady=(8, 0))
        self.status = tk.Label(self, text="", font=FONT, fg=MUTE, bg=BG, wraplength=460, justify="left")
        self.status.pack(anchor="w", pady=(8, 0))
        btns = tk.Frame(self, bg=BG)
        btns.pack(fill="x", pady=(12, 0))
        self.send_btn = NeonButton(btns, "Wyślij", self.send, solid=True)
        self.send_btn.pack(side="right")
        NeonButton(btns, "Nie teraz", self.destroy).pack(side="right", padx=(0, 8))

    def send(self):
        cfg = self.app.cfg
        body = self.txt.get("1.0", "end").rstrip() + "\n"
        msg = archive.build_accountant_mail(cfg, self.year, self.month, self.files, body=body)
        self.send_btn.set_enabled(False)
        self.status.configure(text="Wysyłam…", fg=MUTE)
        pwd = settings.get_gmail_password(cfg)

        def run():
            try:
                Gmail(cfg["gmail"], pwd).send(msg)
                archive.mark_sent(cfg["root"], self.year, self.month, cfg["accountant"], self.files)
                self.after(0, self._sent)
            except (MailError, OSError) as e:
                err = str(e)
                self.after(0, lambda: (self.status.configure(text=f"✗ {err}", fg=BAD), self.send_btn.set_enabled(True)))

        threading.Thread(target=run, daemon=True).start()

    def _sent(self):
        from datetime import datetime as _dt
        to = self.app.cfg["accountant"]
        att = f", załączniki: {len(self.files)}" if self.files else ", bez załączników"
        self.app._write(f"✓ Wysłano mail do księgowej ({to}{att}).")
        self.app.refresh_accountant()
        for w in self.winfo_children():
            w.destroy()
        tk.Label(self, text="✓ WYSŁANO", font=("Segoe UI Black", 16), fg=NEON, bg=BG).pack(anchor="w")
        tk.Label(self, text=f"Mail „{self.subject}” poszedł do {to} o {_dt.now():%H:%M}{att}.\n"
                            "Znajdziesz go w folderze Wysłane w Gmailu.", font=FONT, fg=FG, bg=BG,
                 justify="left", wraplength=460).pack(anchor="w", pady=(8, 12))
        NeonButton(self, "OK", self.destroy, solid=True).pack(anchor="e")


class SettingsDialog(tk.Toplevel):
    def __init__(self, app: App, first_run=False, tab=0):
        super().__init__(app)
        self.app = app
        app._set_icon(self)
        self.title("Ustawienia – ALTERfaktury")
        self.configure(bg=BG, padx=20, pady=16)
        self.resizable(False, False)
        self.transient(app)
        self.grab_set()
        cfg = app.cfg

        if first_run:
            tk.Label(self, text="Pierwsze uruchomienie. Podaj NIP, token KSeF i folder archiwum. Pocztę i skany "
                                "możesz ustawić później.", fg=NEON, bg=BG, font=FONT, wraplength=480,
                     justify="left").pack(anchor="w", pady=(0, 10))

        nb = ttk.Notebook(self, style="Dark.TNotebook")
        nb.pack(fill="both", expand=True)
        t1, t2, t3, t4, t5 = (tk.Frame(nb, bg=BG, padx=4, pady=8) for _ in range(5))
        nb.add(t1, text="KSeF i archiwum")
        nb.add(t2, text="Poczta i księgowa")
        nb.add(t3, text="Skany")
        nb.add(t4, text="Wystawianie")
        nb.add(t5, text="Przypomnienia")

        def label(parent, t):
            tk.Label(parent, text=t, fg=DIM, bg=BG, font=LABEL).pack(anchor="w", pady=(8, 2))

        def hint(parent, t):
            tk.Label(parent, text=t, fg=DIM, bg=BG, font=SMALL, wraplength=480, justify="left").pack(anchor="w")

        def folder_row(parent, var):
            rowf = tk.Frame(parent, bg=BG)
            rowf.pack(fill="x")
            dark_entry(rowf, var, width=40).pack(side="left", fill="x", expand=True, ipady=5)
            NeonButton(rowf, "Wybierz…", lambda: self.pick(var)).pack(side="left", padx=(6, 0))

        # --- KSeF
        label(t1, "NIP FIRMY")
        self.nip = tk.StringVar(value=cfg.get("nip", ""))
        dark_entry(t1, self.nip).pack(fill="x", ipady=5)
        label(t1, "TOKEN KSeF" + ("  ·  zapisany, zostaw puste, żeby nie zmieniać" if settings.get_token(cfg) else ""))
        self.token = tk.StringVar()
        dark_entry(t1, self.token, show="•").pack(fill="x", ipady=5)
        hint(t1, "Aplikacja Podatnika KSeF → Tokeny → tylko uprawnienie do przeglądania faktur.")
        label(t1, "FOLDER, W KTÓRYM POWSTAJĄ FOLDERY „FAKTURY [ROK]”")
        self.root_var = tk.StringVar(value=cfg.get("root", ""))
        folder_row(t1, self.root_var)
        label(t1, "ŚRODOWISKO KSeF")
        self.env = tk.StringVar(value=cfg.get("env", "prod"))
        envf = tk.Frame(t1, bg=BG)
        envf.pack(anchor="w")
        for text, val in (("Produkcja", "prod"), ("Test", "test")):
            tk.Radiobutton(envf, text=text, variable=self.env, value=val, bg=BG, fg=FG, selectcolor=PANEL2,
                           activebackground=BG, activeforeground=NEON, font=FONT, highlightthickness=0).pack(
                side="left", padx=(0, 12))
        NeonButton(t1, "Sprawdź KSeF", self.test_ksef).pack(anchor="w", pady=(12, 0))

        # --- Poczta
        label(t2, "TWÓJ ADRES GMAIL")
        self.gmail = tk.StringVar(value=cfg.get("gmail", ""))
        dark_entry(t2, self.gmail).pack(fill="x", ipady=5)
        label(t2, "HASŁO APLIKACJI GMAIL" + ("  ·  zapisane, zostaw puste" if settings.get_gmail_password(cfg) else ""))
        self.gpwd = tk.StringVar()
        dark_entry(t2, self.gpwd, show="•").pack(fill="x", ipady=5)
        hint(t2, "16 liter z myaccount.google.com/apppasswords (wymaga weryfikacji dwuetapowej). "
                 "To nie jest Twoje zwykłe hasło do Gmaila.")
        label(t2, "USŁUGI Z FAKTURAMI W MAILU  (nazwa pliku = wyszukiwanie w Gmailu)")
        self.services = tk.Text(t2, bg=PANEL2, fg=FG, font=MONO, height=3, width=48, bd=0, padx=6, pady=4,
                                highlightthickness=1, highlightbackground=BORDER, insertbackground=NEON)
        self.services.insert("1.0", cfg.get("services", ""))
        self.services.pack(fill="x")
        hint(t2, "Jedna usługa w linii, np. „Adobe = from:adobe”.")
        label(t2, "ADRES E-MAIL KSIĘGOWEJ")
        self.accountant = tk.StringVar(value=cfg.get("accountant", ""))
        dark_entry(t2, self.accountant).pack(fill="x", ipady=5)
        label(t2, "TREŚĆ MAILA DO KSIĘGOWEJ  ({miesiac}, {rok} wstawią się same)")
        self.mail_body = tk.Text(t2, bg=PANEL2, fg=FG, font=FONT, height=3, width=48, bd=0, padx=6, pady=4,
                                 highlightthickness=1, highlightbackground=BORDER, insertbackground=NEON)
        self.mail_body.insert("1.0", cfg.get("mail_body") or archive.DEFAULT_MAIL_BODY)
        self.mail_body.pack(fill="x")
        label(t2, "DOPISEK, GDY SĄ FAKTURY SPOZA KSeF  ({lista} = nazwy plików)")
        self.mail_extra = tk.StringVar(value=cfg.get("mail_extra") or archive.DEFAULT_MAIL_EXTRA)
        dark_entry(t2, self.mail_extra).pack(fill="x", ipady=5)
        NeonButton(t2, "Sprawdź Gmail", self.test_gmail).pack(anchor="w", pady=(12, 0))

        # --- Skany
        label(t3, "FOLDER SKANÓW (ZSYNCHRONIZOWANY Z TELEFONEM)")
        self.scans = tk.StringVar(value=cfg.get("scans", ""))
        folder_row(t3, self.scans)
        hint(t3, "Np. G:\\Mój dysk\\Faktury-skany. Skanujesz telefonem aplikacją Dysk Google do tego folderu. "
                 "Przy zbieraniu faktur program zabiera skany z wybranego miesiąca, pyta o nazwę firmy "
                 "i przenosi je do „Zakupowe”.")

        # --- Przypomnienia
        hint(t5, "Płatności roczne. Tydzień przed kolejną płatnością program pokaże okienko (sprawdza codziennie "
                 "o 10:00, a jeśli komputer był wyłączony – po włączeniu).")
        self.rem_list = tk.Frame(t5, bg=BG)
        self.rem_list.pack(fill="x", pady=(8, 0))
        self._fill_reminders()
        label(t5, "DODAJ RĘCZNIE (NP. SUBSKRYPCJĘ OPŁACONĄ PRZED UŻYWANIEM PROGRAMU)")
        addf = tk.Frame(t5, bg=BG)
        addf.pack(fill="x")
        self.rem_name = tk.StringVar()
        self.rem_date = tk.StringVar(value=date.today().isoformat())
        tk.Label(addf, text="Nazwa", font=SMALL, fg=MUTE, bg=BG).pack(side="left")
        dark_entry(addf, self.rem_name, width=18).pack(side="left", padx=(4, 10), ipady=4)
        tk.Label(addf, text="ostatnio opłacone", font=SMALL, fg=MUTE, bg=BG).pack(side="left")
        dark_entry(addf, self.rem_date, width=11).pack(side="left", padx=(4, 10), ipady=4)
        NeonButton(addf, "Dodaj", self._add_reminder).pack(side="left")

        # --- Wystawianie
        label(t4, "GDZIE WYSTAWIAĆ")
        self.issue_env = tk.StringVar(value=cfg.get("issue_env", "test"))
        ief = tk.Frame(t4, bg=BG)
        ief.pack(anchor="w")
        for text, val in (("Test (bez skutków prawnych)", "test"), ("Produkcja (prawdziwe faktury)", "prod")):
            tk.Radiobutton(ief, text=text, variable=self.issue_env, value=val, bg=BG, fg=FG, selectcolor=PANEL2,
                           activebackground=BG, activeforeground=NEON, font=FONT, highlightthickness=0,
                           command=self._issue_env_changed).pack(side="left", padx=(0, 12))
        self.itoken_lbl = tk.Label(t4, text="", fg=DIM, bg=BG, font=LABEL)
        self.itoken_lbl.pack(anchor="w", pady=(8, 2))
        self.itoken = tk.StringVar()
        dark_entry(t4, self.itoken, show="•").pack(fill="x", ipady=5)
        hint(t4, "Osobny token z uprawnieniem do wystawiania faktur. Do testu: token z testowej Aplikacji "
                 "Podatnika (ap-test.ksef.mf.gov.pl). Do produkcji: token z prawdziwej Aplikacji Podatnika. "
                 "Token do archiwum zostaje bez zmian, tylko do odczytu.")
        self._issue_env_changed()

        nb.select(tab)
        self.msg = tk.Label(self, text="", fg=MUTE, bg=BG, font=FONT, wraplength=480, justify="left")
        self.msg.pack(anchor="w", pady=(12, 0))
        btns = tk.Frame(self, bg=BG)
        btns.pack(fill="x", pady=(12, 0))
        NeonButton(btns, "Zapisz", self.save_close, solid=True).pack(side="right")
        NeonButton(btns, "Anuluj", self.destroy).pack(side="right", padx=(0, 8))

    def _fill_reminders(self):
        for w in self.rem_list.winfo_children():
            w.destroy()
        its = reminders.items()
        if not its:
            tk.Label(self.rem_list, text="Brak. Dodasz je zaznaczając „Płacę to co roku” przy znalezionej fakturze "
                                         "albo ręcznie poniżej.", font=FONT, fg=DIM, bg=BG, wraplength=480,
                     justify="left").pack(anchor="w")
        for it in its:
            r = tk.Frame(self.rem_list, bg=PANEL, padx=10, pady=6)
            r.pack(fill="x", pady=(0, 4))
            tk.Label(r, text=it["name"], font=FONT_B, fg=FG, bg=PANEL).pack(side="left")
            tk.Label(r, text=f"  następna ok. {it['due']:%d.%m.%Y}", font=FONT, fg=MUTE, bg=PANEL).pack(side="left")
            x = tk.Label(r, text="usuń", font=SMALL, fg=DIM, bg=PANEL, cursor="hand2")
            x.pack(side="right")
            x.bind("<Button-1>", lambda e, n=it["name"]: (reminders.remove(n), self._fill_reminders()))

    def _add_reminder(self):
        name = self.rem_name.get().strip()
        try:
            d = date.fromisoformat(self.rem_date.get().strip())
        except ValueError:
            self.msg.configure(text="Data w formacie RRRR-MM-DD, np. 2026-03-14.", fg=BAD)
            return
        if not name:
            self.msg.configure(text="Wpisz nazwę, np. Epidemic Sound.", fg=BAD)
            return
        reminders.add_yearly(name, d)
        self.rem_name.set("")
        self.msg.configure(text=f"✓ Dodano przypomnienie: {name}.", fg=NEON)
        self._fill_reminders()

    def _issue_env_changed(self):
        tmp = dict(self.app.cfg, issue_env=self.issue_env.get(), nip="".join(c for c in self.nip.get() if c.isdigit()))
        saved = "  ·  zapisany, zostaw puste" if settings.get_issue_token(tmp) else ""
        env = "TESTOWY" if self.issue_env.get() == "test" else "PRODUKCYJNY"
        self.itoken_lbl.configure(text=f"TOKEN {env} DO WYSTAWIANIA{saved}")

    def pick(self, var):
        p = filedialog.askdirectory(parent=self, initialdir=var.get() or os.path.expanduser("~"))
        if p:
            var.set(os.path.normpath(p))

    def _apply(self) -> bool:
        nip = "".join(c for c in self.nip.get() if c.isdigit())
        if len(nip) != 10:
            self.msg.configure(text="NIP musi mieć 10 cyfr.", fg=BAD)
            return False
        if not self.root_var.get().strip():
            self.msg.configure(text="Wybierz folder archiwum.", fg=BAD)
            return False
        cfg = self.app.cfg
        cfg.update(nip=nip, root=self.root_var.get().strip(), env=self.env.get(), gmail=self.gmail.get().strip(),
                   accountant=self.accountant.get().strip(), scans=self.scans.get().strip(),
                   services=self.services.get("1.0", "end").strip(),
                   mail_body=self.mail_body.get("1.0", "end").strip(), mail_extra=self.mail_extra.get().strip())
        if self.token.get().strip():
            if not settings.set_token(cfg, self.token.get()):
                self.msg.configure(text="Nie udało się zapisać tokenu w Menedżerze poświadczeń.", fg=BAD)
                return False
            self.token.set("")
        if self.gpwd.get().strip():
            if not cfg["gmail"]:
                self.msg.configure(text="Najpierw wpisz adres Gmail.", fg=BAD)
                return False
            settings.set_gmail_password(cfg, self.gpwd.get())
            self.gpwd.set("")
        cfg["issue_env"] = self.issue_env.get()
        if self.itoken.get().strip():
            settings.set_issue_token(cfg, self.itoken.get())
            self.itoken.set("")
        if not settings.get_token(cfg):
            self.msg.configure(text="Wklej token KSeF.", fg=BAD)
            return False
        settings.save(cfg)
        return True

    def save_close(self):
        if self._apply():
            self.app._write("Ustawienia zapisane.", "info")
            self.app.refresh_accountant()
            self.destroy()

    def _bg_test(self, fn, ok_text):
        self.msg.configure(text="Sprawdzam…", fg=MUTE)

        def run():
            try:
                fn()
                self.after(0, lambda: self.msg.configure(text=ok_text, fg=NEON))
            except Exception as e:  # noqa: BLE001
                err = str(e)
                self.after(0, lambda: self.msg.configure(text=f"✗ {err}", fg=BAD))

        threading.Thread(target=run, daemon=True).start()

    def test_ksef(self):
        if self._apply():
            cfg = self.app.cfg
            tok = settings.get_token(cfg)
            self._bg_test(lambda: KsefClient(cfg["nip"], tok, cfg["env"], log=lambda t: None).login(),
                          "✓ KSeF działa. Token jest poprawny.")

    def test_gmail(self):
        if not self._apply():
            return
        cfg = self.app.cfg
        pwd = settings.get_gmail_password(cfg)
        if not cfg.get("gmail") or not pwd:
            self.msg.configure(text="Wpisz adres Gmail i hasło aplikacji.", fg=BAD)
            return
        services = parse_services(cfg.get("services", ""))

        def check():
            g = Gmail(cfg["gmail"], pwd)
            g.connect()
            g.close()
            g.check_smtp()
        names = ", ".join(n for n, _ in services) or "brak usług"
        self._bg_test(check, f"✓ Gmail działa (odczyt i wysyłka). Usługi: {names}.")


class IssueWindow(tk.Toplevel):
    """Wystawianie faktur stałym klientom: wpisujesz kwotę, resztę program bierze z poprzedniej faktury."""

    def __init__(self, app: App):
        super().__init__(app)
        import issue as issue_mod
        self.im = issue_mod
        self.app = app
        app._set_icon(self)
        self.title("Wystaw faktury – ALTERfaktury")
        self.configure(bg=BG)
        self.geometry("760x720")
        self.minsize(640, 520)
        self.transient(app)
        cfg = app.cfg
        self.env = cfg.get("issue_env", "test")
        self.known_numbers: list[str] = []
        self.numbers_checked = False
        self.busy = False

        banner_bg = "#2a2410" if self.env == "test" else "#0f2a17"
        banner = tk.Frame(self, bg=banner_bg, padx=18, pady=8)
        banner.pack(fill="x")
        tk.Label(banner, text=("TRYB TESTOWY · faktury trafią do testowego KSeF, bez skutków prawnych"
                               if self.env == "test" else "PRODUKCJA · faktury będą prawdziwe i trafią do klientów przez KSeF"),
                 font=FONT_B, fg=WARN if self.env == "test" else NEON, bg=banner_bg).pack(side="left")
        ch = tk.Label(banner, text="zmień", font=SMALL, fg=MUTE, bg=banner_bg, cursor="hand2")
        ch.pack(side="right")
        ch.bind("<Button-1>", lambda e: (self.destroy(), SettingsDialog(app, tab=3)))

        body = tk.Frame(self, bg=BG, padx=18, pady=14)
        body.pack(fill="both", expand=True)

        drow = tk.Frame(body, bg=BG)
        drow.pack(fill="x")
        today = date.today().isoformat()
        self.issue_date = tk.StringVar(value=today)
        self.service_date = tk.StringVar(value=today)
        for lbl, var in (("DATA WYSTAWIENIA", self.issue_date), ("DATA WYKONANIA USŁUGI", self.service_date)):
            f = tk.Frame(drow, bg=BG)
            f.pack(side="left", padx=(0, 16))
            tk.Label(f, text=lbl, font=LABEL, fg=DIM, bg=BG).pack(anchor="w")
            e = dark_entry(f, var, width=12)
            e.pack(anchor="w", ipady=4)
            var.trace_add("write", lambda *a: self._update_numbers())
        nf = tk.Frame(drow, bg=BG)
        nf.pack(side="right")
        tk.Label(nf, text="NUMERACJA", font=LABEL, fg=DIM, bg=BG).pack(anchor="e")
        self.num_lbl = tk.Label(nf, text="sprawdzam ostatni numer w KSeF…", font=FONT, fg=MUTE, bg=BG)
        self.num_lbl.pack(anchor="e")
        self.due_lbl = tk.Label(body, text="", font=SMALL, fg=DIM, bg=BG)
        self.due_lbl.pack(anchor="w", pady=(4, 10))

        # lista klientów (przewijana)
        wrap = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        wrap.pack(fill="both", expand=True)
        canvas = tk.Canvas(wrap, bg=PANEL, highlightthickness=0, bd=0)
        sb = tk.Scrollbar(wrap, command=canvas.yview, bg=PANEL, troughcolor=PANEL, bd=0, width=10)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        self.rows_frame = tk.Frame(canvas, bg=PANEL)
        win = canvas.create_window((0, 0), window=self.rows_frame, anchor="nw")
        self.rows_frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=e.width))
        wheel = lambda e: canvas.yview_scroll(int(-e.delta / 120), "units")
        canvas.bind("<Enter>", lambda e: canvas.bind_all("<MouseWheel>", wheel))
        canvas.bind("<Leave>", lambda e: canvas.unbind_all("<MouseWheel>"))

        self.clients = self.im.find_templates(cfg["root"])
        self.rows = []
        if not self.clients:
            tk.Label(self.rows_frame, text="Nie znalazłem jeszcze żadnych Twoich wystawionych faktur w archiwum.\n\n"
                                           "Zbierz faktury za ostatnie miesiące (z zaznaczonym „Wystawione”), "
                                           "a klienci pojawią się tutaj.\nNowego klienta pierwszy raz wystaw w "
                                           "Aplikacji Podatnika, potem program go zapamięta.",
                     font=FONT, fg=MUTE, bg=PANEL, justify="left", padx=14, pady=14).pack(anchor="w")
        for c in self.clients:
            self._client_row(c)

        self.log = tk.Text(body, bg=LOGBG, fg=MUTE, font=MONO, bd=0, padx=10, pady=6, height=5, wrap="word",
                           highlightthickness=1, highlightbackground=LINE, state="disabled")
        self.log.pack(fill="x", pady=(10, 0))
        for tag, color in (("ok", NEON), ("err", BAD), ("warn", WARN)):
            self.log.tag_configure(tag, foreground=color)

        btns = tk.Frame(body, bg=BG)
        btns.pack(fill="x", pady=(10, 0))
        self.issue_btn = NeonButton(btns, "Wystaw w KSeF…", self.confirm, solid=True)
        self.issue_btn.pack(side="right")
        self.prev_btn = NeonButton(btns, "Podgląd PDF", self.preview)
        self.prev_btn.pack(side="right", padx=(0, 8))
        self.sum_lbl = tk.Label(btns, text="", font=FONT, fg=MUTE, bg=BG)
        self.sum_lbl.pack(side="left")

        self._check_numbers()

    def _client_row(self, c):
        f = tk.Frame(self.rows_frame, bg=PANEL, padx=12, pady=10)
        f.pack(fill="x")
        tk.Frame(self.rows_frame, bg=LINE, height=1).pack(fill="x")
        left = tk.Frame(f, bg=PANEL)
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text=c.name, font=FONT_B, fg=FG, bg=PANEL, anchor="w").pack(anchor="w")
        last_amt = archive_money(c.amount)
        tk.Label(left, text=f"NIP {c.nip} · ostatnio {c.last_number} z {c.last_date}, {last_amt} ",
                 font=SMALL, fg=DIM, bg=PANEL, anchor="w").pack(anchor="w")
        desc = tk.StringVar(value=c.description)
        tk.Entry(left, textvariable=desc, bg=PANEL, fg=MUTE, insertbackground=NEON, relief="flat", font=SMALL,
                 highlightthickness=1, highlightbackground=PANEL2, highlightcolor=NEON).pack(fill="x", pady=(4, 0), ipady=3)
        for w in c.warnings:
            tk.Label(left, text="! " + w, font=SMALL, fg=WARN, bg=PANEL, anchor="w").pack(anchor="w")
        right = tk.Frame(f, bg=PANEL)
        right.pack(side="right", padx=(12, 0))
        tk.Label(right, text="KWOTA ZŁ", font=LABEL, fg=DIM, bg=PANEL).pack(anchor="e")
        amt = tk.StringVar()
        e = tk.Entry(right, textvariable=amt, bg=PANEL2, fg=NEON, insertbackground=NEON, relief="flat",
                     font=("Consolas", 13), width=10, justify="right", highlightthickness=1,
                     highlightbackground=BORDER, highlightcolor=NEON)
        e.pack(ipady=4)
        num = tk.Label(right, text="", font=SMALL, fg=DIM, bg=PANEL)
        num.pack(anchor="e")
        amt.trace_add("write", lambda *a: self._update_numbers())
        self.rows.append({"client": c, "amount": amt, "desc": desc, "num": num})

    # ---------------- numeracja
    def _check_numbers(self):
        cfg = self.app.cfg
        root = cfg["root"]
        token = settings.get_token(cfg)

        def run():
            try:
                year = self._dates()[0].year
            except ValueError:
                year = date.today().year
            try:
                client = KsefClient(cfg["nip"], token, cfg.get("env", "prod"), log=lambda t: None) if token else None
                if client:
                    client.login()
                nums = self.im.issued_numbers(root, year, client)
                self.after(0, lambda: self._numbers_ready(nums, True))
            except Exception as e:  # noqa: BLE001
                nums = self.im.issued_numbers(root, year, None)
                err = str(e)
                self.after(0, lambda: (self._numbers_ready(nums, False),
                                       self._log(f"! Nie sprawdziłem numeracji w KSeF ({err}). Numery z archiwum – sprawdź je.")))

        threading.Thread(target=run, daemon=True).start()

    def _numbers_ready(self, nums, from_ksef):
        self.known_numbers = list(nums) + [c.last_number for c in self.clients]
        self.numbers_checked = True
        self.from_ksef = from_ksef
        self._update_numbers()

    def _dates(self):
        return date.fromisoformat(self.issue_date.get().strip()), date.fromisoformat(self.service_date.get().strip())

    def _pattern(self):
        latest = max(self.clients, key=lambda c: (c.last_date, self.im._num_value(c.last_number)))
        return latest.last_number

    def _selected(self):
        return [r for r in self.rows if r["amount"].get().strip()]

    def _update_numbers(self):
        if not self.clients:
            return
        sel = self._selected()
        try:
            issue_d, _ = self._dates()
        except ValueError:
            self.num_lbl.configure(text="popraw datę (RRRR-MM-DD)", fg=BAD)
            return
        if not self.numbers_checked:
            return
        try:
            nums = self.im.next_numbers(self._pattern(), issue_d.year, self.known_numbers, max(len(sel), 1))
        except ValueError as e:
            self.num_lbl.configure(text=str(e), fg=BAD)
            return
        due = self.im.payment_due(issue_d)
        self.due_lbl.configure(text=f"Format daty: RRRR-MM-DD. Termin płatności: {due:%d.%m.%Y} ({['pon.', 'wt.', 'śr.', 'czw.', 'pt.', 'sob.', 'niedz.'][due.weekday()]}), "
                                    f"czyli najwyżej {self.im.PAY_DAYS} dni, bez weekendów i świąt.")
        src = "wg KSeF" if getattr(self, "from_ksef", False) else "wg archiwum"
        self.num_lbl.configure(text=f"następny numer: {nums[0]}  ({src})", fg=FG)
        for r in self.rows:
            r["num"].configure(text="")
        total = 0
        for r, n in zip(sel, nums):
            r["num"].configure(text=n, fg=NEON)
            try:
                total += float(r["amount"].get().replace(",", ".").replace(" ", ""))
            except ValueError:
                pass
        self.sum_lbl.configure(text=f"{len(sel)} faktur(y) · razem {archive_money(total)}" if sel else "")

    def _drafts(self):
        sel = self._selected()
        if not sel:
            raise ValueError("Wpisz kwotę przy co najmniej jednym kliencie.")
        if not self.numbers_checked:
            raise ValueError("Poczekaj chwilę, sprawdzam numerację w KSeF.")
        issue_d, service_d = self._dates()
        nums = self.im.next_numbers(self._pattern(), issue_d.year, self.known_numbers, len(sel))
        items = [(r["client"], r["amount"].get(), r["desc"].get()) for r in sel]
        return self.im.make_drafts(items, nums, issue_d, service_d)

    def _log(self, text):
        tag = "ok" if text.startswith("✓") else "err" if text.startswith("✗") else "warn" if text.startswith("!") else ()
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n", tag)
        self.log.see("end")
        self.log.configure(state="disabled")

    # ---------------- akcje
    def preview(self):
        try:
            drafts = self._drafts()
        except ValueError as e:
            self._log(f"! {e}")
            return
        import tempfile
        folder = os.path.join(tempfile.gettempdir(), "ALTERfaktury-podglad")
        for f in os.listdir(folder) if os.path.isdir(folder) else []:
            try:
                os.remove(os.path.join(folder, f))
            except OSError:
                pass
        for p in self.im.preview_pdfs(drafts, folder):
            open_path(p)
        self._log(f"Otworzyłem podgląd: {len(drafts)} PDF. Nic jeszcze nie trafiło do KSeF.")

    def confirm(self):
        if self.busy:
            return
        try:
            drafts = self._drafts()
        except ValueError as e:
            self._log(f"! {e}")
            return
        cfg = self.app.cfg
        if not settings.get_issue_token(cfg):
            self._log("! Brak tokenu do wystawiania (Ustawienia → Wystawianie).")
            SettingsDialog(self.app, tab=3)
            return
        ConfirmIssueDialog(self, drafts)

    def do_issue(self, drafts):
        self.busy = True
        self.issue_btn.set_enabled(False)
        self.prev_btn.set_enabled(False)
        cfg = dict(self.app.cfg)
        token = settings.get_issue_token(cfg)
        q: queue.Queue = queue.Queue()

        def run():
            try:
                res = self.im.issue(cfg, token, self.env, drafts, log=lambda t: q.put(("log", t)))
                q.put(("done", res))
            except Exception as e:  # noqa: BLE001
                q.put(("log", f"✗ {type(e).__name__}: {e}"))
                q.put(("done", []))

        def poll():
            try:
                while True:
                    kind, payload = q.get_nowait()
                    if kind == "log":
                        self._log(payload)
                    else:
                        self._issued(payload)
                        return
            except queue.Empty:
                pass
            self.after(150, poll)

        threading.Thread(target=run, daemon=True).start()
        poll()

    def _issued(self, results):
        self.busy = False
        self.issue_btn.set_enabled(True)
        self.prev_btn.set_enabled(True)
        ok = [r for r in results if r["ok"]]
        for r in ok:
            self.known_numbers.append(r["draft"].number)
            for row in self.rows:
                if row["client"] is r["draft"].client:
                    row["amount"].set("")
        self._update_numbers()
        if ok:
            self._log(f"✓ Gotowe: {len(ok)} faktur(y) w KSeF." + (" (TEST)" if self.env == "test" else ""))
            folder = os.path.dirname(ok[0]["pdf"])
            NeonButton(self.log.master, "Otwórz folder z fakturami", lambda: open_path(folder)).pack(anchor="w", pady=(6, 0))
            self.app.refresh_accountant()


class ConfirmIssueDialog(tk.Toplevel):
    def __init__(self, win: IssueWindow, drafts):
        super().__init__(win)
        self.win, self.drafts = win, drafts
        win.app._set_icon(self)
        self.title("Potwierdź wystawienie")
        self.configure(bg=BG, padx=20, pady=16)
        self.resizable(False, False)
        self.transient(win)
        self.grab_set()
        test = win.env == "test"
        tk.Label(self, text="TESTOWY KSeF" if test else "PRAWDZIWE FAKTURY W KSeF", font=LABEL,
                 fg=WARN if test else NEON, bg=BG).pack(anchor="w")
        grid = tk.Frame(self, bg=BG)
        grid.pack(fill="x", pady=(8, 0))
        for col, h in enumerate(("Numer", "Klient", "Kwota", "Wystawiona", "Usługa", "Termin")):
            tk.Label(grid, text=h, font=SMALL, fg=DIM, bg=BG).grid(row=0, column=col, sticky="w", padx=(0, 14))
        for r, d in enumerate(drafts, 1):
            vals = (d.number, d.client.name, archive_money(d.amount), d.issue_date.isoformat(),
                    d.service_date.isoformat(), d.pay_date.isoformat())
            for col, v in enumerate(vals):
                tk.Label(grid, text=v, font=FONT_B if col in (0, 2) else FONT, fg=NEON if col == 2 else FG,
                         bg=BG).grid(row=r, column=col, sticky="w", padx=(0, 14), pady=2)
        msg = ("To test: faktury trafią do testowego KSeF i nie mają skutków prawnych."
               if test else "Faktur wysłanych do KSeF nie da się usunąć. Błąd poprawia się fakturą korygującą. "
                            "Klienci zobaczą je w KSeF od razu.")
        tk.Label(self, text=msg, font=FONT, fg=WARN, bg=BG, wraplength=520, justify="left").pack(anchor="w", pady=(12, 0))
        btns = tk.Frame(self, bg=BG)
        btns.pack(fill="x", pady=(14, 0))
        NeonButton(btns, f"Wystaw {len(drafts)}", self.go, solid=True).pack(side="right")
        NeonButton(btns, "Anuluj", self.destroy).pack(side="right", padx=(0, 8))

    def go(self):
        self.destroy()
        self.win.do_issue(self.drafts)


def archive_money(v) -> str:
    from fa_pdf import money
    return money(v, "zł") if v not in (None, "") else "—"


def main():
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ALTER.faktury")
        except Exception:
            pass
    if "--przypomnienia" in sys.argv:
        due = reminders.due()
        if not due or reminders.shown_today():
            return
        reminders.set_shown()
        root = tk.Tk()
        root.withdraw()
        ReminderDialog(root, due, standalone=True)
        root.mainloop()
        return
    App().mainloop()


if __name__ == "__main__":
    main()
