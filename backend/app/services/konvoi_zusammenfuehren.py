"""Fahrzeuge einer Gruppe in ihren Stamm zurückholen, und das rückgängig machen.

Umgezogen wird wie beim Teilen (``konvoi_teilen._umziehen``), unter derselben Sperre und
ohne Commit; danach gehört ``konvoi_teilen.nachziehen`` gerufen. Sind alle zurück, ist die
Gruppe abgeschlossen und bleibt mit ihrer Strecke stehen (``GruppenFahrt``).
"""

import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Literal

from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.convoy import Convoy, ConvoyVehicle
from app.models.geplante_teilung import GeplanteTeilung
from app.models.public_tracker import PublicTracker, PublicTrackerConvoy
from app.models.route import Route
from app.models.share_link import ConvoyShareLink
from app.models.vehicle import Vehicle
from app.models.waypoint import Waypoint
from app.models.zusammenfuehrung import GruppenFahrt, Zusammenfuehrung
from app.services import geometry as geo_svc
from app.services import gruppen, konvoi_teilen, waypoint_order
from app.services.aktionsseite import _ziel
from app.services.konvoi_teilen import SPITZE, Abgelehnt
from app.services.org_export import zeile
from app.services.positionsverlauf import abstand_m
from app.services.wiederherstellung import zeile_zurueck

SCHLUSS = "schließender"
RUECKGAENGIG_BIS = timedelta(hours=1)
ALTES_ZIEL = "Bisheriges Ziel"
# Näher am alten ist ein neues Ziel dasselbe, etwa „zurück zum Start“ bei einer Rundfahrt.
GLEICHES_ZIEL_M = 100.0

EIGENER_ZIELPUNKT = (
    "Auf der Aktionsseite „{}“ hat der Konvoi einen eigenen Zielpunkt, und der bleibt. "
    "Ein Admin kann ihn dort ändern."
)


@dataclass
class Ergebnis:
    stamm_id: uuid.UUID
    hinweise: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)  # gesperrte Slugs, nach dem Commit zu trennen
    seiten: list[str] = field(default_factory=list)  # Slugs, deren Zwischenspeicher zu leeren ist


def _json(obj) -> dict:
    return json.loads(json.dumps(zeile(obj), default=str))


async def _frisch(db: AsyncSession, convoy_id: uuid.UUID) -> Convoy | None:
    """Unter der Sperre gelesen: Ein zweiter Klick hat bis hier gewartet."""
    return (await db.scalars(
        select(Convoy).where(Convoy.id == convoy_id).execution_options(populate_existing=True)
    )).one_or_none()


async def _familie_sperren(db: AsyncSession, gruppe_id: uuid.UUID) -> tuple[Convoy, Convoy]:
    stamm_id = await gruppen.sperren(db, gruppe_id)
    gruppe = await _frisch(db, gruppe_id) if stamm_id else None
    if gruppe is None:
        raise Abgelehnt(404, "Konvoi nicht gefunden")
    if stamm_id == gruppe_id:
        raise Abgelehnt(409, "Dieser Konvoi ist keine Gruppe eines geteilten Konvois.")
    return await _frisch(db, stamm_id), gruppe


async def _wegpunkte(db: AsyncSession, convoy_id: uuid.UUID) -> list[Waypoint]:
    return list(await db.scalars(
        select(Waypoint).where(Waypoint.convoy_id == convoy_id)
        .order_by(Waypoint.order_index, Waypoint.id).execution_options(populate_existing=True)
    ))


async def _marsch(db: AsyncSession, *convoy_ids: uuid.UUID) -> list[list]:
    return [
        [str(z.convoy_id), str(z.vehicle_id), z.position, z.sonderfunktion,
         z.umgezogen_at and z.umgezogen_at.isoformat()]
        for z in await db.execute(
            select(
                ConvoyVehicle.convoy_id, ConvoyVehicle.vehicle_id, ConvoyVehicle.position,
                ConvoyVehicle.sonderfunktion, ConvoyVehicle.umgezogen_at,
            )
            .where(ConvoyVehicle.convoy_id.in_(convoy_ids))
            .order_by(ConvoyVehicle.convoy_id, ConvoyVehicle.vehicle_id)
        )
    ]


