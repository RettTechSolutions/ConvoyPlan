"""Zwei Routen zu einer verbinden: der gemeinsame Teil des Stamms und das Stück einer Gruppe.

Rein. Eine Teilung darf nicht an einem fremden Dienst hängen, deshalb wird beim Teilen nicht
neu geroutet. Alles, was an der Route nach Metern sortiert ist, wird vorn abgeschnitten und
hinten um den Schnitt verschoben. ``None`` bleibt ``None``: Fehlt eine Liste auf einer der
beiden Seiten, ist sie für das Ganze nicht ermittelt.
"""

from typing import Any

from app.services import faehre, route_steps

_LISTEN = ("durchfahrtshoehen", "gewichtsgrenzen", "durchfahrtsverbote", "linksabbieger")
_SUCHEN = ("bruecken", "baustellen")
_ANGEKOMMEN = 4  # GraphHopper FINISH


def _geschnitten(coords: list[list[float]], schnitt_m: float) -> tuple[list[list[float]], float]:
    """Die Linie bis *schnitt_m* und ihre Länge."""
    along = route_steps.cumulative_m(coords)
    if schnitt_m >= along[-1]:
        return list(coords), along[-1]
    n = next(i for i, m in enumerate(along) if m > schnitt_m)
    laenge = along[n] - along[n - 1]
    t = (schnitt_m - along[n - 1]) / laenge if laenge else 0.0
    a, b = coords[n - 1], coords[n]
    return [*coords[:n], [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]], schnitt_m


def _verschoben(e: dict[str, Any], um: float) -> dict[str, Any]:
    neu = dict(e)
    for feld in ("m", "von_m", "bis_m"):
        if neu.get(feld) is not None:
            neu[feld] = round(neu[feld] + um)
    if neu.get("km") is not None:
        neu["km"] = round(neu["km"] + um / 1000, 1)
    return neu


def _meter(e: dict[str, Any]) -> float:
    m = e.get("m", e.get("von_m"))
    return float(m) if m is not None else float(e.get("km") or 0) * 1000


def _liste(vorn: list | None, hinten: list | None, schnitt: float) -> list | None:
    if vorn is None or hinten is None:
        return None
    return [e for e in vorn if _meter(e) < schnitt] + [_verschoben(e, schnitt) for e in hinten]


def _suche(vorn: dict | None, hinten: dict | None, schnitt: float) -> dict | None:
    if vorn is None or hinten is None:
        return None
    # Sonstige Angaben (Prüfzeitpunkt, Ausfälle) von der Gruppe: Ihr Stück liegt voraus.
    return {**hinten, "eintraege": _liste(vorn.get("eintraege") or [], hinten.get("eintraege") or [], schnitt)}


def _kanaele(vorn: list | None, hinten: list | None, schnitt: float) -> list | None:
    if vorn is None or hinten is None:
        return None
    davor = [e for e in vorn if _meter(e) < schnitt]
    # Die Gruppe meldet sich an ihrem Start an — in dem Bereich, in dem sie schon ist.
    offen = davor[-1] if davor and davor[-1].get("typ") == "anmelden" else None
    if offen and hinten and hinten[0].get("typ") == "anmelden" and (
        hinten[0].get("leitstelle_id") == offen.get("leitstelle_id")
    ):
        hinten = hinten[1:]
    return davor + [_verschoben(e, schnitt) for e in hinten]


def _anweisungen(vorn: list | None, hinten: list | None, schnitt: float, ids: dict[str, str]) -> list | None:
    if vorn is None or hinten is None or any(a.get("m") is None for a in [*vorn, *hinten]):
        return None
    aus = []
    for a in vorn:
        # Mit Toleranz: Die Anweisung „Wegpunkt erreicht“ liegt genau auf dem Schnitt.
        if a["m"] > schnitt + 1 or a.get("sign") == _ANGEKOMMEN:
            break
        a = dict(a)
        if a.get("waypoint_id"):
            a["waypoint_id"] = ids.get(a["waypoint_id"], a["waypoint_id"])
        aus.append(a)
        if a.get("waypoint_id") and a["m"] >= schnitt - 1:
            break
    return aus + [_verschoben(a, schnitt) for a in hinten]


def verbinden(
    vorn: Any, vorn_coords: list[list[float]], schnitt_m: float,
    hinten: Any, hinten_coords: list[list[float]], ids: dict[str, str],
) -> dict[str, Any]:
    """Die Werte der verbundenen Route (Felder von ``Route``, dazu ``coords``).

    *ids*: Wegpunkt des Stamms → seine Kopie an der Gruppe."""
    stueck, schnitt = _geschnitten(vorn_coords, schnitt_m)
    gesamt = route_steps.cumulative_m(vorn_coords)[-1]
    faehren = vorn.faehren or []
    achse = faehre.Zeitachse(
        gesamt, max(0.0, (vorn.duration_s or 0) - faehre.dauer_gesamt_s(faehren)), faehren
    )
    anteil = schnitt / gesamt if gesamt else 0.0
    werte: dict[str, Any] = {
        "coords": [*stueck, *hinten_coords],
        "distance_m": round((vorn.distance_m or 0) * anteil + (hinten.distance_m or 0)),
        "duration_s": round(achse.reisezeit(schnitt) + (hinten.duration_s or 0)),
        "routing_params": hinten.routing_params,
        "gpx_data": None,
        "instructions": _anweisungen(vorn.instructions, hinten.instructions, schnitt, ids),
        "faehren": _liste(vorn.faehren, hinten.faehren, schnitt),
        "kanalwechsel": _kanaele(vorn.kanalwechsel, hinten.kanalwechsel, schnitt),
        "schnellstrassen": None if vorn.schnellstrassen is None or hinten.schnellstrassen is None else [
            *([von, min(bis, schnitt)] for von, bis in vorn.schnellstrassen if von < schnitt),
            *([von + schnitt, bis + schnitt] for von, bis in hinten.schnellstrassen),
        ],
    }
    for name in _LISTEN:
        werte[name] = _liste(getattr(vorn, name), getattr(hinten, name), schnitt)
    for name in _SUCHEN:
        werte[name] = _suche(getattr(vorn, name), getattr(hinten, name), schnitt)
    return werte
