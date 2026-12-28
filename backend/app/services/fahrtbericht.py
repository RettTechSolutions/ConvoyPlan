"""Fahrtbericht als PDF: geplante gegen gefahrene Strecke, Zeiten, Halte, Abweichungen.

Gesetzt wie Roadbook und Marschbefehl (fpdf2, ``_PDF``, DejaVu). Die Zahlen kommen
aus der Antwort von ``GET …/fahrt`` (``routes.fahrt.antwort_bauen``) — Bericht und
Ansicht rechnen also dasselbe. Alles hier ist rein und läuft im Thread, nie in der
Event-Loop.
"""
from __future__ import annotations

from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo

from fpdf.fonts import FontFace

from app.schemas.fahrt import FahrtAntwort
from app.services import fahrt_auswertung as ausw
from app.services.fahrtaufzeichnung import FahrtDaten
from app.services.pdf import _PDF
from app.services.roadbook import fmt_duration, fmt_km
from app.services.static_map import END_COLOR, START_COLOR, Marker

ZONE = ZoneInfo("Europe/Berlin")

# Vehicle hat keine Farbe; feste Reihenfolge nach Fahrzeugindex, ohne das Blau der Route.
PALETTE: list[tuple[int, int, int]] = [
    (220, 38, 38), (22, 163, 74), (217, 119, 6), (147, 51, 234),
    (8, 145, 178), (219, 39, 119), (101, 163, 13), (82, 82, 91),
]
# Mehr braucht keine Karte; Linien werden gleichmäßig ausgedünnt.
KARTE_MAX_PUNKTE = 3000

HINWEIS_FUNKLOCH = (
    "Positionen vom Fahrer-Link tragen die Zeit ihres Eingangs am Server. Im Funkloch "
    "gepufferte Positionen erscheinen zeitlich gestaucht am Ende der Lücke."
)
HINWEIS_LUECKE = "Lücken über 10 Minuten ohne Position sind als „keine Daten“ genannt, nicht überbrückt."
KEIN_PLAN = "keine geplante Route zur Fahrt"


def _zeit(t: datetime) -> str:
    return t.astimezone(ZONE).strftime("%d.%m.%Y %H:%M")


def _bis(von: datetime, bis: datetime) -> str:
    """Ende eines Zeitraums: nur die Uhrzeit, wenn es derselbe Tag ist wie der Anfang
    (Ortszeit), sonst mit Datum — ein Marsch über Mitternacht soll nicht rückwärts lesen."""
    if von.astimezone(ZONE).date() == bis.astimezone(ZONE).date():
        return bis.astimezone(ZONE).strftime("%H:%M")
    return _zeit(bis)


def _dauer(s: float) -> str:
    return fmt_duration(int(s)) if s >= 60 else f"{int(s)} s"


def hat_telefonpunkte(daten: FahrtDaten) -> bool:
    return any(z.quelle is None for spur in daten.spuren for z in spur.punkte)


