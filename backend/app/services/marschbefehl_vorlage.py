"""Marschbefehl aus einer Word-Vorlage der Organisation.

Der eingebaute Marschbefehl (``services/pdf.py``) ist fest gesetzt. Viele
Organisationen haben aber ein eigenes Formular: Kopf mit Wappen, eigene
Gliederung, eigene Textbausteine. Deshalb kann der Org-Admin eine
``.docx``-Vorlage hochladen, in der Platzhalter stehen; ConvoyPlan füllt sie
beim Export aus (``docxtpl``, Jinja2 im Word-Dokument).

Die Beispielvorlage wird hier **erzeugt**, nicht als Datei mitgeliefert: Sie
entsteht aus ``FELDER`` und ``beispiel_kontext()``, also aus denselben Quellen
wie der echte Export. Ein neues Feld steht so ohne weiteres Zutun in der
Feldübersicht der Beispieldatei. ``tests/test_marschbefehl_vorlage.py`` hält
``FELDER`` und ``kontext()`` deckungsgleich.

Drei Dinge, die man kennen muss:

- **Die Vorlage ist fremder Code.** Jinja2 wertet Ausdrücke aus; eine
  hochgeladene Vorlage läuft deshalb in einer Sandbox (``_Sandbox``) ohne
  ``range``, ohne Formatierer mit Breitenangabe und mit gedeckelter
  Vervielfachung — sonst legte ein Org-Admin mit ``{{ "x" * 10**10 }}`` den
  gemeinsamen Hosting-Server lahm. Gegen Rechenzeit hilft keine Sandbox
  (rekursive Makros, verschachtelte Schleifen); dafür läuft das Füllen in
  einem eigenen Prozess mit Frist und Speicherdeckel (``fuellen``).
- **Tippfehler fallen beim Hochladen auf**, nicht beim Export:
  ``StrictUndefined`` und ein Probelauf gegen ``beispiel_kontext()``, in dem
  jede Liste Einträge hat. Was den Probelauf besteht, besteht jeden Export,
  weil der echte Kontext dieselben Schlüssel trägt.
- **Werte sind fertige Texte**, deutsch formatiert, fehlende als ``""``.
  So kann die Vorlage ``{% if konvoi.lage %}`` schreiben, und niemand muss in
  Word Zahlen formatieren. Zeilenumbrüche in Freitexten werden zu
  Umbrüchen in Word (``docxtpl.resolve_listing``).
"""

from __future__ import annotations

import io
import multiprocessing
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace
from typing import Any

from jinja2 import StrictUndefined, TemplateError, UndefinedError
from jinja2.sandbox import ImmutableSandboxedEnvironment, SecurityError

from app.services import durchfahrtshoehe as hoehe_svc
from app.services import baustellen as baustellen_svc
from app.services import durchfahrtsverbote as verbote_svc
from app.services import linksabbieger as linksabbieger_svc
from app.services import gewichtsgrenzen as gewicht_svc
from app.services import pdf as pdf_svc
from app.services import route_steps as route_steps_svc
from app.services.pdf import (
    MARSCHFORM_LABELS,
    PURPOSE_LABELS,
    SONDERFUNKTION_LABELS,
    TYPE_LABELS,
    _build_marschweg,
    halt_vermerk,
)

MAX_BYTES = 5 * 1024 * 1024
# Entpackt darf eine Vorlage nicht beliebig wachsen (Zip-Bombe): python-docx
# liest jeden Teil vollständig in den Speicher.
MAX_ENTPACKT = 40 * 1024 * 1024
MAX_EINTRAEGE = 1000

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_HAUPTDOKUMENT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"

# Füllen läuft in einem eigenen Prozess (``fuellen``): so lange höchstens und
# mit so viel Adressraum. Ein Export dauert sonst unter einer Sekunde, davon
# das meiste für den Start des Prozesses.
FRIST_S = 20.0
SPEICHER_BYTES = 1536 * 1024 * 1024

# Längster Text, den ``*`` oder ``**`` in einer Vorlage erzeugen darf.
_MAX_PRODUKT = 10_000
# Zeichen, die in XML 1.0 nicht vorkommen dürfen — ein Freitext mit einem
# davon machte das erzeugte Dokument unlesbar. \a und \f fallen mit weg:
# docxtpl machte daraus Absatz- und Seitenumbrüche.
_STEUERZEICHEN = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class VorlageFehler(ValueError):
    """Die Vorlage ist kein brauchbares Word-Dokument oder enthält einen Fehler.
    Die Meldung geht an den Org-Admin."""


# ── Felder ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Feld:
    name: str
    beschreibung: str


@dataclass(frozen=True)
class Liste:
    name: str
    beschreibung: str
    felder: tuple[Feld, ...]


KONVOI_FELDER: tuple[Feld, ...] = (
    Feld("name", "Name des Konvois / Marschverbands"),
    Feld("befehlende_stelle", "Befehlende Stelle (sonst Name der Organisation)"),
    Feld("datum", "Datum des Marschbeginns (sonst heute)"),
    Feld("uhrzeit", "Uhrzeit des Marschbeginns"),
    Feld("lage", "1. Lage — Gefahren- / Schadenlage (Freitext, mehrzeilig)"),
    Feld("auftrag", "2. Auftrag — Erhaltener Auftrag (Freitext, mehrzeilig)"),
    Feld("marschziel", "Name des letzten Wegpunkts"),
    Feld("marschweg", "„von A über B nach C“ aus den Wegpunkten"),
    Feld("marschstrecke", "Länge der berechneten Route, z. B. „412,3 km“ (ältere Bezeichnung)"),
    Feld("marschform", "Marschform"),
    Feld("ablaufpunkt", "Ablaufpunkt"),
    Feld("ablaufzeit", "Ablaufzeit (Datum und Uhrzeit)"),
    Feld("ablauffuehrer", "Ablaufführer/in"),
    Feld("geschwindigkeit_innerorts", "Marschgeschwindigkeit innerorts, z. B. „40 km/h“"),
    Feld("geschwindigkeit_ausserorts", "Marschgeschwindigkeit außerorts"),
    Feld("abstand_innerorts", "Fahrzeugabstand innerorts, z. B. „15 m“"),
    Feld("abstand_ausserorts", "Fahrzeugabstand außerorts"),
    Feld("abstand_autobahn", "Fahrzeugabstand auf der Autobahn"),
    Feld("versorgung", "4. Versorgung — Ergänzung zu den vier Unterpunkten (Freitext)"),
    Feld("funkgruppe", "Funkgruppe"),
    Feld("anlagen", "Anlagen (Freitext, mehrzeilig)"),
    Feld("anzahl_fahrzeuge", "Zahl der Fahrzeuge im Verband"),
    Feld("hoechstes_fahrzeug", "Höhe des höchsten Fahrzeugs, mit der die Route berechnet wurde"),
    Feld("schwerstes_fahrzeug", "Gewicht des schwersten Fahrzeugs, mit dem die Route berechnet wurde"),
    # FwDV 100, Anlage 4 (Migration 0076). Nur angehängt: Umbenennen oder
    # Entfernen bräche hochgeladene Vorlagen.
    Feld("abgangsort", "Kopf: Abgangsort"),
    Feld("abgangsdatum", "Kopf: Abgangsdatum (Tag des Exports)"),
    Feld("abgangszeit", "Kopf: Abgangszeit (Uhrzeit des Exports)"),
    Feld("marschraum", "Kopf: „Befehl für den Marsch in den Raum …“ (sonst das Marschziel)"),
    Feld("karte", "Kopf: Karte"),
    Feld("lage_eigene", "1. Lage — Eigene Lage (die Gefahren- / Schadenlage steht in „lage“)"),
    Feld("kraefte", "2. Auftrag — Zuteilung, Unterstellung und Abgabe von Kräften"),
    Feld("marschentfernung", "3. Marschentfernung, z. B. „412,3 km“ (gleich „marschstrecke“)"),
    Feld("marschfuehrer", "3. Marschführer/in"),
    Feld("einzelgruppen_fuehrer", "3. Führer/innen der Einzelgruppen"),
    Feld("schliessender", "3. Schließende/r: Fahrzeug mit dieser Sonderfunktion, sonst das letzte"),
    Feld("marschabstand", "3. Marschabstand (zwischen Marschgruppen)"),
    Feld("durchschnittsgeschwindigkeit", "3. Theoretische Durchschnittsgeschwindigkeit, z. B. „58 km/h“"),
    Feld("beleuchtung", "3. Beleuchtung (sonst Standardtext)"),
    Feld("marschueberwachung", "3. Marschüberwachung und Verkehrssicherung"),
    Feld("besonderes", "3. Besondere Einzelheiten je nach Lage"),
    Feld("verpflegung", "4. Verpflegung"),
    Feld("betriebsstoff", "4. Betriebsstoff (sonst „vollgetankt am Ablaufpunkt“)"),
    Feld("instandsetzung", "4. Instandsetzungsdienst"),
    Feld("aerztliche_versorgung", "4. Ärztliche Versorgung (sonst Fahrzeuge mit Sanitätsdienst)"),
    Feld("verbindungen", "5. Sonstige Verbindungen, Lotsenstellen und Verkehrsleitpunkte"),
    Feld("platz_fuehrung", "5. Platz der Führungskraft (sonst das Führungsfahrzeug)"),
    Feld("verteiler", "Verteiler"),
    Feld("unterschrift_name", "Unterschrift: Name"),
    Feld("unterschrift_dienststellung", "Unterschrift: Dienststellung"),
)

