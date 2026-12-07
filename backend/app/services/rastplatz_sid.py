"""Rastplätze aus dem Stellplatz-Informationsdienst (SID) von Toll Collect — ohne Netz und Datenbank.

Die statischen Daten des SID (DATEX II 2.3, `ParkingTablePublication`, über die
Mobilithek) nennen für deutsche Rastanlagen und Autohöfe die offizielle Zahl der
Lkw-Stellplätze und je Zufahrt Straße und Fernziel („A 24 Richtung Dreieck
Havelland“) — genau, was OpenStreetMap nicht hat. Nur auf dem Hosting-Server, auf
Knopfdruck, erst als Vorschau (Ausführung in `rastplatz_sid_lauf.py`).

**Eine eigene Ebene, nicht über OSM geschrieben.** Die Daten stehen unter den
Nutzungsbedingungen von Toll Collect (Quellenangabe, Weitergabe nur mit Verpflichtung
der Empfänger, Kündigung jederzeit). Deshalb:

- Liegt eine SID-Anlage näher als `rastplatz_osm.NAH_M` (150 m) an einem vorhandenen Eintrag, wird sie dort
  **angehängt** (`sid_ref`, `sid_daten`); die Felder des Eintrags bleiben, wie sie
  sind. Wirksam wird SID nur über `wirksam()`: es **füllt Lücken** (Stellplätze,
  Richtung, Versorgung …), nie überschreibt es etwas, das Redaktion, Hand oder OSM
  schon wissen. Der OSM-Import sieht davon nichts, sein `osm_hash` bleibt gültig.
- Ohne Nachbarn wird sie ein **eigener Eintrag** (`sid_hash` gesetzt, `quelle`
  bleibt `redaktion` — ältere Instanzen kennen keinen dritten Wert und verwürfen den
  ganzen Stand). Wie bei OSM: weicht er vom `sid_hash` ab, ist er von Hand geändert
  und bleibt.
- **Freigabe** (`frei` in `wirksam`, Einstellung im Portal): aus, gehen SID-Daten
  nirgends hinaus — weder in den Datenstand noch in die Empfehlung —, eigene
  SID-Einträge fallen ganz weg. Damit lässt sich jederzeit zurücknehmen, ohne den
  Bestand anzufassen.
- **Entfernt wird nur, was sicher weg ist**, wie beim OSM-Import (`MINDESTANTEIL`).

Fahrtrichtung in Grad gibt der SID nicht her (nur Fernziel als Text); sie bleibt leer.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from xml.etree.ElementTree import Element

from defusedxml import ElementTree as SicheresET
from pydantic import ValidationError

from app.schemas.rastplatz import RastplatzDaten
from app.services.rastplatz_osm import _Raster

NS = "{http://datex2.eu/schema/2/2_0}"
XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"
MINDESTANTEIL = 0.5
QUELLE_TEXT = "Toll Collect GmbH, Stellplatz-Informationsdienst (SID)"
HINWEIS_QUALITAET = (
    "Angaben aus dem SID können ungenau, unvollständig oder veraltet sein; sie erheben keinen "
    "Anspruch auf Vollständigkeit oder jederzeitige Richtigkeit."
)
_REF = re.compile(r"^DE-[A-Z]{2}-\d{1,12}$")

# DATEX-II-Werte → unsere Versorgung (nur `availability = available`).
_AUSSTATTUNG = {"toilet": "wc", "shower": "dusche", "electricChargingStation": "strom"}
_DIENST = {"petrolStation": "tanken", "restaurant": "essen", "cafe": "essen",
           "truckRepair": "werkstatt", "tyreRepair": "werkstatt"}
_BEWACHT = {"securityStaff", "guard24hours", "cctv", "externalSecurity", "dog"}


class SidFehler(ValueError):
    """Die Datei ist kein SID-Stand, den wir lesen können."""


@dataclass
class Anlage:
    sid_ref: str
    daten: RastplatzDaten


def _kind(el: Element | None, *pfad: str) -> Element | None:
    for name in pfad:
        if el is None:
            return None
        el = el.find(NS + name)
    return el


def _text(el: Element | None, *pfad: str) -> str | None:
    ziel = _kind(el, *pfad)
    if ziel is None or ziel.text is None:
        return None
    return ziel.text.strip() or None


def _mehrsprachig(el: Element | None, *pfad: str) -> str | None:
    """`<values><value lang="de">…</value></values>` — Deutsch zuerst, sonst der erste."""
    ziel = _kind(el, *pfad)
    if ziel is None:
        return None
    werte = ziel.findall(f"{NS}values/{NS}value")
    for v in werte:
        if v.get("lang") == "de" and v.text and v.text.strip():
            return v.text.strip()
    for v in werte:
        if v.text and v.text.strip():
            return v.text.strip()
    return None


def _punkt(el: Element | None) -> tuple[float, float] | None:
    k = _kind(el, "pointByCoordinates", "pointCoordinates")
    try:
        return float(_text(k, "latitude") or ""), float(_text(k, "longitude") or "")
    except ValueError:
        return None


def strasse(roh: str) -> str:
    """„A24" → „A 24", „B 472" bleibt."""
    m = re.fullmatch(r"\s*([ABL])\s*(\d+[a-z]?)\s*", roh)
    return f"{m.group(1)} {m.group(2)}" if m else roh.strip()


