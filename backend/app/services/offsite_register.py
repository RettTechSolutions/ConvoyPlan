"""Register der Ziele für die Kopie außer Haus: eine Tabelle, aus der Formular, Prüfung,
Auftrag und Mail entstehen. Rein — ohne Netz, Datenbank und Dateien.

Zwei Wege in derselben Tabelle (Spec ``docs/superpowers/specs/2026-12-09-offsite-ziel-register-design.md``):

* **Voreinstellungen der bestehenden Arten** (``weg`` = ``s3``/``webdav``/``sftp``/``onedrive``):
  Felder sind die des heutigen Schemas (``schemas/sicherung.py``), nur mit Vorgaben und
  Hilfetexten je Anbieter. Sie laufen über die alten Aufträge, auch mit altem Updater.
* **``rclone_typ``**: ein anderes rclone-Backend. Felder sind rclone-Optionen; was erlaubt
  ist, entscheidet die **Positivliste im Skript** (Block ``RC-REGISTER`` in
  ``scripts/offsite-einrichten.sh``), denn das Skript schreibt die ``rclone.conf``.
  ``tests/test_offsite_register.py`` vergleicht beide: gleiche Optionen, gleiches
  Verschleiern, gleiche Pflicht, gleiches Backend. Feste Optionen (``hard_delete``,
  ``scope``) stehen nur im Skript.

Schlüssel nie umbenennen: sie stehen als ``OFFSITE_VORLAGE`` (und ``OFFSITE_RC_TYP``) in
``ziel.env``. Keine Option der ``SPERRLISTE`` darf je hier oder im Skript stehen — sie
führten einen Befehl aus oder läsen eine Datei auf dem Host.
"""
from __future__ import annotations

import base64
import json
import re
from dataclasses import asdict, dataclass
from typing import Literal

from app.services import offsite_token

FeldTyp = Literal["text", "passwort", "zahl", "schalter", "auswahl", "textfeld", "token", "pem"]
Gruppe = Literal["objekt", "laufwerk", "eigen", "protokoll"]
Weg = Literal["s3", "webdav", "sftp", "onedrive", "rclone_typ"]

SPERRLISTE: frozenset[str] = frozenset({
    "ssh", "password_command", "bearer_token_command", "key_file", "pubkey_file",
    "known_hosts_file", "service_account_file", "ca_cert", "client_cert", "client_key",
    "server_command", "path_override", "md5sum_command", "sha1sum_command", "env_auth",
    "kerberos_ccache", "auth_url", "token_url", "config_file", "use_insecure_cipher",
})

MAX_WERT = 16384
GRUND_UPDATER = "Der Updater ist zu alt für neue Ziele — bitte zuerst die Instanz aktualisieren."
GRUND_SKRIPTE = "Kommt mit dem nächsten Update — „Skripte aktualisieren“ in der Karte."
WIKI_RCLONE = "https://rclone.org/downloads/"


@dataclass(frozen=True, kw_only=True)
class Feld:
    schluessel: str
    label: str
    typ: FeldTyp
    pflicht: bool
    geheim: bool = False
    verschleiern: bool = False
    muster: str
    vorgabe: str = ""
    hilfe: str = ""
    optionen: tuple[str, ...] = ()
    beispiel: str
    # Ermittelt das Backend selbst (OneDrive per Token: Laufwerk aus Graph); nicht im Formular.
    automatisch: bool = False


@dataclass(frozen=True, kw_only=True)
class Vorlage:
    schluessel: str
    name: str
    gruppe: Gruppe
    beliebt: bool = False
    weg: Weg
    rc_backend: str | None = None
    felder: tuple[Feld, ...] = ()
    basis: Feld | None = None
    rechner_feld: str | None = None
    rechner_fest: str | None = None
    befehl: str | None = None
    beschreibung: str
    hilfe: str = ""


# ── Muster ───────────────────────────────────────────────────────────────────
# rclone_typ: dieselben wie im Skript (_RC_MUSTER bzw. die Spalte muster). Bei den alten
# Arten die des Pydantic-Schemas.
_BASIS = r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$"
_BOOL = r"^(true|false)$"
_JSON = r"^\{[ -~]*\}$"
_HOST = r"^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$"
_PORT = r"^[1-9][0-9]{0,4}$"
_DRUCKBAR = r"^[ -~]{1,512}$"
_DRUCKBAR_OHNE_LEER = r"^[!-~]{1,512}$"
_ANMELDENAME = r"^[ -~]{1,256}$"
_URL_HTTPS = r"^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?/[!-~]*$"
_CLIENT = r"^[A-Za-z0-9._-]{1,255}$"
_PEM = r"^-----BEGIN [A-Z ]*PRIVATE KEY-----\r?\n[\s\S]*-----END [A-Z ]*PRIVATE KEY-----\s*$"

