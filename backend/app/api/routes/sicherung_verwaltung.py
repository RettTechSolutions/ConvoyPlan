"""Sicherung verwalten: Einbinden, Zeitplan und Verzeichnis als Aufträge an den Updater.

Das Backend schreibt nur eine Auftragsdatei (``services/sicherung_auftrag``); ausgeführt wird
auf dem Host vom Updater, das Ergebnis liest ``GET /auftraege/{id}``. Nur Superadmin.

Was Daten aus dem Haus bringt oder den Sicherungsort wechselt, verlangt zusätzlich eine
frische Bestätigung (``POST /bestaetigen``, ``require_bestaetigung``; Regeln in
``services/sicherung_bestaetigung``).
"""
import asyncio
import base64
import logging
import os
import secrets
import time
from datetime import datetime, timezone
from typing import Any

import pyotp
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn import generate_authentication_options, verify_authentication_response
from webauthn.helpers import options_to_json_dict
from webauthn.helpers.structs import PublicKeyCredentialDescriptor, UserVerificationRequirement

from app.api.deps import credential_from_request, get_db, require_superadmin
from app.api.routes import admin as admin_routes
from app.api.routes.auth import _checkpw
from app.api.routes.passkeys import _raw_id
from app.models.passkey import Passkey
from app.models.user import User
from app.schemas.sicherung import (
    BestaetigenAnfrage,
    EinbindenAnfrage,
    OnedriveZugang,
    VerzeichnisAnfrage,
    ZeitplanAnfrage,
    ZielAendern,
    ZielAnlegen,
    name_pruefen,
)
from app.services import (
    audit,
    offsite_ziele,
    onedrive,
    region_switch,
    sicherung_auftrag,
    sicherung_bestaetigung,
    sicherung_mail,
    sicherung_pfad,
)
from app.services import passkey as pk
from app.services import sicherung as sicherung_svc
from app.services.crypto import UngueltigesPaket, decrypt_secret
from app.services.rate_limit import rate_limit, register_failure

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/sicherung", tags=["admin"])


def _status_lesen() -> dict:
    return sicherung_svc.status(admin_routes._sicherung_spiegel(), datetime.now(timezone.utc))


async def _status() -> dict:
    return await asyncio.to_thread(_status_lesen)


def stack_beschaeftigt_grund(st: dict) -> str | None:
    """Grund, warum der Updater einen Stack-Auftrag (Einbinden, Verzeichnis) jetzt nicht ausführt.

    Er lässt ihn liegen, solange eine Sicherung oder ein Upload läuft, ein Regionswechsel
    läuft oder ein Update angefordert ist — und nach ``VERFALL_S`` verfiele der Auftrag still.
    Deshalb lehnt das Backend vorher ab. ``st`` ist ``sicherung.status(...)``.
    """
    if st.get("laeuft"):
        return "Eine Sicherung läuft gerade. Bitte nach ihrem Ende erneut versuchen."
    if (st.get("offsite") or {}).get("laeuft"):
        return "Ein Upload außer Haus läuft gerade. Bitte nach seinem Ende erneut versuchen."
    if region_switch.is_busy():
        return "Ein Regionswechsel läuft oder ist angefordert. Bitte danach erneut versuchen."
    if os.path.exists(admin_routes.TRIGGER_FILE):
        return "Ein Update ist angefordert. Bitte danach erneut versuchen."
    return None


_ZEITPLAN_BEIM_TIMER = {
    "grund": "zeitplan_beim_timer",
    "meldung": "Der Zeitplan liegt noch beim systemd-Timer des Hosts, der weiter ins bisherige Verzeichnis "
               "sichern würde. Erst den Zeitplan im Portal übernehmen (Uhrzeit setzen), dann das "
               "Verzeichnis ändern.",
}
_SKRIPT_VERALTET = {
    "grund": "skript_veraltet",
    "meldung": "scripts/backup.sh auf dem Server ist zu alt, um den Zeitplan an den Updater zu geben — "
               "den Installer erneut ausführen (Befehl in der Karte).",
}


