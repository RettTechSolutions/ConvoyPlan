import uuid
from datetime import datetime

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel


def _abfahrt(wert: datetime) -> datetime:
    # Ortszeit ohne Zone wie der Abmarsch. Das Jahr begrenzt, weil daraus eine
    # Haltezeit in Minuten wird, die in die Spalte passen muss.
    if not 2000 <= wert.year <= 2100:
        raise ValueError("Abfahrtszeit außerhalb des gültigen Zeitraums")
    return wert.replace(tzinfo=None)


Abfahrt = Annotated[datetime, AfterValidator(_abfahrt)]


class WaypointCreate(BaseModel):
    name: str
    type: str = "waypoint"  # waypoint | stop | checkpoint | technical_stop
    lat: float
    lon: float
    hold_duration_min: int = 0
    # Feste Abfahrt statt Haltezeit (services/zeitplan.py). Die Haltezeit folgt
    # aus der Ankunft, sobald die Route berechnet ist.
    abfahrt_fest: Abfahrt | None = None
    halt_purpose: str | None = None  # fuel | rest | maintenance | other
    notes: str | None = None
    order_index: int = 0
    # Ein von der Anwendung *vorgeschlagener* Halt (Technischer Halt,
    # Tankstopp): `order_index` ist nur ein Anhängen ans Listenende, die
    # nächste Routenberechnung ordnet ihn entlang der Route ein. Wer einen
    # Wegpunkt selbst setzt, lässt das Feld weg.
    pending_placement: bool = False
    # Übernommen aus der Halte-Empfehlung (tech | break | daily_rest) — siehe
    # app/services/halte_vorschlag.py. Wer selbst einen Halt setzt, lässt es weg.
    vorschlag_art: Literal["tech", "break", "daily_rest"] | None = None


class WaypointUpdate(BaseModel):
    name: str | None = None
    type: str | None = None
    lat: float | None = None
    lon: float | None = None
    planned_arrival: datetime | None = None
    planned_departure: datetime | None = None
    hold_duration_min: int | None = None
    # Mitgeschickt und ``null`` heißt: wieder über die Haltezeit.
    abfahrt_fest: Abfahrt | None = None
    halt_purpose: str | None = None
    notes: str | None = None
    order_index: int | None = None
    # Sondergenehmigung für die Zufahrt (services/zufahrt.py).
    zufahrt_ausnahme: bool | None = None


class WaypointResponse(BaseModel):
    id: uuid.UUID
    name: str
    type: str
    lat: float | None = None
    lon: float | None = None
    planned_arrival: datetime | None
    planned_departure: datetime | None
    hold_duration_min: int
    wartezeit_min: int = 0
    abfahrt_fest: datetime | None = None
    halt_purpose: str | None = None
    notes: str | None
    order_index: int
    pending_placement: bool = False
    vorschlag_art: str | None = None
    zufahrt_ausnahme: bool = False

    model_config = {"from_attributes": True}


class WaypointReorderItem(BaseModel):
    id: uuid.UUID
    order_index: int
