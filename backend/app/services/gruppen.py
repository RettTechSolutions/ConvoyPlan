"""Familie: Stamm und Gruppen eines geteilten Konvois.

Eine Gruppe ist ein Unterkonvoi mit ``geteilt_at``; andere Unterkonvois gehören nie
dazu. Belegung, Quittungen und Co. werden unter dem **Stamm** geführt, damit beim
Teilen nichts umziehen muss. Den Stamm braucht das auch ohne Datenbank, deshalb die
Tabelle Gruppe → Stamm im Speicher (beim Start geladen). Wo ein Fahrzeug steht,
wird dagegen nicht zwischengespeichert, sondern je Frame gefragt.
"""

import uuid
from collections.abc import Collection

from sqlalchemy import and_, case, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.convoy import Convoy, ConvoyVehicle

_staemme: dict[str, str] = {}

_IST_GRUPPE = and_(Convoy.parent_convoy_id.is_not(None), Convoy.geteilt_at.is_not(None))


def stamm(convoy_id: str) -> str:
    """Der Stamm des Konvois; ein unbekannter ist sein eigener."""
    return _staemme.get(convoy_id, convoy_id)


def merken(gruppe: str, stamm: str) -> None:
    if gruppe != stamm:
        _staemme[gruppe] = stamm


def vergessen(gruppe: str) -> None:
    """Auch die Gruppen dieses Konvois: Nach dem Löschen eines Stamms stehen sie allein."""
    _staemme.pop(gruppe, None)
    for kind in [k for k, s in _staemme.items() if s == gruppe]:
        del _staemme[kind]


def leeren() -> None:
    _staemme.clear()


async def laden(db: AsyncSession) -> None:
    zeilen = (await db.execute(select(Convoy.id, Convoy.parent_convoy_id).where(_IST_GRUPPE))).all()
    leeren()
    for gruppe, eltern in zeilen:
        merken(str(gruppe), str(eltern))


def _stamm_von(convoy_id: uuid.UUID):
    return (
        select(case((_IST_GRUPPE, Convoy.parent_convoy_id), else_=Convoy.id))
        .where(Convoy.id == convoy_id)
        .scalar_subquery()
    )


def _in_familie(stamm_id):
    return or_(
        Convoy.id == stamm_id,
        and_(Convoy.parent_convoy_id == stamm_id, Convoy.geteilt_at.is_not(None)),
    )


async def familie(db: AsyncSession, convoy_id: uuid.UUID) -> list[uuid.UUID]:
    """Stamm zuerst, dann die Gruppen in der Reihenfolge des Teilens."""
    stamm_id = (await db.execute(select(_stamm_von(convoy_id)))).scalar() or convoy_id
    ergebnis = await db.execute(
        select(Convoy.id)
        .where(Convoy.parent_convoy_id == stamm_id, Convoy.geteilt_at.is_not(None))
        .order_by(Convoy.geteilt_at, Convoy.id)
    )
    kinder = list(ergebnis.scalars())
    for kind in kinder:
        merken(str(kind), str(stamm_id))
    return [stamm_id, *kinder]


async def sperren(db: AsyncSession, convoy_id: uuid.UUID) -> uuid.UUID | None:
    """Sperrt den Stamm der Familie bis zum Ende der Transaktion und nennt ihn.

    Unter dieser Sperre ändert sich keine Zuordnung in der Familie: Jeder Weg, der eine
    anlegt, umzieht oder neu nummeriert, nimmt sie zuerst, danach die Zeilen von
    ``convoy_vehicles`` nach Fahrzeug-ID. ``FOR NO KEY UPDATE``, weil ein laufender Frame
    die Zeile seines Fahrzeugs hält und über den Fremdschlüssel seiner Position den Stamm
    braucht — mit ``FOR UPDATE`` warteten beide aufeinander. None: Konvoi gibt es nicht."""
    abfrage = select(Convoy.id).where(Convoy.id == _stamm_von(convoy_id)).with_for_update(key_share=True)
    # Zweimal: Wartete die Sperre, während der Stamm gelöscht wurde, steht der Konvoi
    # jetzt allein und ist sein eigener.
    return (await db.scalar(abfrage)) or (await db.scalar(abfrage))


