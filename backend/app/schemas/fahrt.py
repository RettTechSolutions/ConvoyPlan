"""Antwortformen der Fahrtaufzeichnung (``GET /api/convoys/{id}/fahrt``)."""
import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class FahrtPlanAntwort(BaseModel):
    gueltig_ab: datetime
    geojson: dict


class FahrtFahrzeug(BaseModel):
    # None, wenn das Fahrzeug nach dem Marsch aus dem Pool gelöscht wurde.
    vehicle_id: uuid.UUID | None
    name: str
    # Das Fahrzeug hat keine eigene Farbe; das Frontend vergibt sie aus einer Palette.
    farbe: str | None
    # [lon, lat, ISO-Zeit]
    punkte: list[list[float | str]]
    anfang: datetime
    ende: datetime
    strecke_m: float


class FahrtAbweichung(BaseModel):
    vehicle_id: uuid.UUID | None
    name: str
    beginn: datetime
    ende: datetime
    max_abstand_m: float
    km_plan: float | None


class FahrtHalt(BaseModel):
    vehicle_id: uuid.UUID | None
    name: str
    beginn: datetime
    dauer_s: int
    lat: float
    lon: float
    wegpunkt: str | None


class FahrtLuecke(BaseModel):
    vehicle_id: uuid.UUID | None
    name: str
    beginn: datetime
    ende: datetime
    # Keine fehlenden Daten: Das Fahrzeug fuhr in dieser Gruppe, ihr Bericht hat die Strecke.
    in_gruppe: str | None = None


class FahrtAntwort(BaseModel):
    aufzeichnen: bool
    plaene: list[FahrtPlanAntwort] = Field(default_factory=list)
    fahrzeuge: list[FahrtFahrzeug] = Field(default_factory=list)
    abweichungen: list[FahrtAbweichung] = Field(default_factory=list)
    halte: list[FahrtHalt] = Field(default_factory=list)
    luecken: list[FahrtLuecke] = Field(default_factory=list)


class FahrtEinstellung(BaseModel):
    aufbewahrung_tage: int
