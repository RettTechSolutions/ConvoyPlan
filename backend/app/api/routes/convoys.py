import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_org_context, OrgCtx
from app.api.guards import get_convoy_access, ROLE_ORDER
from app.api.routes import kartengebiet as kartengebiet_routes
from app.database import get_db
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.fahrtaufzeichnung import FahrtPunkt
from app.models.public_tracker import PublicTrackerConvoy
from app.models.vehicle import Vehicle
from app.models.waypoint import Waypoint
from app.models.zusammenfuehrung import GruppenFahrt
from app.schemas.convoy import (
    MARSCHBEFEHL_FELDER,
    AddVehicleRequest,
    ConvoyCreate,
    ConvoyResponse,
    ConvoyUpdate,
    ConvoyVehicleItem,
    ConvoyVehicleReorderItem,
    UpdateVehicleInConvoyRequest,
)
from app.schemas.waypoint import WaypointCreate, WaypointReorderItem, WaypointResponse, WaypointUpdate
from app.services import (
    audit,
    auto_aktivierung,
    fahrtaufzeichnung,
    geplante_teilung,
    gruppen,
    halte_vorschlag,
    linksabbieger,
    zeitplan,
)
from app.services import geometry as geo_svc
from app.services import konvoi_zusammenfuehren
from app.services.ortungsgeraet import LAUFEND
from app.services.tracking import tracking_manager

ZUSAMMENGEFUEHRT = "Diese Gruppe ist wieder im ursprünglichen Konvoi aufgegangen."

router = APIRouter(prefix="/convoys", tags=["convoys"])


def _convoy_query_for_org(org_id: uuid.UUID):
    return (
        select(Convoy)
        .where(Convoy.organization_id == org_id)
        .options(
            selectinload(Convoy.convoy_vehicles).selectinload(ConvoyVehicle.vehicle),
            selectinload(Convoy.waypoints),
        )
    )


async def _gebiet_pruefen(db: AsyncSession, org_id: uuid.UUID, punkte) -> None:
    """Kartengebiet der Organisation beim Setzen von Punkten (services/kartengebiet.py).

    Nicht streng: verbindlich ist die Routenberechnung, ein gerade nicht
    bestimmbares Gebiet hält hier niemanden auf."""
    punkte = [(name, p.lat, p.lon) for name, p in punkte if p is not None]
    if punkte:
        await kartengebiet_routes.durchsetzen(db, org_id, punkte, streng=False)


def _auto_aktivieren_pruefen(status_neu: str, start_time: datetime | None) -> None:
    """422, wenn sich „zur Startzeit aktivieren“ hier nicht einschalten lässt."""
    if grund := auto_aktivierung.ablehnung(status_neu, start_time, auto_aktivierung.ortszeit_jetzt()):
        raise HTTPException(422, grund)