ORGANISATION_FELDER: tuple[Feld, ...] = (
    Feld("name", "Name der Organisation in ConvoyPlan"),
)

ERSTELLT_FELDER: tuple[Feld, ...] = (
    Feld("datum", "Tag des Exports"),
    Feld("uhrzeit", "Uhrzeit des Exports"),
)

_PAUSE_FELDER: tuple[Feld, ...] = (
    Feld("ort", "Ort"),
    Feld("art", "Art, mit Zweck (Betriebsstoff, Rast, …)"),
    Feld("dauer", "Dauer"),
    Feld("ankunft", "Geplante Ankunft"),
    Feld("vermerk", "Zusammengelegter Halt"),
)

LISTEN: tuple[Liste, ...] = (
    Liste("fahrzeuge", "Marschfolge, ein Eintrag je Fahrzeug", (
        Feld("pos", "Position in der Marschfolge (1, 2, …)"),
        Feld("name", "Fahrzeugname"),
        Feld("funkrufname", "Funkrufname"),
        Feld("kennzeichen", "KFZ-Kennzeichen"),
        Feld("mobiltelefon", "Mobiltelefon im Fahrzeug"),
        Feld("sonderfunktion", "Sonderfunktion (Spitzenführer, Schließender, …)"),
        Feld("rolle", "Aufgabe / Rolle des Fahrzeugs"),
        Feld("hoehe", "Höhe, z. B. „3,40 m“"),
        Feld("gewicht", "Gewicht, z. B. „14.500 kg“"),
    )),
    Liste("wegpunkte", "Alle Wegpunkte in Reihenfolge", (
        Feld("nr", "Laufende Nummer"),
        Feld("name", "Name"),
        Feld("art", "Wegpunkt, Halt, Kontrollpunkt, Technischer Halt"),
        Feld("ankunft", "Geplante Ankunft (Uhrzeit)"),
        Feld("abfahrt", "Geplante Abfahrt (Uhrzeit)"),
        Feld("dauer", "Haltedauer, z. B. „30 min“"),
        Feld("anmerkung", "Anmerkungen"),
        Feld("vermerk", "Zusammengelegter Halt, z. B. „zugleich Technischer Halt (WOLKE)“"),
    )),
    Liste("durchlaufpunkte", "Wegpunkte und Kontrollpunkte ohne Halt", (
        Feld("name", "Durchlaufpunkt"),
        Feld("zeit", "Geplante Durchlaufzeit"),
        Feld("anmerkung", "Anmerkungen"),
    )),
    Liste("marschpausen", "Halte und Technische Halte", _PAUSE_FELDER),
    Liste("technische_halte", "Marschpausen a) Technische Halte (auch Tank- und Wartungshalte)", _PAUSE_FELDER),
    Liste("raste", "Marschpausen b) Raste (alle übrigen Halte)", _PAUSE_FELDER),
    Liste("kanalwechsel", "Funk-Kanalwechsel entlang der Route", (
        Feld("km", "Kilometer, z. B. „87,4 km“"),
        Feld("aktion", "Anmelden, Abmelden, Convoy Anmeldung"),
        Feld("leitstelle", "Leitstelle"),
        Feld("anrufgruppe", "Anrufgruppe"),
        Feld("zusatzkanaele", "Weitere Kanäle der Leitstelle"),
    )),
    Liste("durchfahrtshoehen", "Höhenbeschränkungen mit wenig Spielraum", (
        Feld("km", "Kilometer"),
        Feld("hoehe", "Durchfahrtshöhe"),
        Feld("spielraum", "Spielraum zum höchsten Fahrzeug"),
        Feld("hinweis", "ENG – vor Ort prüfen, knapp, …"),
    )),
    Liste("gewichtsgrenzen", "Gewichts- und Achslastgrenzen mit wenig Reserve", (
        Feld("km", "Kilometer"),
        Feld("grenze", "Grenze, z. B. „7,5 t“ oder „Achse 10,0 t“"),
        Feld("reserve", "Reserve zum schwersten Fahrzeug"),
        Feld("ausnahme", "Ausnahme (Anlieger frei, …)"),
        Feld("hinweis", "ÜBER DER GRENZE, knapp, …"),
    )),
    Liste("durchfahrtsverbote", "Lkw-Verbote und Zufahrtsbeschränkungen, die die Route nicht umfahren konnte", (
        Feld("km", "Kilometer"),
        Feld("beschraenkung", "z. B. „Lkw-Verbot“, „Lkw-Verbot, Anlieger frei“, „Nur Anlieger“, „Privatweg“"),
        Feld("laenge", "Länge des Abschnitts ab 200 m, z. B. „auf 1,4 km“, sonst leer"),
        Feld("hinweis", "„Fahrzeuggewicht fehlt“, wenn ohne Gewicht nicht feststeht, ob das Lkw-Verbot gilt"),
    )),
    Liste("linksabbieger", "Linksabbiegen über Gegenverkehr auf eine Bundes- oder Kraftfahrstraße", (
        Feld("km", "Kilometer"),
        Feld("text", "z. B. „Linksabbiegen über Gegenverkehr auf B 17“"),
        Feld("hinweis", "„ließ sich nicht umfahren“, wenn die Stelle gemieden werden sollte, sonst leer"),
    )),
    Liste("baustellen", "Autobahnbaustellen, an denen es für den Verband eng oder unklar ist, und gesperrte Fahrbahnen, Auf- und Abfahrten", (
        Feld("km", "Kilometer"),
        Feld("grenze", "z. B. „max. 3,00 m breit, 3,5 t“ oder „Abfahrt gesperrt“"),
        Feld("zeitraum", "z. B. „22.12.26 11:00 – 14:30“"),
        Feld("laenge", "Länge des Abschnitts ab 200 m, z. B. „auf 1,4 km“, sonst leer"),
        Feld("hinweis", "z. B. „PASST NICHT DURCH“, „knapp“, „Fahrzeugmaß fehlt“"),
        Feld("stand", "Wann die Meldungen abgerufen wurden, z. B. „22.12.2026 14:05“"),
    )),
    Liste("teilungen", "Geplante Teilungen des Konvois und Treffpunkte der Gruppen", (
        Feld("art", "„Teilung“ oder „Treffpunkt“"),
        Feld("ort", "Name des Wegpunkts"),
        Feld("datum", "Datum, z. B. „28.12.2026“"),
        Feld("zeit", "Abfahrt an der Teilung, Ankunft am Treffpunkt"),
        Feld("gruppe", "Name der Gruppe"),
        Feld("fahrzeuge", "Ihre Fahrzeuge, durch Komma getrennt"),
        Feld("hinweis", "Ziel der Gruppe, wer am Treffpunkt wie lange wartet, Warnungen"),
    )),
)

