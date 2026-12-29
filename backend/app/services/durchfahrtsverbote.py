"""Lkw-Verbote und Zufahrtsbeschränkungen entlang der Route — gemieden beim Routing, gezeigt danach.

Geroutet wird mit dem Profil ``car``. Bis 2026-12 kannte der Graph weder ``hgv``
noch ``road_access``: ein 12-Tonner fuhr wie ein Pkw mit Höhen- und
Gewichtssperre. Gemeldet bei einer Sammeltour im Oberland: die TÖL 5 zwischen
Penzberg und Gaißach (``hgv=no``) und An der Osterleite in Bad Tölz
(``hgv=no``, zweimal befahren), dazu die Altstadt von Murnau über die
Lederergasse (``motor_vehicle=destination``).

Zwei Encoded Values, zwei Regeln (``routing._zufahrtsregeln``):

- **``hgv``** (Zeichen 253, OSM ``hgv``, auch ``hgv:conditional=… @ (weight>3.5)``)
  gilt nur, wenn das schwerste Fahrzeug im Verband über **3,5 t** wiegt — das
  ist die Grenze des Verkehrszeichens und die, nach der OSM ``hgv`` versteht.
  ``no`` sperrt — außer auf Servicestraßen, dort wird nur stark gemieden: am
  Fähranleger ist das die Pkw-Spur, und die Lkw-Spur daneben (``motorcar=no``)
  kennt das Profil ``car`` nicht. ``destination``/``delivery``/``agricultural`` wird stark
  gemieden (wie „Anlieger frei" beim Gewicht: liegt ein Ziel dahinter, gibt es
  sonst keine Route), ``discouraged`` leicht. Ohne Fahrzeuggewicht wird nach
  ``hgv`` nicht gemieden — die Liste sagt dann ``unbekannt``.
- **``road_access``** (``motorcar``/``motor_vehicle``/``vehicle``/``access``,
  so liest GraphHopper ihn für ``car``) gilt für jeden Verband: ein Konvoi ist
  weder Anlieger noch Lieferverkehr. Alles außer ``yes``/``other`` wird stark
  gemieden, ``no`` sperrt.

Gemieden heißt: die Route kann trotzdem hindurchführen. Dann steht die Stelle
hier mit ``stufe="betroffen"`` — meist die Zufahrt zu einem Wegpunkt, der in so
einem Bereich liegt.
"""

from __future__ import annotations

from typing import Any

from app.services import route_steps as route_steps_svc

# Über dieser Gesamtmasse gilt ein Lkw-Verbot (Zeichen 253: „zulässige
# Gesamtmasse über 3,5 t"). Ein MTW mit 3,5 t ist kein Lkw.
LKW_AB_T = 3.5

# Werte von GraphHoppers ``Hgv`` (10.2), die eine Einschränkung sind. MISSING,
# YES und DESIGNATED stehen nicht in der Liste.
HGV_WERTE = ("no", "destination", "delivery", "agricultural", "discouraged")
# Werte von ``RoadAccess`` (10.2) außer YES und OTHER.
ZUFAHRT_WERTE = ("no", "destination", "customers", "delivery", "forestry", "agricultural", "private")

TEXTE = {
    "lkw": {
        "no": "Lkw-Verbot",
        "destination": "Lkw-Verbot, Anlieger frei",
        "delivery": "Lkw-Verbot, Lieferverkehr frei",
        "agricultural": "Lkw-Verbot, Landwirtschaft frei",
        "discouraged": "Für Lkw nicht empfohlen",
    },
    "zufahrt": {
        "no": "Durchfahrt verboten",
        "destination": "Nur Anlieger",
        "customers": "Nur Kunden",
        "delivery": "Nur Lieferverkehr",
        "forestry": "Nur Forstverkehr",
        "agricultural": "Nur Landwirtschaft",
        "private": "Privatweg",
    },
}


def ist_lkw(gewicht_t: float | None) -> bool | None:
    """Gilt ein Lkw-Verbot für den Verband? ``None``: kein Fahrzeuggewicht erfasst."""
    if gewicht_t is None:
        return None
    return gewicht_t > LKW_AB_T


def text(art: str, wert: str) -> str:
    return TEXTE.get(art, {}).get(wert, wert)


def _stufe(art: str, lkw: bool | None) -> str:
    """``betroffen`` | ``unbekannt`` | ``frei``.

    Eine Zufahrtsbeschränkung gilt für jedes Kraftfahrzeug. Ein Lkw-Verbot nur
    über 3,5 t — ohne Gewicht wissen wir es nicht.
    """
    if art == "zufahrt" or lkw is True:
        return "betroffen"
    if lkw is None:
        return "unbekannt"
    return "frei"


def _eintraege(details: list, coords: list, art: str, werte: tuple[str, ...], lkw: bool | None) -> list[dict[str, Any]]:
    if not details or len(coords) < 2:
        return []
    along = route_steps_svc.cumulative_m(coords)
    letzter = len(coords) - 1
    out: list[dict[str, Any]] = []
    for eintrag in details:
        try:
            von, bis, wert = int(eintrag[0]), int(eintrag[1]), eintrag[2]
        except (TypeError, ValueError, IndexError):
            continue
        wert = str(wert).lower() if wert is not None else ""
        if wert not in werte:
            continue
        von = max(0, min(von, letzter))
        bis = max(von, min(bis, letzter))
        out.append({
            "km": round(along[von] / 1000, 1),
            "m": round(along[von]),
            "lat": coords[von][1],
            "lon": coords[von][0],
            "laenge_m": round(along[bis] - along[von]),
            "linie": route_steps_svc.abschnitt(coords, von, bis),
            "art": art,
            "wert": wert,
            "stufe": _stufe(art, lkw),
        })
    return out


def verbote(
    hgv_details: list,
    road_access_details: list,
    coords: list,
    gewicht_t: float | None,
) -> list[dict[str, Any]]:
    """Lkw-Verbote und Zufahrtsbeschränkungen in Fahrtrichtung.

    ``hgv_details``/``road_access_details`` sind GraphHoppers Path-Details
    (``[von, bis, wert]``, Indizes in ``coords``). ``gewicht_t`` ist das schwerste
    Fahrzeug — dieselbe Zahl, nach der beim Routing entschieden wurde.
    """
    lkw = ist_lkw(gewicht_t)
    liste = [
        *_eintraege(hgv_details, coords, "lkw", HGV_WERTE, lkw),
        *_eintraege(road_access_details, coords, "zufahrt", ZUFAHRT_WERTE, lkw),
    ]
    return sorted(liste, key=lambda e: (e["m"], e["art"] != "lkw"))


def hinweispflichtig(eintraege: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Was in den Marschbefehl gehört: alles außer ``frei``."""
    return [e for e in eintraege if e.get("stufe") != "frei"]
