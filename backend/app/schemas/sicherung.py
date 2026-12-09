"""Eingaben der Sicherungs-Verwaltung im Portal (Einbinden, Zeitplan)."""
from pydantic import BaseModel, ConfigDict, Field


class EinbindenAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Leer = der Updater nimmt das ermittelte Ziel.
    ziel: str | None = Field(default=None, max_length=512)


class ZeitplanAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    uhrzeit: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    aufbewahrung_tage: int = Field(ge=1, le=365)
