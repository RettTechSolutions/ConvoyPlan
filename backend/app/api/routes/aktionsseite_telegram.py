"""Org-Admin: Telegram-Bot, Gruppen und Presse der Aktionsseiten.

Plan: docs/superpowers/plans/2026-10-13-fotos-auf-der-aktionsseite.md, § 8.3
und § 8.4. Gearbeitet wird in Telegram; hier wird eingerichtet. Wie die übrigen
Aktionsseiten nur für Org-Admins und nur mit freigegebenem Modul.

Der Router muss **vor** ``aktionsseite.org_router`` eingehängt sein: dessen
``/{tracker_id}`` finge ``/telegram`` sonst ab und lehnte es als ungültige
UUID ab.
"""
import uuid
from collections.abc import Awaitable
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import OrgCtx, get_org_context, require_modul
from app.api.routes.aktionsseite import _laden, _require_admin
from app.database import get_db
from app.models.public_tracker import (
    BEITRAG_STATUS,
    PublicTrackerPresseLink,
    PublicTrackerChat,
    PublicTrackerCode,
    BEITRAG_TEXT_MAX,
    PublicTracker,
    PublicTrackerConvoy,
    PublicTrackerPhoto,
    PublicTrackerPhotoData,
    PublicTrackerPost,
    PublicTrackerPresse,
    PublicTrackerTelegram,
    PublicTrackerVideo,
)
from app.services import aktionsseite_presse_karte as presse_karte
from app.services import aktionsseite_telegram as tg
from app.services import aktionsseite_foto_link as foto
from app.services import aktionsseite_freigabe as freigabe
from app.services import aktionsseite_korrektur as korrektur
from app.services import aktionsseite_video, audit, org_module
from app.services.crypto import decrypt_secret, encrypt_secret
from app.models.user import User
from app.services.aktionsseite_freigabe import ereignisse_vermerken
from app.services.telegram import TelegramFehler

router = APIRouter(
    prefix="/org/aktionsseiten",
    tags=["aktionsseite"],
    dependencies=[Depends(require_modul(org_module.AKTIONSSEITEN))],
)

BOT_GESETZT = "org.aktionsseite.telegram_bot_gesetzt"
BOT_ENTFERNT = "org.aktionsseite.telegram_bot_entfernt"
CODE_ERZEUGT = "org.aktionsseite.telegram_code"
GRUPPE_GETRENNT = "org.aktionsseite.telegram_getrennt"
PRESSE_ENTFERNT = "org.aktionsseite.presse_entfernt"
GERAET_GESPERRT = freigabe.AUDIT_GERAET_GESPERRT
GERAET_ENTSPERRT = "org.aktionsseite.foto_geraet_entsperrt"


class BotStand(BaseModel):
    """Was der Org-Admin über den Bot sieht — nie den Token."""

    eingerichtet: bool
    bot_username: str | None = None
    # bereit · privat (sieht in Gruppen keine Fotos) · ungueltig · konflikt ·
    # fehler · ungeprueft
    status: str | None = None
    last_error: str | None = None
    checked_at: datetime | None = None


class BotToken(BaseModel):
    token: str = Field(min_length=20, max_length=100, pattern=r"^\d+:[A-Za-z0-9_-]+$")


class Code(BaseModel):
    code: str
    expires_at: datetime
    # Nur beim Presse-Code und nur mit eingetragenem Bot: öffnet den Privatchat,
    # *Starten* trägt ein — ohne ``/presse CODE`` abzutippen.
    link: str | None = None


class GruppeZeile(BaseModel):
    convoy_id: uuid.UUID
    chat_title: str | None
    thema: bool


class PresseZeile(BaseModel):
    telegram_user_id: int
    display_name: str
    username: str | None
    added_at: datetime
    # Private Freigabekarten: bekommt sie, hat sie abbestellt, oder der Bot darf
    # nicht schreiben (nie gestartet oder blockiert).
    karten: Literal["an", "aus", "nicht_gestartet"]


class SeiteTelegram(BaseModel):
    gruppen: list[GruppeZeile]
    presse: list[PresseZeile]


def _stand(bot: PublicTrackerTelegram | None) -> dict:
    if bot is None:
        return {"eingerichtet": False}
    return {
        "eingerichtet": True,
        "bot_username": bot.bot_username,
        "status": bot.status,
        "last_error": bot.last_error,
        "checked_at": bot.checked_at,
    }


