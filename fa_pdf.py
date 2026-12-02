"""Odczyt faktury FA(3) z XML i czytelny PDF.

PDF to wizualizacja. Dokumentem prawnym pozostaje plik XML z KSeF, który program zapisuje obok.
"""
from __future__ import annotations

import os
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as ET

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

# ---------------------------------------------------------------- XML

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _strip_ns(root: ET.Element) -> ET.Element:
    for el in root.iter():
        el.tag = _local(el.tag)
    return root


def _t(el, path, default=""):
    if el is None:
        return default
    f = el.find(path)
    return (f.text or "").strip() if f is not None and f.text else default


def _party(el) -> dict:
    if el is None:
        return {}
    di = el.find("DaneIdentyfikacyjne")
    adr = el.find("Adres")
    nip = _t(di, "NIP")
    other = ""
    if not nip and di is not None:
        if _t(di, "NrVatUE"):
            other = f"VAT UE: {_t(di, 'KodUE')}{_t(di, 'NrVatUE')}"
        elif _t(di, "NrID"):
            other = f"ID: {_t(di, 'NrID')}"
    return {
        "nip": nip,
        "other_id": other,
        "name": _t(di, "Nazwa"),
        "addr1": _t(adr, "AdresL1"),
        "addr2": _t(adr, "AdresL2"),
        "country": _t(adr, "KodKraju"),
        "email": _t(el, "DaneKontaktowe/Email"),
        "phone": _t(el, "DaneKontaktowe/Telefon"),
    }


VAT_FIELDS = [
    ("P_13_1", "P_14_1", "23%"), ("P_13_2", "P_14_2", "8%"), ("P_13_3", "P_14_3", "5%"),
    ("P_13_4", "P_14_4", "4% (taxi)"), ("P_13_5", "P_14_5", "OSS"),
    ("P_13_6_1", None, "0%"), ("P_13_6_2", None, "0% WDT"), ("P_13_6_3", None, "0% eksport"),
    ("P_13_7", None, "zw."), ("P_13_8", None, "np."), ("P_13_9", None, "np. art. 100"),
    ("P_13_10", None, "odwr. obciążenie"), ("P_13_11", None, "marża"),
]
PAY_FORMS = {"1": "gotówka", "2": "karta", "3": "bon", "4": "czek", "5": "kredyt", "6": "przelew", "7": "płatność mobilna"}
KINDS = {"VAT": "Faktura VAT", "KOR": "Faktura korygująca", "ZAL": "Faktura zaliczkowa", "ROZ": "Faktura rozliczeniowa",
         "UPR": "Faktura uproszczona", "KOR_ZAL": "Korekta faktury zaliczkowej", "KOR_ROZ": "Korekta faktury rozliczeniowej"}


