"""Teilung und Treffpunkt eines Konvois vor der Abfahrt planen.

Die Gruppe ist bis zur Teilung ein Unterkonvoi ohne ``geteilt_at`` und ohne Fahrzeuge: Sie
gehört noch nicht zur Familie (``services/gruppen.py``), Fahrer-Link, Belegung und
Aktionsseite sehen sie nicht. Ihr Start ist der Teilungspunkt, ihr Ende der Treffpunkt, ihr
Abmarsch die Abfahrt des Stamms dort — alles abgeleitet (``abgleichen``,
``zeitplan.nachziehen``) und an der Gruppe nicht änderbar.

Gesperrt wird immer der **Stamm** aus dem Plan; ``gruppen.sperren`` mit der Kennung einer
vorbereiteten Gruppe sperrte nur sie. Committet wird hier nichts.
"""

import copy
import logging
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from geoalchemy2.shape import from_shape
from shapely.geometry import LineString
from sqlalchemy import delete, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from app.models.convoy import Convoy, ConvoyVehicle
from app.models.geplante_teilung import GeplanteTeilung
from app.models.public_tracker import PublicTrackerConvoy
from app.models.route import Route
from app.models.vehicle import Vehicle
from app.models.waypoint import Waypoint
from app.services import geometry as geo_svc
from app.services import fahrtaufzeichnung, gruppen, konvoi_teilen, routen_verbund, schedule, waypoint_order, zeitplan
from app.services.fuel import haversine_m
from app.services.konvoi_teilen import Abgelehnt
from app.services.ortungsgeraet import LAUFEND

logger = logging.getLogger(__name__)

Punkt = tuple[str, float, float]  # Name, lat, lon

VORBEREITET = "„{}“ ist eine geplante Gruppe. Sie entsteht erst mit der Teilung."
PUNKT_IN_TEILUNG = "„{}“ gehört zur geplanten Teilung „{}“. Bitte erst die Teilung entfernen oder ändern."
PUNKT_GEBRAUCHT = "Am Wegpunkt „{}“ hängt die Teilung „{}“, auch auf der Aktionsseite. Er lässt sich nicht mehr löschen."
VERALTET = "Die Teilung hat sich während der Berechnung geändert – bitte noch einmal berechnen."

# So weit darf ein Punkt wandern, ohne dass die Route der Gruppe neu muss.
GLEICHER_PUNKT_M = 5.0


# ── Regeln, ohne Datenbank ────────────────────────────────────────────────


@dataclass(frozen=True)
class Abschnitt:
    """Von wo bis wo eine Gruppe weg ist; ohne ``bis`` kommt sie nicht zurück."""

    name: str
    von: uuid.UUID
    bis: uuid.UUID | None
    fahrzeuge: frozenset[uuid.UUID]


def pruefen(abschnitte: Sequence[Abschnitt], folge: Sequence[uuid.UUID], im_stamm: Collection[uuid.UUID]) -> str | None:
    """Warum diese Teilungen mit dieser Wegpunktfolge nicht gehen; None: sie gehen."""
    platz = {w: i for i, w in enumerate(folge)}
    spannen = []
    for a in abschnitte:
        von = platz[a.von]
        bis = len(folge) if a.bis is None else platz[a.bis]
        if bis <= von:
            return f"Der Treffpunkt von „{a.name}“ läge vor der Teilung oder an ihr."
        spannen.append((a, von, bis))
    for i, (a, von, bis) in enumerate(spannen):
        weg = set(a.fahrzeuge)
        for b, b_von, b_bis in spannen[:i] + spannen[i + 1:]:
            if von < b_bis and b_von < bis and a.fahrzeuge & b.fahrzeuge:
                return f"Ein Fahrzeug wäre gleichzeitig in „{a.name}“ und „{b.name}“."
            if b_von <= von < b_bis:
                weg |= b.fahrzeuge
        if im_stamm and weg >= set(im_stamm):
            return "Mindestens ein Fahrzeug muss im Konvoi bleiben."
    return None


# ── Lesen ─────────────────────────────────────────────────────────────────


async def plaene(db: AsyncSession, stamm_id: uuid.UUID) -> list[GeplanteTeilung]:
    """In der Reihenfolge der Teilungspunkte."""
    return list(await db.scalars(
        select(GeplanteTeilung).join(Waypoint, Waypoint.id == GeplanteTeilung.wegpunkt_id)
        .where(GeplanteTeilung.stamm_id == stamm_id)
        .order_by(Waypoint.order_index, GeplanteTeilung.id)
        .execution_options(populate_existing=True)
    ))


async def plan_der_gruppe(db: AsyncSession, gruppe_id: uuid.UUID) -> GeplanteTeilung | None:
    return await db.scalar(select(GeplanteTeilung).where(GeplanteTeilung.gruppe_id == gruppe_id))


