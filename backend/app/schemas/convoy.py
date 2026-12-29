import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.vehicle import VehicleResponse
from app.schemas.waypoint import WaypointResponse
from app.services.linksabbieger import MAX_PUNKTE
from app.services.staerke import MAX_JE_ROLLE


class KreuzungPunkt(BaseModel):
    """Eine gemiedene Kreuzung (services/linksabbieger.py)."""

    model_config = ConfigDict(extra="forbid")

    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    name: str = Field(default="", max_length=120)


class PointSchema(BaseModel):
    lat: float
    lon: float


# Die Felder des Marschbefehls (services/pdf.py, FwDV 100 Anlage 4). Alle
# nullbar; ``update_convoy`` leert sie bei mitgeschicktem ``null``.
MARSCHBEFEHL_FELDER = frozenset({
    "lage", "auftrag", "marschform", "ablaufpunkt", "ablaufzeit", "ablaufführer",
    "versorgung", "funkgruppe", "anlagen",
    "abgangsort", "marschraum", "karte", "lage_eigene", "kraefte", "marschfuehrer",
    "einzelgruppen_fuehrer", "marschabstand", "beleuchtung", "marschueberwachung",
    "besonderes", "verpflegung", "betriebsstoff", "instandsetzung", "aerztliche_versorgung",
    "verbindungen", "platz_fuehrung", "verteiler", "unterschrift_name",
    "unterschrift_dienststellung",
})


class ConvoyCreate(BaseModel):
    name: str
    organization: str | None = None
    organization_id: uuid.UUID | None = None
    start_time: datetime | None = None
    # Zur Startzeit von selbst aktivieren (services/auto_aktivierung.py).
    auto_aktivieren: bool = False
    start_point: PointSchema | None = None
    end_point: PointSchema | None = None
    speed_urban_kmh: int = 40
    speed_rural_kmh: int = 65
    # "bundesstrasse"/"landstrasse" are legacy values, mapped to "standard"
    road_preference: Literal["standard", "schnell", "kuerzeste", "bundesstrasse", "landstrasse"] = "standard"
    spacing_urban_m: int = 15
    spacing_rural_m: int = 50
    spacing_motorway_m: int = 100
    lage: str | None = None
    auftrag: str | None = None
    marschform: str | None = None
    ablaufpunkt: str | None = None
    ablaufzeit: datetime | None = None
    ablaufführer: str | None = None
    versorgung: str | None = None
    funkgruppe: str | None = None
    anlagen: str | None = None
    abgangsort: str | None = None
    marschraum: str | None = None
    karte: str | None = None
    lage_eigene: str | None = None
    kraefte: str | None = None
    marschfuehrer: str | None = None
    einzelgruppen_fuehrer: str | None = None
    marschabstand: str | None = None
    beleuchtung: str | None = None
    marschueberwachung: str | None = None
    besonderes: str | None = None
    verpflegung: str | None = None
    betriebsstoff: str | None = None
    instandsetzung: str | None = None
    aerztliche_versorgung: str | None = None
    verbindungen: str | None = None
    platz_fuehrung: str | None = None
    verteiler: str | None = None
    unterschrift_name: str | None = None
    unterschrift_dienststellung: str | None = None


