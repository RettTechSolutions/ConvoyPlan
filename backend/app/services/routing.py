import asyncio
import logging
import re
from dataclasses import dataclass, field
from math import asin, cos, pi, radians, sin, sqrt
from typing import Any, Iterable

import httpx
from httpx import ReadTimeout, Timeout

from app.config import settings
from app.services import durchfahrtsverbote as durchfahrtsverbote_svc
from app.services import linksabbieger as linksabbieger_svc
from app.services import route_steps as route_steps_svc
from app.services import zufahrt as zufahrt_svc
from app.services.kartengebiet import AREA_ID

logger = logging.getLogger(__name__)


class RoutingOutOfBoundsError(ValueError):
    """A start-, waypoint- or end point lies outside the loaded map area.

    GraphHopper hält aus Ressourcengründen nur ein OSM-Extract vor — per
    Voreinstellung DACH (DE, AT, CH, LI), konfigurierbar über
    ``OSM_DOWNLOAD_URL``. Liegt ein Punkt außerhalb dieser Bounding-Box, lehnt
    GraphHopper die Anfrage mit „Point N is out of bounds/range" ab. Wir fangen
    das ab, um im Frontend eine verständliche Meldung statt der rohen
    Koordinaten zu zeigen.

    ``point_index`` ist der 0-basierte Index aus der GraphHopper-Meldung
    (0 = Start, letzter = Ziel, dazwischen = Wegpunkte) — soweit ermittelbar.
    """

    def __init__(self, point_index: int | None = None) -> None:
        self.point_index = point_index
        super().__init__("Point outside covered map area")

URBAN_ROAD_CLASSES = {"residential", "living_street", "service"}
URBAN_SPEED_THRESHOLD_KMH = 50  # posted limit ≤ this → innerorts

# Three simple modes:
#   standard  — avoids built-up areas where possible and prefers the
#               best-developed road available (Autobahn/B-Straße before
#               Kreisstraße before Ortsdurchfahrt)
#   schnell   — fastest route, GraphHopper default weighting
#   kuerzeste — shortest route by distance
# Legacy values from older convoys are mapped onto the new modes.
_LEGACY_PREFERENCES = {
    "bundesstrasse": "standard",
    "landstrasse": "standard",
}

_PRIORITY_RULES: dict[str, list[dict[str, str]]] = {
    "schnell": [],
    "kuerzeste": [],
    "standard": [
        # Prefer well-developed roads: mild penalty for Kreisstraßen so
        # PRIMARY/SECONDARY win when roughly comparable, but TERTIARY stays
        # usable as a connector.
        {"if": "road_class == TERTIARY", "multiply_by": "0.6"},
        # Avoid built-up areas: penalise residential streets, but not so hard
        # that the router detours via unclassified/track roads instead — many
        # B roads pass through town centres tagged residential in OSM.
        {"if": "road_class == RESIDENTIAL || road_class == LIVING_STREET", "multiply_by": "0.3"},
        # Convoy-unsuitable road classes must always be more expensive than
        # any penalised main road, otherwise they become cheap workarounds.
        {"if": "road_class == UNCLASSIFIED", "multiply_by": "0.25"},
        {"if": "road_class == SERVICE", "multiply_by": "0.1"},
        {"if": "road_class == TRACK", "multiply_by": "0.01"},
    ],
}

# Cost per km added to the edge weight ("kuerzeste" mode). GraphHopper's
# default is ~70; a high value makes distance dominate travel time so the
# route approximates the shortest path without using footpath-grade roads.
_SHORTEST_DISTANCE_INFLUENCE = 300


