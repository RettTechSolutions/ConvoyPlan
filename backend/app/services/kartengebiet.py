"""Kartengebiet je Organisation: in welchen Ländern sie planen darf.

Der Graph bleibt, wie er ist — GraphHopper lädt die ganze Region, die der
Betreiber gewählt hat. Gesperrt wird **je Organisation**: Auf dem
Hosting-Server ist eine große Region ein Kostenfaktor (Import, Speicher), den
nicht jede Organisation mitbucht. Der Superadmin schaltet deshalb Länder frei.

**Keine Zeile heißt Standard der Betriebsart** (``standard``): auf dem
Hosting-Server Deutschland, selbst gehostet die ganze Region — wie bei den
Modulen (``org_module.py``), mit einem Unterschied: Die Migration (``0079``)
schreibt für Bestandsorganisationen **nichts**. So entschieden: Auch wer schon
auf dem Hosting-Server plant, ist nach dem Update auf Deutschland beschränkt.
Demo-Organisationen haben die ganze Region, sie sind zum Zeigen da.

Durchgesetzt wird **streng**, an Punkten *und* Strecke:

- Jeder Punkt einer Routenberechnung (Start, Ziel, Wegpunkte) muss im Gebiet
  liegen, sonst 422 mit dem Namen des Punkts (``api/routes/routing.py``).
- Die Route selbst darf das Gebiet nicht verlassen: ``routing._payload``
  hängt das Gebiet als Fläche ins Custom Model und setzt die Priorität
  außerhalb auf 0. Folge, bewusst so gewählt: Freiburg→Konstanz fährt um die
  Schweiz herum, und nah an der Grenze kann es keine Route geben. Die 422
  sagt dann, dass es am Kartengebiet liegt.
- Wegpunkte, Start und Ziel werden schon beim Setzen geprüft
  (``api/routes/convoys.py``), damit niemand erst bei der Berechnung erfährt,
  dass sein Ziel nicht geht.
- Die Adresssuche (``api/routes/geocoding.py``) zeigt nur Treffer im Gebiet
  und sagt, wie viele sie weggelassen hat.

Nicht gesperrt wird das Live-Tracking: ein Fahrzeug, das sich verfährt, soll
gerade dann auf der Karte bleiben.

**Umrisse** kommen aus dem Geofabrik-Index (dieselbe Quelle wie die
Kartenmaske) und werden vereinfacht in ``kartengebiet_umrisse`` abgelegt. Die
Prüfung bei der Berechnung darf nicht an Geofabriks Erreichbarkeit hängen —
fehlt ein Umriss und ist Geofabrik nicht zu erreichen, antwortet die
Berechnung 503 (lieber keine Route als eine ungeprüfte), das Setzen eines
Wegpunkts lässt dagegen durch: verbindlich ist die Berechnung.

Toleranzen: Geofabrik schneidet Länder mit einem Puffer über die Grenze
hinaus. Gespeichert wird mit ``SPEICHER_TOLERANZ`` vereinfacht, geprüft gegen
das um ``PRUEF_PUFFER`` geweitete Gebiet, und die Routingfläche ist noch
etwas weiter (``ROUTING_PUFFER``) — ein Punkt, der die Prüfung besteht, liegt
damit sicher in der Fläche, die GraphHopper bekommt.

Die Regel (``gilt``), die Länderliste (``laender_im_index``) und die
Geometrie (``gebiet_bauen``) stehen ohne Datenbank und werden von
``tests/test_kartengebiet.py`` so geprüft.
"""
from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Iterable

from shapely import prepared
from shapely.errors import ShapelyError
from shapely.geometry import MultiPolygon, Point, Polygon, mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.kartengebiet import KartengebietUmriss, OrganizationKartengebiet
from app.models.organization import Organization
from app.services import betriebsart

logger = logging.getLogger(__name__)

DEUTSCHLAND = "europe/germany"
STANDARD_HOSTING: tuple[str, ...] = (DEUTSCHLAND,)

# Grad; 0,005° ≈ 500 m. Genug, um aus tausenden Stützpunkten einige hundert
# zu machen, ohne dass eine Grenzstadt herausfällt.
SPEICHER_TOLERANZ = 0.005
PRUEF_PUFFER = 0.01  # ≈ 1 km
ROUTING_PUFFER = 0.02  # ≈ 2 km, muss größer sein als PRUEF_PUFFER
ROUTING_TOLERANZ = 0.01
# Ab welchem Anteil seiner Fläche ein Land als Teil der geladenen Region gilt.
# Unter 15 % liegt in Europa nur der Pufferstreifen eines Nachbarn.
MIN_ANTEIL = 0.15

