"""Rastplätze für Großfahrzeuge — der erste gepflegte Datensatz nach den Leitstellen.

Auf dem Hosting-Server ist die Tabelle der gepflegte Bestand (Superadmin), auf
einer selbst gehosteten Instanz ein Spiegel des zuletzt übernommenen, signierten
Stands: jeder Abgleich ersetzt sie ganz, lokal wird nichts bearbeitet
(`services/rastplatz_abgleich.py`). Die `id` stammt deshalb auf der Instanz vom
Hosting-Server. Gelesen wird sie von der Halte-Empfehlung
(`services/rastplatz_empfehlung.py`).
"""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

ARTEN = ("autohof", "rastanlage", "parkplatz", "sonstiges")
VERSORGUNG = ("tanken", "essen", "wc", "dusche", "werkstatt", "strom", "bewacht")


class Rastplatz(Base):
    __tablename__ = "rastplaetze"
    __table_args__ = (
        CheckConstraint("lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180", name="ck_rastplaetze_lage"),
        CheckConstraint(
            "fahrtrichtung_grad IS NULL OR (fahrtrichtung_grad >= 0 AND fahrtrichtung_grad < 360)",
            name="ck_rastplaetze_fahrtrichtung",
        ),
        CheckConstraint("quelle IN ('redaktion', 'osm')", name="ck_rastplaetze_quelle"),
        UniqueConstraint("osm_ref", name="uq_rastplaetze_osm_ref"),
        UniqueConstraint("sid_ref", name="uq_rastplaetze_sid_ref"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200))
    lat: Mapped[float] = mapped_column(Float, index=True)
    lon: Mapped[float] = mapped_column(Float, index=True)
    art: Mapped[str] = mapped_column(String(20), default="parkplatz")
    stellplaetze_lkw: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_laenge_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Fahrtrichtung, in der die Anlage erreichbar ist (0 = Nord, 90 = Ost);
    # leer = von beiden Seiten. Eine Rastanlage an der Autobahn liegt an einer Seite.
    fahrtrichtung_grad: Mapped[int | None] = mapped_column(Integer, nullable=True)
    richtung: Mapped[str | None] = mapped_column(String(120), nullable=True)  # Anzeige, z. B. „Richtung München"
    versorgung: Mapped[list] = mapped_column(JSONB, default=list)
    hinweis: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Herkunft (Migration 0085): 'osm' geht mit dem Stand hinaus — Namensnennung nach ODbL.
    quelle: Mapped[str] = mapped_column(String(12), default="redaktion", server_default="redaktion")
    # Nur auf dem Hosting-Server: OSM-Objekt ("way/123"), Land des Imports und der Inhalt,
    # den der letzte Import geschrieben hat (services/rastplatz_osm.py).
    osm_ref: Mapped[str | None] = mapped_column(String(40), nullable=True)
    osm_land: Mapped[str | None] = mapped_column(String(2), nullable=True)
    osm_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Stellplatz-Informationsdienst (Migration 0087, services/rastplatz_sid.py), nur auf dem
    # Hosting-Server: Kennung der Anlage, ihre Daten als eigene Ebene (wirksam nur über
    # `rastplatz_sid.wirksam`) und — bei einem Eintrag, der ganz aus dem SID stammt — der
    # Inhalt, den der Import geschrieben hat.
    sid_ref: Mapped[str | None] = mapped_column(String(20), nullable=True)
    sid_daten: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    sid_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Auf einer selbst gehosteten Instanz: der Eintrag enthält SID-Daten (Quelle nennen).
    # Auf dem Hosting-Server ergibt es sich aus den Spalten oben und der Freigabe.
    quelle_sid: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    aktualisiert_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    @property
    def sid_eigen(self) -> bool:
        """Stammt ganz aus dem SID (nicht nur angehängt)."""
        return self.sid_hash is not None
