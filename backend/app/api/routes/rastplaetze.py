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
from app.services import rastplatz_osm_lauf as osm_lauf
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


@router.post("/osm/vorschau")
async def osm_vorschau(data: OsmAnfrage, db: AsyncSession = Depends(get_db),
                       _: User = Depends(require_superadmin)) -> dict:
    """Was ein Import jetzt ändern würde — ohne etwas zu schreiben."""
    _nur_pflege()
    try:
        return await osm_lauf.vorschau(db, _land(data))
    except osm_lauf.ImportFehler as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/osm/uebernehmen")
async def osm_uebernehmen(data: OsmAnfrage, request: Request,
                          db: AsyncSession = Depends(get_db), current: User = Depends(require_superadmin)) -> dict:
    """Den Import ausführen. Der Server rechnet den Plan selbst neu; der Client entscheidet nichts."""
    _nur_pflege()
    land = _land(data)
    try:
        ergebnis = await osm_lauf.uebernehmen(db, land)
    except osm_lauf.ImportFehler as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    await _protokoll(db, request, current, "osm_import", None, {
        "land": land, "neu": ergebnis["neu"]["anzahl"], "aktualisiert": ergebnis["aktualisiert"]["anzahl"],
        "entfernt": ergebnis["entfernt"]["anzahl"],
    })
    await db.commit()
    return ergebnis