_TOKEN_BEISPIEL = ('{"access_token":"ya29.a0Af","token_type":"Bearer","refresh_token":"1//0g",'
                   '"expiry":"2026-12-10T12:00:00Z"}')
_PEM_BEISPIEL = "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXk=\n-----END OPENSSH PRIVATE KEY-----\n"


# ── Bausteine der alten Arten ────────────────────────────────────────────────

def _s3(schluessel: str, name: str, *, gruppe: Gruppe = "objekt", beliebt: bool = False,
        endpoint: str = "", endpoint_hilfe: str = "", endpoint_pflicht: bool = True,
        region: str = "", region_hilfe: str = "", beschreibung: str, hilfe: str = "") -> Vorlage:
    return Vorlage(
        schluessel=schluessel, name=name, gruppe=gruppe, beliebt=beliebt, weg="s3",
        felder=(
            Feld(schluessel="endpoint", label="Endpunkt", typ="text", pflicht=endpoint_pflicht,
                 muster=r"^(https?://)?[A-Za-z0-9.-]+(:[0-9]{1,5})?/?$", vorgabe=endpoint,
                 hilfe=endpoint_hilfe, beispiel=endpoint or "s3.example.org"),
            Feld(schluessel="bucket", label="Bucket", typ="text", pflicht=True,
                 muster=r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9](/[A-Za-z0-9._-]+)*$",
                 hilfe="Name des Buckets, optional mit Unterordner: bucket/convoyplan",
                 beispiel="convoyplan-sicherung/cp"),
            Feld(schluessel="region", label="Region", typ="text", pflicht=False,
                 muster=r"^[A-Za-z0-9-]{0,64}$", vorgabe=region, hilfe=region_hilfe,
                 beispiel=region or "eu-central-1"),
            Feld(schluessel="access_key", label="Zugangsschlüssel (Access Key)", typ="text", pflicht=True,
                 geheim=True, muster=_DRUCKBAR_OHNE_LEER, beispiel="AKIAEXAMPLE"),
            Feld(schluessel="secret_key", label="Geheimer Schlüssel (Secret Key)", typ="passwort",
                 pflicht=True, geheim=True, muster=_DRUCKBAR_OHNE_LEER, beispiel="geheim/Schluessel+1"),
        ),
        rechner_feld="endpoint", beschreibung=beschreibung, hilfe=hilfe,
    )


def _webdav(schluessel: str, name: str, *, gruppe: Gruppe, beliebt: bool = False,
            vendor: tuple[str, ...], url_hilfe: str, beschreibung: str, hilfe: str = "") -> Vorlage:
    return Vorlage(
        schluessel=schluessel, name=name, gruppe=gruppe, beliebt=beliebt, weg="webdav",
        felder=(
            Feld(schluessel="url", label="WebDAV-Adresse", typ="text", pflicht=True,
                 muster=r"^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~%/-]*)?$",
                 hilfe=url_hilfe, beispiel="https://cloud.example.org/remote.php/dav/files/sicherung"),
            Feld(schluessel="vendor", label="Server", typ="auswahl", pflicht=True,
                 muster=r"^(nextcloud|owncloud|other)$", vorgabe=vendor[0] if len(vendor) == 1 else "other",
                 optionen=vendor, beispiel=vendor[0]),
            Feld(schluessel="benutzer", label="Benutzer", typ="text", pflicht=True, muster=_ANMELDENAME,
                 beispiel="sicherung"),
            Feld(schluessel="passwort", label="Passwort", typ="passwort", pflicht=True, geheim=True,
                 muster=_DRUCKBAR, hilfe="Am besten ein App-Passwort, nicht das Passwort des Kontos.",
                 beispiel="App Passwort 1"),
        ),
        rechner_feld="url", beschreibung=beschreibung, hilfe=hilfe,
    )