async def _stand(db: AsyncSession, stamm_id: uuid.UUID, gruppe_id: uuid.UUID) -> str:
    """Der Planungsstand als Hash. Ohne alles, was die Routenberechnung selbst schreibt."""
    stamm = await _frisch(db, stamm_id)
    daten = [
        stamm.start_time and stamm.start_time.isoformat(),
        geo_svc.wkb_to_point(stamm.start_point), geo_svc.wkb_to_point(stamm.end_point),
        [
            [str(w.id), w.name, w.type, geo_svc.waypoint_coords(w),
             w.abfahrt_fest and w.abfahrt_fest.isoformat(), None if w.abfahrt_fest else w.hold_duration_min]
            for w in await _wegpunkte(db, stamm_id)
        ],
        await _marsch(db, stamm_id, gruppe_id),
    ]
    return hashlib.sha256(json.dumps(daten, sort_keys=True).encode()).hexdigest()


async def _seiten(db: AsyncSession, *convoy_ids: uuid.UUID) -> list[str]:
    return list(await db.scalars(select(PublicTracker.slug).where(PublicTracker.id.in_(
        select(PublicTrackerConvoy.tracker_id).where(PublicTrackerConvoy.convoy_id.in_(convoy_ids))
    ))))


def _lage(w: Waypoint) -> tuple[float, float] | None:
    c = geo_svc.waypoint_coords(w)
    return None if c["lat"] is None else (c["lat"], c["lon"])


async def _strecke_verlaengern(
    db: AsyncSession, stamm: Convoy, treffpunkt: tuple[str, float, float] | None,
    ziel: Literal["start"] | tuple[float, float] | None, route: Route | None,
) -> bool:
    """Altes Ziel und Treffpunkt ans Ende der Wegpunkte. Ob sich das Ziel geändert hat."""
    alt, neu = geo_svc.wkb_to_point(stamm.end_point), None
    if ziel == "start":
        start = geo_svc.wkb_to_point(stamm.start_point)
        if start is None:
            raise Abgelehnt(422, "Der Konvoi hat keinen Startpunkt – bitte ein Ziel wählen.")
        neu = (start["lat"], start["lon"])
    elif ziel is not None:
        neu = ziel
    if neu and alt and abstand_m(alt["lat"], alt["lon"], *neu) <= GLEICHES_ZIEL_M:
        neu = None
    dazu = []
    if neu and alt:
        dazu.append((ALTES_ZIEL, alt["lat"], alt["lon"], stamm.ziel_zufahrt_ausnahme))
    if treffpunkt:
        dazu.append((*treffpunkt, False))
    # Vorgeschlagene Halte bekommen ihren Platz wie in der Berechnung danach: Sonst sähe
    # „Rückgängig“ deren Einordnen als Änderung von Hand.
    linie = (route is not None and geo_svc.linestring_to_geojson(route.geometry)) or {}
    wegpunkte = waypoint_order.visiting_order(
        await _wegpunkte(db, stamm.id), _lage, linie.get("coordinates", [])
    )
    for i, w in enumerate(wegpunkte):
        w.order_index, w.pending_placement = i, False
    nr = len(wegpunkte)
    for i, (name, lat, lon, ausnahme) in enumerate(dazu):
        db.add(Waypoint(
            convoy_id=stamm.id, name=name[:100], location=geo_svc.point_to_wkt(lat, lon),
            order_index=nr + i, zufahrt_ausnahme=ausnahme,
        ))
    if neu:
        stamm.end_point = geo_svc.point_to_wkt(*neu)
        stamm.ziel_zufahrt_ausnahme = False
    return neu is not None


async def _plan_setzen(db: AsyncSession, gruppe_id: uuid.UUID, wann: datetime | None) -> None:
    """Die geplante Teilung dieser Gruppe, falls es eine gibt, ist erledigt oder wieder offen."""
    werte = {"zusammengefuehrt_at": wann, "automatisch": None}
    if wann is None:
        werte |= {"auto_treffpunkt_aus": True, "treffpunkt_alle_seit": None}
    await db.execute(
        update(GeplanteTeilung).where(GeplanteTeilung.gruppe_id == gruppe_id).values(**werte)
        .execution_options(synchronize_session=False)
    )


