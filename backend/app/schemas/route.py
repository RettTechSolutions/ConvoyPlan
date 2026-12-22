import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel


class FuelStopPosition(BaseModel):
    lat: float
    lon: float


class VehicleRangeInfo(BaseModel):
    name: str
    callsign: str | None
    range_km: float
    using_defaults: bool = False
    propulsion: str = "combustion"


class RastplatzVorschlag(BaseModel):
    """Ein Rastplatz vor dem fälligen Punkt eines Halts (services/rastplatz_empfehlung.py)."""

    id: str
    name: str
    art: str
    lat: float
    lon: float
    km: float
    vor_km: float  # so weit vor dem fälligen Punkt
    abstand_m: int  # von der Route
    stellplaetze_lkw: int | None = None
    reicht: bool | None = None  # Lkw-Stellplätze ≥ Fahrzeuge im Verband; None = unbekannt
    richtung: str | None = None
    versorgung: list[str] = []
    hinweis: str | None = None
    quelle: str = "redaktion"  # 'osm': © OpenStreetMap-Mitwirkende, ODbL
    quelle_sid: bool = False  # Daten aus dem Stellplatz-Informationsdienst von Toll Collect


class DurationHalt(BaseModel):
    stop_km: float
    stop_position: FuelStopPosition | None
    duration_min: int
    # tech = Technischer Halt (WOLKE), break = Lenkzeitunterbrechung,
    # daily_rest = Tagesruhezeit
    kind: Literal["tech", "break", "daily_rest"] = "tech"
    # Rückwärtskompatibel: True für Lenkpause und Tagesruhezeit
    is_rest: bool = False
    # Kumulierte Lenkzeit bis zu diesem Halt
    after_drive_s: int = 0
    # Halt erfüllt (auch) die Lenkzeitunterbrechung
    covers_break: bool = False
    # Rastplätze für Großfahrzeuge vor dem fälligen Punkt (gepflegter Datensatz)
    rastplaetze: list[RastplatzVorschlag] = []


class ZusammengelegterHalt(BaseModel):
    """Ein fälliger Halt, der in einem geplanten Wegpunkt aufgeht (Tankhalt + TH)."""
    waypoint_id: str | None
    kind: Literal["tech", "break", "daily_rest"]
    # Dauer, die der Halt für sich empfohlen hätte
    duration_min: int
    faellig_km: float


class FaehreEntry(BaseModel):
    """Eine Fährüberfahrt auf der Route (services/faehre.py)."""
    km: float
    von_m: int
    bis_m: int
    laenge_km: float
    dauer_s: int
    lat: float
    lon: float
    ziel_lat: float
    ziel_lon: float
    # Dauer aus Länge und ERSATZ_KMH geschätzt, weil GraphHopper keine passende kannte.
    geschaetzt: bool = False


class NeuVerteilen(BaseModel):
    """Übernommene Halte, die nach einer neuen Route nicht mehr passen
    (``services/halte_vorschlag.py``). ``neu`` zählt die Halte, die das
    Neuverteilen dafür anlegt."""
    veraltet: list[str]
    neu: int


class FuelAnalysis(BaseModel):
    vehicles_with_range: list[VehicleRangeInfo]
    min_range_km: float | None
    route_distance_km: float
    fuel_stop_needed: bool
    fuel_stop_km: float | None
    fuel_stop_position: FuelStopPosition | None
    limiting_vehicle: str | None
    limiting_propulsion: str = "combustion"
    has_default_values: bool = False
    vehicles_without_data: int = 0
    recommended_stop_duration_min: int | None = None
    duration_halt_needed: bool = False
    duration_halts: list[DurationHalt] = []
    zusammengelegt: list[ZusammengelegterHalt] = []
    neu_verteilen: NeuVerteilen | None = None
    rest_needed: bool = False


