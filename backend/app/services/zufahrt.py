"""Unerreichbare Punkte: Ursache, nächste erreichbare Stelle, Ausnahme.

Findet GraphHopper mit den Sperren des Verbands (``routing._payload``) keine
Verbindung, lag es bisher an *irgendeinem* Punkt und *irgendeiner* Sperre — die
Meldung zählte alle auf. Gemeldet war eine Sammeltour mit einem 12-Tonner: der
Wegpunkt an einer Schule lag hinter einer 3,5-t-Grenze ohne Ausnahme, jede
Zufahrt war gesperrt, und erst ein Versuch mit 3,5 t zeigte, woran es lag.

``routing.diagnose`` fragt deshalb nach (Abschnitt für Abschnitt, Sperre für
Sperre), dieses Modul wertet aus — ohne Netz und ohne Datenbank, geprüft von
``tests/test_zufahrt_diagnose.py``:

- ``gesperrte_abschnitte`` liest aus den Path-Details eines Weges, der *ohne*
  bestimmte Sperren berechnet wurde, wo er sie bricht.
- ``korridor`` baut aus den gebrochenen Abschnitten die Flächen, in denen eine
  **Ausnahme** (Sondergenehmigung) die Sperre aufhebt: kleine Kreise um die
  Mitte jedes Teilstücks, nicht ein Puffer um die ganze Linie. Ein Puffer
  berührte an jeder Kreuzung auch die Nachbarkanten, und GraphHopper gibt eine
  Kante frei, sobald sie die Fläche schneidet — eine gesperrte Seitenstraße an
  der Zufahrt wäre mit freigegeben.

Ausnahmefähig sind Gewicht, Achslast, Lkw-Verbot und Zufahrtsverbot — das
regelt eine Genehmigung. Die Höhe nicht (gegen eine Brücke hilft kein Papier),
das Kartengebiet nicht (Entscheidung des Betreibers).
"""

from __future__ import annotations

import math
from typing import Any

from app.services import durchfahrtsverbote as durchfahrtsverbote_svc

HOEHE = "hoehe"
GEWICHT = "gewicht"
ACHSLAST = "achslast"
LKW = "lkw"
ZUFAHRT = "zufahrt"
GEBIET = "gebiet"

AUSNAHMEFAEHIG = frozenset({GEWICHT, ACHSLAST, LKW, ZUFAHRT})

# Halbmesser der Freigabekreise. Klein genug, dass eine Nachbarkante sie nur
# trifft, wenn sie näher als das an der Mitte eines Teilstücks liegt.
KREIS_M = 1.5
_KREIS_ECKEN = 8
# Mehr Flächen machen das Custom Model nur langsam; eine Zufahrt mit mehr
# gesperrten Teilstücken ist keine Zufahrt mehr.
MAX_KREISE = 40


def _gross(wert: Any) -> str:
    return str(wert).upper() if wert is not None else ""


def _zahl(wert: Any) -> float | None:
    if wert is None or isinstance(wert, bool):
        return None
    try:
        z = float(wert)
    except (TypeError, ValueError):
        return None
    return z if math.isfinite(z) and z > 0 else None


def aktive_klassen(vehicle_params: dict[str, Any] | None, mit_gebiet: bool) -> list[str]:
    """Welche Sperren in der Anfrage stehen — in der Reihenfolge der Prüfung."""
    vp = vehicle_params or {}
    out = []
    if "max_height_m" in vp:
        out.append(HOEHE)
    if "max_weight_t" in vp:
        out.append(GEWICHT)
    if "max_axle_load_t" in vp:
        out.append(ACHSLAST)
    if durchfahrtsverbote_svc.ist_lkw(vp.get("max_weight_t")):
        out.append(LKW)
    out.append(ZUFAHRT)
    if mit_gebiet:
        out.append(GEBIET)
    return out


def _intervalle(details: list | None) -> list[tuple[int, int, Any]]:
    out = []
    for eintrag in details or []:
        try:
            out.append((int(eintrag[0]), int(eintrag[1]), eintrag[2]))
        except (TypeError, ValueError, IndexError):
            continue
    return out


def _ausnahme_an(except_details: list | None, von: int, bis: int) -> str:
    for a, b, wert in _intervalle(except_details):
        if a < bis and von < b:
            return _gross(wert)
    return ""


def _ohne_service(road_class_details: list | None, von: int, bis: int) -> list[tuple[int, int]]:
    """``von``–``bis`` ohne die Servicestraßen: dort meidet ``routing`` ein Lkw-Verbot nur."""
    teile = []
    ab = von
    for a, b, wert in sorted(_intervalle(road_class_details), key=lambda e: e[0]):
        if _gross(wert) != "SERVICE" or b <= ab or a >= bis:
            continue
        if a > ab:
            teile.append((ab, a))
        ab = b
    if ab < bis:
        teile.append((ab, bis))
    return teile


