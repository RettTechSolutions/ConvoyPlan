"""Eingaben der Sicherungs-Verwaltung im Portal (Einbinden, Zeitplan, Verzeichnis, Bestätigen)."""
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.password import MAX_PASSWORD_LENGTH


class EinbindenAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Leer = der Updater nimmt das ermittelte Ziel.
    ziel: str | None = Field(default=None, max_length=512)


class ZeitplanAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    uhrzeit: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    aufbewahrung_tage: int = Field(ge=1, le=365)


class VerzeichnisAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ziel: str = Field(max_length=512)
    # Vorhandene Sicherungen ins neue Verzeichnis mitnehmen.
    mitnehmen: bool = True


class BestaetigenAnfrage(BaseModel):
    """Genau eins: Passwort (mit ``code``, wenn MFA eingerichtet ist) oder Passkey."""
    model_config = ConfigDict(extra="forbid")
    passwort: str | None = Field(default=None, max_length=MAX_PASSWORD_LENGTH)
    code: str | None = Field(default=None, max_length=16)
    challenge_id: str | None = Field(default=None, max_length=64)
    credential: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _genau_ein_weg(self):
        passkey = self.challenge_id is not None or self.credential is not None
        if (self.passwort is None) == (not passkey):
            raise ValueError("Entweder Passwort oder Passkey angeben.")
        if passkey and (self.challenge_id is None or self.credential is None or self.code is not None):
            raise ValueError("Passkey braucht challenge_id und credential, ohne Code.")
        return self
