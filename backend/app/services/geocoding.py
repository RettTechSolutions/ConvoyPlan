"""Adresssuche (Geocoding) über HERE Geocoding & Search — mit Photon-Fallback.

Die Adresssuche im Plan-Editor tippt während der Eingabe (Autocomplete). Ist ein
HERE-API-Key hinterlegt, läuft sie über **HERE Autosuggest** — serverseitig
proxied, damit der Key **nie im Browser** landet. Ohne Key (oder wenn HERE
ausfällt) fällt der Dienst automatisch auf das offene, schlüssellose
**Photon (komoot)** zurück, sodass die Suche immer funktioniert.

HERE gibt EINEN Key für alle Produkte aus. Ist kein eigener ``HERE_API_KEY``
gesetzt, wird deshalb der HERE-Traffic-Key (ENV oder Admin-Panel) mitbenutzt —
der Key muss also nur an einer Stelle hinterlegt werden.
"""
import logging
import re

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.services import traffic_flow

logger = logging.getLogger(__name__)

_HEADERS = {"Accept": "application/json", "User-Agent": "ConvoyPlan/1.0"}

HERE_AUTOSUGGEST_URL = "https://autosuggest.search.hereapi.com/v1/autosuggest"
PHOTON_URL = "https://photon.komoot.io/api/"

# Soft-Bias auf die Mitte des abgedeckten Gebiets (DACH), damit Treffer aus der
# Region vorne stehen (kein harter Filter — Adressen jenseits der Grenze bleiben
# auffindbar, sie sind nur schlechter platziert).
BIAS_LAT = 50.7
BIAS_LON = 11.5

MIN_QUERY_LEN = 2
_TIMEOUT = 8.0


def _compose(primary: str, postcode: str | None, place: str | None,
             state: str | None, country: str | None) -> dict | None:
    """Aus Adressbestandteilen ein {primary, secondary}-Paar bauen."""
    primary = (primary or "").strip()
    if not primary:
        return None
    # PLZ + Ort auf einer Zeile ("10115 Berlin"). Bei Stadtstaaten fällt das
    # redundante Bundesland (= Ort) weg, sonst stünde "Berlin, Berlin".
    city_line = " ".join(p for p in (postcode, place) if p)
    if state and state == place:
        state = None
    seen: set[str] = set()
    parts: list[str] = []
    for part in (city_line, state, country):
        if part and part != primary and part not in seen:
            seen.add(part)
            parts.append(part)
    return {"primary": primary, "secondary": ", ".join(parts)}


# ── Koordinaten ──────────────────────────────────────────────────────
#
# Eine eingegebene Koordinate ist schon der gesuchte Punkt. Als Text an den
# Anbieter geschickt, findet der irgendetwas Ähnliches an ganz anderer Stelle.

_WERT = (
    r"(?P<grad{n}>[+-]?\d{{1,3}}(?:[.,]\d+)?)\s*(?P<zeichen{n}>°)?"
    r"(?:\s*(?P<min{n}>\d{{1,2}}(?:[.,]\d+)?)\s*['′’])?"
    r"(?:\s*(?P<sek{n}>\d{{1,2}}(?:[.,]\d+)?)\s*(?:[\"″”]|''))?"
)
_TRENNER = r"(?:\s*[,;]\s*|\s+)"
_HIMMEL = r"(?P<h{n}>[NSEOW])"


def _muster(teil: str, trenner: str = _TRENNER) -> re.Pattern[str]:
    return re.compile(teil.format(n=1) + trenner + teil.format(n=2), re.IGNORECASE)


_KOORDINATEN = (
    _muster(_WERT),
    _muster(_WERT + r"\s*" + _HIMMEL, r"\s*[,;]?\s*"),
    _muster(_HIMMEL + r"\s*" + _WERT, r"\s*[,;]?\s*"),
)


def _dezimal(m: re.Match[str], n: int) -> float | None:
    def zahl(name: str) -> float:
        return float((m[f"{name}{n}"] or "0").replace(",", "."))

    # Ohne Nachkommastellen und ohne Gradzeichen sind es zwei Zahlen (Hausnummern).
    if not m[f"zeichen{n}"] and not re.search(r"[.,]", m[f"grad{n}"]):
        return None
    minuten, sekunden = zahl("min"), zahl("sek")
    if minuten >= 60 or sekunden >= 60:
        return None
    grad = zahl("grad")
    wert = abs(grad) + minuten / 60 + sekunden / 3600
    return -wert if m[f"grad{n}"].startswith("-") else wert