def _sftp(schluessel: str, name: str, *, beliebt: bool = False, port: str, host_hilfe: str,
          beschreibung: str, hilfe: str = "") -> Vorlage:
    return Vorlage(
        schluessel=schluessel, name=name, gruppe="protokoll", beliebt=beliebt, weg="sftp",
        felder=(
            Feld(schluessel="host", label="Rechner", typ="text", pflicht=True,
                 muster=r"^[A-Za-z0-9.][A-Za-z0-9.-]{0,252}$", hilfe=host_hilfe,
                 beispiel="backup.example.org"),
            Feld(schluessel="port", label="Port", typ="zahl", pflicht=True, muster=_PORT, vorgabe=port,
                 beispiel=port),
            Feld(schluessel="benutzer", label="Benutzer", typ="text", pflicht=True, muster=_ANMELDENAME,
                 beispiel="sicherung"),
            Feld(schluessel="passwort", label="Passwort", typ="passwort", pflicht=False, geheim=True,
                 muster=_DRUCKBAR, hilfe="Passwort oder privater Schlüssel — genau eines.",
                 beispiel="Passwort 1"),
            Feld(schluessel="schluessel", label="Privater Schlüssel (PEM, unverschlüsselt)", typ="pem",
                 pflicht=False, geheim=True, muster=_PEM, beispiel=_PEM_BEISPIEL),
            Feld(schluessel="pfad", label="Ordner am Ziel", typ="text", pflicht=True,
                 muster=r"^/?[A-Za-z0-9._/-]{1,256}$", vorgabe="convoyplan", beispiel="convoyplan"),
        ),
        rechner_feld="host", beschreibung=beschreibung, hilfe=hilfe,
    )


# ── Bausteine von rclone_typ ─────────────────────────────────────────────────

def _basis(label: str = "Ordner am Ziel", *, vorgabe: str = "convoyplan", hilfe: str = "",
           beispiel: str = "convoyplan") -> Feld:
    return Feld(schluessel="basis", label=label, typ="text", pflicht=True, muster=_BASIS, vorgabe=vorgabe,
                hilfe=hilfe or "Ordner, in den die Sicherungen kommen (ohne . und ..).", beispiel=beispiel)


def _bucket_basis(wort: str) -> Feld:
    return _basis(f"{wort} und Ordner", vorgabe="",
                  hilfe=f"{wort}, optional mit Unterordner: {wort.lower()}/convoyplan.",
                  beispiel="eimer/convoyplan")


def _token(befehl: str) -> Feld:
    return Feld(schluessel="token", label="Ausgabe von rclone authorize", typ="token", pflicht=True,
                geheim=True, muster=_JSON,
                hilfe=f"Auf einem Rechner mit Browser {befehl} ausführen und die ganze Ausgabe einfügen.",
                beispiel=_TOKEN_BEISPIEL)


# Felder, die nur gemeinsam oder gar nicht angegeben werden (auch beim Ändern).
PAARE: tuple[tuple[str, ...], ...] = (("client_id", "client_secret"),)


def _eigene_app() -> tuple[Feld, Feld]:
    hilfe = ("Optional: eigene OAuth-App, wenn die gemeinsame App von rclone gedrosselt wird. "
             "Dann den Befehl mit Client-ID und Secret ausführen.")
    return (
        Feld(schluessel="client_id", label="Eigene Client-ID", typ="text", pflicht=False, muster=_CLIENT,
             hilfe=hilfe, beispiel="1234-abc.apps.googleusercontent.com"),
        Feld(schluessel="client_secret", label="Eigenes Client-Secret", typ="passwort", pflicht=False,
             geheim=True, muster=_CLIENT, beispiel="GOCSPX-abc_1"),
    )


def _anmeldung(host_hilfe: str, port: str) -> tuple[Feld, ...]:
    return (
        Feld(schluessel="host", label="Rechner", typ="text", pflicht=True, muster=_HOST, hilfe=host_hilfe,
             beispiel="nas.example.org"),
        Feld(schluessel="port", label="Port", typ="zahl", pflicht=False, muster=_PORT, vorgabe=port,
             beispiel=port),
        Feld(schluessel="user", label="Benutzer", typ="text", pflicht=True, muster=_DRUCKBAR,
             beispiel="sicherung"),
        Feld(schluessel="pass", label="Passwort", typ="passwort", pflicht=True, geheim=True, verschleiern=True,
             muster=_DRUCKBAR, beispiel="Passwort 1"),
    )


