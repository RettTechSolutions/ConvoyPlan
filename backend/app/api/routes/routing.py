import asyncio
import functools
import json as _json
import logging
import re
import uuid
from urllib.parse import quote
from datetime import datetime, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, File, Query, UploadFile
from fastapi.responses import PlainTextResponse, Response
from shapely.geometry import LineString
from geoalchemy2.shape import from_shape
from sqlalchemy import select, delete, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import OrgCtx, get_current_user, get_org_context
from app.api.guards import get_convoy_access
from app.api.quota import routing_quota
from app.api.routes import kartengebiet as kartengebiet_routes
from app.api.routes import marschbefehl_vorlage as vorlage_routen
from app.config import settings
from app.database import get_db
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.organization import Organization
from app.models.rastplatz import Rastplatz
from app.models.route import Route
from app.models.user import User
from app.models.waypoint import Waypoint
from app.schemas.rastplatz import RastplatzDaten
from app.schemas.route import BaustellenPruefung, BrueckenPruefung, RouteResponse
from app.services import autobahn as autobahn_svc
from app.services import baustellen as baustellen_svc
from app.services import bruecken as bruecken_svc
from app.services import durchfahrtshoehe as hoehe_svc
from app.services import geometry as geo_svc
from app.services import geplante_teilung as teilung_svc
from app.services import rastplatz_empfehlung as rastplatz_svc
from app.services import rastplatz_abgleich
from app.services import rastplatz_sid
from app.services import rastplatz_sid_lauf as sid_lauf
from app.services import durchfahrtsverbote as verbote_svc
from app.services import gewichtsgrenzen as gewicht_svc
from app.services import routing as routing_svc
from app.services import zufahrt as zufahrt_svc
from app.services import schedule as schedule_svc
from app.services import zeitplan as zeitplan_svc
from app.services import export as export_svc
from app.services import marschbefehl_vorlage as vorlage_svc
from app.services import pdf as pdf_svc
from app.services import roadbook as roadbook_svc
from app.services import static_map as static_map_svc
from app.services import faehre as faehre_svc
from app.services import fahrtaufzeichnung as fahrt_svc
from app.services import fuel as fuel_svc
from app.services import halte_vorschlag
from app.services import overpass as overpass_svc
from app.services import overpass_lokal
from app.services import importer as importer_svc
from app.services import waypoint_order

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/convoys", tags=["routing"])


# Strip control characters (CWE-113 header injection), quote/backslash and path
# separators that would break a quoted Content-Disposition filename (RFC 6266).
_UNSAFE_FILENAME_RE = re.compile(r'[\x00-\x1f\x7f"\\/]')


def _safe_filename(name: str) -> str:
    """Return a header-safe version of *name* for Content-Disposition filenames."""
    return _UNSAFE_FILENAME_RE.sub("_", name)


def _attachment(filename: str) -> dict[str, str]:
    """Content-Disposition für einen Download, auch bei Namen außerhalb von Latin-1.

    Starlette kodiert Header als Latin-1; ein Konvoiname mit „–" oder Emoji ließ
    jeden Export mit 500 scheitern. Deshalb ein ASCII-Ersatz in ``filename`` und
    der echte Name nach RFC 5987 in ``filename*``.
    """
    safe = _safe_filename(filename)
    ascii_name = safe.encode("ascii", "replace").decode("ascii").replace("?", "_")
    return {
        "Content-Disposition": f'attachment; filename="{ascii_name}"; '
        f"filename*=UTF-8''{quote(safe, safe='')}"
    }


_MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB — guard against DoS via huge uploads


def _waypoint_latlon(wp) -> tuple[float, float] | None:
    """(lat, lon) eines Wegpunkts, oder None, wenn er keine Lage hat."""
    c = geo_svc.waypoint_coords(wp)
    if c["lat"] is None or c["lon"] is None:
        return None
    return c["lat"], c["lon"]


def _geplante_halte(waypoints, route_coords: list[list[float]]) -> list[tuple[float, int, str]]:
    """Halte, die schon als Wegpunkt stehen: (km entlang der Route, min, ID).

    Die Halte-Empfehlung rechnet damit (``fuel_svc._duration_halts``) — ein
    Technischer Halt kurz vor einem eingeplanten Tankhalt geht in ihm auf.
    Über die Lage, nicht über ``order_index``: ein frisch vorgeschlagener
    Halt steht noch am Listenende.
    """
    halte = []
    for wp in waypoints:
        # Warten am Treffpunkt ist für die Besatzung dasselbe wie Halten.
        dauer = (wp.hold_duration_min or 0) + (getattr(wp, "wartezeit_min", 0) or 0)
        if dauer <= 0:
            continue
        c = _waypoint_latlon(wp)
        if c is None or not route_coords:
            continue
        km = fuel_svc.project_onto_route(route_coords, c[0], c[1]) / 1000
        halte.append((km, dauer, str(wp.id)))
    return halte


# Ein übernommener Vorschlag trägt seinen eigenen Halt — „Technischer Halt
# (km 128), zugleich Technischer Halt" wäre kein Vermerk, sondern Rauschen.
# Erkannt an Typ und Zweck, wie `addTHStopWaypoint` im Frontend sie setzt.
_EIGENE_ART = {
    "tech": lambda wp: wp.type == "technical_stop" and wp.halt_purpose in (None, "", "technical"),
    "break": lambda wp: wp.halt_purpose == "rest",
    "daily_rest": lambda wp: wp.halt_purpose == "rest",
}


def _halteanalyse(
    convoy: Convoy,
    distance_m: float,
    route_coords: list[list[float]],
    duration_s: float,
    faehren: list[dict] | None = None,
    marschfolge: list | None = None,
) -> dict:
    """``analyse_fuel`` mit den geplanten Halten — eine Stelle für Ansicht und Ausdruck.

    *duration_s* ist die Reisezeit der Route; die Überfahrten (*faehren*) sind
    darin enthalten, zählen aber nicht als Lenkzeit (services/faehre.py).
    *marschfolge* nur, wenn sie nicht am Konvoi steht (geplante Gruppe).
    """
    marschfolge = convoy.convoy_vehicles if marschfolge is None else marschfolge
    faehren = faehren or []
    lenkzeit_s = max(0.0, duration_s - faehre_svc.dauer_gesamt_s(faehren))
    analyse = fuel_svc.analyse_fuel(
        marschfolge,
        distance_m,
        route_coords,
        route_duration_s=lenkzeit_s,
        geplante_halte=_geplante_halte(convoy.waypoints, route_coords),
        faehren=faehren,
    )
    by_id = {str(wp.id): wp for wp in convoy.waypoints}
    analyse["zusammengelegt"] = [
        z for z in analyse["zusammengelegt"]
        if not ((wp := by_id.get(z["waypoint_id"])) and _EIGENE_ART[z["kind"]](wp))
    ]
    veraltet, fehlend = _vorschlaege_abgleichen(
        convoy, distance_m, route_coords, lenkzeit_s, faehren, len(marschfolge)
    )
    analyse["neu_verteilen"] = (
        {"veraltet": veraltet, "neu": len(fehlend)} if veraltet else None
    )
    return analyse


async def _rastplaetze_anhaengen(db: AsyncSession, convoy: Convoy, analyse: dict | None,
                                 route_coords: list[list[float]]) -> None:
    """Den empfohlenen Halten die Rastplätze davor mitgeben (services/rastplatz_empfehlung.py).

    Beiwerk wie der Kanalwechsel: scheitert es, gibt es die Empfehlung ohne Rastplätze."""
    halte = (analyse or {}).get("duration_halts") or []
    box = rastplatz_svc.bbox(route_coords)
    if not halte or box is None:
        return
    try:
        min_lat, min_lon, max_lat, max_lon = box
        zeilen = (await db.execute(select(Rastplatz).where(
            Rastplatz.lat.between(min_lat, max_lat), Rastplatz.lon.between(min_lon, max_lon),
        ))).scalars().all()
        # Auf einer Instanz ohne gültige Lizenz keine SID-Anteile aus dem Spiegel
        # (rastplatz_abgleich.sid_erlaubt) — gelöscht werden sie in der Abgleichsschleife.
        if any(r.quelle_sid for r in zeilen) and not await rastplatz_abgleich.sid_erlaubt(db):
            zeilen = [r for r in zeilen if not r.quelle_sid]
        # SID-Daten nur mit Freigabe (services/rastplatz_sid.py); auf einer Instanz sind
        # sie schon im Spiegel enthalten (`quelle_sid`), die SID-Spalten dort leer.
        frei = await sid_lauf.freigegeben(db) if any(r.sid_ref for r in zeilen) else False
        plaetze = []
        for r in zeilen:
            d = rastplatz_sid.wirksam(RastplatzDaten.model_validate(r, from_attributes=True),
                                      sid_daten=r.sid_daten, sid_eigen=r.sid_eigen, frei=frei)
            if d is None:
                continue
            plaetze.append(rastplatz_svc.Platz(
                id=str(r.id), name=d.name, lat=d.lat, lon=d.lon, art=d.art,
                stellplaetze_lkw=d.stellplaetze_lkw, max_laenge_m=d.max_laenge_m,
                fahrtrichtung_grad=d.fahrtrichtung_grad, richtung=d.richtung,
                versorgung=tuple(d.versorgung or ()), hinweis=d.hinweis, quelle=r.quelle,
                quelle_sid=bool(r.quelle_sid) or rastplatz_sid.sid_beteiligt(
                    sid_daten=r.sid_daten, sid_eigen=r.sid_eigen, frei=frei),
            ))
        laengen = [cv.vehicle.length_cm for cv in convoy.convoy_vehicles
                   if getattr(cv, "vehicle", None) is not None and cv.vehicle.length_cm]
        rastplatz_svc.anhaengen(halte, route_coords, plaetze, len(convoy.convoy_vehicles),
                                max(laengen) / 100 if laengen else None)
    except Exception:
        logger.exception("Rastplätze zu den Halten fehlgeschlagen (Konvoi %s)", getattr(convoy, "id", "?"))
        for h in halte:
            h["rastplaetze"] = []