def parse_fa(xml_bytes: bytes) -> dict:
    root = _strip_ns(ET.fromstring(xml_bytes))
    fa = root.find("Fa")
    items = []
    for w in (fa.findall("FaWiersz") if fa is not None else []):
        items.append({
            "lp": _t(w, "NrWierszaFa"), "name": _t(w, "P_7"), "unit": _t(w, "P_8A"), "qty": _t(w, "P_8B"),
            "price_net": _t(w, "P_9A"), "price_gross": _t(w, "P_9B"), "net": _t(w, "P_11"),
            "gross": _t(w, "P_11A"), "rate": _t(w, "P_12"),
        })
    vat = []
    for net_f, vat_f, label in VAT_FIELDS:
        net = _t(fa, net_f)
        if net:
            vat.append({"label": label, "net": net, "vat": _t(fa, vat_f) if vat_f else ""})
    pay = fa.find("Platnosc") if fa is not None else None
    terms = [_t(t, "Termin") for t in (pay.findall("TerminPlatnosci") if pay is not None else []) if _t(t, "Termin")]
    accounts = [_t(a, "NrRB") for a in (pay.findall("RachunekBankowy") if pay is not None else []) if _t(a, "NrRB")]
    notes = []
    for d in (fa.findall("DodatkowyOpis") if fa is not None else []):
        if _t(d, "Klucz") or _t(d, "Wartosc"):
            notes.append(f"{_t(d, 'Klucz')}: {_t(d, 'Wartosc')}".strip(": "))
    footer = [(_t(i, "StopkaFaktury")) for i in root.findall("Stopka/Informacje") if _t(i, "StopkaFaktury")]
    corrected = [_t(k, "NrFaKorygowanej") for k in (fa.findall("DaneFaKorygowanej") if fa is not None else []) if _t(k, "NrFaKorygowanej")]
    kind = _t(fa, "RodzajFaktury", "VAT")
    return {
        "kind": kind, "kind_label": KINDS.get(kind, "Faktura"),
        "number": _t(fa, "P_2"), "issue_date": _t(fa, "P_1"), "place": _t(fa, "P_1M"),
        "sale_date": _t(fa, "P_6"), "currency": _t(fa, "KodWaluty", "PLN"), "total": _t(fa, "P_15"),
        "seller": _party(root.find("Podmiot1")), "buyer": _party(root.find("Podmiot2")),
        "items": items, "vat": vat,
        "pay_form": PAY_FORMS.get(_t(pay, "FormaPlatnosci"), ""), "pay_terms": terms, "accounts": accounts,
        "paid": _t(pay, "Zaplacono") == "1", "paid_date": _t(pay, "DataZaplaty"),
        "mpp": _t(fa, "Adnotacje/P_18A") == "1", "reverse": _t(fa, "Adnotacje/P_18") == "1",
        "cash": _t(fa, "Adnotacje/P_16") == "1",
        "exemption": _t(fa, "Adnotacje/Zwolnienie/P_19A") or _t(fa, "Adnotacje/Zwolnienie/P_19B")
                     or _t(fa, "Adnotacje/Zwolnienie/P_19C"),
        "correction_reason": _t(fa, "PrzyczynaKorekty"), "corrected": corrected,
        "notes": notes, "footer": footer,
    }

# ---------------------------------------------------------------- PDF

_FONT = None


def _font():
    global _FONT
    if _FONT:
        return _FONT
    windir = os.environ.get("WINDIR", r"C:\Windows")
    candidates = [
        (os.path.join(windir, "Fonts", "arial.ttf"), os.path.join(windir, "Fonts", "arialbd.ttf")),
        (os.path.join(windir, "Fonts", "segoeui.ttf"), os.path.join(windir, "Fonts", "segoeuib.ttf")),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    ]
    for reg, bold in candidates:
        if os.path.exists(reg) and os.path.exists(bold):
            pdfmetrics.registerFont(TTFont("AF", reg))
            pdfmetrics.registerFont(TTFont("AF-B", bold))
            _FONT = ("AF", "AF-B")
            return _FONT
    _FONT = ("Helvetica", "Helvetica-Bold")  # bez polskich znaków, ostateczność
    return _FONT


def money(v, cur="") -> str:
    if v in (None, ""):
        return ""
    try:
        d = Decimal(str(v).replace(",", ".")).quantize(Decimal("0.01"))
    except InvalidOperation:
        return str(v)
    sign = "-" if d < 0 else ""
    whole, frac = f"{abs(d):.2f}".split(".")
    groups = []
    while whole:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    return f"{sign}{' '.join(groups)},{frac}" + (f" {cur}" if cur else "")


def _qty(v) -> str:
    if not v:
        return ""
    try:
        d = Decimal(v.replace(",", "."))
        s = f"{d.normalize():f}"
        return s.replace(".", ",")
    except InvalidOperation:
        return v


def _rate(v) -> str:
    if not v:
        return ""
    return f"{v}%" if v.replace(".", "").isdigit() else v