# Id der Fläche im Custom Model (``in_<id>``).
AREA_ID = "kartengebiet"

# Geofabrik nennt Länder englisch; die Oberfläche ist deutsch.
_DEUTSCHE_NAMEN = {
    "albania": "Albanien", "andorra": "Andorra", "austria": "Österreich",
    "belarus": "Belarus", "belgium": "Belgien",
    "bosnia-herzegovina": "Bosnien und Herzegowina", "bulgaria": "Bulgarien",
    "croatia": "Kroatien", "cyprus": "Zypern", "czech-republic": "Tschechien",
    "denmark": "Dänemark", "estonia": "Estland", "faroe-islands": "Färöer",
    "finland": "Finnland", "france": "Frankreich", "georgia": "Georgien",
    "germany": "Deutschland", "great-britain": "Großbritannien",
    "greece": "Griechenland", "hungary": "Ungarn", "iceland": "Island",
    "ireland-and-northern-ireland": "Irland und Nordirland", "isle-of-man": "Isle of Man",
    "italy": "Italien", "kosovo": "Kosovo", "latvia": "Lettland",
    "liechtenstein": "Liechtenstein", "lithuania": "Litauen", "luxembourg": "Luxemburg",
    "macedonia": "Nordmazedonien", "malta": "Malta", "moldova": "Moldau",
    "monaco": "Monaco", "montenegro": "Montenegro", "netherlands": "Niederlande",
    "norway": "Norwegen", "poland": "Polen", "portugal": "Portugal",
    "romania": "Rumänien", "russia": "Russland", "serbia": "Serbien",
    "slovakia": "Slowakei", "slovenia": "Slowenien", "spain": "Spanien",
    "sweden": "Schweden", "switzerland": "Schweiz", "turkey": "Türkei",
    "ukraine": "Ukraine",
}


def name_fuer(pfad: str, englisch: str | None = None) -> str:
    kurz = pfad.rsplit("/", 1)[-1]
    return _DEUTSCHE_NAMEN.get(kurz) or englisch or kurz.replace("-", " ").title()


# ── Regel ────────────────────────────────────────────────────────────────


def standard(art: str | None = None) -> tuple[str, ...] | None:
    """Was ohne Entscheidung des Betreibers gilt. None = ganze Region."""
    if (art or betriebsart.aktuell()) == betriebsart.HOSTING:
        return STANDARD_HOSTING
    return None


@dataclass(frozen=True)
class Entscheidung:
    """Eine Zeile aus ``organization_kartengebiete``: ``laender`` None = ganze Region."""

    laender: tuple[str, ...] | None


def gilt(
    gespeichert: Entscheidung | None, *, demo: bool = False, art: str | None = None
) -> tuple[str, ...] | None:
    """Die Regel: Demo die ganze Region, sonst die Entscheidung, sonst der Standard.

    Rückgabe ``None`` heißt uneingeschränkt, sonst die freigegebenen
    Geofabrik-Pfade, sortiert."""
    if demo:
        return None
    if gespeichert is not None:
        return None if gespeichert.laender is None else tuple(sorted(set(gespeichert.laender)))
    return standard(art)


async def fuer_orgs(
    db: AsyncSession, org_ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[str, ...] | None]:
    if not org_ids:
        return {}
    demo = dict(
        (
            await db.execute(
                select(Organization.id, Organization.is_demo).where(Organization.id.in_(org_ids))
            )
        ).all()
    )
    zeilen = {
        z.organization_id: Entscheidung(None if z.laender is None else tuple(z.laender))
        for z in (
            await db.execute(
                select(OrganizationKartengebiet).where(
                    OrganizationKartengebiet.organization_id.in_(org_ids)
                )
            )
        ).scalars()
    }
    art = betriebsart.aktuell()
    return {
        org_id: gilt(zeilen.get(org_id), demo=bool(demo.get(org_id)), art=art)
        for org_id in org_ids
    }


async def fuer_org(db: AsyncSession, org_id: uuid.UUID) -> tuple[str, ...] | None:
    """Freigegebene Länder der Organisation, None = ganze Region. Liest frisch."""
    return (await fuer_orgs(db, [org_id])).get(org_id, standard())


async def entschieden(db: AsyncSession, org_id: uuid.UUID) -> bool:
    return await db.get(OrganizationKartengebiet, org_id) is not None