async def zusammenfuehren(
    db: AsyncSession,
    gruppe_id: uuid.UUID,
    *,
    vehicle_ids: Sequence[uuid.UUID] | None = None,
    treffpunkt: tuple[str, float, float] | None = None,
    ziel: Literal["start"] | tuple[float, float] | None = None,
    marschfolge: Literal["hinten", "vorher"] = "hinten",
) -> Ergebnis:
    """Die Fahrzeuge der Gruppe (ohne ``vehicle_ids`` alle) zurück in den Stamm.

    Bleibt keines übrig, ist die Gruppe damit abgeschlossen. ``Abgelehnt``, wenn es nicht geht."""
    stamm, gruppe = await _familie_sperren(db, gruppe_id)
    if gruppe.zusammengefuehrt_at is not None:
        raise Abgelehnt(409, f"„{gruppe.name}“ ist schon zusammengeführt.")
    for k in (stamm, gruppe):
        if k.status == "completed":
            raise Abgelehnt(409, f"„{k.name}“ ist abgeschlossen – bitte erst wieder aktivieren.")
    await konvoi_teilen._bilanz_pruefen(db, stamm.id, gruppe.id)

    zeilen = konvoi_teilen._nach_marschfolge(await konvoi_teilen._zuordnungen(db, stamm.id, gruppe.id))
    im_stamm = [z for z in zeilen if z.convoy_id == stamm.id]
    in_gruppe = [z for z in zeilen if z.convoy_id == gruppe.id]
    gewaehlt = {z.vehicle_id for z in in_gruppe} if vehicle_ids is None else set(vehicle_ids)
    if not gewaehlt <= {z.vehicle_id for z in in_gruppe}:
        raise Abgelehnt(409, "Ein gewähltes Fahrzeug steht nicht mehr in dieser Gruppe – bitte neu laden.")
    if in_gruppe and not gewaehlt:
        raise Abgelehnt(422, "Bitte mindestens ein Fahrzeug wählen.")
    zurueck = [z for z in in_gruppe if z.vehicle_id in gewaehlt]
    rest = [z for z in in_gruppe if z.vehicle_id not in gewaehlt]

    wann = datetime.now(timezone.utc)
    route = (await db.scalars(
        select(Route).where(Route.convoy_id == stamm.id).execution_options(populate_existing=True)
    )).one_or_none()
    altes_ziel = await _ziel(db, stamm.id)
    eintrag = Zusammenfuehrung(
        id=uuid.uuid4(), stamm_id=stamm.id, gruppe_id=gruppe.id, wann=wann,
        ziel_lat=altes_ziel and altes_ziel[0], ziel_lon=altes_ziel and altes_ziel[1],
        route=route and route.geometry, distance_m=route and route.distance_m,
        vorher={
            "ziel": geo_svc.wkb_to_point(stamm.end_point),
            "ziel_zufahrt_ausnahme": stamm.ziel_zufahrt_ausnahme,
            "wegpunkte": [_json(w) for w in await _wegpunkte(db, stamm.id)],
            "route": route and _json(route),
            "marsch": await _marsch(db, stamm.id, gruppe.id),
            "gruppe_status": gruppe.status,
            "links": [],
            # Eigene Zielpunkte auf den Aktionsseiten: Wer sie danach ändert, soll die
            # Halte und Fotos am alten Ziel nicht verschieben.
            "seiten": {
                str(t): [lat, lon] for t, lat, lon in await db.execute(
                    select(
                        PublicTrackerConvoy.tracker_id, PublicTrackerConvoy.destination_lat,
                        PublicTrackerConvoy.destination_lon,
                    ).where(PublicTrackerConvoy.convoy_id == stamm.id)
                )
            },
        },
        nachher="",
    )
    db.add(eintrag)
    namen = dict((await db.execute(
        select(Vehicle.id, Vehicle.name).where(Vehicle.id.in_(gewaehlt))
    )).tuples().all())
    seit = dict((await db.execute(
        select(ConvoyVehicle.vehicle_id, ConvoyVehicle.umgezogen_at).where(ConvoyVehicle.convoy_id == gruppe.id)
    )).tuples().all())
    await db.flush()
    for z in zurueck:
        db.add(GruppenFahrt(
            gruppe_id=gruppe.id, vehicle_id=z.vehicle_id, zusammenfuehrung_id=eintrag.id,
            von=seit[z.vehicle_id] or gruppe.geteilt_at, bis=wann, reihenfolge=z.position,
            spitze=z.sonderfunktion == SPITZE, fahrzeug_name=namen[z.vehicle_id],
        ))
    neues_ziel = await _strecke_verlaengern(db, stamm, treffpunkt, ziel, route)
    await db.flush()

    ergebnis = Ergebnis(stamm.id, seiten=await _seiten(db, stamm.id, gruppe.id))
    await konvoi_teilen._umziehen(db, gruppe.id, stamm.id, [z.vehicle_id for z in zurueck], wann, fahrt=False)
    # Zwei Spitzen oder zwei Schließende widersprächen sich; es gilt, wer im Stamm fuhr.
    for funktion, name in ((SPITZE, "Spitzenführer"), (SCHLUSS, "Schließender")):
        doppelt = [z.vehicle_id for z in zurueck if z.sonderfunktion == funktion]
        if doppelt and any(z.sonderfunktion == funktion for z in im_stamm):
            await db.execute(
                update(ConvoyVehicle)
                .where(ConvoyVehicle.convoy_id == stamm.id, ConvoyVehicle.vehicle_id.in_(doppelt))
                .values(sonderfunktion=None).execution_options(synchronize_session=False)
            )
            ergebnis.hinweise += [f"„{namen[v]}“ ist nicht mehr {name}: Der Konvoi hat schon einen." for v in doppelt]
    damals = {uuid.UUID(v): i for i, v in enumerate(gruppe.marschfolge_vorher or [])}
    if marschfolge == "vorher" and damals:
        # Wer damals nicht dabei war, bleibt in seiner Reihenfolge hinten.
        folge = sorted(im_stamm + zurueck, key=lambda z: damals.get(z.vehicle_id, len(damals)))
    else:
        schluss = [z for z in im_stamm if z.sonderfunktion == SCHLUSS]
        folge = [z for z in im_stamm if z not in schluss] + zurueck + schluss
        if marschfolge == "vorher":
            ergebnis.hinweise.append(
                "Die Marschfolge vor der Teilung ist nicht bekannt – die Fahrzeuge stehen hinten."
            )
    await konvoi_teilen._nummerieren(db, stamm.id, folge)
    # Von hier aus lässt sich die Teilung selbst nicht mehr zurücknehmen.
    await db.execute(
        update(GeplanteTeilung).where(GeplanteTeilung.gruppe_id == gruppe.id).values(vorher=None, nachher=None)
        .execution_options(synchronize_session=False)
    )

    if rest:
        await konvoi_teilen._nummerieren(db, gruppe.id, rest)
        ergebnis.hinweise += konvoi_teilen._ohne_spitze(gruppe.name, in_gruppe, rest)
    else:
        gruppe.status, gruppe.abgeschlossen_at, gruppe.zusammengefuehrt_at = "completed", wann, wann
        gruppe.auto_aktivieren = False
        await _plan_setzen(db, gruppe.id, wann)
        links = (await db.execute(
            update(ConvoyShareLink)
            .where(ConvoyShareLink.convoy_id == gruppe.id, ConvoyShareLink.scope == "driver",
                   ConvoyShareLink.revoked.is_(False))
            .values(revoked=True).returning(ConvoyShareLink.id, ConvoyShareLink.slug)
            .execution_options(synchronize_session=False)
        )).all()
        ergebnis.links = [z.slug for z in links]
        if links:
            eintrag.vorher = {**eintrag.vorher, "links": [str(z.id) for z in links]}
            ergebnis.hinweise.append(
                f"Die eigenen Fahrer-Links von „{gruppe.name}“ sind gesperrt. Es gilt der Link von „{stamm.name}“."
            )
    if neues_ziel:
        ergebnis.hinweise += [
            EIGENER_ZIELPUNKT.format(titel) for titel in await db.scalars(
                select(PublicTracker.title).where(exists().where(
                    PublicTrackerConvoy.tracker_id == PublicTracker.id,
                    PublicTrackerConvoy.convoy_id == stamm.id, PublicTrackerConvoy.destination_lat.is_not(None),
                )).order_by(PublicTracker.title)
            )
        ]
    await db.flush()
    eintrag.nachher = await _stand(db, stamm.id, gruppe.id)
    await db.flush()
    return ergebnis