def _haversine_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    R = 6_371_000  # mean Earth radius in metres
    dlon, dlat = radians(lon2 - lon1), radians(lat2 - lat1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * R * asin(sqrt(a))


def _segment_dist_m(coords: list, from_i: int, to_i: int) -> float:
    return sum(
        _haversine_m(coords[i][0], coords[i][1], coords[i + 1][0], coords[i + 1][1])
        for i in range(from_i, to_i)
    )


def convoy_duration_s(
    distance_m: int,
    coords: list,
    road_class_details: list,
    speed_urban_kmh: int,
    speed_rural_kmh: int,
    max_speed_details: list | None = None,
    ohne: list[tuple[int, int]] | None = None,
) -> int:
    """Calculate convoy travel time using posted speed limits (preferred) or road class.

    ``ohne``: Koordinaten-Bereiche, die nicht gefahren werden — Fähren
    (``services/faehre.py``). Ihre Dauer kommt von dort, als Reisezeit ohne
    Lenkzeit; hier zählten sie sonst als Landstraße mit Tempo außerorts.
    """
    speed_urban_kmh = max(1, speed_urban_kmh)
    speed_rural_kmh = max(1, speed_rural_kmh)

    n_coords = len(coords)
    has_details = (road_class_details or max_speed_details) and n_coords >= 2

    if has_details:
        # Build per-segment urban flag (None = unknown) for each coord-pair index.
        n_segs = n_coords - 1
        is_urban: list[bool | None] = [None] * n_segs

        # First pass: road_class (coarse baseline)
        for from_i, to_i, rc in (road_class_details or []):
            urban = rc.lower() in URBAN_ROAD_CLASSES
            for i in range(from_i, min(to_i, n_segs)):
                is_urban[i] = urban

        # Second pass: max_speed overrides (accurate innerorts/außerorts detection).
        # GraphHopper may return numeric values (e.g. 50) or country-specific
        # string designations (e.g. "DE:urban", "DE:rural") — handle both.
        for from_i, to_i, ms in (max_speed_details or []):
            if ms is None:
                continue
            if isinstance(ms, str):
                try:
                    ms_val = float(ms)
                    urban = ms_val <= URBAN_SPEED_THRESHOLD_KMH
                except ValueError:
                    low = ms.lower()
                    if any(k in low for k in ("urban", "living_street", "walk")):
                        urban = True
                    elif any(k in low for k in ("rural", "motorway", "trunk")):
                        urban = False
                    else:
                        continue
            else:
                urban = ms <= URBAN_SPEED_THRESHOLD_KMH
            for i in range(from_i, min(to_i, n_segs)):
                is_urban[i] = urban

        auf_see = [False] * n_segs
        for from_i, to_i in ohne or []:
            for i in range(from_i, min(to_i, n_segs)):
                auf_see[i] = True

        urban_dist = 0.0
        nonurban_dist = 0.0
        unknown_dist = 0.0
        for i in range(n_segs):
            if auf_see[i]:
                continue
            d = _haversine_m(coords[i][0], coords[i][1], coords[i + 1][0], coords[i + 1][1])
            flag = is_urban[i]
            if flag is True:
                urban_dist += d
            elif flag is False:
                nonurban_dist += d
            else:
                unknown_dist += d

        # Distribute unknown segments with the 30/70 urban/rural fallback split
        urban_dist += 0.3 * unknown_dist
        nonurban_dist += 0.7 * unknown_dist

        h = urban_dist / 1000 / speed_urban_kmh + nonurban_dist / 1000 / speed_rural_kmh
    else:
        # No geometry details — fixed 70/30 split
        avg_speed = 0.7 * speed_rural_kmh + 0.3 * speed_urban_kmh
        see_m = sum(_segment_dist_m(coords, a, b) for a, b in ohne or []) if n_coords >= 2 else 0.0
        h = max(0.0, distance_m - see_m) / 1000 / avg_speed
    return max(1, int(h * 3600))


def verbandsgrenzen(fahrzeuge: Iterable[Any]) -> dict[str, float]:
    """Höhe, Gewicht und Achslast, mit denen gesperrt wird: das jeweils größte im Verband.

    ``max_height_m`` aus ``height_cm``, ``max_weight_t`` aus ``weight_kg``,
    ``max_axle_load_t`` aus ``axle_load_kg``. Die Breite steht bewusst nicht hier:
    nach ihr sperrt der Graph nicht, sie prüft ``services/baustellen.py``. Ein Schlüssel fehlt, wenn kein
    Fahrzeug die Angabe hat — dann wird danach nicht gesperrt.
    """
    liste = list(fahrzeuge)
    out: dict[str, float] = {}
    hoehen = [v.height_cm for v in liste if getattr(v, "height_cm", None)]
    if hoehen:
        out["max_height_m"] = max(hoehen) / 100
    gewichte = [v.weight_kg for v in liste if getattr(v, "weight_kg", None)]
    if gewichte:
        out["max_weight_t"] = round(max(gewichte) / 1000, 2)
    achslasten = [v.axle_load_kg for v in liste if getattr(v, "axle_load_kg", None)]
    if achslasten:
        out["max_axle_load_t"] = round(max(achslasten) / 1000, 2)
    return out


class RoutingNoConnectionError(ValueError):
    """GraphHopper findet zwischen den Punkten keine befahrbare Verbindung.

    Mit Höhen- oder Gewichtssperre im Custom Model heißt das meist: jeder Weg
    führt unter einer zu niedrigen Brücke durch oder über eine zu schwache.
    """


# „Anlieger frei" (max_weight_except=destination) wird nicht gesperrt, nur
# gemieden: liegt das Ziel hinter so einer Grenze, gäbe es sonst keine Route.
# Lieferverkehr und Forst sperren — ein Konvoi ist keins von beidem.
_ANLIEGER_FAKTOR = "0.05"


def _gewichtsregeln(gewicht_t: float) -> list[dict[str, str]]:
    return [
        {"if": f"max_weight < {gewicht_t} && max_weight_except != DESTINATION", "multiply_by": "0"},
        {"if": f"max_weight < {gewicht_t}", "multiply_by": _ANLIEGER_FAKTOR},
    ]


# Lkw-Verbote und Zufahrtsbeschränkungen (services/durchfahrtsverbote.py).
# Gemieden mit demselben Faktor wie „Anlieger frei" beim Gewicht: ein Ziel
# dahinter bleibt erreichbar. „Für Lkw nicht empfohlen" nur leicht.
_LKW_MEIDEN = "hgv == DESTINATION || hgv == DELIVERY || hgv == AGRICULTURAL"
_ZUFAHRT_MEIDEN = (
    "road_access == DESTINATION || road_access == CUSTOMERS || road_access == DELIVERY"
    " || road_access == FORESTRY || road_access == AGRICULTURAL || road_access == PRIVATE"
)
_LKW_NICHT_EMPFOHLEN_FAKTOR = "0.3"
# Lkw-Verbot auf einer Servicestraße: meist die Pkw-Spur vor Fähre, Grenze oder
# Mautstelle. Die Lkw-Spur daneben trägt ``motorcar=no`` und fehlt dem Profil
# ``car`` ganz; war die Pkw-Spur auch gesperrt, kam ein Lkw-Verband nicht auf die
# Fähre (Kamenari–Lepetane, 42 km um die Bucht). Gemieden, nicht gesperrt. Bei
# „standard" kommt der Faktor für SERVICE dazu; mit 0.05 gewann dort noch der
# Umweg (nachgestellt an GraphHopper 10.2 mit den echten OSM-Daten).
_LKW_SERVICE_FAKTOR = "0.1"


def _zufahrtsregeln(vehicle_params: dict[str, Any] | None) -> list[dict[str, str]]:
    """Zufahrt für jeden Verband, Lkw-Verbote nur über 3,5 t (``durchfahrtsverbote.ist_lkw``)."""
    return [r for _, r in _zufahrtsregeln_je_klasse(vehicle_params)]


def _zufahrtsregeln_je_klasse(vehicle_params: dict[str, Any] | None) -> list[tuple[str, dict[str, str]]]:
    regeln = [
        (zufahrt_svc.ZUFAHRT, {"if": "road_access == NO", "multiply_by": "0"}),
        (zufahrt_svc.ZUFAHRT, {"if": _ZUFAHRT_MEIDEN, "multiply_by": _ANLIEGER_FAKTOR}),
    ]
    if durchfahrtsverbote_svc.ist_lkw((vehicle_params or {}).get("max_weight_t")):
        regeln += [
            (zufahrt_svc.LKW, {"if": "hgv == NO && road_class != SERVICE", "multiply_by": "0"}),
            (zufahrt_svc.LKW, {"if": "hgv == NO && road_class == SERVICE", "multiply_by": _LKW_SERVICE_FAKTOR}),
            (zufahrt_svc.LKW, {"if": _LKW_MEIDEN, "multiply_by": _ANLIEGER_FAKTOR}),
            (zufahrt_svc.LKW, {"if": "hgv == DISCOURAGED", "multiply_by": _LKW_NICHT_EMPFOHLEN_FAKTOR}),
        ]
    return regeln


AUSNAHME_ID = "ausnahme"
MEIDEN_ID = "kreuzung"


def _kreis(lat: float, lon: float, ecken: int = 16) -> dict:
    """Kreis von ``linksabbieger.RADIUS_M`` um den Punkt, als GeoJSON-Polygon."""
    r = linksabbieger_svc.RADIUS_M
    dlat = r / 110_540
    dlon = r / (111_320 * cos(radians(lat)))
    ring = [
        [lon + dlon * cos(2 * pi * i / ecken), lat + dlat * sin(2 * pi * i / ecken)]
        for i in range(ecken)
    ]
    return {"type": "Polygon", "coordinates": [[*ring, ring[0]]]}


def _payload(
    points: list[dict[str, float]],
    vehicle_params: dict[str, Any] | None,
    road_preference: str,
    mit_gewicht: bool,
    mit_faehre: bool = True,
    gebiet: list[dict] | None = None,
    mit_zufahrt: bool = True,
    ohne: frozenset[str] = frozenset(),
    ausnahmen: list[dict] | None = None,
    meiden: list[dict] | None = None,
) -> dict[str, Any]:
    """``ohne``: Sperrklassen (``zufahrt.HOEHE`` …), die weggelassen werden —
    nur für die Diagnose (``diagnose``). ``ausnahmen``: Flächen (GeoJSON), in
    denen die ausnahmefähigen Sperren nur gemieden werden — die Zufahrt zu einem
    Punkt mit Sondergenehmigung (``zufahrt.korridor``). ``meiden``: gemiedene
    Kreuzungen (``lat``, ``lon``, services/linksabbieger.py)."""
    # road_class_link: Linksabbieger auf Hauptstraßen erkennen, Rampen
    # ausnehmen (services/linksabbieger.py). In jedem 10.2-Graphen vorhanden.
    details = ["road_class", "road_class_link", "max_speed", "max_height"]
    if mit_zufahrt:
        # Lkw-Verbote und Zufahrtsbeschränkungen als Hinweis
        # (services/durchfahrtsverbote.py), gemieden unten im Custom Model.
        details += ["hgv", "road_access"]
    if mit_faehre:
        # Fähren erkennen und ihre Dauer (aus dem OSM-Tag `duration`) nehmen —
        # services/faehre.py. `time` ist GraphHoppers Pkw-Zeit je Kante und wird
        # nur für die Fährkanten gelesen.
        details += ["road_environment", "time"]
    if mit_gewicht:
        # Gewichts- und Achslastgrenzen als Hinweis (services/gewichtsgrenzen.py),
        # gesperrt wird wie bei der Höhe im Custom Model.
        details += ["max_weight", "max_weight_except", "max_axle_load"]
    payload: dict[str, Any] = {
        "points": [[p["lon"], p["lat"]] for p in points],
        "profile": "car",
        # Abbiegehinweise fürs Roadbook (services/roadbook.py). Gespeichert
        # wird nur, was der Ausdruck braucht — siehe compact_instructions().
        "instructions": True,
        "locale": "de",
        "points_encoded": False,
        # max_height: Höhenbeschränkungen entlang der Route als Hinweis
        # (services/durchfahrtshoehe.py) — gesperrt wird unten im Custom Model.
        "details": details,
    }

    priority_rules = list(_PRIORITY_RULES[road_preference])
    # Jede Regel mit ihrer Sperrklasse: die Diagnose lässt einzelne weg, die
    # Ausnahme hebt die harten der ausnahmefähigen in ihren Flächen auf.
    regeln: list[tuple[str, dict[str, str]]] = []
    vp = vehicle_params or {}
    if "max_height_m" in vp:
        regeln.append((zufahrt_svc.HOEHE, {"if": f"max_height < {vp['max_height_m']}", "multiply_by": "0"}))
    if mit_gewicht and "max_weight_t" in vp:
        regeln += [(zufahrt_svc.GEWICHT, r) for r in _gewichtsregeln(vp["max_weight_t"])]
    if mit_gewicht and "max_axle_load_t" in vp:
        # Achslast kennt keine Ausnahme im Graphen — gesperrt wird immer.
        regeln.append((zufahrt_svc.ACHSLAST, {"if": f"max_axle_load < {vp['max_axle_load_t']}", "multiply_by": "0"}))
    if mit_zufahrt:
        regeln += _zufahrtsregeln_je_klasse(vehicle_params)

    area_features: list[dict[str, Any]] = []
    ausnahme_ids = [f"{AUSNAHME_ID}_{i}" for i in range(len(ausnahmen or []))]
    ausserhalb = " && ".join(f"!in_{i}" for i in ausnahme_ids)
    sperren: list[dict[str, str]] = []
    for klasse, regel in regeln:
        if klasse in ohne:
            continue
        if ausserhalb and klasse in zufahrt_svc.AUSNAHMEFAEHIG and regel["multiply_by"] == "0":
            # In der Fläche der Ausnahme: gemieden statt gesperrt, damit der
            # Weg hinein und hinaus der kürzeste bleibt und nichts anderes
            # die Freigabe nutzt. Beim Gewicht steht die Meidung schon da.
            sperren.append({"if": f"({regel['if']}) && {ausserhalb}", "multiply_by": "0"})
            if klasse != zufahrt_svc.GEWICHT:
                sperren.append({"if": regel["if"], "multiply_by": _ANLIEGER_FAKTOR})
        else:
            sperren.append(regel)

    custom_model: dict[str, Any] = {}
    if gebiet and zufahrt_svc.GEBIET not in ohne:
        # Kartengebiet der Organisation (services/kartengebiet.py): außerhalb
        # Priorität 0, die Route verlässt das Gebiet nicht. Hebt Gewichte nur
        # an und verträgt sich deshalb mit den Landmarks. Ein Feature je
        # Polygon (Festland, Inseln), außerhalb heißt: in keinem davon.
        ids = [AREA_ID if len(gebiet) == 1 else f"{AREA_ID}_{i}" for i in range(len(gebiet))]
        area_features += [
            {"type": "Feature", "id": i, "properties": {}, "geometry": g}
            for i, g in zip(ids, gebiet)
        ]
        sperren.insert(0, {"if": " && ".join(f"!in_{i}" for i in ids), "multiply_by": "0"})
    area_features += [
        {"type": "Feature", "id": i, "properties": {}, "geometry": g}
        for i, g in zip(ausnahme_ids, ausnahmen or [])
    ]
    for n, punkt in enumerate(meiden or []):
        # Gemiedene Kreuzungen (services/linksabbieger.py): die Zufahrt aus der
        # Nebenstraße wird verteuert, nie gesperrt, und nur angehoben (Landmarks).
        fid = f"{MEIDEN_ID}_{n}"
        area_features.append(
            {"type": "Feature", "id": fid, "properties": {}, "geometry": _kreis(punkt["lat"], punkt["lon"])}
        )
        sperren.append({
            "if": f"in_{fid} && road_class != PRIMARY && road_class != TRUNK && road_class != MOTORWAY",
            "multiply_by": linksabbieger_svc.FAKTOR,
        })
    if area_features:
        custom_model["areas"] = {"type": "FeatureCollection", "features": area_features}
    if sperren or priority_rules:
        custom_model["priority"] = [*sperren, *priority_rules]

    if road_preference == "kuerzeste":
        custom_model["distance_influence"] = _SHORTEST_DISTANCE_INFLUENCE
        # Die Landmarks (graphhopper/entrypoint.sh) sind mit der Zeitgewichtung
        # gerechnet; gegen ein Gewicht, in dem die Strecke dominiert, schätzen
        # sie so schlecht, dass die Suche mit ihnen langsamer wird als ohne
        # (gemessen auf Österreich: 6,2 s statt 5,0 s, 9,2 s statt 5,7 s).
        payload["lm.disable"] = True

    if custom_model:
        payload["custom_model"] = custom_model
        payload["ch.disable"] = True
    return payload


class RoutingTimeoutError(Exception):
    """GraphHopper ist erreichbar, hat aber nicht innerhalb der Frist geantwortet.

    Kein ValueError: der Rückfall in ``calculate_route`` (ohne Gewicht, ohne
    Fähre) hilft hier nicht, er stellte nur dieselbe lange Anfrage noch einmal.
    """


async def _anfrage(payload: dict[str, Any]) -> dict:
    # Verbinden darf nicht lange dauern — ein nicht erreichbarer Dienst soll
    # nicht erst nach Minuten auffallen. Nur das Warten auf die Antwort bekommt
    # die lange Frist.
    timeout = Timeout(settings.graphhopper_timeout_s, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(
                f"{settings.graphhopper_url}/route",
                json=payload,
            )
        except ReadTimeout as exc:
            raise RoutingTimeoutError(settings.graphhopper_timeout_s) from exc
        if not resp.is_success:
            try:
                detail = resp.json().get("message", resp.text)
            except Exception:
                detail = resp.text
            logger.warning("GraphHopper routing error (%s): %s", resp.status_code, detail)
            msg = str(detail)
            lower = msg.lower()
            # Punkt außerhalb der geladenen Kartendaten (Standard: DACH)
            # — GraphHopper: „Point N is out of bounds/range" bzw. „Cannot find
            # point N". Dedizierter Fehler für eine verständliche Frontend-Meldung.
            if "out of bounds" in lower or "out of range" in lower or "cannot find point" in lower:
                m = re.search(r"point\s+(\d+)", lower)
                raise RoutingOutOfBoundsError(int(m.group(1)) if m else None)
            if "connection between locations not found" in lower:
                raise RoutingNoConnectionError(msg[:300])
            raise ValueError(f"Routing service error ({resp.status_code}): {msg[:300]}")
        return resp.json()


async def calculate_route(
    points: list[dict[str, float]],
    vehicle_params: dict[str, Any] | None = None,
    road_preference: str = "schnell",
    gebiet: list[dict] | None = None,
    ausnahmen: list[int] | None = None,
    meiden: list[dict] | None = None,
) -> dict:
    """Call GraphHopper routing API and return route data with road_class details.

    ``gebiet``: Polygone (GeoJSON), die die Route nicht verlassen darf
    (``kartengebiet.Gebiet.routing``), None = uneingeschränkt.

    ``ausnahmen``: Indizes in ``points`` mit Sondergenehmigung. Erst wenn die
    Route ohne sie scheitert, wird für jeden die kürzeste Zufahrt freigegeben
    (``ausnahme_korridor``) — wer den Punkt regulär erreicht, braucht keine
    Ausnahme. ``ausnahmen_genutzt`` im Ergebnis nennt die, deren Freigabe
    nötig war.

    ``meiden``: am Konvoi gespeicherte Kreuzungen (``lat``, ``lon``), deren
    Zufahrt verteuert wird (services/linksabbieger.py). Nie gesperrt — die
    Diagnose einer fehlenden Verbindung braucht sie deshalb nicht."""
    road_preference = _LEGACY_PREFERENCES.get(road_preference, road_preference)
    if road_preference not in _PRIORITY_RULES:
        logger.warning("Unknown road_preference %r, falling back to 'schnell'", road_preference)
        road_preference = "schnell"

    # Ein Graph von vor max_weight/max_axle_load (Container noch nicht neu
    # gebaut, eigene GraphHopper-Instanz) lehnt jede Anfrage ab, die sie nennt.
    # Dann ohne Gewicht und Achslast routen statt gar nicht — die Liste bleibt
    # „nicht ermittelt".
    gewicht = True
    faehre = True
    zufahrt = True
    korridore: list[dict] = []
    genutzt: list[int] = []
    while True:
        try:
            data = await _anfrage(
                _payload(
                    points, vehicle_params, road_preference, gewicht, faehre, gebiet, zufahrt,
                    ausnahmen=korridore or None, meiden=meiden,
                )
            )
            break
        except RoutingOutOfBoundsError:
            raise
        except RoutingNoConnectionError as exc:
            if ausnahmen and not genutzt:
                ctx = _Kontext(points, vehicle_params, road_preference, gebiet, gewicht, zufahrt)
                for index in ausnahmen:
                    try:
                        frei = await ausnahme_korridor(ctx, index)
                    except RoutingNoConnectionError:
                        frei = None
                    if frei:
                        korridore += frei
                        genutzt.append(index)
                if genutzt:
                    continue
            exc.kontext = _Kontext(points, vehicle_params, road_preference, gebiet, gewicht, zufahrt, korridore)
            raise
        except ValueError as exc:
            if gewicht and ("max_weight" in str(exc) or "max_axle_load" in str(exc)):
                logger.warning("GraphHopper graph without max_weight/max_axle_load — routing without weight limits")
                gewicht = False
            elif zufahrt and ("hgv" in str(exc) or "road_access" in str(exc)):
                # Graph von vor hgv/road_access (Container noch nicht neu gebaut):
                # ohne Lkw-Verbote routen statt gar nicht, die Liste bleibt „nicht ermittelt".
                logger.warning("GraphHopper graph without hgv/road_access — routing without truck restrictions")
                zufahrt = False
            elif faehre and "road_environment" in str(exc):
                # Ohne Fährerkennung routen statt gar nicht; die Liste bleibt „nicht ermittelt".
                logger.warning("GraphHopper graph without road_environment — routing without ferry detection")
                faehre = False
            else:
                raise

    path = data["paths"][0]
    details = path.get("details", {})
    return {
        "distance_m": int(path["distance"]),
        "duration_s": int(path["time"] / 1000),
        "geometry": path["points"],
        "road_class_details": details.get("road_class", []),
        "max_speed_details": details.get("max_speed", []),
        "max_height_details": details.get("max_height", []),
        # None: der Graph kennt max_weight nicht — nicht dasselbe wie [].
        "max_weight_details": details.get("max_weight", []) if gewicht else None,
        "max_weight_except_details": details.get("max_weight_except", []) if gewicht else None,
        "max_axle_load_details": details.get("max_axle_load", []) if gewicht else None,
        # None: der Graph kennt hgv/road_access nicht — nicht dasselbe wie [].
        "hgv_details": details.get("hgv", []) if zufahrt else None,
        "road_access_details": details.get("road_access", []) if zufahrt else None,
        # None: nicht ermittelt (Graph ohne road_environment) — nicht dasselbe wie [].
        "road_environment_details": details.get("road_environment", []) if faehre else None,
        "time_details": details.get("time", []) if faehre else None,
        # Aus den rohen Anweisungen (mit interval), vor compact_instructions.
        "linksabbieger": linksabbieger_svc.finden(
            path.get("instructions", []),
            details.get("road_class", []),
            details.get("road_class_link", []),
            path["points"].get("coordinates", []),
            meiden or [],
        ),
        "instructions": compact_instructions(
            path.get("instructions", []), path["points"].get("coordinates", [])
        ),
        "ausnahmen_genutzt": genutzt,
    }


@dataclass
class _Kontext:
    """Was eine Anfrage ausmacht — für Ausnahme und Diagnose, die mit denselben
    Sperren (und denselben Rückfällen eines älteren Graphen) nachfragen."""

    points: list[dict[str, float]]
    vehicle_params: dict[str, Any] | None
    road_preference: str
    gebiet: list[dict] | None
    gewicht: bool
    zufahrt: bool
    korridore: list[dict] = field(default_factory=list)

    async def weg(
        self,
        punkte: list[dict[str, float]],
        ohne: frozenset[str] = frozenset(),
        kuerzeste: bool = False,
        mit_korridoren: bool = True,
    ) -> dict | None:
        """Der Pfad von GraphHopper oder None, wenn es keine Verbindung gibt."""
        try:
            data = await _anfrage(
                _payload(
                    punkte, self.vehicle_params,
                    "kuerzeste" if kuerzeste else self.road_preference,
                    self.gewicht, False, self.gebiet, self.zufahrt,
                    ohne=ohne,
                    ausnahmen=(self.korridore or None) if mit_korridoren else None,
                )
            )
        except RoutingNoConnectionError:
            return None
        return data["paths"][0]

    def klassen(self) -> list[str]:
        out = zufahrt_svc.aktive_klassen(self.vehicle_params, bool(self.gebiet))
        if not self.gewicht:
            out = [k for k in out if k not in (zufahrt_svc.GEWICHT, zufahrt_svc.ACHSLAST)]
        if not self.zufahrt:
            out = [k for k in out if k not in (zufahrt_svc.LKW, zufahrt_svc.ZUFAHRT)]
        return out


# Wie viele Stellen geprüft werden, bevor die erste Sperre vom Nachbarn aus
# als Grenze gilt — jede Prüfung ist eine Anfrage an GraphHopper.
_MAX_PRUEFUNGEN = 4


async def _zugang(
    ctx: _Kontext, index: int, nachbar: int, hin: bool, klassen: frozenset[str]
) -> dict[str, Any] | None:
    """Kürzester Weg zwischen Punkt und Nachbar ohne die Sperren ``klassen``.

    ``hin``: vom Nachbarn zum Punkt (sonst vom Punkt zum Nachbarn). Gesucht ist
    die gebrochene Sperre, hinter der der Punkt liegt — die dem Punkt nächste,
    deren Außenseite regulär erreichbar ist. Liegt eine Sperre hinter der
    anderen (Insel in der Insel), werden alle bis zum Punkt freigegeben.

    Ergebnis: ``coords``, ``frei`` (die Abschnitte, die eine Ausnahme braucht,
    der dem Punkt nächste zuletzt), ``vorschlag`` (die nächste regulär
    erreichbare Stelle), ``alle`` (jede gebrochene Sperre auf dem Weg).
    """
    punkte = (
        [ctx.points[nachbar], ctx.points[index]] if hin else [ctx.points[index], ctx.points[nachbar]]
    )
    weg = await ctx.weg(punkte, ohne=klassen, kuerzeste=True, mit_korridoren=False)
    if weg is None:
        return None
    coords = weg.get("points", {}).get("coordinates", [])
    alle = zufahrt_svc.gesperrte_abschnitte(weg.get("details", {}), ctx.vehicle_params, klassen)
    if not alle:
        return {"coords": coords, "frei": [], "vorschlag": None, "alle": []}
    # Vom Nachbarn aus gesehen: die erste Sperre zuerst.
    reihe = alle if hin else list(reversed(alle))

    def aussen(ab: dict[str, Any]) -> dict[str, float] | None:
        return zufahrt_svc.punkt(coords, ab["von"] if hin else ab["bis"])

    gewaehlt = 0
    for k in list(range(len(reihe)))[::-1][:_MAX_PRUEFUNGEN]:
        if k == 0:
            break
        stelle = aussen(reihe[k])
        if stelle is None:
            continue
        pruef = [ctx.points[nachbar], stelle] if hin else [stelle, ctx.points[nachbar]]
        if await ctx.weg(pruef, mit_korridoren=False) is not None:
            gewaehlt = k
            break
    frei = reihe[gewaehlt:]
    if not hin:
        frei = list(reversed(frei))
    return {"coords": coords, "frei": frei, "vorschlag": aussen(reihe[gewaehlt]), "alle": alle}


async def ausnahme_korridor(ctx: _Kontext, index: int) -> list[dict] | None:
    """Freigabeflächen für den Punkt ``index`` mit Sondergenehmigung.

    Hinein vom vorigen Punkt, hinaus zum nächsten — je der kürzeste Weg ohne
    die ausnahmefähigen Sperren, freigegeben nur auf den Abschnitten, die er
    bricht. Die Route kommt damit an den Punkt heran und verlässt ihn auf
    demselben kurzen Weg, nicht über die nächste gesperrte Straße. Ist der
    Punkt auch so nicht erreichbar (Höhe, Kartengebiet): None.
    """
    n = len(ctx.points)
    flaechen: list[dict] = []
    richtungen = []
    if index > 0:
        richtungen.append((index - 1, True))
    if index < n - 1:
        richtungen.append((index + 1, False))
    for nachbar, hin in richtungen:
        zugang = await _zugang(ctx, index, nachbar, hin, zufahrt_svc.AUSNAHMEFAEHIG)
        if zugang is not None:
            flaechen += zufahrt_svc.korridor(zugang["coords"], zugang["frei"])
    return flaechen or None


async def _ursache(ctx: _Kontext, index: int, nachbar: int, hin: bool) -> dict[str, Any]:
    """Welche Sperre trennt den Punkt vom Nachbarn, wo, und wohin ausweichen?"""
    punkte = (
        [ctx.points[nachbar], ctx.points[index]] if hin else [ctx.points[index], ctx.points[nachbar]]
    )
    klassen = ctx.klassen()
    gefunden: frozenset[str] | None = None
    for klasse in klassen:
        if await ctx.weg(punkte, ohne=frozenset({klasse})) is not None:
            gefunden = frozenset({klasse})
            break
    if (
        gefunden is None
        and len(klassen) > 1
        and await ctx.weg(punkte, ohne=frozenset(klassen)) is not None
    ):
        gefunden = frozenset(klassen)
    if gefunden is None:
        return {"index": index, "ursache": None, "wert": None, "stelle": None,
                "vorschlag": None, "ausnahme_moeglich": False}

    zugang = await _zugang(ctx, index, nachbar, hin, gefunden)
    frei = (zugang or {}).get("frei") or []
    # Die dem Punkt nächste Sperre ist die, vor der der Verband stehen bleibt.
    naechste = frei[-1] if hin and frei else (frei[0] if frei else None)
    gebrochen = {ab["klasse"] for ab in frei}
    if len(gefunden) == 1:
        ursache = next(iter(gefunden))
    elif len(gebrochen) == 1:
        ursache = next(iter(gebrochen))
    else:
        ursache = "mehrere"
    coords = (zugang or {}).get("coords") or []
    stelle = None
    if naechste is not None:
        stelle = zufahrt_svc.punkt(coords, (naechste["von"] + naechste["bis"]) // 2)
    return {
        "index": index,
        "ursache": ursache,
        "wert": naechste["wert"] if naechste is not None and naechste["klasse"] == ursache else None,
        "stelle": stelle,
        "vorschlag": (zugang or {}).get("vorschlag"),
        "ausnahme_moeglich": bool(frei) and (gebrochen or gefunden) <= zufahrt_svc.AUSNAHMEFAEHIG,
    }


async def diagnose(ctx: _Kontext) -> dict[str, Any] | None:
    """Woran scheitert die Route? None, wenn es sich nicht eingrenzen lässt.

    Erst jeder Abschnitt einzeln (zwei Punkte, dieselben Sperren). Ein Punkt,
    dessen beide Abschnitte scheitern, ist **nicht erreichbar** (`punkte`); ein
    Abschnitt, den das nicht erklärt, trennt zwei Teile der Route
    (`abschnitte`, etwa ein Fluss, dessen Brücken alle zu schwach sind). Für
    beide wird dann Sperre für Sperre weggelassen, bis es geht.

    Scheitert kein Abschnitt einzeln, liegt es an der Verknüpfung (Wenden an
    einem Wegpunkt, Abbiegeverbote) — dafür gibt es keine Diagnose.
    """
    pts = ctx.points
    n = len(pts)
    if n < 2:
        return None
    grenze = asyncio.Semaphore(4)

    async def abschnitt(i: int) -> bool:
        async with grenze:
            return await ctx.weg([pts[i], pts[i + 1]]) is not None

    ok = list(await asyncio.gather(*(abschnitt(i) for i in range(n - 1))))
    if all(ok):
        return None

    inseln: list[int] = []
    for k in range(n):
        if k == 0:
            insel = n > 2 and not ok[0] and ok[1]
        elif k == n - 1:
            insel = n > 2 and not ok[n - 2] and ok[n - 3]
        else:
            insel = not ok[k - 1] and not ok[k]
        if insel:
            inseln.append(k)
    erklaert = {i for k in inseln for i in (k - 1, k)}

    punkte: list[dict[str, Any]] = []
    for k in inseln[:3]:
        if k > 0 and (k - 1) not in inseln:
            nachbar, hin = k - 1, True
        elif k < n - 1 and (k + 1) not in inseln:
            nachbar, hin = k + 1, False
        else:
            continue
        punkte.append(await _ursache(ctx, k, nachbar, hin))

    getrennt: list[dict[str, Any]] = []
    for i in [i for i in range(n - 1) if not ok[i] and i not in erklaert][:2]:
        befund = await _ursache(ctx, i + 1, i, True)
        befund.update({"von": i, "nach": i + 1, "vorschlag": None, "ausnahme_moeglich": False})
        befund.pop("index", None)
        getrennt.append(befund)

    # Ein Abschnitt ohne Ursache sagt nicht mehr als die allgemeine Meldung.
    getrennt = [g for g in getrennt if g.get("ursache")]
    if not punkte and not getrennt:
        return None
    return {"punkte": punkte, "abschnitte": getrennt}


def compact_instructions(
    raw: list[dict[str, Any]], coords: list[list[float]] | None = None
) -> list[dict[str, Any]]:
    """Reduce GraphHopper's instructions to what the Roadbook prints.

    ``time`` fehlt mit Absicht: das ist GraphHoppers Pkw-Fahrzeit, nicht die
    des Konvois (``convoy_duration_s``). Auf einem Ausdruck stünde sie neben den
    Planzeiten der Wegpunkte und widerspräche ihnen.

    ``m`` kommt für die Verfolgung dazu (services/route_steps.py): der Meter
    auf der Linie, an dem das Manöver liegt. ``interval`` selbst wird nicht
    gespeichert — ein Index in eine Geometrie, die sich beim nächsten Import
    ändert, wäre eine zweite, veraltende Wahrheit.
    """
    along = route_steps_svc.cumulative_m(coords) if coords else []
    out: list[dict[str, Any]] = []
    for ins in raw or []:
        entry: dict[str, Any] = {
            "sign": int(ins.get("sign", 0)),
            "text": str(ins.get("text") or ""),
            "distance_m": round(float(ins.get("distance") or 0.0), 1),
        }
        m = route_steps_svc.instruction_m(ins.get("interval"), along)
        if m is not None:
            entry["m"] = m
        for key in ("street_name", "street_ref", "street_destination"):
            if ins.get(key):
                entry[key] = str(ins[key])
        if ins.get("exit_number"):
            entry["exit_number"] = int(ins["exit_number"])
        out.append(entry)
    return out
