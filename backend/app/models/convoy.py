import uuid
from datetime import datetime

from geoalchemy2 import Geometry
from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Convoy(Base):
    __tablename__ = "convoys"
    __table_args__ = (
        Index("ix_convoys_gruppen", "parent_convoy_id", postgresql_where=text("geteilt_at IS NOT NULL")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100))
    organization: Mapped[str | None] = mapped_column(String(100))
    organization_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True)
    parent_convoy_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("convoys.id", ondelete="SET NULL", use_alter=True, name="fk_convoy_parent"), nullable=True)
    # Wall-clock local time (no timezone). datetime-local inputs in the frontend
    # are timezone-naive; storing them in a timestamptz column made asyncpg tag
    # them UTC and return timezone-aware values, which the frontend then shifted
    # by the local offset on read (start time jumped by e.g. +2h). A naive
    # `timestamp` column round-trips the entered wall-clock unchanged.
    start_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    start_point = mapped_column(Geometry("POINT", srid=4326))
    end_point = mapped_column(Geometry("POINT", srid=4326))
    speed_urban_kmh: Mapped[int] = mapped_column(Integer, default=40)
    speed_rural_kmh: Mapped[int] = mapped_column(Integer, default=65)
    road_preference: Mapped[str] = mapped_column(String(20), default="standard")
    spacing_urban_m: Mapped[int] = mapped_column(Integer, default=15)
    spacing_rural_m: Mapped[int] = mapped_column(Integer, default=50)
    spacing_motorway_m: Mapped[int] = mapped_column(Integer, default=100)
    status: Mapped[str] = mapped_column(String(20), default="planning")
    share_token: Mapped[uuid.UUID] = mapped_column(default=uuid.uuid4, unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    # Marschbefehl (FwDV 100, Anlage 4) — services/pdf.py
    lage: Mapped[str | None] = mapped_column(Text, nullable=True)
    auftrag: Mapped[str | None] = mapped_column(Text, nullable=True)
    marschform: Mapped[str | None] = mapped_column(String(50), nullable=True)  # geschlossener_verband|einzelgruppen|individuell
    ablaufpunkt: Mapped[str | None] = mapped_column(String(200), nullable=True)
    ablaufzeit: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)  # wall-clock local time, see start_time
    ablaufführer: Mapped[str | None] = mapped_column(String(100), nullable=True)
    versorgung: Mapped[str | None] = mapped_column(Text, nullable=True)
    funkgruppe: Mapped[str | None] = mapped_column(String(100), nullable=True)
    anlagen: Mapped[str | None] = mapped_column(Text, nullable=True)
    # FwDV 100, Anlage 4 (Migration 0076): Kopf, Unterpunkte der Hauptziffern,
    # Verteiler und Unterschrift. Leer heißt „nichts angeordnet“.
    abgangsort: Mapped[str | None] = mapped_column(String(200), nullable=True)
    marschraum: Mapped[str | None] = mapped_column(String(200), nullable=True)
    karte: Mapped[str | None] = mapped_column(String(200), nullable=True)
    lage_eigene: Mapped[str | None] = mapped_column(Text, nullable=True)
    kraefte: Mapped[str | None] = mapped_column(Text, nullable=True)
    marschfuehrer: Mapped[str | None] = mapped_column(String(100), nullable=True)
    einzelgruppen_fuehrer: Mapped[str | None] = mapped_column(Text, nullable=True)
    marschabstand: Mapped[str | None] = mapped_column(String(100), nullable=True)
    beleuchtung: Mapped[str | None] = mapped_column(Text, nullable=True)
    marschueberwachung: Mapped[str | None] = mapped_column(Text, nullable=True)
    besonderes: Mapped[str | None] = mapped_column(Text, nullable=True)
    verpflegung: Mapped[str | None] = mapped_column(Text, nullable=True)
    betriebsstoff: Mapped[str | None] = mapped_column(Text, nullable=True)
    instandsetzung: Mapped[str | None] = mapped_column(Text, nullable=True)
    aerztliche_versorgung: Mapped[str | None] = mapped_column(Text, nullable=True)
    verbindungen: Mapped[str | None] = mapped_column(Text, nullable=True)
    platz_fuehrung: Mapped[str | None] = mapped_column(String(200), nullable=True)
    verteiler: Mapped[str | None] = mapped_column(Text, nullable=True)
    unterschrift_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    unterschrift_dienststellung: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Fahrtaufzeichnung (Migration 0093): nur mit Schalter wird die gefahrene
    # Strecke gespeichert; ``abgeschlossen_at`` ist der Zeitpunkt des Wechsels
    # nach ``completed`` (NULL, solange nicht abgeschlossen).
    fahrt_aufzeichnen: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    abgeschlossen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Wechsel aus der Planung (Migration 0097): Die öffentliche Aktionsseite zeigt
    # nichts von davor. NULL = nicht bekannt, dann ohne Grenze.
    aktiv_seit: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Zur Startzeit von selbst aktivieren (Migration 0100, services/auto_aktivierung.py).
    # Gilt für eine Abfahrt: beim Verlassen der Planung geht der Schalter aus.
    auto_aktivieren: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Geplante Teilungen am Punkt von selbst ausführen (Migration 0111, services/teilung_punkte.py).
    auto_teilen: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Sondergenehmigung für die Zufahrt zu Start und Ziel (Migration 0094),
    # wie ``waypoints.zufahrt_ausnahme``.
    start_zufahrt_ausnahme: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    ziel_zufahrt_ausnahme: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Kreuzungen, an denen der Konvoi nicht von der Nebenstraße auf die
    # Hauptstraße einbiegen soll (Migration 0095, services/linksabbieger.py):
    # ``[{lat, lon, name}]``, jede Berechnung meidet sie.
    gemiedene_kreuzungen: Mapped[list] = mapped_column(
        JSON, default=list, server_default=text("'[]'"), nullable=False
    )
    # Angaben zu Fähren und Autozügen (Migration 0105, services/ueberfahrt.py):
    # ``[{lat, lon, ziel_lat, ziel_lon, art, name, schiff, mmsi, ab, an}]``,
    # Uhrzeiten als Ortszeit. Die Überfahrt selbst steht in ``routes.faehren``.
    ueberfahrten: Mapped[list] = mapped_column(
        JSON, default=list, server_default=text("'[]'"), nullable=False
    )
    # Gesetzt = dieser Unterkonvoi ist eine Gruppe seines Elternkonvois
    # (Migration 0107, services/gruppen.py).
    geteilt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Alle Fahrzeuge der Gruppe sind wieder im Stamm (Migration 0108,
    # services/konvoi_zusammenfuehren.py). Sie bleibt abgeschlossen stehen.
    zusammengefuehrt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Fahrzeug-IDs des Stamms in Marschfolge, wie sie beim Teilen war; nur an der Gruppe.
    marschfolge_vorher: Mapped[list | None] = mapped_column(JSON(none_as_null=True), nullable=True)

    owner: Mapped["User"] = relationship(back_populates="convoys")
    org: Mapped["Organization | None"] = relationship(back_populates="convoys", foreign_keys=[organization_id])
    convoy_vehicles: Mapped[list["ConvoyVehicle"]] = relationship(back_populates="convoy", cascade="all, delete-orphan", order_by="ConvoyVehicle.position")
    waypoints: Mapped[list["Waypoint"]] = relationship(back_populates="convoy", cascade="all, delete-orphan", order_by="Waypoint.order_index")
    route: Mapped["Route | None"] = relationship(back_populates="convoy", cascade="all, delete-orphan", uselist=False)
    vehicle_positions: Mapped[list["VehiclePosition"]] = relationship(back_populates="convoy", cascade="all, delete-orphan")
    share_links: Mapped[list["ConvoyShareLink"]] = relationship(back_populates="convoy", cascade="all, delete-orphan")


class ConvoyVehicle(Base):
    __tablename__ = "convoy_vehicles"

    convoy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("convoys.id"), primary_key=True)
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicles.id"), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    # planned | en_route | arrived | technical_halt | breakdown
    vehicle_status: Mapped[str] = mapped_column(String(30), default="planned")
    # Sub-level for the active status:
    #   technical_halt → standard | dringend | sehr_dringend (Dringlichkeit)
    #   breakdown      → total | limited (Totalausfall vs. eingeschränkte Weiterfahrt)
    status_level: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Optional free-text note for the status (e.g. "Bio-Pause", "Reifenschaden").
    status_note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sonderfunktion: Mapped[str | None] = mapped_column(String(50), nullable=True)  # spitzenführer|schließender|sanitaet|ablaufführer
    mobile_phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Mannschaftsstärke in der Notation Führer/Unterführer/Mannschaften//Gesamt
    # (0/1/8//9). Soll kommt aus der Planung, Ist aus der Meldung unterwegs; die
    # Gesamtzahl wird gerechnet und nie gespeichert (app/services/staerke.py).
    # NULL heißt "nicht angegeben" — 0 heißt "niemand". Die Führung muss das
    # unterscheiden können, deshalb sind die Spalten nullable statt default 0.
    staerke_soll_fuehrer: Mapped[int | None] = mapped_column(Integer, nullable=True)
    staerke_soll_unterfuehrer: Mapped[int | None] = mapped_column(Integer, nullable=True)
    staerke_soll_mannschaften: Mapped[int | None] = mapped_column(Integer, nullable=True)
    staerke_ist_fuehrer: Mapped[int | None] = mapped_column(Integer, nullable=True)
    staerke_ist_unterfuehrer: Mapped[int | None] = mapped_column(Integer, nullable=True)
    staerke_ist_mannschaften: Mapped[int | None] = mapped_column(Integer, nullable=True)
    staerke_gemeldet_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Betriebsstofflage, wie die Besatzung sie meldet: Verbrauch (l/100 km),
    # Tankvolumen (l), Füllstand (%). NULL heißt "nicht gemeldet" — ein
    # Füllstand 0 heißt "leer". Reichweite wird gerechnet, nie gespeichert
    # (app/services/betriebsstoff.py).
    betriebsstoff_verbrauch: Mapped[float | None] = mapped_column(Float, nullable=True)
    betriebsstoff_tank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    betriebsstoff_fuellstand: Mapped[int | None] = mapped_column(Integer, nullable=True)
    betriebsstoff_gemeldet_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Quittung des laufenden Alarms (Techn. Halt, Ausfall) durch die Führung.
    # Gilt für den Alarm, der mit ``status_changed_at`` begann; jeder neue
    # Status setzt beides zurück (app/services/alarm_quittung.py). ``von`` ist
    # Anzeigetext — ein Name oder die Kennung eines Fahrzeugs.
    alarm_quittiert_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    alarm_quittiert_von: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Die Führung hat entschieden: für dieses Fahrzeug gilt das Telefon, nicht der
    # Tracker (services/positionsquelle.py). NULL = Tracker vor Telefon, solange
    # er sendet. In der Datenbank, weil ein Neustart das nicht zurücknehmen darf.
    tracker_uebersteuert_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tracker_uebersteuert_von: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # „An Bord" bzw. „nicht an Bord" von Hand (Migration 0105, services/ueberfahrt.py):
    # ``{lat, lon, ziel_lat, ziel_lon, an_bord, ab}``. NULL = automatisch.
    ueberfahrt: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Wann das Fahrzeug zuletzt in eine andere Gruppe wechselte (Migration 0107).
    umgezogen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    convoy: Mapped["Convoy"] = relationship(back_populates="convoy_vehicles")
    vehicle: Mapped["Vehicle"] = relationship(back_populates="convoy_vehicles")