def _richtung(rec: Element) -> str | None:
    teile: list[str] = []
    for zugang in rec.findall(NS + "parkingAccess"):
        if _text(zugang, "accessCategory") not in (None, "vehicleEntrance"):
            continue
        road = _kind(zugang, "primaryRoad")
        nummer, ziel = _mehrsprachig(road, "roadIdentifier"), _mehrsprachig(road, "roadDestination")
        if not nummer and not ziel:
            continue
        text = " ".join(x for x in (strasse(nummer) if nummer else None, f"Richtung {ziel}" if ziel else None) if x)
        if text not in teile:
            teile.append(text)
    if not teile:
        return None
    zusammen = "; ".join(teile)
    return zusammen if len(zusammen) <= 120 else zusammen[:119] + "…"


def _versorgung_und_dienste(rec: Element) -> tuple[list[str], set[str]]:
    versorgung: set[str] = set()
    dienste: set[str] = set()
    for huelle in rec.findall(NS + "parkingEquipmentOrServiceFacility"):
        f = huelle.find(NS + "parkingEquipmentOrServiceFacility")
        if f is None or _text(f, "availability") != "available":
            continue
        if (typ := _text(f, "equipmentType")) and typ in _AUSSTATTUNG:
            versorgung.add(_AUSSTATTUNG[typ])
        if dienst := _text(f, "serviceFacilityType"):
            dienste.add(dienst)
            if dienst in _DIENST:
                versorgung.add(_DIENST[dienst])
    sicherheit = _kind(rec, "parkingStandardsAndSecurity")
    if sicherheit is not None:
        werte = {(s.text or "").strip() for s in sicherheit.findall(NS + "parkingSecurity")}
        if werte & _BEWACHT or _text(sicherheit, "certifiedSecureParking") == "true":
            versorgung.add("bewacht")
    return list(versorgung), dienste


def _art(sid_ref: str, name: str, lage: str | None, dienste: set[str]) -> str:
    if sid_ref.startswith("DE-PR-") or "autohof" in name.lower():
        return "autohof"
    if lage == "motorway" and dienste & {"petrolStation", "restaurant", "cafe"}:
        return "rastanlage"
    return "parkplatz"


def _hinweis(rec: Element) -> str | None:
    teile = []
    if _text(rec, "tariffsAndPayment", "freeOfCharge") == "false":
        teile.append("gebührenpflichtig")
    if _text(rec, "parkingReservation") == "mandatory":
        teile.append("Reservierung erforderlich")
    for szenario in rec.findall(f"{NS}parkingUsageScenario/{NS}parkingUsageScenario"):
        if _text(szenario, "truckParkingDynamicManagement") in ("compactParking", "queueParking"):
            teile.append("Kolonnen- bzw. Kompaktparken")
            break
    return "; ".join(teile) or None