GRUPPEN: tuple[tuple[str, str, tuple[Feld, ...]], ...] = (
    ("konvoi", "Konvoi und Marschbefehl", KONVOI_FELDER),
    ("organisation", "Organisation", ORGANISATION_FELDER),
    ("erstellt", "Zeitpunkt des Exports", ERSTELLT_FELDER),
)


def feldkatalog() -> dict:
    """Die Felder für die Oberfläche (``GET …/felder``)."""
    return {
        "gruppen": [
            {"name": n, "titel": t, "felder": [{"name": f.name, "beschreibung": f.beschreibung} for f in fs]}
            for n, t, fs in GRUPPEN
        ],
        "listen": [
            {"name": li.name, "titel": li.beschreibung,
             "felder": [{"name": f.name, "beschreibung": f.beschreibung} for f in li.felder]}
            for li in LISTEN
        ],
    }


# ── Kontext ──────────────────────────────────────────────────────────────


def _text(wert: Any) -> str:
    if wert is None:
        return ""
    return _STEUERZEICHEN.sub("", str(wert))


def _komma(zahl: float, stellen: int) -> str:
    return f"{zahl:.{stellen}f}".replace(".", ",")


def _datum(dt: datetime | None) -> str:
    return dt.strftime("%d.%m.%Y") if dt else ""


def _zeit(dt: datetime | None) -> str:
    return dt.strftime("%H:%M") if dt else ""


