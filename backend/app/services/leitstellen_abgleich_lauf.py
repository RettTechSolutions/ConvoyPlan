"""Leitstellen-Abgleich ausführen: Katalog holen, Plan anwenden, Ergebnis merken.

Die Entscheidungen stehen in `leitstellen_abgleich.py`; hier nur Netz und
Datenbank. Gegenstelle ist `CENTRAL_URL` (der Hosting-Server), wie bei den
Meldungen (`feedback_weiterleitung.py`) — auf dem Hosting-Server selbst und ohne
`CENTRAL_URL` gibt es keinen Abgleich.

Mit dem Katalog gehen Instanzkennung und Lizenzschlüssel mit (`X-ConvoyPlan-Instanz`,
`X-ConvoyPlan-Lizenz`). Seit 2026-12 liefert der Hosting-Server **nur** mit gültiger,
gebundener Lizenz und laufendem Vertrag (`services/datenbezug.py`); ohne fragt diese
Instanz gar nicht erst. Bereits übernommene Leitstellen bleiben dann, wie sie sind.
"""
import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import mapping, shape
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.leitstelle import Leitstelle
from app.models.settings import SystemSetting
from app.services import betriebsart, datenstand
from app.services import leitstellen_abgleich as ab
from app.services import leitstellen_anpassung as anpassung

logger = logging.getLogger(__name__)

KATALOG_PFAD = "/api/leitstellen/katalog"
STAND_PFAD = "/api/daten/leitstellen/stand"
EINGANG_PFAD = "/api/leitstellen/eingang"
KOPF_INSTANZ = "X-ConvoyPlan-Instanz"
KOPF_LIZENZ = "X-ConvoyPlan-Lizenz"
ERGEBNIS_SCHLUESSEL = "leitstellen.abgleich"
TIMEOUT_SEKUNDEN = 60.0
ERSTER_LAUF_NACH_S = 300
INTERVALL_S = 24 * 3600
# Überschneidung ab diesem Anteil der kleineren Fläche gilt als Kollision —
# gemeinsame Grenzlinien und Digitalisierungsungenauigkeiten nicht.
KOLLISION_ANTEIL = 0.05

OFFEN, ABGELEHNT, ERLEDIGT = "offen", "abgelehnt", "erledigt"


class AbgleichFehler(Exception):
    pass


def _client() -> httpx.AsyncClient:
    """Eine Stelle für den Client — die Tests stellen hier den Hosting-Server."""
    return httpx.AsyncClient(timeout=TIMEOUT_SEKUNDEN)


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def basis() -> str | None:
    """Adresse des Hosting-Servers — oder None, wenn es keinen Abgleich gibt."""
    url = (settings.central_url or "").strip().rstrip("/")
    if not url or betriebsart.ist_hosting():
        return None
    if _host(url) and _host(url) == _host(settings.app_base_url or ""):
        return None
    return url


def ist_aktiv() -> bool:
    return basis() is not None


async def _kopfzeilen(db: AsyncSession) -> tuple[dict[str, str], bool]:
    from app.services.instance import aktuelle_lizenz, get_or_create_instance_id, get_saved_license_key

    instanz = await get_or_create_instance_id(db)
    kopf = {KOPF_INSTANZ: instanz}
    schluessel = settings.license_key or await get_saved_license_key(db)
    lizenziert = (await aktuelle_lizenz(db)).valid
    if schluessel and lizenziert:
        kopf[KOPF_LIZENZ] = schluessel.strip()
    return kopf, lizenziert


# ── Umwandlungen ─────────────────────────────────────────────────────────


def _geojson(geom) -> dict | None:
    if geom is None:
        return None
    try:
        return mapping(to_shape(geom))
    except Exception:
        return None


def inhalt_von(ls: Leitstelle) -> ab.Inhalt:
    return ab.Inhalt(
        name=ls.name,
        district_codes=ls.district_codes,
        geometry=json.loads(json.dumps(_geojson(ls.geometry))) if ls.geometry is not None else None,
        anrufgruppe=ls.anrufgruppe or "",
        zusatz_kanaele=list(ls.zusatz_kanaele or []),
    )


def _zeit(s: str) -> datetime:
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def eintrag_aus(d: dict) -> ab.ZentralEintrag:
    return ab.ZentralEintrag(
        zentral_id=uuid.UUID(str(d["zentral_id"])),
        aktualisiert_at=_zeit(d["aktualisiert_at"]),
        name=str(d["name"])[:100],
        district_codes=d.get("district_codes"),
        geometry=d.get("geometry"),
        anrufgruppe=None if d.get("anrufgruppe") is None else str(d["anrufgruppe"])[:50],
        zusatz_kanaele=d.get("zusatz_kanaele"),
    )


