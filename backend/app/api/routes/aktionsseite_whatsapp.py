"""Org-Admin: WhatsApp-Business-Nummer und Verbindungslinks der Aktionsseiten.

Entwurf: docs/superpowers/specs/2026-12-10-presse-link-und-whatsapp-design.md,
Teil 2 „Einrichtung im Org-Admin“. Wie ``aktionsseite_telegram``: nur Org-Admins,
nur mit freigegebenem Modul, und der Router muss **vor** ``aktionsseite.org_router``
hängen (dessen ``/{tracker_id}`` finge ``/whatsapp`` sonst ab).

Token, App-Secret und Prüftoken kommen nie zurück — das Prüftoken genau einmal,
in der Antwort auf das erste Einrichten. Nummern von Absendern auch nicht,
nur ihre Zahl.
"""
import hashlib
import hmac
import json
import logging
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import OrgCtx, get_org_context, require_modul
from app.api.routes.aktionsseite import _laden, _require_admin
from app.config import settings
from app.database import get_db
from app.models.public_tracker import (
    PublicTrackerCode,
    PublicTrackerConvoy,
    PublicTrackerWaAbsender,
    PublicTrackerWaEingang,
    PublicTrackerWhatsApp,
)
from app.services import audit, org_module
from app.services import whatsapp as wa
from app.services.aktionsseite_telegram import code_erzeugen, code_hash
from app.services.aktionsseite_whatsapp import fehler_ohne_ziffern, nutzlast_packen
from app.services.crypto import decrypt_secret, encrypt_secret
from app.services.whatsapp import WhatsAppFehler

router = APIRouter(
    prefix="/org/aktionsseiten",
    tags=["aktionsseite"],
    dependencies=[Depends(require_modul(org_module.AKTIONSSEITEN))],
)

EINGERICHTET = "org.aktionsseite.whatsapp_eingerichtet"
ENTFERNT = "org.aktionsseite.whatsapp_entfernt"
CODE_ERZEUGT = "org.aktionsseite.whatsapp_code_erzeugt"
GETRENNT = "org.aktionsseite.whatsapp_getrennt"

CODE_GUELTIG = timedelta(hours=24)


class WaStand(BaseModel):
    """Was der Org-Admin sieht — nie Token oder App-Secret."""

    eingerichtet: bool
    # ``WHATSAPP_ENABLED`` aus: Einrichten geht, angenommen wird nichts.
    aktiv: bool = True
    phone_number_id: str | None = None
    anzeige_nummer: str | None = None
    # ok · ungeprueft · ungueltig
    status: str | None = None
    last_error: str | None = None
    checked_at: datetime | None = None
    webhook_url: str | None = None
    # Nur in der Antwort auf das erste Einrichten.
    verify_token: str | None = None


class WaZugang(BaseModel):
    phone_number_id: str = Field(min_length=3, max_length=32, pattern=r"^\d+$")
    waba_id: str = Field(min_length=3, max_length=32, pattern=r"^\d+$")
    token: str = Field(min_length=20, max_length=1000, pattern=r"^[A-Za-z0-9_\-.]+$")
    app_secret: str = Field(min_length=8, max_length=200, pattern=r"^[A-Za-z0-9]+$")


class WaCode(BaseModel):
    code: str
    link: str
    gueltig_bis: datetime


class KonvoiZahl(BaseModel):
    convoy_id: uuid.UUID
    verbunden: int


class WaSeite(BaseModel):
    konvois: list[KonvoiZahl]


def _webhook_url(schluessel: str, request: Request) -> str:
    base = settings.app_base_url.rstrip("/") if settings.app_base_url else ""
    if not base:
        base = f"{request.url.scheme}://{request.url.netloc}"
    return f"{base}/api/whatsapp/webhook/{schluessel}"


def _stand(
    z: PublicTrackerWhatsApp | None, request: Request, anzeige: str | None = None,
    verify_token: str | None = None,
) -> dict:
    if z is None:
        return {"eingerichtet": False, "aktiv": settings.whatsapp_enabled}
    return {
        "eingerichtet": True,
        "aktiv": settings.whatsapp_enabled,
        "phone_number_id": z.phone_number_id,
        "anzeige_nummer": anzeige,
        "status": z.status,
        "last_error": z.last_error,
        "checked_at": z.checked_at,
        "webhook_url": _webhook_url(z.webhook_schluessel, request),
        "verify_token": verify_token,
    }


