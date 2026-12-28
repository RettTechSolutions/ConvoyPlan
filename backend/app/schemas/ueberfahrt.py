"""Fähren und Autozüge im Tracking (``services/ueberfahrt.py``)."""
import uuid
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Art = Literal["faehre", "autozug"]
MAX_DAUER = timedelta(hours=72)


def _ohne_zone(wert: datetime | None) -> datetime | None:
    return wert.replace(tzinfo=None) if wert is not None else None


class UeberfahrtAngaben(BaseModel):
    """Was die Planung zu einer Überfahrt einträgt. Uhrzeiten in deutscher Ortszeit."""

    nr: int = Field(ge=0)
    art: Art = "faehre"
    name: str | None = Field(default=None, max_length=80)
    schiff: str | None = Field(default=None, max_length=80)
    mmsi: str | None = None
    ab: datetime | None = None
    an: datetime | None = None

    _zone = field_validator("ab", "an")(_ohne_zone)

    @field_validator("name", "schiff", "mmsi", mode="before")
    @classmethod
    def _leer(cls, wert):
        return (wert.strip() or None) if isinstance(wert, str) else wert

    @field_validator("mmsi")
    @classmethod
    def _mmsi(cls, wert: str | None) -> str | None:
        if wert is not None and not (len(wert) == 9 and wert.isascii() and wert.isdigit()):
            raise ValueError("Die MMSI hat neun Ziffern")
        return wert

    @model_validator(mode="after")
    def _zeiten(self):
        if self.ab and self.an and not timedelta(0) < self.an - self.ab <= MAX_DAUER:
            raise ValueError("Die Ankunft muss nach der Abfahrt liegen, höchstens drei Tage")
        return self


class AnBord(BaseModel):
    """Eintragung der Führung; ``an_bord`` leer heißt wieder automatisch."""

    nr: int | None = None
    an_bord: bool | None = None
    ab: datetime | None = None

    _zone = field_validator("ab")(_ohne_zone)


class UeberfahrtZeile(BaseModel):
    nr: int
    km: float
    laenge_km: float
    von_m: int
    bis_m: int
    lat: float
    lon: float
    ziel_lat: float
    ziel_lon: float
    linie: list[list[float]]
    dauer_s: int
    art: Art
    name: str | None
    schiff: str | None
    mmsi: str | None
    # Wie eingetragen, Ortszeit ohne Zone.
    ab_eingetragen: datetime | None
    an_eingetragen: datetime | None
    # Was gilt: eingetragen, sonst aus dem Zeitplan.
    ab: datetime | None
    an: datetime | None
    ab_quelle: Literal["eingetragen", "zeitplan"] | None


class FahrzeugAnBord(BaseModel):
    vehicle_id: uuid.UUID
    nr: int
    ab: datetime
    an: datetime
    quelle: Literal["automatisch", "manuell"]
    # Falsch: Es sendet gerade selbst, die echte Position gilt.
    geschaetzt: bool
    ueberfaellig: bool


class UeberfahrtAntwort(BaseModel):
    ueberfahrten: list[UeberfahrtZeile]
    fahrzeuge: list[FahrzeugAnBord]
    # Fahrzeuge, für die die Führung etwas eingetragen hat: an Bord oder nicht.
    von_hand: dict[uuid.UUID, bool]