def _geometrie(geojson: dict | None):
    if not geojson:
        return None
    try:
        g = shape(geojson)
    except Exception:
        return None
    if g.is_empty or g.geom_type not in ("Polygon", "MultiPolygon"):
        return None
    return from_shape(g, srid=4326)


def _gebiet_setzen(ls: Leitstelle, z: ab.ZentralEintrag) -> None:
    ls.name = z.name
    ls.district_codes = z.district_codes
    ls.geometry = _geometrie(z.geometry)


def _funk_setzen(ls: Leitstelle, z: ab.ZentralEintrag) -> None:
    ls.anrufgruppe = z.anrufgruppe or ""
    ls.zusatz_kanaele = [
        {"name": str(k.get("name", "")), "kanal": str(k.get("kanal", ""))} for k in (z.zusatz_kanaele or [])
    ]


# ── Einreichungen ────────────────────────────────────────────────────────


async def _einreichungen_einlesen(db: AsyncSession, liste: list[dict]) -> None:
    """Stand der eigenen Einreichungen übernehmen, bevor geplant wird.

    Eine freigegebene *neue* Leitstelle steht ab jetzt im Katalog — sie wird mit
    dem lokalen Eintrag verknüpft, sonst legte der Plan sie ein zweites Mal an
    (und meldete sie als Kollision mit sich selbst). Eine freigegebene *Änderung*
    taucht nicht mehr auf: Der Vorschlag ist in die zentrale übernommen.
    """
    offene = {
        ls.id: ls
        for ls in (await db.execute(
            select(Leitstelle).where(Leitstelle.zentral_einreichung.in_([OFFEN, ABGELEHNT]))
        )).scalars().all()
    }
    gemeldet: set[uuid.UUID] = set()
    for e in liste:
        try:
            hid = uuid.UUID(str(e["herkunft_id"]))
        except (KeyError, ValueError):
            continue
        ls = offene.get(hid)
        if ls is None:
            continue
        gemeldet.add(hid)
        status = e.get("status")
        if status == "pending":
            ls.zentral_einreichung, ls.zentral_hinweis = OFFEN, None
        elif status == "rejected":
            ls.zentral_einreichung = ABGELEHNT
            ls.zentral_hinweis = (e.get("hinweis") or None) and str(e["hinweis"])[:500]
        elif status == "global" and e.get("zentral_id"):
            zid = uuid.UUID(str(e["zentral_id"]))
            belegt = (await db.execute(
                select(Leitstelle.id).where(Leitstelle.zentral_id == zid, Leitstelle.id != ls.id)
            )).first()
            if ls.zentral_id is None and not belegt:
                ls.zentral_id = zid
                ls.zentral_hash = None  # nie übernommen: nächster Schritt zieht den zentralen Stand
                ls.zentral_stand = None
            ls.zentral_einreichung, ls.zentral_hinweis = ERLEDIGT, None
    for hid, ls in offene.items():
        if hid not in gemeldet and ls.zentral_einreichung == OFFEN:
            ls.zentral_einreichung, ls.zentral_hinweis = ERLEDIGT, None
    await db.flush()


# ── Kollisionen ──────────────────────────────────────────────────────────


async def _kollisionen(db: AsyncSession, neue: list[ab.ZentralEintrag]) -> dict[uuid.UUID, list[str]]:
    """Je noch nicht verknüpftem zentralen Eintrag: lokale globale Leitstellen ohne
    Verknüpfung, deren Gebiet sich mit ihm überschneidet (Schlüssel oder Fläche)."""
    eigene = list((await db.execute(
        select(Leitstelle).where(Leitstelle.status == "global", Leitstelle.zentral_id.is_(None))
    )).scalars().all())
    if not eigene:
        return {}
    aus: dict[uuid.UUID, list[str]] = {}
    for z in neue:
        namen: list[str] = []
        codes = set(z.district_codes or [])
        for ls in eigene:
            if codes and codes & set(ls.district_codes or []):
                namen.append(ls.name)
        if z.geometry:
            zg = func.ST_SetSRID(func.ST_GeomFromGeoJSON(json.dumps(z.geometry)), 4326)
            schnitt = func.ST_Area(func.ST_Intersection(Leitstelle.geometry, zg))
            kleiner = func.least(func.ST_Area(Leitstelle.geometry), func.ST_Area(zg))
            treffer = (await db.execute(
                select(Leitstelle.name).where(
                    Leitstelle.status == "global",
                    Leitstelle.zentral_id.is_(None),
                    Leitstelle.geometry.isnot(None),
                    func.ST_Intersects(Leitstelle.geometry, zg),
                    schnitt > kleiner * KOLLISION_ANTEIL,
                )
            )).scalars().all()
            namen.extend(n for n in treffer if n not in namen)
        if namen:
            aus[z.zentral_id] = namen
    return aus


