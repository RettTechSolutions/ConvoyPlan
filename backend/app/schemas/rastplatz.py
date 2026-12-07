"""Ein Rastplatz, wie er gepflegt, ausgeliefert und übernommen wird.

`RastplatzDaten` ist zugleich der Inhalt eines Eintrags im Datenstand
(`services/datensaetze.py`, Datensatz `rastplaetze`): Die Instanz prüft jeden
übernommenen Eintrag mit demselben Modell. Felder nur hinzufügen — alte Instanzen
lesen den Stand mit `extra="ignore"`, ein umbenanntes Feld verlören sie still.
"""
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.rastplatz import VERSORGUNG

Art = Literal["autohof", "rastanlage", "parkplatz", "sonstiges"]


class RastplatzDaten(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1, max_length=200)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    art: Art = "parkplatz"
    stellplaetze_lkw: int | None = Field(default=None, ge=0, le=10000)
    max_laenge_m: float | None = Field(default=None, gt=0, le=100)
    fahrtrichtung_grad: int | None = Field(default=None, ge=0, lt=360)
    richtung: str | None = Field(default=None, max_length=120)
    versorgung: list[str] = Field(default_factory=list, max_length=len(VERSORGUNG))
    hinweis: str | None = Field(default=None, max_length=2000)

    @field_validator("name", "richtung", "hinweis", mode="before")
    @classmethod
    def _trimmen(cls, v):
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

    @field_validator("versorgung")
    @classmethod
    def _versorgung(cls, v: list[str]) -> list[str]:
        unbekannt = [x for x in v if x not in VERSORGUNG]
        if unbekannt:
            raise ValueError(f"unbekannte Versorgung: {', '.join(unbekannt)}")
        return [x for x in VERSORGUNG if x in v]  # feste Reihenfolge, ohne Doppelte


class RastplatzEintrag(RastplatzDaten):
    """Ein Eintrag im Datenstand: mit der Kennung des Hosting-Servers."""

    id: uuid.UUID
    # 'osm': aus OpenStreetMap übernommen — die Instanz nennt die Quelle (ODbL).
    quelle: Literal["redaktion", "osm"] = "redaktion"
    # Enthält Daten aus dem Stellplatz-Informationsdienst von Toll Collect: die Instanz nennt
    # die Quelle (Nutzungsbedingungen, Ziffer 4.2). Ein eigener Schalter statt eines dritten
    # Werts für `quelle` — den verwürfen ältere Instanzen samt dem ganzen Stand.
    quelle_sid: bool = False


class RastplatzResponse(RastplatzEintrag):
    model_config = ConfigDict(from_attributes=True)

    aktualisiert_at: datetime | None = None
    osm_ref: str | None = None
    sid_ref: str | None = None
    sid_eigen: bool = False