_LISTE: tuple[Vorlage, ...] = (
    # ── Objektspeicher ───────────────────────────────────────────────────────
    _s3("s3", "Amazon S3", beliebt=True, endpoint_pflicht=False,
        endpoint_hilfe="Leer lassen für Amazon S3; sonst der Endpunkt eines S3-kompatiblen Dienstes.",
        region="eu-central-1", region_hilfe="Region des Buckets, z. B. eu-central-1 (Frankfurt).",
        beschreibung="Amazon S3 oder ein anderer S3-kompatibler Speicher, auch mit Object Lock."),
    _s3("cloudflare_r2", "Cloudflare R2", beliebt=True,
        endpoint_hilfe="https://<Konto-ID>.r2.cloudflarestorage.com — steht im Cloudflare-Dashboard unter R2.",
        region="auto", beschreibung="Objektspeicher von Cloudflare ohne Gebühren für den Abruf."),
    _s3("backblaze_b2_s3", "Backblaze B2 (S3)", beliebt=True,
        endpoint_hilfe="s3.<Region>.backblazeb2.com, z. B. s3.eu-central-003.backblazeb2.com — steht am Bucket.",
        region_hilfe="Der Teil nach „s3.“ im Endpunkt, z. B. eu-central-003.",
        beschreibung="Backblaze B2 über die S3-Schnittstelle, auch mit Object Lock."),
    _s3("wasabi", "Wasabi", beliebt=True, endpoint="s3.eu-central-1.wasabisys.com",
        endpoint_hilfe="Endpunkt der Region des Buckets, z. B. s3.eu-central-1.wasabisys.com (Amsterdam).",
        region="eu-central-1", beschreibung="S3-kompatibler Speicher ohne Gebühren für den Abruf."),
    _s3("digitalocean_spaces", "DigitalOcean Spaces",
        endpoint_hilfe="<Region>.digitaloceanspaces.com, z. B. fra1.digitaloceanspaces.com.",
        region_hilfe="Die Region des Space, z. B. fra1.",
        beschreibung="Objektspeicher von DigitalOcean."),
    _s3("idrive_e2", "IDrive e2",
        endpoint_hilfe="Endpunkt Ihrer Region, steht in der IDrive-e2-Konsole unter „Regions“.",
        beschreibung="S3-kompatibler Speicher von IDrive."),
    _s3("scaleway", "Scaleway Object Storage", endpoint="s3.fr-par.scw.cloud",
        endpoint_hilfe="s3.<Region>.scw.cloud, z. B. s3.fr-par.scw.cloud (Paris) oder s3.nl-ams.scw.cloud.",
        region="fr-par", beschreibung="Objektspeicher von Scaleway in der EU."),
    _s3("storj", "Storj", endpoint="gateway.storjshare.io",
        endpoint_hilfe="Das S3-Gateway von Storj; Zugangsdaten unter „S3 Credentials“ erzeugen.",
        beschreibung="Verteilter Objektspeicher über das S3-Gateway von Storj."),
    _s3("minio", "MinIO", gruppe="eigen",
        endpoint_hilfe="Adresse Ihres MinIO-Servers mit Port, z. B. https://minio.example.org:9000.",
        beschreibung="Eigener S3-kompatibler Server, auch mit Object Lock."),
    _s3("hetzner_os", "Hetzner Object Storage", beliebt=True, endpoint="fsn1.your-objectstorage.com",
        endpoint_hilfe="<Standort>.your-objectstorage.com: fsn1 (Falkenstein), nbg1 (Nürnberg) oder hel1 (Helsinki).",
        region="fsn1", beschreibung="Objektspeicher von Hetzner in Deutschland und Finnland."),
    _s3("ionos_s3", "IONOS S3 Object Storage", endpoint="s3.eu-central-1.ionoscloud.com",
        endpoint_hilfe="Endpunkt Ihrer Region, z. B. s3.eu-central-1.ionoscloud.com (Frankfurt).",
        region="de", beschreibung="Objektspeicher von IONOS in Deutschland."),
    Vorlage(schluessel="b2", name="Backblaze B2", gruppe="objekt", weg="rclone_typ", rc_backend="b2",
            felder=(
                Feld(schluessel="account", label="Key-ID (keyID)", typ="text", pflicht=True,
                     muster=r"^[A-Za-z0-9]{1,128}$", beispiel="0012ab34cd"),
                Feld(schluessel="key", label="Application Key", typ="passwort", pflicht=True, geheim=True,
                     muster=r"^[A-Za-z0-9+/=._-]{1,255}$", beispiel="K001abc/def+gh="),
            ),
            basis=_bucket_basis("Bucket"), rechner_fest="Backblaze B2",
            beschreibung="Backblaze B2 über die eigene Schnittstelle (ohne S3).",
            hilfe="Alte Dateiversionen werden ausgeblendet statt gelöscht; die Lebenszyklus-Regel "
                  "des Buckets räumt sie auf."),
    Vorlage(schluessel="gcs", name="Google Cloud Storage", gruppe="objekt", weg="rclone_typ", rc_backend="gcs",
            felder=(
                Feld(schluessel="service_account_credentials", label="Schlüssel des Dienstkontos (JSON)",
                     typ="textfeld", pflicht=True, geheim=True, muster=_JSON,
                     hilfe="Den Inhalt der JSON-Schlüsseldatei des Dienstkontos einfügen.",
                     beispiel='{"type":"service_account","project_id":"p-1"}'),
                Feld(schluessel="bucket_policy_only", label="Einheitlicher Zugriff auf Bucket-Ebene",
                     typ="schalter", pflicht=False, muster=_BOOL, vorgabe="true",
                     hilfe="Einschalten, wenn der Bucket „Uniform bucket-level access“ nutzt (Standard).",
                     beispiel="true"),
            ),
            basis=_bucket_basis("Bucket"), rechner_fest="Google Cloud Storage",
            beschreibung="Objektspeicher von Google Cloud mit einem Dienstkonto."),
    Vorlage(schluessel="azureblob_key", name="Azure Blob Storage (Schlüssel)", gruppe="objekt",
            weg="rclone_typ", rc_backend="azureblob",
            felder=(
                Feld(schluessel="account", label="Speicherkonto", typ="text", pflicht=True,
                     muster=r"^[a-z0-9]{3,24}$", beispiel="convoyplansich"),
                Feld(schluessel="key", label="Zugriffsschlüssel", typ="passwort", pflicht=True, geheim=True,
                     muster=r"^[A-Za-z0-9+/=]{1,255}$", beispiel="AbC+dEf/1=="),
            ),
            basis=_bucket_basis("Container"), rechner_fest="Azure Blob Storage",
            beschreibung="Azure Blob Storage mit Speicherkonto und Zugriffsschlüssel."),
    Vorlage(schluessel="azureblob_sas", name="Azure Blob Storage (SAS)", gruppe="objekt",
            weg="rclone_typ", rc_backend="azureblob",
            felder=(
                Feld(schluessel="sas_url", label="SAS-URL", typ="passwort", pflicht=True, geheim=True,
                     muster=_URL_HTTPS,
                     hilfe="Freigabe-URL (SAS) des Containers mit Rechten zum Lesen, Schreiben, Auflisten "
                           "und Löschen.",
                     beispiel="https://konto.blob.core.windows.net/container?sv=2022-11-02&sig=a%2Bb%3D"),
            ),
            basis=_bucket_basis("Container"), rechner_feld="sas_url",
            beschreibung="Azure Blob Storage mit einer zeitlich begrenzten Freigabe-URL (SAS)."),
    # ── Cloud-Laufwerke ──────────────────────────────────────────────────────
    Vorlage(schluessel="gdrive", name="Google Drive", gruppe="laufwerk", beliebt=True, weg="rclone_typ",
            rc_backend="drive", felder=(_token('rclone authorize "drive"'), *_eigene_app()),
            basis=_basis(), rechner_fest="Google Drive", befehl='rclone authorize "drive"',
            beschreibung="Google Drive per Token aus rclone authorize — ohne eigene Google-App.",
            hilfe="Die gemeinsame App von rclone wird bei Google stark gedrosselt; für große Sicherungen "
                  "eine eigene Client-ID eintragen."),
    Vorlage(schluessel="dropbox", name="Dropbox", gruppe="laufwerk", beliebt=True, weg="rclone_typ",
            rc_backend="dropbox", felder=(_token('rclone authorize "dropbox"'), *_eigene_app()),
            basis=_basis(), rechner_fest="Dropbox", befehl='rclone authorize "dropbox"',
            beschreibung="Dropbox per Token aus rclone authorize."),
    Vorlage(schluessel="onedrive", name="Microsoft OneDrive (Anmeldung)", gruppe="laufwerk", beliebt=True,
            weg="onedrive", rechner_fest="Microsoft OneDrive",
            beschreibung="OneDrive per Anmeldung mit Gerätecode im Browser."),
    Vorlage(schluessel="onedrive_token", name="Microsoft OneDrive / SharePoint (Token)", gruppe="laufwerk",
            beliebt=True, weg="rclone_typ", rc_backend="onedrive",
            felder=(
                _token('rclone authorize "onedrive"'),
                Feld(schluessel="drive_id", label="Laufwerk (ID)", typ="text", pflicht=True,
                     muster=r"^[A-Za-z0-9!._-]{1,128}$", automatisch=True,
                     hilfe="Wird aus dem Token ermittelt.", beispiel="b!AbC-12_x"),
                Feld(schluessel="drive_type", label="Art des Laufwerks", typ="auswahl", pflicht=True,
                     muster=r"^(personal|business|documentLibrary)$",
                     optionen=("personal", "business", "documentLibrary"), automatisch=True,
                     hilfe="Wird aus dem Token ermittelt.", beispiel="business"),
            ),
            basis=_basis(), rechner_fest="Microsoft OneDrive", befehl='rclone authorize "onedrive"',
            beschreibung="OneDrive oder SharePoint per Token aus rclone authorize — ohne eigene Microsoft-App.",
            hilfe="Firmen-Tenants können die App von rclone sperren; dann hilft die Freigabe durch die IT."),
    Vorlage(schluessel="box", name="Box", gruppe="laufwerk", weg="rclone_typ", rc_backend="box",
            felder=(_token('rclone authorize "box"'),), basis=_basis(), rechner_fest="Box",
            befehl='rclone authorize "box"', beschreibung="Box per Token aus rclone authorize."),
    Vorlage(schluessel="pcloud", name="pCloud", gruppe="laufwerk", weg="rclone_typ", rc_backend="pcloud",
            felder=(
                _token('rclone authorize "pcloud"'),
                Feld(schluessel="hostname", label="Region", typ="auswahl", pflicht=True,
                     muster=r"^(api|eapi)\.pcloud\.com$", vorgabe="eapi.pcloud.com",
                     optionen=("eapi.pcloud.com", "api.pcloud.com"),
                     hilfe="eapi.pcloud.com für Konten in der EU, api.pcloud.com für Konten in den USA.",
                     beispiel="eapi.pcloud.com"),
            ),
            basis=_basis(), rechner_fest="pCloud", befehl='rclone authorize "pcloud"',
            beschreibung="pCloud per Token aus rclone authorize, Region EU oder US."),
    Vorlage(schluessel="mega", name="MEGA", gruppe="laufwerk", weg="rclone_typ", rc_backend="mega",
            felder=(
                Feld(schluessel="user", label="E-Mail-Adresse", typ="text", pflicht=True, muster=_DRUCKBAR,
                     beispiel="sicherung@example.org"),
                Feld(schluessel="pass", label="Passwort", typ="passwort", pflicht=True, geheim=True,
                     verschleiern=True, muster=_DRUCKBAR, beispiel="Passwort 1"),
            ),
            basis=_basis(), rechner_fest="MEGA",
            beschreibung="MEGA mit E-Mail-Adresse und Passwort.",
            hilfe="Ein Konto mit Zwei-Faktor-Anmeldung geht nicht; dafür ein eigenes Konto anlegen."),
    # ── Eigener Server & NAS ─────────────────────────────────────────────────
    _webdav("nextcloud", "Nextcloud", gruppe="eigen", beliebt=True, vendor=("nextcloud",),
            url_hilfe="https://<Server>/remote.php/dav/files/<Benutzer> — steht in Nextcloud unter "
                      "Dateien → Einstellungen → WebDAV.",
            beschreibung="Eigene oder gemietete Nextcloud über WebDAV."),
    _webdav("owncloud", "ownCloud", gruppe="eigen", vendor=("owncloud",),
            url_hilfe="https://<Server>/remote.php/dav/files/<Benutzer>",
            beschreibung="ownCloud über WebDAV."),
    Vorlage(schluessel="smb", name="SMB / NAS (Synology, QNAP, TrueNAS)", gruppe="eigen", beliebt=True,
            weg="rclone_typ", rc_backend="smb",
            felder=(
                *_anmeldung("Name oder Adresse des NAS, z. B. nas.example.org.", "445"),
                Feld(schluessel="domain", label="Domäne", typ="text", pflicht=False,
                     muster=r"^[A-Za-z0-9._-]{1,64}$", vorgabe="WORKGROUP", beispiel="WORKGROUP"),
            ),
            basis=_basis("Freigabe und Ordner", vorgabe="",
                         hilfe="Name der Freigabe, optional mit Unterordner: sicherung/convoyplan.",
                         beispiel="sicherung/convoyplan"),
            rechner_feld="host", beschreibung="Freigabe eines NAS oder Windows-Servers über SMB."),
    # ── Server-Protokolle ────────────────────────────────────────────────────
    _webdav("webdav", "WebDAV", gruppe="protokoll", vendor=("nextcloud", "owncloud", "other"),
            url_hilfe="https-Adresse des WebDAV-Ordners.", beschreibung="Ein beliebiger WebDAV-Server."),
    _sftp("hetzner_storagebox", "Hetzner Storage Box", beliebt=True, port="23",
          host_hilfe="<Benutzer>.your-storagebox.de — steht in der Hetzner Console an der Storage Box.",
          beschreibung="Storage Box von Hetzner über SFTP (Port 23).",
          hilfe="SSH-Zugang muss an der Storage Box eingeschaltet sein."),
    _sftp("sftp", "SFTP", beliebt=True, port="22", host_hilfe="Name oder Adresse des Servers.",
          beschreibung="Ein beliebiger Server mit SFTP (SSH)."),
    Vorlage(schluessel="ftp", name="FTP / FTPS", gruppe="protokoll", weg="rclone_typ", rc_backend="ftp",
            felder=(
                *_anmeldung("Name oder Adresse des Servers.", "21"),
                Feld(schluessel="tls", label="FTPS implizit (Port 990)", typ="schalter", pflicht=False,
                     muster=_BOOL, vorgabe="false", beispiel="false"),
                Feld(schluessel="explicit_tls", label="FTPS explizit (STARTTLS)", typ="schalter", pflicht=False,
                     muster=_BOOL, vorgabe="true",
                     hilfe="Ohne TLS gehen Passwort und Daten unverschlüsselt durchs Netz; die Sicherung "
                           "selbst bleibt verschlüsselt.", beispiel="true"),
            ),
            basis=_basis(), rechner_feld="host", beschreibung="Ein FTP-Server, am besten mit TLS (FTPS)."),
)