class ConvoyUpdate(BaseModel):
    name: str | None = None
    organization: str | None = None
    organization_id: uuid.UUID | None = None
    start_time: datetime | None = None
    start_point: PointSchema | None = None
    end_point: PointSchema | None = None
    speed_urban_kmh: int | None = None
    speed_rural_kmh: int | None = None
    road_preference: Literal["standard", "schnell", "kuerzeste", "bundesstrasse", "landstrasse"] | None = None
    spacing_urban_m: int | None = None
    spacing_rural_m: int | None = None
    spacing_motorway_m: int | None = None
    # Freitext stand hier früher, und ein Tippfehler („aktiv") ließ jeden
    # Tracker stumm: gesendet wird nur bei ``ortungsgeraet.LAUFEND``.
    status: Literal["planning", "active", "running", "completed"] | None = None
    lage: str | None = None
    auftrag: str | None = None
    marschform: str | None = None
    ablaufpunkt: str | None = None
    ablaufzeit: datetime | None = None
    ablaufführer: str | None = None
    versorgung: str | None = None
    funkgruppe: str | None = None
    anlagen: str | None = None
    abgangsort: str | None = None
    marschraum: str | None = None
    karte: str | None = None
    lage_eigene: str | None = None
    kraefte: str | None = None
    marschfuehrer: str | None = None
    einzelgruppen_fuehrer: str | None = None
    marschabstand: str | None = None
    beleuchtung: str | None = None
    marschueberwachung: str | None = None
    besonderes: str | None = None
    verpflegung: str | None = None
    betriebsstoff: str | None = None
    instandsetzung: str | None = None
    aerztliche_versorgung: str | None = None
    verbindungen: str | None = None
    platz_fuehrung: str | None = None
    verteiler: str | None = None
    unterschrift_name: str | None = None
    unterschrift_dienststellung: str | None = None
    fahrt_aufzeichnen: bool | None = None
    auto_aktivieren: bool | None = None
    auto_teilen: bool | None = None
    # Sondergenehmigung für die Zufahrt zu Start/Ziel (services/zufahrt.py).
    start_zufahrt_ausnahme: bool | None = None
    ziel_zufahrt_ausnahme: bool | None = None
    # ``[]`` leert, weglassen ändert nichts; ``null`` gilt wie weglassen.
    gemiedene_kreuzungen: list[KreuzungPunkt] | None = Field(default=None, max_length=MAX_PUNKTE)


class ConvoyVehicleItem(BaseModel):
    vehicle: VehicleResponse
    position: int
    vehicle_status: str = "planned"
    status_level: str | None = None
    status_note: str | None = None
    status_changed_at: datetime | None = None
    # Quittung des laufenden Alarms durch die Führung (services/alarm_quittung.py).
    alarm_quittiert_at: datetime | None = None
    alarm_quittiert_von: str | None = None
    # Die Führung lässt für dieses Fahrzeug das Telefon statt des Trackers gelten
    # (services/positionsquelle.py).
    tracker_uebersteuert_at: datetime | None = None
    tracker_uebersteuert_von: str | None = None
    sonderfunktion: str | None = None
    mobile_phone: str | None = None
    staerke_soll_fuehrer: int | None = None
    staerke_soll_unterfuehrer: int | None = None
    staerke_soll_mannschaften: int | None = None
    staerke_ist_fuehrer: int | None = None
    staerke_ist_unterfuehrer: int | None = None
    staerke_ist_mannschaften: int | None = None
    staerke_gemeldet_at: datetime | None = None
    betriebsstoff_verbrauch: float | None = None
    betriebsstoff_tank: int | None = None
    betriebsstoff_fuellstand: int | None = None
    betriebsstoff_gemeldet_at: datetime | None = None

    model_config = {"from_attributes": True}