def anlage(rec: Element) -> Anlage | None:
    """Ein `parkingRecord` als Anlage — oder None, wenn Kennung, Name oder Lage fehlen."""
    sid_ref = (rec.get("id") or "").strip()
    if not _REF.match(sid_ref):
        return None
    name = _mehrsprachig(rec, "parkingName")
    lage = _punkt(_kind(rec, "parkingLocation"))
    if not name or lage is None:
        return None
    try:
        stellplaetze = int(_text(rec, "parkingNumberOfSpaces") or "")
    except ValueError:
        stellplaetze = None
    versorgung, dienste = _versorgung_und_dienste(rec)
    try:
        daten = RastplatzDaten(
            name=name[:200], lat=lage[0], lon=lage[1],
            art=_art(sid_ref, name, _text(rec, "interUrbanParkingSiteLocation"), dienste),
            stellplaetze_lkw=stellplaetze if stellplaetze is not None and stellplaetze >= 0 else None,
            richtung=_richtung(rec), versorgung=versorgung, hinweis=_hinweis(rec),
        )
    except ValidationError:
        return None
    return Anlage(sid_ref=sid_ref, daten=daten)


def lesen(roh: bytes) -> list[Anlage]:
    """Eine ganze Datei. Was nicht dem Aufbau des SID entspricht, ist ein `SidFehler`
    (lieber nichts übernehmen als eine halbe Liste); einzelne unbrauchbare Einträge
    fallen weg. Doppelte Kennungen: der erste gilt."""
    try:
        wurzel = SicheresET.fromstring(roh)
    except Exception as exc:  # ParseError, DTD/Entities von defusedxml
        raise SidFehler("Die Antwort ist kein lesbares XML.") from exc
    if wurzel.tag != NS + "d2LogicalModel":
        raise SidFehler("Die Antwort ist kein DATEX-II-Dokument.")
    tabelle = wurzel.find(f"{NS}payloadPublication/{NS}genericPublicationExtension/{NS}parkingTablePublication")
    if tabelle is None:
        raise SidFehler("Die Antwort enthält keine Parkplatztabelle (statische Daten des SID abonniert?).")
    anlagen: list[Anlage] = []
    gesehen: set[str] = set()
    for rec in tabelle.iter(NS + "parkingRecord"):
        a = anlage(rec)
        if a is not None and a.sid_ref not in gesehen:
            gesehen.add(a.sid_ref)
            anlagen.append(a)
    return anlagen