async def vorbereitete(db: AsyncSession, convoy_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, GeplanteTeilung]:
    """Welche dieser Konvois Gruppen sind, die es erst mit der Teilung gibt."""
    if not convoy_ids:
        return {}
    return {p.gruppe_id: p for p in await db.scalars(select(GeplanteTeilung).where(
        GeplanteTeilung.gruppe_id.in_(convoy_ids), GeplanteTeilung.geteilt_at.is_(None)
    ))}


def _offen(p: GeplanteTeilung) -> bool:
    return p.geteilt_at is None or (p.treffpunkt_id is not None and p.zusammengefuehrt_at is None)


def _ids(p: GeplanteTeilung) -> list[uuid.UUID]:
    return [uuid.UUID(v) for v in p.fahrzeuge]


def _lage(w: Waypoint) -> tuple[float, float] | None:
    c = geo_svc.waypoint_coords(w)
    return None if c["lat"] is None else (c["lat"], c["lon"])


async def _wegpunkte(db: AsyncSession, convoy_id: uuid.UUID) -> list[Waypoint]:
    return list(await db.scalars(
        select(Waypoint).where(Waypoint.convoy_id == convoy_id)
        .order_by(Waypoint.order_index, Waypoint.id).execution_options(populate_existing=True)
    ))


async def fahrzeuge_fuer_route(db: AsyncSession, convoy: Convoy) -> tuple[list[Vehicle], list[Vehicle]]:
    """(Fahrzeuge, nach deren Maßen geroutet wird; davon die, die erst zurückkommen).

    Der Stamm fährt den Rückweg mit allen: Nur nach den Verbliebenen geroutet, führte er
    unter eine Brücke, die ein Rückkehrer nicht passiert. *convoy* mit geladenen Fahrzeugen."""
    eigene = [cv.vehicle for cv in convoy.convoy_vehicles]
    plan = await plan_der_gruppe(db, convoy.id)
    if plan is not None and plan.geteilt_at is None:
        return list(await db.scalars(select(Vehicle).where(Vehicle.id.in_(_ids(plan))))), []
    zurueck = list(await db.scalars(
        select(Vehicle).join(ConvoyVehicle, ConvoyVehicle.vehicle_id == Vehicle.id)
        .where(ConvoyVehicle.convoy_id.in_(
            select(GeplanteTeilung.gruppe_id).where(
                GeplanteTeilung.stamm_id == convoy.id, GeplanteTeilung.geteilt_at.is_not(None),
                GeplanteTeilung.treffpunkt_id.is_not(None), GeplanteTeilung.zusammengefuehrt_at.is_(None),
            )
        ))
    ))
    return eigene + zurueck, zurueck


async def berechnung_abschliessen(db: AsyncSession, convoy: Convoy) -> bool:
    """Nach der Antwort von GraphHopper, vor dem Schreiben: die Familie sperren (Stamm zuerst, wie
    überall) und nachsehen, ob die Strecke noch zum Plan passt. False: Sie tut es nicht mehr."""
    with db.no_autoflush:
        plan = (await db.execute(
            select(GeplanteTeilung.stamm_id, GeplanteTeilung.geteilt_at)
            .where((GeplanteTeilung.gruppe_id == convoy.id) | (GeplanteTeilung.stamm_id == convoy.id)).limit(1)
        )).first()
        if plan is None:
            return True
        vorher = (convoy.geteilt_at, *(geo_svc.wkb_to_point(p) for p in (convoy.start_point, convoy.end_point)))
        if await gruppen.sperren(db, plan.stamm_id) is None:
            return False
        jetzt = (await db.execute(
            select(Convoy.geteilt_at, Convoy.start_point, Convoy.end_point, Convoy.start_time)
            .where(Convoy.id == convoy.id)
        )).first()
        if jetzt is None:
            return False
        await db.refresh(convoy, ["start_time"])
        return vorher == (jetzt.geteilt_at, geo_svc.wkb_to_point(jetzt.start_point), geo_svc.wkb_to_point(jetzt.end_point))


async def fahrzeuge_im_ausdruck(db: AsyncSession, convoy: Convoy) -> list[ConvoyVehicle]:
    """Die Marschfolge; bei einer vorbereiteten Gruppe die vorgemerkten aus dem Stamm."""
    plan = await plan_der_gruppe(db, convoy.id)
    if plan is None or plan.geteilt_at is not None:
        return list(convoy.convoy_vehicles)
    return list(await db.scalars(
        select(ConvoyVehicle).options(selectinload(ConvoyVehicle.vehicle))
        .where(ConvoyVehicle.convoy_id == plan.stamm_id, ConvoyVehicle.vehicle_id.in_(_ids(plan)))
        .order_by(ConvoyVehicle.position)
    ))


# ── Schreiben ─────────────────────────────────────────────────────────────