class ConvoyResponse(BaseModel):
    id: uuid.UUID
    name: str
    organization: str | None
    organization_id: uuid.UUID | None = None
    # Stamm einer Gruppe oder übergeordneter Verband; danach rückt die Liste ein.
    parent_convoy_id: uuid.UUID | None = None
    start_time: datetime | None
    speed_urban_kmh: int
    speed_rural_kmh: int
    road_preference: str
    spacing_urban_m: int
    spacing_rural_m: int
    spacing_motorway_m: int
    status: str
    share_token: uuid.UUID
    created_at: datetime
    start_point: PointSchema | None = None
    end_point: PointSchema | None = None
    convoy_vehicles: list[ConvoyVehicleItem] = []
    waypoints: list[WaypointResponse] = []
    lage: str | None = None
    auftrag: str | None = None
    marschform: str | None = None
    ablaufpunkt: str | None = None
    ablaufzeit: datetime | None = None
    ablaufführer: str | None = None
    versorgung: str | None = None
    funkgruppe: str | None = None
    anlagen: str | None = None
    abgangsort: str | None = None
    marschraum: str | None = None
    karte: str | None = None
    lage_eigene: str | None = None
    kraefte: str | None = None
    marschfuehrer: str | None = None
    einzelgruppen_fuehrer: str | None = None
    marschabstand: str | None = None
    beleuchtung: str | None = None
    marschueberwachung: str | None = None
    besonderes: str | None = None
    verpflegung: str | None = None
    betriebsstoff: str | None = None
    instandsetzung: str | None = None
    aerztliche_versorgung: str | None = None
    verbindungen: str | None = None
    platz_fuehrung: str | None = None
    verteiler: str | None = None
    unterschrift_name: str | None = None
    unterschrift_dienststellung: str | None = None
    fahrt_aufzeichnen: bool = False
    auto_aktivieren: bool = False
    # Geplante Teilungen am Punkt von selbst ausführen (services/teilung_punkte.py).
    auto_teilen: bool = False
    start_zufahrt_ausnahme: bool = False
    ziel_zufahrt_ausnahme: bool = False
    gemiedene_kreuzungen: list[KreuzungPunkt] = []
    # Liegen Punkte der Fahrtaufzeichnung vor? Steuert Kartenebene und Exporte.
    fahrt_vorhanden: bool = False
    # Gesetzt = durch Teilen entstandene Gruppe (services/gruppen.py).
    geteilt_at: datetime | None = None
    # Vorbereitete Gruppe: Es gibt sie erst mit der Teilung (services/geplante_teilung.py).
    teilung_geplant: bool = False
    # Die Gruppe ist wieder im Stamm aufgegangen und bleibt nur noch zum Nachsehen.
    zusammengefuehrt_at: datetime | None = None
    # Bis dahin lässt sich ein (auch teilweises) Zusammenführen zurücknehmen.
    ruecknehmbar_bis: datetime | None = None
    # Ob „Marschfolge wie vor der Teilung“ geht: Gruppen von vor dem Update kennen sie nicht.
    marschfolge_bekannt: bool = False

    model_config = {"from_attributes": True}


class AddVehicleRequest(BaseModel):
    vehicle_id: uuid.UUID
    position: int = 0
    sonderfunktion: str | None = None
    mobile_phone: str | None = None
    staerke_soll_fuehrer: int | None = Field(None, ge=0, le=MAX_JE_ROLLE)
    staerke_soll_unterfuehrer: int | None = Field(None, ge=0, le=MAX_JE_ROLLE)
    staerke_soll_mannschaften: int | None = Field(None, ge=0, le=MAX_JE_ROLLE)


class UpdateVehicleInConvoyRequest(BaseModel):
    """Was der Planer an einem Fahrzeug *im Verband* ändert.

    Die Marschfolge steht bewusst nicht darin — die hat mit
    ``PATCH .../vehicles/reorder`` einen eigenen Weg, der die Positionen
    lückenlos hält. Zwei Wege auf dieselbe Spalte wären einer zu viel.

    Nur genannte Felder werden geschrieben (``exclude_unset``), sonst löschte
    ein Formular, das nur die Stärke schickt, die Sonderfunktion mit.
    """

    sonderfunktion: str | None = None
    mobile_phone: str | None = None
    staerke_soll_fuehrer: int | None = Field(None, ge=0, le=MAX_JE_ROLLE)
    staerke_soll_unterfuehrer: int | None = Field(None, ge=0, le=MAX_JE_ROLLE)
    staerke_soll_mannschaften: int | None = Field(None, ge=0, le=MAX_JE_ROLLE)


class ConvoyVehicleReorderItem(BaseModel):
    vehicle_id: uuid.UUID
    position: int
