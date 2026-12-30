"""Neueste Fassung der Begleit-App: die Instanz holt sie, die App fragt nur ihre Instanz.

Die Freigabe im Companion-Repo schreibt ``companion.json`` auf den Zweig ``app-fassung``
dieses Repos. Entscheidungen und Format:
``docs/superpowers/specs/2026-12-30-app-update-hinweis-design.md``.

``auswahl`` kommt ohne Netz und Uhr aus; geholt wird höchstens stündlich und nur, wenn eine
App fragt. Eine Störung lässt den letzten Stand gelten.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

PLATTFORMEN = ("ios", "android")
TTL_S = 3600.0
#: Nach einem Fehler so lange nicht erneut fragen.
FEHLER_TTL_S = 300.0
MAX_BYTES = 64 * 1024
TIMEOUT = httpx.Timeout(5.0)


def _ziffern(wert: Any, laenge: int) -> str | None:
    ok = isinstance(wert, str) and 0 < len(wert) <= laenge and wert.isascii() and wert.isdigit()
    return wert if ok else None


def _eintrag(roh: Any, wo: str) -> tuple[datetime, dict[str, Any]] | None:
    """Ein Eintrag mit seinem ``ab``, oder ``None``, wenn er nicht zu gebrauchen ist."""
    if not isinstance(roh, dict):
        return None
    build, version, ab = roh.get("build"), roh.get("version"), roh.get("ab")
    if isinstance(build, bool) or not isinstance(build, int) or not 0 < build < 2**31:
        return None
    if not isinstance(version, str) or not 0 < len(version) <= 20 or not all(
        _ziffern(teil, 6) for teil in version.split(".")
    ):
        return None
    if not isinstance(ab, str):
        return None
    try:
        zeit = datetime.fromisoformat(ab)
    except ValueError:
        return None
    if zeit.tzinfo is None:
        return None
    return zeit, {"build": build, "version": version, "wo": wo, "apple_id": _ziffern(roh.get("apple_id"), 12)}


def auswahl(roh: Any, plattform: str, jetzt: datetime) -> dict[str, Any] | None:
    """Was eine App dieser Plattform jetzt laden kann: der höchste Build, dessen ``ab`` erreicht ist.

    Sobald es einen Store-Eintrag gibt, zählt nur noch der Store, auch vor dessen ``ab``: Ein
    Store-Nutzer könnte den Beta-Build nicht laden."""
    teil = roh.get(plattform) if isinstance(roh, dict) else None
    if not isinstance(teil, dict):
        return None
    for wo in ("store", "beta"):
        liste = teil.get(wo)
        if not isinstance(liste, list) or not liste:
            continue
        gelesen = [e for e in (_eintrag(x, wo) for x in liste) if e is not None and e[0] <= jetzt]
        return max((e[1] for e in gelesen), key=lambda e: e["build"], default=None)
    return None


class Quelle:
    """Die Datei, zwischengespeichert."""

    def __init__(
        self,
        url: str,
        uhr: Callable[[], float] = time.monotonic,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.url = url.strip()
        self._uhr = uhr
        self._transport = transport
        self._stand: Any = None
        self._gueltig_bis: float | None = None
        self._sperre = asyncio.Lock()

    async def stand(self) -> Any:
        if not self.url:
            return None
        async with self._sperre:
            if self._gueltig_bis is not None and self._uhr() < self._gueltig_bis:
                return self._stand
            try:
                self._stand = await self._holen()
                self._gueltig_bis = self._uhr() + TTL_S
            except Exception as exc:
                logger.warning("Fassung der Begleit-App nicht geholt: %s", exc)
                self._gueltig_bis = self._uhr() + FEHLER_TTL_S
            return self._stand

    async def _holen(self) -> Any:
        async with httpx.AsyncClient(timeout=TIMEOUT, transport=self._transport) as client:
            antwort = await client.get(self.url)
        if antwort.status_code == 404:
            return None  # Noch nie etwas freigegeben — kein Fehler.
        antwort.raise_for_status()
        if len(antwort.content) > MAX_BYTES:
            raise ValueError("Datei zu groß")
        roh = antwort.json()
        if not isinstance(roh, dict):
            raise ValueError("Datei unbrauchbar")
        return roh


quelle = Quelle(settings.companion_fassung_url)


async def neueste() -> dict[str, dict[str, Any] | None]:
    roh = await quelle.stand()
    jetzt = datetime.now(UTC)
    return {p: auswahl(roh, p, jetzt) for p in PLATTFORMEN}