def _vorschlaege_abgleichen(
    convoy: Convoy,
    distance_m: float,
    route_coords: list[list[float]],
    duration_s: float,
    faehren: list[dict] | None = None,
    anzahl: int | None = None,
) -> tuple[list[str], list[dict]]:
    """Passen die übernommenen Halte-Vorschläge noch zur Route?

    Die Empfehlung wird ohne sie neu gerechnet — gegen die Halte, die dem
    Menschen gehören — und mit ihnen verglichen (``halte_vorschlag.abgleich``).
    Zurück: die IDs der veralteten Vorschläge und die Halte, die fehlen.
    """
    uebernommen = []
    for wp in convoy.waypoints:
        art = getattr(wp, "vorschlag_art", None)
        if art not in halte_vorschlag.ARTEN or not route_coords:
            continue
        c = _waypoint_latlon(wp)
        if c is None:
            continue
        km = fuel_svc.project_onto_route(route_coords, c[0], c[1]) / 1000
        uebernommen.append(halte_vorschlag.Uebernommen(str(wp.id), art, km))
    if not uebernommen or duration_s <= 0:
        return [], []
    route_km = distance_m / 1000
    fest = _geplante_halte(
        [wp for wp in convoy.waypoints if not getattr(wp, "vorschlag_art", None)], route_coords
    )
    frisch, _ = fuel_svc.halteplan(
        route_km, duration_s, route_coords, len(convoy.convoy_vehicles) if anzahl is None else anzahl, fest,
        faehren or [],
    )
    return halte_vorschlag.abgleich(
        frisch, uebernommen, halte_vorschlag.toleranz_km(route_km, duration_s)
    )


def _zusammengelegte_halte(
    convoy: Convoy, route: Route | None, route_coords: list[list[float]], marschfolge: list | None = None
) -> dict[str, list[dict]]:
    """Je Wegpunkt-ID die fälligen Halte, die in ihm aufgehen — für die Ausdrucke.

    Dieselbe Rechnung wie in der Planungsansicht (``analyse_fuel``), damit
    „Tankhalt + TH" auf Papier steht, wo es auf dem Schirm steht.
    """
    if route is None or route.distance_m is None or not route_coords:
        return {}
    # Beiwerk wie die Karte: ohne Vermerk gibt es trotzdem einen Ausdruck.
    try:
        analyse = _halteanalyse(
            convoy, route.distance_m, route_coords, route.duration_s or 0, getattr(route, "faehren", None), marschfolge
        )
    except Exception:
        logger.exception("Halte-Vermerke für den Ausdruck fehlgeschlagen (Konvoi %s)", getattr(convoy, "id", "?"))
        return {}
    out: dict[str, list[dict]] = {}
    for z in analyse["zusammengelegt"]:
        if z["waypoint_id"]:
            out.setdefault(z["waypoint_id"], []).append(z)
    return out


def _keine_verbindung_message(vehicle_params: dict[str, Any]) -> str:
    """Meldung, wenn GraphHopper keine Verbindung findet.

    Mit Höhe oder Gewicht im Custom Model liegt es meist daran: jeder Weg führt
    unter einer zu niedrigen Brücke durch oder über eine zu schwache.
    """
    grenzen = []
    if "max_height_m" in vehicle_params:
        grenzen.append(f"Höhe {vehicle_params['max_height_m']:.2f} m".replace(".", ","))
    if "max_weight_t" in vehicle_params:
        grenzen.append(f"Gewicht {vehicle_params['max_weight_t']:.1f} t".replace(".", ","))
    if "max_axle_load_t" in vehicle_params:
        grenzen.append(f"Achslast {vehicle_params['max_axle_load_t']:.1f} t".replace(".", ","))
    lkw = bool(verbote_svc.ist_lkw(vehicle_params.get("max_weight_t")))
    if not grenzen:
        return "Zwischen den Punkten wurde keine befahrbare Verbindung gefunden."
    return (
        "Keine Route gefunden, die die Grenzen des Verbands einhält ("
        + ", ".join(grenzen)
        + "). Jeder Weg führt unter einer zu niedrigen Brücke durch, über eine "
        "Gewichts- oder Achslastgrenze"
        + (" oder durch ein Lkw-Verbot" if lkw else "")
        + ". Fahrzeugdaten, Start, Ziel und Wegpunkte prüfen."
    )


# Die Diagnose fragt GraphHopper je Abschnitt und je Sperre — bei einer langen
# Route viele kurze Anfragen. Dauert es länger, bleibt es bei der allgemeinen
# Meldung.
DIAGNOSE_FRIST_S = 90.0


async def _diagnose(kontext: Any, convoy_id: uuid.UUID) -> dict[str, Any] | None:
    if kontext is None:
        return None
    try:
        return await asyncio.wait_for(routing_svc.diagnose(kontext), DIAGNOSE_FRIST_S)
    except Exception:
        # Die Diagnose ist Beiwerk: scheitert sie, gilt die allgemeine Meldung.
        logger.warning("Route diagnosis failed for convoy %s", convoy_id, exc_info=True)
        return None


def _punkt_label(info: dict[str, Any]) -> str:
    if info["art"] == "start":
        return "Der Startpunkt"
    if info["art"] == "ziel":
        return "Das Ziel"
    return f"Wegpunkt „{info['name']}“"


def _keine_verbindung_detail(
    befund: dict[str, Any],
    punkt_info: list[dict[str, Any]],
    vehicle_params: dict[str, Any],
    gebiet: Any,
) -> dict[str, Any]:
    """Die 422 mit Diagnose: ``message`` für jeden Client, ``diagnose`` für die Knöpfe.

    Je Punkt: wer (``art``, ``waypoint_id``, ``name``), woran (``ursache``,
    ``wert``, ``stelle``), wohin ausweichen (``vorschlag``) und ob eine
    Sondergenehmigung hilft (``ausnahme_moeglich``) — und ob schon eine gesetzt
    ist (``ausnahme_gesetzt``: dann reicht sie nicht, etwa weil zusätzlich die
    Höhe sperrt)."""
    saetze: list[str] = []
    punkte: list[dict[str, Any]] = []
    for p in befund.get("punkte", []):
        info = punkt_info[p["index"]]
        ursache = p.get("ursache")
        if ursache is None:
            text = f"{_punkt_label(info)} ist mit dem Verband nicht erreichbar."
        else:
            text = (
                f"{_punkt_label(info)} ist mit dem Verband nicht erreichbar: jede Zufahrt führt "
                f"{zufahrt_svc.ursache_text(ursache, p.get('wert'), vehicle_params)}."
            )
        if ursache == zufahrt_svc.GEBIET and gebiet is not None:
            text += f" Kartengebiet: {gebiet.namen_text()}."
        saetze.append(text)
        punkte.append({
            **{k: info[k] for k in ("art", "name", "waypoint_id")},
            "ausnahme_gesetzt": info["ausnahme"],
            "text": text,
            **{k: p.get(k) for k in ("ursache", "wert", "stelle", "vorschlag", "ausnahme_moeglich")},
        })
    abschnitte: list[dict[str, Any]] = []
    for a in befund.get("abschnitte", []):
        von, nach = punkt_info[a["von"]], punkt_info[a["nach"]]
        text = f"Zwischen {von['name']} und {nach['name']} gibt es keine befahrbare Verbindung"
        if a.get("ursache"):
            text += f": jeder Weg führt {zufahrt_svc.ursache_text(a['ursache'], a.get('wert'), vehicle_params)}"
        text += "."
        saetze.append(text)
        abschnitte.append({
            "von": von["name"], "nach": nach["name"], "text": text,
            **{k: a.get(k) for k in ("ursache", "wert", "stelle")},
        })
    if punkte:
        saetze.append(
            "Den Punkt an eine erreichbare Stelle verschieben oder, mit Sondergenehmigung, "
            "eine Ausnahme für die Zufahrt setzen."
        )
    return {"message": " ".join(saetze), "diagnose": {"punkte": punkte, "abschnitte": abschnitte}}