def karten_linien(
    daten: FahrtDaten,
) -> tuple[list[tuple[float, float]], list[tuple[list[tuple[float, float]], tuple[int, int, int]]], list[Marker]]:
    """Geplante Route (letzte Fassung), gefahrene Linien je Fahrzeug (an Lücken
    unterbrochen, Farbe nach Index) und Start/Ziel der Planung."""
    plaene = ausw.plaene_aus(daten)
    route = plaene[-1].coords if plaene else []
    extra = []
    for i, spur in enumerate(daten.spuren):
        punkte = ausw.punkte_aus(spur)
        schritt = max(1, len(punkte) // KARTE_MAX_PUNKTE)
        neu_ab = {lk.ende for lk in ausw.luecken(punkte)}
        stuecke: list[list[tuple[float, float]]] = []
        for k, p in enumerate(punkte):
            # Ausdünnen, aber Anfang, Lückenränder und Ende behalten.
            if k % schritt and p.t not in neu_ab and k != len(punkte) - 1:
                continue
            if not stuecke or p.t in neu_ab:
                stuecke.append([])
            stuecke[-1].append((p.lon, p.lat))
        extra += [(st, PALETTE[i % len(PALETTE)]) for st in stuecke]
    marker = []
    if len(route) >= 2:
        marker = [Marker(route[0][0], route[0][1], "S", START_COLOR),
                  Marker(route[-1][0], route[-1][1], "Z", END_COLOR)]
    return route, extra, marker


class _FahrtberichtPDF(_PDF):
    def header(self):
        self.set_font("DV", "B", 16)
        self.cell(0, 9, "FAHRTBERICHT", align="C", new_x="LMARGIN", new_y="NEXT")
        self.set_draw_color(26, 39, 68)
        self.set_line_width(0.8)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(3)


def _abschnitt(pdf: _PDF, titel: str) -> None:
    pdf.ln(2)
    pdf.set_font("DV", "B", 10)
    pdf.set_fill_color(220, 225, 235)
    pdf.cell(0, 6, f"  {titel}", fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)
    pdf.set_font("DV", "", 9)


# Eine Zelle ist Text oder eine Farbe (RGB): dann wird sie damit gefüllt, ohne Text —
# auf Papier ordnet niemand „#dc2626" einer Linie zu, ein Farbfeld schon.
Zelle = str | tuple[int, int, int]


def _tabelle(pdf: _PDF, kopf: tuple[str, ...], zeilen: list[tuple[Zelle, ...]], breiten: tuple[float, ...]) -> None:
    breite = pdf.w - pdf.l_margin - pdf.r_margin
    summe = sum(breiten)
    with pdf.table(
        col_widths=tuple(b / summe * breite for b in breiten),
        headings_style=FontFace(emphasis="BOLD", fill_color=(240, 242, 247)),
        line_height=4.6,
        repeat_headings=1,
        padding=(1.0, 1.5),
    ) as tabelle:
        zeile = tabelle.row()
        for k in kopf:
            zeile.cell(k)
        for z in zeilen:
            zeile = tabelle.row()
            for c in z:
                if isinstance(c, tuple):
                    zeile.cell("", style=FontFace(fill_color=c))
                else:
                    zeile.cell(c)


def generate_fahrtbericht(
    convoy,
    org_name: str,
    daten: FahrtDaten,
    auswertung: FahrtAntwort,
    map_jpeg: bytes | None,
    export_zeit: datetime,
) -> bytes:
    pdf = _FahrtberichtPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    breite = pdf.w - pdf.l_margin - pdf.r_margin

    erste = min((s.punkte[0].recorded_at for s in daten.spuren), default=None)
    letzte = max((s.punkte[-1].recorded_at for s in daten.spuren), default=None)
    pdf.set_font("DV", "B", 11)
    pdf.cell(0, 6, convoy.name, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("DV", "", 9)
    pdf.cell(0, 5, org_name, new_x="LMARGIN", new_y="NEXT")
    if erste and letzte:
        pdf.cell(0, 5, f"Zeitraum: {_zeit(erste)} bis {_zeit(letzte)} Uhr", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 5, f"Exportiert: {_zeit(export_zeit)} Uhr", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    if map_jpeg:
        pdf.image(BytesIO(map_jpeg), x=pdf.l_margin, w=breite, h=breite * 1050 / 1600)
        pdf.ln(2)
        pdf.set_font("DV", "", 8)
        legende = "Blau: geplante Route"
        pdf.cell(0, 4, legende + ". Gefahrene Strecken je Fahrzeug in eigener Farbe (Tabelle: Farbe).",
                 new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("DV", "", 9)

    _abschnitt(pdf, "Geplante Route")
    if not daten.plaene:
        pdf.multi_cell(0, 5, f"Es gab {KEIN_PLAN}; die gefahrene Strecke steht allein da.",
                       new_x="LMARGIN", new_y="NEXT")
    else:
        for k, p in enumerate(daten.plaene):
            pdf.cell(
                0, 5,
                ("Plan zu Beginn der Fahrt" if k == 0 else "Umplanung") + f": {_zeit(p.gueltig_ab)} Uhr"
                + (f", {fmt_km(p.distance_m / 1000)} km" if p.distance_m else ""),
                new_x="LMARGIN", new_y="NEXT",
            )
        if len(daten.plaene) > 1:
            pdf.cell(0, 5, f"{len(daten.plaene) - 1} Umplanung(en) während der Fahrt.", new_x="LMARGIN", new_y="NEXT")

    _abschnitt(pdf, "Fahrzeuge")
    geplant = f"{fmt_km(daten.plaene[-1].distance_m / 1000)} km" if daten.plaene and daten.plaene[-1].distance_m else "-"
    zeilen = []
    for i, fz in enumerate(auswertung.fahrzeuge):
        zeilen.append((
            fz.name, PALETTE[i % len(PALETTE)], _zeit(fz.anfang), _zeit(fz.ende),
            f"{fmt_km(fz.strecke_m / 1000)} km", geplant,
            fmt_duration(int((fz.ende - fz.anfang).total_seconds())),
        ))
    _tabelle(pdf, ("Fahrzeug", "Farbe", "Erste Position", "Letzte Position", "Gefahren", "Geplant", "Dauer"),
             zeilen, (22, 11, 20, 20, 12, 12, 11))

    _abschnitt(pdf, "Halte")
    if auswertung.halte:
        _tabelle(
            pdf, ("Fahrzeug", "Beginn", "Dauer", "Nächster Wegpunkt"),
            [(h.name, _zeit(h.beginn), _dauer(h.dauer_s), h.wegpunkt or "-") for h in auswertung.halte],
            (24, 22, 12, 30),
        )
    else:
        pdf.cell(0, 5, "Keine Halte von 5 Minuten oder länger.", new_x="LMARGIN", new_y="NEXT")

    _abschnitt(pdf, "Abweichungen")
    if auswertung.abweichungen:
        _tabelle(
            pdf, ("Fahrzeug", "Von", "Bis", "Größter Abstand", "km auf Plan"),
            [(a.name, _zeit(a.beginn), _bis(a.beginn, a.ende), f"{a.max_abstand_m / 1000:.1f} km".replace(".", ","),
              fmt_km(a.km_plan) if a.km_plan is not None else "-") for a in auswertung.abweichungen],
            (22, 22, 10, 16, 14),
        )
    elif daten.plaene:
        pdf.cell(0, 5, "Keine Abweichungen von der geplanten Route.", new_x="LMARGIN", new_y="NEXT")
    else:
        pdf.cell(0, 5, f"Nicht auswertbar: {KEIN_PLAN}.", new_x="LMARGIN", new_y="NEXT")

    _abschnitt(pdf, "Lücken (keine Daten)")
    if auswertung.luecken:
        _tabelle(
            pdf, ("Fahrzeug", "Von", "Bis"),
            [(f"{lk.name} (in Gruppe {lk.in_gruppe})" if lk.in_gruppe else lk.name, _zeit(lk.beginn), _zeit(lk.ende)) for lk in auswertung.luecken],
            (24, 22, 22),
        )
    else:
        pdf.cell(0, 5, "Keine Lücken über 10 Minuten.", new_x="LMARGIN", new_y="NEXT")

    _abschnitt(pdf, "Hinweise")
    pdf.multi_cell(0, 5, HINWEIS_LUECKE, new_x="LMARGIN", new_y="NEXT")
    if hat_telefonpunkte(daten):
        pdf.multi_cell(0, 5, HINWEIS_FUNKLOCH, new_x="LMARGIN", new_y="NEXT")

    return bytes(pdf.output())