async def ruecknehmbar_bis(db: AsyncSession, gruppen_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, datetime]:
    """Bis wann „Rückgängig“ geht, je Gruppe — auch, wenn erst ein Teil zurück ist."""
    zeilen = await db.execute(
        select(Zusammenfuehrung.gruppe_id, func.max(Zusammenfuehrung.wann))
        .where(Zusammenfuehrung.gruppe_id.in_(gruppen_ids),
               Zusammenfuehrung.wann > datetime.now(timezone.utc) - RUECKGAENGIG_BIS)
        .group_by(Zusammenfuehrung.gruppe_id)
    )
    return {gruppe: wann + RUECKGAENGIG_BIS for gruppe, wann in zeilen}


async def rueckgaengig(db: AsyncSession, gruppe_id: uuid.UUID) -> Ergebnis:
    """Die letzte Zusammenführung der Gruppe zurücknehmen: Planungsstand wie davor,
    Positionen, Status und Gefahrenes bleiben."""
    stamm, gruppe = await _familie_sperren(db, gruppe_id)
    eintrag = (await db.scalars(
        select(Zusammenfuehrung).where(Zusammenfuehrung.gruppe_id == gruppe.id)
        .order_by(Zusammenfuehrung.wann.desc()).limit(1)
    )).one_or_none()
    if eintrag is None:
        raise Abgelehnt(409, f"„{gruppe.name}“ wurde nicht zusammengeführt.")
    if datetime.now(timezone.utc) - eintrag.wann > RUECKGAENGIG_BIS:
        raise Abgelehnt(409, "Rückgängig geht nur eine Stunde lang. Teile den Konvoi stattdessen neu.")
    if stamm.status == "completed":
        raise Abgelehnt(409, f"„{stamm.name}“ ist abgeschlossen – bitte erst wieder aktivieren.")
    await konvoi_teilen._bilanz_pruefen(db, stamm.id, gruppe.id)
    await konvoi_teilen._zuordnungen(db, stamm.id, gruppe.id)
    if await _stand(db, stamm.id, gruppe.id) != eintrag.nachher:
        raise Abgelehnt(
            409, "Startzeit, Ziel, Wegpunkte oder Marschfolge wurden inzwischen geändert – Rückgängig geht nicht mehr."
        )

    vorher = eintrag.vorher
    vorher_in = {uuid.UUID(v): uuid.UUID(k) for k, v, *_ in vorher["marsch"]}
    fahrzeuge = [v for v, k in vorher_in.items() if k == gruppe.id]
    jetzt_im_stamm = set(await db.scalars(
        select(ConvoyVehicle.vehicle_id).where(ConvoyVehicle.convoy_id == stamm.id)
    ))
    await konvoi_teilen._umziehen(
        db, stamm.id, gruppe.id, [v for v in fahrzeuge if v in jetzt_im_stamm], eintrag.wann
    )
    for konvoi, fahrzeug, position, funktion, umgezogen in vorher["marsch"]:
        await db.execute(
            update(ConvoyVehicle)
            .where(ConvoyVehicle.convoy_id == uuid.UUID(konvoi), ConvoyVehicle.vehicle_id == uuid.UUID(fahrzeug))
            .values(position=position, sonderfunktion=funktion,
                    umgezogen_at=umgezogen and datetime.fromisoformat(umgezogen))
            .execution_options(synchronize_session=False)
        )

    stamm.end_point = geo_svc.point_to_wkt(**vorher["ziel"]) if vorher["ziel"] else None
    stamm.ziel_zufahrt_ausnahme = vorher["ziel_zufahrt_ausnahme"]
    alte = {uuid.UUID(str(w["id"])): zeile_zurueck(Waypoint, w) for w in vorher["wegpunkte"]}
    for w in await _wegpunkte(db, stamm.id):
        if w.id not in alte:
            if await db.scalar(select(GeplanteTeilung.id).where(
                (GeplanteTeilung.wegpunkt_id == w.id) | (GeplanteTeilung.treffpunkt_id == w.id)
            ).limit(1)):
                raise Abgelehnt(
                    409, f"An „{w.name}“ ist inzwischen eine Teilung geplant – bitte erst entfernen oder ändern."
                )
            await db.delete(w)
            continue
        # Nur was die Berechnung schrieb; alles andere ist laut Hash unverändert.
        for feld in ("planned_arrival", "planned_departure", "hold_duration_min", "wartezeit_min", "order_index",
                     "pending_placement"):
            setattr(w, feld, alte[w.id][feld])
    await db.execute(
        delete(Route).where(Route.convoy_id == stamm.id).execution_options(synchronize_session="fetch")
    )
    if vorher["route"]:
        db.add(Route(**zeile_zurueck(Route, vorher["route"])))

    gruppe.status, gruppe.abgeschlossen_at, gruppe.zusammengefuehrt_at = vorher["gruppe_status"], None, None
    await _plan_setzen(db, gruppe.id, None)
    if vorher["links"]:
        await db.execute(
            update(ConvoyShareLink).where(ConvoyShareLink.id.in_([uuid.UUID(i) for i in vorher["links"]]))
            .values(revoked=False).execution_options(synchronize_session=False)
        )
    await db.delete(eintrag)
    await db.flush()
    return Ergebnis(stamm.id, seiten=await _seiten(db, stamm.id, gruppe.id))