def koordinate_lesen(text: str) -> tuple[float, float] | None:
    """``(lat, lon)``, wenn *text* als Ganzes eine Koordinate ist, sonst ``None``.

    Dezimalgrad (Punkt oder Komma) und Grad/Minuten/Sekunden, wie Karten-Apps sie
    kopieren. Ohne Himmelsrichtung gilt Breite vor Länge; mit ihr müssen beide
    Werte eine tragen, dann ist die Reihenfolge frei."""
    text = (text or "").strip().strip("()").strip()
    m = next((t for t in (p.fullmatch(text) for p in _KOORDINATEN) if t), None)
    if m is None:
        return None
    a, b = _dezimal(m, 1), _dezimal(m, 2)
    if a is None or b is None:
        return None
    if "h1" in m.re.groupindex:
        ha, hb = m["h1"].upper(), m["h2"].upper()
        a, b = (-a if ha in "SW" else a), (-b if hb in "SW" else b)
        if (ha in "NS") == (hb in "NS"):
            return None
        if hb in "NS":
            a, b = b, a
    if abs(a) > 90 or abs(b) > 180:
        return None
    return round(a, 6), round(b, 6)


def koordinaten_treffer(text: str) -> dict | None:
    """Fertige Antwort von :func:`search` für eine Koordinate, sonst ``None``."""
    punkt = koordinate_lesen(text)
    if punkt is None:
        return None
    lat, lon = punkt
    return {
        "provider": "koordinate",
        "results": [{"lat": lat, "lon": lon, "primary": f"{lat}, {lon}", "secondary": "Koordinate"}],
    }


# ── HERE Autosuggest ─────────────────────────────────────────────────


def _here_results(data: dict) -> list[dict]:
    out: list[dict] = []
    for item in data.get("items", []):
        pos = item.get("position") or {}
        lat, lon = pos.get("lat"), pos.get("lng")
        if lat is None or lon is None:
            # Kategorie-/Ketten-Vorschläge ohne Position überspringen.
            continue
        addr = item.get("address") or {}
        street = addr.get("street")
        housenumber = addr.get("houseNumber")
        street_line = f"{street} {housenumber}".strip() if street else ""
        # Für POIs/Orte ohne Straße den Titel (erstes Segment) als Primärzeile.
        title_head = (item.get("title") or "").split(",")[0].strip()
        place = addr.get("city") or addr.get("district") or addr.get("county")
        primary = street_line or title_head or place or "Unbenannter Ort"
        composed = _compose(
            primary, addr.get("postalCode"), place,
            addr.get("state"), addr.get("countryName"),
        )
        if composed:
            out.append({"lat": lat, "lon": lon, **composed})
    return out


async def _here_search(client: httpx.AsyncClient, api_key: str, q: str, limit: int) -> list[dict]:
    resp = await client.get(HERE_AUTOSUGGEST_URL, params={
        "q": q,
        "at": f"{BIAS_LAT},{BIAS_LON}",
        "lang": "de",
        "limit": limit,
        "apiKey": api_key,
    })
    resp.raise_for_status()
    return _here_results(resp.json())


# ── Photon (komoot) — schlüsselloser Fallback ────────────────────────


def _photon_results(data: dict) -> list[dict]:
    out: list[dict] = []
    for feat in data.get("features", []):
        coords = (feat.get("geometry") or {}).get("coordinates") or []
        if len(coords) < 2:
            continue
        p = feat.get("properties") or {}
        place = p.get("city") or p.get("town") or p.get("village") or p.get("county")
        street = p.get("street")
        housenumber = p.get("housenumber")
        street_line = f"{street} {housenumber}".strip() if street else ""
        primary = street_line or p.get("name") or place or "Unbenannter Ort"
        composed = _compose(
            primary, p.get("postcode"), place, p.get("state"), p.get("country"),
        )
        if composed:
            out.append({"lat": coords[1], "lon": coords[0], **composed})
    return out