def ablehnung(antwort: httpx.Response) -> str:
    """Grund einer Ablehnung durch den Hosting-Server (services/datenbezug.py) als Text."""
    try:
        detail = antwort.json().get("detail")
    except Exception:
        detail = None
    if isinstance(detail, dict) and isinstance(detail.get("meldung"), str) and detail["meldung"]:
        return "Der zentrale Server lehnt ab: " + detail["meldung"][:300]
    if antwort.status_code == 429:
        return "Der zentrale Server lehnt ab: zu viele Abrufe, später erneut versuchen."
    return "Der zentrale Server nimmt die Lizenz nicht an."


# ── Lauf ─────────────────────────────────────────────────────────────────


async def katalog_holen(db: AsyncSession, client: httpx.AsyncClient | None = None) -> dict:
    url = basis()
    if url is None:
        raise AbgleichFehler("Kein zentraler Server eingestellt (CENTRAL_URL).")
    kopf, lizenziert = await _kopfzeilen(db)
    if not lizenziert or KOPF_LIZENZ not in kopf:
        # Seit 2026-12 gibt der Hosting-Server ohne gültige Lizenz nichts heraus;
        # fragen wäre nur ein abgelehnter Eintrag in seinem Protokoll.
        raise AbgleichFehler(
            "Der zentrale Leitstellen-Katalog steht nur Instanzen mit gültigem Lizenzschlüssel zur "
            "Verfügung. Lizenz unter System → Lizenz eintragen."
        )
    eigener = client is None
    client = client or _client()
    try:
        if datenstand.aktiv():
            daten = await _stand_holen(client, url, kopf)
            if daten is not None:
                return daten
        antwort = await _holen(client, url + KATALOG_PFAD, kopf)
    finally:
        if eigener:
            await client.aclose()
    if antwort.status_code == 404:
        raise AbgleichFehler("Der zentrale Server bietet noch keinen Leitstellen-Katalog an.")
    try:
        daten = antwort.json()
        assert isinstance(daten.get("leitstellen"), list)
    except Exception as exc:
        raise AbgleichFehler("Antwort des zentralen Servers nicht lesbar.") from exc
    return daten


async def _holen(client: httpx.AsyncClient, adresse: str, kopf: dict) -> httpx.Response:
    """GET mit den Ablehnungen des Hosting-Servers als AbgleichFehler; 404 gibt die Antwort zurück."""
    try:
        antwort = await client.get(adresse, headers=kopf)
    except httpx.HTTPError as exc:
        raise AbgleichFehler(f"Zentraler Server nicht erreichbar ({exc.__class__.__name__}).") from exc
    if antwort.status_code in (403, 429):
        raise AbgleichFehler(ablehnung(antwort))
    if antwort.status_code != 404 and not antwort.is_success:
        raise AbgleichFehler(f"Zentraler Server antwortet mit HTTP {antwort.status_code}.")
    return antwort


async def _stand_holen(client: httpx.AsyncClient, url: str, kopf: dict) -> dict | None:
    """Den signierten Stand holen und prüfen (services/datenstand.py).

    None, wenn der Hosting-Server ihn nicht anbietet (404: ältere Fassung oder
    noch nichts veröffentlicht) — dann gilt der Katalog. Ein Stand, der die
    Prüfung nicht besteht, ist ein Fehler: dann wird **nichts** übernommen, auch
    nicht ersatzweise der Katalog."""
    antwort = await _holen(client, url + STAND_PFAD, kopf)
    if antwort.status_code == 404:
        return None
    try:
        roh = antwort.json()
    except ValueError as exc:
        raise AbgleichFehler("Antwort des zentralen Servers nicht lesbar.") from exc
    try:
        stand = datenstand.annehmen(roh, "leitstellen", kopf[KOPF_INSTANZ])
    except datenstand.DatenstandFehler as exc:
        raise AbgleichFehler(f"Datenstand abgelehnt, nichts übernommen: {exc}.") from exc
    eintraege = stand.inhalt.get("eintraege")
    if not isinstance(eintraege, list):
        raise AbgleichFehler("Datenstand abgelehnt, nichts übernommen: keine Einträge.")
    return {"lizenziert": True, "leitstellen": eintraege, "einreichungen": roh.get("einreichungen") or [],
            "stand": stand.version}