def inhalt_hash(d: RastplatzDaten) -> str:
    roh = json.dumps(d.model_dump(mode="json"), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(roh.encode()).hexdigest()


def daten_aus(sid_daten: dict | None) -> RastplatzDaten | None:
    if not sid_daten:
        return None
    try:
        return RastplatzDaten.model_validate(sid_daten)
    except ValidationError:
        return None


def wirksam(daten: RastplatzDaten, *, sid_daten: dict | None, sid_eigen: bool, frei: bool) -> RastplatzDaten | None:
    """Was von einem Eintrag gilt — für Datenstand und Empfehlung.

    `sid_eigen`: der Eintrag stammt ganz aus dem SID. Ohne Freigabe fällt er weg, ein
    angehängter SID-Teil wird ignoriert. Mit Freigabe füllt der SID nur Lücken."""
    if not frei:
        return None if sid_eigen else daten
    sid = daten_aus(sid_daten)
    if sid_eigen or sid is None:
        return daten
    neu: dict = {}
    for feld in ("stellplaetze_lkw", "richtung", "hinweis"):
        if getattr(daten, feld) is None and getattr(sid, feld) is not None:
            neu[feld] = getattr(sid, feld)
    if set(sid.versorgung) - set(daten.versorgung):
        neu["versorgung"] = list(set(daten.versorgung) | set(sid.versorgung))
    return RastplatzDaten(**{**daten.model_dump(), **neu}) if neu else daten


def sid_beteiligt(*, sid_daten: dict | None, sid_eigen: bool, frei: bool) -> bool:
    """Trägt der SID zu dem bei, was hinausgeht? Dann gehört die Quelle genannt."""
    return frei and (sid_eigen or bool(sid_daten))


@dataclass(frozen=True)
class Bestand:
    id: str
    daten: RastplatzDaten
    sid_ref: str | None = None
    sid_hash: str | None = None  # gesetzt: der Eintrag stammt aus dem SID
    sid_daten: dict | None = None

    @property
    def eigen(self) -> bool:
        return self.sid_hash is not None

    @property
    def von_hand_geaendert(self) -> bool:
        return self.eigen and inhalt_hash(self.daten) != self.sid_hash


@dataclass
class Plan:
    neu: list[Anlage] = field(default_factory=list)
    angehaengt: list[tuple[Bestand, Anlage]] = field(default_factory=list)  # an einen vorhandenen Eintrag
    aktualisieren: list[tuple[Bestand, Anlage]] = field(default_factory=list)
    unveraendert: int = 0
    von_hand: list[Bestand] = field(default_factory=list)
    entfernen: list[Bestand] = field(default_factory=list)  # eigene SID-Einträge
    loesen: list[Bestand] = field(default_factory=list)  # angehängte SID-Teile
    entfernen_ausgesetzt: bool = False


def planen(anlagen: list[Anlage], bestand: list[Bestand]) -> Plan:
    plan = Plan()
    nach_ref = {b.sid_ref: b for b in bestand if b.sid_ref}
    # Anhängen nur an Einträge, die noch keinen SID-Teil haben.
    frei = _Raster()
    for b in bestand:
        if not b.sid_ref:
            frei.eintragen(b.daten.lat, b.daten.lon, b)
    vergeben: set[str] = set()
    offen: list[Anlage] = []
    # Erst die bekannten Kennungen, dann das Anhängen: sonst nähme eine neue Anlage
    # einer bekannten ihren Eintrag weg.
    for a in anlagen:
        b = nach_ref.get(a.sid_ref)
        if b is None:
            offen.append(a)
            continue
        vergeben.add(b.id)
        if b.eigen:
            if b.von_hand_geaendert:
                plan.von_hand.append(b)
            elif inhalt_hash(a.daten) == b.sid_hash:
                plan.unveraendert += 1
            else:
                plan.aktualisieren.append((b, a))
        elif daten_aus(b.sid_daten) == a.daten:
            plan.unveraendert += 1
        else:
            plan.aktualisieren.append((b, a))
    for a in offen:
        # Der nächste, nicht der erste: die Anlagen beider Fahrtrichtungen liegen oft
        # nur wenige hundert Meter auseinander.
        nachbar = frei.naechster(a.daten.lat, a.daten.lon, ausser=lambda x: x.id in vergeben)
        if nachbar is not None:
            vergeben.add(nachbar.id)
            plan.angehaengt.append((nachbar, a))
        else:
            plan.neu.append(a)
    weg = [b for b in bestand if b.sid_ref and b.id not in vergeben]
    bisher = sum(1 for b in bestand if b.sid_ref)
    if weg and len(anlagen) < MINDESTANTEIL * bisher:
        plan.entfernen_ausgesetzt = True
    else:
        for b in weg:
            if not b.eigen:
                plan.loesen.append(b)
            elif b.von_hand_geaendert:
                plan.von_hand.append(b)
            else:
                plan.entfernen.append(b)
    return plan


def zusammenfassung(plan: Plan, beispiele: int = 20) -> dict:
    def namen(liste):
        return [x.daten.name for x in liste[:beispiele]]

    return {
        "neu": {"anzahl": len(plan.neu), "namen": namen(plan.neu)},
        "angehaengt": {"anzahl": len(plan.angehaengt),
                       "namen": [f"{a.daten.name} → {b.daten.name}" if a.daten.name != b.daten.name else a.daten.name
                                 for b, a in plan.angehaengt[:beispiele]]},
        "aktualisiert": {"anzahl": len(plan.aktualisieren),
                         "namen": [a.daten.name for _, a in plan.aktualisieren[:beispiele]]},
        "unveraendert": plan.unveraendert,
        "von_hand": {"anzahl": len(plan.von_hand), "namen": namen(plan.von_hand)},
        "entfernt": {"anzahl": len(plan.entfernen) + len(plan.loesen),
                     "namen": namen(plan.entfernen + plan.loesen)},
        "entfernen_ausgesetzt": plan.entfernen_ausgesetzt,
    }