async def _stamm(db: AsyncSession, convoy_id: uuid.UUID, *, auch_fertig: bool = False) -> Convoy:
    """Gesperrt und unter der Sperre gelesen; nur ein Konvoi, der sich teilen lässt."""
    gesperrt = await gruppen.sperren(db, convoy_id)
    k = gesperrt and (await db.scalars(
        select(Convoy).where(Convoy.id == convoy_id).execution_options(populate_existing=True)
    )).one_or_none()
    if not k:
        raise Abgelehnt(404, "Konvoi nicht gefunden")
    if gesperrt != convoy_id or await plan_der_gruppe(db, convoy_id) is not None:
        raise Abgelehnt(409, "Eine Gruppe lässt sich nicht noch einmal teilen – bitte im ursprünglichen Konvoi planen.")
    if k.status == "completed" and not auch_fertig:
        raise Abgelehnt(409, "Der Konvoi ist abgeschlossen und lässt sich nicht mehr teilen.")
    return k


async def _plan(db: AsyncSession, stamm_id: uuid.UUID, plan_id: uuid.UUID) -> GeplanteTeilung:
    plan = await db.scalar(
        select(GeplanteTeilung).where(GeplanteTeilung.id == plan_id, GeplanteTeilung.stamm_id == stamm_id)
        .execution_options(populate_existing=True)
    )
    if plan is None:
        raise Abgelehnt(404, "Diese Teilung gibt es nicht mehr – bitte neu laden.")
    return plan


async def _im_stamm(db: AsyncSession, stamm_id: uuid.UUID) -> set[uuid.UUID]:
    return set(await db.scalars(select(ConvoyVehicle.vehicle_id).where(ConvoyVehicle.convoy_id == stamm_id)))


async def alle_pruefen(db: AsyncSession, stamm_id: uuid.UUID, *, nur_folge: bool = False) -> str | None:
    """``pruefen`` mit dem Stand der Datenbank, nach einer Änderung am Plan.

    *nur_folge* nach einer an den Wegpunkten: Wer wo mitfährt, kann sich ohne den Plan geändert
    haben und darf unterwegs keine Haltezeit blockieren; das steht als Hinweis in der Übersicht."""
    await db.flush()
    offene = [p for p in await plaene(db, stamm_id) if _offen(p)]
    if not offene:
        return None
    namen = dict((await db.execute(
        select(Convoy.id, Convoy.name).where(Convoy.id.in_([p.gruppe_id for p in offene]))
    )).tuples().all())
    im_stamm = await _im_stamm(db, stamm_id)
    # Schon geteilte fehlen im Stamm; für „einer muss bleiben“ zählt, wer dort noch steht.
    return pruefen(
        [
            Abschnitt(namen[p.gruppe_id], p.wegpunkt_id, p.treffpunkt_id, frozenset(() if nur_folge else _ids(p)))
            for p in offene
        ],
        [w.id for w in await _wegpunkte(db, stamm_id)],
        () if nur_folge else im_stamm | {v for p in offene if p.geteilt_at for v in _ids(p)},
    )


async def _anwenden(db: AsyncSession, stamm_id: uuid.UUID) -> None:
    if (grund := await alle_pruefen(db, stamm_id)) is not None:
        raise Abgelehnt(409, grund)
    await abgleichen(db, stamm_id)


def _platziert(w: Waypoint) -> None:
    if waypoint_order.is_pending(w):
        raise Abgelehnt(409, f"„{w.name}“ hat noch keinen Platz auf der Strecke – bitte erst die Route berechnen.")
    # „Halte neu verteilen“ ersetzt Vorschläge; ein Teilungspunkt bleibt.
    w.vorschlag_art = None


async def _treffpunkt(
    db: AsyncSession, stamm_id: uuid.UUID, wahl: uuid.UUID | Punkt | None
) -> Waypoint | None:
    if wahl is None:
        return None
    punkte = await _wegpunkte(db, stamm_id)
    if isinstance(wahl, uuid.UUID):
        w = next((w for w in punkte if w.id == wahl), None)
        if w is None:
            raise Abgelehnt(409, "Der gewählte Treffpunkt gehört nicht mehr zu diesem Konvoi – bitte neu laden.")
        _platziert(w)
        return w
    name, lat, lon = wahl
    w = Waypoint(
        id=uuid.uuid4(), convoy_id=stamm_id, name=name[:100], location=geo_svc.point_to_wkt(lat, lon),
        order_index=max((p.order_index for p in punkte), default=-1) + 1,
    )
    db.add(w)
    await db.flush()
    return w


async def _fahrzeuge(
    db: AsyncSession, stamm_id: uuid.UUID, gewaehlt: Sequence[uuid.UUID], schon: Collection[uuid.UUID] = ()
) -> list[str]:
    # Schon vorgemerkte dürfen gerade in einer anderen Gruppe unterwegs sein.
    if not set(gewaehlt) <= await _im_stamm(db, stamm_id) | set(schon):
        raise Abgelehnt(409, "Ein gewähltes Fahrzeug steht nicht mehr in diesem Konvoi – bitte neu laden.")
    return [str(v) for v in dict.fromkeys(gewaehlt)]