def _out_of_bounds_message(point_index: int | None, total_points: int) -> str:
    """Verständliche Meldung für einen Punkt außerhalb der Kartendaten.

    Die Punktliste ist [Start, *Wegpunkte, Ziel] — der GraphHopper-Index lässt
    sich daher auf Start/Ziel/Wegpunkt abbilden.
    """
    if point_index == 0:
        label = "Der Startpunkt liegt"
    elif point_index is not None and point_index == total_points - 1:
        label = "Das Ziel liegt"
    elif point_index is not None and 0 < point_index < total_points - 1:
        label = f"Wegpunkt {point_index} liegt"
    else:
        label = "Mindestens ein Punkt liegt"
    # Bewusst ohne feste Ländernennung: welche Region abgedeckt ist, entscheidet
    # das installierte OSM-Extract (Standard DACH, per OSM_DOWNLOAD_URL aber auch
    # ein einzelnes Bundesland). Die Meldung bleibt so in jeder Installation wahr.
    return (
        f"{label} außerhalb des abgedeckten Kartenbereichs. Die Routenberechnung "
        "ist auf die installierten Kartendaten begrenzt (standardmäßig "
        "Deutschland, Österreich, Schweiz und Liechtenstein) — bitte Start, Ziel "
        "und alle Wegpunkte innerhalb dieses Gebiets wählen."
    )


async def _apply_import(
    convoy_id: uuid.UUID,
    result: importer_svc.ImportResult,
    mode: str,
    db: AsyncSession,
) -> dict:
    try:
        if mode == "replace":
            if await teilung_svc.plaene(db, convoy_id) or await teilung_svc.vorbereitete(db, [convoy_id]):
                raise HTTPException(
                    status_code=409,
                    detail="Der Konvoi hat geplante Teilungen – bitte die Wegpunkte ergänzen statt ersetzen.",
                )
            await db.execute(delete(Waypoint).where(Waypoint.convoy_id == convoy_id))
            start_index = 0
        else:
            max_res = await db.execute(
                select(func.max(Waypoint.order_index)).where(Waypoint.convoy_id == convoy_id)
            )
            max_val = max_res.scalar_one_or_none()
            start_index = (max_val + 1) if max_val is not None else 0

        for i, wp in enumerate(result.waypoints):
            db.add(Waypoint(
                convoy_id=convoy_id,
                name=wp["name"],
                type="waypoint",
                location=geo_svc.point_to_wkt(wp["lat"], wp["lon"]),
                notes=wp["notes"],
                order_index=start_index + i,
            ))

        route_stored = False
        if result.route_coords and len(result.route_coords) >= 2:
            line = LineString(result.route_coords)
            existing = await db.execute(select(Route).where(Route.convoy_id == convoy_id))
            route = existing.scalar_one_or_none()
            if route:
                route.geometry = from_shape(line, srid=4326)
                route.distance_m = None
                route.duration_s = None
                # Die Hinweise beschrieben die alte Geometrie.
                route.instructions = None
            else:
                db.add(Route(
                    convoy_id=convoy_id,
                    geometry=from_shape(line, srid=4326),
                    distance_m=None,
                    duration_s=None,
                ))
            route_stored = True

        await db.commit()
        return {"waypoints_imported": len(result.waypoints), "route_stored": route_stored}
    except Exception:
        await db.rollback()
        raise


async def _load_convoy(
    convoy_id: uuid.UUID,
    user: User,
    db: AsyncSession,
    require: Literal["read", "fahrer", "write", "delete"] = "read",
) -> Convoy:
    await get_convoy_access(convoy_id, user, db, require=require)
    result = await db.execute(
        select(Convoy)
        .where(Convoy.id == convoy_id)
        .options(
            selectinload(Convoy.waypoints),
            selectinload(Convoy.convoy_vehicles).selectinload(ConvoyVehicle.vehicle),
        )
    )
    convoy = result.scalar_one_or_none()
    if not convoy:
        raise HTTPException(status_code=404, detail="Convoy not found")
    return convoy


# Glättungs-Parameter für die Kanalwechsel-Berechnung: Routen pendeln an
# Gebietsgrenzen (z. B. Autobahn entlang einer Landkreisgrenze) oft mehrfach
# über die Grenze. Lücken bis KW_MERGE_GAP_KM innerhalb derselben Leitstelle
# gelten daher als durchgehende Abdeckung; Aufenthalte unter
# KW_MIN_PRESENCE_KM mitten auf der Route als Geometrie-Rauschen.
KW_MERGE_GAP_KM = 5.0
KW_MIN_PRESENCE_KM = 1.0
KW_EDGE_KM = 0.2


async def _compute_kanalwechsel(
    db: AsyncSession,
    route_line,  # shapely LineString
    distance_m: int,
    org_id: uuid.UUID | None = None,
) -> list[dict]:
    """Bestimmt An- und Abmeldepunkte bei Leitstellen entlang der Route.

    Für jede Leitstelle werden die Routenabschnitte ermittelt, die in ihrem
    Zuständigkeitsgebiet liegen. Daraus entsteht eine sequenzielle
    Übergabekette: Der Verband ist zu jedem Zeitpunkt bei genau einer
    Leitstelle angemeldet — bei einem Wechsel wird erst bei der alten
    Leitstelle abgemeldet, dann bei der neuen angemeldet. Überlappen sich
    zwei Gebiete (bzw. pendelt die Route an der Grenze hin und her), liegt
    der Übergabepunkt in der Mitte des gemeinsamen Korridors. Der erste
    Eintrag der Kette ist die Convoy-Anmeldung bei der Start-Leitstelle.
    """
    from app.models.leitstelle import Leitstelle
    from geoalchemy2.shape import from_shape
    from shapely.geometry import Point

    total_km = (distance_m or 0) / 1000
    if total_km <= 0:
        return []
    route_geom = from_shape(route_line, srid=4326)

    # Nur global sichtbare Leitstellen sowie die eigenen der jeweiligen
    # Organisation berücksichtigen — eine eigene Anpassung ersetzt dabei die
    # globale, sonst stünden beide Anrufgruppen im Kanalwechsel.
    from app.services.leitstellen_anpassung import sichtbar
    rows = await db.execute(
        select(
            Leitstelle.id,
            Leitstelle.name,
            Leitstelle.anrufgruppe,
            Leitstelle.zusatz_kanaele,
            func.ST_AsGeoJSON(
                func.ST_CollectionExtract(
                    func.ST_Intersection(route_geom, Leitstelle.geometry),
                    2,  # 2 = nur LineStrings (Routenabschnitte im Gebiet)
                )
            ).label("covered_geojson"),
        )
        .where(
            Leitstelle.geometry.isnot(None),
            sichtbar(org_id),
            func.ST_Intersects(route_geom, Leitstelle.geometry),
        )
    )

    presences: list[dict] = []
    for row in rows.all():
        if not row.covered_geojson:
            continue
        covered = _json.loads(row.covered_geojson)
        if covered["type"] == "LineString":
            segments: list[list[list[float]]] = [covered["coordinates"]]
        elif covered["type"] == "MultiLineString":
            segments = covered["coordinates"]
        else:
            continue

        # Jeden Abschnitt auf ein km-Intervall entlang der Route abbilden.
        # PostGIS kann leere Geometrien liefern (LINESTRING EMPTY →
        # coordinates: []) wenn sich Route und Gebiet nur tangential berühren —
        # überspringen statt am Entpacken zu scheitern. Z-Koordinaten ignorieren.
        intervals: list[list[float]] = []
        for seg in segments:
            pts = [p for p in seg if p and len(p) >= 2]
            if len(pts) < 2:
                continue
            fracs = [
                route_line.project(Point(p[0], p[1]), normalized=True)
                for p in (pts[0], pts[-1])
            ]
            km_a, km_b = sorted(f * total_km for f in fracs)
            intervals.append([km_a, km_b])
        if not intervals:
            continue

        # Nahe beieinanderliegende Abschnitte zusammenfassen (Grenz-Pendelei).
        intervals.sort()
        merged = [intervals[0]]
        for start, end in intervals[1:]:
            if start - merged[-1][1] <= KW_MERGE_GAP_KM:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])

        for start, end in merged:
            touches_start = start <= KW_EDGE_KM
            touches_end = end >= total_km - KW_EDGE_KM
            if end - start < KW_MIN_PRESENCE_KM and not (touches_start or touches_end):
                continue
            presences.append({
                "start": 0.0 if touches_start else start,
                "end": total_km if touches_end else end,
                "leitstelle_id": str(row.id),
                "leitstelle_name": row.name,
                "anrufgruppe": row.anrufgruppe,
                "zusatz_kanaele": row.zusatz_kanaele or [],
            })

    if not presences:
        return []

    # Sequenzielle Übergabekette aufbauen. Startgebiet zuerst (bei mehreren
    # Kandidaten das mit der längsten Abdeckung), danach in Routenreihenfolge.
    presences.sort(key=lambda p: (p["start"], -(p["end"] - p["start"])))
    events: list[tuple[float, str, dict]] = []
    active = presences[0]
    events.append((active["start"], "convoy_anmeldung", active))
    queue = presences[1:]
    i = 0
    while i < len(queue):
        nxt = queue[i]
        i += 1
        if nxt["start"] <= active["end"]:
            # Gebiete überlappen — Übergabe in der Mitte des Korridors.
            handover = (nxt["start"] + min(active["end"], nxt["end"])) / 2
            events.append((handover, "abmelden", active))
            events.append((handover, "anmelden", nxt))
        else:
            # Lücke ohne Abdeckung: am Gebietsende abmelden, am nächsten
            # Gebietsanfang anmelden.
            events.append((active["end"], "abmelden", active))
            events.append((nxt["start"], "anmelden", nxt))
        if nxt["end"] < active["end"]:
            # Enklave: der Rest des alten Gebiets kommt nach der Enklave
            # wieder an die Reihe.
            rest = {**active, "start": nxt["end"]}
            j = i
            while j < len(queue) and queue[j]["start"] < rest["start"]:
                j += 1
            queue.insert(j, rest)
        active = nxt
    if active["end"] < total_km - KW_EDGE_KM:
        # Route endet außerhalb jedes Leitstellen-Gebiets.
        events.append((active["end"], "abmelden", active))

    entries: list[dict] = []
    for km, typ, pres in events:
        pt = route_line.interpolate(km / total_km, normalized=True)
        entries.append({
            "km": round(km, 1),
            "lat": round(pt.y, 6),
            "lon": round(pt.x, 6),
            "leitstelle_id": pres["leitstelle_id"],
            "leitstelle_name": pres["leitstelle_name"],
            "anrufgruppe": pres["anrufgruppe"],
            "zusatz_kanaele": pres["zusatz_kanaele"],
            "typ": typ,
        })
    # Stabil nach km sortieren — bei gleichem km bleibt die Kettenreihenfolge
    # (erst abmelden, dann anmelden) erhalten.
    entries.sort(key=lambda x: x["km"])
    return entries