VORLAGEN: dict[str, Vorlage] = {v.schluessel: v for v in _LISTE}


def vorlage(schluessel: str) -> Vorlage | None:
    return VORLAGEN.get(schluessel)


def _feld_api(f: Feld) -> dict:
    d = asdict(f)
    d.pop("muster")
    d.pop("beispiel")
    d.pop("automatisch")
    d["optionen"] = list(f.optionen)
    return d


def fuer_api(typen: list[str] | None, auftraege: list[str], onedrive_verfuegbar: bool) -> list[dict]:
    """Register fürs Portal, ohne Prüfmuster und Beispiele, mit ``angeboten`` und ``grund``.

    ``typen``: die Typen, die das Skript auf dem Host kennt (Spiegel ``offsite.typen``);
    ``None`` = unbekannt (alter Updater oder altes Skript) — dann nur die alten Wege.
    OneDrive per Gerätecode erscheint nur mit Client-ID. Felder mit ``automatisch`` (das
    Laufwerk bei OneDrive per Token) ermittelt das Backend; sie stehen nicht im Formular."""
    bekannt = set(typen or ())
    liste = []
    for v in VORLAGEN.values():
        if v.weg == "onedrive" and not onedrive_verfuegbar:
            continue
        grund = None
        if "ziel_anlegen" not in auftraege:
            grund = GRUND_UPDATER
        elif v.weg == "rclone_typ" and v.schluessel not in bekannt:
            grund = GRUND_SKRIPTE
        liste.append({
            "schluessel": v.schluessel, "name": v.name, "gruppe": v.gruppe, "beliebt": v.beliebt,
            "weg": v.weg, "felder": [_feld_api(f) for f in v.felder if not f.automatisch],
            "basis": _feld_api(v.basis) if v.basis else None, "befehl": v.befehl,
            "beschreibung": v.beschreibung, "hilfe": v.hilfe,
            "angeboten": grund is None, "grund": grund,
        })
    return liste


