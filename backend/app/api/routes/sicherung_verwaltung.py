"""Sicherung verwalten: Einbinden, Zeitplan und Verzeichnis als Aufträge an den Updater.

Das Backend schreibt nur eine Auftragsdatei (``services/sicherung_auftrag``); ausgeführt wird
auf dem Host vom Updater, das Ergebnis liest ``GET /auftraege/{id}``. Nur Superadmin.

Was Daten aus dem Haus bringt oder den Sicherungsort wechselt, verlangt zusätzlich eine
frische Bestätigung (``POST /bestaetigen``, ``require_bestaetigung``; Regeln in
``services/sicherung_bestaetigung``).
"""
import asyncio
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any

import pyotp
from fastapi import APIRouter, Depends, HTTPException, Request, status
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
from app.schemas.sicherung import BestaetigenAnfrage, EinbindenAnfrage, VerzeichnisAnfrage, ZeitplanAnfrage
from app.services import audit, region_switch, sicherung_auftrag, sicherung_bestaetigung, sicherung_pfad
from app.services import passkey as pk
from app.services import sicherung as sicherung_svc
from app.services.crypto import decrypt_secret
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


async def require_bestaetigung(request: Request, current: User = Depends(require_superadmin)) -> User:
    """Superadmin **und** eine Bestätigung aus dieser Sitzung, höchstens ``GUELTIG_S`` alt."""
    token = request.headers.get(sicherung_bestaetigung.HEADER)
    sitzung = _sitzung(request)
    if not token or not sitzung or not sicherung_bestaetigung.pruefen(token, current, sitzung):
        raise HTTPException(status.HTTP_403_FORBIDDEN, _BESTAETIGUNG_NOETIG)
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

    Keine Wartezeit — nichts verlässt den Host —, aber erneut anmelden. Der Updater prüft
    Pfad und Zustand noch einmal, bevor er etwas anfasst."""
    st = await _status()
    if st["zustand"] in ("nicht_eingebunden", "updater_alt"):
        raise HTTPException(409, st["grund"] or "Die Sicherung ist nicht verfügbar.")
    installation = (st.get("einbinden") or {}).get("installation")
    if not isinstance(installation, str) or not installation:
        raise HTTPException(409, "Der Updater meldet kein Installationsverzeichnis — bitte den "
                                 "Installer erneut ausführen.")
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


@router.get("/auftraege/{auftrag_id}")
async def auftrag_ergebnis(auftrag_id: str, _: User = Depends(require_superadmin)):
    try:
        return await asyncio.to_thread(sicherung_auftrag.ergebnis, auftrag_id, time.time())
    except KeyError as exc:
        raise HTTPException(404, "Auftrag nicht gefunden.") from exc
