"""Eingaben der Sicherungs-Verwaltung im Portal (Einbinden, Zeitplan, Verzeichnis, Bestätigen)."""
import base64
import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services import offsite_register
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


# ── Ziele der Kopie außer Haus ───────────────────────────────────────────────
# Dieselben Prüfungen wie scripts/offsite-einrichten.sh (dort *_gueltig) — was hier
# durchgeht, nimmt das Skript an. Werte landen als INI-Werte in rclone.conf bzw. als
# KEY=value in ziel.env: keine Zeilenumbrüche, nichts außerhalb der Muster.

_DRUCKBAR = r"^[!-~]{1,512}$"            # ohne Leerzeichen (S3-Schlüssel)
_DRUCKBAR_LEER = r"^[ -~]{1,512}$"       # mit Leerzeichen (Passwörter)
_ANMELDENAME = r"^[ -~]{1,256}$"
_CRYPT = r"^[!-~]{16,256}$"
# Steuerzeichen und was ziel.env/der Updater nicht nimmt (_ziel_name_gueltig).
_NAME_VERBOTEN = re.compile(r"[\x00-\x1f\x7f-\x9f\"'\\$`]")
_PEM_RAHMEN = re.compile(r"^-----(BEGIN|END) [A-Z ]*PRIVATE KEY-----$")
_BASE64_ZEILE = re.compile(r"^[A-Za-z0-9+/=]+$")
SFTP_SCHLUESSEL_MAX_B64 = 16384


def name_pruefen(v: str | None) -> str | None:
    if v is None:
        return v
    if _NAME_VERBOTEN.search(v):
        raise ValueError("Der Name darf keine Steuerzeichen, Anführungszeichen, \\, $ oder ` enthalten.")
    if not v.strip():
        raise ValueError("Der Name darf nicht leer sein.")
    return v


def _rand_ohne_leer(daten: Any, felder: tuple[str, ...]) -> Any:
    """Leerraum am Rand der genannten Felder entfernen, wie das Formular (``feldWert`` in
    ``$lib/admin/sicherung.ts``): Rechner, Benutzer, Pfad ja, Geheimes und Schlüssel nie."""
    if isinstance(daten, dict):
        return {k: (w.strip() if k in felder and isinstance(w, str) else w) for k, w in daten.items()}
    return daten


class S3Zugang(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _rand(cls, daten: Any) -> Any:
        return _rand_ohne_leer(daten, ("endpoint", "bucket", "region", "access_key"))

    endpoint: str | None = Field(default=None, pattern=r"^(https?://)?[A-Za-z0-9.-]+(:[0-9]{1,5})?/?$",
                                 max_length=300)
    bucket: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9](/[A-Za-z0-9._-]+)*$", max_length=512)
    region: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{0,64}$")
    access_key: str = Field(pattern=_DRUCKBAR, repr=False)
    secret_key: str = Field(pattern=_DRUCKBAR, repr=False)