def zeitplan_beim_updater(st: dict) -> bool:
    """Führt der Updater den Zeitplan? Nur dann folgt auch der systemd-Timer ``SICHERUNG_ZIEL``."""
    return ((st.get("zeitplan") or {}).get("art")) == "updater"


def updater_kann(st: dict, art: str) -> None:
    """409, wenn der Updater diese Auftragsart nicht ausführt — vor Mail und Ablage.

    Ein älterer Updater nennt ``auftraege`` nicht; ein Auftrag läge dann bis zum Verfall, und
    eine Pflichtmail kündigte etwas an, das nie geschieht."""
    if art not in (st.get("auftraege") or []):
        raise HTTPException(409, {
            "grund": "updater_zu_alt",
            "meldung": "Der Updater ist zu alt für diese Aktion — bitte zuerst das nächste Update einspielen.",
        })


async def _ablegen(art: str, felder: dict[str, str]) -> str:
    await asyncio.to_thread(sicherung_auftrag.aufraeumen, time.time())
    try:
        return await asyncio.to_thread(sicherung_auftrag.schreiben, art, felder)
    except sicherung_auftrag.AblageFehler as exc:
        logger.error("Cannot write sicherung auftrag: %s", exc)
        raise HTTPException(
            503,
            "Der Auftrag konnte nicht abgelegt werden: Das Update-Volume ist nicht "
            "beschreibbar. Der Updater repariert die Rechte automatisch beim "
            "nächsten Lauf — bitte in wenigen Minuten erneut versuchen.",
        ) from exc


# ── Erneut anmelden ──────────────────────────────────────────────────────────

_RATE = "sicherung-bestaetigen"
_BESTAETIGUNG_NOETIG = {"grund": "bestaetigung_noetig", "meldung": "Bitte erneut anmelden."}
_UNGUELTIG = {"grund": "ungueltig", "meldung": "Die Anmeldedaten stimmen nicht."}


def _sitzung(request: Request) -> str | None:
    credential = credential_from_request(request)
    return sicherung_bestaetigung.sitzung_kennung(credential) if credential else None


def bestaetigung_verlangen(request: Request, current: User) -> None:
    """403, wenn die Anfrage keine gültige Bestätigung aus dieser Sitzung trägt."""
    token = request.headers.get(sicherung_bestaetigung.HEADER)
    sitzung = _sitzung(request)
    if not token or not sitzung or not sicherung_bestaetigung.pruefen(token, current, sitzung):
        raise HTTPException(status.HTTP_403_FORBIDDEN, _BESTAETIGUNG_NOETIG)


async def require_bestaetigung(request: Request, current: User = Depends(require_superadmin)) -> User:
    """Superadmin **und** eine Bestätigung aus dieser Sitzung, höchstens ``GUELTIG_S`` alt."""
    bestaetigung_verlangen(request, current)
    return current


def _anfrage_lesen(roh: Any) -> BestaetigenAnfrage:
    # Von Hand statt als Parameter: FastAPIs 422 schickt die Eingabe zurück — samt Passwort.
    try:
        return BestaetigenAnfrage.model_validate(roh)
    except ValidationError:
        raise HTTPException(422, "Entweder das Passwort (mit Code) oder einen Passkey angeben.") from None


async def _passkey_pruefen(daten: BestaetigenAnfrage, user: User, db: AsyncSession) -> None:
    challenge = pk.einloesen(daten.challenge_id or "", pk.BESTAETIGUNG, str(user.id))
    if challenge is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            {"grund": "abgelaufen", "meldung": "Abgelaufen — bitte erneut versuchen."})
    raw_id = _raw_id(daten.credential or {})
    eintrag = None
    if raw_id:
        # Nur ein Passkey **dieses** Benutzers bestätigt.
        eintrag = (await db.execute(
            select(Passkey).where(Passkey.credential_id == raw_id, Passkey.user_id == user.id)
        )).scalar_one_or_none()
    if eintrag is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, _UNGUELTIG)
    try:
        geprueft = verify_authentication_response(
            credential=daten.credential,
            expected_challenge=challenge,
            expected_rp_id=pk.rp_id(),
            expected_origin=pk.origin(),
            credential_public_key=eintrag.public_key,
            credential_current_sign_count=eintrag.sign_count,
            require_user_verification=True,
        )
    except Exception as exc:
        logger.info("Passkey-Bestätigung abgelehnt: %s", exc)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, _UNGUELTIG) from None
    if not pk.zaehler_ok(eintrag.sign_count, geprueft.new_sign_count):
        logger.warning("Passkey %s: Signaturzähler rückläufig — möglicher Klon", eintrag.id)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, _UNGUELTIG)
    eintrag.sign_count = geprueft.new_sign_count
    eintrag.backed_up = geprueft.credential_backed_up
    eintrag.last_used_at = datetime.now(timezone.utc)
    await db.commit()