async def _anzeige_nummer(db: AsyncSession, z: PublicTrackerWhatsApp) -> str | None:
    """Die Nummer, wie Meta sie anzeigt; ``None``, wenn nicht abrufbar. Lehnt Meta
    den Token ab (``TOKEN_ABGELEHNT``), steht das danach in der Karte — wie beim
    Telegram-Bot. Netzfehler, Störung oder Drossel ändern nichts: Sie gehen vorüber,
    ein „ungültig“ hielte bis zum neuen Speichern."""
    try:
        info = await wa.api_fuer(decrypt_secret(z.token_enc), z.phone_number_id).nummer()
    except WhatsAppFehler as e:
        if e.code in wa.TOKEN_ABGELEHNT:
            z.status = "ungueltig"
            z.last_error = fehler_ohne_ziffern(e.beschreibung)
            z.checked_at = datetime.now(timezone.utc)
            await db.commit()
        return None
    nummer = info.get("display_phone_number")
    return nummer if isinstance(nummer, str) and nummer else None


@router.get("/whatsapp", response_model=WaStand)
async def lesen(
    request: Request, ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db)
):
    _, org, role = ctx
    _require_admin(role)
    z = await db.get(PublicTrackerWhatsApp, org.id)
    anzeige = await _anzeige_nummer(db, z) if z is not None and z.status == "ok" else None
    return _stand(z, request, anzeige)