async def _photon_search(client: httpx.AsyncClient, q: str, limit: int) -> list[dict]:
    resp = await client.get(PHOTON_URL, params={
        "q": q,
        "lang": "de",
        "limit": limit,
        "lat": BIAS_LAT,
        "lon": BIAS_LON,
    })
    resp.raise_for_status()
    return _photon_results(resp.json())


# ── Konfigurationsauflösung ──────────────────────────────────────────


async def resolve_here_key(db: AsyncSession) -> str:
    """Effektiver HERE-Key für die Adresssuche.

    Vorrang hat ein eigens gesetzter ``HERE_API_KEY``. Sonst wird der
    HERE-Traffic-Key mitbenutzt (ENV oder Admin-Panel), da HERE einen Key für
    alle Produkte ausgibt — so muss der Key nur an einer Stelle hinterlegt sein.
    """
    if settings.here_api_key.strip():
        return settings.here_api_key.strip()
    return (await traffic_flow.resolve_config(db)).here_key


# ── Kostendeckel: HERE-Anfragen pro Kalendermonat begrenzen ──────────
#
# HEREs Base-Plan rechnet ab, sobald das kostenlose Monatskontingent
# überschritten ist. Um Kosten sicher auszuschließen, zählen wir die echten
# HERE-Aufrufe pro Monat mit und schalten bei Erreichen des Deckels auf Photon
# um. Der Zähler liegt in ``system_settings`` (überlebt Neustarts); alte Monate
# bleiben als Historie stehen und stören nicht.

_USAGE_KEY_PREFIX = "geocode.here_usage"


def usage_key(month: str) -> str:
    """system_settings-Schlüssel für den HERE-Zähler eines Monats ("YYYY-MM")."""
    return f"{_USAGE_KEY_PREFIX}.{month}"


async def current_usage(db: AsyncSession, month: str) -> int:
    """Bisherige HERE-Anfragen im Monat *month* (0, wenn noch keine)."""
    from app.models.settings import SystemSetting
    from sqlalchemy import select

    row = (
        await db.execute(select(SystemSetting).where(SystemSetting.key == usage_key(month)))
    ).scalar_one_or_none()
    if row is None:
        return 0
    try:
        return int(row.value)
    except (TypeError, ValueError):
        return 0


async def reserve_here_quota(db: AsyncSession, month: str, limit: int) -> bool:
    """Eine HERE-Anfrage im Monatsbudget verbuchen.

    Gibt ``True`` zurück und zählt den Monatszähler hoch, wenn noch Budget frei
    ist; ``False``, wenn der Deckel erreicht ist (Aufrufer fällt dann auf Photon
    zurück). ``limit <= 0`` deaktiviert den Deckel (immer ``True``, kein Zähler).
    """
    if limit <= 0:
        return True

    from app.models.settings import SystemSetting
    from sqlalchemy import select

    key = usage_key(month)
    row = (
        await db.execute(select(SystemSetting).where(SystemSetting.key == key))
    ).scalar_one_or_none()
    used = 0
    if row is not None:
        try:
            used = int(row.value)
        except (TypeError, ValueError):
            used = 0
    if used >= limit:
        return False

    if row is not None:
        row.value = str(used + 1)
    else:
        db.add(SystemSetting(key=key, value="1"))
    await db.commit()
    return True


# ── Öffentliche API ──────────────────────────────────────────────────


async def search(query: str, here_key: str, limit: int = 6) -> dict:
    """Adressen zu *query* suchen. HERE bevorzugt, Photon als Fallback."""
    q = (query or "").strip()
    if len(q) < MIN_QUERY_LEN:
        return {"provider": None, "results": []}
    if treffer := koordinaten_treffer(q):
        return treffer

    limit = max(1, min(limit, 10))
    async with httpx.AsyncClient(timeout=_TIMEOUT, headers=_HEADERS) as client:
        if here_key:
            try:
                return {"provider": "here", "results": await _here_search(client, here_key, q, limit)}
            except Exception as exc:
                # HERE nicht erreichbar/abgelehnt → transparenter Photon-Fallback.
                logger.warning("HERE geocoding failed, falling back to Photon: %s", exc)
        try:
            return {"provider": "photon", "results": await _photon_search(client, q, limit)}
        except Exception as exc:
            logger.error("Photon geocoding failed: %s", exc)
            raise