class KanalwechselEntry(BaseModel):
    km: float
    lat: float
    lon: float
    leitstelle_id: str
    leitstelle_name: str
    anrufgruppe: str
    # Weitere hinterlegte Funkgruppen der Leitstelle:
    # [{"name": "Führungskanal", "kanal": "469"}, …]
    zusatz_kanaele: list[dict] = []
    # "convoy_anmeldung" = Anmeldung des Verbands bei der Start-Leitstelle,
    # "anmelden" = Wechsel zur neuen Leitstelle, "abmelden" = Abmeldung bei
    # der alten. Default für Routen, die vor Einführung des Feldes berechnet
    # wurden.
    typ: Literal["anmelden", "abmelden", "convoy_anmeldung"] = "anmelden"


class DurchfahrtshoeheEntry(BaseModel):
    km: float
    # Meter ab Start; fehlt bei Routen, die vor Migration 0056 berechnet wurden.
    m: int | None = None
    lat: float
    lon: float
    laenge_m: int
    # Die Teilstrecke [[lon, lat], …], ausgedünnt; fehlt bei älteren Routen.
    linie: list[list[float]] | None = None
    # Angeschriebene Höhe aus OSM, im Graphen auf 0,1 m gerundet.
    hoehe_m: float
    # Höhe minus höchstes Fahrzeug; None ohne erfasste Fahrzeughöhe.
    spielraum_m: float | None = None
    stufe: Literal["eng", "knapp", "frei", "unbekannt"]


class DurchfahrtsverbotEntry(BaseModel):
    """Lkw-Verbot oder Zufahrtsbeschränkung an der Route (services/durchfahrtsverbote.py)."""

    km: float
    m: int
    lat: float
    lon: float
    laenge_m: int
    linie: list[list[float]] | None = None
    # "lkw": OSM hgv (Zeichen 253, gilt über 3,5 t); "zufahrt": motor_vehicle/access.
    art: Literal["lkw", "zufahrt"]
    # GraphHoppers Wert, klein geschrieben: "no", "destination", "delivery" …
    wert: str
    stufe: Literal["betroffen", "unbekannt", "frei"]


class LinksabbiegerEntry(BaseModel):
    """Linksabbiegen über Gegenverkehr auf eine Hauptstraße (services/linksabbieger.py)."""

    km: float
    m: int
    lat: float
    lon: float
    strasse: str
    von_strasse: str
    # "offen": lässt sich meiden; "nicht_umfahrbar": gemieden, aber ohne Alternative.
    stufe: Literal["offen", "nicht_umfahrbar"]


class GewichtsgrenzeEntry(BaseModel):
    km: float
    m: int
    lat: float
    lon: float
    laenge_m: int
    # Die Teilstrecke [[lon, lat], …], ausgedünnt; fehlt bei älteren Routen.
    linie: list[list[float]] | None = None
    # Grenze aus OSM (maxweight, auch Lkw-Verbote), auf 0,1 t gerundet.
    grenze_t: float
    # Grenze minus schwerstes Fahrzeug; None ohne erfasstes Fahrzeuggewicht.
    reserve_t: float | None = None
    # "destination" (Anlieger frei), "delivery", "forestry" oder None.
    ausnahme: str | None = None
    stufe: Literal["ueberschritten", "knapp", "frei", "unbekannt"]
    # "gewicht" (Gesamtgewicht, maxweight) oder "achslast" (maxaxleload).
    art: Literal["gewicht", "achslast"] = "gewicht"


class BrueckeEntry(BaseModel):
    km: float
    m: int
    lat: float
    lon: float
    # Eisenbahnbrücke, Straßenbrücke, Fuß-/Radwegbrücke … — bei mehreren
    # Wegen an einer Stelle mit " / " verbunden.
    art: str
    name: str | None = None
    osm_ids: list[int] = []
    # Liegt auf Autobahn oder Kraftfahrstraße — dort gezählt, nicht gelistet.
    schnellstrasse: bool = False


