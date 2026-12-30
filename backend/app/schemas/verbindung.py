"""Antwort von ``GET /api/convoys/{id}/verbindung``."""
import uuid
from datetime import datetime

from pydantic import BaseModel


class VerbindungsEreignisAntwort(BaseModel):
    zeit: datetime
    art: str
    grund: str | None
    dauer_s: int | None
    # Durchgezählt je Fahrzeug; None bei einem Client ohne Kennung.
    geraet: int | None
    app: str | None


class VerbindungFahrzeug(BaseModel):
    vehicle_id: uuid.UUID
    name: str
    # Neueste zuerst.
    ereignisse: list[VerbindungsEreignisAntwort]


class VerbindungAntwort(BaseModel):
    aufbewahrung_tage: int
    fahrzeuge: list[VerbindungFahrzeug]
