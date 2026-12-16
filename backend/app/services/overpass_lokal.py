"""Eigene Overpass-Instanz: darf sie gefragt werden?

Plan: ``docs/superpowers/plans/2026-10-09-eigene-overpass-instanz.md``,
Abschnitt 6. Der Dienst ``overpass`` (``docker/overpass``) schreibt seinen
Zustand nach ``/db/status.json``; das Backend liest ihn über einen lesenden
Mount (wie ``graph_aufbau`` den Graphen).

Die wichtigste Regel: **leer ist nicht „nichts gefunden“, solange die
Region nicht passt.** Baut die Instanz nach einem Regionswechsel noch, hat sie
die alte Region geladen und antwortet für die neue mit einer leeren Liste —
die sähe aus wie „keine Brücke“. Deshalb wird sie nur gefragt, wenn die Region
ihrer **aktiven** Datenbank die Region dieser Installation ist. Sonst geht es
zur nächsten URL, und gibt es keine, kommt :class:`NichtBereit` mit Grund.

Die Entscheidung (:func:`bewerten`) ist rein und ohne Datei prüfbar.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.config import settings

log = logging.getLogger(__name__)

GRUND_AUS = "aus"  # keine status.json: OVERPASS_LOCAL=false oder nie gestartet
GRUND_IMPORT = "import"  # baut gerade (erstmals oder nach einem Regionswechsel)
GRUND_REGION = "region"  # antwortet für eine andere Region
GRUND_FEHLER = "fehler"  # Import gescheitert, keine passende Datenbank
GRUND_AUSSERHALB = "ausserhalb"  # die Abfrage kann über die Region hinausgehen


class NichtBereit(Exception):
    """Die eigene Instanz darf nicht gefragt werden, und es gibt keinen Ersatz."""

    def __init__(self, grund: str):
        super().__init__(grund)
        self.grund = grund


# Für die Oberfläche: was der Planer liest, statt „Dienst nicht erreichbar“.
MELDUNG = {
    GRUND_IMPORT: "Die eigene OpenStreetMap-Instanz baut gerade neu auf. Bitte danach erneut versuchen.",
    GRUND_REGION: "Die eigene OpenStreetMap-Instanz hat noch eine andere Kartenregion geladen. Bitte später erneut versuchen.",
    GRUND_FEHLER: "Die eigene OpenStreetMap-Instanz konnte die Kartenregion nicht laden. Bitte den Betreiber informieren.",
    GRUND_AUSSERHALB: "Diese Abfrage geht über das hinaus, was die eigene OpenStreetMap-Instanz kennt, und braucht zusätzlich einen öffentlichen Overpass-Server in OVERPASS_URLS (Installer: --overpass-fallback).",
    GRUND_AUS: "Die eigene OpenStreetMap-Instanz läuft nicht. Bitte den Betreiber informieren.",
}


@dataclass(frozen=True)
class Zustand:
    verfuegbar: bool
    grund: str | None = None
    region: str = ""
    stand: str = ""
    aktualisierung: str = "keine"
    import_region: str = ""
    import_seit: str = ""

    @property
    def kennung(self) -> str:
        """Für den Schlüssel des Zwischenspeichers: Region und Datenstand.

        Ein Regionswechsel oder ein neuer Stand (Diffs, Neuaufbau) macht alle
        älteren Einträge unerreichbar, ohne dass jemand den Speicher leert.
        """
        return f"eigene:{self.region}:{self.stand}"


def ist_lokal(url: str) -> bool:
    """Ist ``url`` die eigene Instanz? Verglichen wird der Host, nicht die ganze Adresse."""
    try:
        return (urlsplit(url).hostname or "") == settings.overpass_lokal_host
    except ValueError:
        return False


def bewerten(status: dict | None, region_soll: str) -> Zustand:
    """Aus ``status.json`` und der Region dieser Installation: fragen oder nicht."""
    if not isinstance(status, dict):
        return Zustand(False, GRUND_AUS)
    region = str(status.get("region") or "")
    zustand = str(status.get("zustand") or "")
    felder = {
        "region": region,
        "stand": str(status.get("stand") or ""),
        "aktualisierung": str(status.get("aktualisierung") or "keine"),
        "import_region": str(status.get("import_region") or ""),
        "import_seit": str(status.get("import_seit") or ""),
    }
    if region and region == region_soll:
        # Auch während eines Imports (etwa einer Region, die gleich wieder
        # weggewechselt wird) gilt: was aktiv ist, passt.
        return Zustand(True, None, **felder)
    if zustand == "import":
        return Zustand(False, GRUND_IMPORT, **felder)
    if not region:
        return Zustand(False, GRUND_FEHLER if zustand == "fehler" else GRUND_IMPORT, **felder)
    return Zustand(False, GRUND_REGION, **felder)


def _status_lesen() -> dict | None:
    try:
        with open(settings.overpass_status_path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        log.warning("status.json der eigenen Overpass-Instanz unlesbar: %s", exc)
        return None


def _region_soll() -> str:
    # Dieselbe Quelle wie Admin-Portal und Regionswechsel (`.region`, sonst .env).
    from app.api.routes.region import _read_active_region

    return _read_active_region()["filename"]


def zustand() -> Zustand:
    return bewerten(_status_lesen(), _region_soll())