class BrueckenPruefung(BaseModel):
    geprueft_at: datetime
    eintraege: list[BrueckeEntry] = []


class BaustelleEntry(BaseModel):
    """Autobahnbaustelle auf der Strecke (services/baustellen.py)."""

    km: float
    m: int
    lat: float
    lon: float
    laenge_m: int
    linie: list[list[float]] | None = None
    # baustelle: mit Breite/Gewicht; alles andere ist gesperrt.
    art: Literal["baustelle", "sperrung", "auffahrt", "abfahrt", "rampe"] = "baustelle"
    titel: str
    # Zulässige Breite und Gewicht aus dem Meldungstext; None = nicht genannt.
    breite_m: float | None = None
    gewicht_t: float | None = None
    spielraum_m: float | None = None
    reserve_t: float | None = None
    # "pruefen": überschritten, aber die Meldung sagt nicht, welche Fahrtrichtung.
    # "zeit": Sperrung nahe der Durchfahrt, oder ohne Startzeit.
    stufe: Literal["gesperrt", "zeit", "pruefen", "knapp", "unbekannt", "frei"]
    # Der Zeitraum ließ sich nicht lesen; die Stelle steht dann vorsorglich da.
    zeit_unklar: bool = False
    # Ortszeit ohne Zone, wie der Zeitplan.
    gilt_von: datetime | None = None
    gilt_bis: datetime | None = None


class BaustellenPruefung(BaseModel):
    # Wann die Meldungen von der Autobahn GmbH geholt wurden.
    geprueft_at: datetime
    # Womit verglichen wurde: das breiteste und schwerste Fahrzeug, der Abmarsch.
    # Weicht das vom heutigen Stand ab, gehört neu geprüft.
    breite_m: float | None = None
    gewicht_t: float | None = None
    ohne_breite: int = 0
    abmarsch: datetime | None = None
    eintraege: list[BaustelleEntry] = []
    # Laufende Baumaßnahmen, deren spätere Bauphase noch keine Werte nennt.
    folgephasen: int = 0
    # Autobahnen, deren Meldungen nicht abrufbar waren.
    ausgefallen: list[str] = []


class RouteResponse(BaseModel):
    id: uuid.UUID
    convoy_id: uuid.UUID
    distance_m: int | None
    duration_s: int | None
    routing_params: dict[str, Any] | None
    geojson: dict | None = None
    fuel_analysis: FuelAnalysis | None = None
    kanalwechsel: list[KanalwechselEntry] = []
    # None = nicht ermittelt (alte oder importierte Route), [] = keine bekannte
    # Höhenbeschränkung auf der Strecke.
    durchfahrtshoehen: list[DurchfahrtshoeheEntry] | None = None
    # None = noch nicht gesucht (POST …/route/bruecken)
    bruecken: BrueckenPruefung | None = None
    # None = noch nicht geprüft (POST …/route/baustellen)
    baustellen: BaustellenPruefung | None = None
    # None = nicht ermittelt, [] = keine bekannte Gewichtsgrenze.
    gewichtsgrenzen: list[GewichtsgrenzeEntry] | None = None
    # None = nicht ermittelt, [] = kein bekanntes Lkw-Verbot, keine Zufahrtsbeschränkung.
    durchfahrtsverbote: list[DurchfahrtsverbotEntry] | None = None
    linksabbieger: list[LinksabbiegerEntry] | None = None
    # None = nicht ermittelt, [] = keine Fähre. duration_s enthält die Überfahrten.
    faehren: list[FaehreEntry] | None = None
    # Abmarschzeit und geplante Ankunft am Ziel. Beide werden auf derselben
    # Zeitbasis wie die Wegpunkt-Zeiten berechnet, damit der Zeitplan konsistent
    # dargestellt wird. planned_arrival = Abmarsch + Fahrzeit + alle Haltezeiten.
    planned_departure: datetime | None = None
    planned_arrival: datetime | None = None

    model_config = {"from_attributes": True}