def _karten(p: PublicTrackerPresse) -> str:
    if p.privat_seit is None:
        return "nicht_gestartet"
    return "aus" if p.karten_aus else "an"


@router.get("/telegram", response_model=BotStand)
async def bot_lesen(ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db)):
    _, org, role = ctx
    _require_admin(role)
    return _stand(await db.get(PublicTrackerTelegram, org.id))


@router.put("/telegram", response_model=BotStand)
async def bot_setzen(
    data: BotToken,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Token prüfen (``getMe``) und verschlüsselt ablegen. Angezeigt wird er nie wieder."""
    user, org, role = ctx
    _require_admin(role)
    try:
        ich = await tg.api_fuer(data.token).ich()
    except TelegramFehler as e:
        if e.code in (401, 404):
            raise HTTPException(status_code=422, detail="Telegram kennt diesen Token nicht.") from None
        raise HTTPException(status_code=502, detail="Telegram ist gerade nicht erreichbar.") from None
    bot = await db.get(PublicTrackerTelegram, org.id)
    alter_token, karten = None, []
    if bot is None:
        bot = PublicTrackerTelegram(organization_id=org.id)
        db.add(bot)
    elif bot.bot_username != ich.username:
        # Den neuen Bot hat noch niemand gestartet, und an die Karten des alten
        # kommt nur dessen Token.
        alter_token = decrypt_secret(bot.bot_token_enc)
        karten = await presse_karte.bot_abloesen(db, org.id)
    bot.bot_token_enc = encrypt_secret(data.token)
    bot.bot_username = ich.username
    bot.status = "bereit" if ich.liest_alles else "privat"
    bot.last_error = None
    bot.checked_at = datetime.now(timezone.utc)
    # Ein anderer Bot fängt bei seinen eigenen Updates an.
    bot.update_offset = 0
    await db.commit()
    # Die Befehle gleich mit, damit „/“ in Gruppe und Privatchat sie anbietet.
    await tg.befehle_eintragen(tg.api_fuer(data.token))
    await audit.record(
        db, BOT_GESETZT, request=request, actor_id=user.id, actor_email=user.email,
        org_id=org.id, target_type="organization", target_id=str(org.id),
        detail={"bot": ich.username, "liest_alles": ich.liest_alles},
    )
    if alter_token is not None:
        await presse_karte.einziehen(alter_token, karten)
    return _stand(bot)


@router.delete("/telegram", status_code=204)
async def bot_entfernen(
    request: Request, ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db)
):
    """Der Bot fragt nicht mehr ab. Gruppen, Presse und Beiträge bleiben stehen."""
    user, org, role = ctx
    _require_admin(role)
    bot = await db.get(PublicTrackerTelegram, org.id)
    if bot is not None:
        token = decrypt_secret(bot.bot_token_enc)
        karten = await presse_karte.bot_abloesen(db, org.id)
        await db.delete(bot)
        await db.commit()
        await audit.record(
            db, BOT_ENTFERNT, request=request, actor_id=user.id, actor_email=user.email,
            org_id=org.id, target_type="organization", target_id=str(org.id),
        )
        await presse_karte.einziehen(token, karten)
    return Response(status_code=204)


@router.get("/{tracker_id}/telegram", response_model=SeiteTelegram)
async def seite_lesen(
    tracker_id: uuid.UUID, ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db)
):
    _, org, role = ctx
    _require_admin(role)
    await _laden(db, org.id, tracker_id)
    gruppen = (await db.execute(
        select(PublicTrackerChat).where(PublicTrackerChat.tracker_id == tracker_id)
    )).scalars().all()
    presse = (await db.execute(
        select(PublicTrackerPresse)
        .where(PublicTrackerPresse.tracker_id == tracker_id)
        .order_by(PublicTrackerPresse.added_at)
    )).scalars().all()
    return {
        # Die Chat-ID bleibt drin: mit ihr allein kommt niemand in eine Gruppe,
        # aber sie gehört auch nirgends hin.
        "gruppen": [
            {"convoy_id": g.convoy_id, "chat_title": g.chat_title, "thema": g.thread_id is not None}
            for g in gruppen
        ],
        "presse": [
            {"telegram_user_id": p.telegram_user_id, "display_name": p.display_name,
             "username": p.username, "added_at": p.added_at, "karten": _karten(p)}
            for p in presse
        ],
    }


async def _code_anlegen(
    db: AsyncSession, request: Request, ctx, tracker_id: uuid.UUID, art: str,
    convoy_id: uuid.UUID | None,
) -> dict:
    user, org, _ = ctx
    jetzt = datetime.now(timezone.utc)
    gueltig = tg.VERBINDEN_GUELTIG if art == "verbinden" else tg.PRESSE_GUELTIG
    if art == "verbinden":
        # Ein neuer Code ersetzt den alten dieses Konvois.
        await db.execute(delete(PublicTrackerCode).where(
            PublicTrackerCode.tracker_id == tracker_id,
            PublicTrackerCode.convoy_id == convoy_id,
            PublicTrackerCode.art == "verbinden",
        ))
    code = tg.code_erzeugen()
    db.add(PublicTrackerCode(
        code_hash=tg.code_hash(code), tracker_id=tracker_id, convoy_id=convoy_id, art=art,
        expires_at=jetzt + gueltig,
    ))
    await db.commit()
    await audit.record(
        db, CODE_ERZEUGT, request=request, actor_id=user.id, actor_email=user.email,
        org_id=org.id, target_type="aktionsseite", target_id=str(tracker_id),
        detail={"art": art, "convoy_id": str(convoy_id) if convoy_id else None},
    )
    return {"code": code, "expires_at": jetzt + gueltig}


@router.post("/{tracker_id}/konvois/{convoy_id}/telegram-code", response_model=Code)
async def verbinden_code(
    tracker_id: uuid.UUID,
    convoy_id: uuid.UUID,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Einmalcode, 15 min gültig: ``/verbinden CODE`` in die Gruppe oder das Thema."""
    _, org, role = ctx
    _require_admin(role)
    await _laden(db, org.id, tracker_id)
    if await db.get(PublicTrackerConvoy, (tracker_id, convoy_id)) is None:
        raise HTTPException(status_code=404, detail="Konvoi steht nicht auf dieser Aktionsseite")
    return await _code_anlegen(db, request, ctx, tracker_id, "verbinden", convoy_id)


@router.delete("/{tracker_id}/konvois/{convoy_id}/telegram", status_code=204)
async def trennen(
    tracker_id: uuid.UUID,
    convoy_id: uuid.UUID,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Keine neuen Beiträge mehr aus dieser Gruppe. Vorhandene bleiben (Plan § 9)."""
    user, org, role = ctx
    _require_admin(role)
    await _laden(db, org.id, tracker_id)
    await db.execute(delete(PublicTrackerChat).where(
        PublicTrackerChat.tracker_id == tracker_id, PublicTrackerChat.convoy_id == convoy_id
    ))
    await db.commit()
    await audit.record(
        db, GRUPPE_GETRENNT, request=request, actor_id=user.id, actor_email=user.email,
        org_id=org.id, target_type="aktionsseite", target_id=str(tracker_id),
        detail={"convoy_id": str(convoy_id)},
    )
    return Response(status_code=204)


@router.post("/{tracker_id}/presse-code", response_model=Code)
async def presse_code(
    tracker_id: uuid.UUID,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """24 h gültig, für mehrere Personen: privat an den Bot ``/presse CODE``."""
    _, org, role = ctx
    _require_admin(role)
    await _laden(db, org.id, tracker_id)
    antwort = await _code_anlegen(db, request, ctx, tracker_id, "presse", None)
    bot = await db.get(PublicTrackerTelegram, org.id)
    if bot is not None and bot.bot_username:
        antwort["link"] = tg.presse_startlink(bot.bot_username, antwort["code"])
    return antwort


@router.delete("/{tracker_id}/presse/{telegram_user_id}", status_code=204)
async def presse_entfernen(
    tracker_id: uuid.UUID,
    telegram_user_id: int,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Wirkt sofort: Der nächste Knopfdruck bekommt „nur Presse"."""
    user, org, role = ctx
    _require_admin(role)
    await _laden(db, org.id, tracker_id)
    await db.execute(delete(PublicTrackerPresse).where(
        PublicTrackerPresse.tracker_id == tracker_id,
        PublicTrackerPresse.telegram_user_id == telegram_user_id,
    ))
    await db.commit()
    await audit.record(
        db, PRESSE_ENTFERNT, request=request, actor_id=user.id, actor_email=user.email,
        org_id=org.id, target_type="aktionsseite", target_id=str(tracker_id),
        detail={"telegram_user_id": telegram_user_id},
    )
    return Response(status_code=204)


# ── Beiträge (Schritt 4) ───────────────────────────────────────────────────
# Übersicht und Notnagel; gearbeitet wird in Telegram. Was hier geschieht,
# zieht die Karte in der Gruppe mit (§ 8.3).

BEITRAG_LIMIT = 200


class BildZeile(BaseModel):
    id: uuid.UUID
    position: int
    width: int
    height: int


class VideoZeile(BaseModel):
    id: uuid.UUID
    width: int
    height: int
    seconds: float
    sound: bool


class BeitragZeile(BaseModel):
    id: uuid.UUID
    convoy_id: uuid.UUID
    # Von der Presse auf den Weg dieses Konvois gelegt.
    gezeigt_bei: uuid.UUID | None = None
    taken_at: datetime
    status: str
    text_public: str | None
    # Intern: was in Telegram stand und wer es geschickt hat.
    text_raw: str | None
    sender_name: str | None
    reviewed_at: datetime | None
    public_since: datetime | None
    photos: list[BildZeile]
    # Link-Beitrag (§ 11) statt Bildern.
    link_url: str | None = None
    link_dienst: str | None = None
    # Video-Beitrag (§ 15): ``photos`` hält dann nur das Standbild.
    video: VideoZeile | None = None
    # Termin der Presse (``/ab``): nicht vor diesem Zeitpunkt.
    not_before: datetime | None = None
    # Wer entschieden hat: Name des Presse-Links, des Kontos oder „Telegram“.
    geprueft_von: str | None = None
    # Woher er kam — nur für Admin und Presse, geht nie hinaus.
    quelle: Literal["telegram", "whatsapp", "foto_link"] = "telegram"
    # Woher der Ort stammt (Foto-Link, oder von der Presse geändert); „eingang“ (Sendezeit) sollte die Presse prüfen.
    ort_quelle: Literal["gps", "aufnahme", "eingang", "hand", "presse"] | None = None
    # Von diesem Gerät hat die Presse noch nie etwas freigegeben.
    neues_geraet: bool = False
    geraet_gesperrt: bool = False


class BeitragAenderung(BaseModel):
    aktion: Literal["frei", "ablehnen", "zurueck"] | None = None
    text_public: str | None = Field(default=None, max_length=BEITRAG_TEXT_MAX)
    # Wie ``/ab`` in Telegram: später, nie früher; ``null`` nimmt ihn weg.
    not_before: datetime | None = None


class OrtAenderung(BaseModel):
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False)


class AndererWeg(BaseModel):
    """Ein anderer Konvoi der Seite, auf dessen Weg der Beitrag auch liegen darf."""

    name: str
    color: str | None
    weg: list[list[float]]
    stellen: list[list[float]]


class StreckeZumBeitrag(BaseModel):
    """Alles als [lon, lat] und nur, was öffentlich ist (``aktionsseite_korrektur``)."""

    weg: list[list[float]]
    stellen: list[list[float]]
    aktuell: list[float] | None
    andere: list[AndererWeg]


async def strecke_antwort(db: AsyncSession, seite: PublicTracker, post_id: uuid.UUID) -> StreckeZumBeitrag:
    """Für „Ort ändern“ — Admin und Presse-Link."""
    try:
        s, *andere = await korrektur.strecken_zum_beitrag(db, seite, post_id, datetime.now(timezone.utc))
    except freigabe.FreigabeFehler as e:
        raise HTTPException(status_code=e.status, detail=e.detail) from e
    return StreckeZumBeitrag(
        weg=s.weg, stellen=[[x.lon, x.lat] for x in s.stellen],
        aktuell=[s.aktuell.lon, s.aktuell.lat] if s.aktuell else None,
        andere=[
            AndererWeg(name=w.name, color=w.color, weg=w.weg, stellen=[[x.lon, x.lat] for x in w.stellen])
            for w in andere
        ],
    )


async def korrigieren(
    db: AsyncSession, request: Request, seite: PublicTracker, aendern: Awaitable, *,
    nutzer: User | None = None, zusatz: dict | None = None,
) -> BeitragZeile:
    """Ort oder Bild geändert: festschreiben, vermerken, Karte und Seite nachziehen."""
    org_id, slug, presse = seite.organization_id, seite.slug, nutzer is None
    try:
        post, ereignisse = await aendern
    except freigabe.FreigabeFehler as e:
        raise HTTPException(status_code=e.status, detail=e.detail) from e
    await db.commit()
    await freigabe.ereignisse_vermerken(
        db, request, org_id, [(post.id, *e) for e in ereignisse], nutzer=nutzer, zusatz=zusatz
    )
    await freigabe.nachziehen(db, org_id, slug, post, datetime.now(timezone.utc))
    return (await zeilen(db, [post], fuer_presse=presse))[0]


async def beitraege_laden(
    db: AsyncSession, tracker_id: uuid.UUID, status: str | None, *, fuer_presse: bool = False
) -> list[BeitragZeile]:
    """Beiträge einer Seite samt „geprüft von“ — für Admin und Presse-Link."""
    q = (
        select(PublicTrackerPost)
        .where(PublicTrackerPost.tracker_id == tracker_id)
        .options(selectinload(PublicTrackerPost.photos), selectinload(PublicTrackerPost.video))
        .order_by(PublicTrackerPost.taken_at.desc())
        .limit(BEITRAG_LIMIT)
    )
    if status:
        if status not in BEITRAG_STATUS:
            raise HTTPException(status_code=422, detail="Unbekannter Status")
        q = q.where(PublicTrackerPost.status == status)
    posts = (await db.execute(q)).scalars().all()
    return await zeilen(db, posts, fuer_presse=fuer_presse)


async def zeilen(
    db: AsyncSession, posts: list[PublicTrackerPost], *, fuer_presse: bool = False
) -> list[BeitragZeile]:
    """Zwei Abfragen für alle Namen, nicht eine je Beitrag. Für die Presse (externe
    Empfänger) nie eine E-Mail-Adresse: ohne Namen „Organisation“."""
    links = {p.reviewed_by_presse_link_id for p in posts if p.reviewed_by_presse_link_id}
    nutzer = {p.reviewed_by_user_id for p in posts if p.reviewed_by_user_id}
    link_namen: dict[uuid.UUID, str] = {}
    nutzer_namen: dict[uuid.UUID, str] = {}
    if links:
        link_namen = dict((await db.execute(
            select(PublicTrackerPresseLink.id, PublicTrackerPresseLink.name)
            .where(PublicTrackerPresseLink.id.in_(links))
        )).all())
    if nutzer:
        for u in (await db.execute(select(User).where(User.id.in_(nutzer)))).scalars():
            name = " ".join(x for x in (u.first_name, u.last_name) if x).strip()
            nutzer_namen[u.id] = name or ("Organisation" if fuer_presse else u.email)
    ergebnis = []
    for p in posts:
        z = BeitragZeile.model_validate(p, from_attributes=True)
        if p.reviewed_by_presse_link_id:
            z.geprueft_von = link_namen.get(p.reviewed_by_presse_link_id)
        elif p.reviewed_by_user_id:
            z.geprueft_von = nutzer_namen.get(p.reviewed_by_user_id)
        elif p.reviewed_by_telegram_id is not None:
            z.geprueft_von = "Presse" if fuer_presse else "Telegram"
        if p.foto_geraet is not None:
            z.neues_geraet = p.foto_geraet.freigegeben_at is None
            z.geraet_gesperrt = p.foto_geraet.gesperrt_at is not None
        ergebnis.append(z)
    return ergebnis


@router.get("/{tracker_id}/beitraege", response_model=list[BeitragZeile])
async def beitraege(
    tracker_id: uuid.UUID,
    status: str | None = None,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    _, org, role = ctx
    _require_admin(role)
    await _laden(db, org.id, tracker_id)
    return await beitraege_laden(db, tracker_id, status)


async def bild_antwort(
    db: AsyncSession, tracker_id: uuid.UUID, photo_id: uuid.UUID, groesse: str, cache: str
) -> Response:
    """Ein Bild — immer über die Seite, nie über die Kennung allein."""
    daten = (await db.execute(
        select(PublicTrackerPhotoData)
        .join(PublicTrackerPhoto, PublicTrackerPhoto.id == PublicTrackerPhotoData.photo_id)
        .join(PublicTrackerPost, PublicTrackerPost.id == PublicTrackerPhoto.post_id)
        .where(PublicTrackerPhoto.id == photo_id, PublicTrackerPost.tracker_id == tracker_id)
    )).scalar_one_or_none()
    if daten is None:
        raise HTTPException(status_code=404, detail="Bild nicht gefunden")
    return Response(
        content=daten.gross if groesse == "gross" else daten.klein,
        media_type="image/webp",
        headers={"Cache-Control": cache},
    )


async def video_antwort(
    db: AsyncSession, tracker_id: uuid.UUID, video_id: uuid.UUID, cache: str
) -> FileResponse:
    """Ein Video — immer über die Seite; Teilabrufe liefert ``FileResponse``."""
    eintrag = (await db.execute(
        select(PublicTrackerVideo)
        .join(PublicTrackerPost, PublicTrackerPost.id == PublicTrackerVideo.post_id)
        .where(PublicTrackerVideo.id == video_id, PublicTrackerPost.tracker_id == tracker_id)
    )).scalar_one_or_none()
    datei = aktionsseite_video.pfad(eintrag.public_id) if eintrag else None
    if datei is None or not datei.is_file():
        raise HTTPException(status_code=404, detail="Video nicht gefunden")
    return FileResponse(datei, media_type="video/mp4", headers={"Cache-Control": cache})


@router.get("/{tracker_id}/bilder/{photo_id}/{groesse}.webp")
async def bild(
    tracker_id: uuid.UUID,
    photo_id: uuid.UUID,
    groesse: Literal["gross", "klein"],
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Jedes Bild der Seite, auch wartende — nur für Org-Admins."""
    _, org, role = ctx
    _require_admin(role)
    await _laden(db, org.id, tracker_id)
    return await bild_antwort(db, tracker_id, photo_id, groesse, "private, max-age=3600")


@router.get("/{tracker_id}/videos/{video_id}.mp4")
async def video(
    tracker_id: uuid.UUID,
    video_id: uuid.UUID,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Jedes Video der Seite, auch wartende — nur für Org-Admins."""
    _, org, role = ctx
    _require_admin(role)
    await _laden(db, org.id, tracker_id)
    return await video_antwort(db, tracker_id, video_id, "private, max-age=3600")


@router.get("/{tracker_id}/beitraege/{post_id}/strecke", response_model=StreckeZumBeitrag)
async def beitrag_strecke(
    tracker_id: uuid.UUID,
    post_id: uuid.UUID,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    _, org, role = ctx
    _require_admin(role)
    return await strecke_antwort(db, await _laden(db, org.id, tracker_id), post_id)


@router.put("/{tracker_id}/beitraege/{post_id}/ort", response_model=BeitragZeile)
async def beitrag_ort(
    tracker_id: uuid.UUID,
    post_id: uuid.UUID,
    data: OrtAenderung,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    _require_admin(role)
    seite = await _laden(db, org.id, tracker_id)
    return await korrigieren(
        db, request, seite,
        korrektur.ort_setzen(db, seite, post_id, data.lat, data.lon, datetime.now(timezone.utc)),
        nutzer=user,
    )


@router.delete("/{tracker_id}/beitraege/{post_id}/bilder/{photo_id}", response_model=BeitragZeile)
async def beitrag_bild_loeschen(
    tracker_id: uuid.UUID,
    post_id: uuid.UUID,
    photo_id: uuid.UUID,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    _require_admin(role)
    seite = await _laden(db, org.id, tracker_id)
    return await korrigieren(
        db, request, seite,
        korrektur.bild_loeschen(db, seite, post_id, photo_id, datetime.now(timezone.utc)),
        nutzer=user,
    )


@router.put("/{tracker_id}/beitraege/{post_id}", response_model=BeitragZeile)
async def beitrag_aendern(
    tracker_id: uuid.UUID,
    post_id: uuid.UUID,
    data: BeitragAenderung,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Dieselben Übergänge wie die Knöpfe in Telegram (``tg.UEBERGAENGE``)."""
    user, org, role = ctx
    _require_admin(role)
    seite = await _laden(db, org.id, tracker_id)
    post = (await db.execute(
        select(PublicTrackerPost)
        .where(PublicTrackerPost.id == post_id, PublicTrackerPost.tracker_id == tracker_id)
        .options(selectinload(PublicTrackerPost.photos), selectinload(PublicTrackerPost.video))
        .with_for_update(of=PublicTrackerPost)  # siehe ``freigabe.aendern``
    )).scalar_one_or_none()
    if post is None:
        raise HTTPException(status_code=404, detail="Beitrag nicht gefunden")
    jetzt = datetime.now(timezone.utc)
    felder = data.model_fields_set
    try:
        ereignisse = freigabe.aendern(
            post, seite,
            aktion=data.aktion,
            text_public=data.text_public if "text_public" in felder else freigabe.LEER,
            not_before=data.not_before if "not_before" in felder else freigabe.LEER,
            wer=freigabe.Pruefer(user_id=user.id),
            jetzt=jetzt,
        )
    except freigabe.FreigabeFehler as e:
        raise HTTPException(status_code=e.status, detail=e.detail) from e
    await db.commit()
    for aktion, detail in ereignisse:
        await audit.record(
            db, aktion, request=request, actor_id=user.id, actor_email=user.email,
            org_id=org.id, target_type="aktionsseite_beitrag", target_id=str(post.id), detail=detail,
        )
    await freigabe.nachziehen(db, org.id, seite.slug, post, jetzt)
    return (await zeilen(db, [post]))[0]


# ── Foto-Link: Gerät sperren (Org-Admin und Presse-Link) ───────────────────


def abgelehnt(e: foto.Abgelehnt) -> HTTPException:
    return HTTPException(status_code=e.status, detail={"grund": e.grund, "meldung": e.meldung})


async def _beitrag_der_seite(
    db: AsyncSession, seite: PublicTracker, post_id: uuid.UUID
) -> PublicTrackerPost:
    post = await db.get(PublicTrackerPost, post_id)
    if post is None or post.tracker_id != seite.id:
        raise HTTPException(status_code=404, detail="Beitrag nicht gefunden")
    return post


async def geraet_des_beitrags_sperren(
    db: AsyncSession,
    request: Request,
    seite: PublicTracker,
    post_id: uuid.UUID,
    *,
    wer: freigabe.Pruefer,
    nutzer: User | None = None,
    zusatz: dict | None = None,
) -> None:
    post = await _beitrag_der_seite(db, seite, post_id)
    try:
        await freigabe.geraet_sperren(
            db, seite, post, wer=wer, jetzt=datetime.now(timezone.utc),
            request=request, nutzer=nutzer, zusatz=zusatz,
        )
    except foto.Abgelehnt as e:
        raise abgelehnt(e) from e


@router.post("/{tracker_id}/beitraege/{post_id}/geraet-sperre", status_code=204)
async def geraet_sperren(
    tracker_id: uuid.UUID,
    post_id: uuid.UUID,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Vom Gerät dieses Beitrags nichts mehr annehmen, Wartendes ablehnen."""
    user, org, role = ctx
    _require_admin(role)
    seite = await _laden(db, org.id, tracker_id)
    await geraet_des_beitrags_sperren(
        db, request, seite, post_id, wer=freigabe.Pruefer(user_id=user.id), nutzer=user
    )
    return Response(status_code=204)


@router.delete("/{tracker_id}/beitraege/{post_id}/geraet-sperre", status_code=204)
async def geraet_entsperren(
    tracker_id: uuid.UUID,
    post_id: uuid.UUID,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    _require_admin(role)
    seite = await _laden(db, org.id, tracker_id)
    post = await _beitrag_der_seite(db, seite, post_id)
    try:
        war_gesperrt = await foto.geraet_entsperren(db, post)
    except foto.Abgelehnt as e:
        raise abgelehnt(e) from e
    await db.commit()
    if war_gesperrt:
        await ereignisse_vermerken(
            db, request, org.id, [(post_id, GERAET_ENTSPERRT, {})], nutzer=user
        )
    return Response(status_code=204)