# ── Prüfen und kodieren (rclone_typ) ─────────────────────────────────────────

_NAME = re.compile(r"[a-z0-9_]{1,64}")
_STEUER = re.compile(r"[\x00-\x1f\x7f]")


def _wert_passt(f: Feld, wert: str) -> bool:
    return len(wert) <= MAX_WERT and not _STEUER.search(wert) and re.fullmatch(f.muster, wert) is not None


def _basis_gueltig(muster: str, basis: str) -> bool:
    if len(basis) > MAX_WERT or _STEUER.search(basis) or re.fullmatch(muster, basis) is None:
        return False
    return not any(teil in (".", "..") for teil in basis.split("/"))


def _dienstkonto(objekt: dict, kompakt: str) -> bool:
    """Nur ein Google-Dienstkonto. Ein ``external_account`` mit ``credential_source``
    (``executable.command``, ``file``) führte einen Befehl aus oder läse eine Datei auf dem
    Host, sobald rclone solche Zugänge annimmt; heute nimmt die gepinnte Fassung nur
    Dienstkonten. Das Skript prüft dasselbe."""
    return objekt.get("type") == "service_account" and "credential_source" not in kompakt


# Feldtypen, deren Wert unverändert bleibt (Leerzeichen am Rand gehören dazu).
_ROH = frozenset({"passwort", "pem", "token", "textfeld"})