def _stored_route_times(convoy: Convoy, route: Route) -> tuple[Any, Any]:
    """Abmarsch und Ankunft am Ziel für eine gespeicherte Route."""
    if convoy.start_time is None:
        return None, None
    # Work in naive wall-clock (see migration 0029/0030): the schedule times
    # are stored and displayed as the wall-clock the user entered, without a
    # timezone the frontend would re-interpret and shift.
    start_dt = (
        convoy.start_time
        if convoy.start_time.tzinfo is None
        else convoy.start_time.replace(tzinfo=None)
    )
    arrival = None
    if route.duration_s is not None:
        arrival = schedule_svc.destination_arrival(start_dt, route.duration_s, convoy.waypoints)
    return start_dt, arrival


@router.get("/{convoy_id}/route", response_model=RouteResponse | None)
async def get_route(
    convoy_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    convoy = await _load_convoy(convoy_id, current_user, db, require="read")
    result = await db.execute(select(Route).where(Route.convoy_id == convoy_id))
    route = result.scalar_one_or_none()
    if not route:
        return None
    geojson = geo_svc.linestring_to_geojson(route.geometry)

    # Recompute the fuel/duration analysis so a reloaded route shows the same
    # warnings (Tankstopp, technische Halte) as right after calculation.
    fuel_analysis = None
    if route.distance_m is not None:
        route_coords = geojson["coordinates"] if geojson else []
        fuel_analysis = _halteanalyse(
            convoy, route.distance_m, route_coords, route.duration_s or 0, getattr(route, "faehren", None),
            await teilung_svc.fahrzeuge_im_ausdruck(db, convoy),
        )
        await _rastplaetze_anhaengen(db, convoy, fuel_analysis, route_coords)

    # Departure + destination ETA, recomputed so a reloaded route shows the same
    # total arrival as right after calculation (drive time + all waypoint holds).
    # Same start_dt basis as the waypoint times → the whole Zeitplan stays consistent.
    route_planned_departure, route_planned_arrival = _stored_route_times(convoy, route)

    return RouteResponse(
        id=route.id,
        convoy_id=convoy_id,
        distance_m=route.distance_m,
        duration_s=route.duration_s,
        routing_params=route.routing_params,
        geojson=geojson,
        fuel_analysis=fuel_analysis,
        kanalwechsel=route.kanalwechsel or [],
        durchfahrtshoehen=route.durchfahrtshoehen,
        bruecken=route.bruecken,
        baustellen=route.baustellen,
        gewichtsgrenzen=route.gewichtsgrenzen,
        durchfahrtsverbote=route.durchfahrtsverbote,
        linksabbieger=route.linksabbieger,
        faehren=route.faehren,
        planned_departure=route_planned_departure,
        planned_arrival=route_planned_arrival,
    )


@router.post(
    "/{convoy_id}/calculate-route",
    response_model=RouteResponse,
    dependencies=[Depends(routing_quota)],
)
async def calculate_route(
    convoy_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    convoy = await _load_convoy(convoy_id, current_user, db, require="write")

    start = geo_svc.wkb_to_point(convoy.start_point)
    end = geo_svc.wkb_to_point(convoy.end_point)
    if not start or not end:
        raise HTTPException(status_code=400, detail="Convoy start/end point not set")

    # Load any previously stored route up front: its geometry is what slots the
    # proposed Technische Halte / Tankstopps — those still flagged
    # `pending_placement` — into their real position (see
    # app/services/waypoint_order.py). Everything else keeps the order somebody
    # dragged it into: the route follows the list, not the other way round.
    existing_route = (
        await db.execute(select(Route).where(Route.convoy_id == convoy_id))
    ).scalar_one_or_none()
    prev_coords: list = []
    if existing_route is not None and existing_route.geometry is not None:
        prev_line = geo_svc.linestring_to_geojson(existing_route.geometry)
        prev_coords = (prev_line or {}).get("coordinates", []) if prev_line else []

    ordered = waypoint_order.visiting_order(
        convoy.waypoints, _waypoint_latlon, prev_coords
    )
    # Die Liste zeigt danach dieselbe Folge, in der gefahren wird — das ist die
    # einzige Stelle, an der die Berechnung `order_index` anfasst. Jeder
    # Wegpunkt hat damit einen Platz, auch der, für den es hier keine
    # Bezugspunkte gab: die Route ist gleich um ihn herum gebaut, und eine
    # Marke, die nie verfiele, ließe ihn bei jedem Lauf erneut wandern.
    for index, wp in enumerate(ordered):
        wp.order_index = index
        wp.pending_placement = False

    positioned: list[tuple[Any, tuple[float, float]]] = [
        (wp, c) for wp in ordered if (c := _waypoint_latlon(wp)) is not None
    ]

    points = [start]
    points.extend({"lat": lat, "lon": lon} for _, (lat, lon) in positioned)
    points.append(end)
    # Wer an welcher Stelle der Punktliste steht — für die Diagnose und die
    # Ausnahmen (Sondergenehmigung, services/zufahrt.py).
    punkt_info: list[dict[str, Any]] = [
        {"art": "start", "name": "Start", "waypoint_id": None,
         "ausnahme": bool(convoy.start_zufahrt_ausnahme)},
        *(
            {"art": "wegpunkt", "name": wp.name, "waypoint_id": str(wp.id),
             "ausnahme": bool(wp.zufahrt_ausnahme)}
            for wp, _ in positioned
        ),
        {"art": "ziel", "name": "Ziel", "waypoint_id": None,
         "ausnahme": bool(convoy.ziel_zufahrt_ausnahme)},
    ]
    ausnahmen = [i for i, info in enumerate(punkt_info) if info["ausnahme"]]

    # Der ungünstigste Fall im Verband: das höchste und das schwerste Fahrzeug.
    # Bis 2026-10 stand hier min() — gesperrt wurde mit dem *niedrigsten*
    # Fahrzeug, und ein Wechsellader im Verband mit einem MTW fuhr unter Brücken
    # durch, die nur der MTW passiert. Fahrzeuge ohne Angabe zählen nicht mit.
    # Mit geplanten Teilungen auch die, die erst am Treffpunkt wieder dazukommen.
    # Ohne Flush: Eine neue Reihenfolge hielte sonst die Wegpunkte gesperrt, solange GraphHopper rechnet.
    with db.no_autoflush:
        fahrzeuge, rueckkehrer = await teilung_svc.fahrzeuge_fuer_route(db, convoy)
    vehicle_params = routing_svc.verbandsgrenzen(fahrzeuge)

    # Kartengebiet der Organisation (services/kartengebiet.py): jeder Punkt
    # muss darin liegen, und die Route darf es nicht verlassen.
    gebiet = await kartengebiet_routes.durchsetzen(
        db,
        convoy.organization_id,
        [
            ("Der Startpunkt", start["lat"], start["lon"]),
            *((f"Wegpunkt „{wp.name}“", lat, lon) for wp, (lat, lon) in positioned),
            ("Das Ziel", end["lat"], end["lon"]),
        ],
        streng=True,
    )

    try:
        route_data = await routing_svc.calculate_route(
            points,
            vehicle_params or None,
            road_preference=convoy.road_preference,
            gebiet=gebiet.routing if gebiet is not None else None,
            ausnahmen=ausnahmen,
            meiden=convoy.gemiedene_kreuzungen or None,
        )
    except routing_svc.RoutingOutOfBoundsError as exc:
        # Punkt außerhalb der geladenen Kartendaten (Standard: DACH).
        logger.warning("Routing point out of bounds for convoy %s: %s", convoy_id, exc)
        raise HTTPException(status_code=422, detail=_out_of_bounds_message(exc.point_index, len(points)))
    except routing_svc.RoutingNoConnectionError as exc:
        logger.warning("No connection for convoy %s with %s", convoy_id, vehicle_params)
        befund = await _diagnose(getattr(exc, "kontext", None), convoy_id)
        if befund is not None:
            raise HTTPException(
                status_code=422,
                detail=_keine_verbindung_detail(befund, punkt_info, vehicle_params, gebiet),
            )
        detail = _keine_verbindung_message(vehicle_params)
        if gebiet is not None:
            detail += (
                f" Die Route darf außerdem das Kartengebiet der Organisation "
                f"({gebiet.namen_text()}) nicht verlassen — liegt der einzige Weg durch "
                "ein anderes Land, gibt es keine Route. Weitere Länder schaltet der "
                "Betreiber dieser Instanz frei."
            )
        raise HTTPException(status_code=422, detail=detail)
    except routing_svc.RoutingTimeoutError:
        # Erreichbar, aber zu langsam — nicht dasselbe wie „nicht verfügbar":
        # dort hilft Warten, hier eine kürzere Route oder eine längere Frist.
        logger.warning(
            "Routing timed out for convoy %s after %ss (%d points)",
            convoy_id, settings.graphhopper_timeout_s, len(points),
        )
        raise HTTPException(
            status_code=504,
            detail=(
                f"Die Routenberechnung hat länger als {settings.graphhopper_timeout_s:.0f} s gedauert "
                "und wurde abgebrochen. Sehr lange Routen über mehrere Länder brauchen viel "
                "Rechenzeit; der Betreiber kann die Frist mit GRAPHHOPPER_TIMEOUT_S verlängern."
            ),
        )
    except ValueError as exc:
        # GraphHopper hat geantwortet, aber die Anfrage abgelehnt (z. B. Punkt
        # außerhalb der Kartendaten, fehlende Encoded Values) — Meldung
        # durchreichen, damit der Fehler im Frontend diagnostizierbar ist.
        logger.error("Routing rejected for convoy %s: %s", convoy_id, exc)
        raise HTTPException(status_code=502, detail=f"Routing fehlgeschlagen: {exc}")
    except Exception as exc:
        logger.error("Routing service error for convoy %s: %r", convoy_id, exc, exc_info=True)
        raise HTTPException(status_code=502, detail="Routing-Dienst nicht verfügbar")

    coords = route_data["geometry"].get("coordinates", [])
    if len(coords) < 2:
        logger.error("Routing returned invalid geometry for convoy %s (%d coords)", convoy_id, len(coords))
        raise HTTPException(status_code=502, detail="Routing-Dienst lieferte keine gültige Routengeometrie")
    # Fähren: Reisezeit ohne Lenkzeit (services/faehre.py). None = der Graph
    # kennt road_environment nicht — dann rechnet alles wie bisher.
    env_details = route_data.get("road_environment_details")
    faehren = (
        None if env_details is None
        else faehre_svc.abschnitte(env_details, route_data.get("time_details") or [], coords)
    )
    see = faehre_svc.index_bereiche(env_details or [])
    try:
        convoy_duration_s = routing_svc.convoy_duration_s(
            route_data["distance_m"],
            coords,
            route_data.get("road_class_details", []),
            convoy.speed_urban_kmh,
            convoy.speed_rural_kmh,
            max_speed_details=route_data.get("max_speed_details", []),
            ohne=see,
        )
    except Exception as exc:
        logger.warning("Duration calculation failed, falling back: %s", exc)
        convoy_duration_s = routing_svc.convoy_duration_s(
            route_data["distance_m"],
            coords,
            route_data.get("road_class_details", []),
            convoy.speed_urban_kmh,
            convoy.speed_rural_kmh,
            ohne=see,
        )
    # Lenkzeit an Land; gespeichert wird die Reisezeit mit den Überfahrten.
    lenkzeit_s = convoy_duration_s
    convoy_duration_s = lenkzeit_s + faehre_svc.dauer_gesamt_s(faehren)

    # Abbiegehinweise fürs Roadbook. Die Wegpunkt-IDs kommen hier dazu, weil nur
    # hier feststeht, welcher Zwischenpunkt welcher war (services/roadbook.py).
    instructions = roadbook_svc.link_waypoints(
        route_data.get("instructions", []), [str(wp.id) for wp, _ in positioned]
    )

    # Höhenbeschränkungen entlang der Route — dieselbe Fahrzeughöhe, mit der
    # GraphHopper oben gesperrt hat (services/durchfahrtshoehe.py).
    durchfahrtshoehen = hoehe_svc.engstellen(
        route_data.get("max_height_details", []),
        coords,
        vehicle_params.get("max_height_m"),
    )
    schnellstrassen = bruecken_svc.schnellstrassen(route_data.get("road_class_details", []), coords)
    gewichtsgrenzen = (
        None if route_data.get("max_weight_details") is None
        else gewicht_svc.zusammen(
            gewicht_svc.grenzen(
                route_data["max_weight_details"],
                route_data.get("max_weight_except_details") or [],
                coords,
                vehicle_params.get("max_weight_t"),
            ),
            gewicht_svc.achslasten(
                route_data.get("max_axle_load_details") or [],
                coords,
                vehicle_params.get("max_axle_load_t"),
            ),
        )
    )

    # Lkw-Verbote und Zufahrtsbeschränkungen — dasselbe Gewicht, nach dem oben
    # entschieden wurde, ob ein Lkw-Verbot gilt (services/durchfahrtsverbote.py).
    durchfahrtsverbote = (
        None if route_data.get("hgv_details") is None
        else verbote_svc.verbote(
            route_data["hgv_details"],
            route_data.get("road_access_details") or [],
            coords,
            vehicle_params.get("max_weight_t"),
        )
    )

    # Persist route
    if not await teilung_svc.berechnung_abschliessen(db, convoy):
        await db.rollback()
        raise HTTPException(status_code=409, detail=teilung_svc.VERALTET)
    line = LineString(coords)
    route = existing_route
    # Welche Punkte nur mit Sondergenehmigung erreicht werden — die Listen der
    # Gewichtsgrenzen und Verbote zeigen die Stelle, hier steht der Grund.
    gespeicherte_params: dict[str, Any] = dict(vehicle_params)
    if route_data.get("ausnahmen_genutzt"):
        gespeicherte_params["zufahrt_ausnahmen"] = [
            punkt_info[i]["name"] for i in route_data["ausnahmen_genutzt"] if i < len(punkt_info)
        ]
    eigene_grenzen = routing_svc.verbandsgrenzen(cv.vehicle for cv in convoy.convoy_vehicles) if rueckkehrer else {}
    massgebend = [
        v.name for v in rueckkehrer
        if any(wert > eigene_grenzen.get(k, 0) for k, wert in routing_svc.verbandsgrenzen([v]).items())
    ]
    if massgebend:
        # Der Umweg, den der übrige Konvoi allein nicht bräuchte, hat damit einen Namen.
        gespeicherte_params["wegen_rueckkehr"] = massgebend
    if route:
        route.geometry = from_shape(line, srid=4326)
        route.distance_m = route_data["distance_m"]
        route.duration_s = convoy_duration_s
        route.routing_params = gespeicherte_params
        route.instructions = instructions
        route.durchfahrtshoehen = durchfahrtshoehen
        route.schnellstrassen = schnellstrassen
        route.gewichtsgrenzen = gewichtsgrenzen
        route.durchfahrtsverbote = durchfahrtsverbote
        route.linksabbieger = route_data.get("linksabbieger")
        route.faehren = faehren
        # Gesucht wurde an der alten Linie.
        route.bruecken = None
        route.baustellen = None
    else:
        route = Route(
            convoy_id=convoy_id,
            geometry=from_shape(line, srid=4326),
            distance_m=route_data["distance_m"],
            duration_s=convoy_duration_s,
            routing_params=gespeicherte_params,
            instructions=instructions,
            durchfahrtshoehen=durchfahrtshoehen,
            schnellstrassen=schnellstrassen,
            gewichtsgrenzen=gewichtsgrenzen,
            durchfahrtsverbote=durchfahrtsverbote,
            linksabbieger=route_data.get("linksabbieger"),
            faehren=faehren,
        )
        db.add(route)

    # Distance-proportional schedule: each leg's travel time is its share of the
    # whole route, so a waypoint's ETA lands at the same fraction of the drive
    # time as its position along the route. The previous "total ÷ (waypoints +
    # 1)" even split pushed every waypoint towards the middle regardless of
    # distance — e.g. a single waypoint at 40 % of the route was scheduled at
    # 50 % of the drive time. Die Kilometrierung kommt aus der Projektion, die
    # Reihenfolge nicht: gefahren wird die Liste.
    route_coords = route_data["geometry"].get("coordinates", [])
    total_distance_m = route_data["distance_m"]
    route_planned_departure = None
    route_planned_arrival = None

    plan = await teilung_svc.plan_der_gruppe(db, convoy_id)
    if plan is not None:
        plan.route_veraltet = False
    if convoy.start_time:
        # Work in naive wall-clock (see migration 0029/0030): the schedule times
        # are stored and displayed as the wall-clock the user entered, without a
        # timezone the frontend would re-interpret and shift.
        start_dt = zeitplan_svc.ortszeit(convoy.start_time)
        route_planned_departure = start_dt
        # Setzt bei fester Abfahrt auch die Haltezeit — vor der Halte-Analyse unten.
        zeitplan_svc.setzen(positioned, start_dt, route_coords, total_distance_m, convoy_duration_s, faehren,
                            anweisungen=instructions)
        # Mit geplanten Teilungen: Wartezeit am Treffpunkt und die Zeiten der anderen.
        await zeitplan_svc.nachziehen(db, convoy_id)
        # Arrival at the destination (Ziel): full drive time plus every hold.
        route_planned_arrival = schedule_svc.destination_arrival(
            start_dt, convoy_duration_s, convoy.waypoints
        )

    await db.commit()
    await db.refresh(route)

    # Kanalwechsel computation — Zusatzinfo, darf die Routenberechnung nie
    # scheitern lassen (z. B. bei unerwarteten Leitstellen-Geometrien).
    try:
        kanalwechsel = await _compute_kanalwechsel(db, line, route_data["distance_m"], convoy.organization_id)
    except Exception:
        logger.exception("Kanalwechsel computation failed for convoy %s", convoy_id)
        await db.rollback()
        kanalwechsel = []
    route.kanalwechsel = kanalwechsel
    await db.commit()

    # Fahrtaufzeichnung: im laufenden Marsch eine neue Fassung des Plans zur
    # Fahrt — Zusatz wie der Kanalwechsel, die Berechnung scheitert daran nie.
    # In einem SAVEPOINT: scheitert es, geht nur dessen Arbeit zurück; ein
    # Rollback der äußeren Transaktion ließe ``convoy`` und ``route`` verfallen,
    # und das Nachladen in der Antwort scheiterte (MissingGreenlet).
    try:
        async with db.begin_nested():
            neu = await fahrt_svc.umgeplant(db, convoy)
        if neu:
            await db.commit()
    except Exception:
        logger.exception("Fahrtaufzeichnung: Plan-Fassung für Konvoi %s fehlgeschlagen", convoy_id)

    # Fuel analysis
    fuel_analysis = _halteanalyse(
        convoy, route_data["distance_m"], route_coords, convoy_duration_s, faehren,
        await teilung_svc.fahrzeuge_im_ausdruck(db, convoy),
    )
    await _rastplaetze_anhaengen(db, convoy, fuel_analysis, route_coords)

    return {
        "id": route.id,
        "convoy_id": route.convoy_id,
        "distance_m": route.distance_m,
        "duration_s": route.duration_s,
        "routing_params": route.routing_params,
        "geojson": route_data["geometry"],
        "fuel_analysis": fuel_analysis,
        "kanalwechsel": kanalwechsel,
        "durchfahrtshoehen": durchfahrtshoehen,
        "bruecken": None,
        "baustellen": None,
        "gewichtsgrenzen": gewichtsgrenzen,
        "durchfahrtsverbote": durchfahrtsverbote,
        "linksabbieger": route.linksabbieger,
        "faehren": faehren,
        "planned_departure": route_planned_departure,
        "planned_arrival": route_planned_arrival,
    }


@router.post("/{convoy_id}/halte/neu-verteilen")
async def halte_neu_verteilen(
    convoy_id: uuid.UUID,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Veraltete übernommene Halte durch die aktuelle Empfehlung ersetzen.

    Nur auf Knopfdruck — die Analyse meldet in ``neu_verteilen``, *dass* es
    nötig ist. Entfernt werden nur unberührte Vorschläge, die nicht mehr
    passen; die fehlenden Halte kommen als neue Vorschläge hinzu, ans
    Listenende und mit ``pending_placement``, damit die folgende Berechnung sie
    einsortiert wie jeden übernommenen Vorschlag. In einem Commit: zwischen
    Löschen und Anlegen soll keine Planung ohne Halte stehen.
    """
    user, org, role = ctx
    if (await get_convoy_access(convoy_id, user, db, require="write", role=role)).organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")
    convoy = (
        await db.execute(
            select(Convoy).where(Convoy.id == convoy_id).options(
                selectinload(Convoy.waypoints),
                selectinload(Convoy.convoy_vehicles).selectinload(ConvoyVehicle.vehicle),
            )
        )
    ).scalar_one()
    route = (await db.execute(select(Route).where(Route.convoy_id == convoy_id))).scalar_one_or_none()
    line = geo_svc.linestring_to_geojson(route.geometry) if route is not None and route.geometry is not None else None
    if route is None or route.distance_m is None or not line:
        raise HTTPException(status_code=409, detail="Noch keine Route berechnet")
    route_coords = line["coordinates"]

    faehren = route.faehren or []
    veraltet, fehlend = _vorschlaege_abgleichen(
        convoy, route.distance_m, route_coords,
        max(0.0, (route.duration_s or 0) - faehre_svc.dauer_gesamt_s(faehren)), faehren,
    )
    if not veraltet:
        return {"entfernt": 0, "hinzugefuegt": 0}

    weg = set(veraltet)
    for wp in list(convoy.waypoints):
        if str(wp.id) in weg:
            await db.delete(wp)
    naechster = max((wp.order_index for wp in convoy.waypoints), default=-1) + 1
    for i, halt in enumerate(fehlend):
        pos = halt.get("stop_position")
        if not pos:
            continue
        db.add(Waypoint(
            convoy_id=convoy.id,
            name=halte_vorschlag.NAME[halt["kind"]],
            type="technical_stop",
            halt_purpose="rest" if halt["is_rest"] else None,
            location=geo_svc.point_to_wkt(pos["lat"], pos["lon"]),
            hold_duration_min=halt["duration_min"],
            order_index=naechster + i,
            pending_placement=True,
            vorschlag_art=halt["kind"],
        ))
    await db.commit()
    return {"entfernt": len(weg), "hinzugefuegt": len(fehlend)}


@router.post("/{convoy_id}/route/bruecken", response_model=BrueckenPruefung)
async def bruecken_pruefen(
    convoy_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Brücken über der gespeicherten Route ohne bekannte Höhe suchen (Overpass).

    Eigener Aufruf nach der Berechnung, wie die Tankstellen: die Abfrage kann
    dauern, und die Route soll nicht an einem fremden Dienst hängen. Das
    Ergebnis wird an der Route gespeichert, damit Marschbefehl und MCP es haben.
    """
    await _load_convoy(convoy_id, current_user, db, require="write")
    route = (await db.execute(select(Route).where(Route.convoy_id == convoy_id))).scalar_one_or_none()
    if route is None or route.geometry is None:
        raise HTTPException(status_code=404, detail="No route calculated yet")
    line = geo_svc.linestring_to_geojson(route.geometry)
    coords = (line or {}).get("coordinates", [])
    if len(coords) < 2:
        raise HTTPException(status_code=404, detail="No route calculated yet")

    # Die Abfrage dauert; die Sitzung hält dabei keine Transaktion offen.
    await db.commit()
    try:
        elemente = await overpass_svc.bruecken_entlang(coords)
    except overpass_svc.OverpassNichtBereit as exc:
        # Eigene Instanz baut oder hat eine andere Region: sagen, was los ist,
        # statt „nicht erreichbar" — sie kommt von selbst wieder.
        raise HTTPException(status_code=503, detail=overpass_lokal.MELDUNG[exc.grund])
    except Exception as exc:
        logger.warning("Bridge lookup failed for convoy %s: %s", convoy_id, exc)
        raise HTTPException(status_code=502, detail="Brückendaten nicht verfügbar")

    # Wurde inzwischen neu berechnet, gehört das Ergebnis zur alten Linie.
    await db.refresh(route)
    aktuell = geo_svc.linestring_to_geojson(route.geometry) if route.geometry is not None else None
    if (aktuell or {}).get("coordinates") != coords:
        raise HTTPException(status_code=409, detail="Route wurde inzwischen neu berechnet")

    route.bruecken = {
        "geprueft_at": datetime.now(timezone.utc).isoformat(),
        "eintraege": bruecken_svc.kreuzungen(
            coords, elemente, route.durchfahrtshoehen or [], route.schnellstrassen or []
        ),
    }
    await db.commit()
    return route.bruecken


@router.post("/{convoy_id}/route/baustellen", response_model=BaustellenPruefung)
async def baustellen_pruefen(
    convoy_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Breite und Gewicht an Autobahnbaustellen gegen den Verband prüfen.

    Eigener Aufruf nach der Berechnung wie bei den Brücken, und wiederholbar:
    Baustellen wechseln, auch wenn die Route bleibt. Gespeichert an der Route,
    damit Marschbefehl, Roadbook und MCP denselben Stand haben.
    """
    convoy = await _load_convoy(convoy_id, current_user, db, require="write")
    route = (await db.execute(select(Route).where(Route.convoy_id == convoy_id))).scalar_one_or_none()
    line = geo_svc.linestring_to_geojson(route.geometry) if route is not None and route.geometry is not None else None
    coords = (line or {}).get("coordinates", [])
    if route is None or len(coords) < 2:
        raise HTTPException(status_code=404, detail="No route calculated yet")

    fahrzeuge, _ = await teilung_svc.fahrzeuge_fuer_route(db, convoy)
    breiten = [v.width_cm for v in fahrzeuge if v.width_cm]
    breite_m = max(breiten) / 100 if breiten else None
    gewicht_t = routing_svc.verbandsgrenzen(fahrzeuge).get("max_weight_t")
    abmarsch, _ = _stored_route_times(convoy, route)
    durchfahrt = zeitplan_svc.durchfahrtszeit(convoy, route, coords)

    # Der Abruf dauert; die Sitzung hält dabei keine Transaktion offen.
    await db.commit()
    try:
        meldungen, stand, ausgefallen = await autobahn_svc.baustellen_stand()
    except Exception as exc:
        logger.warning("Roadworks lookup failed for convoy %s: %s", convoy_id, exc)
        raise HTTPException(status_code=502, detail="Baustellendaten der Autobahn GmbH nicht verfügbar")
    befund = await asyncio.to_thread(
        baustellen_svc.pruefen, coords, meldungen,
        breite_m=breite_m, gewicht_t=gewicht_t, durchfahrt=durchfahrt,
        jetzt=datetime.now(ZoneInfo("Europe/Berlin")).replace(tzinfo=None),
    )

    # Wurde inzwischen neu berechnet, gehört das Ergebnis zur alten Linie.
    await db.refresh(route)
    aktuell = geo_svc.linestring_to_geojson(route.geometry) if route.geometry is not None else None
    if (aktuell or {}).get("coordinates") != coords:
        raise HTTPException(status_code=409, detail="Route wurde inzwischen neu berechnet")

    route.baustellen = {
        "geprueft_at": stand.isoformat(),
        "breite_m": breite_m,
        "gewicht_t": gewicht_t,
        "ohne_breite": len(fahrzeuge) - len(breiten),
        "abmarsch": abmarsch.isoformat() if abmarsch else None,
        "ausgefallen": ausgefallen,
        **befund,
    }
    await db.commit()
    return route.baustellen


def _teilungsvermerke(teilungen: list[dict], convoy: Convoy) -> dict[str, list[str]]:
    """Je Wegpunkt, was dort geteilt oder zusammengeführt wird; an einer Gruppe ihr Treffpunkt als ``ziel``."""
    eigene = {str(w.id) for w in convoy.waypoints}
    aus: dict[str, list[str]] = {}
    for t in teilungen:
        stelle = t["wegpunkt_id"] if t["wegpunkt_id"] in eigene else "ziel" if t["art"] == "Treffpunkt" else None
        if stelle:
            aus.setdefault(stelle, []).append(pdf_svc.teilung_text(t))
    return aus


@router.get("/{convoy_id}/export/gpx")
async def export_gpx(
    convoy_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    convoy = await _load_convoy(convoy_id, current_user, db, require="read")
    route_result = await db.execute(select(Route).where(Route.convoy_id == convoy_id))
    route = route_result.scalar_one_or_none()
    if not route:
        raise HTTPException(status_code=404, detail="No route calculated yet")

    line = geo_svc.linestring_to_geojson(route.geometry)
    coords = line["coordinates"] if line else []
    vermerke = _teilungsvermerke(teilung_svc.ereignisse(await teilung_svc.uebersicht(db, convoy_id)), convoy)
    waypoints = [
        {
            **geo_svc.waypoint_coords(w), "name": w.name,
            "notes": "\n".join([*([w.notes] if w.notes else []), *vermerke.get(str(w.id), [])]) or w.notes,
        }
        for w in convoy.waypoints
    ]
    gpx_content = export_svc.build_gpx(convoy.name, waypoints, coords)

    return PlainTextResponse(
        content=gpx_content,
        media_type="application/gpx+xml",
        headers=_attachment(f"{convoy.name}.gpx"),
    )


@router.get("/{convoy_id}/export/json")
async def export_json(
    convoy_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    convoy = await _load_convoy(convoy_id, current_user, db, require="read")
    waypoints = [
        {**geo_svc.waypoint_coords(w), "name": w.name, "type": w.type, "notes": w.notes,
         "planned_arrival": w.planned_arrival.isoformat() if w.planned_arrival else None,
         "planned_departure": w.planned_departure.isoformat() if w.planned_departure else None,
         "hold_duration_min": w.hold_duration_min}
        for w in convoy.waypoints
    ]
    vehicles = [
        {"name": cv.vehicle.name, "callsign": cv.vehicle.callsign,
         "license_plate": cv.vehicle.license_plate, "position": cv.position,
         "propulsion": getattr(cv.vehicle, "propulsion", "combustion")}
        for cv in convoy.convoy_vehicles
    ]
    json_content = export_svc.build_json_export(convoy, waypoints, vehicles)
    return PlainTextResponse(
        content=json_content,
        media_type="application/json",
        headers=_attachment(f"{convoy.name}.json"),
    )


async def _marschbefehl_daten(convoy_id: uuid.UUID, current_user: User, db: AsyncSession) -> tuple[tuple, list[dict]]:
    """Was der Marschbefehl braucht — für das PDF und für die Word-Vorlage
    derselbe Aufbau, damit beide nicht auseinanderlaufen. Dazu die Teilungen."""
    convoy = await _load_convoy(convoy_id, current_user, db, require="read")
    route_result = await db.execute(select(Route).where(Route.convoy_id == convoy_id))
    route = route_result.scalar_one_or_none()
    line = geo_svc.linestring_to_geojson(route.geometry) if route and route.geometry is not None else None
    marschfolge = await teilung_svc.fahrzeuge_im_ausdruck(db, convoy)
    zusammengelegt = _zusammengelegte_halte(convoy, route, (line or {}).get("coordinates", []), marschfolge)

    waypoints = [
        {
            **geo_svc.waypoint_coords(w),
            "name": w.name,
            "type": w.type,
            "notes": w.notes,
            "halt_purpose": getattr(w, "halt_purpose", None),
            "hold_duration_min": w.hold_duration_min,
            "planned_arrival": w.planned_arrival.isoformat() if w.planned_arrival else None,
            "planned_departure": w.planned_departure.isoformat() if w.planned_departure else None,
            "zusammengelegt": zusammengelegt.get(str(w.id), []),
        }
        for w in convoy.waypoints
    ]
    vehicles = [
        {
            "name": cv.vehicle.name,
            "callsign": cv.vehicle.callsign,
            "license_plate": cv.vehicle.license_plate,
            "height_cm": cv.vehicle.height_cm,
            "weight_kg": cv.vehicle.weight_kg,
            "convoy_role": cv.vehicle.convoy_role,
            "position": cv.position,
            "sonderfunktion": cv.sonderfunktion,
            "mobile_phone": cv.mobile_phone,
        }
        for cv in marschfolge
    ]

    kanalwechsel = route.kanalwechsel if route else None
    durchfahrtshoehen = route.durchfahrtshoehen if route else None
    bruecken = route.bruecken if route else None
    gewichtsgrenzen = route.gewichtsgrenzen if route else None
    teilungen = teilung_svc.ereignisse(await teilung_svc.uebersicht(db, convoy_id))
    return (convoy, waypoints, vehicles, route, kanalwechsel, durchfahrtshoehen, bruecken, gewichtsgrenzen), teilungen


@router.get("/{convoy_id}/export/pdf")
async def export_pdf(
    convoy_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    daten, teilungen = await _marschbefehl_daten(convoy_id, current_user, db)
    convoy = daten[0]
    # PDF generation (FPDF, font loading, many tables) is CPU-bound and
    # blocking — run it in the default thread pool so it does not stall the
    # event loop for concurrent requests.
    loop = asyncio.get_running_loop()
    pdf_bytes = await loop.run_in_executor(
        None, functools.partial(pdf_svc.generate_marschbefehl, *daten, teilungen=teilungen)
    )
    filename = f"Marschbefehl_{convoy.name.replace(' ', '_')}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers=_attachment(filename),
    )


@router.get("/{convoy_id}/export/docx")
async def export_docx(
    convoy_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Marschbefehl aus der Word-Vorlage der Organisation, ohne eigene aus der
    Beispielvorlage (``services/marschbefehl_vorlage.py``)."""
    daten, teilungen = await _marschbefehl_daten(convoy_id, current_user, db)
    convoy, waypoints, vehicles, route, kanalwechsel, hoehen, _bruecken, gewichte = daten
    org_name = None
    if convoy.organization_id is not None:
        org = await db.get(Organization, convoy.organization_id)
        org_name = org.name if org else None
    vorlage = await vorlage_routen.vorlage_fuer(db, convoy.organization_id)
    werte = vorlage_svc.kontext(
        convoy, waypoints, vehicles, route, kanalwechsel, hoehen, gewichte, org_name=org_name, teilungen=teilungen,
    )
    loop = asyncio.get_running_loop()
    try:
        inhalt = await loop.run_in_executor(None, vorlage_svc.fuellen, vorlage, werte)
    except vorlage_svc.VorlageFehler as exc:
        # Beim Hochladen geprüft — kommt also nur bei einer Vorlage aus einer
        # älteren Fassung, die ein Feld nicht mehr kennt.
        raise HTTPException(status_code=422, detail=f"Die Marschbefehl-Vorlage passt nicht: {exc}")
    return Response(
        content=inhalt,
        media_type=vorlage_svc.DOCX_MIME,
        headers=_attachment(f"Marschbefehl_{convoy.name.replace(' ', '_')}.docx"),
    )


@router.get("/{convoy_id}/export/roadbook")
async def export_roadbook(
    convoy_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Roadbook: Übersichtskarte und alle Navigationsanweisungen als PDF."""
    convoy = await _load_convoy(convoy_id, current_user, db, require="read")
    route = (
        await db.execute(select(Route).where(Route.convoy_id == convoy_id))
    ).scalar_one_or_none()
    line = geo_svc.linestring_to_geojson(route.geometry) if route and route.geometry is not None else None
    coords = (line or {}).get("coordinates", [])
    if route is None or len(coords) < 2:
        raise HTTPException(status_code=404, detail="Noch keine Route berechnet")

    located = [(wp, c) for wp in convoy.waypoints if (c := _waypoint_latlon(wp)) is not None]
    start = geo_svc.wkb_to_point(convoy.start_point)
    end = geo_svc.wkb_to_point(convoy.end_point)
    start_ll = (start["lat"], start["lon"]) if start else (coords[0][1], coords[0][0])
    end_ll = (end["lat"], end["lon"]) if end else (coords[-1][1], coords[-1][0])

    # Ohne Karte gibt es trotzdem ein Roadbook — die Anweisungen sind der Kern.
    try:
        map_jpeg = await static_map_svc.render_route_map(
            coords, roadbook_svc.map_markers(start_ll, end_ll, located)
        )
    except Exception:
        logger.exception("Roadbook map rendering failed for convoy %s", convoy_id)
        map_jpeg = None

    departure, arrival = _stored_route_times(convoy, route)
    marschfolge = await teilung_svc.fahrzeuge_im_ausdruck(db, convoy)
    teilungen = teilung_svc.ereignisse(await teilung_svc.uebersicht(db, convoy_id))
    loop = asyncio.get_running_loop()
    pdf_bytes = await loop.run_in_executor(
        None,
        roadbook_svc.generate_roadbook,
        convoy, route, [wp for wp, _ in located], map_jpeg, departure, arrival,
        _zusammengelegte_halte(convoy, route, coords, marschfolge), _teilungsvermerke(teilungen, convoy),
    )
    filename = f"Roadbook_{convoy.name.replace(' ', '_')}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers=_attachment(filename),
    )


@router.post("/{convoy_id}/import/gpx")
async def import_gpx(
    convoy_id: uuid.UUID,
    mode: Literal["add", "replace"] = Query(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await get_convoy_access(convoy_id, current_user, db, require="write")
    content = await file.read(_MAX_UPLOAD_BYTES + 1)
    if len(content) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 10 MB)")
    try:
        result = importer_svc.parse_gpx(content)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return await _apply_import(convoy_id, result, mode, db)


@router.post("/{convoy_id}/import/geojson")
async def import_geojson(
    convoy_id: uuid.UUID,
    mode: Literal["add", "replace"] = Query(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await get_convoy_access(convoy_id, current_user, db, require="write")
    content = await file.read(_MAX_UPLOAD_BYTES + 1)
    if len(content) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 10 MB)")
    try:
        result = importer_svc.parse_geojson(content)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return await _apply_import(convoy_id, result, mode, db)


@router.get("/{convoy_id}/fuel-stations")
async def find_fuel_stations(
    convoy_id: uuid.UUID,
    lat: float,
    lon: float,
    radius_m: int = Query(3000, ge=100, le=50000),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Find fuel stations near (lat, lon) – typically the recommended stop position."""
    if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        raise HTTPException(status_code=422, detail="Invalid coordinates")
    if not (100 <= radius_m <= 50_000):
        raise HTTPException(status_code=422, detail="radius_m must be between 100 and 50000")
    await _load_convoy(convoy_id, current_user, db, require="read")
    try:
        stations = await overpass_svc.find_fuel_stations(lat, lon, radius_m)
    except overpass_svc.OverpassNichtBereit as exc:
        raise HTTPException(status_code=503, detail=overpass_lokal.MELDUNG[exc.grund])
    return stations


# Public share endpoint
@router.get("/share/{token}", tags=["share"])
async def get_shared_convoy(token: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Convoy)
        .where(Convoy.share_token == token)
        .options(
            selectinload(Convoy.waypoints),
            selectinload(Convoy.convoy_vehicles).selectinload(ConvoyVehicle.vehicle),
        )
    )
    convoy = result.scalar_one_or_none()
    if not convoy:
        raise HTTPException(status_code=404, detail="Not found")

    route_result = await db.execute(select(Route).where(Route.convoy_id == convoy.id))
    route = route_result.scalar_one_or_none()
    geojson = geo_svc.linestring_to_geojson(route.geometry) if route else None
    # Vermerk „zugleich Technischer Halt“ wie am Fahrer-Link (`TrackWaypoint`): nur Art
    # und empfohlene Dauer, keine Wegpunkt-ID, kein km — der Link ist öffentlich.
    zusammengelegt = _zusammengelegte_halte(convoy, route, (geojson or {}).get("coordinates", []))

    return {
        "name": convoy.name,
        "organization": convoy.organization,
        "start_time": convoy.start_time,
        "waypoints": [
            {**geo_svc.waypoint_coords(w), "name": w.name, "type": w.type,
             "planned_arrival": w.planned_arrival, "planned_departure": w.planned_departure,
             "halt_purpose": getattr(w, "halt_purpose", None),
             "hold_duration_min": w.hold_duration_min or 0,
             "zusammengelegt": [
                 {"kind": z["kind"], "duration_min": z["duration_min"]}
                 for z in zusammengelegt.get(str(w.id), [])
             ]}
            for w in convoy.waypoints
        ],
        "geojson": geojson,
    }
