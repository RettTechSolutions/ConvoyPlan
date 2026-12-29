"""Foto-Link: Fotos für die Aktionsseite im Browser hochladen.

``router`` ist die Verwaltung im Org-Admin (Link anlegen, sperren, ersetzen) und
muss **vor** ``aktionsseite.org_router`` hängen (siehe ``aktionsseite_telegram``).
``public_router`` (``/api/foto``) ist die Seite der Fahrer, ohne Konto: Das Token
steht im Fragment der Adresse und kommt im Kopf ``Authorization`` an, damit es in
keinem Zugriffsprotokoll landet. Geräte sperrt die Presse am Beitrag, das steht in
``aktionsseite_telegram`` und ``aktionsseite_presse``.

Spec: docs/superpowers/specs/2026-12-25-foto-link-design.md.
"""
import asyncio
import hashlib
import json
import re
import uuid
from collections import Counter
from contextlib import aclosing, contextmanager
from datetime import datetime, timezone
from typing import AsyncGenerator, Iterator, Literal, Self

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import FormData, UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse

from app.api.deps import OrgCtx, get_org_context, require_modul
from app.api.routes.aktionsseite import _laden, _require_admin, _token_aus
from app.api.routes.aktionsseite_presse import _basis_url, _PresseRoute
from app.api.routes.aktionsseite_telegram import abgelehnt, ereignisse_vermerken
from app.config import settings
from app.database import get_db
from app.models.public_tracker import (
    BEITRAG_TEXT_MAX,
    BILDER_JE_BEITRAG,
    PublicTracker,
    PublicTrackerConvoy,
    PublicTrackerFotoGeraet,
    PublicTrackerFotoLink,
    PublicTrackerPost,
)
from app.services import aktionsseite_foto_link as foto
from app.services import aktionsseite_foto_video as foto_video
from app.services import aktionsseite_video
from app.services import audit, org_module, rate_limit
from app.services.aktionsseite_freigabe import Pruefer
from app.services.audit import client_ip

router = APIRouter(
    prefix="/org/aktionsseiten",
    tags=["aktionsseite"],
    dependencies=[Depends(require_modul(org_module.AKTIONSSEITEN))],
)

LINK_ANGELEGT = "org.aktionsseite.foto_link_angelegt"
LINK_GESPERRT = "org.aktionsseite.foto_link_gesperrt"
LINK_ERSETZT = "org.aktionsseite.foto_link_ersetzt"


# ── Org-Admin ──────────────────────────────────────────────────────────────


class FotoLinkDaten(BaseModel):
    convoy_id: uuid.UUID
    name: str | None = Field(default=None, max_length=80)


class FotoLinkErsetzen(BaseModel):
    # Auch ablehnen, was von neuen Geräten noch wartet.
    wartende_ablehnen: bool = False


class FotoLinkZeile(BaseModel):
    id: uuid.UUID
    convoy_id: uuid.UUID
    name: str
    expires_at: datetime
    revoked_at: datetime | None
    created_at: datetime
    gueltig: bool
    beitraege: int
    # Von neuen Geräten nimmt der Link nichts mehr an, bis die Presse aufräumt.
    voll: bool


class FotoLinkNeu(FotoLinkZeile):
    # Nur hier im Klartext, danach nie wieder.
    link: str


def _zeile(z: PublicTrackerFotoLink, jetzt: datetime, beitraege: int = 0, neue: int = 0) -> dict:
    gueltig = z.revoked_at is None and z.expires_at > jetzt
    return {
        "id": z.id,
        "convoy_id": z.convoy_id,
        "name": z.name,
        "expires_at": z.expires_at,
        "revoked_at": z.revoked_at,
        "created_at": z.created_at,
        "gueltig": gueltig,
        "beitraege": beitraege,
        "voll": gueltig and neue >= foto.WARTEND_NEUE_JE_LINK,
    }


def _neu(z: PublicTrackerFotoLink, token: str, request: Request, jetzt: datetime) -> dict:
    return {**_zeile(z, jetzt), "link": f"{_basis_url(request)}/foto#{token}"}