async def anlegen(
    db: AsyncSession, convoy_id: uuid.UUID, *, wegpunkt_id: uuid.UUID, name: str,
    fahrzeuge: Sequence[uuid.UUID], ziel: Punkt, treffpunkt: uuid.UUID | Punkt | None,
) -> GeplanteTeilung:
    stamm = await _stamm(db, convoy_id)
    wegpunkt = next((w for w in await _wegpunkte(db, stamm.id) if w.id == wegpunkt_id), None)
    if wegpunkt is None:
        raise Abgelehnt(409, "Der Teilungspunkt gehört nicht mehr zu diesem Konvoi – bitte neu laden.")
    _platziert(wegpunkt)
    vorgemerkt = await _fahrzeuge(db, stamm.id, fahrzeuge)
    treff = await _treffpunkt(db, stamm.id, treffpunkt)
    gruppe = Convoy(
        id=uuid.uuid4(), name=name, parent_convoy_id=stamm.id,
        end_point=geo_svc.point_to_wkt(ziel[1], ziel[2]),
        **{
            a.key: copy.deepcopy(getattr(stamm, a.key))
            for a in inspect(Convoy).column_attrs if a.key not in konvoi_teilen.NICHT_UEBERNOMMEN | {
                # Kommt mit der Teilung vom Stamm oder gilt nur für dessen Strecke.
                "status", "aktiv_seit", "abgeschlossen_at", "start_time", "start_point", "start_zufahrt_ausnahme",
                "ueberfahrten", "gemiedene_kreuzungen", "ablaufpunkt", "ablaufzeit", "marschraum",
            }
        },
    )
    db.add(gruppe)
    await db.flush()
    plan = GeplanteTeilung(
        id=uuid.uuid4(), stamm_id=stamm.id, gruppe_id=gruppe.id, wegpunkt_id=wegpunkt.id, fahrzeuge=vorgemerkt,
        # Hier gesetzt: ``zeitplan`` und ``abgleichen`` lesen sie vor dem ersten Nachladen.
        route_veraltet=True,
    )
    await _treffpunkt_setzen(db, plan, gruppe, treff, ziel)
    db.add(plan)
    await _anwenden(db, stamm.id)
    return plan


async def _treffpunkt_setzen(
    db: AsyncSession, plan: GeplanteTeilung, gruppe: Convoy, treff: Waypoint | None, ziel: Punkt
) -> None:
    """Mit Treffpunkt ist das Ziel ein Wegpunkt der Gruppe, ohne ihr Ende."""
    alt = plan.ziel_wegpunkt_id and await db.get(Waypoint, plan.ziel_wegpunkt_id)
    if treff is None:
        gruppe.end_point = geo_svc.point_to_wkt(ziel[1], ziel[2])
        plan.treffpunkt_id = plan.ziel_wegpunkt_id = None
        if alt:
            await db.delete(alt)
    else:
        plan.treffpunkt_id = treff.id
        if alt:
            alt.name, alt.location = ziel[0][:100], geo_svc.point_to_wkt(ziel[1], ziel[2])
        else:
            punkte = await _wegpunkte(db, gruppe.id)
            neu = Waypoint(
                id=uuid.uuid4(), convoy_id=gruppe.id, name=ziel[0][:100],
                location=geo_svc.point_to_wkt(ziel[1], ziel[2]),
                order_index=max((p.order_index for p in punkte), default=-1) + 1,
            )
            db.add(neu)
            await db.flush()
            plan.ziel_wegpunkt_id = neu.id
    plan.route_veraltet = True


async def aendern(
    db: AsyncSession, convoy_id: uuid.UUID, plan_id: uuid.UUID, *, name: str,
    fahrzeuge: Sequence[uuid.UUID], ziel: Punkt, treffpunkt: uuid.UUID | Punkt | None,
) -> GeplanteTeilung:
    stamm = await _stamm(db, convoy_id)
    plan = await _plan(db, stamm.id, plan_id)
    if plan.geteilt_at is not None:
        raise Abgelehnt(409, "Diese Gruppe fährt schon – geändert wird sie wie jeder Konvoi.")
    gruppe = await _konvoi(db, plan.gruppe_id)
    vorher = set(plan.fahrzeuge)
    gruppe.name, plan.fahrzeuge = name, await _fahrzeuge(db, stamm.id, fahrzeuge, _ids(plan))
    war_veraltet, alt = plan.route_veraltet, await _ziel_der_gruppe(db, plan, gruppe)
    alter_treff = plan.treffpunkt_id
    await _treffpunkt_setzen(db, plan, gruppe, await _treffpunkt(db, stamm.id, treffpunkt), ziel)
    if (
        alter_treff == plan.treffpunkt_id and vorher == set(plan.fahrzeuge)
        and alt and haversine_m(alt[1], alt[0], ziel[2], ziel[1]) <= GLEICHER_PUNKT_M
    ):
        plan.route_veraltet = war_veraltet
    await _anwenden(db, stamm.id)
    return plan