def rc_felder_pruefen(v: Vorlage, felder: dict[str, str], basis: str | None, *, aendern: bool) -> dict[str, str]:
    """Felder eines ``rclone_typ``-Ziels prüfen und bereinigen (JSON kompakt, Token aus der
    Ausgabe von ``rclone authorize``). Leere Werte gelten als nicht angegeben. Beim Ändern
    dürfen Pflichtfelder und ``basis`` fehlen (das Skript nimmt dann die bisherigen).

    ``ValueError`` nennt nur den Feldnamen (``basis`` für den Ordner), nie einen Wert."""
    if v.weg != "rclone_typ" or v.basis is None:
        raise ValueError("vorlage")
    erlaubt = {f.schluessel: f for f in v.felder}
    werte: dict[str, str] = {}
    extra: dict[str, str] = {}
    for name, wert in felder.items():
        f = erlaubt.get(name)
        if f is None:
            raise ValueError(name if isinstance(name, str) and _NAME.fullmatch(name) else "feld")
        if not isinstance(wert, str):
            raise ValueError(name)
        # Leerraum am Rand wie im Formular (``feldWert``): nie bei Geheimem und Schlüsseln.
        if f.typ not in _ROH:
            wert = wert.strip()
        if wert == "":
            continue
        if f.typ == "token":
            try:
                auszug = offsite_token.lesen(wert)
            except ValueError:
                raise ValueError(name) from None
            wert = auszug.token
            extra.update(auszug.extra)
        elif f.typ == "textfeld":
            try:
                objekt = json.loads(wert)
            except (ValueError, RecursionError):
                raise ValueError(name) from None
            if not isinstance(objekt, dict):
                raise ValueError(name)
            wert = json.dumps(objekt, separators=(",", ":"))
            if name == "service_account_credentials" and not _dienstkonto(objekt, wert):
                raise ValueError(name)
        if not _wert_passt(f, wert):
            raise ValueError(name)
        werte[name] = wert
    # Angaben aus der neuen Form von rclone authorize (z. B. drive_id), wenn nicht angegeben.
    for name, wert in extra.items():
        f = erlaubt.get(name)
        if f is not None and name not in werte and _wert_passt(f, wert):
            werte[name] = wert
    if not aendern:
        for f in v.felder:
            if f.pflicht and f.schluessel not in werte:
                raise ValueError(f.schluessel)
    # Eigene OAuth-App nur ganz: mit nur einer Hälfte bestünde die Probe (das Token aus der
    # gemeinsamen App gilt noch), und die erste Erneuerung scheiterte nach der Wartezeit.
    for paar in PAARE:
        if all(name in erlaubt for name in paar):
            fehlt = [name for name in paar if name not in werte]
            if 0 < len(fehlt) < len(paar):
                raise ValueError(fehlt[0])
    if basis == "":
        basis = None
    if (basis is not None or not aendern) and (basis is None or not _basis_gueltig(v.basis.muster, basis)):
        raise ValueError("basis")
    return werte


def rc_optionen_kodieren(werte: dict[str, str]) -> str:
    """Optionen für den Auftrag: base64 der Zeilen ``option=<base64(wert)>``, sortiert."""
    zeilen = [f"{name}={base64.b64encode(wert.encode('utf-8')).decode('ascii')}"
              for name, wert in sorted(werte.items())]
    if not zeilen:
        return ""
    return base64.b64encode("\n".join(zeilen).encode("ascii")).decode("ascii")
