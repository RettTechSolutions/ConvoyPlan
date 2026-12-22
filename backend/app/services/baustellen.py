"""Autobahnbaustellen und Sperrungen auf der Route, gegen den Verband geprüft.

Die Autobahn-API (``services/autobahn.py``) nennt an fast jeder Baustelle eine
„Maximale Durchfahrtsbreite" und an einigen ein zulässiges Gesamtgewicht — als
Text in ``description``. Hier wird daraus eine Liste entlang der Route: was liegt
auf der Strecke, in Fahrtrichtung, zur geplanten Durchfahrtszeit, und passt der
Verband durch. Dazu gesperrte Fahrbahnen, Auf- und Abfahrten (``display_type``
``CLOSURE``/``CLOSURE_ENTRY_EXIT``). Gewarnt wird, **umgeplant wird nicht**: Baustellen wechseln, und
die Route soll nicht unbemerkt umspringen.

Reine Rechnung ohne Netz und Datenbank. Sechs Regeln:

- **Fahrtrichtung.** Die Meldungen liegen auf OSM-Geometrie (Stichprobe
  2026-12-22: Median 0,0 m, 99 % unter 6 m), die Gegenfahrbahn ab ~9 m. Der
  Abstand allein trennt sie nicht, erst der Winkel (``_RICHTUNG_COS``).
- **Eine gesperrte Rampe trifft nur, wer sie befährt.** Ihre Linie läuft oft ein Stück
  auf oder dicht neben der Fahrbahn; mit der Regel für Baustellen hätten 46 von 168
  Rampen auch dem gegolten, der vorbeifährt. Deshalb ``RAMPE_*``: eng und fast ganz.
- **Rot ist eine Sperrung nur zur geplanten Durchfahrt selbst.** Kurz davor oder
  danach und ohne Startzeit heißt sie ``zeit`` — die meisten gelten nur nachts.
- **Was sich nicht lesen lässt, ist „unbekannt", nicht „frei"** — das gilt für
  Zeiträume ebenso wie für Werte. Tage, an denen eine Baustelle *nicht* gilt,
  werden bewusst nicht abgezogen: lieber eine Warnung zu viel.
- **Eine spätere Bauphase ist keine Entwarnung.** Die Meldung nennt Werte nur für
  „diese Bauphase"; liegt die Durchfahrt danach, aber vor dem Ende der
  Gesamtmaßnahme, zählt die Stelle als ``folgephasen``.
- **Zeiten sind Ortszeit ohne Zone**, wie ``convoys.start_time``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
from shapely.geometry import LineString

from app.services import route_steps as route_steps_svc

# Abstand Meldung–Route, in dem beide dieselbe Fahrbahn sind.
ABSTAND_M = 15.0
# Gleiche Richtung: höchstens 60° Abweichung (Rampen, grobe Stützpunkte).
_RICHTUNG_COS = 0.5
# So viel muss auf der Route liegen — sonst streift sie nur den Anfang einer
# Rampe, die neben der Fahrbahn beginnt.
MINDEST_M = 150.0
_MINDESTANTEIL_KURZ = 0.6
_ABTASTUNG_M = 25.0
# Sperrungen: enger, weil Rampen 9–16 m neben der Fahrbahn laufen.
SPERRUNG_ABSTAND_M = 6.0
# So viel einer Rampe muss die Route befahren; der Rest höchstens so lang.
RAMPE_ANTEIL = 0.8
RAMPE_REST_M = 40.0
_RAMPE_ABTASTUNG_M = 10.0
_MAX_PUNKTE = 400
# Sperrungen nach Gewicht sind in der API ein Punkt neben dem Bauwerk, ohne Richtung.
PUNKT_ABSTAND_M = 60.0

# Unter 10 cm Spielraum: knapp. Maßgeblich ist die Breite mit Spiegeln.
KNAPP_M = 0.10
# Ein Verband ist selten pünktlich, und die Spitze ist nicht der Schluss.
VOR = timedelta(hours=1)
NACH = timedelta(hours=3)

STUFEN = ("gesperrt", "zeit", "pruefen", "knapp", "unbekannt", "frei")
STUFE_TEXT = {
    "gesperrt": "PASST NICHT DURCH",
    "zeit": "Zeitraum prüfen",
    "pruefen": "prüfen – Fahrtrichtung unklar",
    "knapp": "knapp",
    "unbekannt": "Fahrzeugmaß fehlt",
    "frei": "",
}

ART_TEXT = {
    "sperrung": "Autobahn gesperrt",
    "auffahrt": "Auffahrt gesperrt",
    "abfahrt": "Abfahrt gesperrt",
    "rampe": "Rampe gesperrt",
}

_DATUM = r"(\d{2})\.(\d{2})\.(\d{2,4})"
_UHR = r"(\d{1,2}):(\d{2})"
_BEGINN = re.compile(rf"^Beginn: {_DATUM} um {_UHR} Uhr")
_ENDE = re.compile(rf"^Ende: {_DATUM} um {_UHR} Uhr")
_GESAMT = re.compile(rf"Ende der Gesamtmaßnahme: {_DATUM}")
_EIN_TAG = re.compile(rf"^{_DATUM} von {_UHR} bis {_UHR} Uhr")
_BIS_ZUM = re.compile(rf"^{_DATUM} {_UHR}(?: Uhr)? bis zum {_DATUM} {_UHR} Uhr")
_WOCHENTAGE = re.compile(rf"^Jeden (.+?) zwischen dem {_DATUM} und dem {_DATUM} von {_UHR} bis {_UHR} Uhr")
_NICHT_AN = "Die Baustelle gilt nicht an folgenden Tagen"
_BREITE = re.compile(r"Maximale Durchfahrtsbreite:\s*(\d+(?:[.,]\d+)?)\s*m\b", re.I)
_GEWICHT = re.compile(r"zulässiges Gesamtgewicht:\s*(\d+(?:[.,]\d+)?)\s*t\b", re.I)
_SPERRE = re.compile(rf"Gewichtsbeschränkung max\.\s*(\d+(?:[.,]\d+)?)\s*t(?:\s+bis\s+{_DATUM})?", re.I)
_FAHRBAHN = re.compile(r"^A\d+: .+ -> ")
_TAGE = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
_MAX_TAGE = 800

Zeitraum = tuple[datetime | None, datetime | None]


# ── Text lesen ───────────────────────────────────────────────────────────────


def _tag(t: str, m: str, j: str) -> date:
    jahr = int(j)
    return date(jahr + 2000 if jahr < 100 else jahr, int(m), int(t))


def _zeit(tag: date, h: str, m: str) -> datetime:
    """``24:00`` ist der Beginn des nächsten Tages."""
    return datetime(tag.year, tag.month, tag.day) + timedelta(hours=int(h), minutes=int(m))


def _zahl(s: str) -> float:
    return float(s.replace(",", "."))


def _zeilen(beschreibung: Any) -> list[str]:
    if isinstance(beschreibung, str):
        beschreibung = beschreibung.splitlines()
    return [str(z).strip() for z in beschreibung or []]


def _kurzfristig(zeile: str) -> list[Zeitraum] | None:
    if m := _EIN_TAG.match(zeile):
        tag = _tag(*m.group(1, 2, 3))
        return [_mit_tageswechsel(tag, m.group(4, 5), m.group(6, 7))]
    if m := _BIS_ZUM.match(zeile):
        return [(_zeit(_tag(*m.group(1, 2, 3)), *m.group(4, 5)), _zeit(_tag(*m.group(6, 7, 8)), *m.group(9, 10)))]
    if m := _WOCHENTAGE.match(zeile):
        tage = {i for i, name in enumerate(_TAGE) if name in m.group(1)}
        von, bis = _tag(*m.group(2, 3, 4)), _tag(*m.group(5, 6, 7))
        if not tage or not 0 <= (bis - von).days <= _MAX_TAGE:
            return None
        alle = (von + timedelta(days=i) for i in range((bis - von).days + 1))
        return [_mit_tageswechsel(t, m.group(8, 9), m.group(10, 11)) for t in alle if t.weekday() in tage]
    return None


def _mit_tageswechsel(tag: date, von: tuple, bis: tuple) -> Zeitraum:
    a, b = _zeit(tag, *von), _zeit(tag, *bis)
    return a, b if b > a else b + timedelta(days=1)


def zeitraeume(beschreibung: Any) -> tuple[list[Zeitraum] | None, datetime | None]:
    """``(Zeiträume, Ende der Gesamtmaßnahme)``; ``None`` heißt: nicht gelesen.

    Nur ganz oder gar nicht: Bleibt eine Zeile des Zeitblocks unverstanden, ist
    der Zeitraum unbekannt — ein übersehener Termin sähe sonst aus wie „gilt dann nicht".
    """
    zeilen = _zeilen(beschreibung)
    gesamt = None
    for z in zeilen:
        if m := _GESAMT.search(z):
            try:
                gesamt = _zeit(_tag(*m.groups()), "24", "0")
            except ValueError:
                pass
    try:
        for z in zeilen:
            if m := _SPERRE.search(z):
                return [(None, _zeit(_tag(*m.group(2, 3, 4)), "24", "0") if m.group(2) else None)], None
        beginn = next((m for z in zeilen if (m := _BEGINN.match(z))), None)
        ende = next((m for z in zeilen if (m := _ENDE.match(z))), None)
        if beginn and ende:
            return [(_zeit(_tag(*beginn.group(1, 2, 3)), *beginn.group(4, 5)),
                     _zeit(_tag(*ende.group(1, 2, 3)), *ende.group(4, 5)))], gesamt
        start = next((i for i, z in enumerate(zeilen) if "zu folgenden Zeiträumen gültig" in z), None)
        if start is None:
            return None, gesamt
        out: list[Zeitraum] = []
        for z in zeilen[start + 1:]:
            if not z or z.startswith(_NICHT_AN):
                break
            if z.startswith("("):
                continue
            gelesen = _kurzfristig(z)
            if gelesen is None:
                return None, gesamt
            out.extend(gelesen)
        return out or None, gesamt
    except ValueError:  # unmögliches Datum
        return None, gesamt


def werte(beschreibung: Any) -> tuple[float | None, float | None]:
    """``(Breite in m, zulässiges Gesamtgewicht in t)``, ``None`` = nicht genannt."""
    text = "\n".join(_zeilen(beschreibung))
    breite = _BREITE.search(text)
    gewicht = _GEWICHT.search(text) or _SPERRE.search(text)
    # 3,49 t in den Daten meint das 3,5-t-Schild.
    return (_zahl(breite.group(1)) if breite else None,
            round(_zahl(gewicht.group(1)), 1) if gewicht else None)


def art(props: dict) -> tuple[str, bool]:
    """``(Art, eindeutig)``: ``baustelle``, ``sperrung``, ``auffahrt``, ``abfahrt``, ``rampe``.

    Nicht eindeutig ist eine Meldung, die als Rampe geführt, aber als Stück der
    Fahrbahn beschrieben ist („A100: Wilmersdorf -> Wedding, zwischen …").
    """
    if props.get("display_type") == "CLOSURE":
        return "sperrung", True
    if props.get("display_type") != "CLOSURE_ENTRY_EXIT":
        return "baustelle", True
    zeilen = _zeilen(props.get("description"))
    for z in zeilen:
        if z.startswith(("Auffahrt", "Von Auffahrt")):
            return "auffahrt", True
        if z.startswith("Abfahrt") or z.startswith("Von ") and "nach Abfahrt" in z:
            return "abfahrt", True
    return "rampe", not any(_FAHRBAHN.match(z) for z in zeilen)


# ── Lage auf der Route ───────────────────────────────────────────────────────


class _Strecke:
    """Die Route in Metern um eine Stelle herum: Abstand und Winkel je Segment."""

    def __init__(self, coords: list) -> None:
        self.grad = np.array([c[:2] for c in coords], dtype=float)
        self.meter = np.array(route_steps_svc.cumulative_m(coords))
        self.linie = LineString(self.grad)

    def _lokal(self, punkte: np.ndarray, rand_m: float):
        """Punkte und nahe Routensegmente, eben gerechnet um die Mitte der Punkte."""
        faktor = np.array([111_320 * np.cos(np.radians(punkte[:, 1].mean())), 110_574.0])
        a, b = self.grad[:-1], self.grad[1:]
        rand = rand_m / faktor
        unten, oben = punkte.min(axis=0) - rand, punkte.max(axis=0) + rand
        nah = np.flatnonzero(
            (np.maximum(a, b) >= unten).all(axis=1) & (np.minimum(a, b) <= oben).all(axis=1)
            & (np.diff(self.meter) > 0)
        )
        return punkte * faktor, a[nah] * faktor, b[nah] * faktor, nah

    def treffer(
        self, linie: np.ndarray, abstand_m: float = ABSTAND_M, rampe: bool = False,
    ) -> tuple[float, float] | None:
        """Meter von/bis, auf denen die Route dieser Linie in ihrer Richtung folgt.

        ``rampe``: nur, wenn die Route sie fast ganz befährt (``RAMPE_*``).
        """
        p, a, b, nah = self._lokal(linie, abstand_m)
        if not len(nah):
            return None
        d = np.diff(p, axis=0)
        laenge = np.hypot(d[:, 0], d[:, 1])
        d, laenge, anfang = d[laenge > 0.5], laenge[laenge > 0.5], p[:-1][laenge > 0.5]
        gesamt = laenge.sum()
        if not gesamt:
            return None
        # Gleich lange Stücke über die ganze Linie: ein Rest am Ende fehlte sonst
        # im Anteil, und 45-m-Baustellen fielen durch.
        anzahl = min(_MAX_PUNKTE, max(1, round(gesamt / (_RAMPE_ABTASTUNG_M if rampe else _ABTASTUNG_M))))
        stueck = gesamt / anzahl
        proben = (np.arange(anzahl) + 0.5) * stueck
        ende = np.cumsum(laenge)
        i = np.minimum(np.searchsorted(ende, proben), len(ende) - 1)
        richtung = d[i] / laenge[i, None]
        punkte = anfang[i] + richtung * (proben - (ende[i] - laenge[i]))[:, None]

        seg = b - a
        seg_l = np.hypot(seg[:, 0], seg[:, 1])
        einheit = seg / np.maximum(seg_l, 1e-9)[:, None]
        rel = punkte[:, None, :] - a[None, :, :]
        t = np.clip((rel * einheit[None]).sum(axis=2), 0, seg_l[None])
        abstand = np.linalg.norm(rel - einheit[None] * t[:, :, None], axis=2)
        abstand[(richtung @ einheit.T) < _RICHTUNG_COS] = np.inf
        bestes = abstand.argmin(axis=1)
        zeile = np.arange(len(punkte))
        passt = abstand[zeile, bestes] <= abstand_m
        auf_m = passt.sum() * stueck
        if rampe:
            if auf_m < RAMPE_ANTEIL * gesamt or gesamt - auf_m > RAMPE_REST_M:
                return None
        elif auf_m < min(MINDEST_M, _MINDESTANTEIL_KURZ * gesamt):
            return None
        k = bestes[passt]
        anteil = t[zeile[passt], k] / np.maximum(seg_l[k], 1e-9)
        m = self.meter[nah[k]] + anteil * (self.meter[nah[k] + 1] - self.meter[nah[k]])
        # An beiden Enden ein halbes Stück dazu: Proben liegen in dessen Mitte.
        halb = stueck / 2
        return max(0.0, float(m.min()) - halb), min(float(self.meter[-1]), float(m.max()) + halb)

    def naechster(self, punkt: np.ndarray) -> float | None:
        """Meter der nächsten Stelle, wenn sie höchstens ``PUNKT_ABSTAND_M`` weg ist."""
        p, a, b, nah = self._lokal(punkt.reshape(1, 2), PUNKT_ABSTAND_M)
        if not len(nah):
            return None
        seg = b - a
        l2 = (seg ** 2).sum(axis=1)
        t = np.clip(((p - a) * seg).sum(axis=1) / np.maximum(l2, 1e-9), 0, 1)
        abstand = np.linalg.norm(p - (a + seg * t[:, None]), axis=1)
        i = int(abstand.argmin())
        if abstand[i] > PUNKT_ABSTAND_M:
            return None
        return float(self.meter[nah[i]] + t[i] * (self.meter[nah[i] + 1] - self.meter[nah[i]]))

    def index(self, m: float) -> int:
        return int(np.abs(self.meter - m).argmin())


# ── Bewertung ────────────────────────────────────────────────────────────────


def _ueberschneidet(zeiten: list[Zeitraum], von: datetime, bis: datetime) -> bool:
    return any((a is None or a <= bis) and (b is None or b >= von) for a, b in zeiten)


def _zeitlich(
    zeiten: list[Zeitraum] | None, gesamt: datetime | None, von: datetime, bis: datetime | None,
) -> str:
    """``ja``, ``nein``, ``unklar`` oder ``folgephase`` für das Fenster der Durchfahrt."""
    if zeiten is None:
        return "nein" if gesamt is not None and gesamt < von else "unklar"
    if bis is None:  # ohne Startzeit: alles, was noch nicht vorbei ist
        return "ja" if any(b is None or b >= von for _, b in zeiten) else "nein"
    if _ueberschneidet(zeiten, von, bis):
        return "ja"
    letztes = max((b for _, b in zeiten if b is not None), default=None)
    if gesamt is not None and letztes is not None and letztes < von <= gesamt:
        return "folgephase"
    return "nein"


def stufe(
    breite_m: float | None, gewicht_t: float | None,
    verband_breite_m: float | None, verband_gewicht_t: float | None,
    richtung_unklar: bool = False,
) -> tuple[str, float | None, float | None]:
    """``(Stufe, Spielraum in m, Reserve in t)``."""
    spielraum = None if breite_m is None or verband_breite_m is None else round(breite_m - verband_breite_m, 2)
    reserve = None if gewicht_t is None or verband_gewicht_t is None else round(gewicht_t - verband_gewicht_t, 1)
    if (spielraum is not None and spielraum < 0) or (reserve is not None and reserve < 0):
        return ("pruefen" if richtung_unklar else "gesperrt"), spielraum, reserve
    if spielraum is not None and spielraum < KNAPP_M:
        return "knapp", spielraum, reserve
    if (breite_m is not None and spielraum is None) or (gewicht_t is not None and reserve is None):
        return "unbekannt", spielraum, reserve
    return "frei", spielraum, reserve


def _gilt(zeiten: list[Zeitraum] | None, von: datetime, bis: datetime | None) -> tuple[str | None, str | None]:
    """Der Zeitraum, um den es geht: der zur Durchfahrt, sonst der nächste."""
    passend = [z for z in zeiten or [] if (z[1] is None or z[1] >= von) and (bis is None or z[0] is None or z[0] <= bis)]
    if not passend:
        return None, None
    a, b = passend[0]
    return a.isoformat() if a else None, b.isoformat() if b else None


def _titel(props: dict, gesperrt: bool) -> str:
    """Bei Sperrungen mit Richtung bzw. Anschlussstelle, die nur im Untertitel steht."""
    teile = [props.get("title"), props.get("subtitle") if gesperrt else None]
    text = " · ".join(str(t).strip() for t in teile if t and str(t).strip())
    return (text or "Baustelle").replace("->", "→")[:200]


def pruefen(
    coords: list,
    meldungen: Iterable[dict],
    *,
    breite_m: float | None,
    gewicht_t: float | None,
    durchfahrt: Callable[[float], datetime] | None,
    jetzt: datetime,
) -> dict[str, Any]:
    """Baustellen auf der Route: ``{"eintraege": […], "folgephasen": n}``.

    ``meldungen`` sind die GeoJSON-Features der Autobahn-API, ``durchfahrt`` die
    geplante Zeit der Spitze bei Meter *m* (``None`` ohne Startzeit).
    """
    leer: dict[str, Any] = {"eintraege": [], "folgephasen": 0}
    if len(coords) < 2:
        return leer
    strecke = _Strecke(coords)
    lon0, lat0 = strecke.grad.min(axis=0) - 0.002
    lon1, lat1 = strecke.grad.max(axis=0) + 0.002
    eintraege: list[dict[str, Any]] = []
    folge = 0
    for f in meldungen:
        props, geom = f.get("properties") or {}, f.get("geometry") or {}
        service = props.get("service")
        if service not in ("roadworks", "closure"):
            continue
        was, eindeutig = art(props)
        gesperrt = was != "baustelle"
        breite, gewicht = (None, None) if gesperrt else werte(props.get("description"))
        if not gesperrt and breite is None and gewicht is None:
            continue
        roh = geom.get("coordinates") or []
        try:
            punkte = np.array([c[:2] for c in ([roh] if geom.get("type") == "Point" else roh)], dtype=float)
        except (TypeError, ValueError, IndexError):
            continue
        if punkte.ndim != 2 or punkte.shape[1:] != (2,) or not len(punkte):
            continue
        if (punkte[:, 0] < lon0).all() or (punkte[:, 0] > lon1).all() or (
            punkte[:, 1] < lat0).all() or (punkte[:, 1] > lat1).all():
            continue

        # Gewichtssperrungen kommen als Punkt (eine 1 m lange Linie): keine Richtung.
        punktfoermig = len(punkte) < 2 or service == "closure" and np.ptp(punkte, axis=0).max() < 1e-4
        if punktfoermig:
            m = strecke.naechster(punkte[0])
            lage = None if m is None else (m, m)
            eindeutig = False
        else:
            lage = strecke.treffer(punkte, SPERRUNG_ABSTAND_M if gesperrt else ABSTAND_M, was in ("auffahrt", "abfahrt", "rampe"))
        if lage is None:
            continue
        von_m, bis_m = lage

        zeiten, gesamt = zeitraeume(props.get("description"))
        fenster_von = durchfahrt(von_m) - VOR if durchfahrt else jetzt
        fenster_bis = durchfahrt(bis_m) + NACH if durchfahrt else None
        z = _zeitlich(zeiten, gesamt, fenster_von, fenster_bis)
        if z == "nein":
            continue
        if z == "folgephase":
            folge += 1
            continue
        if gesperrt:
            spielraum = reserve = None
            if durchfahrt is None or zeiten is None or not _ueberschneidet(zeiten, durchfahrt(von_m), durchfahrt(bis_m)):
                s = "zeit"
            else:
                s = "gesperrt" if eindeutig else "pruefen"
        else:
            s, spielraum, reserve = stufe(breite, gewicht, breite_m, gewicht_t, punktfoermig)
        i, j = strecke.index(von_m), strecke.index(bis_m)
        gilt_von, gilt_bis = _gilt(zeiten, fenster_von, fenster_bis)
        eintraege.append({
            "km": round(von_m / 1000, 1),
            "m": round(von_m),
            "lat": float(strecke.grad[i][1]),
            "lon": float(strecke.grad[i][0]),
            "laenge_m": round(bis_m - von_m),
            "linie": route_steps_svc.abschnitt(coords, i, j) if j > i else None,
            "art": was,
            "titel": _titel(props, gesperrt),
            "breite_m": breite,
            "gewicht_t": gewicht,
            "spielraum_m": spielraum,
            "reserve_t": reserve,
            "stufe": s,
            "zeit_unklar": z == "unklar",
            "gilt_von": gilt_von,
            "gilt_bis": gilt_bis,
        })
    eintraege.sort(key=lambda e: e["m"])
    return {"eintraege": eintraege, "folgephasen": folge}


# ── Text für Marschbefehl, Word-Vorlage und Roadbook ─────────────────────────


def hinweispflichtig(pruefung: dict | None) -> list[dict]:
    """Was gedruckt wird: alles außer ``frei``."""
    return [e for e in (pruefung or {}).get("eintraege") or [] if e.get("stufe") != "frei"]


def _de(x: float, stellen: int) -> str:
    return f"{x:.{stellen}f}".replace(".", ",")


def grenze_text(e: dict) -> str:
    """„max. 3,00 m breit, 3,5 t" bzw. „Abfahrt gesperrt" — steht genauso in ``$lib/route/baustellen.ts``."""
    if e.get("art") in ART_TEXT:
        return ART_TEXT[e["art"]]
    teile = []
    if e.get("breite_m") is not None:
        teile.append(f"{_de(e['breite_m'], 2)} m breit")
    if e.get("gewicht_t") is not None:
        teile.append(f"{_de(e['gewicht_t'], 1)} t")
    return "max. " + ", ".join(teile) if teile else ""


def stufe_text(e: dict) -> str:
    """Ebenfalls in ``$lib/route/baustellen.ts``, dort klein geschrieben."""
    if e.get("art") in ART_TEXT:
        if e.get("stufe") == "gesperrt":
            return "GESPERRT ZUR DURCHFAHRT"
        if e.get("stufe") == "pruefen":
            return "prüfen – Meldung unklar"
    return STUFE_TEXT.get(e.get("stufe") or "", "")


def _termin(iso: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(iso) if iso else None
    except ValueError:
        return None


def stand_text(pruefung: dict | None) -> str:
    """Abrufzeit in Ortszeit, „22.12.2026 14:05"."""
    stand = _termin((pruefung or {}).get("geprueft_at"))
    if stand is None:
        return "unbekannt"
    if stand.tzinfo is not None:
        stand = stand.astimezone(ZoneInfo("Europe/Berlin"))
    return f"{stand:%d.%m.%Y %H:%M}"


def zeitraum_text(e: dict) -> str:
    """„22.12.26 11:00 – 14:30", „bis 31.12.26"; unbekannt: „Zeitraum unklar"."""
    if e.get("zeit_unklar"):
        return "Zeitraum unklar"
    von, bis = _termin(e.get("gilt_von")), _termin(e.get("gilt_bis"))
    if von is None and bis is None:
        return ""
    # Mitternacht als Ende heißt im Alltag: bis zum Tag davor.
    ganztag = bis is not None and (von is None or von.time() == bis.time()) and bis.hour == bis.minute == 0
    if ganztag and bis is not None:
        letzter = bis - timedelta(days=1)
        return f"{f'{von:%d.%m.%y} – ' if von else 'bis '}{letzter:%d.%m.%y}"
    if von is None:
        return f"bis {bis:%d.%m.%y %H:%M}"
    if bis is None:
        return f"ab {von:%d.%m.%y %H:%M}"
    ende = f"{bis:%H:%M}" if bis.date() == von.date() else f"{bis:%d.%m.%y %H:%M}"
    return f"{von:%d.%m.%y %H:%M} – {ende}"