async def _konvoi(db: AsyncSession, convoy_id: uuid.UUID) -> Convoy:
    """Neu gelesen: Eine eben gesetzte Lage steht am Objekt noch als Text."""
    return (await db.scalars(
        select(Convoy).where(Convoy.id == convoy_id).execution_options(populate_existing=True)
    )).one()


async def _ziel_der_gruppe(db: AsyncSession, plan: GeplanteTeilung, gruppe: Convoy) -> tuple[float, float] | None:
    if plan.ziel_wegpunkt_id and (w := await db.get(Waypoint, plan.ziel_wegpunkt_id)):
        return _lage(w)
    p = geo_svc.wkb_to_point(gruppe.end_point)
    return p and (p["lat"], p["lon"])


async def entfernen(db: AsyncSession, convoy_id: uuid.UUID, plan_id: uuid.UUID) -> str:
    """Die Teilung verwerfen, mit ihrer vorbereiteten Gruppe. Deren Name.

    Der Treffpunkt bleibt als Wegpunkt des Stamms stehen: Er kann vorher schon einer gewesen sein."""
    # Auch nach dem Abschluss: Eine Gruppe, die es nie gab, hielte sonst die Bilanz auf.
    stamm = await _stamm(db, convoy_id, auch_fertig=True)
    plan = await _plan(db, stamm.id, plan_id)
    if plan.geteilt_at is not None:
        raise Abgelehnt(409, "Die Gruppe fährt schon. Führe sie zusammen, statt die Teilung zu entfernen.")
    gruppe = await _konvoi(db, plan.gruppe_id)
    name = gruppe.name
    await db.execute(delete(GeplanteTeilung).where(GeplanteTeilung.id == plan.id))
    await db.delete(gruppe)
    await zeitplan.nachziehen(db, stamm.id)
    return name


async def vorbereitete_loeschen(db: AsyncSession, stamm_id: uuid.UUID) -> None:
    """Vor dem Löschen eines Stamms: Seine vorbereiteten Gruppen stünden sonst allein da."""
    for g in await db.scalars(select(Convoy).join(GeplanteTeilung, GeplanteTeilung.gruppe_id == Convoy.id).where(
        GeplanteTeilung.stamm_id == stamm_id, GeplanteTeilung.geteilt_at.is_(None)
    )):
        await db.delete(g)


async def abgleichen(db: AsyncSession, convoy_id: uuid.UUID) -> None:
    """Start, Ende und Zeiten der Gruppen aus dem Stamm, nach jeder Änderung an ihm."""
    await db.flush()
    offene = [p for p in await plaene(db, convoy_id) if _offen(p)]
    punkte = {w.id: w for w in await _wegpunkte(db, convoy_id)} if offene else {}
    for p in offene:
        gruppe = await _konvoi(db, p.gruppe_id)
        for feld, wp_id in (("start_point", p.wegpunkt_id), ("end_point", p.treffpunkt_id)):
            if wp_id is None or (feld == "start_point" and p.geteilt_at is not None):
                continue
            neu = _lage(punkte[wp_id])
            alt = geo_svc.wkb_to_point(getattr(gruppe, feld))
            if neu is None or (alt and haversine_m(alt["lon"], alt["lat"], neu[1], neu[0]) <= GLEICHER_PUNKT_M):
                continue
            setattr(gruppe, feld, geo_svc.point_to_wkt(*neu))
            p.route_veraltet = True
        if p.geteilt_at is None:
            gruppe.start_zufahrt_ausnahme = punkte[p.wegpunkt_id].zufahrt_ausnahme
        if p.treffpunkt_id:
            gruppe.ziel_zufahrt_ausnahme = punkte[p.treffpunkt_id].zufahrt_ausnahme
    await zeitplan.nachziehen(db, convoy_id)


async def punkt_gesperrt(db: AsyncSession, waypoint_id: uuid.UUID) -> str | None:
    """Warum sich dieser Wegpunkt nicht löschen lässt."""
    for p in await db.scalars(select(GeplanteTeilung).where(
        (GeplanteTeilung.wegpunkt_id == waypoint_id) | (GeplanteTeilung.treffpunkt_id == waypoint_id)
        | (GeplanteTeilung.ziel_wegpunkt_id == waypoint_id)
    )):
        # Teilungspunkt und Ziel braucht die Zeile auch danach (``aktionsseite``); mit dem
        # Teilungspunkt fiele sie ganz weg.
        if _offen(p) or waypoint_id != p.treffpunkt_id:
            gruppe, w = await db.get(Convoy, p.gruppe_id), await db.get(Waypoint, waypoint_id)
            return (PUNKT_IN_TEILUNG if p.geteilt_at is None else PUNKT_GEBRAUCHT).format(w.name, gruppe.name)
    return None


async def fahrzeug_entfernt(db: AsyncSession, stamm_id: uuid.UUID, vehicle_id: uuid.UUID) -> None:
    for p in await plaene(db, stamm_id):
        if p.geteilt_at is None and str(vehicle_id) in p.fahrzeuge:
            p.fahrzeuge = [v for v in p.fahrzeuge if v != str(vehicle_id)]
            p.route_veraltet = True


