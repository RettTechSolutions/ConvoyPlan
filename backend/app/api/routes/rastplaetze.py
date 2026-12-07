"""Rastplätze für Großfahrzeuge im Superadmin-Portal.

Gepflegt wird nur auf dem Hosting-Server (Anlegen, Ändern, Löschen, Import);
hinaus geht der Bestand erst als veröffentlichter, signierter Stand
(`services/datensaetze.py`, Datensatz `rastplaetze`). Eine selbst gehostete
Instanz sieht ihren Spiegel nur lesend und kann den Abgleich anstoßen
(`services/rastplatz_abgleich.py`) — eine lokale Änderung überschriebe der
nächste Stand ohnehin.
"""
import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_superadmin
from app.database import get_db
from app.models.rastplatz import Rastplatz
from app.models.user import User
from app.schemas.rastplatz import RastplatzDaten, RastplatzResponse
from app.services import audit, betriebsart
from app.services import rastplatz_abgleich as abgleich
from app.services import rastplatz_osm as osm
from app.services import rastplatz_osm_auftrag as osm_auftrag
from app.services import rastplatz_sid as sid
from app.services import rastplatz_sid_lauf as sid_lauf
from app.services.fuel import haversine_m

router = APIRouter(prefix="/admin/rastplaetze", tags=["admin"])

# Beim Import gilt ein Punkt so nah an einem vorhandenen als derselbe Rastplatz.
DUPLIKAT_M = 150.0
IMPORT_MAX = 5000


class Uebersicht(BaseModel):
    pflege: bool  # True auf dem Hosting-Server
    eintraege: list[RastplatzResponse]
    abgleich: dict | None = None  # nur selbst gehostet
    abgleich_aktiv: bool = False


async def _uebersicht(db: AsyncSession) -> Uebersicht:
    zeilen = (await db.execute(select(Rastplatz).order_by(Rastplatz.name))).scalars().all()
    if any(r.quelle_sid for r in zeilen) and not await abgleich.sid_erlaubt(db):
        zeilen = [r for r in zeilen if not r.quelle_sid]
    hosting = betriebsart.ist_hosting()
    return Uebersicht(
        pflege=hosting,
        eintraege=[RastplatzResponse.model_validate(r) for r in zeilen],
        abgleich=None if hosting else await abgleich.letztes_ergebnis(db),
        abgleich_aktiv=False if hosting else abgleich.ist_aktiv(),
    )


def _nur_pflege() -> None:
    if not betriebsart.ist_hosting():
        raise HTTPException(status_code=409, detail="Rastplätze werden auf dem zentralen Server gepflegt.")


async def _protokoll(db, request, current: User, aktion: str, ziel: str | None, detail: dict) -> None:
    await audit.record(db, audit.RASTPLATZ_GEAENDERT, request=request, actor_id=current.id,
                       actor_email=current.email, target_type="rastplatz", target_id=ziel,
                       detail={"aktion": aktion, **detail})


@router.get("", response_model=Uebersicht)
async def liste(db: AsyncSession = Depends(get_db), _: User = Depends(require_superadmin)):
    return await _uebersicht(db)


@router.post("", response_model=RastplatzResponse, status_code=201)
async def anlegen(data: RastplatzDaten, request: Request,
                  db: AsyncSession = Depends(get_db), current: User = Depends(require_superadmin)):
    _nur_pflege()
    r = Rastplatz(**data.model_dump())
    db.add(r)
    await db.flush()
    await _protokoll(db, request, current, "angelegt", str(r.id), {"name": r.name})
    await db.commit()
    await db.refresh(r)
    return RastplatzResponse.model_validate(r)