def render_pdf(fa: dict, path: str, ksef_number: str = "", direction: str = ""):
    reg, bold = _font()
    ink = colors.HexColor("#111511")
    mute = colors.HexColor("#5d6b5e")
    line = colors.HexColor("#cfd8cf")
    accent = colors.HexColor("#16a34a")
    tint = colors.HexColor("#eef7ef")

    S = lambda name, **kw: ParagraphStyle(name, fontName=kw.pop("font", reg), fontSize=kw.pop("size", 9),
                                          leading=kw.pop("leading", None) or kw.get("fontSize", 9) * 1.3 + 2,
                                          textColor=kw.pop("color", ink), **kw)
    st_label = S("l", size=7.5, color=mute, leading=10)
    st_txt = S("t", size=9, leading=12)
    st_b = S("b", size=9, font=bold, leading=12)
    st_big = S("big", size=18, font=bold, leading=22)
    st_num = S("n", size=9, leading=12, alignment=TA_RIGHT)
    st_small = S("s", size=7.5, color=mute, leading=10)
    st_cell = S("c", size=8.3, leading=10.5)
    st_cell_r = S("cr", size=8.3, leading=10.5, alignment=TA_RIGHT)
    st_head = S("h", size=7.5, font=bold, color=mute, leading=9)
    st_head_r = S("hr", size=7.5, font=bold, color=mute, leading=9, alignment=TA_RIGHT)

    esc = lambda s: (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    cur = fa["currency"]
    story = []

    # nagłówek
    head_left = [Paragraph(esc(fa["kind_label"]).upper(), S("k", size=8, font=bold, color=accent, leading=10)),
                 Paragraph(esc(fa["number"]) or "—", st_big)]
    meta = [("Data wystawienia", fa["issue_date"]), ("Data wykonania usługi", fa["sale_date"]), ("Miejsce", fa["place"])]
    head_right = []
    for k, v in meta:
        if v:
            head_right.append(Paragraph(f'<font color="#5d6b5e" size="7.5">{k}</font>  {esc(v)}', st_num))
    t = Table([[head_left, head_right]], colWidths=[110 * mm, 70 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story += [t, Spacer(1, 5 * mm)]

    if fa["kind"].startswith("KOR"):
        txt = "Korekta faktury: " + esc(", ".join(fa["corrected"]) or "—")
        if fa["correction_reason"]:
            txt += f"<br/>Przyczyna: {esc(fa['correction_reason'])}"
        story += [Paragraph(txt, st_b), Spacer(1, 4 * mm)]

    # strony
    def party_block(title, p):
        rows = [Paragraph(title, st_label), Paragraph(esc(p.get("name")) or "—", st_b)]
        for k in ("addr1", "addr2"):
            if p.get(k):
                rows.append(Paragraph(esc(p[k]), st_txt))
        if p.get("nip"):
            rows.append(Paragraph(f"NIP: {esc(p['nip'])}", st_txt))
        elif p.get("other_id"):
            rows.append(Paragraph(esc(p["other_id"]), st_txt))
        for k in ("email", "phone"):
            if p.get(k):
                rows.append(Paragraph(esc(p[k]), st_small))
        return rows

    t = Table([[party_block("SPRZEDAWCA", fa["seller"]), party_block("NABYWCA", fa["buyer"])]], colWidths=[90 * mm, 90 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOX", (0, 0), (0, 0), 0.6, line),
                           ("BOX", (1, 0), (1, 0), 0.6, line), ("LEFTPADDING", (0, 0), (-1, -1), 8),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    story += [t, Spacer(1, 6 * mm)]

    # pozycje
    gross_mode = any(i["gross"] for i in fa["items"]) and not any(i["net"] for i in fa["items"])
    hdr = [Paragraph("Lp", st_head), Paragraph("Nazwa", st_head), Paragraph("Ilość", st_head_r),
           Paragraph("J.m.", st_head), Paragraph("Cena brutto" if gross_mode else "Cena netto", st_head_r),
           Paragraph("VAT", st_head_r), Paragraph("Wartość brutto" if gross_mode else "Wartość netto", st_head_r)]
    rows = [hdr]
    for n, i in enumerate(fa["items"], 1):
        rows.append([Paragraph(i["lp"] or str(n), st_cell), Paragraph(esc(i["name"]), st_cell),
                     Paragraph(_qty(i["qty"]), st_cell_r), Paragraph(esc(i["unit"]), st_cell),
                     Paragraph(money(i["price_gross"] if gross_mode else i["price_net"]), st_cell_r),
                     Paragraph(_rate(i["rate"]), st_cell_r),
                     Paragraph(money(i["gross"] if gross_mode else i["net"]), st_cell_r)])
    if len(rows) == 1:
        rows.append([Paragraph("", st_cell), Paragraph("Faktura bez pozycji (np. korekta danych)", st_small), "", "", "", "", ""])
    t = Table(rows, colWidths=[9 * mm, 75 * mm, 15 * mm, 13 * mm, 24 * mm, 14 * mm, 30 * mm], repeatRows=1)
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 0.8, ink), ("LINEBELOW", (0, 1), (-1, -1), 0.4, line),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 3),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 3), ("TOPPADDING", (0, 0), (-1, -1), 4),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    story += [t, Spacer(1, 5 * mm)]

    # podsumowanie VAT + do zapłaty
    vrows = [[Paragraph("Stawka", st_head), Paragraph("Netto", st_head_r), Paragraph("VAT", st_head_r)]]
    for v in fa["vat"]:
        vrows.append([Paragraph(v["label"], st_cell), Paragraph(money(v["net"]), st_cell_r), Paragraph(money(v["vat"]), st_cell_r)])
    vt = Table(vrows, colWidths=[28 * mm, 26 * mm, 24 * mm])
    vt.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 0.6, ink), ("LEFTPADDING", (0, 0), (-1, -1), 3),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
    total = [Paragraph("RAZEM DO ZAPŁATY" if not fa["paid"] else "RAZEM (ZAPŁACONO)", st_label),
             Paragraph(money(fa["total"], cur), S("tot", size=16, font=bold, leading=20, alignment=TA_RIGHT))]
    tt = Table([[total]], colWidths=[70 * mm])
    tt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), tint), ("BOX", (0, 0), (-1, -1), 0.8, accent),
                            ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    t = Table([[vt if fa["vat"] else "", tt]], colWidths=[110 * mm, 70 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story += [t, Spacer(1, 6 * mm)]

    # płatność i adnotacje
    info = []
    if fa["pay_form"]:
        info.append(f"Forma płatności: {fa['pay_form']}")
    if fa["pay_terms"]:
        info.append("Termin płatności: " + ", ".join(fa["pay_terms"]))
    if fa["paid"]:
        info.append("Zapłacono" + (f" {fa['paid_date']}" if fa["paid_date"] else ""))
    for a in fa["accounts"]:
        a = a.replace(" ", "")
        if len(a) == 26 and a.isdigit():
            a = a[:2] + " " + " ".join(a[i:i + 4] for i in range(2, 26, 4))
        info.append(f"Rachunek: {a}")
    if fa["mpp"]:
        info.append("Mechanizm podzielonej płatności")
    if fa["reverse"]:
        info.append("Odwrotne obciążenie")
    if fa["cash"]:
        info.append("Metoda kasowa")
    if fa["exemption"]:
        info.append(f"Zwolnienie z VAT: {fa['exemption']}")
    for line_ in info:
        story.append(Paragraph(esc(line_), st_txt))
    if fa["notes"]:
        story += [Spacer(1, 3 * mm), Paragraph("Dodatkowe informacje", st_label)]
        story += [Paragraph(esc(n), st_txt) for n in fa["notes"]]
    if fa["footer"]:
        story += [Spacer(1, 3 * mm)] + [Paragraph(esc(f), st_small) for f in fa["footer"]]

    def on_page(canvas, doc):
        canvas.saveState()
        if direction.startswith("PODGLĄD"):
            canvas.setFont(bold, 64)
            canvas.setFillColor(colors.Color(0.85, 0.2, 0.2, alpha=0.15))
            canvas.translate(105 * mm, 150 * mm)
            canvas.rotate(35)
            canvas.drawCentredString(0, 0, "PODGLĄD")
            canvas.rotate(-35)
            canvas.translate(-105 * mm, -150 * mm)
        canvas.setFont(reg, 7)
        canvas.setFillColor(mute)
        y = 10 * mm
        left = f"Numer KSeF: {ksef_number}" if ksef_number else ""
        canvas.drawString(15 * mm, y, left)
        canvas.drawRightString(195 * mm, y, "Wizualizacja pliku XML z KSeF (ALTERfaktury). Dokumentem jest plik XML.")
        canvas.restoreState()

    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm,
                            bottomMargin=18 * mm, title=f"{fa['kind_label']} {fa['number']}",
                            author=fa["seller"].get("name", ""), subject=direction)
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