async def erreichte(db: AsyncSession, org_id: uuid.UUID) -> list[dict[str, Any]]:
    """Was die Führung am Punkt bestätigen soll, in allen laufenden Konvois der Organisation."""
    stamm = aliased(Convoy)
    zeilen = (await db.execute(
        select(GeplanteTeilung, Convoy.name, stamm.name)
        .join(Convoy, Convoy.id == GeplanteTeilung.gruppe_id).join(stamm, stamm.id == GeplanteTeilung.stamm_id)
        .where(
            stamm.organization_id == org_id, stamm.status.in_(LAUFEND), Convoy.status != "completed",
            GeplanteTeilung.zusammengefuehrt_at.is_(None),
            GeplanteTeilung.treffpunkt_erreicht_at.is_not(None)
            | (GeplanteTeilung.teilung_erreicht_at.is_not(None) & GeplanteTeilung.geteilt_at.is_(None)),
        )
    )).all()
    aus = []
    for p, gruppe, stammname in zeilen:
        art = "teilung" if p.geteilt_at is None else "treffpunkt"
        ort_id = p.wegpunkt_id if art == "teilung" else p.treffpunkt_id
        if ort_id is None:
            continue
        aus.append({
            "id": p.id, "art": art, "stamm_id": p.stamm_id, "stamm": stammname, "gruppe_id": p.gruppe_id,
            "gruppe": gruppe, "ort": await db.scalar(select(Waypoint.name).where(Waypoint.id == ort_id)),
            "seit": p.teilung_erreicht_at if art == "teilung" else p.treffpunkt_erreicht_at,
        })
    return aus


# ── Teilen ────────────────────────────────────────────────────────────────


async def ausfuehren(
    db: AsyncSession, convoy_id: uuid.UUID, plan_id: uuid.UUID, *,
    vehicle_ids: Sequence[uuid.UUID] | None = None,
    aktionsseiten: Sequence[konvoi_teilen.SeitenEintrag] = (),
) -> konvoi_teilen.Ergebnis:
    """Die geplante Gruppe fährt los, mit den vorgemerkten oder den gewählten Fahrzeugen.

    Ohne Anfrage an GraphHopper: Ihre Route setzt sich aus dem gemeinsamen Stück des Stamms
    und ihrem geplanten zusammen. Fehlt eins davon, hat sie danach keine."""
    stamm = await _stamm(db, convoy_id)
    plan = await _plan(db, stamm.id, plan_id)
    gruppe = (await db.scalars(
        select(Convoy).where(Convoy.id == plan.gruppe_id).execution_options(populate_existing=True)
    )).one()
    if plan.geteilt_at is not None:
        raise Abgelehnt(409, f"„{gruppe.name}“ ist schon geteilt.")
    if vehicle_ids is None:
        da = await _im_stamm(db, stamm.id)
        gewaehlt = [v for v in _ids(plan) if v in da]
    else:
        gewaehlt = list(dict.fromkeys(vehicle_ids))
    if not gewaehlt:
        raise Abgelehnt(422, "Bitte mindestens ein Fahrzeug für die Gruppe wählen.")

    punkte = await _wegpunkte(db, stamm.id)
    bis = next(i for i, w in enumerate(punkte) if w.id == plan.wegpunkt_id)
    # Ein Vorschlag ohne Platz liegt noch auf keiner Strecke.
    gemeinsam = [w for w in punkte[:bis + 1] if not waypoint_order.is_pending(w)]
    eigene = await _wegpunkte(db, gruppe.id)

    # Wo die Gruppe schon steht, gilt der Eintrag des Org-Admins.
    schon = set(await db.scalars(
        select(PublicTrackerConvoy.tracker_id).where(PublicTrackerConvoy.convoy_id == gruppe.id)
    ))
    aufbruch = await konvoi_teilen.aufbruch_pruefen(
        db, stamm, set(gewaehlt), [s for s in aktionsseiten if s.tracker_id not in schon]
    )
    wann = datetime.now(timezone.utc)  # erst nach allen Sperren, wie in ``konvoi_teilen.teilen``
    gruppe.marschfolge_vorher = aufbruch.marschfolge
    ergebnis = await konvoi_teilen.losfahren(db, stamm, gruppe.id, aufbruch, wann)
    neue_ids: dict[str, str] = {}
    for w in eigene:
        w.order_index += len(gemeinsam)
    for nr, w in enumerate(gemeinsam):
        werte = {a.key: getattr(w, a.key) for a in inspect(Waypoint).column_attrs}
        neu = Waypoint(**{
            **werte, "id": uuid.uuid4(), "convoy_id": gruppe.id, "order_index": nr, "pending_placement": False,
        })
        neue_ids[str(w.id)] = str(neu.id)
        db.add(neu)

    routen = {r.convoy_id: r for r in await db.scalars(
        select(Route).where(Route.convoy_id.in_([stamm.id, gruppe.id])).execution_options(populate_existing=True)
    )}
    vorn, hinten = routen.get(stamm.id), routen.get(gruppe.id)
    if hinten is not None and (
        plan.route_veraltet or vorn is None or not _verbinden(vorn, hinten, punkte, bis, neue_ids)
    ):
        await db.delete(hinten)

    gruppe.start_point, gruppe.start_zufahrt_ausnahme = stamm.start_point, stamm.start_zufahrt_ausnahme
    gruppe.start_time, gruppe.status, gruppe.aktiv_seit = stamm.start_time, stamm.status, stamm.aktiv_seit
    gruppe.fahrt_aufzeichnen = stamm.fahrt_aufzeichnen
    gruppe.ueberfahrten = [*(stamm.ueberfahrten or []), *(gruppe.ueberfahrten or [])]
    gruppe.geteilt_at = plan.geteilt_at = wann
    plan.fahrzeuge = [str(v) for v in gewaehlt]
    await zeitplan.nachziehen(db, stamm.id)
    # Gerechnet wird am Punkt nicht, also entsteht die Fassung der eigenen Strecke hier. Wie dort im
    # SAVEPOINT: Am Vergleich darf die Teilung nicht scheitern.
    try:
        async with db.begin_nested():
            await fahrtaufzeichnung.umgeplant(db, gruppe)
    except Exception:  # noqa: BLE001
        logger.exception("Fahrtaufzeichnung: Plan-Fassung für Gruppe %s fehlgeschlagen", gruppe.id)
    return ergebnis