@router.put("/{rastplatz_id}", response_model=RastplatzResponse)
async def aendern(rastplatz_id: uuid.UUID, data: RastplatzDaten, request: Request,
                  db: AsyncSession = Depends(get_db), current: User = Depends(require_superadmin)):
    _nur_pflege()
    r = await db.get(Rastplatz, rastplatz_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Rastplatz nicht gefunden")
    for k, v in data.model_dump().items():
        setattr(r, k, v)
    await _protokoll(db, request, current, "geaendert", str(r.id), {"name": r.name})
    await db.commit()
    await db.refresh(r)
    return RastplatzResponse.model_validate(r)


@router.delete("/{rastplatz_id}", status_code=204)
async def loeschen(rastplatz_id: uuid.UUID, request: Request,
                   db: AsyncSession = Depends(get_db), current: User = Depends(require_superadmin)):
    _nur_pflege()
    r = await db.get(Rastplatz, rastplatz_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Rastplatz nicht gefunden")
    await _protokoll(db, request, current, "geloescht", str(r.id), {"name": r.name})
    await db.delete(r)
    await db.commit()


# ── Import (GeoJSON) ─────────────────────────────────────────────────────


class ImportAnfrage(BaseModel):
    type: str = "FeatureCollection"
    features: list[dict] = Field(max_length=IMPORT_MAX)


class ImportErgebnis(BaseModel):
    angelegt: int
    doppelt: list[str]
    ungueltig: list[str]


_OSM_ART = {"services": "rastanlage", "rest_area": "parkplatz"}


def eintrag_aus_feature(f: dict) -> RastplatzDaten:
    """Ein GeoJSON-Punkt; Eigenschaften in unseren Namen oder als OSM-Tags (Overpass-Export)."""
    geo = f.get("geometry") or {}
    if geo.get("type") != "Point":
        raise ValueError("kein Punkt")
    lon, lat = geo["coordinates"][:2]
    p = f.get("properties") or {}
    tags = p.get("tags") if isinstance(p.get("tags"), dict) else p

    def zahl(*schluessel):
        for s in schluessel:
            v = p.get(s, tags.get(s))
            if v not in (None, ""):
                return int(float(v))
        return None

    art = p.get("art") or _OSM_ART.get(tags.get("highway", "")) or "parkplatz"
    versorgung = p.get("versorgung")
    if versorgung is None:
        versorgung = [x for x, tag in (("tanken", "fuel"), ("wc", "toilets"), ("dusche", "shower")) if tags.get(tag) == "yes"]
    return RastplatzDaten(
        name=p.get("name") or tags.get("name") or "",
        lat=lat, lon=lon, art=art,
        stellplaetze_lkw=zahl("stellplaetze_lkw", "capacity:hgv"),
        max_laenge_m=p.get("max_laenge_m"),
        fahrtrichtung_grad=p.get("fahrtrichtung_grad"),
        richtung=p.get("richtung"),
        versorgung=versorgung,
        hinweis=p.get("hinweis"),
    )


_OSM_ID = re.compile(r"^(node|way|relation)/\d+$")


def osm_kennung(f: dict) -> str | None:
    p = f.get("properties") or {}
    for wert in (p.get("@id"), p.get("id"), f.get("id")):
        if isinstance(wert, str) and _OSM_ID.match(wert):
            return wert
    return None


@router.post("/import", response_model=ImportErgebnis)
async def importieren(data: ImportAnfrage, request: Request,
                      db: AsyncSession = Depends(get_db), current: User = Depends(require_superadmin)):
    """Punkte anlegen; was näher als `DUPLIKAT_M` an einem vorhandenen liegt, wird
    ausgelassen. Ein Import ist damit wiederholbar und überschreibt nichts."""
    _nur_pflege()
    zeilen = (await db.execute(select(Rastplatz))).scalars().all()
    vorhanden = [(r.lat, r.lon) for r in zeilen]
    refs = {r.osm_ref for r in zeilen if r.osm_ref}
    angelegt, doppelt, ungueltig = 0, [], []
    for i, f in enumerate(data.features):
        try:
            e = eintrag_aus_feature(f)
        except (ValidationError, ValueError, KeyError, TypeError, IndexError):
            name = ((f.get("properties") or {}).get("name") if isinstance(f, dict) else None) or f"#{i + 1}"
            ungueltig.append(str(name)[:80])
            continue
        ref = osm_kennung(f)
        if ref in refs or any(haversine_m(e.lon, e.lat, lon, lat) < DUPLIKAT_M for lat, lon in vorhanden):
            doppelt.append(e.name)
            continue
        r = Rastplatz(**e.model_dump())
        if ref:
            # Aus einem OSM-Export (Overpass Turbo: `@id`): Quelle nennen (ODbL). Ohne Land
            # entfernt ihn ein späterer Import nie, aktualisiert ihn aber über die Kennung.
            r.quelle, r.osm_ref, r.osm_hash = "osm", ref, osm.inhalt_hash(e)
            refs.add(ref)
        db.add(r)
        vorhanden.append((e.lat, e.lon))
        angelegt += 1
    if angelegt:
        await _protokoll(db, request, current, "importiert", None, {"angelegt": angelegt})
    await db.commit()
    return ImportErgebnis(angelegt=angelegt, doppelt=doppelt[:200], ungueltig=ungueltig[:200])


# ── Selbst gehostet: Abgleich ────────────────────────────────────────────


@router.post("/abgleich", response_model=Uebersicht)
async def abgleich_starten(db: AsyncSession = Depends(get_db), _: User = Depends(require_superadmin)):
    """„Jetzt abgleichen": den signierten Stand holen und übernehmen."""
    if betriebsart.ist_hosting() or not abgleich.ist_aktiv():
        raise HTTPException(status_code=409, detail="Kein Abgleich: kein zentraler Server eingestellt oder dies ist er selbst")
    await abgleich.abgleichen(db)
    return await _uebersicht(db)


# ── Import aus OpenStreetMap (Hosting-Server) ────────────────────────────


class OsmAnfrage(BaseModel):
    land: str = Field(pattern=r"^[A-Z]{2}$")


class Land(BaseModel):
    code: str
    name: str


@router.get("/osm/laender", response_model=list[Land])
async def osm_laender(_: User = Depends(require_superadmin)):
    return [Land(code=c, name=n) for c, n in osm.LAENDER.items()]


def _land(data: OsmAnfrage) -> str:
    if data.land not in osm.LAENDER:
        raise HTTPException(status_code=422, detail=f"Land {data.land} wird nicht unterstützt")
    return data.land


def _besetzt(exc: osm_auftrag.AuftragBesetzt) -> HTTPException:
    a = exc.auftrag
    was = "die Vorschau" if a.get("art") == "vorschau" else "die Übernahme"
    if a.get("quelle") == "sid":
        wofuer = "aus dem Stellplatz-Informationsdienst"
    else:
        wofuer = f"für {osm.LAENDER.get(a.get('land'), a.get('land'))}"
    return HTTPException(status_code=409, detail=f"Es läuft schon {was} {wofuer}. Bitte warten, bis sie fertig ist.")


@router.get("/osm/auftrag")
async def osm_auftrag_stand(db: AsyncSession = Depends(get_db), _: User = Depends(require_superadmin)) -> dict | None:
    """Der letzte Import-Auftrag (läuft, fertig oder Fehler) — das Portal fragt ihn ab.

    Gilt für OSM und SID (`quelle`; fehlt bei Aufträgen von vorher = OSM): es läuft
    höchstens einer, beide schreiben in dieselbe Tabelle."""
    return await osm_auftrag.aktuell(db)


@router.post("/osm/vorschau", status_code=202)
async def osm_vorschau(data: OsmAnfrage, db: AsyncSession = Depends(get_db),
                       _: User = Depends(require_superadmin)) -> dict:
    """Vorschau starten: was ein Import jetzt ändern würde — ohne etwas zu schreiben.

    Antwortet sofort mit dem Auftrag; das Ergebnis steht danach unter `GET …/osm/auftrag`.
    """
    _nur_pflege()
    try:
        return await osm_auftrag.starten(db, "vorschau", _land(data))
    except osm_auftrag.AuftragBesetzt as exc:
        raise _besetzt(exc) from exc


@router.post("/osm/uebernehmen", status_code=202)
async def osm_uebernehmen(data: OsmAnfrage, request: Request,
                          db: AsyncSession = Depends(get_db), current: User = Depends(require_superadmin)) -> dict:
    """Den Import starten. Der Server rechnet den Plan selbst neu; der Client entscheidet nichts."""
    _nur_pflege()
    land = _land(data)
    # Adresse und Browser kennt nur diese Anfrage; das Ergebnis erst der Auftrag.
    await _protokoll(db, request, current, "osm_import_gestartet", None, {"land": land})
    await db.commit()
    actor_id, actor_email = current.id, current.email

    async def protokollieren(adb: AsyncSession, ergebnis: dict) -> None:
        await audit.record(adb, audit.RASTPLATZ_GEAENDERT, actor_id=actor_id, actor_email=actor_email,
                           target_type="rastplatz", detail={
                               "aktion": "osm_import", "land": land, "neu": ergebnis["neu"]["anzahl"],
                               "aktualisiert": ergebnis["aktualisiert"]["anzahl"],
                               "entfernt": ergebnis["entfernt"]["anzahl"]})
        await adb.commit()

    try:
        return await osm_auftrag.starten(db, "uebernehmen", land, protokollieren)
    except osm_auftrag.AuftragBesetzt as exc:
        raise _besetzt(exc) from exc


# ── Import aus dem Stellplatz-Informationsdienst (Hosting-Server) ────────


class SidStand(BaseModel):
    eingerichtet: bool  # SID_STATISCH_URL gesetzt
    freigegeben: bool
    eigene: int  # Einträge, die ganz aus dem SID stammen
    angehaengt: int  # Einträge mit angehängtem SID-Teil
    quelle: str = sid.QUELLE_TEXT
    hinweis: str = sid.HINWEIS_QUALITAET


class SidFreigabe(BaseModel):
    freigegeben: bool


async def _sid_stand(db: AsyncSession) -> SidStand:
    zeilen = (await db.execute(select(Rastplatz.sid_hash).where(Rastplatz.sid_ref.is_not(None)))).scalars().all()
    eigene = sum(1 for h in zeilen if h is not None)
    return SidStand(eingerichtet=sid_lauf.eingerichtet(), freigegeben=await sid_lauf.freigegeben(db),
                    eigene=eigene, angehaengt=len(zeilen) - eigene)


@router.get("/sid", response_model=SidStand)
async def sid_stand(db: AsyncSession = Depends(get_db), _: User = Depends(require_superadmin)):
    _nur_pflege()
    return await _sid_stand(db)


def _sid_eingerichtet() -> None:
    _nur_pflege()
    if not sid_lauf.eingerichtet():
        raise HTTPException(status_code=409, detail="Kein SID-Abonnement eingetragen (SID_STATISCH_URL).")


@router.post("/sid/vorschau", status_code=202)
async def sid_vorschau(db: AsyncSession = Depends(get_db), _: User = Depends(require_superadmin)) -> dict:
    """Vorschau starten; das Ergebnis steht danach unter `GET …/osm/auftrag` (`quelle: sid`)."""
    _sid_eingerichtet()
    try:
        return await osm_auftrag.starten(db, "vorschau", "DE", quelle="sid")
    except osm_auftrag.AuftragBesetzt as exc:
        raise _besetzt(exc) from exc


@router.post("/sid/uebernehmen", status_code=202)
async def sid_uebernehmen(request: Request, db: AsyncSession = Depends(get_db),
                          current: User = Depends(require_superadmin)) -> dict:
    """Den Import starten. Der Server holt den Stand und rechnet den Plan selbst neu."""
    _sid_eingerichtet()
    await _protokoll(db, request, current, "sid_import_gestartet", None, {})
    await db.commit()
    actor_id, actor_email = current.id, current.email

    async def protokollieren(adb: AsyncSession, ergebnis: dict) -> None:
        await audit.record(adb, audit.RASTPLATZ_GEAENDERT, actor_id=actor_id, actor_email=actor_email,
                           target_type="rastplatz", detail={
                               "aktion": "sid_import", "neu": ergebnis["neu"]["anzahl"],
                               "angehaengt": ergebnis["angehaengt"]["anzahl"],
                               "aktualisiert": ergebnis["aktualisiert"]["anzahl"],
                               "entfernt": ergebnis["entfernt"]["anzahl"]})
        await adb.commit()

    try:
        return await osm_auftrag.starten(db, "uebernehmen", "DE", protokollieren, quelle="sid")
    except osm_auftrag.AuftragBesetzt as exc:
        raise _besetzt(exc) from exc


@router.put("/sid/freigabe", response_model=SidStand)
async def sid_freigabe(data: SidFreigabe, request: Request, db: AsyncSession = Depends(get_db),
                       current: User = Depends(require_superadmin)):
    """SID-Daten in Datenstand und Empfehlung hinausgeben — oder zurückhalten."""
    _nur_pflege()
    await sid_lauf.freigeben(db, data.freigegeben)
    await _protokoll(db, request, current, "sid_freigegeben" if data.freigegeben else "sid_zurueckgehalten", None, {})
    await db.commit()
    return await _sid_stand(db)


@router.post("/sid/entfernen", response_model=SidStand)
async def sid_entfernen(request: Request, db: AsyncSession = Depends(get_db),
                        current: User = Depends(require_superadmin)):
    """Alles aus dem SID zurücknehmen und die Freigabe ausschalten."""
    _nur_pflege()
    # Nicht mitten in einen laufenden Import hinein.
    laufend = osm_auftrag.besetzt(await osm_auftrag.aktuell(db))
    if laufend is not None:
        raise _besetzt(osm_auftrag.AuftragBesetzt(laufend))
    ergebnis = await sid_lauf.alles_entfernen(db)
    await _protokoll(db, request, current, "sid_entfernt", None, ergebnis)
    await db.commit()
    return await _sid_stand(db)