def _iso(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None


def _km(wert: Any) -> str:
    return f"{_komma(float(wert or 0), 1)} km"


def _linksabbieger(route: Any) -> list[dict]:
    """Aus der Route gelesen wie im PDF (pdf._linksabbieger)."""
    return [
        {
            "km": _km(e.get("km")),
            "text": linksabbieger_svc.text(e),
            "hinweis": "ließ sich nicht umfahren" if e.get("stufe") == "nicht_umfahrbar" else "",
        }
        for e in getattr(route, "linksabbieger", None) or []
    ]


def _baustellen(route: Any) -> list[dict]:
    """Aus der Route gelesen wie im PDF (pdf._baustellen)."""
    pruefung = getattr(route, "baustellen", None)
    return [
        {
            "km": _km(e.get("km")),
            "grenze": baustellen_svc.grenze_text(e),
            "zeitraum": baustellen_svc.zeitraum_text(e),
            "laenge": route_steps_svc.abschnitt_text(e.get("laenge_m")),
            "hinweis": baustellen_svc.stufe_text(e),
            "stand": baustellen_svc.stand_text(pruefung),
        }
        for e in baustellen_svc.hinweispflichtig(pruefung)
    ]


def kontext(
    convoy: Any,
    waypoints: list[dict],
    vehicles: list[dict],
    route: Any | None,
    kanalwechsel: list[dict] | None = None,
    durchfahrtshoehen: list[dict] | None = None,
    gewichtsgrenzen: list[dict] | None = None,
    org_name: str | None = None,
    jetzt: datetime | None = None,
    *,
    teilungen: list[dict] | None = None,
) -> dict:
    """Alle Felder der Vorlage, aus denselben Daten wie ``pdf.generate_marschbefehl``.

    Die Argumente sind genau die des PDF-Exports — so bleibt der Aufbau der
    Daten an einer Stelle (``api/routes/routing.export_pdf``)."""
    jetzt = jetzt or datetime.now()
    beginn = convoy.start_time
    dist_km = (route.distance_m or 0) / 1000 if route else 0
    params = getattr(route, "routing_params", None) or {}
    hoehe_m = params.get("max_height_m")
    gewicht_t = params.get("max_weight_t")
    schnitt = pdf_svc.durchschnitt_kmh(route)

    konvoi = {
        "name": _text(convoy.name),
        "befehlende_stelle": _text(convoy.organization or org_name),
        "datum": _datum(beginn or jetzt),
        "uhrzeit": _zeit(beginn),
        "lage": _text(convoy.lage),
        "auftrag": _text(convoy.auftrag),
        "marschziel": _text(waypoints[-1]["name"]) if waypoints else "",
        "marschweg": _text(_build_marschweg(waypoints)) if waypoints else "",
        "marschstrecke": _km(dist_km) if dist_km else "",
        "marschform": _text(MARSCHFORM_LABELS.get(convoy.marschform or "", convoy.marschform)),
        "ablaufpunkt": _text(convoy.ablaufpunkt),
        "ablaufzeit": f"{_datum(convoy.ablaufzeit)} {_zeit(convoy.ablaufzeit)}".strip(),
        "ablauffuehrer": _text(getattr(convoy, "ablaufführer", None)),
        "geschwindigkeit_innerorts": f"{convoy.speed_urban_kmh} km/h" if convoy.speed_urban_kmh else "",
        "geschwindigkeit_ausserorts": f"{convoy.speed_rural_kmh} km/h" if convoy.speed_rural_kmh else "",
        "abstand_innerorts": f"{convoy.spacing_urban_m} m" if convoy.spacing_urban_m else "",
        "abstand_ausserorts": f"{convoy.spacing_rural_m} m" if convoy.spacing_rural_m else "",
        "abstand_autobahn": f"{convoy.spacing_motorway_m} m" if convoy.spacing_motorway_m else "",
        "versorgung": _text(convoy.versorgung),
        "funkgruppe": _text(convoy.funkgruppe),
        "anlagen": _text(convoy.anlagen),
        "anzahl_fahrzeuge": str(len(vehicles)),
        "hoechstes_fahrzeug": f"{_komma(hoehe_m, 2)} m" if hoehe_m else "",
        "schwerstes_fahrzeug": f"{_komma(gewicht_t, 1)} t" if gewicht_t else "",
        # FwDV 100, Anlage 4 — dieselben Ableitungen und Vorgaben wie im PDF.
        "abgangsort": _text(pdf_svc.feld(convoy, "abgangsort")),
        "abgangsdatum": _datum(jetzt),
        "abgangszeit": _zeit(jetzt),
        "marschraum": _text(pdf_svc.marschraum(convoy, waypoints)),
        "karte": _text(pdf_svc.feld(convoy, "karte")),
        "lage_eigene": _text(pdf_svc.feld(convoy, "lage_eigene")),
        "kraefte": _text(pdf_svc.feld(convoy, "kraefte")),
        "marschentfernung": _km(dist_km) if dist_km else "",
        "marschfuehrer": _text(pdf_svc.feld(convoy, "marschfuehrer")),
        "einzelgruppen_fuehrer": _text(pdf_svc.feld(convoy, "einzelgruppen_fuehrer")),
        "schliessender": _text(pdf_svc.schliessender(vehicles)),
        "marschabstand": _text(pdf_svc.feld(convoy, "marschabstand")),
        "durchschnittsgeschwindigkeit": f"{schnitt} km/h" if schnitt else "",
        "beleuchtung": _text(pdf_svc.feld(convoy, "beleuchtung") or pdf_svc.BELEUCHTUNG_STANDARD),
        "marschueberwachung": _text(pdf_svc.feld(convoy, "marschueberwachung")),
        "besonderes": _text(pdf_svc.feld(convoy, "besonderes")),
        "verpflegung": _text(pdf_svc.feld(convoy, "verpflegung")),
        "betriebsstoff": _text(pdf_svc.feld(convoy, "betriebsstoff") or pdf_svc.BETRIEBSSTOFF_STANDARD),
        "instandsetzung": _text(pdf_svc.feld(convoy, "instandsetzung")),
        "aerztliche_versorgung": _text(pdf_svc.aerztliche_versorgung(convoy, vehicles)),
        "verbindungen": _text(pdf_svc.feld(convoy, "verbindungen")),
        "platz_fuehrung": _text(pdf_svc.platz_fuehrung(convoy, vehicles)),
        "verteiler": _text(pdf_svc.feld(convoy, "verteiler")),
        "unterschrift_name": _text(pdf_svc.feld(convoy, "unterschrift_name")),
        "unterschrift_dienststellung": _text(pdf_svc.feld(convoy, "unterschrift_dienststellung")),
    }

    fahrzeuge = [
        {
            "pos": str(v["position"] + 1),
            "name": _text(v.get("name")),
            "funkrufname": _text(v.get("callsign")),
            "kennzeichen": _text(v.get("license_plate")),
            "mobiltelefon": _text(v.get("mobile_phone")),
            "sonderfunktion": _text(SONDERFUNKTION_LABELS.get(v.get("sonderfunktion") or "", v.get("sonderfunktion"))),
            "rolle": _text(v.get("convoy_role")),
            "hoehe": f"{_komma(v['height_cm'] / 100, 2)} m" if v.get("height_cm") else "",
            "gewicht": f"{v['weight_kg']:,} kg".replace(",", ".") if v.get("weight_kg") else "",
        }
        for v in vehicles
    ]

    def _art(w: dict) -> str:
        art = TYPE_LABELS.get(w.get("type") or "", w.get("type") or "")
        if w.get("halt_purpose"):
            art += f" ({PURPOSE_LABELS.get(w['halt_purpose'], w['halt_purpose'])})"
        return _text(art)

    def _dauer(w: dict) -> str:
        return f"{w['hold_duration_min']} min" if w.get("hold_duration_min") else ""

    def _vermerk(w: dict) -> str:
        return _text(halt_vermerk(w.get("zusammengelegt"), w.get("hold_duration_min")))

    wegpunkte = [
        {
            "nr": str(i + 1),
            "name": _text(w.get("name")),
            "art": _art(w),
            "ankunft": _zeit(_iso(w.get("planned_arrival"))),
            "abfahrt": _zeit(_iso(w.get("planned_departure"))),
            "dauer": _dauer(w),
            "anmerkung": _text(w.get("notes")),
            "vermerk": _vermerk(w),
        }
        for i, w in enumerate(waypoints)
    ]
    durchlaufpunkte = [
        {
            "name": _text(w.get("name")),
            "zeit": _zeit(_iso(w.get("planned_arrival"))),
            "anmerkung": _text(w.get("notes")),
        }
        for w in waypoints if w.get("type") in ("checkpoint", "waypoint")
    ]
    def _pause(w: dict) -> dict:
        return {
            "ort": _text(w.get("name")),
            "art": _art(w),
            "dauer": _dauer(w),
            "ankunft": _zeit(_iso(w.get("planned_arrival"))),
            "vermerk": _vermerk(w),
        }

    marschpausen = [_pause(w) for w in waypoints if w.get("type") in ("stop", "technical_stop")]
    technische_halte, raste = (list(map(_pause, teil)) for teil in pdf_svc.marschpausen(waypoints))

    aktionen = {"abmelden": "Abmelden", "convoy_anmeldung": "Convoy Anmeldung"}
    kanaele = [
        {
            "km": _km(kw.get("km")),
            "aktion": aktionen.get(kw.get("typ"), "Anmelden"),
            "leitstelle": _text(kw.get("leitstelle_name")),
            "anrufgruppe": _text(kw.get("anrufgruppe")),
            "zusatzkanaele": "" if kw.get("typ") == "abmelden" else _text(", ".join(
                f"{z.get('name', 'Kanal')}: {z.get('kanal', '')}"
                for z in kw.get("zusatz_kanaele") or [] if isinstance(z, dict)
            )),
        }
        for kw in kanalwechsel or []
    ]

    stufen_hoehe = {"eng": "ENG – vor Ort prüfen", "knapp": "knapp", "unbekannt": "Fahrzeughöhe fehlt"}
    hoehen = [
        {
            "km": _km(e.get("km")),
            "hoehe": f"{_komma(e.get('hoehe_m') or 0, 1)} m",
            "spielraum": "" if e.get("spielraum_m") is None else f"{e['spielraum_m'] * 100:+.0f} cm",
            "hinweis": stufen_hoehe.get(e.get("stufe") or "", ""),
        }
        for e in hoehe_svc.hinweispflichtig(durchfahrtshoehen or [])
    ]
    stufen_gewicht = {"ueberschritten": "ÜBER DER GRENZE", "knapp": "knapp", "unbekannt": "Fahrzeuggewicht fehlt"}
    gewichte = [
        {
            "km": _km(e.get("km")),
            "grenze": ("Achse " if e.get("art") == "achslast" else "") + f"{_komma(e.get('grenze_t') or 0, 1)} t",
            "reserve": "" if e.get("reserve_t") is None else f"{e['reserve_t']:+.1f} t".replace(".", ","),
            "ausnahme": gewicht_svc.AUSNAHMEN.get(e.get("ausnahme") or "", ""),
            "hinweis": stufen_gewicht.get(e.get("stufe") or "", ""),
        }
        for e in gewicht_svc.hinweispflichtig(gewichtsgrenzen or [])
    ]
    # Aus der Route gelesen wie im PDF (pdf._durchfahrtsverbote) — die Argumente
    # bleiben die des PDF-Exports. Ein Lkw-Verbot, das nicht gilt, fehlt.
    verbote = [
        {
            "km": _km(e.get("km")),
            "beschraenkung": verbote_svc.text(e.get("art") or "", e.get("wert") or ""),
            "laenge": route_steps_svc.abschnitt_text(e.get("laenge_m")),
            "hinweis": "Fahrzeuggewicht fehlt" if e.get("stufe") == "unbekannt" else "",
        }
        for e in verbote_svc.hinweispflichtig(getattr(route, "durchfahrtsverbote", None) or [])
    ]

    return {
        "konvoi": konvoi,
        "organisation": {"name": _text(org_name)},
        "erstellt": {"datum": _datum(jetzt), "uhrzeit": _zeit(jetzt)},
        "fahrzeuge": fahrzeuge,
        "wegpunkte": wegpunkte,
        "durchlaufpunkte": durchlaufpunkte,
        "marschpausen": marschpausen,
        "technische_halte": technische_halte,
        "raste": raste,
        "kanalwechsel": kanaele,
        "durchfahrtshoehen": hoehen,
        "gewichtsgrenzen": gewichte,
        "durchfahrtsverbote": verbote,
        "linksabbieger": _linksabbieger(route),
        "baustellen": _baustellen(route),
        "teilungen": [
            {
                "art": t["art"], "ort": _text(t["ort"]), "datum": _datum(t["zeit"]), "zeit": _zeit(t["zeit"]),
                "gruppe": _text(t["gruppe"]), "fahrzeuge": _text(t["fahrzeuge"]), "hinweis": _text(t["hinweis"]),
            }
            for t in teilungen or []
        ],
    }


def beispiel_kontext() -> dict:
    """Ein Kontext, in dem jedes Feld gefüllt und jede Liste belegt ist — für
    den Probelauf beim Hochladen und die Vorschau der Beispielvorlage."""
    convoy = SimpleNamespace(
        name="Hilfskonvoi Ahrtal", organization="Kreisbrandinspektion Musterstadt",
        start_time=datetime(2026, 11, 7, 6, 30), lage="Hochwasser im Ahrtal.\nAnforderung über das Land.",
        auftrag="Verlegung des Abrollbehälter-Zugs in den Bereitstellungsraum Grafschaft.",
        marschform="geschlossener_verband", ablaufpunkt="Feuerwache Musterstadt",
        ablaufzeit=datetime(2026, 11, 7, 6, 45), ablaufführer="BI Muster",
        speed_urban_kmh=40, speed_rural_kmh=65, spacing_urban_m=15, spacing_rural_m=50,
        spacing_motorway_m=100, versorgung="Kraftstoffkarte im ELW.",
        funkgruppe="TMO 312_Musterstadt", anlagen="Roadbook, Fahrzeugliste",
        abgangsort="Musterstadt", marschraum="Grafschaft", karte="TK 1:50 000, Roadbook (Anlage)",
        lage_eigene="Abrollbehälter-Zug einsatzbereit, 2 Fahrzeuge.",
        kraefte="Der Zug wird der Einsatzleitung Ahrweiler unterstellt.",
        marschfuehrer="BI Muster", einzelgruppen_fuehrer="entfällt (geschlossener Verband)",
        marschabstand="entfällt",
        beleuchtung=None, marschueberwachung="Lotse an der AS Grafschaft.",
        besonderes="Baustelle A 3 bei Montabaur, einspurig.",
        verpflegung="Verpflegung am Technischen Halt.", betriebsstoff=None,
        instandsetzung="WLF übernimmt Abschleppen.", aerztliche_versorgung="RTW des Kreises am Schluss.",
        verbindungen="Lotsenstelle AS Grafschaft, Mobil +49 171 0000001.",
        platz_fuehrung="ELW an der Spitze",
        verteiler="Alle Fahrzeugführer, Einsatzleitung Ahrweiler",
        unterschrift_name="M. Muster", unterschrift_dienststellung="Kreisbrandinspektor",
    )
    route = SimpleNamespace(
        distance_m=412_300, duration_s=25_600, routing_params={"max_height_m": 3.4, "max_weight_t": 18.0},
        durchfahrtsverbote=[
            {"km": 411.6, "laenge_m": 650, "art": "zufahrt", "wert": "destination", "stufe": "betroffen"},
        ],
        linksabbieger=[
            {"km": 409.8, "m": 409_800, "lat": 50.55, "lon": 7.06, "strasse": "B 266",
             "von_strasse": "L 83", "stufe": "offen"},
        ],
        baustellen={
            "geprueft_at": "2026-11-06T13:05:00+00:00", "breite_m": 3.0, "gewicht_t": 16.0,
            "eintraege": [{"km": 212.4, "m": 212_400, "laenge_m": 3200, "breite_m": 3.0, "gewicht_t": None,
                           "stufe": "knapp", "gilt_von": "2026-10-10T00:00:00", "gilt_bis": "2027-08-28T00:00:00"}],
        },
    )
    waypoints = [
        {"name": "Feuerwache Musterstadt", "type": "waypoint", "planned_arrival": "2026-11-07T06:45:00"},
        {"name": "Rastplatz Hösbach", "type": "stop", "halt_purpose": "fuel",
         "hold_duration_min": 30, "planned_arrival": "2026-11-07T08:50:00",
         "planned_departure": "2026-11-07T09:20:00", "zusammengelegt": [{"kind": "tech", "duration_min": 30}]},
        {"name": "AS Montabaur", "type": "checkpoint", "planned_arrival": "2026-11-07T11:05:00",
         "notes": "Meldung an Führung"},
        {"name": "BR Grafschaft", "type": "stop", "halt_purpose": "rest", "hold_duration_min": 60,
         "planned_arrival": "2026-11-07T12:10:00"},
    ]
    vehicles = [
        {"position": 0, "name": "ELW 1", "callsign": "Florian Musterstadt 11/1", "license_plate": "MU-FW 111",
         "mobile_phone": "+49 171 0000000", "sonderfunktion": "spitzenführer", "convoy_role": "Führung",
         "height_cm": 280, "weight_kg": 4600},
        {"position": 1, "name": "WLF", "callsign": "Florian Musterstadt 66/1", "license_plate": "MU-FW 661",
         "mobile_phone": "", "sonderfunktion": "schließender", "convoy_role": "Transport",
         "height_cm": 340, "weight_kg": 18000},
    ]
    kanalwechsel = [
        {"km": 87.4, "typ": "anmelden", "leitstelle_name": "ILS Bayerischer Untermain",
         "anrufgruppe": "TMO 302", "zusatz_kanaele": [{"name": "Betrieb", "kanal": "TMO 303"}]},
    ]
    hoehen = [{"km": 203.5, "hoehe_m": 3.5, "spielraum_m": 0.1, "stufe": "knapp"}]
    gewichte = [{"km": 398.2, "grenze_t": 7.5, "reserve_t": -10.5, "art": "gewicht",
                 "ausnahme": "destination", "stufe": "ueberschritten"}]
    return kontext(
        convoy, waypoints, vehicles, route, kanalwechsel, hoehen, gewichte,
        org_name="Feuerwehr Musterstadt", jetzt=datetime(2026, 11, 6, 18, 0),
        teilungen=[{
            "art": "Teilung", "ort": "AS Montabaur", "zeit": datetime(2026, 11, 7, 11, 5), "gruppe": "Gruppe Mayen",
            "fahrzeuge": "WLF", "hinweis": "Ziel der Gruppe: Mayen",
        }],
    )


# ── Sandbox ──────────────────────────────────────────────────────────────

# Filter, die eine Vorlage braucht. Alles mit Breiten- oder Wiederholungs-
# angabe (center, indent, wordwrap, format, filesizeformat …) bleibt draußen.
_FILTER = frozenset({
    "default", "d", "upper", "lower", "title", "capitalize", "trim", "replace",
    "length", "count", "first", "last", "join", "e", "escape", "string",
    "truncate", "list", "sort", "reverse", "select", "reject", "selectattr",
    "rejectattr", "map", "unique", "int", "round", "abs", "batch", "slice",
})
# Methoden an Zeichenketten mit Breitenangabe.
_VERBOTENE_METHODEN = frozenset({
    "format", "format_map", "center", "ljust", "rjust", "zfill", "expandtabs",
})


class _Sandbox(ImmutableSandboxedEnvironment):
    intercepted_binops = frozenset({"*", "**", "%"})

    def call_binop(self, context, operator, left, right):
        if operator == "%" and isinstance(left, str):
            raise SecurityError("Formatieren mit % ist in Vorlagen nicht erlaubt")
        if operator == "**":
            if abs(left) > 1000 or abs(right) > 64:
                raise SecurityError("Zahl zu groß")
        if operator == "*":
            for seite, andere in ((left, right), (right, left)):
                if isinstance(seite, (str, list, tuple)) and isinstance(andere, int):
                    if len(seite) * andere > _MAX_PRODUKT:
                        raise SecurityError("Text zu lang")
        return super().call_binop(context, operator, left, right)

    # ``str.format`` reicht Jinja an ``is_safe_attribute`` vorbei
    # (``wrap_str_format``), deshalb wird schon beim Zugriff gesperrt.
    def getattr(self, obj, attribute):
        if isinstance(obj, str) and attribute in _VERBOTENE_METHODEN:
            return self.unsafe_undefined(obj, attribute)
        return super().getattr(obj, attribute)

    def getitem(self, obj, argument):
        if isinstance(obj, str) and argument in _VERBOTENE_METHODEN:
            return self.unsafe_undefined(obj, argument)
        return super().getitem(obj, argument)


def _umgebung() -> _Sandbox:
    env = _Sandbox(undefined=StrictUndefined, autoescape=True)
    for name in ("range", "lipsum", "cycler", "joiner"):
        env.globals.pop(name, None)
    env.filters = {k: v for k, v in env.filters.items() if k in _FILTER}
    return env


# ── Prüfen und Füllen ────────────────────────────────────────────────────


def pruefe_datei(daten: bytes) -> None:
    """Ist das ein Word-Dokument, das wir öffnen wollen? Ohne die Vorlage zu
    rendern — das tut ``pruefe`` danach."""
    if len(daten) > MAX_BYTES:
        raise VorlageFehler(f"Die Datei ist zu groß (höchstens {MAX_BYTES // (1024 * 1024)} MB).")
    try:
        zf = zipfile.ZipFile(io.BytesIO(daten))
    except zipfile.BadZipFile:
        raise VorlageFehler("Das ist keine .docx-Datei. Bitte in Word als „Word-Dokument (*.docx)“ speichern.")
    with zf:
        eintraege = zf.infolist()
        if len(eintraege) > MAX_EINTRAEGE or sum(e.file_size for e in eintraege) > MAX_ENTPACKT:
            raise VorlageFehler("Die Datei ist entpackt zu groß.")
        namen = {e.filename for e in eintraege}
        if "[Content_Types].xml" not in namen or "word/document.xml" not in namen:
            raise VorlageFehler("Das ist keine .docx-Datei. Bitte in Word als „Word-Dokument (*.docx)“ speichern.")
        typen = zf.read("[Content_Types].xml").decode("utf-8", "replace")
        if any(n.lower().endswith("vbaproject.bin") for n in namen) or "macroEnabled" in typen:
            raise VorlageFehler("Vorlagen mit Makros (.docm) werden nicht angenommen.")
        if _HAUPTDOKUMENT not in typen:
            raise VorlageFehler("Das ist kein Word-Dokument (.docx). Dokumentvorlagen (.dotx) bitte als .docx speichern.")


def _fehlertext(exc: Exception) -> str:
    if isinstance(exc, UndefinedError):
        m = re.search(r"has no attribute '([^']+)'", str(exc)) or re.search(r"'([^']+)' is undefined", str(exc))
        name = m.group(1) if m else str(exc)
        return f"Unbekanntes Feld „{name}“. Die verfügbaren Felder stehen in der Beispielvorlage."
    if isinstance(exc, SecurityError):
        return f"In der Vorlage steht ein Ausdruck, der nicht erlaubt ist: {exc}"
    text = getattr(exc, "message", None) or str(exc)
    zusatz = ""
    kontext_zeilen = [z.strip() for z in getattr(exc, "docx_context", []) or [] if z.strip()]
    if kontext_zeilen:
        zusatz = f" — in der Nähe von: „{' '.join(kontext_zeilen)[:160]}“"
    return f"Fehler in einem Platzhalter: {text}{zusatz}"


def _fuellen(vorlage: bytes, werte: dict) -> bytes:
    from docxtpl import DocxTemplate

    try:
        tpl = DocxTemplate(io.BytesIO(vorlage))
        tpl.render(werte, jinja_env=_umgebung(), autoescape=True)
        aus = io.BytesIO()
        tpl.save(aus)
    except (TemplateError, SecurityError) as exc:
        raise VorlageFehler(_fehlertext(exc)) from exc
    except RecursionError as exc:
        raise VorlageFehler("Die Vorlage ruft sich endlos selbst auf.") from exc
    except MemoryError:
        raise
    except Exception as exc:  # beschädigtes XML, fehlende Teile …
        raise VorlageFehler(f"Die Vorlage lässt sich nicht verarbeiten ({type(exc).__name__}).") from exc
    return aus.getvalue()


def _kind(verbindung, vorlage: bytes, werte: dict, speicher: int) -> None:
    """Läuft im Kindprozess: Speicher deckeln, füllen, Ergebnis zurückschicken."""
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (speicher, speicher))
    except (ImportError, ValueError, OSError):
        pass  # ohne Deckel bleibt die Frist
    try:
        verbindung.send(("ok", _fuellen(vorlage, werte)))
    except VorlageFehler as exc:
        verbindung.send(("fehler", str(exc)))
    except MemoryError:
        verbindung.send(("fehler", "Die Vorlage braucht beim Füllen zu viel Speicher."))
    finally:
        verbindung.close()