async def _fahrt_vorhanden(db: AsyncSession, convoy_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """Die Konvois unter ``convoy_ids``, zu denen Punkte der Fahrtaufzeichnung
    vorliegen. Eine Abfrage für alle, je Konvoi ein EXISTS — es endet am ersten
    Punkt (Index mit ``convoy_id`` vorn), statt alle Punkte zu lesen."""
    if not convoy_ids:
        return set()
    zeilen = await db.execute(
        select(Convoy.id).where(
            Convoy.id.in_(convoy_ids),
            exists().where(FahrtPunkt.convoy_id == Convoy.id),
        )
    )
    return set(zeilen.scalars().all())


async def _serialize_convoys(db: AsyncSession, convoys) -> list[dict]:
    convoys = list(convoys)
    vorhanden = await _fahrt_vorhanden(db, [c.id for c in convoys])
    bis = await konvoi_zusammenfuehren.ruecknehmbar_bis(
        db, [c.id for c in convoys if c.parent_convoy_id and c.geteilt_at]
    )
    geplant = await geplante_teilung.vorbereitete(db, [c.id for c in convoys if c.parent_convoy_id])
    return [
        {
            **_serialize_convoy(c, fahrt_vorhanden=c.id in vorhanden), "ruecknehmbar_bis": bis.get(c.id),
            "teilung_geplant": c.id in geplant,
        }
        for c in convoys
    ]


async def _serialize_one(db: AsyncSession, convoy: Convoy) -> dict:
    return (await _serialize_convoys(db, [convoy]))[0]


def _serialize_convoy(convoy: Convoy, *, fahrt_vorhanden: bool = False) -> dict:
    data = {
        "id": convoy.id,
        "name": convoy.name,
        "organization": convoy.organization,
        "organization_id": convoy.organization_id,
        "parent_convoy_id": convoy.parent_convoy_id,
        "start_time": convoy.start_time,
        "speed_urban_kmh": convoy.speed_urban_kmh,
        "speed_rural_kmh": convoy.speed_rural_kmh,
        "road_preference": convoy.road_preference,
        "spacing_urban_m": convoy.spacing_urban_m,
        "spacing_rural_m": convoy.spacing_rural_m,
        "spacing_motorway_m": convoy.spacing_motorway_m,
        "status": convoy.status,
        "share_token": convoy.share_token,
        "created_at": convoy.created_at,
        "start_point": geo_svc.wkb_to_point(convoy.start_point),
        "end_point": geo_svc.wkb_to_point(convoy.end_point),
        "lage": convoy.lage,
        "auftrag": convoy.auftrag,
        "marschform": convoy.marschform,
        "ablaufpunkt": convoy.ablaufpunkt,
        "ablaufzeit": convoy.ablaufzeit,
        "ablaufführer": convoy.ablaufführer,
        "versorgung": convoy.versorgung,
        "funkgruppe": convoy.funkgruppe,
        "anlagen": convoy.anlagen,
        "abgangsort": convoy.abgangsort,
        "marschraum": convoy.marschraum,
        "karte": convoy.karte,
        "lage_eigene": convoy.lage_eigene,
        "kraefte": convoy.kraefte,
        "marschfuehrer": convoy.marschfuehrer,
        "einzelgruppen_fuehrer": convoy.einzelgruppen_fuehrer,
        "marschabstand": convoy.marschabstand,
        "beleuchtung": convoy.beleuchtung,
        "marschueberwachung": convoy.marschueberwachung,
        "besonderes": convoy.besonderes,
        "verpflegung": convoy.verpflegung,
        "betriebsstoff": convoy.betriebsstoff,
        "instandsetzung": convoy.instandsetzung,
        "aerztliche_versorgung": convoy.aerztliche_versorgung,
        "verbindungen": convoy.verbindungen,
        "platz_fuehrung": convoy.platz_fuehrung,
        "verteiler": convoy.verteiler,
        "unterschrift_name": convoy.unterschrift_name,
        "unterschrift_dienststellung": convoy.unterschrift_dienststellung,
        "fahrt_aufzeichnen": convoy.fahrt_aufzeichnen,
        "auto_aktivieren": convoy.auto_aktivieren,
        "auto_teilen": convoy.auto_teilen,
        "start_zufahrt_ausnahme": convoy.start_zufahrt_ausnahme,
        "ziel_zufahrt_ausnahme": convoy.ziel_zufahrt_ausnahme,
        "gemiedene_kreuzungen": convoy.gemiedene_kreuzungen or [],
        "fahrt_vorhanden": fahrt_vorhanden,
        # Eine Gruppe, deren Stamm gelöscht wurde, ist keine mehr.
        "geteilt_at": convoy.geteilt_at if convoy.parent_convoy_id else None,
        "zusammengefuehrt_at": convoy.zusammengefuehrt_at if convoy.parent_convoy_id else None,
        "marschfolge_bekannt": bool(convoy.marschfolge_vorher),
        # Ganze Zeile statt Feldauswahl: `ConvoyVehicleItem` hat für jedes Feld
        # einen Vorgabewert, also fällt ein hier vergessenes nicht auf — die
        # Antwort enthält es dann als `null`, und das Eingetragene sieht beim
        # nächsten Laden aus wie nie gespeichert. Genau so verschwand die
        # Sollstärke, während sie in der Datenbank stand.
        "convoy_vehicles": [
            ConvoyVehicleItem.model_validate(cv) for cv in convoy.convoy_vehicles
        ],
        "waypoints": [
            {**w.__dict__, **geo_svc.waypoint_coords(w)}
            for w in convoy.waypoints
        ],
    }
    return data


@router.get("/", response_model=list[ConvoyResponse], dependencies=[Depends(get_org_context)])
async def list_convoys(
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    result = await db.execute(
        _convoy_query_for_org(org.id).order_by(Convoy.created_at.desc())
    )
    return await _serialize_convoys(db, result.scalars().all())


@router.post("/", response_model=ConvoyResponse, status_code=status.HTTP_201_CREATED)
async def create_convoy(
    data: ConvoyCreate,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx

    if ROLE_ORDER.get(role, -1) < ROLE_ORDER["planer"]:
        raise HTTPException(403, "Insufficient role: requires planer")

    await _gebiet_pruefen(db, org.id, [("Der Startpunkt", data.start_point), ("Das Ziel", data.end_point)])
    if data.auto_aktivieren:
        _auto_aktivieren_pruefen("planning", data.start_time)
    convoy_data = data.model_dump(exclude={"start_point", "end_point", "organization_id"})
    convoy = Convoy(**convoy_data, owner_id=user.id, organization_id=org.id)
    if data.start_point:
        convoy.start_point = geo_svc.point_to_wkt(data.start_point.lat, data.start_point.lon)
    if data.end_point:
        convoy.end_point = geo_svc.point_to_wkt(data.end_point.lat, data.end_point.lon)
    db.add(convoy)
    await db.commit()

    await audit.record(
        db, audit.CONVOY_CREATED, request=request, actor_id=user.id,
        actor_email=user.email, org_id=org.id, target_type="convoy",
        target_id=convoy.id, detail={"name": convoy.name},
    )

    result = await db.execute(_convoy_query_for_org(org.id).where(Convoy.id == convoy.id))
    return _serialize_convoy(result.scalar_one())


@router.get("/{convoy_id}", response_model=ConvoyResponse)
async def get_convoy(
    convoy_id: uuid.UUID,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    result = await db.execute(
        _convoy_query_for_org(org.id).where(Convoy.id == convoy_id)
    )
    convoy = result.scalar_one_or_none()
    if not convoy:
        raise HTTPException(status_code=404, detail="Convoy not found")
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")
    return await _serialize_one(db, convoy)


@router.put("/{convoy_id}", response_model=ConvoyResponse)
async def update_convoy(
    convoy_id: uuid.UUID,
    data: ConvoyUpdate,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require="write", role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")

    # Mitgeschickt und ``null`` heißt bei den Marschbefehl-Feldern „leeren“:
    # Das Formular schickt ein geleertes Feld als ``null``. Vorher fiel es hier
    # heraus, und der alte Text blieb stehen. Alle anderen Felder sind nicht
    # nullbar und behalten das Weglassen von ``null``.
    update_data = {
        k: v
        for k, v in data.model_dump(exclude_unset=True, exclude={"start_point", "end_point"}).items()
        if v is not None or k in MARSCHBEFEHL_FELDER
    }
    if "gemiedene_kreuzungen" in update_data:
        # Zweimal derselbe Klick auf der Karte ist ein Punkt, nicht zwei Kreise.
        update_data["gemiedene_kreuzungen"] = linksabbieger.zusammenlegen(update_data["gemiedene_kreuzungen"])
    await _gebiet_pruefen(db, org.id, [("Der Startpunkt", data.start_point), ("Das Ziel", data.end_point)])
    # Nur beim Einschalten: Ein Formular, das den gesetzten Haken mitschickt,
    # scheitert nicht daran, dass die Startzeit inzwischen erreicht ist.
    if update_data.get("auto_aktivieren") and not convoy.auto_aktivieren:
        _auto_aktivieren_pruefen(
            update_data.get("status", convoy.status), update_data.get("start_time", convoy.start_time)
        )
    if convoy.parent_convoy_id and convoy.zusammengefuehrt_at and update_data.get("status", "completed") != "completed":
        raise HTTPException(status_code=409, detail=ZUSAMMENGEFUEHRT)
    geplant = await geplante_teilung.plan_der_gruppe(db, convoy_id)
    if geplant is not None and geplant.geteilt_at is None:
        _vorbereitete_pruefen(convoy, data, update_data, mit_treffpunkt=geplant.treffpunkt_id is not None)
        if data.end_point:
            geplant.route_veraltet = True
    fahrt_vorher = convoy.fahrt_aufzeichnen
    status_vorher = convoy.status
    abmarsch_vorher = convoy.start_time
    if update_data.get("start_time") is not None:
        update_data["start_time"] = zeitplan.ortszeit(update_data["start_time"])
    for key, value in update_data.items():
        setattr(convoy, key, value)
    if data.start_point:
        convoy.start_point = geo_svc.point_to_wkt(data.start_point.lat, data.start_point.lon)
    if data.end_point:
        convoy.end_point = geo_svc.point_to_wkt(data.end_point.lat, data.end_point.lon)
    if convoy.start_time != abmarsch_vorher:
        # Feste Abfahrten wandern mit dem Marschtag, die Uhrzeit bleibt.
        if tage := zeitplan.tage_verschoben(abmarsch_vorher, convoy.start_time):
            for wp in (await db.scalars(select(Waypoint).where(
                Waypoint.convoy_id == convoy_id, Waypoint.abfahrt_fest.is_not(None)
            ))).all():
                wp.abfahrt_fest += timedelta(days=tage)
        await zeitplan.nachziehen(db, convoy_id)
    # Der Schalter gilt für eine Abfahrt (services/auto_aktivierung.py).
    if convoy.status != "planning":
        convoy.auto_aktivieren = False
    # Abschlusszeitpunkt der Fahrtaufzeichnung: gesetzt beim Wechsel nach
    # ``completed``, gelöscht beim Wechsel zurück.
    if convoy.status != status_vorher:
        if convoy.status == "completed":
            convoy.abgeschlossen_at = datetime.now(timezone.utc)
        elif status_vorher == "completed":
            convoy.abgeschlossen_at = None
        # Ab hier darf die öffentliche Aktionsseite ihn zeigen. Nicht beim
        # Wiederaufnehmen nach dem Abschluss: das ist dieselbe Fahrt.
        if status_vorher == "planning":
            convoy.aktiv_seit = datetime.now(timezone.utc)
    await db.commit()
    if convoy.fahrt_aufzeichnen != fahrt_vorher or convoy.status != status_vorher:
        fahrtaufzeichnung.vergessen()
    if convoy.fahrt_aufzeichnen != fahrt_vorher:
        # Nur an Verbindungen mit Gerätekennung (Belegung, Quittung: dasselbe Muster). Unter der
        # Sperre: Ein Gerät, das gerade verbindet und seinen Anfangsstand noch vor diesem Commit
        # gelesen hat, bekommt ihn vor diesem Frame (``fahrtaufzeichnung.schalter_sperre``).
        async with fahrtaufzeichnung.schalter_sperre(str(convoy_id)):
            await tracking_manager.broadcast_neu(
                str(convoy_id), fahrtaufzeichnung.schalter_frame(convoy.fahrt_aufzeichnen)
            )

    changed = sorted(update_data.keys())
    if data.start_point:
        changed.append("start_point")
    if data.end_point:
        changed.append("end_point")
    await audit.record(
        db, audit.CONVOY_UPDATED, request=request, actor_id=user.id,
        actor_email=user.email, org_id=org.id, target_type="convoy",
        target_id=convoy_id, detail={"name": convoy.name, "changed": changed},
    )
    if convoy.fahrt_aufzeichnen != fahrt_vorher:
        detail = {"name": convoy.name}
        # Das MCP-Werkzeug ``konvoi_aktualisieren`` ruft diese Route ohne Anfrage auf;
        # wer die Aufzeichnung einschaltet, soll im Protokoll erkennbar sein.
        if request is None:
            detail["source"] = audit.SOURCE_MCP
        await audit.record(
            db, audit.CONVOY_FAHRT_AN if convoy.fahrt_aufzeichnen else audit.CONVOY_FAHRT_AUS,
            request=request, actor_id=user.id, actor_email=user.email, org_id=org.id,
            target_type="convoy", target_id=convoy_id, detail=detail,
        )

    result = await db.execute(_convoy_query_for_org(org.id).where(Convoy.id == convoy_id))
    return await _serialize_one(db, result.scalar_one())


def _vorbereitete_pruefen(convoy: Convoy, data: ConvoyUpdate, werte: dict, *, mit_treffpunkt: bool) -> None:
    """409, wenn an einer geplanten Gruppe geändert wird, was aus ihrem Stamm kommt.

    Ein Formular schickt unveränderte Werte mit; die stören nicht."""
    if werte.get("status", "planning") != "planning" or werte.get("auto_aktivieren"):
        raise HTTPException(409, geplante_teilung.VORBEREITET.format(convoy.name))
    # Formulare kennen nur Minuten, die abgeleitete Abfahrt hat Sekunden.
    start = werte.pop("start_time", None)
    if start is not None and (
        convoy.start_time is None
        or zeitplan.ortszeit(start).replace(second=0, microsecond=0)
        != convoy.start_time.replace(second=0, microsecond=0)
    ):
        raise HTTPException(409, "Die Abfahrt dieser Gruppe folgt aus der Abfahrt des Konvois am Teilungspunkt.")
    for punkt, bisher, name in (
        (data.start_point, convoy.start_point, "Der Teilungspunkt"),
        (data.end_point if mit_treffpunkt else None, convoy.end_point, "Der Treffpunkt"),
    ):
        alt = geo_svc.wkb_to_point(bisher)
        if punkt and not (alt and abs(alt["lat"] - punkt.lat) < 1e-6 and abs(alt["lon"] - punkt.lon) < 1e-6):
            raise HTTPException(409, f"{name} ist ein Wegpunkt des Konvois – bitte dort ändern.")


async def _teilungen_nachfuehren(db: AsyncSession, convoy_id: uuid.UUID) -> None:
    """Nach einer Änderung an den Wegpunkten: 409, wenn die geplanten Teilungen damit nicht mehr gehen."""
    if grund := await geplante_teilung.alle_pruefen(db, convoy_id, nur_folge=True):
        raise HTTPException(409, grund)
    await geplante_teilung.abgleichen(db, convoy_id)


async def _stamm_loeschbar(db: AsyncSession, convoy_id: uuid.UUID) -> None:
    """409, solange eine Gruppe den Stamm noch braucht: Mit ihm fielen der Fahrer-Link
    ihrer Fahrzeuge und auf der Aktionsseite die gemeinsamen Halte."""
    zeilen = await db.execute(
        select(
            Convoy.name, Convoy.status,
            exists().where(PublicTrackerConvoy.convoy_id == Convoy.id).label("auf_seite"),
        )
        .where(Convoy.parent_convoy_id == convoy_id, Convoy.geteilt_at.is_not(None))
        .order_by(Convoy.geteilt_at)
    )
    for name, stand, auf_seite in zeilen:
        if stand in LAUFEND:
            raise HTTPException(
                409, f"Die Gruppe „{name}“ ist noch unterwegs. Ihre Fahrer benutzen den Fahrer-Link dieses Konvois."
            )
        if auf_seite:
            raise HTTPException(
                409, f"Die Gruppe „{name}“ steht auf einer Aktionsseite und braucht dort die Strecke dieses Konvois."
            )


@router.delete("/{convoy_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_convoy(
    convoy_id: uuid.UUID,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require="delete", role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")
    convoy_name = convoy.name
    # Unter der Sperre: Sonst entstünde während des Löschens eine neue Gruppe.
    geplant = await geplante_teilung.vorbereitete(db, [convoy_id])
    if geplant:
        await gruppen.sperren(db, geplant[convoy_id].stamm_id)
    stamm_id = await gruppen.sperren(db, convoy_id)
    if stamm_id is None:
        raise HTTPException(status_code=404, detail="Convoy not found")
    if geplant and not await geplante_teilung.vorbereitete(db, [convoy_id]):
        raise HTTPException(status_code=409, detail="Diese Gruppe fährt inzwischen – bitte neu laden.")
    await _stamm_loeschbar(db, convoy_id)
    await geplante_teilung.vorbereitete_loeschen(db, convoy_id)
    if stamm_id != convoy_id and await db.scalar(
        select(PublicTrackerConvoy.convoy_id)
        .where(PublicTrackerConvoy.convoy_id == stamm_id, exists().where(GruppenFahrt.gruppe_id == convoy_id))
        .limit(1)
    ):
        # Mit ihr ginge, wo ihre Fahrzeuge waren (``GruppenFahrt``): Ihr Abstecher stünde
        # dann in der Strecke des Stamms.
        raise HTTPException(
            409, "Diese Gruppe gehört zur Strecke des ursprünglichen Konvois auf der Aktionsseite. "
            "Sie lässt sich erst löschen, wenn er dort nicht mehr steht.",
        )
    await db.delete(convoy)
    if geplant:
        await zeitplan.nachziehen(db, geplant[convoy_id].stamm_id)
    await db.commit()
    await audit.record(
        db, audit.CONVOY_DELETED, request=request, actor_id=user.id,
        actor_email=user.email, org_id=org.id, target_type="convoy",
        target_id=convoy_id, detail={"name": convoy_name},
    )
    if stamm_id != convoy_id:
        # Vor dem Vergessen, sonst gehörte ihr Raum nicht mehr zur Familie.
        gruppen.merken(str(convoy_id), str(stamm_id))
        await tracking_manager.broadcast_familie(str(convoy_id), {"type": "gruppen_geaendert"})
    gruppen.vergessen(str(convoy_id))


# --- Vehicle assignment ---

@router.post("/{convoy_id}/vehicles", status_code=status.HTTP_201_CREATED)
async def add_vehicle_to_convoy(
    convoy_id: uuid.UUID,
    data: AddVehicleRequest,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require="write", role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")

    # Verify vehicle belongs to the same org (prevent cross-org vehicle
    # assignment). Scope directly via org_id — consistent with vehicles.py and
    # robust when a user is a member of multiple organisations.
    vehicle_result = await db.execute(
        select(Vehicle).where(
            Vehicle.id == data.vehicle_id,
            Vehicle.org_id == org.id,
        )
    )
    vehicle = vehicle_result.scalar_one_or_none()
    if vehicle is None:
        raise HTTPException(status_code=404, detail="Vehicle not found")

    if await geplante_teilung.vorbereitete(db, [convoy_id]):
        raise HTTPException(
            409, geplante_teilung.VORBEREITET.format(convoy.name) + " Merke das Fahrzeug an der Teilung vor."
        )

    # Determine the march position server-side instead of trusting the client.
    # The frontend used to send `convoy_vehicles.length`, which leaves a gap
    # (and never reclaims position 0) once an earlier vehicle is removed — the
    # reported "kein Fahrzeug kann mehr Position 1 einnehmen" bug. Appending at
    # max(position)+1 keeps the order gap-free and intuitive.
    #
    # Unter der Sperre der Familie: Ein Fahrzeug steht in höchstens einem ihrer Konvois,
    # auch wenn gerade jemand teilt oder es nebenan hinzufügt.
    if await gruppen.sperren(db, convoy_id) is None:
        raise HTTPException(status_code=404, detail="Convoy not found")
    if await db.scalar(select(Convoy.zusammengefuehrt_at).where(
        Convoy.id == convoy_id, Convoy.parent_convoy_id.is_not(None)
    )):
        raise HTTPException(status_code=409, detail=ZUSAMMENGEFUEHRT)
    existing_result = await db.execute(
        select(ConvoyVehicle).where(ConvoyVehicle.convoy_id == convoy_id)
    )
    existing_cvs = existing_result.scalars().all()
    if any(cv.vehicle_id == data.vehicle_id for cv in existing_cvs):
        raise HTTPException(status_code=409, detail="Vehicle already in convoy")
    if (nebenan := await gruppen.konvoi_des_fahrzeugs(db, convoy_id, data.vehicle_id)) is not None:
        name = await db.scalar(select(Convoy.name).where(Convoy.id == nebenan))
        raise HTTPException(
            status_code=409,
            detail=f"„{vehicle.name}“ steht schon in „{name}“. Bitte dort „In andere Gruppe verschieben“ benutzen.",
        )
    next_position = max((cv.position for cv in existing_cvs), default=-1) + 1

    # Sollstärke: was der Aufruf mitbringt, sonst die Regelbesatzung aus den
    # Fahrzeugstammdaten. „Sonst" heißt: **keine** der drei Zahlen ist
    # angegeben. Eine Teilangabe ist eine Aussage über diesen Verband und wird
    # nicht aus den Stammdaten aufgefüllt — sonst stünde im Marschbefehl eine
    # Zahl, die niemand für ihn eingetragen hat.
    #
    # Kopiert wird einmal, beim Zuordnen. Die Zeile lebt danach eigenständig:
    # wer die Stammdaten pflegt, schreibt keinen fertig geplanten Verband um.
    soll = (
        data.staerke_soll_fuehrer,
        data.staerke_soll_unterfuehrer,
        data.staerke_soll_mannschaften,
    )
    if all(wert is None for wert in soll):
        soll = (
            vehicle.staerke_soll_fuehrer,
            vehicle.staerke_soll_unterfuehrer,
            vehicle.staerke_soll_mannschaften,
        )

    cv = ConvoyVehicle(
        convoy_id=convoy_id,
        vehicle_id=data.vehicle_id,
        position=next_position,
        sonderfunktion=data.sonderfunktion,
        mobile_phone=data.mobile_phone,
        staerke_soll_fuehrer=soll[0],
        staerke_soll_unterfuehrer=soll[1],
        staerke_soll_mannschaften=soll[2],
    )
    db.add(cv)
    await db.commit()
    return {"status": "added"}


# Vor den Platzhalter-Routen: Starlette nimmt die erste passende, und
# `/{convoy_id}/vehicles/{vehicle_id}` passt auch auf `…/vehicles/reorder`.
# Stünde dieser Block darunter, liefe jedes Umsortieren in den PATCH für ein
# einzelnes Fahrzeug und dort gegen 422 ("reorder" ist keine UUID).
@router.patch("/{convoy_id}/vehicles/reorder", response_model=ConvoyResponse)
async def reorder_convoy_vehicles(
    convoy_id: uuid.UUID,
    items: list[ConvoyVehicleReorderItem],
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Reorder the march sequence (Marschfolge) of vehicles in a convoy."""
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require="write", role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")

    # Zieht gerade ein Fahrzeug um, wird danach gezählt (400) statt eine Zeile zu
    # ändern, die es hier nicht mehr gibt.
    await gruppen.sperren(db, convoy_id)
    result = await db.execute(
        select(ConvoyVehicle).where(ConvoyVehicle.convoy_id == convoy_id)
    )
    by_vehicle = {cv.vehicle_id: cv for cv in result.scalars().all()}

    if len(items) != len(by_vehicle):
        raise HTTPException(
            status_code=400,
            detail=f"Expected {len(by_vehicle)} vehicles, got {len(items)}",
        )
    if len({i.vehicle_id for i in items}) != len(items):
        raise HTTPException(status_code=400, detail="Duplicate vehicle_id values in request")
    if len({i.position for i in items}) != len(items):
        raise HTTPException(status_code=400, detail="Duplicate position values in request")
    if any(i.vehicle_id not in by_vehicle for i in items):
        raise HTTPException(status_code=400, detail="Unknown vehicle_id in request")

    for item in items:
        by_vehicle[item.vehicle_id].position = item.position
    await db.commit()

    refreshed = await db.execute(_convoy_query_for_org(org.id).where(Convoy.id == convoy_id))
    return await _serialize_one(db, refreshed.scalar_one())


@router.patch("/{convoy_id}/vehicles/{vehicle_id}")
async def update_vehicle_in_convoy(
    convoy_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    data: UpdateVehicleInConvoyRequest,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Planungsangaben eines Fahrzeugs im Verband ändern — Sonderfunktion,
    Erreichbarkeit, Sollstärke.

    Die *gemeldete* Stärke steht hier nicht zur Wahl: sie gehört der Besatzung
    und kommt über den Tracking-Weg herein.
    """
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require="write", role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")

    # Zieht das Fahrzeug gerade um, steht es danach nicht mehr hier: 404 statt einer
    # Änderung, die ins Leere geht.
    await gruppen.sperren(db, convoy_id)
    result = await db.execute(
        select(ConvoyVehicle).where(
            ConvoyVehicle.convoy_id == convoy_id,
            ConvoyVehicle.vehicle_id == vehicle_id,
        )
    )
    cv = result.scalar_one_or_none()
    if not cv:
        raise HTTPException(status_code=404, detail="Vehicle not in convoy")

    for feld, wert in data.model_dump(exclude_unset=True).items():
        setattr(cv, feld, wert)
    await db.commit()
    return {"status": "updated"}


@router.delete("/{convoy_id}/vehicles/{vehicle_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_vehicle_from_convoy(
    convoy_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require="write", role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")
    await gruppen.sperren(db, convoy_id)
    await db.execute(
        delete(ConvoyVehicle).where(
            ConvoyVehicle.convoy_id == convoy_id,
            ConvoyVehicle.vehicle_id == vehicle_id,
        )
    )
    await geplante_teilung.fahrzeug_entfernt(db, convoy_id, vehicle_id)
    await db.flush()

    # Re-compact the remaining positions to 0..n-1 so no gap is left behind
    # (otherwise position 0 / "1." stays permanently vacant after removing the
    # first vehicle).
    remaining_result = await db.execute(
        select(ConvoyVehicle)
        .where(ConvoyVehicle.convoy_id == convoy_id)
        .order_by(ConvoyVehicle.position)
    )
    for idx, cv in enumerate(remaining_result.scalars().all()):
        cv.position = idx
    await db.commit()




# --- Waypoints ---

@router.get("/{convoy_id}/waypoints", response_model=list[WaypointResponse])
async def list_waypoints(
    convoy_id: uuid.UUID,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require="read", role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")
    result = await db.execute(
        select(Waypoint).where(Waypoint.convoy_id == convoy_id).order_by(Waypoint.order_index)
    )
    waypoints = result.scalars().all()
    return [{**w.__dict__, **geo_svc.waypoint_coords(w)} for w in waypoints]


@router.post("/{convoy_id}/waypoints", response_model=WaypointResponse, status_code=status.HTTP_201_CREATED)
async def create_waypoint(
    convoy_id: uuid.UUID,
    data: WaypointCreate,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require="write", role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")
    await _gebiet_pruefen(db, org.id, [(f"Wegpunkt „{data.name}“", data)])
    wp_data = data.model_dump(exclude={"lat", "lon"})
    if "order_index" in data.model_fields_set:
        # Ein ausdrücklicher Platz ist ein Einfügen, kein Gleichstand: wer an
        # dieser Stelle oder dahinter steht, rückt eins weiter (Route auf der
        # Karte auf eine andere Straße gezogen). Bewusst nicht über den
        # Reorder-Weg — der platzierte jeden vorgeschlagenen Halt mit; hier
        # bleibt `pending_placement` der anderen, wie es ist.
        result = await db.execute(
            select(Waypoint).where(
                Waypoint.convoy_id == convoy_id, Waypoint.order_index >= data.order_index
            )
        )
        for folgender in result.scalars().all():
            folgender.order_index += 1
    wp = Waypoint(**wp_data, convoy_id=convoy_id)
    wp.location = geo_svc.point_to_wkt(data.lat, data.lon)
    db.add(wp)
    await db.commit()
    await db.refresh(wp)
    return {**wp.__dict__, **geo_svc.waypoint_coords(wp)}


@router.put("/{convoy_id}/waypoints/{waypoint_id}", response_model=WaypointResponse)
async def update_waypoint(
    convoy_id: uuid.UUID,
    waypoint_id: uuid.UUID,
    data: WaypointUpdate,
    # Fehlt beim Aufruf aus MCP und aus Tests; FastAPI setzt sie trotzdem.
    request: Request = None,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require="write", role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")
    result = await db.execute(
        select(Waypoint).where(Waypoint.id == waypoint_id, Waypoint.convoy_id == convoy_id)
    )
    wp = result.scalar_one_or_none()
    if not wp:
        raise HTTPException(status_code=404, detail="Waypoint not found")
    update_data = data.model_dump(exclude_none=True, exclude={"lat", "lon"})
    if "abfahrt_fest" in data.model_fields_set:
        update_data["abfahrt_fest"] = data.abfahrt_fest
    elif wp.abfahrt_fest is not None and data.hold_duration_min not in (None, wp.hold_duration_min):
        # Eine neue Haltezeit von einem Client, der die feste Abfahrt nicht
        # kennt, soll gelten — sonst überschriebe der Zeitplan sie sofort wieder.
        update_data["abfahrt_fest"] = None
    neue_lage = (data.lat, data.lon) if data.lat is not None and data.lon is not None else None
    if neue_lage is not None:
        await _gebiet_pruefen(db, org.id, [(f"Wegpunkt „{data.name or wp.name}“", data)])
    alte_lage = geo_svc.waypoint_coords(wp)
    if not halte_vorschlag.bleibt_vorschlag(
        wp, update_data, neue_lage,
        (alte_lage["lat"], alte_lage["lon"]) if alte_lage.get("lat") is not None else None,
    ):
        # Angefasst: ab jetzt sein Halt, kein Vorschlag mehr, den eine neue
        # Route ersetzen dürfte.
        wp.vorschlag_art = None
    halt_vorher = (wp.hold_duration_min, wp.abfahrt_fest)
    ausnahme_vorher = getattr(wp, "zufahrt_ausnahme", False)
    for key, value in update_data.items():
        setattr(wp, key, value)
    if "order_index" in update_data:
        # Wer einen Platz ausdrücklich angibt, hat platziert.
        wp.pending_placement = False
    if data.lat is not None and data.lon is not None:
        wp.location = geo_svc.point_to_wkt(data.lat, data.lon)
    if await geplante_teilung.plaene(db, convoy_id):
        await _teilungen_nachfuehren(db, convoy_id)
    elif (wp.hold_duration_min, wp.abfahrt_fest) != halt_vorher:
        await zeitplan.nachziehen(db, convoy_id)
    await db.commit()
    if getattr(wp, "zufahrt_ausnahme", False) != ausnahme_vorher:
        # Eine Sondergenehmigung hebt Sperren auf — wer sie setzt, steht im Protokoll.
        await audit.record(
            db, audit.WAYPOINT_ZUFAHRT_AUSNAHME, request=request, actor_id=user.id,
            actor_email=user.email, org_id=org.id, target_type="convoy", target_id=convoy_id,
            detail={"waypoint_id": str(wp.id), "name": wp.name, "an": bool(wp.zufahrt_ausnahme)},
        )
    await db.refresh(wp)
    return {**wp.__dict__, **geo_svc.waypoint_coords(wp)}


@router.delete("/{convoy_id}/waypoints/{waypoint_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_waypoint(
    convoy_id: uuid.UUID,
    waypoint_id: uuid.UUID,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require="write", role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")
    result = await db.execute(
        select(Waypoint).where(Waypoint.id == waypoint_id, Waypoint.convoy_id == convoy_id)
    )
    wp = result.scalar_one_or_none()
    if not wp:
        raise HTTPException(status_code=404, detail="Waypoint not found")
    if grund := await geplante_teilung.punkt_gesperrt(db, waypoint_id):
        raise HTTPException(status_code=409, detail=grund)
    await db.delete(wp)
    await zeitplan.nachziehen(db, convoy_id)
    await db.commit()


@router.patch("/{convoy_id}/waypoints/reorder", response_model=list[WaypointResponse])
async def reorder_waypoints(
    convoy_id: uuid.UUID,
    items: list[WaypointReorderItem],
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require="write", role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")
    if len({i.order_index for i in items}) != len(items):
        raise HTTPException(status_code=400, detail="Duplicate order_index values in request")
    result = await db.execute(
        select(Waypoint).where(Waypoint.convoy_id == convoy.id)
    )
    existing = {wp.id: wp for wp in result.scalars().all()}

    if len(items) != len(existing):
        raise HTTPException(
            status_code=400,
            detail=f"Expected {len(existing)} waypoints, got {len(items)}",
        )

    for item in items:
        if item.id not in existing:
            raise HTTPException(status_code=404, detail=f"Waypoint {item.id} not found in convoy")
        existing[item.id].order_index = item.order_index
        # Die Reihenfolge kommt hier von einem Menschen; auch ein vorgeschlagener
        # Halt ist danach platziert und wird nicht erneut einsortiert.
        existing[item.id].pending_placement = False

    if await geplante_teilung.plaene(db, convoy_id):
        await _teilungen_nachfuehren(db, convoy_id)
    await db.commit()

    result2 = await db.execute(
        select(Waypoint)
        .where(Waypoint.convoy_id == convoy.id)
        .order_by(Waypoint.order_index)
    )
    waypoints = result2.scalars().all()
    return [{**w.__dict__, **geo_svc.waypoint_coords(w)} for w in waypoints]


# --- V2: Teilverbände (Sub-Convoys) ---

@router.get("/{convoy_id}/sub-convoys")
async def list_sub_convoys(
    convoy_id: uuid.UUID,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require="read", role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")
    result = await db.execute(
        _convoy_query_for_org(org.id).where(Convoy.parent_convoy_id == convoy_id)
    )
    return await _serialize_convoys(db, result.scalars().all())


@router.post("/{convoy_id}/sub-convoys", response_model=ConvoyResponse, status_code=status.HTTP_201_CREATED)
async def create_sub_convoy(
    convoy_id: uuid.UUID,
    data: ConvoyCreate,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require="write", role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")
    await _gebiet_pruefen(db, org.id, [("Der Startpunkt", data.start_point), ("Das Ziel", data.end_point)])
    if data.auto_aktivieren:
        _auto_aktivieren_pruefen("planning", data.start_time)
    convoy_data = data.model_dump(exclude={"start_point", "end_point", "organization_id"})
    sub = Convoy(**convoy_data, owner_id=user.id, organization_id=org.id, parent_convoy_id=convoy_id)
    if data.start_point:
        sub.start_point = geo_svc.point_to_wkt(data.start_point.lat, data.start_point.lon)
    if data.end_point:
        sub.end_point = geo_svc.point_to_wkt(data.end_point.lat, data.end_point.lon)
    db.add(sub)
    await db.commit()

    await audit.record(
        db, audit.CONVOY_CREATED, request=request, actor_id=user.id,
        actor_email=user.email, org_id=org.id, target_type="convoy",
        target_id=sub.id, detail={"name": sub.name, "parent_convoy_id": str(convoy_id)},
    )

    result = await db.execute(_convoy_query_for_org(org.id).where(Convoy.id == sub.id))
    return _serialize_convoy(result.scalar_one())
