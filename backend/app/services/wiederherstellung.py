"""Wiederherstellungspunkte: Konvois und Fahrzeuge einer Organisation zurückholen.

Wofür: Ein versehentlich gelöschter Konvoi (oder ein gelöschtes Fahrzeug) soll der
Org-Admin selbst zurückholen können, ohne dass jemand die Sicherung der ganzen
Instanz einspielt. Dazu hält je Organisation ein Punkt den Stand von ``convoys``,
``waypoints``, ``routes``, ``convoy_vehicles`` und ``vehicles`` fest — mit **allen**
Spalten, gelesen über ``org_export.zeile`` (eine neue Spalte landet damit von selbst im
Punkt). Der Stand wird als gzip-JSON in der Datenbank abgelegt, also im Backup.

Ein Punkt entsteht nur, wenn sich der Inhalt gegenüber dem jüngsten geändert hat; sonst
rückt dessen ``geprueft_at`` vor. Der Hash läuft über das **ungepackte** JSON, weil gzip
je Fassung der Bibliothek andere Bytes liefern darf.

Der erste Teil baut und räumt Punkte auf; die Regeln, was daraus wiederhergestellt wird
(``fehlend``, ``planen``, ``zeile_zurueck``), folgen weiter unten, ohne Datenbank.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi.encoders import jsonable_encoder
from geoalchemy2 import Geometry
from geoalchemy2.shape import from_shape
from shapely.geometry import shape
from sqlalchemy import Date, DateTime, Uuid, delete, func, inspect, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.convoy import Convoy, ConvoyVehicle
from app.models.organization import Organization
from app.models.route import Route
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.waypoint import Waypoint
from app.models.wiederherstellungspunkt import Wiederherstellungspunkt
from app.services.org_export import zeile
from app.services.pdf import SONDERFUNKTION_LABELS

FORMAT = "convoyplan-wiederherstellung"
FORMAT_VERSION = 1

# Manuelle Punkte je Organisation und Kalendertag (Ortszeit). Ein unveränderter Stand
# legt keinen an und zählt deshalb nicht.
MANUELL_JE_TAG = 5

# Der nächtliche Lauf: ab dieser Uhrzeit, einmal je Kalendertag, in Ortszeit des Servers.
ORTSZEIT = ZoneInfo("Europe/Berlin")
NACHT_AB = time(2, 30)


def tagesbeginn(jetzt: datetime) -> datetime:
    """Mitternacht des Kalendertags von ``jetzt`` in Ortszeit (als Zeitpunkt mit Zone)."""
    tag = jetzt.astimezone(ORTSZEIT).date()
    return datetime(tag.year, tag.month, tag.day, tzinfo=ORTSZEIT)


def nacht_faellig(jetzt: datetime, letzter_lauf: str | None) -> bool:
    """Ob der nächtliche Lauf jetzt dran ist. ``letzter_lauf`` ist das ISO-Datum (Ortszeit)."""
    ort = jetzt.astimezone(ORTSZEIT)
    return ort.time() >= NACHT_AB and letzter_lauf != ort.date().isoformat()


# Reihenfolge: Eltern vor Kindern (Konvois vor Wegpunkten usw.).
TABELLEN: tuple[type, ...] = (Convoy, Waypoint, Route, ConvoyVehicle, Vehicle)


async def _alembic_rev(db: AsyncSession) -> str | None:
    try:
        async with db.begin_nested():
            return await db.scalar(text("SELECT version_num FROM alembic_version LIMIT 1"))
    except Exception:  # noqa: BLE001 — fehlende Tabelle o. Ä.: kein Grund, den Punkt zu verweigern
        return None


def _sortiert(objekte, schluessel: tuple[str, ...]) -> list[dict]:
    zeilen = [zeile(o) for o in objekte]
    zeilen.sort(key=lambda z: tuple(str(z[k]) for k in schluessel))
    return zeilen


async def stand_lesen(db: AsyncSession, org_id) -> dict:
    """Der heutige Stand der Organisation, JSON-fähig und stabil sortiert."""
    async def alle(stmt):
        return (await db.execute(stmt)).scalars().all()

    convoys = await alle(select(Convoy).where(Convoy.organization_id == org_id))
    convoy_ids = [c.id for c in convoys]
    waypoints = await alle(select(Waypoint).where(Waypoint.convoy_id.in_(convoy_ids)))
    routes = await alle(select(Route).where(Route.convoy_id.in_(convoy_ids)))
    convoy_vehicles = await alle(select(ConvoyVehicle).where(ConvoyVehicle.convoy_id.in_(convoy_ids)))
    vehicles = await alle(select(Vehicle).where(Vehicle.org_id == org_id))

    stand = {
        "format": FORMAT,
        "version": FORMAT_VERSION,
        "alembic_rev": await _alembic_rev(db),
        "convoys": _sortiert(convoys, ("id",)),
        "waypoints": _sortiert(waypoints, ("id",)),
        "routes": _sortiert(routes, ("id",)),
        "convoy_vehicles": _sortiert(convoy_vehicles, ("convoy_id", "vehicle_id")),
        "vehicles": _sortiert(vehicles, ("id",)),
    }
    return jsonable_encoder(stand)


def packen(stand: dict) -> tuple[bytes, str]:
    """gzip-JSON des Stands und SHA-256 über das ungepackte JSON."""
    roh = json.dumps(stand, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return gzip.compress(roh, mtime=0), hashlib.sha256(roh).hexdigest()


def entpacken(daten: bytes) -> dict:
    return json.loads(gzip.decompress(daten).decode("utf-8"))


async def punkt_anlegen(
    db: AsyncSession, org: Organization, *, anlass: str, von: User | None
) -> tuple[Wiederherstellungspunkt, bool]:
    """Legt einen Punkt an — oder, bei gleichem Inhalt wie der jüngste, nur dessen Prüfzeit nach.

    Gibt den Punkt und ``True`` zurück, wenn er neu ist.
    """
    stand = await stand_lesen(db, org.id)
    # Die Schemastand-Kennung gehört nicht zum Inhalt: ein Update allein macht keinen neuen Punkt.
    inhalt = {k: v for k, v in stand.items() if k != "alembic_rev"}
    _, sha = packen(inhalt)

    juengster = (await db.execute(
        select(Wiederherstellungspunkt)
        .where(Wiederherstellungspunkt.organization_id == org.id)
        .order_by(Wiederherstellungspunkt.erstellt_at.desc())
        .limit(1)
    )).scalar_one_or_none()
    jetzt = datetime.now(timezone.utc)
    if juengster is not None and juengster.inhalt_sha256 == sha:
        juengster.geprueft_at = jetzt
        await db.flush()
        return juengster, False

    daten, _ = packen(stand)
    punkt = Wiederherstellungspunkt(
        organization_id=org.id,
        erstellt_at=jetzt,
        geprueft_at=jetzt,
        anlass=anlass,
        format_version=FORMAT_VERSION,
        alembic_rev=stand["alembic_rev"],
        inhalt_sha256=sha,
        groesse_bytes=len(daten),
        daten=daten,
        anzahl_konvois=len(stand["convoys"]),
        anzahl_fahrzeuge=len(stand["vehicles"]),
        erstellt_von=von.id if von is not None else None,
    )
    db.add(punkt)
    await db.flush()
    return punkt, True


async def alte_loeschen(db: AsyncSession, *, tage: int) -> int:
    """Löscht Punkte älter als ``tage`` — den jüngsten je Organisation nie."""
    grenze = datetime.now(timezone.utc) - timedelta(days=tage)
    juengste = (
        select(
            Wiederherstellungspunkt.id,
            func.row_number().over(
                partition_by=Wiederherstellungspunkt.organization_id,
                order_by=Wiederherstellungspunkt.erstellt_at.desc(),
            ).label("rang"),
        ).subquery()
    )
    behalten = select(juengste.c.id).where(juengste.c.rang == 1)
    ergebnis = await db.execute(
        delete(Wiederherstellungspunkt)
        .where(Wiederherstellungspunkt.erstellt_at < grenze)
        .where(Wiederherstellungspunkt.id.not_in(behalten))
    )
    return ergebnis.rowcount or 0


# ---------------------------------------------------------------------------
# Regeln: was fehlt, was zurückkommt — ohne Datenbank
# ---------------------------------------------------------------------------
#
# Wiederhergestellt wird nur, was heute (per ID) fehlt; nichts Bestehendes wird
# geändert. Die einzige Ausnahme: Ein zurückkommendes Fahrzeug wird in heute
# bestehenden Konvois, die noch in Planung sind, wieder eingeplant — ans Ende der
# Marschfolge, weil seine alte Position inzwischen einem anderen gehören kann. In
# einem laufenden Konvoi stünde es sonst plötzlich in der Marschfolge der Führung.
#
# Die Zeilen eines Plans bleiben in der Form des Punkts (IDs als Text, Geometrie als
# GeoJSON); ``zeile_zurueck`` wandelt sie beim Einfügen um.

STATUS_PLANUNG = "planning"
_LAUFEND = frozenset({"active", "running"})

# Einfügereihenfolge: Konvois vor ihrem Zubehör, Fahrzeuge vor der Zuordnung.
REIHENFOLGE = ("convoys", "routes", "waypoints", "vehicles", "convoy_vehicles")


@dataclass
class Heute:
    """Was die Organisation heute hat — so viel, wie die Regeln brauchen."""

    konvoi_ids: set[uuid.UUID]
    fahrzeug_ids: set[uuid.UUID]
    konvoi_status: dict[uuid.UUID, str]
    naechste_position: dict[uuid.UUID, int]  # max(position)+1 je heutigem Konvoi
    nutzer_ids: set[uuid.UUID]
    # Geteilte Konvois (services/gruppen.py): Gruppe → Stamm, und je heutigem Konvoi
    # seine Fahrzeuge.
    staemme: dict[uuid.UUID, uuid.UUID] = field(default_factory=dict)
    fahrzeuge_je_konvoi: dict[uuid.UUID, set[uuid.UUID]] = field(default_factory=dict)


@dataclass
class Fehlend:
    konvois: list[dict] = field(default_factory=list)
    fahrzeuge: list[dict] = field(default_factory=list)


@dataclass
class Plan:
    zeilen: dict[str, list[dict]]
    hinweise: list[str]


class NichtMehrFehlend(Exception):
    """Eine gewählte ID existiert heute wieder oder steht nicht im Punkt."""

    def __init__(self, ids: set[uuid.UUID]):
        self.ids = set(ids)
        super().__init__(f"nicht mehr fehlend: {sorted(str(i) for i in self.ids)}")


def format_pruefen(stand: dict) -> None:
    if stand.get("format") != FORMAT:
        raise ValueError(f"Unbekanntes Format: {stand.get('format')!r}")
    if stand.get("version") != FORMAT_VERSION:
        raise ValueError(f"Unbekannte Fassung: {stand.get('version')!r}")


def _id(wert) -> uuid.UUID | None:
    if wert is None:
        return None
    return wert if isinstance(wert, uuid.UUID) else uuid.UUID(str(wert))


def _name(zeile: dict | None, ersatz: str) -> str:
    if zeile and zeile.get("name"):
        return str(zeile["name"])
    return ersatz


def _nach_id(zeilen: list[dict]) -> dict[uuid.UUID, dict]:
    return {_id(z["id"]): z for z in zeilen}


def _grund_nicht_eingeplant(konvoi_id: uuid.UUID, heute: Heute) -> str | None:
    """``None`` heißt: wird eingeplant."""
    if konvoi_id not in heute.konvoi_ids:
        return "Konvoi gelöscht"
    status = heute.konvoi_status.get(konvoi_id)
    if status == STATUS_PLANUNG:
        return None
    if status in _LAUFEND:
        return "Konvoi läuft"
    if status == "completed":
        return "Konvoi abgeschlossen"
    return "Konvoi nicht in Planung"


def fehlend(stand: dict, heute: Heute) -> Fehlend:
    """Was der Punkt hat und heute fehlt — für die Auswahl im Portal."""
    konvois = stand.get("convoys", [])
    konvoi_nach_id = _nach_id(konvois)
    cvs = stand.get("convoy_vehicles", [])
    ergebnis = Fehlend()

    for k in konvois:
        kid = _id(k["id"])
        if kid in heute.konvoi_ids:
            continue
        ergebnis.konvois.append({
            "id": str(kid),
            "name": _name(k, "Konvoi ohne Namen"),
            "wegpunkte": sum(1 for w in stand.get("waypoints", []) if _id(w.get("convoy_id")) == kid),
            "fahrzeuge": sum(1 for cv in cvs if _id(cv.get("convoy_id")) == kid),
            # Unterkonvois, die es heute gibt: deren Verweis hat das Löschen geleert, und
            # wiederhergestellt wird nichts Bestehendes — sie bleiben eigenständig.
            "unterkonvois_heute": [
                _name(u, "Konvoi ohne Namen") for u in konvois
                if _id(u.get("parent_convoy_id")) == kid and _id(u["id"]) in heute.konvoi_ids
            ],
        })

    for f in stand.get("vehicles", []):
        fid = _id(f["id"])
        if fid in heute.fahrzeug_ids:
            continue
        war_in = []
        for cv in cvs:
            if _id(cv.get("vehicle_id")) != fid:
                continue
            kid = _id(cv["convoy_id"])
            grund = _grund_nicht_eingeplant(kid, heute)
            war_in.append({
                "id": str(kid),
                "name": _name(konvoi_nach_id.get(kid), "unbekannter Konvoi"),
                "wird_eingeplant": grund is None,
                "grund": grund,
            })
        ergebnis.fahrzeuge.append({"id": str(fid), "name": _name(f, "Fahrzeug ohne Namen"), "war_in": war_in})
    return ergebnis


def stamm_im_punkt(k: dict) -> uuid.UUID | None:
    """Der Stamm, wenn diese Zeile eine Gruppe ist."""
    return _id(k.get("parent_convoy_id")) if k.get("geteilt_at") else None


def _eltern_zuerst(konvois: list[dict]) -> list[dict]:
    """Ein Unterkonvoi braucht seinen Elternkonvoi schon in der Tabelle."""
    offen = list(konvois)
    ids = {_id(k["id"]) for k in offen}
    fertig: list[dict] = []
    gesetzt: set[uuid.UUID] = set()
    while offen:
        weiter = []
        for k in offen:
            eltern = _id(k.get("parent_convoy_id"))
            if eltern is None or eltern not in ids or eltern in gesetzt:
                fertig.append(k)
                gesetzt.add(_id(k["id"]))
            else:
                weiter.append(k)
        if len(weiter) == len(offen):  # Kreis — kann es nicht geben, aber nicht endlos laufen
            fertig.extend(weiter)
            break
        offen = weiter
    return fertig


def planen(
    stand: dict,
    heute: Heute,
    *,
    konvois: set[uuid.UUID],
    fahrzeuge: set[uuid.UUID],
    admin_id: uuid.UUID,
) -> Plan:
    """Die Zeilen, die eine Wiederherstellung einfügt, und die Hinweise dazu.

    Wirft ``NichtMehrFehlend``, wenn eine gewählte ID heute existiert oder nicht im
    Punkt steht — dann hat jemand anderes schneller gehandelt, oder die Auswahl ist alt.
    """
    konvoi_nach_id = _nach_id(stand.get("convoys", []))
    fahrzeug_nach_id = _nach_id(stand.get("vehicles", []))
    konvois = {_id(k) for k in konvois}
    fahrzeuge = {_id(f) for f in fahrzeuge}

    falsch = {k for k in konvois if k in heute.konvoi_ids or k not in konvoi_nach_id}
    falsch |= {f for f in fahrzeuge if f in heute.fahrzeug_ids or f not in fahrzeug_nach_id}
    if falsch:
        raise NichtMehrFehlend(falsch)

    hinweise: list[str] = []
    zeilen: dict[str, list[dict]] = {t: [] for t in REIHENFOLGE}

    def besitzer(z: dict, art: str) -> dict:
        if _id(z.get("owner_id")) not in heute.nutzer_ids:
            hinweise.append(
                f"{art} „{_name(z, '?')}“: Der frühere Besitzer existiert nicht mehr; "
                "Besitzer ist jetzt, wer wiederhergestellt hat."
            )
            z = {**z, "owner_id": str(admin_id)}
        return z

    # Konvois samt Wegpunkten und Route
    for k in _eltern_zuerst([konvoi_nach_id[k] for k in konvois]):
        eltern = _id(k.get("parent_convoy_id"))
        if eltern is not None and eltern not in heute.konvoi_ids and eltern not in konvois:
            hinweise.append(
                f"Konvoi „{_name(k, '?')}“: Der übergeordnete Konvoi "
                f"„{_name(konvoi_nach_id.get(eltern), 'unbekannt')}“ fehlt; "
                "der Konvoi kommt als eigenständiger Konvoi zurück."
            )
            k = {**k, "parent_convoy_id": None}
        zeilen["convoys"].append(besitzer(k, "Konvoi"))

    for tabelle in ("routes", "waypoints"):
        zeilen[tabelle] = [dict(z) for z in stand.get(tabelle, []) if _id(z.get("convoy_id")) in konvois]

    for f in fahrzeuge:
        zeilen["vehicles"].append(besitzer(fahrzeug_nach_id[f], "Fahrzeug"))

    # Ein Fahrzeug steht in höchstens einem Konvoi aus Stamm und Gruppen. Wurde es seit dem
    # Punkt verschoben oder nebenan eingeplant, gilt das; es kommt kein zweites Mal hinein.
    staemme = dict(heute.staemme)
    staemme.update({_id(k["id"]): s for k in zeilen["convoys"] if (s := stamm_im_punkt(k)) is not None})
    steht_in: dict[uuid.UUID, set[uuid.UUID]] = {}
    for kid, fids in heute.fahrzeuge_je_konvoi.items():
        steht_in.setdefault(staemme.get(kid, kid), set()).update(fids)

    def einplanen(cv: dict, konvoi: str, fahrzeug: str) -> bool:
        kid, fid = _id(cv["convoy_id"]), _id(cv["vehicle_id"])
        familie = steht_in.setdefault(staemme.get(kid, kid), set())
        if fid in familie:
            hinweise.append(
                f"Fahrzeug „{fahrzeug}“ steht schon in einem anderen Konvoi dieser Teilung und "
                f"wird in „{konvoi}“ nicht noch einmal eingeplant."
            )
            return False
        familie.add(fid)
        zeilen["convoy_vehicles"].append(cv)
        return True

    # Zuordnungen: mit dem Konvoi in alter Position, sonst ans Ende eines Konvois in Planung.
    vorhanden = heute.fahrzeug_ids | fahrzeuge
    naechste = dict(heute.naechste_position)
    for cv in stand.get("convoy_vehicles", []):
        kid, fid = _id(cv["convoy_id"]), _id(cv["vehicle_id"])
        konvoi_name = _name(konvoi_nach_id.get(kid), "unbekannter Konvoi")
        fahrzeug_name = _name(fahrzeug_nach_id.get(fid), "ein Fahrzeug einer anderen Organisation")
        if kid in konvois:
            if fid in vorhanden:
                einplanen(dict(cv), konvoi_name, fahrzeug_name)
            else:
                hinweise.append(
                    f"Konvoi „{konvoi_name}“: Fahrzeug „{fahrzeug_name}“ gibt es nicht mehr "
                    "und wird nicht mit zurückgeholt; es fehlt in der Marschfolge."
                )
        elif fid in fahrzeuge:
            grund = _grund_nicht_eingeplant(kid, heute)
            if grund is None:
                position = naechste.get(kid, 0)
                neu = {**cv, "position": position}
                if not einplanen(neu, konvoi_name, fahrzeug_name):
                    continue
                naechste[kid] = position + 1
                # Am Ende der Marschfolge passt die alte Sonderfunktion nicht mehr: ein zweiter
                # Spitzenführer, ein Schließender, der nicht zuletzt fährt. Sie fällt weg.
                if cv.get("sonderfunktion"):
                    funktion = SONDERFUNKTION_LABELS.get(cv["sonderfunktion"], cv["sonderfunktion"])
                    hinweise.append(
                        f"Fahrzeug „{fahrzeug_name}“ ist in „{konvoi_name}“ wieder eingeplant, "
                        f"am Ende der Marschfolge und ohne seine frühere Sonderfunktion „{funktion}“."
                    )
                    neu["sonderfunktion"] = None
            else:
                hinweise.append(
                    f"Fahrzeug „{fahrzeug_name}“ wird in „{konvoi_name}“ nicht wieder eingeplant: {grund}."
                )

    return Plan(zeilen=zeilen, hinweise=hinweise)


def _zurueck(typ, wert):
    if wert is None:
        return None
    if isinstance(typ, Geometry):
        return from_shape(shape(wert), srid=4326)
    if isinstance(typ, Uuid):
        return _id(wert)
    if isinstance(typ, DateTime):
        return wert if isinstance(wert, datetime) else datetime.fromisoformat(wert)
    if isinstance(typ, Date):
        return wert if isinstance(wert, date) else date.fromisoformat(wert)
    return wert  # JSON/JSONB, Text, Zahlen, Wahrheitswerte: so, wie sie im Punkt stehen


def zeile_zurueck(modell: type, daten: dict) -> dict:
    """Eine Zeile aus dem Punkt zurück in Python-Werte für ``modell``.

    Schlüssel, die das Modell nicht mehr kennt, fallen weg; Spalten, die im Punkt
    fehlen (Punkt von vor einer Migration), bleiben weg — dann greift der Standard.
    """
    ergebnis = {}
    for attr in inspect(modell).column_attrs:
        if attr.key in daten:
            ergebnis[attr.key] = _zurueck(attr.columns[0].type, daten[attr.key])
    return ergebnis