def fuellen(vorlage: bytes, werte: dict, frist_s: float | None = None) -> bytes:
    """Die Vorlage mit ``werte`` (aus ``kontext()``) füllen; das fertige ``.docx``.

    Gefüllt wird in einem eigenen Prozess mit Frist und Speicherdeckel: Die
    Sandbox hält Python-Interna und große Texte fern, aber nicht die Rechenzeit
    — ein Makro, das sich zweimal selbst aufruft, oder fünf verschachtelte
    Schleifen über die Zeichen eines Freitexts liefen ohne Ende. Ein Thread
    ließe sich nicht abbrechen, ein Prozess schon. Blockiert, deshalb aus
    ``run_in_executor`` aufrufen."""
    ctx = multiprocessing.get_context("spawn")
    lesen, schreiben = ctx.Pipe(duplex=False)
    prozess = ctx.Process(target=_kind, args=(schreiben, vorlage, werte, SPEICHER_BYTES), daemon=True)
    prozess.start()
    schreiben.close()
    try:
        if not lesen.poll(FRIST_S if frist_s is None else frist_s):
            raise VorlageFehler(
                "Die Vorlage braucht zu lange zum Füllen — vermutlich eine Schleife oder ein Makro, "
                "das sich zu oft wiederholt."
            )
        art, inhalt = lesen.recv()
    except EOFError:
        # Das Kind ist ohne Antwort gestorben — meist am Speicherdeckel.
        raise VorlageFehler("Die Vorlage ließ sich nicht füllen (zu viel Speicher?).") from None
    finally:
        lesen.close()
        if prozess.is_alive():
            prozess.kill()
        prozess.join(5)
    if art != "ok":
        raise VorlageFehler(inhalt)
    return inhalt