async def abgleichen(
    db: AsyncSession,
    client: httpx.AsyncClient | None = None,
    erzwingen: set[uuid.UUID] | None = None,
) -> dict:
    """Ein Abgleich. Gibt das Ergebnis zurück und legt es ab (auch Fehler)."""
    jetzt = datetime.now(timezone.utc)
    try:
        daten = await katalog_holen(db, client)
    except AbgleichFehler as exc:
        ergebnis = {"zeit": jetzt.isoformat(), "fehler": str(exc)}
        await _merken(db, ergebnis)
        return ergebnis

    zentral: list[ab.ZentralEintrag] = []
    for d in daten["leitstellen"]:
        try:
            zentral.append(eintrag_aus(d))
        except (KeyError, ValueError, TypeError):
            logger.warning("Leitstellen-Katalog: unlesbarer Eintrag übersprungen")
    await _einreichungen_einlesen(db, daten.get("einreichungen") or [])

    verknuepft = list((await db.execute(
        select(Leitstelle).where(Leitstelle.zentral_id.isnot(None))
    )).scalars().all())
    nach_id = {ls.id: ls for ls in verknuepft}
    lokal = [
        ab.LokalEintrag(
            id=ls.id, name=ls.name, inhalt=inhalt_von(ls), zentral_id=ls.zentral_id,
            zentral_stand=ls.zentral_stand, zentral_hash=ls.zentral_hash,
        )
        for ls in verknuepft
    ]
    bekannt = {ls.zentral_id for ls in verknuepft}
    kollisionen = await _kollisionen(db, [z for z in zentral if z.zentral_id not in bekannt])
    plan = ab.planen(lokal, zentral, kollisionen, erzwingen)

    if plan.fehler:
        await db.rollback()
        ergebnis = {"zeit": jetzt.isoformat(), "fehler": plan.fehler}
        await _merken(db, ergebnis)
        return ergebnis

    mit_konflikt = {k.lokal_id for k in plan.von(ab.Konflikt)}
    for a in plan.von(ab.Neu):
        z = a.eintrag
        ls = Leitstelle(status="global", org_id=None, zentral_id=z.zentral_id, zentral_stand=z.aktualisiert_at,
                        anrufgruppe="", zusatz_kanaele=[])
        _gebiet_setzen(ls, z)
        if z.mit_funk:
            _funk_setzen(ls, z)
        ls.zentral_hash = ab.hash_von(inhalt_von(ls), z.mit_funk)
        anpassung.geaendert(ls)
        db.add(ls)
    for a in plan.von(ab.Aktualisieren):
        ls = nach_id[a.lokal_id]
        if a.gebiet:
            _gebiet_setzen(ls, a.eintrag)
        if a.funk:
            _funk_setzen(ls, a.eintrag)
        await db.flush()
        await db.refresh(ls)
        ls.zentral_hash = ab.neuer_hash(ls.zentral_hash, inhalt_von(ls), a.gebiet, a.funk)
        if a.lokal_id not in mit_konflikt:
            ls.zentral_stand = a.eintrag.aktualisiert_at
        anpassung.geaendert(ls)
    for a in plan.von(ab.Entfernen):
        await db.delete(nach_id[a.lokal_id])
    for a in plan.von(ab.Loesen):
        ls = nach_id[a.lokal_id]
        ls.zentral_id = ls.zentral_stand = ls.zentral_hash = None
    await db.commit()

    ergebnis = {
        "zeit": jetzt.isoformat(),
        "fehler": None,
        "lizenziert": bool(daten.get("lizenziert")),
        # Version des signierten Stands; None = Katalog ohne Signatur (älterer Hosting-Server).
        "stand": daten.get("stand"),
        "katalog": len(zentral),
        "neu": len(plan.von(ab.Neu)),
        "aktualisiert": len([a for a in plan.von(ab.Aktualisieren) if a.lokal_id not in mit_konflikt]),
        "entfernt": len(plan.von(ab.Entfernen)),
        "geloest": [nach_id[a.lokal_id].name for a in plan.von(ab.Loesen)],
        "unveraendert": plan.unveraendert,
        "konflikte": [
            {
                "id": str(k.lokal_id),
                "name": nach_id[k.lokal_id].name,
                "gruppen": list(k.gruppen),
                "zentral_name": k.eintrag.name,
                "zentral_stand": k.eintrag.aktualisiert_at.isoformat(),
            }
            for k in plan.von(ab.Konflikt)
        ],
        "kollisionen": [{"name": k.eintrag.name, "mit": list(k.mit)} for k in plan.von(ab.Kollision)],
    }
    await _merken(db, ergebnis)
    return ergebnis