def _passwort_pruefen(daten: BestaetigenAnfrage, user: User) -> None:
    # Passwort und Code geben dieselbe Absage: welches falsch war, sagt die Antwort nicht.
    passwort_ok = _checkpw(daten.passwort or "", user)
    code_ok = True
    if user.mfa_enabled and user.mfa_secret:
        try:
            code_ok = pyotp.TOTP(decrypt_secret(user.mfa_secret)).verify(daten.code or "", valid_window=1)
        except Exception:  # unlesbares Geheimnis (anderer Schlüssel): kein Code passt
            code_ok = False
    if not (passwort_ok and code_ok):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, _UNGUELTIG)


@router.post("/bestaetigen/passkey",
             dependencies=[Depends(rate_limit(_RATE, max_attempts=10, window_seconds=300))])
async def bestaetigen_passkey_optionen(
    current: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    """Optionen für ``navigator.credentials.get`` — nur die Passkeys dieses Kontos."""
    eigene = (await db.execute(select(Passkey).where(Passkey.user_id == current.id))).scalars().all()
    if not eigene:
        raise HTTPException(409, {"grund": "kein_passkey", "meldung": "Für dieses Konto ist kein Passkey eingerichtet."})
    kennung, challenge = pk.ausstellen(pk.BESTAETIGUNG, str(current.id))
    optionen = generate_authentication_options(
        rp_id=pk.rp_id(),
        challenge=challenge,
        timeout=pk.TIMEOUT_MS,
        allow_credentials=[PublicKeyCredentialDescriptor(id=p.credential_id) for p in eigene],
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return {"challenge_id": kennung, "options": options_to_json_dict(optionen)}


@router.post(
    "/bestaetigen",
    dependencies=[Depends(rate_limit(_RATE, max_attempts=10, window_seconds=300))],
    openapi_extra={"requestBody": {"required": True, "content": {
        "application/json": {"schema": BestaetigenAnfrage.model_json_schema()}}}},
)
async def bestaetigen(
    request: Request,
    current: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    """Erneut anmelden: Passwort (bei MFA mit Code) oder Passkey → Bestätigung für ``GUELTIG_S``."""
    try:
        roh = await request.json()
    except ValueError:
        raise HTTPException(422, "Kein gültiger JSON-Körper.") from None
    daten = _anfrage_lesen(roh)
    sitzung = _sitzung(request)
    if sitzung is None:  # require_superadmin hätte schon abgelehnt
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")

    if daten.passwort is not None and current.mfa_enabled and current.mfa_secret and not daten.code:
        # Kein Fehlversuch: erst mit dem Code wird geprüft — so verrät diese Antwort nichts
        # darüber, ob das Passwort stimmte.
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            {"grund": "code_noetig", "meldung": "Bitte den Code aus der Authenticator-App eingeben."})
    try:
        if daten.passwort is not None:
            _passwort_pruefen(daten, current)
        else:
            await _passkey_pruefen(daten, current, db)
    except HTTPException:
        register_failure(request, _RATE)
        await audit.record(
            db, audit.LOGIN_FAILURE, request=request, actor_id=current.id,
            actor_email=current.email, detail={"zweck": "sicherung"},
        )
        raise

    token, bis = sicherung_bestaetigung.ausstellen(current, sitzung, datetime.now(timezone.utc))
    return {"bestaetigung": token, "gueltig_bis": bis.isoformat()}


# ── Aufträge ─────────────────────────────────────────────────────────────────


@router.post("/einbinden", status_code=202)
async def einbinden(
    daten: EinbindenAnfrage,
    request: Request,
    current: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    st = await _status()
    if st["zustand"] != "nicht_eingebunden":
        raise HTTPException(409, st["grund"] if st["zustand"] == "updater_alt" and st["grund"]
                            else "Die Sicherung ist bereits eingebunden.")
    info = st.get("einbinden") or {}
    if not info.get("moeglich"):
        raise HTTPException(409, info.get("grund") or "Einbinden ist hier nicht möglich.")
    grund = await asyncio.to_thread(stack_beschaeftigt_grund, st)
    if grund:
        raise HTTPException(409, grund)
    felder: dict[str, str] = {}
    if daten.ziel:
        fehler = sicherung_pfad.pruefen(daten.ziel, info.get("installation"))
        if fehler:
            raise HTTPException(422, fehler)
        felder["ziel"] = daten.ziel
    auftrag = await _ablegen("einbinden", felder)
    # audit.record fängt eigene Fehler und wirft nie; protokolliert wird nur, was abgelegt ist.
    await audit.record(
        db, audit.SICHERUNG_EINGEBUNDEN, request=request, actor_id=current.id,
        actor_email=current.email, target_type="backup", detail={"ziel": daten.ziel},
    )
    return {"auftrag": auftrag}


@router.put("/zeitplan", status_code=202)
async def zeitplan(
    daten: ZeitplanAnfrage,
    request: Request,
    current: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    st = await _status()
    if st["zustand"] in ("nicht_eingebunden", "updater_alt"):
        raise HTTPException(409, st["grund"] or "Die Sicherung ist nicht verfügbar.")
    zp = st.get("zeitplan")
    if isinstance(zp, dict) and zp.get("art") != "updater" and not zp.get("uebernehmbar"):
        raise HTTPException(409, _SKRIPT_VERALTET)
    auftrag = await _ablegen("zeitplan", {"uhrzeit": daten.uhrzeit,
                                          "aufbewahrung_tage": str(daten.aufbewahrung_tage)})
    await audit.record(
        db, audit.SICHERUNG_ZEITPLAN, request=request, actor_id=current.id,
        actor_email=current.email, target_type="backup",
        detail={"uhrzeit": daten.uhrzeit, "aufbewahrung_tage": daten.aufbewahrung_tage},
    )
    return {"auftrag": auftrag}


@router.put("/verzeichnis", status_code=202)
async def verzeichnis(
    daten: VerzeichnisAnfrage,
    request: Request,
    current: User = Depends(require_bestaetigung),
    db: AsyncSession = Depends(get_db),
):
    """Lokales Sicherungsverzeichnis wechseln, auf Wunsch samt vorhandener Sicherungen.

    Keine Wartezeit — nichts verlässt den Host —, aber erneut anmelden. Nur mit dem Zeitplan
    beim Updater (409 ``zeitplan_beim_timer``). Der Updater prüft Pfad und Zustand noch
    einmal, bevor er etwas anfasst."""
    st = await _status()
    if st["zustand"] in ("nicht_eingebunden", "updater_alt"):
        raise HTTPException(409, st["grund"] or "Die Sicherung ist nicht verfügbar.")
    installation = (st.get("einbinden") or {}).get("installation")
    if not isinstance(installation, str) or not installation:
        raise HTTPException(409, "Der Updater meldet kein Installationsverzeichnis — bitte den "
                                 "Installer erneut ausführen.")
    if not zeitplan_beim_updater(st):
        # Sonst sicherte der systemd-Timer weiter in das BACKUP_DIR seiner Unit: zwei Verzeichnisse.
        raise HTTPException(409, _ZEITPLAN_BEIM_TIMER)
    grund = await asyncio.to_thread(stack_beschaeftigt_grund, st)
    if grund:
        raise HTTPException(409, grund)
    fehler = sicherung_pfad.pruefen(daten.ziel, installation)
    if fehler:
        raise HTTPException(422, fehler)
    auftrag = await _ablegen("verzeichnis", {"ziel": daten.ziel,
                                             "mitnehmen": "1" if daten.mitnehmen else "0"})
    await audit.record(
        db, audit.SICHERUNG_VERZEICHNIS, request=request, actor_id=current.id,
        actor_email=current.email, target_type="backup",
        detail={"ziel": daten.ziel, "mitnehmen": daten.mitnehmen},
    )
    return {"auftrag": auftrag}


# ── Ziele der Kopie außer Haus ───────────────────────────────────────────────
# Zugangsdaten gehen genau einmal hindurch: Anfrage → Auftragsdatei. Nie in Datenbank,
# Log, Audit, Antwort oder Mail. Der Körper wird deshalb von Hand gelesen — FastAPIs 422
# schickte die Eingabe samt Secret zurück.

_KEIN_MAILVERSAND = {
    "grund": "kein_mailversand",
    "meldung": "Die Mail an alle Superadmins konnte nicht versendet werden. Ohne E-Mail-Versand lassen "
               "sich keine Ziele anlegen oder Zugänge ändern — E-Mail-Einstellungen prüfen oder "
               "scripts/offsite-einrichten.sh auf dem Server verwenden.",
}


async def _koerper(request: Request, modell):
    try:
        roh = await request.json()
    except ValueError:
        raise HTTPException(422, {"grund": "eingabe", "meldung": "Kein gültiger JSON-Körper."}) from None
    try:
        return modell.model_validate(roh)
    except ValidationError as exc:
        # Nur Ort und Text, nie die Eingabe.
        fehler = [{"feld": ".".join(str(x) for x in e["loc"]), "meldung": e["msg"]}
                  for e in exc.errors(include_url=False, include_context=False, include_input=False)]
        raise HTTPException(422, {"grund": "eingabe", "meldung": "Die Angaben zum Ziel sind ungültig.",
                                  "fehler": fehler}) from None


def _verfuegbar(st: dict) -> None:
    if st["zustand"] in ("nicht_eingebunden", "updater_alt"):
        raise HTTPException(409, {"grund": "nicht_verfuegbar",
                                  "meldung": st.get("grund") or "Die Sicherung ist nicht verfügbar."})


def _ziele(st: dict) -> list[dict]:
    return [z for z in ((st.get("offsite") or {}).get("ziele") or []) if isinstance(z, dict)]


def _ziel(st: dict, ziel_id: str) -> dict:
    if sicherung_svc.ZIEL_ID.fullmatch(ziel_id):
        for z in _ziele(st):
            if z.get("id") == ziel_id:
                return z
    raise HTTPException(404, "Ziel nicht gefunden.")


_ONEDRIVE_PAKET_UNGUELTIG = {
    "grund": "onedrive_paket",
    "meldung": "Die OneDrive-Anmeldung ist abgelaufen oder gehört nicht zu dieser Sitzung — bitte neu anmelden.",
}


def _onedrive_angeboten() -> None:
    if not onedrive.ONEDRIVE_CLIENT_ID:
        raise HTTPException(404, "OneDrive wird auf dieser Instanz nicht angeboten.")


def _zugang_felder(daten: ZielAnlegen | ZielAendern, user_id: str) -> tuple[str | None, dict[str, str]]:
    """Art und Auftragsfelder des Zugangs (Namen wie in ``sicherung.sh``, ``_ZIEL_FELDER_ZUGANG``)."""
    art = daten.zugang_art()
    f: dict[str, str] = {}
    if daten.onedrive is not None:
        _onedrive_angeboten()
        try:
            f = onedrive.zugang_aus_paket(daten.onedrive.paket, user_id)
        except UngueltigesPaket:
            raise HTTPException(422, _ONEDRIVE_PAKET_UNGUELTIG) from None
    elif daten.s3 is not None:
        z = daten.s3
        f = {"s3_endpoint": z.endpoint or "", "s3_bucket": z.bucket, "s3_region": z.region or "",
             "s3_access_key": z.access_key, "s3_secret_key": z.secret_key}
    elif daten.webdav is not None:
        z = daten.webdav
        f = {"webdav_url": z.url, "webdav_vendor": z.vendor, "webdav_user": z.benutzer,
             "webdav_pass": z.passwort}
    elif daten.sftp is not None:
        z = daten.sftp
        f = {"sftp_host": z.host, "sftp_port": str(z.port), "sftp_user": z.benutzer, "sftp_pfad": z.pfad,
             "sftp_pass": z.passwort or "",
             "sftp_key_b64": base64.b64encode(z.schluessel.encode("ascii")).decode("ascii") if z.schluessel else ""}
    # Leer heißt beim Updater „nicht gesetzt“; gar nicht erst mitschicken.
    return art, {k: v for k, v in f.items() if v}


def _zugang_host(daten: ZielAnlegen | ZielAendern, art: str | None) -> str | None:
    if art is None:
        return None
    zugang = getattr(daten, art)
    return offsite_ziele.ziel_host(art, zugang.model_dump() if zugang is not None else None)


def _envtext(wert: object) -> str | None:
    """``wert``, wenn ziel.env und Updater ihn nehmen (1–80 Zeichen, ohne Anführungszeichen …)."""
    if not isinstance(wert, str) or not wert or len(wert) > 80:
        return None
    try:
        return name_pruefen(wert)
    except ValueError:
        return None


async def _pflichtmail(db: AsyncSession, betreff: str, inhalt: str) -> None:
    try:
        await sicherung_mail.an_alle(db, betreff, inhalt, pflicht=True)
    except sicherung_mail.KeinMailversand:
        raise HTTPException(409, _KEIN_MAILVERSAND) from None


async def _mitteilung(db: AsyncSession, mail: tuple[str, str]) -> None:
    try:
        await sicherung_mail.an_alle(db, mail[0], mail[1], pflicht=False)
    except Exception:  # noqa: BLE001 - Mitteilung, keine Bedingung
        logger.warning("Sicherungsmail nicht versendet", exc_info=True)


async def _ziel_audit(db: AsyncSession, aktion: str, request: Request, current: User,
                      ziel_id: str, art: str | None, name: str | None) -> None:
    await audit.record(
        db, aktion, request=request, actor_id=current.id, actor_email=current.email,
        target_type="offsite_ziel", target_id=ziel_id,
        detail={"ziel_id": ziel_id, "art": art, "name": name},
    )


@router.post("/offsite/geheimnis")
async def offsite_geheimnis(response: Response, _: User = Depends(require_superadmin)):
    """Passwort und Salt für die Verschlüsselung eines neuen Ziels — nirgends gespeichert."""
    response.headers["Cache-Control"] = "no-store"
    return {"crypt_passwort": secrets.token_urlsafe(24), "crypt_salt": secrets.token_urlsafe(24)}


_PAKET_SCHEMA = {"requestBody": {"required": True, "content": {
    "application/json": {"schema": OnedriveZugang.model_json_schema()}}}}


@router.post("/offsite/onedrive/start")
async def onedrive_start(response: Response, current: User = Depends(require_superadmin)):
    """Gerätecode für OneDrive. ``device_code`` geht nur verschlüsselt im Paket hinaus."""
    _onedrive_angeboten()
    response.headers["Cache-Control"] = "no-store"
    try:
        return await onedrive.starten(str(current.id))
    except onedrive.OnedriveFehler as exc:
        raise HTTPException(502, {"grund": "onedrive", "meldung": str(exc)}) from None


@router.post("/offsite/onedrive/pruefen", openapi_extra=_PAKET_SCHEMA)
async def onedrive_pruefen(request: Request, response: Response, current: User = Depends(require_superadmin)):
    """Nachfragen, ob der Code bestätigt ist. Fertig: Token und Laufwerk im Paket, nie im Klartext."""
    _onedrive_angeboten()
    daten: OnedriveZugang = await _koerper(request, OnedriveZugang)
    response.headers["Cache-Control"] = "no-store"
    try:
        return await onedrive.pruefen(daten.paket, str(current.id))
    except UngueltigesPaket:
        raise HTTPException(422, _ONEDRIVE_PAKET_UNGUELTIG) from None


@router.post(
    "/offsite/ziele", status_code=202,
    openapi_extra={"requestBody": {"required": True, "content": {
        "application/json": {"schema": ZielAnlegen.model_json_schema()}}}},
)
async def ziel_anlegen(
    request: Request,
    current: User = Depends(require_bestaetigung),
    db: AsyncSession = Depends(get_db),
):
    """Neues Ziel: Probe beim Updater sofort, aktiv erst nach 24 h; vorher Mail an alle Superadmins."""
    daten: ZielAnlegen = await _koerper(request, ZielAnlegen)
    st = await _status()
    _verfuegbar(st)
    updater_kann(st, "ziel_anlegen")
    art, zugang = _zugang_felder(daten, str(current.id))
    vorhanden = {z.get("id") for z in _ziele(st)}
    ziel_id = offsite_ziele.ziel_id_neu()
    while ziel_id in vorhanden:
        ziel_id = offsite_ziele.ziel_id_neu()
    aktiv_ab = offsite_ziele.aktiv_ab_iso(datetime.now(timezone.utc))
    betreff, inhalt = offsite_ziele.mail_beantragt(
        current.email, daten.art, daten.name, _zugang_host(daten, art), aktiv_ab)
    await _pflichtmail(db, betreff, inhalt)

    felder = {"ziel_id": ziel_id, "name": daten.name, "ziel_art": daten.art, "loeschen": daten.loeschen,
              "aufbewahrung_tage": str(daten.aufbewahrung_tage), "aktiv_ab": aktiv_ab,
              "crypt_passwort": daten.crypt_passwort, "crypt_salt": daten.crypt_salt, **zugang}
    von = _envtext(current.email)
    if von:
        felder["von"] = von
    auftrag = await _ablegen("ziel_anlegen", felder)
    await _ziel_audit(db, audit.OFFSITE_ZIEL_BEANTRAGT, request, current, ziel_id, daten.art, daten.name)
    return {"auftrag": auftrag, "ziel_id": ziel_id, "aktiv_ab": aktiv_ab}


@router.patch(
    "/offsite/ziele/{ziel_id}", status_code=202,
    openapi_extra={"requestBody": {"required": True, "content": {
        "application/json": {"schema": ZielAendern.model_json_schema()}}}},
)
async def ziel_aendern(
    ziel_id: str,
    request: Request,
    current: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    """Name, Löschen, Aufbewahrung oder Zugang ändern.

    Was Daten hinausbringen oder Sicherungen am Ziel löschen kann (``braucht_wartezeit``),
    verlangt die Bestätigung, wartet 24 h und wird vorher allen Superadmins gemailt; der
    Rest gilt sofort."""
    daten: ZielAendern = await _koerper(request, ZielAendern)
    st = await _status()
    _verfuegbar(st)
    updater_kann(st, "ziel_aendern")
    alt = _ziel(st, ziel_id)
    if alt.get("aenderung_ab") is not None:
        raise HTTPException(409, {"grund": "aenderung_wartet",
                                  "meldung": "Für dieses Ziel wartet schon eine Änderung — erst abbrechen."})
    zugang_art, zugang = _zugang_felder(daten, str(current.id))
    art = zugang_art or alt.get("art")
    if (daten.loeschen or alt.get("modus")) == "anbieter" and art != "s3":
        raise HTTPException(422, {"grund": "eingabe", "meldung": "Löschen durch den Anbieter gibt es nur bei S3."})

    wartend = offsite_ziele.braucht_wartezeit(
        alt, {"loeschen": daten.loeschen, "aufbewahrung_tage": daten.aufbewahrung_tage}, zugang_art is not None)
    name = daten.name or alt.get("name") or ziel_id
    aktiv_ab = None
    if wartend:
        bestaetigung_verlangen(request, current)
        aktiv_ab = offsite_ziele.aktiv_ab_iso(datetime.now(timezone.utc))
        betreff, inhalt = offsite_ziele.mail_beantragt(
            current.email, art, name, _zugang_host(daten, zugang_art), aktiv_ab, aenderung=True)
        await _pflichtmail(db, betreff, inhalt)

    # Nur, was in der Anfrage steht: Der Spiegel hinkt bis zu 10 s hinterher, und ein Wert
    # aus ihm setzte eine gerade erst geänderte Einstellung zurück. Fehlt etwas bei einem
    # Zugangswechsel, nimmt der Updater es aus der ziel.env (_auftrag_ziel_aendern).
    felder: dict[str, str] = {"ziel_id": ziel_id}
    if daten.name is not None:
        felder["name"] = daten.name
    if daten.loeschen is not None:
        felder["loeschen"] = daten.loeschen
    if daten.aufbewahrung_tage is not None:
        felder["aufbewahrung_tage"] = str(daten.aufbewahrung_tage)
    if aktiv_ab:
        felder["aktiv_ab"] = aktiv_ab
    if zugang_art:
        felder["ziel_art"] = zugang_art
        felder.update(zugang)
    auftrag = await _ablegen("ziel_aendern", felder)
    await _ziel_audit(db, audit.OFFSITE_ZIEL_BEANTRAGT if wartend else audit.OFFSITE_ZIEL_GEAENDERT,
                      request, current, ziel_id, art, name)
    return {"auftrag": auftrag, "wartend": wartend, "aktiv_ab": aktiv_ab}


async def _ziel_schalten(ziel_id: str, auftrag_art: str, aktion: str, request: Request,
                         current: User, db: AsyncSession, mail=None, *, nur_wartend: bool = False) -> dict:
    st = await _status()
    _verfuegbar(st)
    updater_kann(st, auftrag_art)
    z = _ziel(st, ziel_id)
    if nur_wartend and z.get("zustand") != "wartend" and z.get("aenderung_ab") is None:
        raise HTTPException(409, {"grund": "nichts_wartet", "meldung": "Für dieses Ziel wartet nichts."})
    auftrag = await _ablegen(auftrag_art, {"ziel_id": ziel_id})
    name = z.get("name") or ziel_id
    await _ziel_audit(db, aktion, request, current, ziel_id, z.get("art"), name)
    if mail is not None:
        await _mitteilung(db, mail(current.email, z.get("art"), name))
    return {"auftrag": auftrag}


@router.post("/offsite/ziele/{ziel_id}/pausieren", status_code=202)
async def ziel_pausieren(ziel_id: str, request: Request, current: User = Depends(require_superadmin),
                         db: AsyncSession = Depends(get_db)):
    return await _ziel_schalten(ziel_id, "ziel_pausieren", audit.OFFSITE_ZIEL_PAUSIERT, request, current, db,
                                offsite_ziele.mail_pausiert)


@router.post("/offsite/ziele/{ziel_id}/fortsetzen", status_code=202)
async def ziel_fortsetzen(ziel_id: str, request: Request, current: User = Depends(require_superadmin),
                          db: AsyncSession = Depends(get_db)):
    return await _ziel_schalten(ziel_id, "ziel_fortsetzen", audit.OFFSITE_ZIEL_FORTGESETZT, request, current, db)


@router.post("/offsite/ziele/{ziel_id}/abbrechen", status_code=202)
async def ziel_abbrechen(ziel_id: str, request: Request, current: User = Depends(require_superadmin),
                         db: AsyncSession = Depends(get_db)):
    """Wartendes Ziel oder wartende Änderung verwerfen — ohne erneutes Anmelden, jeder Superadmin."""
    return await _ziel_schalten(ziel_id, "ziel_abbrechen", audit.OFFSITE_ZIEL_ABGEBROCHEN, request, current, db,
                                offsite_ziele.mail_abgebrochen, nur_wartend=True)


@router.delete("/offsite/ziele/{ziel_id}", status_code=202)
async def ziel_entfernen(ziel_id: str, request: Request, current: User = Depends(require_superadmin),
                         db: AsyncSession = Depends(get_db)):
    """Nur die Konfiguration auf dem Server; am Ziel wird nichts gelöscht."""
    return await _ziel_schalten(ziel_id, "ziel_entfernen", audit.OFFSITE_ZIEL_ENTFERNT, request, current, db,
                                offsite_ziele.mail_entfernt)


@router.get("/auftraege/{auftrag_id}")
async def auftrag_ergebnis(auftrag_id: str, _: User = Depends(require_superadmin)):
    try:
        return await asyncio.to_thread(sicherung_auftrag.ergebnis, auftrag_id, time.time())
    except KeyError as exc:
        raise HTTPException(404, "Auftrag nicht gefunden.") from exc