def pruefe(vorlage: bytes) -> None:
    """Datei prüfen und einmal mit dem Beispielkontext füllen. Wirft
    ``VorlageFehler`` mit einer Meldung für den Org-Admin."""
    pruefe_datei(vorlage)
    fuellen(vorlage, beispiel_kontext())


# ── Beispielvorlage ──────────────────────────────────────────────────────


def beispielvorlage() -> bytes:
    """Eine ``.docx`` in der Gliederung des eingebauten Marschbefehls (FwDV 100,
    Anlage 4), mit
    Platzhaltern statt Werten und einer Feldübersicht am Ende, die beim
    Export nicht mitgedruckt wird."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor

    doc = Document()
    stil = doc.styles["Normal"]
    stil.font.name = "Arial"
    stil.font.size = Pt(10)

    def absatz(text: str = "", fett: bool = False, ausrichtung=None):
        p = doc.add_paragraph()
        if text:
            r = p.add_run(text)
            r.bold = fett
        if ausrichtung is not None:
            p.alignment = ausrichtung
        return p

    def steuer(text: str):
        """Eine Steuerzeile wie ``{%p if … %}`` — fällt beim Export samt Absatz weg."""
        p = doc.add_paragraph()
        r = p.add_run(text)
        r.font.color.rgb = RGBColor(0x88, 0x88, 0x88)
        r.font.size = Pt(8)

    def tabelle(spalten: list[tuple[str, str]], liste: str, var: str):
        """Kopfzeile, eine Zeile je Eintrag von ``liste``. Die Zeilen mit
        ``{%tr … %}`` fallen beim Export weg."""
        t = doc.add_table(rows=4, cols=len(spalten))
        t.style = "Table Grid"
        for i, (titel, feld) in enumerate(spalten):
            kopf = t.rows[0].cells[i].paragraphs[0].add_run(titel)
            kopf.bold = True
            t.rows[2].cells[i].text = f"{{{{ {var}.{feld} }}}}"
        t.rows[1].cells[0].text = f"{{%tr for {var} in {liste} %}}"
        t.rows[3].cells[0].text = "{%tr endfor %}"
        for zeile in (1, 3):
            for zelle in t.rows[zeile].cells[1:]:
                zelle.text = ""
        return t

    doc.add_heading("MARSCHBEFEHL", level=0).alignment = WD_ALIGN_PARAGRAPH.CENTER
    # Kopf nach FwDV 100, Anlage 4
    absatz("{{ konvoi.befehlende_stelle }}", fett=True)
    absatz("(Befehlende Stelle, taktische Bezeichnung)")
    absatz("{{ [konvoi.abgangsort, konvoi.abgangsdatum, konvoi.abgangszeit] | select | join(', ') }} Uhr",
           ausrichtung=WD_ALIGN_PARAGRAPH.RIGHT)
    absatz("(Abgangsort, Abgangsdatum, Abgangszeit)", ausrichtung=WD_ALIGN_PARAGRAPH.RIGHT)
    absatz("Marschverband: {{ konvoi.name }}")
    absatz("Befehl für den Marsch in den Raum {{ konvoi.marschraum }}", fett=True,
           ausrichtung=WD_ALIGN_PARAGRAPH.CENTER)
    absatz("Karte: {{ konvoi.karte }}", ausrichtung=WD_ALIGN_PARAGRAPH.CENTER)

    doc.add_heading("1. Lage", level=1)
    absatz("Gefahren- / Schadenlage: {{ konvoi.lage }}")
    absatz("Eigene Lage: {{ konvoi.lage_eigene }}")

    doc.add_heading("2. Auftrag", level=1)
    absatz("Zuteilung, Unterstellung und Abgabe von Kräften: {{ konvoi.kraefte }}")
    absatz("Erhaltener Auftrag: {{ konvoi.auftrag }}")

    doc.add_heading("3. Durchführung", level=1)
    absatz("Marschziel: {{ konvoi.marschziel }}")
    absatz("Marschweg: {{ konvoi.marschweg }}")
    absatz("Marschentfernung: {{ konvoi.marschentfernung }}")
    absatz("Marschform: {{ konvoi.marschform }}")
    absatz("Marschfolge:")
    tabelle([("Pos.", "pos"), ("Funkrufname", "funkrufname"), ("Kennzeichen", "kennzeichen"),
             ("Mobiltelefon", "mobiltelefon"), ("Sonderfunktion", "sonderfunktion")], "fahrzeuge", "f")
    absatz("Marschführer/in: {{ konvoi.marschfuehrer }}")
    absatz("Führer/innen der Einzelgruppen: {{ konvoi.einzelgruppen_fuehrer }}")
    absatz("Schließende/r: {{ konvoi.schliessender }}")
    absatz("Marschabstand: {{ konvoi.marschabstand }}")
    absatz("Fahrzeugabstand: innerorts {{ konvoi.abstand_innerorts }}, außerorts {{ konvoi.abstand_ausserorts }}, "
           "Autobahn {{ konvoi.abstand_autobahn }}")
    absatz("Ablaufpunkt: {{ konvoi.ablaufpunkt }}")
    absatz("Ablaufzeit: {{ konvoi.ablaufzeit }}")
    absatz("Ablaufführer/in: {{ konvoi.ablauffuehrer }}")
    absatz("Marschgeschwindigkeit: {{ konvoi.durchschnittsgeschwindigkeit }} (theoretische "
           "Durchschnittsgeschwindigkeit); höchstens innerorts {{ konvoi.geschwindigkeit_innerorts }}, "
           "außerorts {{ konvoi.geschwindigkeit_ausserorts }}. Die jeweils gültige Höchstgeschwindigkeit "
           "darf nicht überschritten werden.")
    absatz("Beleuchtung: {{ konvoi.beleuchtung }}")
    absatz("Marschüberwachung und Verkehrssicherung: {{ konvoi.marschueberwachung }}")
    absatz("Marschpausen:")
    absatz("a) Technische Halte")
    steuer("{%p if technische_halte %}")
    tabelle([("Ort", "ort"), ("Art", "art"), ("Ankunft", "ankunft"), ("Dauer", "dauer"), ("Hinweis", "vermerk")],
            "technische_halte", "t")
    steuer("{%p endif %}")
    absatz("b) Raste")
    steuer("{%p if raste %}")
    tabelle([("Ort", "ort"), ("Art", "art"), ("Ankunft", "ankunft"), ("Dauer", "dauer"), ("Hinweis", "vermerk")],
            "raste", "r")
    steuer("{%p endif %}")
    absatz("Besondere Einzelheiten je nach Lage: {{ konvoi.besonderes }}")

    steuer("{%p if durchlaufpunkte %}")
    doc.add_heading("Durchlaufpunkte", level=2)
    tabelle([("Durchlaufpunkt", "name"), ("Geplante Durchlaufzeit", "zeit"), ("Anmerkungen", "anmerkung")],
            "durchlaufpunkte", "d")
    steuer("{%p endif %}")

    steuer("{%p if teilungen %}")
    doc.add_heading("Teilungen und Treffpunkte", level=2)
    tabelle([("Was", "art"), ("Ort", "ort"), ("Datum", "datum"), ("Zeit", "zeit"), ("Gruppe", "gruppe"),
             ("Fahrzeuge", "fahrzeuge"), ("Hinweis", "hinweis")], "teilungen", "t")
    steuer("{%p endif %}")

    doc.add_heading("Fahrzeuge im Verband", level=2)
    tabelle([("Pos", "pos"), ("Fahrzeug", "name"), ("Kennzeichen", "kennzeichen"), ("Höhe", "hoehe"),
             ("Gewicht", "gewicht"), ("Aufgabe / Rolle", "rolle")], "fahrzeuge", "f")

    steuer("{%p if durchfahrtshoehen %}")
    doc.add_heading("Durchfahrtshöhen", level=2)
    absatz("Höchstes Fahrzeug: {{ konvoi.hoechstes_fahrzeug }}")
    tabelle([("km", "km"), ("Höhe", "hoehe"), ("Spielraum", "spielraum"), ("Hinweis", "hinweis")],
            "durchfahrtshoehen", "h")
    steuer("{%p endif %}")

    steuer("{%p if gewichtsgrenzen %}")
    doc.add_heading("Gewichtsgrenzen", level=2)
    absatz("Schwerstes Fahrzeug: {{ konvoi.schwerstes_fahrzeug }}")
    tabelle([("km", "km"), ("Grenze", "grenze"), ("Reserve", "reserve"), ("Ausnahme", "ausnahme"),
             ("Hinweis", "hinweis")], "gewichtsgrenzen", "g")
    steuer("{%p endif %}")

    steuer("{%p if durchfahrtsverbote %}")
    doc.add_heading("Lkw-Verbote und Zufahrtsbeschränkungen", level=2)
    absatz("Die Route meidet sie, wo es einen anderen Weg gibt; diese ließen sich nicht umfahren.")
    tabelle([("km", "km"), ("Beschränkung", "beschraenkung"), ("Länge", "laenge"), ("Hinweis", "hinweis")],
            "durchfahrtsverbote", "v")
    steuer("{%p endif %}")

    steuer("{%p if linksabbieger %}")
    doc.add_heading("Linksabbiegen über Gegenverkehr", level=2)
    absatz("Hier biegt der Verband von einer Nebenstraße links auf eine Bundes- oder Kraftfahrstraße ein.")
    tabelle([("km", "km"), ("Stelle", "text"), ("Hinweis", "hinweis")], "linksabbieger", "la")
    steuer("{%p endif %}")

    steuer("{%p if baustellen %}")
    doc.add_heading("Autobahn: Baustellen und Sperrungen", level=2)
    absatz("Stand der Meldungen je Zeile. Vor dem Abmarsch neu prüfen; maßgeblich ist die Beschilderung vor Ort.")
    tabelle([("km", "km"), ("Grenze", "grenze"), ("Zeitraum", "zeitraum"), ("Länge", "laenge"),
             ("Hinweis", "hinweis"), ("Stand", "stand")], "baustellen", "b")
    steuer("{%p endif %}")

    doc.add_heading("4. Versorgung", level=1)
    absatz("Verpflegung: {{ konvoi.verpflegung }}")
    absatz("Betriebsstoff: {{ konvoi.betriebsstoff }}")
    absatz("Instandsetzungsdienst: {{ konvoi.instandsetzung }}")
    absatz("Ärztliche Versorgung: {{ konvoi.aerztliche_versorgung }}")
    steuer("{%p if konvoi.versorgung %}")
    absatz("Ergänzend: {{ konvoi.versorgung }}")
    steuer("{%p endif %}")

    doc.add_heading("5. Führung und Verbindung", level=1)
    absatz("Kommunikationsverbindungen während des Marsches: Funkgruppe {{ konvoi.funkgruppe }}")
    steuer("{%p if kanalwechsel %}")
    tabelle([("km", "km"), ("Aktion", "aktion"), ("Leitstelle", "leitstelle"), ("Anrufgruppe", "anrufgruppe"),
             ("Weitere Kanäle", "zusatzkanaele")], "kanalwechsel", "k")
    steuer("{%p endif %}")
    absatz("Sonstige Verbindungen, Lotsenstellen und Verkehrsleitpunkte: {{ konvoi.verbindungen }}")
    absatz("Platz der Führungskraft: {{ konvoi.platz_fuehrung }}")

    doc.add_heading("Anlagen", level=1)
    absatz("{{ konvoi.anlagen }}")
    doc.add_heading("Verteiler", level=1)
    absatz("{{ konvoi.verteiler }}")

    absatz()
    absatz("Unterschrift", ausrichtung=WD_ALIGN_PARAGRAPH.RIGHT)
    absatz()
    absatz("______________________________", ausrichtung=WD_ALIGN_PARAGRAPH.RIGHT)
    absatz("{{ [konvoi.unterschrift_name, konvoi.unterschrift_dienststellung] | select | join(', ') }}",
           ausrichtung=WD_ALIGN_PARAGRAPH.RIGHT)
    absatz("(Name, Dienststellung)", ausrichtung=WD_ALIGN_PARAGRAPH.RIGHT)
    absatz("Erstellt mit ConvoyPlan am {{ erstellt.datum }} um {{ erstellt.uhrzeit }} Uhr")

    # Feldübersicht — steht in der Datei, nicht im Export. Im Erklärtext
    # stehen bewusst keine Steuerzeilen ({%p …%}, {%tr …%}): docxtpl schreibt
    # sie vor Jinja um, auch in einem Block, der nie gedruckt wird, und ein
    # {%tr außerhalb einer Tabelle griffe in die Tabelle davor.
    steuer("{%p if false %}")
    doc.add_page_break()
    doc.add_heading("Feldübersicht (wird beim Export nicht gedruckt)", level=1)
    absatz(
        "Diese Seite steht zwischen den beiden grauen Steuerzeilen darüber und am Ende und fällt "
        "beim Export weg. Sie kann gelöscht werden — dann beide Steuerzeilen mit löschen."
    )
    absatz("So funktionieren Platzhalter:", fett=True)
    for zeile in (
        "Ein Feld steht in doppelten geschweiften Klammern, z. B. {{ konvoi.name }}. "
        "Schriftart, Größe und Farbe des Platzhalters gelten auch für den eingesetzten Wert.",
        "Die grauen Steuerzeilen („if“ … „endif“) zeigen einen Abschnitt nur, wenn das Feld gefüllt "
        "ist. Sie stehen in einem eigenen Absatz und fallen beim Export samt Absatz weg.",
        "Tabellen mit einer Zeile je Fahrzeug, Halt usw.: Die Zeile mit „for“ über und die mit "
        "„endfor“ unter der Zeile mit den Feldern stehen lassen; Spalten dürfen hinzu oder weg. "
        "Wie das aussieht, zeigt die Tabelle „Marschfolge“.",
        "Fehlt ein Wert, bleibt das Feld leer. Einen Ersatz setzt {{ konvoi.funkgruppe or '-' }}.",
        "Anführungszeichen in Platzhaltern sind gerade (' oder \"), nicht typografisch — Word ersetzt "
        "sie beim Tippen, das lässt sich mit Strg+Z direkt danach rückgängig machen.",
        "Tippfehler meldet ConvoyPlan schon beim Hochladen.",
    ):
        doc.add_paragraph(zeile, style="List Bullet")

    for gruppe, titel, felder in GRUPPEN:
        doc.add_heading(titel, level=2)
        t = doc.add_table(rows=1, cols=2)
        t.style = "Table Grid"
        t.rows[0].cells[0].text = "Platzhalter"
        t.rows[0].cells[1].text = "Inhalt"
        for f in felder:
            z = t.add_row().cells
            z[0].text = f"{{{{ {gruppe}.{f.name} }}}}"
            z[1].text = f.beschreibung
    for li in LISTEN:
        var = li.name[0]
        doc.add_heading(f"Liste „{li.name}“ — {li.beschreibung}", level=2)
        absatz(f"In der for-Zeile der Tabelle: „for {var} in {li.name}“; "
               f"„{li.name}“ allein in einer if-Zeile heißt: nur, wenn die Liste Einträge hat.")
        t = doc.add_table(rows=1, cols=2)
        t.style = "Table Grid"
        t.rows[0].cells[0].text = "Platzhalter"
        t.rows[0].cells[1].text = "Inhalt"
        for f in li.felder:
            z = t.add_row().cells
            z[0].text = f"{{{{ {var}.{f.name} }}}}"
            z[1].text = f.beschreibung
    steuer("{%p endif %}")

    aus = io.BytesIO()
    doc.save(aus)
    return aus.getvalue()