def _verbinden(vorn: Route, hinten: Route, punkte: list[Waypoint], bis: int, neue_ids: dict[str, str]) -> bool:
    linie = geo_svc.linestring_to_geojson(vorn.geometry) if vorn.geometry is not None else None
    ende = geo_svc.linestring_to_geojson(hinten.geometry) if hinten.geometry is not None else None
    verortet = [(w, c) for w in punkte if (c := _lage(w)) is not None]
    if not linie or not ende or not any(w.id == punkte[bis].id for w, _ in verortet):
        return False
    staende = waypoint_order.staende(linie["coordinates"], verortet, vorn.instructions)
    schnitt = next(m for m, (w, _) in zip(staende, verortet) if w.id == punkte[bis].id)
    werte = routen_verbund.verbinden(vorn, linie["coordinates"], schnitt, hinten, ende["coordinates"], neue_ids)
    hinten.geometry = from_shape(LineString(werte.pop("coords")), srid=4326)
    for name, wert in werte.items():
        setattr(hinten, name, wert)
    return True


# ── Übersicht für Oberfläche und Ausdrucke ────────────────────────────────


@dataclass
class Uebersicht:
    plan: GeplanteTeilung
    gruppe: Convoy
    teilungspunkt: Waypoint
    treffpunkt: Waypoint | None
    ziel_name: str | None
    ziel: tuple[float, float] | None
    fahrzeuge: list[str]
    ankunft: datetime | None = None  # der Gruppe am Treffpunkt
    warten: list[tuple[str, int]] = field(default_factory=list)  # wer wie viele Minuten
    hinweise: list[str] = field(default_factory=list)


def dauer(minuten: int) -> str:
    return f"{minuten // 60} h {minuten % 60:02d}" if minuten >= 60 else f"{minuten} min"


async def uebersicht(db: AsyncSession, convoy_id: uuid.UUID) -> list[Uebersicht]:
    """Die Teilungen des Stamms oder die eine, aus der diese Gruppe entsteht."""
    eigener = await plan_der_gruppe(db, convoy_id)
    alle = [eigener] if eigener else await plaene(db, convoy_id)
    if not alle:
        return []
    stamm = await db.get(Convoy, alle[0].stamm_id)
    punkte = {w.id: w for w in await _wegpunkte(db, stamm.id)}
    routen = {r.convoy_id: r for r in await db.scalars(
        select(Route).where(Route.convoy_id.in_([stamm.id, *(p.gruppe_id for p in alle)]))
    )}
    namen = dict((await db.execute(
        select(Vehicle.id, Vehicle.name).where(Vehicle.id.in_({v for p in alle for v in _ids(p)}))
    )).tuples().all())
    aus = []
    for p in alle:
        gruppe = await db.get(Convoy, p.gruppe_id)
        # Nur diese Spalte: ``_konvoi`` verwürfe die schon geladene Marschfolge des Aufrufers.
        await db.refresh(gruppe, ["end_point"])
        eigene = await _wegpunkte(db, gruppe.id)
        ziel_wp = next((w for w in eigene if w.id == p.ziel_wegpunkt_id), None)
        treff = punkte.get(p.treffpunkt_id) if p.treffpunkt_id else None
        u = Uebersicht(
            p, gruppe, punkte[p.wegpunkt_id], treff, ziel_wp and ziel_wp.name,
            await _ziel_der_gruppe(db, p, gruppe), [namen[v] for v in _ids(p) if v in namen],
        )
        route = routen.get(gruppe.id)
        if route and route.duration_s is not None and gruppe.start_time and not p.route_veraltet:
            u.ankunft = schedule.destination_arrival(
                zeitplan.ortszeit(gruppe.start_time), route.duration_s,
                [w for w in eigene if w.planned_arrival is not None],
            )
        if treff and u.ankunft and treff.planned_arrival:
            _am_treffpunkt(u, stamm, routen.get(stamm.id), route, list(punkte.values()), eigene)
        aus.append(u)
    # Seit dem Planen geändert: Fahrzeug ausgeplant, andere als vorgemerkt mitgenommen, umsortiert.
    grund = None if eigener else await alle_pruefen(db, stamm.id)
    if grund and (offen := next((u for u in aus if u.plan.geteilt_at is None), None)):
        offen.hinweise.append(grund)
    return aus