async def sperren_alle(db: AsyncSession, convoy_ids: Collection[uuid.UUID]) -> None:
    """``sperren`` für mehrere Konvois: je Familie einmal, in fester Reihenfolge."""
    if convoy_ids:
        abfrage = select(case((_IST_GRUPPE, Convoy.parent_convoy_id), else_=Convoy.id))
        for stamm_id in sorted(set(await db.scalars(abfrage.where(Convoy.id.in_(convoy_ids))))):
            await sperren(db, stamm_id)


async def _finden(db: AsyncSession, convoy_id: uuid.UUID, vehicle_id: uuid.UUID, was, sperre: dict | None):
    """``was`` aus der Zuordnung des Fahrzeugs in der Familie, oder None."""
    stamm_id = _stamm_von(convoy_id)
    abfrage = (
        select(was, ConvoyVehicle.convoy_id, stamm_id)
        .join(Convoy, Convoy.id == ConvoyVehicle.convoy_id)
        .where(ConvoyVehicle.vehicle_id == vehicle_id, _in_familie(stamm_id))
    )
    if sperre is not None:
        abfrage = abfrage.with_for_update(of=ConvoyVehicle, **sperre)
    # Nach dem Warten gilt der Stand unter der Sperre, nicht ein schon geladener.
    abfrage = abfrage.execution_options(populate_existing=sperre is not None)
    zeile = (await db.execute(abfrage)).first()
    if zeile is None and sperre is not None:
        # Wartete die Sperre auf einen Umzug, fällt die Zeile aus dem Ergebnis statt
        # an ihrem neuen Platz zu erscheinen. Erst eine neue Abfrage sieht sie dort.
        zeile = (await db.execute(abfrage)).first()
    if zeile is None:
        return None
    gefunden, konvoi_id, stamm_gefunden = zeile
    merken(str(konvoi_id), str(stamm_gefunden))
    merken(str(convoy_id), str(stamm_gefunden))
    return gefunden


# Hält die Zuordnung fest: Ein Umzug (``FOR UPDATE``) wartet, andere Meldungen nicht.
_HALTEN = {"read": True, "key_share": True}


async def konvoi_des_fahrzeugs(
    db: AsyncSession, convoy_id: uuid.UUID, vehicle_id: uuid.UUID, *, sperren: bool = False
) -> uuid.UUID | None:
    """In welchem Konvoi der Familie das Fahrzeug steht.

    ``sperren`` hält die Zuordnung bis zum Ende der Transaktion fest
    (``FOR KEY SHARE``): Ein Umzug wartet dann, bis geschrieben ist.
    """
    return await _finden(db, convoy_id, vehicle_id, ConvoyVehicle.convoy_id, _HALTEN if sperren else None)


async def zuordnung(
    db: AsyncSession, convoy_id: uuid.UUID, vehicle_id: uuid.UUID, *, allein: bool = False
) -> ConvoyVehicle | None:
    """Die Zeile des Fahrzeugs in seiner Familie, festgehalten wie bei ``konvoi_des_fahrzeugs``.

    Für jeden Weg, der für ein Fahrzeug schreibt, und **vor** dem ersten Schreiben: Das
    Teilen sperrt erst die Zuordnungen und fasst dann die Positionen an, andersherum
    warteten beide aufeinander. Geschrieben und verteilt wird in ``.convoy_id``, nicht in
    dem Konvoi, unter dem gefragt wurde. ``allein`` lässt auch keinen zweiten Schreiber zu.
    """
    return await _finden(db, convoy_id, vehicle_id, ConvoyVehicle, {"key_share": True} if allein else _HALTEN)
