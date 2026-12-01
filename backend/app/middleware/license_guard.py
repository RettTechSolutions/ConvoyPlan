"""
Middleware that enforces a valid license.

Without a valid license the app runs in demo mode:
  - GET requests are always allowed (read-only access)
  - Mutating requests (POST/PUT/PATCH/DELETE) on protected endpoints
    return HTTP 402 with a clear message

The license key is resolved in order:
  1. LICENSE_KEY environment variable / .env
  2. system_settings table row  "license.key"

The result is cached for the lifetime of the process.
Call reset_license_cache() after saving a new key via the API.

Exempt paths (always allowed regardless of method):
  - /health
  - /api/auth/login
  - /api/auth/demo-followup/unsubscribe
  - /api/license/*
  - /api/setup/*
  - /api/geraete/hallo, /api/geraete/positionen, /api/geraete/firmware/ergebnis
  - /docs, /redoc, /openapi.json
"""
import asyncio
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.config import settings
from app.database import AsyncSessionLocal
from app.services.instance import get_or_create_instance_id, get_saved_license_key
from app.services.license import validate_license

_EXEMPT_PREFIXES = (
    "/health",
    "/api/auth/login",
    # Die Anmeldung der Begleit-App über den Browser — eine Anmeldung wie die
    # darüber, nur dass am Ende ein Code statt eines Cookies steht.
    "/api/oauth/app/",
    # Ein Widerspruch gegen die Nachfrage-Mail muss auch dann durchgehen, wenn
    # die Lizenz zwischenzeitlich abgelaufen ist — sonst hinge eine
    # datenschutzrechtliche Pflicht am Lizenzstatus.
    "/api/auth/demo-followup/unsubscribe",
    # Eine Fehlermeldung muss auch dann abgeschickt werden können, wenn die
    # Instanz gerade im Demo-Modus hängt — das ist der Zustand, in dem am
    # ehesten jemand melden will, und „Bitte Lizenz eingeben" wäre darauf die
    # unbrauchbarste Antwort. Gilt nur für das Melden: das Sichten liegt unter
    # /api/admin/feedback und bleibt lesend (GET geht ohnehin durch) und
    # ansonsten lizenzpflichtig.
    "/api/feedback",
    # Leitstellen aus dem zentralen Katalog holen: Gerade eine frische Instanz
    # im Demo-Modus braucht Gebiete, und Name und Gebiet liefert der Katalog
    # auch ohne Lizenz. Einreichen ist lizenzpflichtig und liegt nicht hier.
    "/api/leitstellen/abgleich",
    "/api/license/",
    "/api/setup",
    # Fahrer-Link, und darunter auch die Weiterleitung eines Trackers über BLE
    # (`/api/track/{slug}/tracker`): Sie muss sich ohne Lizenz verhalten wie der
    # direkte Weg unten — `schweigen` in der signierten Antwort statt 402.
    "/api/track/",
    # Die Geräte-API des Trackers spricht nur POST. Ein 402 ist für das Gerät
    # eine unerwartete Antwort, es fragt dann alle 30 s erneut — dauerhaft.
    # Ohne Lizenz soll es stattdessen `schweigen` hören (wie bei der
    # Plansperre) und erst nach `nachfrage_s` wiederkommen. Die eigentliche
    # Sperre greift in `_anweisung` (api/routes/geraete.py): ohne Lizenz
    # `schweigen`, und `positionen` verwirft dann jeden Fix. Nur diese
    # Pfade, nicht das Präfix: `einloesen` richtet ein neues Gerät ein und
    # bleibt lizenzpflichtig.
    "/api/geraete/hallo",
    "/api/geraete/positionen",
    "/api/geraete/firmware/ergebnis",
    # Meldungen der Besatzung über den Tracker (Nahfunk): ohne Lizenz `schweigen`, und jede
    # Meldung bekommt `kein-konvoi` statt eines 402, den das Gerät nicht zuordnen könnte.
    "/api/geraete/meldungen",
    "/api/ws/track/",
    "/docs",
    "/redoc",
    "/openapi.json",
    # MCP spricht ausschließlich POST. Ohne Ausnahme würde diese Middleware
    # im Demo-Modus auch das Lesen blockieren, während die REST-API dort
    # lesend offen bleibt — dieselbe Semantik stellt stattdessen die
    # Werkzeugschicht her (lesen ja, schreiben nein).
    "/mcp",
    # Die OAuth-Strecke muss auch ohne Lizenz erreichbar sein, sonst
    # scheitert schon das Verbinden statt mit einer klaren Meldung.
    "/.well-known/oauth-",
    "/authorize",
    "/token",
    "/register",
    "/revoke",
)

_license_valid: bool | None = None
_license_checked_at: float = 0.0
# Re-validate at most hourly so a license that expires at a date boundary while
# the (long-lived) container runs is picked up without a restart.
_LICENSE_TTL_SECONDS = 3600
_lock: asyncio.Lock | None = None


def _get_lock() -> asyncio.Lock:
    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    return _lock


def reset_license_cache() -> None:
    global _license_valid, _license_checked_at
    _license_valid = None
    _license_checked_at = 0.0


def _cache_fresh() -> bool:
    return (
        _license_valid is not None
        and (time.monotonic() - _license_checked_at) < _LICENSE_TTL_SECONDS
    )


async def _check_license() -> bool:
    global _license_valid, _license_checked_at
    if _cache_fresh():
        return _license_valid

    async with _get_lock():
        if _cache_fresh():
            return _license_valid

        license_key = settings.license_key

        if not license_key:
            try:
                async with AsyncSessionLocal() as db:
                    license_key = await get_saved_license_key(db)
            except Exception:
                license_key = ""

        try:
            async with AsyncSessionLocal() as db:
                instance_id = await get_or_create_instance_id(db)
        except Exception:
            instance_id = ""

        _license_valid = validate_license(license_key, instance_id).valid
        _license_checked_at = time.monotonic()

    return _license_valid


async def is_licensed() -> bool:
    """Ob die Instanz eine gültige Lizenz hat.

    Öffentlicher Name für ``_check_license()``, damit Aufrufer außerhalb
    dieser Middleware — der MCP-Server gattert daran seine schreibenden
    Werkzeuge — nicht auf einen Unterstrich-Namen zugreifen müssen. Nutzt
    denselben stündlichen Cache, kostet also im Normalfall nichts."""
    return await _check_license()


class LicenseGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if any(path.startswith(p) for p in _EXEMPT_PREFIXES):
            return await call_next(request)

        if await _check_license():
            return await call_next(request)

        # Demo mode: allow reads, block writes
        if request.method == "GET":
            return await call_next(request)

        return JSONResponse(
            status_code=402,
            content={
                "detail": "Demo-Modus aktiv. Bitte geben Sie einen gültigen Lizenzschlüssel ein.",
                "demo_mode": True,
            },
        )
