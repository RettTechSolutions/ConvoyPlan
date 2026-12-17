"""Rastplätze aus OpenStreetMap übernehmen — Abfrage, Abbildung, Abgleich ohne Netz und Datenbank.

Nur auf dem Hosting-Server, je Land und auf Knopfdruck, erst als Vorschau
(`api/routes/rastplaetze.py`, Ausführung in `rastplatz_osm_lauf.py`). Die Regeln:

- **Was zählt**: `highway=services` (Rastanlage, Autohof), `highway=rest_area`
  (Parkplatz an der Autobahn) und `amenity=parking` mit `hgv=yes|designated` oder
  `capacity:hgv`. Nicht, was `hgv=no` oder `access=private|no` trägt.
- **Ein Ort, ein Eintrag.** Eine Rastanlage ist in OSM oft eine Fläche *und* ein
  Lkw-Parkplatz darin. Was näher als `NAH_M` beieinander liegt, wird ein Eintrag —
  der Ort mit dem höchsten Rang (Rastanlage vor Lkw-Parkplatz vor Parkplatz an der
  Autobahn), Stellplätze und Versorgung aus allen.
- **Hand schlägt Import.** Der Import merkt sich, was er geschrieben hat
  (`osm_hash`). Weicht ein Eintrag davon ab, hat ihn jemand bearbeitet (etwa die
  Fahrtrichtung nachgetragen, die OSM nicht kennt): er bleibt, wie er ist, und
  steht in der Vorschau unter „von Hand geändert".
- **Redaktion schlägt OSM.** Ein OSM-Ort näher als `NAH_M` an einem Eintrag der
  Redaktion wird nicht angelegt.
- **Entfernt wird nur, was sicher weg ist**: ein OSM-Eintrag desselben Landes, der
  im neuen Ergebnis fehlt und seit dem Import unverändert ist. Und nie, wenn das
  Ergebnis verdächtig klein ist (`MINDESTANTEIL` des Bestands) — eine halbe Antwort
  sähe sonst aus wie hundert abgerissene Rastplätze.

OSM-Daten stehen unter der ODbL: Wer sie weitergibt, nennt die Quelle (`quelle =
"osm"` geht mit dem Stand hinaus) und gibt die daraus abgeleitete Datenbank unter
derselben Lizenz weiter. Der Lizenzschutz des Datenstands hält deshalb für diese
Einträge nicht wie für die eigene Redaktion — siehe Plan.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field

from pydantic import ValidationError

from app.schemas.rastplatz import RastplatzDaten
from app.services.fuel import haversine_m

NAH_M = 150.0
MINDESTANTEIL = 0.5
# Overpass reserviert nach dem *angesagten* Timeout und weist eine schwere Abfrage
# unter Last zuerst ab (429/504). Ein ganzes Land mit `timeout:120` kam so im Betrieb
# nicht durch („HTTPStatusError"). Gefragt wird deshalb in Kacheln von `KACHEL_GRAD`,
# jede mit kurzem Timeout, nacheinander (`rastplatz_osm_lauf.holen`) — wie Brücken und
# Sperrungen entlang langer Routen.
QL_TIMEOUT_S = 60
KACHEL_GRAD = 3.0

# Länder, die importiert werden können (ISO 3166-1), mit Anzeigename.
LAENDER: dict[str, str] = {
    "DE": "Deutschland", "AT": "Österreich", "CH": "Schweiz", "NL": "Niederlande",
    "BE": "Belgien", "LU": "Luxemburg", "FR": "Frankreich", "DK": "Dänemark",
    "PL": "Polen", "CZ": "Tschechien", "IT": "Italien",
}

# Großzügiger Rahmen um das europäische Staatsgebiet (Süd, West, Nord, Ost). Er teilt
# nur die Abfrage auf; was zum Land gehört, sagt weiter die Fläche `area.land`.
# Nebenbei bleiben Überseegebiete draußen (die Relation von FR umfasst sie).
RAHMEN: dict[str, tuple[float, float, float, float]] = {
    "DE": (47.2, 5.8, 55.1, 15.1), "AT": (46.3, 9.5, 49.1, 17.2), "CH": (45.8, 5.9, 47.9, 10.5),
    "NL": (50.7, 3.3, 53.6, 7.3), "BE": (49.4, 2.5, 51.6, 6.5), "LU": (49.4, 5.7, 50.2, 6.6),
    "FR": (41.3, -5.2, 51.1, 9.6), "DK": (54.5, 8.0, 57.8, 15.2), "PL": (49.0, 14.1, 54.9, 24.2),
    "CZ": (48.5, 12.0, 51.1, 18.9), "IT": (35.4, 6.6, 47.1, 18.6),
}

_RANG = {"services": 0, "parking": 1, "rest_area": 2}
_FALLBACK_NAME = {"autohof": "Autohof", "rastanlage": "Rastanlage", "parkplatz": "Lkw-Parkplatz"}


Kachel = tuple[float, float, float, float]

# Ab diesem Anteil seiner Fläche gilt ein Land als ganz in der Kartenregion. Nicht 1:
# Umrisse aus dem Geofabrik-Index sind vereinfacht, und die einer Zusammenfassung
# (`europe/dach`) decken die ihrer Länder nicht auf den Meter.
LOKAL_ANTEIL = 0.99


def land_ganz_in_region(land: str, features: list[dict], region_pfade: list[str], pfad_aus_url) -> bool:
    """Darf der Import dieses Landes die eigene Overpass-Instanz fragen?

    Nur, wenn das Land (Umriss aus dem Geofabrik-Index, das Feature mit genau diesem
    ISO-Code) zu `LOKAL_ANTEIL` in der Region der Installation liegt. Sonst kennt die
    Instanz einen Teil des Landes nicht und antwortete dort mit leeren Kacheln — der
    Abgleich läse das als abgerissene Rastplätze. Im Zweifel nein: dann fragt der
    Import wie bisher nur öffentliche Server."""
    from app.services import kartengebiet

    if land not in LAENDER:
        return False
    pfade = set(region_pfade)
    land_geom = None
    region: list[dict] = []
    for f in features:
        props = f.get("properties") if isinstance(f, dict) else None
        geom = f.get("geometry") if isinstance(f, dict) else None
        if not isinstance(props, dict) or not isinstance(geom, dict):
            continue
        urls = props.get("urls")
        pbf = urls.get("pbf") if isinstance(urls, dict) else None
        if isinstance(pbf, str) and pfad_aus_url(pbf) in pfade:
            region.append(geom)
        if props.get("iso3166-1:alpha2") == [land] and land_geom is None:
            land_geom = geom
    if land_geom is None or not region:
        return False
    return kartengebiet.anteil_in_region(land_geom, region) >= LOKAL_ANTEIL


def kacheln(land: str) -> list[Kachel]:
    """Der Rahmen des Landes in Kacheln von höchstens `KACHEL_GRAD` (Süd, West, Nord, Ost)."""
    if land not in LAENDER:
        raise ValueError(f"Land {land!r} wird nicht unterstützt")
    s, w, n, o = RAHMEN[land]
    zeilen = max(1, math.ceil((n - s) / KACHEL_GRAD))
    spalten = max(1, math.ceil((o - w) / KACHEL_GRAD))
    dlat, dlon = (n - s) / zeilen, (o - w) / spalten
    return [
        (round(s + i * dlat, 4), round(w + j * dlon, 4), round(s + (i + 1) * dlat, 4), round(w + (j + 1) * dlon, 4))
        for i in range(zeilen) for j in range(spalten)
    ]


def abfrage(land: str, kachel: Kachel | None = None) -> str:
    """Overpass-QL für ein Land, wahlweise nur eine Kachel davon.

    `out center` liefert Flächen als Mittelpunkt."""
    if land not in LAENDER:
        raise ValueError(f"Land {land!r} wird nicht unterstützt")
    ort = "(area.land)"
    if kachel is not None:
        ort += "({},{},{},{})".format(*kachel)
    return (
        f'[out:json][timeout:{QL_TIMEOUT_S}];'
        f'area["ISO3166-1"="{land}"][admin_level=2]->.land;'
        '('
        f'nwr["highway"~"^(services|rest_area)$"]{ort};'
        f'nwr["amenity"="parking"]["hgv"~"^(yes|designated)$"]{ort};'
        f'nwr["amenity"="parking"]["capacity:hgv"]{ort};'
        ');'
        'out center tags;'
    )


def zusammenfuehren(antworten: list[dict]) -> dict:
    """Antworten der Kacheln zu einer, ohne Doppelte: ein Weg über die Kachelgrenze
    steht in beiden."""
    gesehen: set[tuple] = set()
    elemente = []
    for antwort in antworten:
        for el in antwort.get("elements") or []:
            schluessel = (el.get("type"), el.get("id"))
            if schluessel in gesehen:
                continue
            gesehen.add(schluessel)
            elemente.append(el)
    return {"elements": elemente}


@dataclass
class Kandidat:
    osm_ref: str
    rang: int
    daten: RastplatzDaten
    zusammengefasst: list[str] = field(default_factory=list)


def _zahl(wert: str | None) -> int | None:
    if not wert:
        return None
    m = re.search(r"\d+", wert)
    return int(m.group()) if m else None


def _laenge(wert: str | None) -> float | None:
    if not wert:
        return None
    m = re.search(r"\d+(?:[.,]\d+)?", wert)
    if not m:
        return None
    v = float(m.group().replace(",", "."))
    return v if 0 < v <= 100 else None


def _ja(tags: dict, schluessel: str) -> bool:
    return tags.get(schluessel, "").lower() in ("yes", "designated", "customers")


def _art_und_rang(tags: dict) -> tuple[str, int] | None:
    if tags.get("hgv") == "no" or tags.get("access") in ("private", "no"):
        return None
    hw = tags.get("highway")
    name = (tags.get("name") or "").lower()
    if hw == "services":
        return ("autohof" if "autohof" in name else "rastanlage"), _RANG["services"]
    if tags.get("amenity") == "parking":
        if not (_ja(tags, "hgv") or "capacity:hgv" in tags):
            return None
        return ("autohof" if "autohof" in name else "parkplatz"), _RANG["parking"]
    if hw == "rest_area":
        return ("autohof" if "autohof" in name else "parkplatz"), _RANG["rest_area"]
    return None


def _versorgung(tags: dict) -> list[str]:
    v = []
    if _ja(tags, "fuel") or tags.get("amenity") == "fuel":
        v.append("tanken")
    if _ja(tags, "restaurant") or _ja(tags, "food") or _ja(tags, "fast_food"):
        v.append("essen")
    if _ja(tags, "toilets"):
        v.append("wc")
    if _ja(tags, "shower"):
        v.append("dusche")
    if _ja(tags, "supervised") or _ja(tags, "surveillance"):
        v.append("bewacht")
    return v


def _hinweis(tags: dict) -> str | None:
    teile = []
    if _ja(tags, "fee"):
        teile.append("gebührenpflichtig")
    if tags.get("maxstay"):
        teile.append(f"Höchstparkdauer {tags['maxstay']}")
    if tags.get("opening_hours") and tags["opening_hours"] != "24/7":
        teile.append(f"Öffnungszeiten {tags['opening_hours']}")
    return "; ".join(teile)[:2000] or None


def eintrag(element: dict) -> Kandidat | None:
    """Ein Overpass-Element als Kandidat — oder None, wenn es kein Rastplatz für Großfahrzeuge ist."""
    tags = element.get("tags") or {}
    art_rang = _art_und_rang(tags)
    if art_rang is None:
        return None
    art, rang = art_rang
    if element.get("type") == "node":
        lat, lon = element.get("lat"), element.get("lon")
    else:
        mitte = element.get("center") or {}
        lat, lon = mitte.get("lat"), mitte.get("lon")
    if lat is None or lon is None:
        return None
    ref = f"{element.get('type')}/{element.get('id')}"
    name = tags.get("name") or tags.get("operator") or _FALLBACK_NAME[art]
    if not tags.get("name") and tags.get("ref"):
        name = f"{name} {tags['ref']}"
    try:
        daten = RastplatzDaten(
            name=name[:200], lat=lat, lon=lon, art=art,
            stellplaetze_lkw=_zahl(tags.get("capacity:hgv")),
            max_laenge_m=_laenge(tags.get("maxlength")),
            versorgung=_versorgung(tags),
            hinweis=_hinweis(tags),
        )
    except ValidationError:
        return None
    return Kandidat(osm_ref=ref, rang=rang, daten=daten)


class _Raster:
    """Orte nach Lage, damit „gibt es einen näher als NAH_M?" nur die Nachbarschaft prüft.

    Jeder gegen jeden kostete bei einem ganzen Land Minuten (Deutschland: über
    10 000 Orte), und das in der Event-Loop. Zellen von NAH_M in Nord-Süd-Richtung;
    in Ost-West werden Längengrade zum Pol hin kürzer, deshalb prüft `erster` dort
    entsprechend mehr Spalten. Das Ergebnis ist dasselbe wie jeder gegen jeden: der
    *zuerst eingetragene* Ort in Reichweite, die Entfernung exakt per Haversine.
    """

    _GRAD = NAH_M / (6_371_000 * math.pi / 180)  # NAH_M in Breitengrad, Erdradius wie haversine_m

    def __init__(self) -> None:
        self._zellen: dict[tuple[int, int], list[tuple[int, float, float, object]]] = {}
        self._anzahl = 0

    def _zelle(self, lat: float, lon: float) -> tuple[int, int]:
        return math.floor(lat / self._GRAD), math.floor(lon / self._GRAD)

    def eintragen(self, lat: float, lon: float, wert: object) -> None:
        self._zellen.setdefault(self._zelle(lat, lon), []).append((self._anzahl, lat, lon, wert))
        self._anzahl += 1

    def erster(self, lat: float, lon: float) -> object | None:
        zeile, spalte = self._zelle(lat, lon)
        # Breitengrad, an dem ein Nachbar in Reichweite liegen kann und Längengrade am kürzesten sind.
        cos = math.cos(math.radians(min(89.9, abs(lat) + 2 * self._GRAD)))
        breit = math.ceil(1 / cos)
        bester: tuple[int, object] | None = None
        for z in (zeile - 1, zeile, zeile + 1):
            for s in range(spalte - breit, spalte + breit + 1):
                for nr, b_lat, b_lon, wert in self._zellen.get((z, s), ()):
                    if (bester is None or nr < bester[0]) and haversine_m(b_lon, b_lat, lon, lat) < NAH_M:
                        bester = (nr, wert)
        return None if bester is None else bester[1]

    def naechster(self, lat: float, lon: float, ausser=lambda wert: False) -> object | None:
        """Der *nächste* Ort in Reichweite (nicht der erste), ohne die von `ausser`."""
        zeile, spalte = self._zelle(lat, lon)
        cos = math.cos(math.radians(min(89.9, abs(lat) + 2 * self._GRAD)))
        breit = math.ceil(1 / cos)
        bester: tuple[float, int, object] | None = None
        for z in (zeile - 1, zeile, zeile + 1):
            for s in range(spalte - breit, spalte + breit + 1):
                for nr, b_lat, b_lon, wert in self._zellen.get((z, s), ()):
                    d = haversine_m(b_lon, b_lat, lon, lat)
                    if d < NAH_M and not ausser(wert) and (bester is None or (d, nr) < bester[:2]):
                        bester = (d, nr, wert)
        return None if bester is None else bester[2]


def _benannt(d: RastplatzDaten) -> bool:
    return d.name not in _FALLBACK_NAME.values()


def aus_overpass(antwort: dict) -> list[Kandidat]:
    """Alle Elemente abbilden und nahe Orte zu einem Eintrag zusammenfassen."""
    kandidaten = [k for e in antwort.get("elements") or [] if (k := eintrag(e)) is not None]
    # Höchster Rang zuerst, darin benannte und solche mit Stellplatzzahl — sie werden der Ort.
    kandidaten.sort(key=lambda k: (k.rang, not _benannt(k.daten), k.daten.stellplaetze_lkw is None, k.osm_ref))
    behalten: list[Kandidat] = []
    raster = _Raster()
    for k in kandidaten:
        ziel = raster.erster(k.daten.lat, k.daten.lon)
        if ziel is None:
            behalten.append(k)
            raster.eintragen(k.daten.lat, k.daten.lon, k)
            continue
        ziel.zusammengefasst.append(k.osm_ref)
        d = ziel.daten
        aenderung: dict = {}
        if d.stellplaetze_lkw is None and k.daten.stellplaetze_lkw is not None:
            aenderung["stellplaetze_lkw"] = k.daten.stellplaetze_lkw
        if d.max_laenge_m is None and k.daten.max_laenge_m is not None:
            aenderung["max_laenge_m"] = k.daten.max_laenge_m
        versorgung = set(d.versorgung) | set(k.daten.versorgung)
        if versorgung != set(d.versorgung):
            aenderung["versorgung"] = list(versorgung)
        if not _benannt(d) and _benannt(k.daten):
            aenderung["name"] = k.daten.name
        if aenderung:
            ziel.daten = RastplatzDaten(**{**d.model_dump(), **aenderung})
    return behalten


def inhalt_hash(d: RastplatzDaten) -> str:
    roh = json.dumps(d.model_dump(mode="json"), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(roh.encode()).hexdigest()


@dataclass(frozen=True)
class Bestand:
    """Ein vorhandener Eintrag, wie der Abgleich ihn braucht."""

    id: str
    quelle: str
    daten: RastplatzDaten
    osm_ref: str | None = None
    osm_land: str | None = None
    osm_hash: str | None = None

    @property
    def von_hand_geaendert(self) -> bool:
        return self.osm_hash is not None and inhalt_hash(self.daten) != self.osm_hash


@dataclass
class Plan:
    land: str
    neu: list[Kandidat] = field(default_factory=list)
    aktualisieren: list[tuple[Bestand, Kandidat]] = field(default_factory=list)
    unveraendert: int = 0
    von_hand: list[Bestand] = field(default_factory=list)
    entfernen: list[Bestand] = field(default_factory=list)
    neben_redaktion: list[Kandidat] = field(default_factory=list)
    entfernen_ausgesetzt: bool = False


def planen(land: str, kandidaten: list[Kandidat], bestand: list[Bestand]) -> Plan:
    plan = Plan(land=land)
    nach_ref = {b.osm_ref: b for b in bestand if b.osm_ref}
    # Zusammengefasste Objekte zeigen auf ihren Ort: wechselt in OSM, welches Objekt
    # der Ort ist, bleibt der Eintrag derselbe.
    redaktion = _Raster()
    for b in bestand:
        if b.quelle != "osm":
            redaktion.eintragen(b.daten.lat, b.daten.lon, b)
    gesehen: set[str] = set()
    for k in kandidaten:
        b = next((nach_ref[r] for r in [k.osm_ref, *k.zusammengefasst]
                  if r in nach_ref and nach_ref[r].id not in gesehen), None)
        if b is not None:
            gesehen.add(b.id)
            if b.von_hand_geaendert:
                plan.von_hand.append(b)
            elif inhalt_hash(k.daten) == b.osm_hash and b.osm_ref == k.osm_ref:
                plan.unveraendert += 1
            else:
                plan.aktualisieren.append((b, k))
            continue
        if redaktion.erster(k.daten.lat, k.daten.lon) is not None:
            plan.neben_redaktion.append(k)
            continue
        plan.neu.append(k)
    weg = [b for b in bestand if b.quelle == "osm" and b.osm_land == land and b.id not in gesehen]
    bisher = sum(1 for b in bestand if b.quelle == "osm" and b.osm_land == land)
    if weg and len(kandidaten) < MINDESTANTEIL * bisher:
        plan.entfernen_ausgesetzt = True
    else:
        for b in weg:
            (plan.von_hand if b.von_hand_geaendert else plan.entfernen).append(b)
    return plan


def zusammenfassung(plan: Plan, beispiele: int = 20) -> dict:
    """Für Vorschau und Ergebnis: Zahlen und je Gruppe die ersten Namen."""
    def namen(liste):
        return [x.daten.name for x in liste[:beispiele]]

    return {
        "land": plan.land,
        "neu": {"anzahl": len(plan.neu), "namen": namen(plan.neu)},
        "aktualisiert": {"anzahl": len(plan.aktualisieren),
                         "namen": [k.daten.name for _, k in plan.aktualisieren[:beispiele]]},
        "unveraendert": plan.unveraendert,
        "von_hand": {"anzahl": len(plan.von_hand), "namen": namen(plan.von_hand)},
        "entfernt": {"anzahl": len(plan.entfernen), "namen": namen(plan.entfernen)},
        "neben_redaktion": {"anzahl": len(plan.neben_redaktion), "namen": namen(plan.neben_redaktion)},
        "entfernen_ausgesetzt": plan.entfernen_ausgesetzt,
    }
