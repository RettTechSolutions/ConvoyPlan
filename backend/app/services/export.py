import json
from zoneinfo import ZoneInfo
from typing import Any

import gpxpy
import gpxpy.gpx

from app.services import fahrt_auswertung as ausw

_ZONE = ZoneInfo("Europe/Berlin")  # Namen sind Beschriftung wie im PDF; <time> bleibt UTC


def build_gpx(convoy_name: str, waypoints: list[Any], route_coords: list[list[float]]) -> str:
    """Generate GPX file content from convoy data."""
    gpx = gpxpy.gpx.GPX()
    gpx.name = convoy_name

    track = gpxpy.gpx.GPXTrack(name=convoy_name)
    gpx.tracks.append(track)
    segment = gpxpy.gpx.GPXTrackSegment()
    track.segments.append(segment)

    for lon, lat in route_coords:
        segment.points.append(gpxpy.gpx.GPXTrackPoint(lat, lon))

    for wp in waypoints:
        if wp.get("lat") and wp.get("lon"):
            wpt = gpxpy.gpx.GPXWaypoint(
                latitude=wp["lat"],
                longitude=wp["lon"],
                name=wp["name"],
                description=wp.get("notes", ""),
            )
            gpx.waypoints.append(wpt)

    return gpx.to_xml()


def build_fahrt_gpx(
    convoy_name: str,
    plaene: list[ausw.Plan],
    fahrzeuge: list[tuple[str, list[ausw.Punkt]]],
) -> str:
    """GPX der aufgezeichneten Fahrt: je Plan-Fassung ein Track „Geplant", je Fahrzeug
    ein Track mit Zeitstempeln (eine Lücke beginnt ein neues Segment), die Wegpunkte
    des ersten Plans als ``<wpt>``."""
    gpx = gpxpy.gpx.GPX()
    gpx.name = convoy_name

    for plan in plaene:
        titel = "Geplant"
        if len(plaene) > 1:
            # Mit Datum: ein Marsch über mehrere Tage hat jede Uhrzeit mehrmals.
            titel += f" (ab {plan.gueltig_ab.astimezone(_ZONE):%d.%m. %H:%M})"
        track = gpxpy.gpx.GPXTrack(name=titel)
        segment = gpxpy.gpx.GPXTrackSegment()
        track.segments.append(segment)
        for lon, lat in plan.coords:
            segment.points.append(gpxpy.gpx.GPXTrackPoint(lat, lon))
        gpx.tracks.append(track)

    for name, punkte in fahrzeuge:
        punkte = sorted(punkte, key=lambda p: p.t)
        neu_ab = {lk.ende for lk in ausw.luecken(punkte)}
        track = gpxpy.gpx.GPXTrack(name=name)
        segment = None
        for p in punkte:
            if segment is None or p.t in neu_ab:
                segment = gpxpy.gpx.GPXTrackSegment()
                track.segments.append(segment)
            segment.points.append(gpxpy.gpx.GPXTrackPoint(p.lat, p.lon, time=p.t))
        gpx.tracks.append(track)

    for wp in (plaene[0].wegpunkte if plaene else []):
        if wp.get("lat") is not None and wp.get("lon") is not None:
            gpx.waypoints.append(
                gpxpy.gpx.GPXWaypoint(latitude=wp["lat"], longitude=wp["lon"], name=wp.get("name", ""))
            )

    return gpx.to_xml()


def build_json_export(convoy: Any, waypoints: list[dict], vehicles: list[dict]) -> str:
    """Serialize full convoy data to JSON."""
    data = {
        "name": convoy.name,
        "organization": convoy.organization,
        "start_time": convoy.start_time.isoformat() if convoy.start_time else None,
        "speed_urban_kmh": convoy.speed_urban_kmh,
        "speed_rural_kmh": convoy.speed_rural_kmh,
        "vehicles": vehicles,
        "waypoints": waypoints,
    }
    return json.dumps(data, ensure_ascii=False, indent=2)
