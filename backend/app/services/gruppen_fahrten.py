"""Welche Fahrzeuge eine geteilte Familie wann wo hatte, wenn welche zurückkamen.

``convoy_vehicles`` sagt, wo ein Fahrzeug heute steht; ``GruppenFahrt``, wann es davor in
einer Gruppe fuhr. Aktionsseite und Bilanz fragen hier, wer zu einem Zeitpunkt wo dabei war.
Ohne Zusammenführung gibt es keine ``Familie``, und dort bleibt alles beim Alten.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.convoy import Convoy, ConvoyVehicle
from app.models.zusammenfuehrung import GruppenFahrt, Zusammenfuehrung

SPITZE = "spitzenführer"

# Wer erst nach dem Teilen in die Gruppe kam, war nie im Stamm. Für ihn gilt ihr
# Beginn: Bis dahin füllen die anderen seine Löcher.
UMGEZOGEN = func.coalesce(
    ConvoyVehicle.umgezogen_at,
    case((Convoy.parent_convoy_id.is_not(None), Convoy.geteilt_at)),
)


@dataclass(frozen=True)
class Fahrt:
    gruppe_id: uuid.UUID
    von: datetime
    bis: datetime
    reihenfolge: int
    spitze: bool


@dataclass(frozen=True)
class Mitglied:
    id: uuid.UUID
    konvoi: uuid.UUID | None  # heute; ``None``: in keinem der Familie mehr
    umgezogen: datetime | None
    spitze: bool
    reihenfolge: int
    ueberfahrt: dict | None
    fahrten: tuple[Fahrt, ...]  # der Zeit nach

    def damals(self, t: datetime) -> Fahrt | None:
        """Die Fahrt, aus der das Fahrzeug zu ``t`` noch nicht zurück war. Auch vor ihrem
        Beginn: Eine Teilung zeigt die Seite sofort, erst die Rückkehr verzögert."""
        return next((f for f in self.fahrten if t < f.bis), None)

    @property
    def getrennt_ab(self) -> datetime | None:
        """Seit wann es zum ersten Mal nicht mehr mit dem Stamm fuhr."""
        return self.fahrten[0].von if self.fahrten else self.umgezogen


@dataclass(frozen=True)
class Rolle:
    """Ein Fahrzeug, wie es in einem Konvoi zu zählen ist."""

    mitglied: Mitglied
    spitze: bool
    reihenfolge: int
    # Schon zurück, während die Gruppe weiterfuhr: Gezählt wird es, vertreten kann es sie nicht.
    zurueck_seit: datetime | None = None


@dataclass(frozen=True)
class Familie:
    stamm_id: uuid.UUID
    konvois: tuple[uuid.UUID, ...]
    mitglieder: tuple[Mitglied, ...]

    def rollen(self, convoy_id: uuid.UUID, t: datetime) -> list[Rolle]:
        """Wer für die Seite zu ``t`` in ``convoy_id`` steht."""
        raus = []
        for x in self.mitglieder:
            fort = x.damals(t)
            hier = [f for f in x.fahrten if f.gruppe_id == convoy_id]
            if hier and x.konvoi != convoy_id:
                f = fort if fort in hier else hier[-1]
                raus.append(Rolle(x, f.spitze, f.reihenfolge, None if fort in hier else f.bis))
            elif x.konvoi == convoy_id and (convoy_id != self.stamm_id or fort is None):
                raus.append(Rolle(x, x.spitze, x.reihenfolge))
        return sorted(raus, key=lambda r: r.reihenfolge)

    def uebrige(self, convoy_id: uuid.UUID, t: datetime) -> list[tuple[Mitglied, uuid.UUID | None]]:
        """Alle anderen, und in welchem Konvoi sie zu ``t`` zählen."""
        dabei = {r.mitglied.id for r in self.rollen(convoy_id, t)}
        return [
            (x, fort.gruppe_id if (fort := x.damals(t)) else x.konvoi)
            for x in self.mitglieder if x.id not in dabei
        ]


async def laden(db: AsyncSession, convoy_id: uuid.UUID) -> Familie | None:
    """Die Familie von ``convoy_id``; ``None``, solange aus ihr niemand zurückkam."""
    stamm = select(case(
        (Convoy.parent_convoy_id.is_not(None) & Convoy.geteilt_at.is_not(None), Convoy.parent_convoy_id),
        else_=Convoy.id,
    )).where(Convoy.id == convoy_id).scalar_subquery()
    zeilen = (await db.execute(
        select(GruppenFahrt, Zusammenfuehrung.stamm_id)
        .join(Zusammenfuehrung, Zusammenfuehrung.id == GruppenFahrt.zusammenfuehrung_id)
        .where(Zusammenfuehrung.stamm_id == stamm).order_by(GruppenFahrt.bis)
    )).all()
    if not zeilen:
        return None
    stamm_id = zeilen[0].stamm_id
    fahrten: dict[uuid.UUID, list[Fahrt]] = {}
    for f, _ in zeilen:
        # Aus dem Pool gelöscht: Gezählt wird es weiter, einen Verlauf hat es nicht mehr.
        fahrten.setdefault(f.vehicle_id or f.id, []).append(
            Fahrt(f.gruppe_id, f.von, f.bis, f.reihenfolge, f.spitze)
        )
    konvois = tuple(await db.scalars(select(Convoy.id).where(
        (Convoy.id == stamm_id) | (Convoy.parent_convoy_id == stamm_id) & Convoy.geteilt_at.is_not(None)
    )))
    mitglieder = [
        Mitglied(
            z.vehicle_id, z.convoy_id, z.umgezogen, z.sonderfunktion == SPITZE, z.position,
            z.ueberfahrt, tuple(fahrten.pop(z.vehicle_id, ())),
        )
        for z in await db.execute(
            select(
                ConvoyVehicle.vehicle_id, ConvoyVehicle.convoy_id, ConvoyVehicle.sonderfunktion,
                ConvoyVehicle.position, ConvoyVehicle.ueberfahrt, UMGEZOGEN.label("umgezogen"),
            )
            .join(Convoy, Convoy.id == ConvoyVehicle.convoy_id)
            .where(ConvoyVehicle.convoy_id.in_(konvois))
        )
    ]
    mitglieder += [
        Mitglied(v, None, None, False, 0, None, tuple(fs)) for v, fs in fahrten.items()
    ]
    return Familie(stamm_id, konvois, tuple(mitglieder))


def spuren(tabelle, konvois: Iterable[uuid.UUID], fahrzeuge: Iterable[uuid.UUID], ab: datetime, jetzt: datetime):
    """Die Punkte dieser Fahrzeuge aus der ganzen Familie, jeder einmal: Beim Umziehen wird
    kopiert, und wo ein Fahrzeug danach steht, liegt nicht immer alles."""
    return (
        select(tabelle.vehicle_id, tabelle.recorded_at, tabelle.lat, tabelle.lon)
        .where(
            tabelle.convoy_id.in_(list(konvois)), tabelle.vehicle_id.in_(list(fahrzeuge)),
            tabelle.recorded_at.between(ab, jetzt),
        )
        .distinct(tabelle.vehicle_id, tabelle.recorded_at)
        .order_by(tabelle.vehicle_id, tabelle.recorded_at)
    )