async def _merken(db: AsyncSession, ergebnis: dict) -> None:
    row = await db.get(SystemSetting, ERGEBNIS_SCHLUESSEL)
    wert = json.dumps(ergebnis, ensure_ascii=False)
    if row is None:
        db.add(SystemSetting(key=ERGEBNIS_SCHLUESSEL, value=wert))
    else:
        row.value = wert
    await db.commit()


async def letztes_ergebnis(db: AsyncSession) -> dict | None:
    row = await db.get(SystemSetting, ERGEBNIS_SCHLUESSEL)
    if row is None or not row.value:
        return None
    try:
        return json.loads(row.value)
    except ValueError:
        return None


async def konflikt_behalten(db: AsyncSession, ls: Leitstelle) -> None:
    """Eigenen Stand behalten: Der gemeldete zentrale Stand gilt als gesehen.
    Ein späterer zentraler Stand meldet sich wieder."""
    ergebnis = await letztes_ergebnis(db) or {}
    for k in ergebnis.get("konflikte") or []:
        if k.get("id") == str(ls.id):
            ls.zentral_stand = _zeit(k["zentral_stand"])
            ergebnis["konflikte"] = [x for x in ergebnis["konflikte"] if x.get("id") != str(ls.id)]
            await db.commit()
            await _merken(db, ergebnis)
            return
    raise AbgleichFehler("Zu dieser Leitstelle ist kein Konflikt gemeldet.")


# ── Einreichen ───────────────────────────────────────────────────────────


async def einreichen(db: AsyncSession, ls: Leitstelle, client: httpx.AsyncClient | None = None) -> None:
    """Eine globale Leitstelle dieser Instanz beim Hersteller einreichen.

    Mit `zentral_id` ist es ein Änderungsvorschlag zum zentralen Eintrag, sonst
    eine neue Leitstelle. Wiederholbar: dieselbe Kennung ersetzt die offene.
    """
    from app.services.instance import get_or_create_instance_id

    url = basis()
    if url is None:
        raise AbgleichFehler("Kein zentraler Server eingestellt (CENTRAL_URL).")
    kopf, lizenziert = await _kopfzeilen(db)
    if not lizenziert or KOPF_LIZENZ not in kopf:
        raise AbgleichFehler("Einreichen ist nur mit gültiger Lizenz möglich.")
    nutzlast = {
        "instanz": await get_or_create_instance_id(db),
        "instanz_url": (settings.app_base_url or "")[:255] or None,
        "id": str(ls.id),
        "zentral_id": str(ls.zentral_id) if ls.zentral_id else None,
        "name": ls.name,
        "anrufgruppe": ls.anrufgruppe,
        "zusatz_kanaele": list(ls.zusatz_kanaele or []),
        "district_codes": ls.district_codes,
        "geometry": _geojson(ls.geometry),
    }
    eigener = client is None
    client = client or _client()
    try:
        antwort = await client.post(url + EINGANG_PFAD, json=nutzlast, headers=kopf)
    except httpx.HTTPError as exc:
        raise AbgleichFehler(f"Zentraler Server nicht erreichbar ({exc.__class__.__name__}).") from exc
    finally:
        if eigener:
            await client.aclose()
    if antwort.status_code in (403, 429):
        raise AbgleichFehler(ablehnung(antwort))
    if antwort.status_code == 404:
        raise AbgleichFehler("Der zentrale Server nimmt noch keine Leitstellen an.")
    if not antwort.is_success:
        detail = ""
        try:
            detail = str(antwort.json().get("detail", ""))[:200]
        except Exception:
            pass
        raise AbgleichFehler(f"Zentraler Server lehnt ab (HTTP {antwort.status_code}) {detail}".strip())
    ls.zentral_einreichung, ls.zentral_hinweis = OFFEN, None
    await db.commit()


async def abgleich_loop() -> None:
    """Hintergrundschleife: einmal kurz nach dem Start (frische Instanz!), dann täglich."""
    await asyncio.sleep(ERSTER_LAUF_NACH_S)
    while True:
        if ist_aktiv():
            try:
                async with AsyncSessionLocal() as db:
                    ergebnis = await abgleichen(db)
                if ergebnis.get("fehler"):
                    logger.info("Leitstellen-Abgleich: %s", ergebnis["fehler"])
            except Exception:
                logger.warning("Leitstellen-Abgleich gescheitert", exc_info=True)
        await asyncio.sleep(INTERVALL_S)