@router.put("/whatsapp", response_model=WaStand)
async def setzen(
    data: WaZugang,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Zugang prüfen (Nummer abfragen) und verschlüsselt ablegen. Ein erneutes
    Speichern tauscht nur den Zugang: Webhook-Adresse und Prüftoken bleiben."""
    user, org, role = ctx
    _require_admin(role)
    z = await db.get(PublicTrackerWhatsApp, org.id)
    jetzt = datetime.now(timezone.utc)
    try:
        info = await wa.api_fuer(data.token, data.phone_number_id).nummer()
    except WhatsAppFehler as e:
        if e.code == 0:
            raise HTTPException(status_code=502, detail="WhatsApp ist gerade nicht erreichbar.") from None
        if z is not None:
            # Die alten Zugangsdaten bleiben; sichtbar wird nur, dass der Versuch scheiterte.
            z.status = "ungueltig"
            z.last_error = e.beschreibung
            z.checked_at = jetzt
            await db.commit()
        raise HTTPException(status_code=422, detail=f"WhatsApp lehnt den Zugang ab: {e.beschreibung}") from None
    anzeige = info.get("display_phone_number")
    anzeige = anzeige if isinstance(anzeige, str) and anzeige else None

    verify_token = None
    if z is None:
        verify_token = secrets.token_urlsafe(32)
        z = PublicTrackerWhatsApp(
            organization_id=org.id,
            webhook_schluessel=secrets.token_urlsafe(32),
            verify_token_hash=hashlib.sha256(verify_token.encode()).hexdigest(),
        )
        db.add(z)
    z.phone_number_id = data.phone_number_id
    z.waba_id = data.waba_id
    z.token_enc = encrypt_secret(data.token)
    z.app_secret_enc = encrypt_secret(data.app_secret)
    z.status = "ok"
    z.last_error = None
    z.checked_at = jetzt
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=409, detail="Diese Nummer gehört schon zu einer anderen Organisation."
        ) from None
    await audit.record(
        db, EINGERICHTET, request=request, actor_id=user.id, actor_email=user.email,
        org_id=org.id, target_type="organization", target_id=str(org.id),
        detail={"phone_number_id": z.phone_number_id, "erstmals": verify_token is not None},
    )
    return _stand(z, request, anzeige, verify_token)


@router.delete("/whatsapp", status_code=204)
async def entfernen(
    request: Request, ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db)
):
    """Es kommt nichts mehr an. Verbundene Absender, Beiträge und Seiten bleiben."""
    user, org, role = ctx
    _require_admin(role)
    z = await db.get(PublicTrackerWhatsApp, org.id)
    if z is not None:
        await db.delete(z)
        await db.commit()
        await audit.record(
            db, ENTFERNT, request=request, actor_id=user.id, actor_email=user.email,
            org_id=org.id, target_type="organization", target_id=str(org.id),
        )
    return Response(status_code=204)


@router.get("/{tracker_id}/whatsapp", response_model=WaSeite)
async def seite_lesen(
    tracker_id: uuid.UUID, ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db)
):
    """Je Konvoi nur die Zahl verbundener Nummern."""
    _, org, role = ctx
    _require_admin(role)
    await _laden(db, org.id, tracker_id)
    zahlen = dict((await db.execute(
        select(PublicTrackerWaAbsender.convoy_id, func.count())
        .where(PublicTrackerWaAbsender.tracker_id == tracker_id)
        .group_by(PublicTrackerWaAbsender.convoy_id)
    )).all())
    konvois = (await db.execute(
        select(PublicTrackerConvoy.convoy_id).where(PublicTrackerConvoy.tracker_id == tracker_id)
    )).scalars().all()
    return {"konvois": [{"convoy_id": c, "verbunden": zahlen.get(c, 0)} for c in konvois]}


@router.post("/{tracker_id}/konvois/{convoy_id}/whatsapp-code", response_model=WaCode)
async def verbinden_code(
    tracker_id: uuid.UUID,
    convoy_id: uuid.UUID,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """24 h gültig und für mehrere Fahrer: der Link öffnet WhatsApp mit
    „verbinden CODE“ an die Nummer der Organisation."""
    user, org, role = ctx
    _require_admin(role)
    await _laden(db, org.id, tracker_id)
    if await db.get(PublicTrackerConvoy, (tracker_id, convoy_id)) is None:
        raise HTTPException(status_code=404, detail="Konvoi steht nicht auf dieser Aktionsseite")
    z = await db.get(PublicTrackerWhatsApp, org.id)
    if z is None:
        raise HTTPException(status_code=409, detail="WhatsApp ist nicht eingerichtet")
    nummer = re.sub(r"\D", "", await _anzeige_nummer(db, z) or "") if z.status == "ok" else ""
    if not nummer:
        raise HTTPException(status_code=409, detail="WhatsApp-Nummer nicht abrufbar")
    code = code_erzeugen()
    bis = datetime.now(timezone.utc) + CODE_GUELTIG
    db.add(PublicTrackerCode(
        code_hash=code_hash(code), tracker_id=tracker_id, convoy_id=convoy_id, art="whatsapp",
        expires_at=bis,
    ))
    await db.commit()
    await audit.record(
        db, CODE_ERZEUGT, request=request, actor_id=user.id, actor_email=user.email,
        org_id=org.id, target_type="aktionsseite", target_id=str(tracker_id),
        detail={"convoy_id": str(convoy_id)},
    )
    return {
        "code": code,
        "link": f"https://wa.me/{nummer}?text=" + quote(f"verbinden {code}"),
        "gueltig_bis": bis,
    }


@router.delete("/{tracker_id}/konvois/{convoy_id}/whatsapp", status_code=204)
async def trennen(
    tracker_id: uuid.UUID,
    convoy_id: uuid.UUID,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Alle Absender des Konvois: keine neuen Beiträge mehr von ihnen. Vorhandene bleiben."""
    user, org, role = ctx
    _require_admin(role)
    await _laden(db, org.id, tracker_id)
    ergebnis = await db.execute(delete(PublicTrackerWaAbsender).where(
        PublicTrackerWaAbsender.tracker_id == tracker_id,
        PublicTrackerWaAbsender.convoy_id == convoy_id,
    ))
    await db.commit()
    await audit.record(
        db, GETRENNT, request=request, actor_id=user.id, actor_email=user.email,
        org_id=org.id, target_type="aktionsseite", target_id=str(tracker_id),
        detail={"convoy_id": str(convoy_id), "absender": ergebnis.rowcount},
    )
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Webhook von Meta — ohne Anmeldung, die Signatur ist die Anmeldung.
# Nimmt nur an und speichert; verarbeitet wird später (Aufgabe 13).
# Kein Ratenlimit: Meta liefert in Stößen, und jede Anfrage ohne gültige
# Signatur endet vor dem Parsen.
# ---------------------------------------------------------------------------

log = logging.getLogger(__name__)

webhook_router = APIRouter(prefix="/whatsapp/webhook", tags=["aktionsseite"])

MAX_KOERPER = 1024 * 1024


async def _zugang(db: AsyncSession, schluessel: str) -> PublicTrackerWhatsApp:
    """Zeile zum Schlüssel — sonst 404, und abgeschaltet ist dasselbe 404.
    Der Status zählt nicht: ein misslungenes Erneuern lässt die alten Zugangsdaten
    stehen, und die Annahme läuft weiter."""
    z = None
    if settings.whatsapp_enabled:
        z = (await db.execute(
            select(PublicTrackerWhatsApp).where(PublicTrackerWhatsApp.webhook_schluessel == schluessel)
        )).scalar_one_or_none()
    if z is None:
        raise HTTPException(404, "Nicht gefunden")
    return z


@webhook_router.get("/{schluessel}")
async def webhook_pruefen(
    schluessel: str,
    modus: str | None = Query(None, alias="hub.mode"),
    challenge: str | None = Query(None, alias="hub.challenge"),
    verify_token: str | None = Query(None, alias="hub.verify_token"),
    db: AsyncSession = Depends(get_db),
):
    z = await _zugang(db, schluessel)
    erhalten = hashlib.sha256((verify_token or "").encode()).hexdigest()
    if modus != "subscribe" or challenge is None or not hmac.compare_digest(erhalten, z.verify_token_hash):
        raise HTTPException(403, "Verboten")
    return Response(content=challenge, media_type="text/plain")


def _nachrichten(daten: object, phone_number_id: str):
    """(Nachricht, Kontakt) je ``messages[]`` der Änderungen für diese Nummer."""
    if not isinstance(daten, dict):
        return
    for entry in daten.get("entry") or []:
        for change in (entry.get("changes") or []) if isinstance(entry, dict) else []:
            wert = change.get("value") if isinstance(change, dict) else None
            if not isinstance(wert, dict):
                continue
            meta = wert.get("metadata")
            if not isinstance(meta, dict) or meta.get("phone_number_id") != phone_number_id:
                continue
            kontakte = [c for c in (wert.get("contacts") or []) if isinstance(c, dict)]
            for m in wert.get("messages") or []:
                if not isinstance(m, dict) or not isinstance(m.get("id"), str) or not m["id"] or len(m["id"]) > 128:
                    continue
                kontakt = next((c for c in kontakte if c.get("wa_id") == m.get("from")), None)
                yield m, kontakt


@webhook_router.post("/{schluessel}")
async def webhook_annehmen(schluessel: str, request: Request, db: AsyncSession = Depends(get_db)):
    z = await _zugang(db, schluessel)
    laenge = request.headers.get("content-length")
    if laenge is not None and laenge.isdigit() and int(laenge) > MAX_KOERPER:
        raise HTTPException(413, "Zu groß")
    koerper = await request.body()
    if len(koerper) > MAX_KOERPER:
        raise HTTPException(413, "Zu groß")
    if not wa.signatur_gueltig(
        koerper, request.headers.get("x-hub-signature-256"), decrypt_secret(z.app_secret_enc)
    ):
        log.warning("WhatsApp-Webhook: Signatur ungültig (Organisation %s)", z.organization_id)
        raise HTTPException(401, "Signatur ungültig")
    try:
        daten = json.loads(koerper)
    except ValueError:
        # Meta wiederholte sonst endlos.
        log.warning("WhatsApp-Webhook: Körper kein JSON (Organisation %s)", z.organization_id)
        return Response(status_code=200)
    for m, kontakt in _nachrichten(daten, z.phone_number_id):
        await db.execute(
            pg_insert(PublicTrackerWaEingang)
            .values(wamid=m["id"], organization_id=z.organization_id,
                    nutzlast=nutzlast_packen(m, kontakt))
            .on_conflict_do_nothing(index_elements=["wamid"])
        )
    await db.commit()
    return Response(status_code=200)