async def _link_der_seite(
    db: AsyncSession, seite: PublicTracker, link_id: uuid.UUID
) -> PublicTrackerFotoLink:
    zeile = await db.get(PublicTrackerFotoLink, link_id)
    if zeile is None or zeile.tracker_id != seite.id:
        raise HTTPException(status_code=404, detail="Foto-Link nicht gefunden")
    return zeile


@router.get("/{tracker_id}/foto-links", response_model=list[FotoLinkZeile])
async def links_lesen(
    tracker_id: uuid.UUID,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    _, org, role = ctx
    _require_admin(role)
    seite = await _laden(db, org.id, tracker_id)
    neu = and_(
        PublicTrackerPost.status == "wartet",
        PublicTrackerFotoGeraet.id.is_not(None),
        PublicTrackerFotoGeraet.freigegeben_at.is_(None),
    )
    zeilen = (
        await db.execute(
            select(
                PublicTrackerFotoLink,
                func.count(PublicTrackerPost.id),
                func.count(PublicTrackerPost.id).filter(neu),
            )
            .outerjoin(PublicTrackerPost, PublicTrackerPost.foto_link_id == PublicTrackerFotoLink.id)
            .outerjoin(
                PublicTrackerFotoGeraet,
                PublicTrackerFotoGeraet.id == PublicTrackerPost.foto_geraet_id,
            )
            .where(PublicTrackerFotoLink.tracker_id == seite.id)
            .group_by(PublicTrackerFotoLink.id)
            .order_by(PublicTrackerFotoLink.created_at.desc())
        )
    ).all()
    jetzt = datetime.now(timezone.utc)
    return [_zeile(z, jetzt, beitraege, neue) for z, beitraege, neue in zeilen]


@router.post("/{tracker_id}/foto-links", response_model=FotoLinkNeu, status_code=201)
async def link_anlegen(
    tracker_id: uuid.UUID,
    data: FotoLinkDaten,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    _require_admin(role)
    seite = await _laden(db, org.id, tracker_id)
    if await db.get(PublicTrackerConvoy, (seite.id, data.convoy_id)) is None:
        raise HTTPException(status_code=404, detail="Konvoi steht nicht auf dieser Aktionsseite")
    jetzt = datetime.now(timezone.utc)
    try:
        zeile, token = await foto.anlegen(
            db, seite, data.convoy_id, name=data.name or "", von=user.id, jetzt=jetzt
        )
    except foto.Abgelehnt as e:
        raise abgelehnt(e) from e
    await db.commit()
    await audit.record(
        db, LINK_ANGELEGT, request=request, actor_id=user.id, actor_email=user.email,
        org_id=org.id, target_type="public_tracker", target_id=str(seite.id),
        detail={"link": str(zeile.id), "name": zeile.name, "convoy_id": str(zeile.convoy_id)},
    )
    return _neu(zeile, token, request, jetzt)


@router.delete("/{tracker_id}/foto-links/{link_id}", status_code=204)
async def link_sperren(
    tracker_id: uuid.UUID,
    link_id: uuid.UUID,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    _require_admin(role)
    seite = await _laden(db, org.id, tracker_id)
    zeile = await _link_der_seite(db, seite, link_id)
    if zeile.revoked_at is None:
        zeile.revoked_at = datetime.now(timezone.utc)
        await db.commit()
        await audit.record(
            db, LINK_GESPERRT, request=request, actor_id=user.id, actor_email=user.email,
            org_id=org.id, target_type="public_tracker", target_id=str(seite.id),
            detail={"link": str(zeile.id), "name": zeile.name},
        )
    return Response(status_code=204)


@router.post(
    "/{tracker_id}/foto-links/{link_id}/ersetzen", response_model=FotoLinkNeu, status_code=201
)
async def link_ersetzen(
    tracker_id: uuid.UUID,
    link_id: uuid.UUID,
    data: FotoLinkErsetzen,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Für den Fall, dass Fremde den QR-Code haben: alter Link zu, neuer auf."""
    user, org, role = ctx
    _require_admin(role)
    seite = await _laden(db, org.id, tracker_id)
    alt = await _link_der_seite(db, seite, link_id)
    jetzt = datetime.now(timezone.utc)
    try:
        zeile, token, ereignisse = await foto.ersetzen(
            db, alt, seite, wartende_ablehnen=data.wartende_ablehnen,
            wer=Pruefer(user_id=user.id), jetzt=jetzt,
        )
    except foto.Abgelehnt as e:
        raise abgelehnt(e) from e
    await db.commit()
    await audit.record(
        db, LINK_ERSETZT, request=request, actor_id=user.id, actor_email=user.email,
        org_id=org.id, target_type="public_tracker", target_id=str(seite.id),
        detail={
            "link": str(link_id), "neu": str(zeile.id), "name": zeile.name,
            "wartende_ablehnen": data.wartende_ablehnen,
        },
    )
    await ereignisse_vermerken(db, request, org.id, ereignisse, nutzer=user)
    return _neu(zeile, token, request, jetzt)


# ── Öffentlich: die Seite der Fahrer ───────────────────────────────────────

MAX_BYTES = 30 * 1024 * 1024
# So viele Sendungen hält ein Prozess höchstens im Speicher; die übrigen warten
# auf der Platte. Verarbeitet werden ohnehin nur zwei Bilder zugleich.
IM_SPEICHER = 4
_im_speicher = asyncio.Semaphore(IM_SPEICHER)

# Wer den QR-Code hat, könnte sonst Byte für Byte tröpfeln und Verbindungen samt
# temporären Dateien stapeln.
LESEN_STILLE_S = 60
LESEN_GESAMT_S = 600
OFFEN_JE_PROZESS = 40
OFFEN_JE_LINK = 20
OFFEN_PAUSE_S = 15
_offen: Counter[uuid.UUID] = Counter()

FENSTER_S = 600
JE_GERAET = 30
# Je Link: Hinter einem Tunnel haben alle Fahrer dieselbe Adresse. Deshalb auch
# so großzügig, und ein Link in falschen Händen trifft nur sich selbst.
JE_ADRESSE = 300
# Je geöffneter Karte einmal.
STRECKEN_JE_GERAET = 60
STRECKEN_JE_ADRESSE = 600

_GERAET = re.compile(r"[A-Za-z0-9_-]{43}")

UNLESBAR = (
    f"Die Fotos kamen nicht richtig an. Bitte höchstens {BILDER_JE_BEITRAG} auf einmal schicken "
    "und die Seite notfalls neu laden."
)
NEU_LADEN = "Bitte die Seite neu laden und noch einmal schicken."
_FELD_MELDUNG = {
    "text": f"Der Text ist zu lang, höchstens {BEITRAG_TEXT_MAX} Zeichen.",
    "name": "Der Name ist zu lang, höchstens 80 Zeichen.",
}


def _fehler(status: int, grund: str, meldung: str, headers: dict | None = None) -> HTTPException:
    return HTTPException(
        status_code=status, detail={"grund": grund, "meldung": meldung}, headers=headers
    )


def _unlesbar() -> HTTPException:
    return _fehler(422, "eingabe", UNLESBAR)


def _zu_viele(warten: int) -> HTTPException:
    """``zu_viele`` und nicht ``tagesgrenze``: Hier lohnt es, dass der Browser es
    noch einmal versucht."""
    e = rate_limit.too_many_requests(warten)
    return _fehler(e.status_code, "zu_viele", e.detail, e.headers)


def _sendung_zaehlen(
    request: Request, link: PublicTrackerFotoLink, geraet: str, *,
    was: str, je_geraet: int, je_adresse: int,
) -> None:
    if not settings.rate_limit_enabled:
        return
    adresse = f"{was}:{link.id}:adresse:{client_ip(request)}"
    kennung = hashlib.sha256(geraet.encode()).hexdigest()
    # Die Adresse zuerst nur ansehen: Ein Gerät am Anschlag verbraucht nichts von
    # dem, was die anderen am Link teilen, und erfundene Kennungen füllen den Speicher nicht.
    warten = (
        rate_limit.check(adresse, je_adresse, FENSTER_S, record=False)
        or rate_limit.check(f"{was}:{link.id}:geraet:{kennung}", je_geraet, FENSTER_S, record=True)
        or rate_limit.check(adresse, je_adresse, FENSTER_S, record=True)
    )
    if warten is not None:
        raise _zu_viele(warten)


@contextmanager
def _platz(link_id: uuid.UUID) -> Iterator[None]:
    """Einer der Plätze für offene Sendungen, belegt vom Lesen bis die
    temporären Dateien wieder zu sind."""
    if _offen.total() >= OFFEN_JE_PROZESS or _offen[link_id] >= OFFEN_JE_LINK:
        raise _zu_viele(OFFEN_PAUSE_S)
    _offen[link_id] += 1
    try:
        yield
    finally:
        _offen[link_id] -= 1
        if not _offen[link_id]:
            del _offen[link_id]


public_router = APIRouter(
    prefix="/foto",
    tags=["aktionsseite"],
    route_class=_PresseRoute,
)


class FotoSeite(BaseModel):
    """Alles, was der Link verrät — der Konvoi mit seinem öffentlichen Namen."""

    title: str
    konvoi: str
    verzoegerung_min: int
    name_erfragen: bool
    annahme: bool
    meldung: str | None
    # Ungeprüfte Fotos gehen dann über Telegram an die Presse, das steht vor dem Abschicken da.
    pruefung_telegram: bool
    # Ob die Instanz Videos umwandeln kann.
    videos: bool


class FotoWeg(BaseModel):
    """Ein anderer Konvoi der Seite, mit seinem öffentlichen Namen."""

    name: str
    color: str | None
    weg: list[tuple[float, float]]


class FotoStrecke(BaseModel):
    """Koordinaten als Länge, Breite wie im GeoJSON."""

    # Ein Zug bis zur jüngsten Position; leer, solange es keine gibt.
    weg: list[tuple[float, float]]
    # Wo der Konvoi beim angefragten Alter war.
    hier: tuple[float, float] | None
    andere: list[FotoWeg]


class FotoAngenommen(BaseModel):
    bilder: int


class _Angaben(BaseModel):
    text: str | None = Field(default=None, max_length=BEITRAG_TEXT_MAX)
    name: str | None = Field(default=None, max_length=80)
    alter_s: float | None = Field(default=None, allow_inf_nan=False)
    lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    lon: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    # Der Fahrer hat die Uhrzeit bzw. den Ort selbst gesetzt.
    zeit_hand: Literal["1"] | None = None
    ort_hand: Literal["1"] | None = None
    # Beim Absenden stand der Hinweis auf Telegram da. Kein Literal: Alles außer
    # „1“ heißt nein, abgelehnt wird die Sendung deswegen nicht.
    pruefung_telegram: str | None = None

    @model_validator(mode="after")
    def _koordinate_ganz_oder_gar_nicht(self) -> Self:
        if (self.lat is None) != (self.lon is None):
            raise ValueError("lat und lon gehören zusammen")
        return self

    @model_validator(mode="after")
    def _von_hand_nur_mit_angabe(self) -> Self:
        if self.zeit_hand and self.alter_s is None or self.ort_hand and self.lat is None:
            raise ValueError("von Hand gesetzt, aber ohne Angabe")
        return self


async def _link(
    db: AsyncSession, authorization: str | None
) -> tuple[PublicTrackerFotoLink, PublicTracker]:
    """Link und Seite aus dem Kopf ``Authorization`` — sonst eine 404, die nicht
    sagt, ob es den Link nie gab, er gesperrt oder abgelaufen ist.

    Bewusst ohne Drosselung: Raten lohnt bei 256 Bit nicht, und hinter einem
    Tunnel bekäme ein gesperrter Link nach fremden Fehlversuchen eine 429 — die
    Seite versuchte es dann endlos weiter."""
    token = _token_aus(authorization) or ""
    treffer = await foto.gueltig(db, token, datetime.now(timezone.utc))
    if treffer is not None:
        return treffer
    raise abgelehnt(foto.Abgelehnt("link_ungueltig"))


@public_router.get("", response_model=FotoSeite)
async def foto_seite(
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    link, seite = await _link(db, authorization)
    konvoi = await db.get(PublicTrackerConvoy, (link.tracker_id, link.convoy_id))
    if konvoi is None:
        # Eben aus der Seite genommen: Der Link ist mit verschwunden.
        raise abgelehnt(foto.Abgelehnt("link_ungueltig"))
    grund = await foto.annahme(db, link, seite, datetime.now(timezone.utc))
    return {
        "title": seite.title,
        "konvoi": konvoi.display_name,
        "verzoegerung_min": seite.delay_minutes,
        "name_erfragen": seite.show_sender,
        "annahme": grund is None,
        "meldung": foto.GRUENDE[grund][1] if grund else None,
        "pruefung_telegram": seite.presse_karten_privat,
        "videos": aktionsseite_video.an(),
    }


def _geraet(request: Request) -> str:
    geraet = request.headers.get("x-foto-geraet", "")
    if not _GERAET.fullmatch(geraet):
        raise _fehler(422, "eingabe", NEU_LADEN)
    return geraet


def _kennungen(request: Request) -> tuple[str, uuid.UUID]:
    """Gerät und Sendung, beide vom Browser ausgedacht."""
    geraet = _geraet(request)
    try:
        return geraet, uuid.UUID(request.headers.get("x-foto-upload", ""))
    except ValueError:
        raise _fehler(422, "eingabe", NEU_LADEN) from None


@public_router.get("/strecke", response_model=FotoStrecke)
async def foto_strecke(
    request: Request,
    alter_s: float | None = Query(default=None, ge=-1e9, le=1e9, allow_inf_nan=False),
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    """Für die Karte „Wo war das?“. Zeigt, wo der Konvoi **jetzt** ist, deshalb
    nur, solange der Link Fotos annimmt, und keinem gesperrten Gerät."""
    link, seite = await _link(db, authorization)
    geraet = _geraet(request)
    jetzt = datetime.now(timezone.utc)
    grund = await foto.annahme(db, link, seite, jetzt)
    if grund is None and await foto.ist_gesperrt(db, link, geraet):
        grund = "geraet_gesperrt"
    if grund is not None:
        raise abgelehnt(foto.Abgelehnt(grund))
    _sendung_zaehlen(
        request, link, geraet, was="strecke",
        je_geraet=STRECKEN_JE_GERAET, je_adresse=STRECKEN_JE_ADRESSE,
    )
    weg, hier, andere = await foto.strecke(db, link, alter_s, jetzt)

    def lon_lat(weg):
        return [(lon, lat) for lat, lon in weg]

    return {
        "weg": lon_lat(weg), "hier": hier and (hier[1], hier[0]),
        "andere": [{"name": tc.display_name, "color": tc.color, "weg": lon_lat(w)} for tc, w in andere],
    }


class _Leser(MultiPartParser):
    # Fotos sofort auf die Platte: Solange eine langsame Leitung noch sendet oder
    # die Sendung wartet, soll sie keinen Speicher belegen.
    spool_max_size = 64 * 1024
    vollstaendig = False

    def on_end(self) -> None:
        self.vollstaendig = True


def _abgebrochen() -> HTTPException:
    """Unterwegs Alltag. Kommt die Antwort doch an (ein Proxy hat aufgegeben), ist
    408 die, nach der der Browser es erneut versucht."""
    return _fehler(408, "abgebrochen", "Die Verbindung ist abgerissen.")


async def _strom(
    request: Request, hoechstens: int, zu_gross: HTTPException
) -> AsyncGenerator[bytes, None]:
    """Der Körper, begrenzt in Größe und Zeit. Gezählt wird beim Lesen, denn
    ``Content-Length`` kann fehlen oder lügen."""
    try:
        if int(request.headers.get("content-length", "0")) > hoechstens:
            raise zu_gross
    except ValueError:
        pass  # Unsinn oder tausende Ziffern: Dann zählt eben nur, was kommt.
    uhr = asyncio.get_running_loop().time
    schluss = uhr() + LESEN_GESAMT_S
    gelesen = 0
    async with aclosing(request.stream()) as strom:
        while True:
            try:
                async with asyncio.timeout_at(min(uhr() + LESEN_STILLE_S, schluss)):
                    stueck = await anext(strom, None)
            except TimeoutError:
                raise _abgebrochen() from None
            if stueck is None:
                return
            gelesen += len(stueck)
            if gelesen > hoechstens:
                raise zu_gross
            yield stueck


async def _formular(request: Request) -> FormData:
    """Liest den Körper, höchstens ``MAX_BYTES``. Schließen muss der Aufrufer; bei
    einem Fehler hat der Parser seine Dateien schon geschlossen."""
    zu_gross = _fehler(
        413, "zu_gross", "Das sind zu viele Daten auf einmal. Bitte weniger Fotos schicken."
    )
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise _unlesbar()

    async def begrenzt() -> AsyncGenerator[bytes, None]:
        async with aclosing(_strom(request, MAX_BYTES, zu_gross)) as strom:
            async for stueck in strom:
                yield stueck
        # Ohne Schlussgrenze fehlt das Ende. Der Parser verschluckte das letzte
        # Bild, und der Fahrer läse „angekommen“ für eins, das nicht da ist.
        if not leser.vollstaendig:
            raise MultiPartException("unvollständig")

    async with aclosing(begrenzt()) as strom:
        leser = _Leser(request.headers, strom, max_files=BILDER_JE_BEITRAG, max_fields=8)
        try:
            return await leser.parse()
        except MultiPartException:
            raise _unlesbar() from None
        except ClientDisconnect:
            raise _abgebrochen() from None


def _auswerten(formular: FormData) -> tuple[_Angaben, list[UploadFile]]:
    dateien: list[UploadFile] = []
    felder: dict[str, str] = {}
    for name, wert in formular.multi_items():
        if (name == "bilder") != isinstance(wert, UploadFile):
            # Ein Bild unter anderem Namen still wegzulassen hieße, es als
            # angekommen zu melden.
            raise _unlesbar()
        if isinstance(wert, UploadFile):
            dateien.append(wert)
        # Browser senden Umbrüche als CRLF, die Seite zählt sie als ein Zeichen.
        # NUL nimmt PostgreSQL nicht an.
        elif wert := wert.replace("\r\n", "\n").replace("\x00", "").strip():
            felder[name] = wert
    return _angaben(felder), dateien


def _angaben(felder: dict[str, str]) -> _Angaben:
    try:
        return _Angaben.model_validate(felder)
    except ValidationError as e:
        # ``from None``: Die Ausnahme trägt die Eingabe, also auch die Koordinate.
        ort = e.errors(include_input=False)[0]["loc"]
        meldung = _FELD_MELDUNG.get(ort[0] if ort else "", UNLESBAR)
        raise _fehler(422, "eingabe", meldung) from None


@public_router.post(
    "/beitraege", response_model=FotoAngenommen, status_code=201,
)
async def foto_hochladen(
    request: Request,
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    """Eine Sendung wird ein Beitrag. Bewusst ohne ``UploadFile``-Parameter:
    FastAPI läse sonst den ganzen Körper, bevor hier jemand den Link prüft."""
    ankunft = datetime.now(timezone.utc)
    link, seite = await _link(db, authorization)
    geraet, upload_id = _kennungen(request)
    # Vor allem anderen: Ging nur die Antwort verloren, sind die Fotos da, auch
    # wenn die Aktion inzwischen pausiert. Deshalb steht die Kennung im Kopf —
    # im Körper käme sie erst nach dem erneuten Hochladen zum Vorschein.
    schon = await foto.schon_da(db, link.id, upload_id)
    if schon is not None:
        return {"bilder": schon}
    grund = await foto.annahme(db, link, seite, datetime.now(timezone.utc))
    if grund is not None:
        raise abgelehnt(foto.Abgelehnt(grund))
    if await foto.ist_gesperrt(db, link, geraet):
        raise abgelehnt(foto.Abgelehnt("geraet_gesperrt"))

    with _platz(link.id):
        # Erst mit Platz: Wer nur warten muss, verbraucht dabei nichts.
        _sendung_zaehlen(
            request, link, geraet, was="foto", je_geraet=JE_GERAET, je_adresse=JE_ADRESSE
        )
        # Gibt die Verbindung zurück: Das Lesen kann im Mobilfunk Minuten dauern.
        await db.commit()
        formular = await _formular(request)
        try:
            # Erst jetzt, siehe ``foto.annehmen``: Daran hängt, wann das Foto
            # frühestens erscheint.
            jetzt = datetime.now(timezone.utc)
            angaben, dateien = _auswerten(formular)
            alter_s = angaben.alter_s
            if alter_s is not None:
                # Gemessen beim Absenden. Ohne die Dauer des Hochladens rutschte ein
                # Foto ohne GPS auf der Strecke um Kilometer nach vorn.
                alter_s += (jetzt - ankunft).total_seconds()
            async with _im_speicher:
                # Frisch geladen: Seit der ersten Prüfung kann der Link gesperrt sein.
                db.expire_all()
                link, seite = await _link(db, authorization)
                anzahl = await foto.annehmen(
                    db, link, seite,
                    geraet=geraet,
                    upload_id=upload_id,
                    bilder=[await d.read() for d in dateien],
                    text=angaben.text,
                    name=angaben.name,
                    alter_s=alter_s,
                    gps=None if angaben.lat is None else (angaben.lat, angaben.lon),
                    jetzt=jetzt,
                    zeit_von_hand=angaben.zeit_hand is not None,
                    ort_von_hand=angaben.ort_hand is not None,
                    ohne_telegram=angaben.pruefung_telegram != "1",
                )
        except foto.Abgelehnt as e:
            raise abgelehnt(e) from e
        finally:
            await formular.close()
    return {"bilder": anzahl}


# ── Öffentlich: Videos in Stücken ──────────────────────────────────────────

# 200 MB sind hundert Stücke zu 2 MB; dazu kommen Wiederholungen im Funkloch.
STUECKE_JE_GERAET = 600
STUECKE_JE_ADRESSE = 6000
# Der Browser fragt alle paar Sekunden, ob das Umwandeln fertig ist.
FRAGEN_JE_GERAET = 400
FRAGEN_JE_ADRESSE = 4000
# Umwandeln kostet Rechenzeit, auch wenn am Ende nichts angenommen wird.
VIDEOS_JE_GERAET = 10
VIDEOS_JE_ADRESSE = 60


class VideoStand(BaseModel):
    """``stand``: so viele Bytes liegen hier. Der Browser macht dort weiter."""

    stand: int


def _zahl(request: Request, kopf: str) -> int:
    wert = request.headers.get(kopf, "")
    if not re.fullmatch(r"[0-9]{1,12}", wert, re.ASCII):
        raise _unlesbar()
    return int(wert)


async def _video_sendung(
    request: Request, db: AsyncSession, authorization: str | None
) -> tuple[PublicTrackerFotoLink, PublicTracker, str, foto_video.Sendung, int | None]:
    link, seite = await _link(db, authorization)
    geraet, upload_id = _kennungen(request)
    s = foto_video.sendung(link, geraet, upload_id)
    schon = await foto_video.fertig(db, s)
    if schon is None:
        if not aktionsseite_video.an():
            raise _fehler(409, "ohne_video", "Hier gehen gerade nur Fotos.")
        grund = await foto.annahme(db, link, seite, datetime.now(timezone.utc))
        if grund is None and await foto.ist_gesperrt(db, link, geraet):
            grund = "geraet_gesperrt"
        if grund is not None:
            raise abgelehnt(foto.Abgelehnt(grund))
    return link, seite, geraet, s, schon


@public_router.put("/videos/stueck", response_model=VideoStand)
async def video_stueck(
    request: Request,
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    """Ein Stück ab ``X-Foto-Stelle``. Ein leeres Stück fragt nur nach dem Stand."""
    stelle, groesse = _zahl(request, "x-foto-stelle"), _zahl(request, "x-foto-groesse")
    link, seite, geraet, s, schon = await _video_sendung(request, db, authorization)
    if schon is not None or foto_video.auftrag(s) is not None:
        return {"stand": groesse}
    with _platz(link.id):
        _sendung_zaehlen(
            request, link, geraet, was="stueck",
            je_geraet=STUECKE_JE_GERAET, je_adresse=STUECKE_JE_ADRESSE,
        )
        if groesse > aktionsseite_video.MAX_DATEI:
            raise _fehler(413, "zu_gross", foto_video.ZU_GROSS)
        try:
            if not s.datei.exists():
                await foto_video.beginnen(db, link, seite, s, groesse, datetime.now(timezone.utc))
            # Gibt die Verbindung zurück, siehe ``foto_hochladen``.
            await db.commit()
            stueck = bytearray()
            try:
                async with aclosing(_strom(request, foto_video.MAX_STUECK, _unlesbar())) as strom:
                    async for teil in strom:
                        stueck += teil
            except ClientDisconnect:
                raise _abgebrochen() from None
            if stelle + len(stueck) > groesse:
                raise _unlesbar()
            return {"stand": await foto_video.anhaengen(s, stelle, bytes(stueck))}
        except foto.Abgelehnt as e:
            raise abgelehnt(e) from e


@public_router.post(
    "/videos/fertig", response_model=FotoAngenommen, status_code=201,
    responses={202: {"model": VideoStand}},
)
async def video_fertig(
    request: Request,
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    """Macht aus dem hochgeladenen Video einen Beitrag. 202 heißt: noch nicht. Ist
    ``stand`` kleiner als das Video, fehlt etwas, sonst wird es umgewandelt, und
    der Browser fragt mit derselben Anfrage nach."""
    groesse = _zahl(request, "x-foto-groesse")
    link, seite, geraet, s, schon = await _video_sendung(request, db, authorization)
    if schon is not None:
        return {"bilder": schon}
    _sendung_zaehlen(
        request, link, geraet, was="frage",
        je_geraet=FRAGEN_JE_GERAET, je_adresse=FRAGEN_JE_ADRESSE,
    )
    in_arbeit = _antwort_202({"stand": groesse})
    try:
        auftrag = foto_video.auftrag(s)
        if auftrag is not None:
            if auftrag.done():
                foto_video.ergebnis(s)
                # Gelungen, seit oben nachgesehen wurde.
                return {"bilder": await foto_video.fertig(db, s) or 1}
            return in_arbeit
        da = foto_video.stand(s)
        if da != groesse or not da:
            return _antwort_202({"stand": da})
        jetzt = datetime.now(timezone.utc)
        roh = bytearray()
        try:
            async with aclosing(_strom(request, 16 * 1024, _unlesbar())) as strom:
                async for teil in strom:
                    roh += teil
            felder = json.loads(roh or b"{}")
            # Halbe Ersatzzeichen (\\ud800) nimmt PostgreSQL nicht an.
            json.dumps(felder, ensure_ascii=False).encode()
        except ClientDisconnect:
            raise _abgebrochen() from None
        except ValueError:
            raise _unlesbar() from None
        if not isinstance(felder, dict) or not all(isinstance(w, str) for w in felder.values()):
            raise _unlesbar()
        angaben = _angaben({k: w for k, v in felder.items() if (w := v.strip())})
        _sendung_zaehlen(
            request, link, geraet, was="video",
            je_geraet=VIDEOS_JE_GERAET, je_adresse=VIDEOS_JE_ADRESSE,
        )
        await foto_video.umwandeln_lassen(
            db, link, seite, s,
            text=angaben.text,
            name=angaben.name,
            alter_s=angaben.alter_s,
            gps=None if angaben.lat is None else (angaben.lat, angaben.lon),
            zeit_von_hand=angaben.zeit_hand is not None,
            ort_von_hand=angaben.ort_hand is not None,
            ohne_telegram=angaben.pruefung_telegram != "1",
            jetzt=jetzt,
        )
        return in_arbeit
    except foto.Abgelehnt as e:
        raise abgelehnt(e) from e


def _antwort_202(inhalt: dict) -> JSONResponse:
    return JSONResponse(inhalt, status_code=202)