def gesperrte_abschnitte(
    details: dict[str, list],
    vehicle_params: dict[str, Any] | None,
    klassen: frozenset[str] | set[str],
) -> list[dict[str, Any]]:
    """Wo bricht ein Weg die Sperren ``klassen``? Nach Lage auf dem Weg sortiert.

    Dieselben Bedingungen wie im Custom Model (``routing._payload``), nur in
    Python: ``max_weight`` darunter ohne „Anlieger frei", ``hgv == NO`` nur
    über 3,5 t und nicht auf Servicestraßen, ``road_access == NO``. Ein Eintrag: ``von``/``bis`` (Index in
    die Koordinaten), ``klasse``, ``wert`` (Grenze bzw. OSM-Wert).
    """
    vp = vehicle_params or {}
    out: list[dict[str, Any]] = []
    if HOEHE in klassen and "max_height_m" in vp:
        for a, b, wert in _intervalle(details.get("max_height")):
            h = _zahl(wert)
            if h is not None and h < vp["max_height_m"]:
                out.append({"von": a, "bis": b, "klasse": HOEHE, "wert": h})
    if GEWICHT in klassen and "max_weight_t" in vp:
        for a, b, wert in _intervalle(details.get("max_weight")):
            t = _zahl(wert)
            if t is None or t >= vp["max_weight_t"]:
                continue
            if _ausnahme_an(details.get("max_weight_except"), a, b) == "DESTINATION":
                continue
            out.append({"von": a, "bis": b, "klasse": GEWICHT, "wert": t})
    if ACHSLAST in klassen and "max_axle_load_t" in vp:
        for a, b, wert in _intervalle(details.get("max_axle_load")):
            t = _zahl(wert)
            if t is not None and t < vp["max_axle_load_t"]:
                out.append({"von": a, "bis": b, "klasse": ACHSLAST, "wert": t})
    if LKW in klassen and durchfahrtsverbote_svc.ist_lkw(vp.get("max_weight_t")):
        for a, b, wert in _intervalle(details.get("hgv")):
            if _gross(wert) == "NO":
                out += [
                    {"von": von, "bis": bis, "klasse": LKW, "wert": "no"}
                    for von, bis in _ohne_service(details.get("road_class"), a, b)
                ]
    if ZUFAHRT in klassen:
        for a, b, wert in _intervalle(details.get("road_access")):
            if _gross(wert) == "NO":
                out.append({"von": a, "bis": b, "klasse": ZUFAHRT, "wert": "no"})
    out.sort(key=lambda e: (e["von"], e["bis"]))
    return out


def _kreis(lon: float, lat: float, radius_m: float = KREIS_M) -> dict[str, Any]:
    dlat = radius_m / 110_540
    dlon = radius_m / (111_320 * max(0.01, math.cos(math.radians(lat))))
    ring = [
        [
            round(lon + dlon * math.cos(2 * math.pi * i / _KREIS_ECKEN), 7),
            round(lat + dlat * math.sin(2 * math.pi * i / _KREIS_ECKEN), 7),
        ]
        for i in range(_KREIS_ECKEN)
    ]
    ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [ring]}


def korridor(coords: list, abschnitte: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Freigabeflächen für die gebrochenen ``abschnitte`` eines Weges.

    Je Teilstück (zwei aufeinanderfolgende Koordinaten) ein Kreis um seine
    Mitte. Die Kante, zu der das Teilstück gehört, schneidet ihn, eine Kante,
    die nur am Knoten anschließt, nicht. Doppelte Teilstücke einmal.
    """
    gesehen: set[int] = set()
    out: list[dict[str, Any]] = []
    for ab in abschnitte:
        for i in range(max(0, ab["von"]), min(ab["bis"], len(coords) - 1)):
            if i in gesehen:
                continue
            gesehen.add(i)
            (lon1, lat1, *_), (lon2, lat2, *_) = coords[i], coords[i + 1]
            out.append(_kreis((lon1 + lon2) / 2, (lat1 + lat2) / 2))
            if len(out) >= MAX_KREISE:
                return out
    return out


def punkt(coords: list, index: int) -> dict[str, float] | None:
    if not coords:
        return None
    lon, lat, *_ = coords[max(0, min(index, len(coords) - 1))]
    return {"lat": round(float(lat), 6), "lon": round(float(lon), 6)}


def _komma(z: float, stellen: int = 1) -> str:
    return f"{z:.{stellen}f}".replace(".", ",")


def ursache_text(klasse: str, wert: Any, vehicle_params: dict[str, Any] | None) -> str:
    """Satzteil nach „jede Zufahrt führt …"."""
    vp = vehicle_params or {}
    if klasse == HOEHE:
        grenze = f" von {_komma(wert, 2)} m" if isinstance(wert, (int, float)) else ""
        return f"unter einer Durchfahrtshöhe{grenze} durch (Verband {_komma(vp.get('max_height_m', 0), 2)} m)"
    if klasse == GEWICHT:
        grenze = f" von {_komma(wert)} t" if isinstance(wert, (int, float)) else ""
        return f"über eine Gewichtsgrenze{grenze} ohne „Anlieger frei“ (Verband {_komma(vp.get('max_weight_t', 0))} t)"
    if klasse == ACHSLAST:
        grenze = f" von {_komma(wert)} t" if isinstance(wert, (int, float)) else ""
        return f"über eine Achslastgrenze{grenze} (Verband {_komma(vp.get('max_axle_load_t', 0))} t)"
    if klasse == LKW:
        return "durch ein Lkw-Verbot (Verband über 3,5 t)"
    if klasse == ZUFAHRT:
        return "über eine Straße mit Zufahrtsverbot"
    if klasse == GEBIET:
        return "aus dem Kartengebiet der Organisation hinaus"
    return "über mehrere Sperren zugleich"