class WebdavZugang(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _rand(cls, daten: Any) -> Any:
        return _rand_ohne_leer(daten, ("url", "benutzer"))

    url: str = Field(pattern=r"^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~%/-]*)?$", max_length=1024)
    vendor: Literal["nextcloud", "owncloud", "other"]
    benutzer: str = Field(pattern=_ANMELDENAME)
    passwort: str = Field(pattern=_DRUCKBAR_LEER, repr=False)


class SftpZugang(BaseModel):
    """Genau eins: Passwort oder privater Schlüssel (PEM, unverschlüsselt)."""
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _rand(cls, daten: Any) -> Any:
        return _rand_ohne_leer(daten, ("host", "benutzer", "pfad"))

    host: str = Field(pattern=r"^[A-Za-z0-9.][A-Za-z0-9.-]{0,252}$")
    port: int = Field(default=22, ge=1, le=65535)
    benutzer: str = Field(pattern=_ANMELDENAME)
    passwort: str | None = Field(default=None, pattern=_DRUCKBAR_LEER, repr=False)
    schluessel: str | None = Field(default=None, max_length=SFTP_SCHLUESSEL_MAX_B64, repr=False)
    pfad: str = Field(default="convoyplan", pattern=r"^/?[A-Za-z0-9._/-]{1,256}$")

    @field_validator("pfad")
    @classmethod
    def _pfad(cls, v: str) -> str:
        q = v.rstrip("/").lstrip("/")
        if ".." in v or not q or "//" in f"/{q}/" or "/./" in f"/{q}/":
            raise ValueError("Ungültiger Pfad.")
        return v

    @field_validator("schluessel")
    @classmethod
    def _pem(cls, v: str | None) -> str | None:
        if v is None:
            return v
        zeilen = [z.rstrip() for z in v.replace("\r\n", "\n").strip().split("\n")]
        if (len(zeilen) < 3 or not _PEM_RAHMEN.match(zeilen[0]) or not _PEM_RAHMEN.match(zeilen[-1])
                or not zeilen[0].startswith("-----BEGIN") or not zeilen[-1].startswith("-----END")
                or not all(_BASE64_ZEILE.match(z) for z in zeilen[1:-1])):
            raise ValueError("Der Schlüssel muss ein unverschlüsselter privater Schlüssel im PEM-Format sein.")
        pem = "\n".join(zeilen) + "\n"
        if len(base64.b64encode(pem.encode("ascii"))) > SFTP_SCHLUESSEL_MAX_B64:
            raise ValueError("Der Schlüssel ist zu lang.")
        return pem

    @model_validator(mode="after")
    def _genau_eins(self):
        if (self.passwort is None) == (self.schluessel is None):
            raise ValueError("Entweder Passwort oder Schlüssel angeben.")
        return self


class OnedriveZugang(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paket: str = Field(min_length=1, max_length=16384, repr=False)


class RcloneTypZugang(BaseModel):
    """Zugang eines Ziels der Art ``rclone_typ``: rclone-Optionen der Vorlage und der Ordner.

    Geprüft wird hier nur die Form; welche Optionen und Werte gelten, entscheidet
    ``offsite_register.rc_felder_pruefen`` gegen die Vorlage (in der Route)."""
    model_config = ConfigDict(extra="forbid")
    felder: dict[str, Annotated[str, Field(max_length=offsite_register.MAX_WERT)]] = Field(
        default_factory=dict, max_length=32, repr=False)
    basis: str | None = Field(default=None, max_length=offsite_register.MAX_WERT, repr=False)

    @field_validator("basis", mode="before")
    @classmethod
    def _basis_rand(cls, v: Any) -> Any:
        return v.strip() if isinstance(v, str) else v


ZUGANG_ARTEN = ("s3", "webdav", "sftp", "onedrive", "rclone_typ")
_VORLAGE = r"^[a-z0-9_]{1,32}$"


class _ZielZugang(BaseModel):
    s3: S3Zugang | None = None
    webdav: WebdavZugang | None = None
    sftp: SftpZugang | None = None
    onedrive: OnedriveZugang | None = None
    rclone_typ: RcloneTypZugang | None = None

    def zugang_art(self) -> str | None:
        arten = [a for a in ZUGANG_ARTEN if getattr(self, a) is not None]
        if len(arten) > 1:
            raise ValueError("Nur ein Zugang je Ziel.")
        return arten[0] if arten else None


class ZielAnlegen(_ZielZugang):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=60)
    art: Literal["s3", "webdav", "sftp", "onedrive", "rclone_typ"]
    # Eintrag des Registers; fehlt sie, gilt die gleichnamige Vorlage der Art (bei rclone_typ Pflicht).
    vorlage: str | None = Field(default=None, pattern=_VORLAGE)
    loeschen: Literal["anbieter", "server"]
    aufbewahrung_tage: int = Field(default=30, ge=1, le=3650)
    crypt_passwort: str = Field(pattern=_CRYPT, repr=False)
    crypt_salt: str = Field(pattern=_CRYPT, repr=False)

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        return name_pruefen(v)

    @model_validator(mode="after")
    def _passend(self):
        if self.zugang_art() != self.art:
            raise ValueError("Der Zugang muss zur Art des Ziels passen.")
        if self.loeschen == "anbieter" and self.art != "s3":
            raise ValueError("Löschen durch den Anbieter gibt es nur bei S3.")
        if self.art == "rclone_typ" and self.vorlage is None:
            raise ValueError("Für diese Art ist eine Vorlage nötig.")
        v = offsite_register.vorlage(self.vorlage or self.art)
        if v is None or v.weg != self.art:
            raise ValueError("Die Vorlage passt nicht zur Art des Ziels.")
        return self

    def register_vorlage(self) -> offsite_register.Vorlage:
        """Die Vorlage des Ziels (geprüft im Validator)."""
        v = offsite_register.vorlage(self.vorlage or self.art)
        if v is None:  # vom Validator ausgeschlossen
            raise ValueError("vorlage")
        return v


class ZielAendern(_ZielZugang):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=60)
    # Nur mit einem Zugang; bei rclone_typ muss sie die bisherige sein (die Art wechselt nicht).
    vorlage: str | None = Field(default=None, pattern=_VORLAGE)
    loeschen: Literal["anbieter", "server"] | None = None
    aufbewahrung_tage: int | None = Field(default=None, ge=1, le=3650)

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        return name_pruefen(v)

    @model_validator(mode="after")
    def _etwas(self):
        art = self.zugang_art()
        if art is None and self.name is None and self.loeschen is None and self.aufbewahrung_tage is None:
            raise ValueError("Nichts zu ändern.")
        if self.vorlage is not None:
            v = offsite_register.vorlage(self.vorlage)
            if art is None or v is None or v.weg != art:
                raise ValueError("Die Vorlage passt nicht zum Zugang.")
        return self
