"""Einen signierten Datenstand vom Hosting-Server holen und prüfen (Instanzseite).

Für jeden Datensatz aus `services/datensaetze.py` derselbe Weg: GET
`/api/daten/<name>/stand` mit Instanzkennung und Lizenz, dann
`datenstand.annehmen` mit der **eigenen** Kennung. Was danach mit dem Inhalt
geschieht, ist fachlich und steht beim Datensatz (Leitstellen:
`leitstellen_abgleich_lauf.py`).

Ablehnungen des Hosting-Servers (403/429) und unbrauchbare Stände sind
`AbrufFehler` mit lesbarem Text; 404 heißt „gibt es dort nicht" (ältere Fassung
oder nie veröffentlicht) und ist None — der Aufrufer entscheidet, ob es einen
älteren Weg gibt.
"""
from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.services import datenstand

KOPF_INSTANZ = "X-ConvoyPlan-Instanz"


class AbrufFehler(Exception):
    pass


@dataclass(frozen=True)
class Abgeholt:
    stand: datenstand.Angenommen
    # Was neben dem Stand mitkam (Beilage je Instanz), unsigniert.
    beilage: dict


def pfad(datensatz: str) -> str:
    return f"/api/daten/{datensatz}/stand"


def ablehnung(antwort: httpx.Response) -> str:
    """Grund einer Ablehnung durch den Hosting-Server (services/datenbezug.py) als Text."""
    try:
        detail = antwort.json().get("detail")
    except Exception:
        detail = None
    if isinstance(detail, dict) and isinstance(detail.get("meldung"), str) and detail["meldung"]:
        return "Der zentrale Server lehnt ab: " + detail["meldung"][:300]
    if antwort.status_code == 429:
        return "Der zentrale Server lehnt ab: zu viele Abrufe, später erneut versuchen."
    return "Der zentrale Server nimmt die Lizenz nicht an."


async def get(client: httpx.AsyncClient, adresse: str, kopf: dict) -> httpx.Response:
    """GET mit den Ablehnungen des Hosting-Servers als AbrufFehler; 404 gibt die Antwort zurück."""
    try:
        antwort = await client.get(adresse, headers=kopf)
    except httpx.HTTPError as exc:
        raise AbrufFehler(f"Zentraler Server nicht erreichbar ({exc.__class__.__name__}).") from exc
    if antwort.status_code in (403, 429):
        raise AbrufFehler(ablehnung(antwort))
    if antwort.status_code != 404 and not antwort.is_success:
        raise AbrufFehler(f"Zentraler Server antwortet mit HTTP {antwort.status_code}.")
    return antwort


async def holen(client: httpx.AsyncClient, basis: str, kopf: dict, datensatz: str) -> Abgeholt | None:
    """Stand holen und prüfen. None bei 404; ein Stand, der die Prüfung nicht besteht, ist ein Fehler."""
    antwort = await get(client, basis + pfad(datensatz), kopf)
    if antwort.status_code == 404:
        return None
    try:
        roh = antwort.json()
    except ValueError as exc:
        raise AbrufFehler("Antwort des zentralen Servers nicht lesbar.") from exc
    try:
        stand = datenstand.annehmen(roh, datensatz, kopf[KOPF_INSTANZ])
    except datenstand.DatenstandFehler as exc:
        raise AbrufFehler(f"Datenstand abgelehnt, nichts übernommen: {exc}.") from exc
    if not isinstance(stand.inhalt.get("eintraege"), list):
        raise AbrufFehler("Datenstand abgelehnt, nichts übernommen: keine Einträge.")
    eigene = {"protokoll", "datensatz", "version", "sha256", "instanz", "inhalt", "signatur",
              "erstellt_at", "aenderungen"}
    return Abgeholt(stand=stand, beilage={k: v for k, v in roh.items() if k not in eigene})