async def setzen(
    db: AsyncSession,
    org_id: uuid.UUID,
    laender: Iterable[str] | None,
    actor_id: uuid.UUID | None = None,
) -> None:
    """Entscheidung des Betreibers schreiben (None = ganze Region). Committet nicht."""
    zeile = await db.get(OrganizationKartengebiet, org_id)
    if zeile is None:
        zeile = OrganizationKartengebiet(organization_id=org_id)
        db.add(zeile)
    zeile.laender = None if laender is None else sorted(set(laender))
    zeile.updated_by_id = actor_id


async def zuruecksetzen(db: AsyncSession, org_id: uuid.UUID) -> None:
    """Zurück auf den Standard der Betriebsart. Committet nicht."""
    zeile = await db.get(OrganizationKartengebiet, org_id)
    if zeile is not None:
        await db.delete(zeile)


# ── Länder aus dem Geofabrik-Index ───────────────────────────────────────


@dataclass(frozen=True)
class Land:
    pfad: str
    name: str
    geometrie: dict = field(repr=False, compare=False)


def laender_im_index(features: list[dict], pfad_aus_url) -> list[Land]:
    """Die Länder im Geofabrik-Index: direkte Kinder eines Kontinents.

    Zusammenfassungen wie ``europe/dach`` oder ``europe/alps`` sind ebenfalls
    Kinder eines Kontinents. Erkannt werden sie an ihren ISO-Codes
    (``iso3166-1:alpha2``): eine Zusammenfassung nennt mehrere, und jeder davon
    hat ein eigenes Land. Ein Eintrag mit mehreren Codes, von denen nicht jeder
    einzeln vorkommt (``israel-and-palestine``), ist ein Land.
    """
    props_by_id: dict[str, dict] = {}
    geom_by_id: dict[str, dict] = {}
    for f in features:
        props = f.get("properties") if isinstance(f, dict) else None
        if isinstance(props, dict) and isinstance(props.get("id"), str):
            props_by_id[props["id"]] = props
            if f.get("geometry"):
                geom_by_id[props["id"]] = f["geometry"]
    kontinente = {i for i, p in props_by_id.items() if not p.get("parent")}
    kinder = [
        p for i, p in props_by_id.items() if p.get("parent") in kontinente and i in geom_by_id
    ]

    def codes(p: dict) -> list[str]:
        c = p.get("iso3166-1:alpha2")
        return [x for x in c if isinstance(x, str)] if isinstance(c, list) else []

    mit_codes = any(codes(p) for p in kinder)
    einzeln = {codes(p)[0] for p in kinder if len(codes(p)) == 1}
    laender: list[Land] = []
    for p in kinder:
        c = codes(p)
        if mit_codes:
            if not c:
                continue
            if len(c) > 1 and all(x in einzeln for x in c):
                continue
        urls = p.get("urls")
        pbf = urls.get("pbf") if isinstance(urls, dict) else None
        pfad = pfad_aus_url(pbf) if isinstance(pbf, str) else ""
        if not pfad:
            continue
        laender.append(Land(pfad, name_fuer(pfad, p.get("name")), geom_by_id[p["id"]]))
    return sorted(laender, key=lambda land: land.name)


def _flaeche(geometrie: dict) -> BaseGeometry | None:
    try:
        g = shape(geometrie)
    except (ShapelyError, ValueError, AttributeError, KeyError, TypeError):
        return None
    if g.is_empty:
        return None
    if not g.is_valid:
        g = g.buffer(0)
    return None if g.is_empty else g


def auswaehlbar(laender: list[Land], region: list[dict]) -> list[Land]:
    """Länder, von denen mindestens ``MIN_ANTEIL`` in der geladenen Region liegt.

    Was außerhalb des Graphen liegt, freizuschalten, ergäbe nichts: Dort gibt es
    keine Straßen. Ein Nachbar, der nur mit dem Pufferstreifen des Extracts
    hineinragt, gehört ebenfalls nicht dazu."""
    teile = [g for g in (_flaeche(r) for r in region) if g is not None]
    if not teile:
        return []
    gesamt = prepared.prep(unary_union(teile))
    region_flaeche = unary_union(teile)
    out = []
    for land in laender:
        g = _flaeche(land.geometrie)
        if g is None or not gesamt.intersects(g):
            continue
        if g.intersection(region_flaeche).area >= MIN_ANTEIL * g.area:
            out.append(land)
    return out


def anteil_in_region(geometrie: dict, region: list[dict]) -> float:
    """Welcher Flächenanteil von ``geometrie`` in der Region liegt (0 bis 1).

    Für den Rastplatz-Import: Ein Land, das ganz in der Region liegt, darf die
    eigene Overpass-Instanz fragen (``rastplatz_osm.land_ganz_in_region``)."""
    g = _flaeche(geometrie)
    teile = [t for t in (_flaeche(r) for r in region) if t is not None]
    if g is None or not teile or g.area <= 0:
        return 0.0
    return g.intersection(unary_union(teile)).area / g.area


