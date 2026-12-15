"""Linksabbiegen über Gegenverkehr: erkannt nach der Berechnung, gemieden auf Wunsch.

Gemeldet bei einer Sammeltour in Fuchstal: die Route bog bei Römerkessel von der
St 2055 links über die Gegenfahrbahn auf die B 17. Über Bahnhofstraße und LL 6
hätte der Verband am Kreuz über eine Rampe einfädeln können. Das Routing hatte
nicht falsch gerechnet (Römerkessel ist 1,5 km kürzer), es kennt das
Linksabbiegen nur nicht als Problem — ein Verband reißt dort ab.

Warum nicht GraphHoppers ``turn_penalty`` (ab 11.0): dort sind nur Enum-Werte
erlaubt, ``road_class_link`` nicht, und eine Rampe hat dieselbe ``road_class``
wie ihre Straße. Mit Strafe nahm die Route das Kreuz deshalb *seltener*
(Spec ``docs/superpowers/specs/2026-12-15-linksabbieger-design.md``).

Erkannt wird eine Anweisung mit ``sign`` −2 (links) oder −3 (scharf links) an
Index *i*, wenn die Kante **ab** *i* ``primary``/``trunk`` und keine Rampe ist
und die Kante **bis** *i* weder Hauptstraße noch Rampe. ``road_class`` und
``road_class_link`` sind GraphHoppers Path-Details (``[von, bis, wert]``); beide
gibt es in jedem 10.2-Graphen.

Ampeln kennt der Graph nicht: eine Kreuzung mit Ampel wird ebenfalls gemeldet.

Gemieden wird in ``routing._payload``: je Punkt ein Kreis von ``RADIUS_M``, darin
``priority`` × ``FAKTOR`` für Kanten, die keine Hauptstraße sind — die Zufahrt
aus der Nebenstraße, also auch geradeaus und rechts. Gemessen an Römerkessel:
0,05 und 0,1 reichten nicht, 0,01 schon. Nie 0, damit ein Wegpunkt dort
erreichbar bleibt; ≤ 1, damit die Landmarks stimmen.

Die Texte stehen zweimal: ``text()`` und ``$lib/route/linksabbieger.ts``.
"""

from __future__ import annotations

import math
from typing import Any

from app.services import route_steps as route_steps_svc

RADIUS_M = 60
FAKTOR = "0.01"
MAX_PUNKTE = 50
ZUSAMMEN_M = 30

LINKS = (-2, -3)
HAUPTSTRASSE = {"primary", "trunk"}
KEIN_EINBIEGEN_VON = {"primary", "trunk", "motorway"}


def abstand_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _segmente(details: Any) -> list[tuple[int, int, Any]]:
    out = []
    for d in details or []:
        try:
            out.append((int(d[0]), int(d[1]), d[2]))
        except (TypeError, ValueError, IndexError):
            continue
    return out


def _ab(segmente: list, i: int) -> Any:
    """Wert der Kante, die an Index ``i`` beginnt."""
    return next((w for von, bis, w in segmente if von <= i < bis), None)


def _bis(segmente: list, i: int) -> Any:
    """Wert der Kante, die an Index ``i`` endet."""
    return next((w for von, bis, w in segmente if von < i <= bis), None)


def _strasse(ins: dict | None) -> str:
    if not ins:
        return ""
    return str(ins.get("street_ref") or ins.get("street_name") or "")


def finden(
    instructions: list[dict],
    road_class: list,
    road_class_link: list,
    coords: list[list[float]],
    gemieden: list[dict],
) -> list[dict[str, Any]]:
    """Stellen, an denen die Route links über den Gegenverkehr auf eine Hauptstraße biegt.

    ``instructions`` sind GraphHoppers rohe Anweisungen (mit ``interval``).
    ``gemieden`` sind die am Konvoi gespeicherten Punkte: liegt eine Stelle
    höchstens ``RADIUS_M`` davon, ließ sie sich nicht umfahren.
    """
    klassen = _segmente(road_class)
    links = _segmente(road_class_link)
    if not klassen or len(coords) < 2:
        return []
    along = route_steps_svc.cumulative_m(coords)
    letzter = len(coords) - 1
    out: list[dict[str, Any]] = []
    for n, ins in enumerate(instructions or []):
        try:
            sign = int(ins.get("sign"))
            i = int(ins["interval"][0])
        except (TypeError, ValueError, KeyError, IndexError):
            continue
        if sign not in LINKS or not 0 < i <= letzter:
            continue
        nach, vor = _ab(klassen, i), _bis(klassen, i)
        if not isinstance(nach, str) or not isinstance(vor, str):
            continue
        if nach.lower() not in HAUPTSTRASSE or vor.lower() in KEIN_EINBIEGEN_VON:
            continue
        if _ab(links, i) is True or _bis(links, i) is True:
            continue
        lon, lat = coords[i][0], coords[i][1]
        nicht_umfahrbar = any(
            abstand_m(lat, lon, float(p["lat"]), float(p["lon"])) <= RADIUS_M for p in gemieden or []
        )
        out.append({
            "km": round(along[i] / 1000, 1),
            "m": round(along[i]),
            "lat": lat,
            "lon": lon,
            "strasse": _strasse(ins),
            "von_strasse": _strasse(instructions[n - 1] if n > 0 else None),
            "stufe": "nicht_umfahrbar" if nicht_umfahrbar else "offen",
        })
    return sorted(out, key=lambda e: e["m"])


def text(e: dict) -> str:
    strasse = (e.get("strasse") or "").strip()
    return f"Linksabbiegen über Gegenverkehr auf {strasse}" if strasse else "Linksabbiegen über Gegenverkehr"


def zusammenlegen(punkte: list[dict]) -> list[dict]:
    """Punkte, die höchstens ``ZUSAMMEN_M`` neben einem früheren liegen, fallen weg."""
    out: list[dict] = []
    for p in punkte:
        if not any(abstand_m(p["lat"], p["lon"], q["lat"], q["lon"]) <= ZUSAMMEN_M for q in out):
            out.append(p)
    return out