def _am_treffpunkt(
    u: Uebersicht, stamm: Convoy, route_stamm: Route | None, route_gruppe: Route,
    punkte: list[Waypoint], eigene: list[Waypoint],
) -> None:
    treff = u.treffpunkt
    minuten = round((u.ankunft - treff.planned_arrival).total_seconds() / 60)
    if treff.abfahrt_fest and u.ankunft > treff.planned_departure:
        spaet = round((u.ankunft - treff.planned_departure).total_seconds() / 60)
        u.hinweise.append(
            f"„{u.gruppe.name}“ kommt {dauer(spaet)} nach der festen Abfahrt am Treffpunkt „{treff.name}“ an."
        )
    elif minuten > 0:
        u.warten.append((stamm.name, minuten))
    elif minuten < 0:
        u.warten.append((u.gruppe.name, -minuten))
    if route_stamm is None:
        return
    am_stamm = _ohne_pause_s([w for w in punkte if w.order_index < treff.order_index], stamm.start_time, treff.planned_arrival)
    davor = 0.0
    if u.plan.geteilt_at is None and not _pause(u.teilungspunkt):
        davor = _ohne_pause_s(
            [w for w in punkte if w.order_index < u.teilungspunkt.order_index],
            stamm.start_time, u.teilungspunkt.planned_arrival,
        )
    halte = [w for w in eigene if _pause(w)]
    in_gruppe = _ohne_pause_s(eigene, u.gruppe.start_time, u.ankunft) + (0.0 if halte else davor)
    if in_gruppe > am_stamm + 60 and not route_gruppe.faehren and not route_stamm.faehren:
        u.hinweise.append(
            f"„{u.gruppe.name}“ ist am Treffpunkt „{treff.name}“ seit {dauer(round(in_gruppe / 60))} ohne Pause "
            f"unterwegs, der übrige Konvoi seit {dauer(round(am_stamm / 60))}. Die empfohlenen Halte danach "
            "richten sich nach dem Konvoi."
        )


def _pause(w: Waypoint) -> bool:
    return ((w.hold_duration_min or 0) + (w.wartezeit_min or 0)) > 0


def _ohne_pause_s(punkte: list[Waypoint], start: datetime | None, bis: datetime | None) -> float:
    """Fahrzeit seit dem letzten Halt davor."""
    letzte = [w.planned_departure for w in punkte if _pause(w) and w.planned_departure]
    ab: Any = max(letzte) if letzte else start and zeitplan.ortszeit(start)
    return max(0.0, (bis - ab).total_seconds()) if ab and bis else 0.0


def ereignisse(uebersichten: Sequence[Uebersicht]) -> list[dict[str, Any]]:
    """Teilungen und Treffpunkte als Zeilen für die Ausdrucke, nach der Zeit."""
    zeilen = []
    for u in uebersichten:
        fahrzeuge = ", ".join(u.fahrzeuge)
        zeilen.append({
            "art": "Teilung", "ort": u.teilungspunkt.name, "zeit": u.teilungspunkt.planned_departure,
            "gruppe": u.gruppe.name, "fahrzeuge": fahrzeuge,
            "hinweis": f"Ziel der Gruppe: {u.ziel_name}" if u.ziel_name else "",
            "wegpunkt_id": str(u.teilungspunkt.id),
        })
        if u.treffpunkt:
            warten = [f"„{wer}“ wartet {dauer(m)}" for wer, m in u.warten]
            zeilen.append({
                "art": "Treffpunkt", "ort": u.treffpunkt.name, "zeit": u.treffpunkt.planned_arrival,
                "gruppe": u.gruppe.name, "fahrzeuge": fahrzeuge, "hinweis": "; ".join([*warten, *u.hinweise]),
                "wegpunkt_id": str(u.treffpunkt.id),
            })
    # Ohne Zeit (noch keine Route) ans Ende, in der Reihenfolge der Punkte.
    return sorted(zeilen, key=lambda z: (z["zeit"] is None, z["zeit"] or datetime.min))