def speicherform(geometrie: dict) -> dict | None:
    """Vereinfachte, gültige GeoJSON-Geometrie zum Ablegen."""
    g = _flaeche(geometrie)
    if g is None:
        return None
    g = g.simplify(SPEICHER_TOLERANZ, preserve_topology=True)
    if not g.is_valid:
        g = g.buffer(0)
    return None if g.is_empty else mapping(g)


# ── Geometrie ────────────────────────────────────────────────────────────


def _polygone(g: BaseGeometry) -> list[Polygon]:
    if isinstance(g, Polygon):
        return [g]
    if isinstance(g, MultiPolygon):
        return list(g.geoms)
    return [p for p in getattr(g, "geoms", []) if isinstance(p, Polygon)]


def _multipolygon(g: BaseGeometry) -> dict:
    return {
        "type": "MultiPolygon",
        "coordinates": [mapping(orient(p))["coordinates"] for p in _polygone(g)],
    }


@dataclass
class Gebiet:
    pfade: tuple[str, ...]
    namen: tuple[str, ...]
    _pruefen: Any = field(repr=False)
    # GeoJSON-MultiPolygon für die Kartenmaske (ungepuffert).
    umriss: dict = field(repr=False)
    # Polygone (GeoJSON) für das Custom Model, gepuffert und gröber. Einzelne
    # Polygone statt eines MultiPolygons: das nimmt GraphHopper in ``areas``
    # in jeder Fassung an.
    routing: list[dict] = field(repr=False)

    def enthaelt(self, lat: float, lon: float) -> bool:
        return self._pruefen.contains(Point(lon, lat))

    def namen_text(self) -> str:
        return ", ".join(self.namen)


class KartengebietUnbekannt(Exception):
    """Ein Umriss ist weder gespeichert noch bei Geofabrik abrufbar."""


def gebiet_bauen(pfade: tuple[str, ...], umrisse: dict[str, tuple[str, dict]]) -> Gebiet:
    """Aus gespeicherten Umrissen (``{pfad: (name, geometrie)}``) das Gebiet."""
    fehlend = [p for p in pfade if p not in umrisse]
    if fehlend:
        raise KartengebietUnbekannt(", ".join(fehlend))
    teile = [g for g in (_flaeche(umrisse[p][1]) for p in pfade) if g is not None]
    if not teile:
        raise KartengebietUnbekannt(", ".join(pfade))
    flaeche = unary_union(teile)
    routing = flaeche.buffer(ROUTING_PUFFER).simplify(ROUTING_TOLERANZ, preserve_topology=True)
    if not routing.is_valid:
        routing = routing.buffer(0)
    return Gebiet(
        pfade=pfade,
        namen=tuple(sorted(umrisse[p][0] for p in pfade)),
        _pruefen=prepared.prep(flaeche.buffer(PRUEF_PUFFER)),
        umriss=_multipolygon(flaeche),
        routing=[mapping(orient(p)) for p in _polygone(routing)],
    )


# Je Länderkombination einmal je Prozess gebaut. Geleert, wenn Umrisse neu
# abgelegt werden (``vergessen``).
_cache: dict[tuple[str, ...], Gebiet] = {}


def vergessen() -> None:
    _cache.clear()


async def umrisse_ablegen(db: AsyncSession, laender: Iterable[Land]) -> None:
    """Umrisse speichern (Upsert). Committet nicht."""
    vorhanden = {
        u.pfad: u
        for u in (await db.execute(select(KartengebietUmriss))).scalars()
    }
    for land in laender:
        geom = speicherform(land.geometrie)
        if geom is None:
            continue
        zeile = vorhanden.get(land.pfad)
        if zeile is None:
            db.add(KartengebietUmriss(pfad=land.pfad, name=land.name, geometrie=geom))
        else:
            zeile.name = land.name
            zeile.geometrie = geom
    vergessen()


async def _nachladen(pfade: list[str]) -> None:
    """Fehlende Umrisse aus dem Geofabrik-Index holen und ablegen.

    In einer eigenen Sitzung: der Aufrufer ist mitten in einer Anfrage, und
    ein Commit hier schriebe dessen halbe Änderungen mit."""
    from app.database import AsyncSessionLocal
    from app.services import geofabrik

    try:
        geometrien = await geofabrik.region_outlines(pfade)
    except ConnectionError as exc:
        raise KartengebietUnbekannt(str(exc)) from exc
    englisch: dict[str, str] = {}
    try:
        for eintrag in await geofabrik.list_regions():
            englisch[geofabrik.path_from_pbf_url(eintrag.url)] = eintrag.name
    except ConnectionError:
        pass
    async with AsyncSessionLocal() as db:
        await umrisse_ablegen(
            db,
            [Land(p, name_fuer(p, englisch.get(p)), g) for p, g in geometrien.items()],
        )
        await db.commit()


async def gebiet(db: AsyncSession, pfade: tuple[str, ...]) -> Gebiet:
    """Das Gebiet zu den Pfaden; Umrisse aus der Datenbank, fehlende von Geofabrik."""
    treffer = _cache.get(pfade)
    if treffer is not None:
        return treffer

    async def laden() -> dict[str, tuple[str, dict]]:
        return {
            u.pfad: (u.name, u.geometrie)
            for u in (
                await db.execute(
                    select(KartengebietUmriss).where(KartengebietUmriss.pfad.in_(pfade))
                )
            ).scalars()
        }

    umrisse = await laden()
    fehlend = [p for p in pfade if p not in umrisse]
    if fehlend:
        await _nachladen(fehlend)
        umrisse = await laden()
    g = gebiet_bauen(pfade, umrisse)
    _cache[pfade] = g
    return g


async def gebiet_fuer_org(db: AsyncSession, org_id: uuid.UUID) -> Gebiet | None:
    """None = uneingeschränkt. Wirft ``KartengebietUnbekannt``."""
    pfade = await fuer_org(db, org_id)
    if pfade is None:
        return None
    return await gebiet(db, pfade)


def ausserhalb(g: Gebiet, punkte: Iterable[tuple[str, float, float]]) -> list[str]:
    """Bezeichnungen der Punkte (``(bezeichnung, lat, lon)``) außerhalb des Gebiets."""
    return [name for name, lat, lon in punkte if not g.enthaelt(lat, lon)]


def treffer_filtern(g: Gebiet, treffer: list[dict]) -> tuple[list[dict], int]:
    """Adresstreffer (``lat``/``lon``) im Gebiet behalten; zweiter Wert: wie
    viele außerhalb lagen. Ein Treffer ohne Koordinate fällt mit heraus."""
    drin = []
    for t in treffer:
        lat, lon = t.get("lat"), t.get("lon")
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and g.enthaelt(lat, lon):
            drin.append(t)
    return drin, len(treffer) - len(drin)


# Ab welchem Anteil ihrer Fläche eine Leitstelle zum Kartengebiet gehört. Eine
# bloße Berührung reicht nicht: Geofabrik schneidet Länder mit einem Puffer über
# die Grenze, und der Nachbar jenseits (Salzburg für Bayern) stünde sonst mit da.
LEITSTELLE_MIN_ANTEIL = 0.2


def leitstellen_filter(g: Gebiet, org_id: uuid.UUID):
    """SQL-Bedingung für die Leitstellen-Liste einer Organisation.

    Sichtbar bleibt, was der Organisation selbst gehört (auch eine eigene
    Leitstelle im Nachbarland — die hat sie bewusst angelegt), was kein Gebiet
    hat (dazu lässt sich nichts sagen) und was zu ``LEITSTELLE_MIN_ANTEIL`` im
    Gebiet liegt."""
    from sqlalchemy import func, literal, or_

    from app.models.leitstelle import Leitstelle

    flaeche = func.ST_SetSRID(func.ST_GeomFromGeoJSON(literal(json.dumps(g.umriss))), 4326)
    return or_(
        Leitstelle.org_id == org_id,
        Leitstelle.geometry.is_(None),
        func.ST_Intersects(Leitstelle.geometry, flaeche)
        & (
            func.ST_Area(func.ST_Intersection(func.ST_MakeValid(Leitstelle.geometry), flaeche))
            >= LEITSTELLE_MIN_ANTEIL * func.ST_Area(Leitstelle.geometry)
        ),
    )


def ausserhalb_text(bezeichnungen: list[str], g: Gebiet) -> str:
    if len(bezeichnungen) == 1:
        was = f"{bezeichnungen[0]} liegt"
    else:
        was = f"{', '.join(bezeichnungen)} liegen"
    return (
        f"{was} außerhalb des Kartengebiets dieser Organisation "
        f"(freigegeben: {g.namen_text()}). Weitere Länder schaltet der Betreiber "
        "dieser Instanz frei."
    )
