"""OneDrive als Ziel der Kopie außer Haus, angemeldet per Gerätecode (Device Code Flow).

Ablauf im Portal: ``starten`` holt bei Microsoft einen Code, den der Superadmin auf
einem beliebigen Gerät eingibt; ``pruefen`` fragt nach, bis er zugestimmt hat, und holt
dann Token und Laufwerk. Weder ``device_code`` noch Token gehen je im Klartext an den
Browser: beide reisen als **Paket** (``crypto.paket_verschluesseln``, gebunden an Zweck,
Benutzer und Frist) und werden erst beim Anlegen des Ziels ausgepackt
(``zugang_aus_paket``) — in die Auftragsdatei an den Updater, sonst nirgends hin.

Öffentlicher Client ohne Secret: die App-Registrierung ist Sache des Herstellers
(``docs/onedrive-entra-app.md``). Ohne Client-ID wird OneDrive nicht angeboten.
"""
import json
import re
import time
from datetime import datetime, timedelta, timezone

import httpx

from app.services.crypto import UngueltigesPaket, paket_entschluesseln, paket_verschluesseln

# Vom Hersteller einzutragen: Client-ID der öffentlichen Entra-App (docs/onedrive-entra-app.md).
# Leer = OneDrive wird nicht angeboten (Endpunkte 404, ``onedrive_verfuegbar`` false).
ONEDRIVE_CLIENT_ID = ""

SCOPES = "Files.ReadWrite.All offline_access"
GERAETECODE_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/devicecode"
TOKEN_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
DRIVE_URL = "https://graph.microsoft.com/v1.0/me/drive"
PAKET_TTL_S = 900     # Gerätecode: so lange gilt er bei Microsoft
ZUGANG_TTL_S = 1800   # vom fertigen Anmelden bis zum Anlegen des Ziels
TIMEOUT_S = 15.0

ZWECK_GERAET = "onedrive_geraet"
ZWECK_ZUGANG = "onedrive_zugang"

# Dieselben Regeln wie in scripts/offsite-einrichten.sh (_od_*_gueltig) und im Updater.
_CLIENT_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")
_USER_CODE = re.compile(r"^[A-Z0-9-]{1,32}$")
_DRIVE_ID = re.compile(r"^[A-Za-z0-9!._-]{1,128}$")
_DRIVE_TYPEN = ("personal", "business", "documentLibrary")
_TOKEN_MAX = 8000

MELDUNG_FEHLER = "Microsoft ist gerade nicht erreichbar oder hat unerwartet geantwortet — bitte erneut versuchen."
MELDUNG_ZUSTIMMUNG = ("Ihr Microsoft-Konto oder Ihre Organisation lässt die App nicht zu — "
                      "Administrator um Zustimmung bitten oder ein anderes Ziel wählen.")
MELDUNG_ABGELAUFEN = "Der Code ist abgelaufen — bitte neu beginnen."
MELDUNG_ABGELEHNT = "Die Anmeldung wurde abgelehnt."
MELDUNG_LAUFWERK = "Für dieses Konto wurde kein nutzbares OneDrive gefunden."
MELDUNG_TOKEN_ABGELAUFEN = ("Das Token ist abgelaufen — bitte den Befehl erneut ausführen und die neue "
                            "Ausgabe einfügen.")


class OnedriveFehler(Exception):
    """Microsoft nicht erreichbar oder unbrauchbare Antwort; die Meldung ist fest."""


class LaufwerkFehler(Exception):
    """Kein Laufwerk zum Token; die Meldung ist fest. ``abgelaufen``: Graph sagte 401."""

    def __init__(self, meldung: str, *, abgelaufen: bool = False):
        super().__init__(meldung)
        self.abgelaufen = abgelaufen


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=False)


def _json(r: httpx.Response) -> dict:
    try:
        d = r.json()
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def _ganz(wert, standard: int, lo: int, hi: int) -> int:
    if isinstance(wert, bool) or not isinstance(wert, int):
        return standard
    return min(max(wert, lo), hi)


def _paket(paket: str, ttl_s: int, zweck: str, user_id: str) -> dict:
    if not isinstance(paket, str):
        raise UngueltigesPaket
    d = paket_entschluesseln(paket, ttl_s)
    if d.get("zweck") != zweck or d.get("user") != user_id:
        raise UngueltigesPaket
    return d


async def starten(user_id: str) -> dict:
    """Gerätecode bei Microsoft holen. ``device_code`` geht nur verpackt hinaus."""
    try:
        async with _client() as c:
            r = await c.post(GERAETECODE_URL, data={"client_id": ONEDRIVE_CLIENT_ID, "scope": SCOPES})
    except httpx.HTTPError:
        raise OnedriveFehler(MELDUNG_FEHLER) from None
    d = _json(r)
    user_code, device_code, uri = d.get("user_code"), d.get("device_code"), d.get("verification_uri")
    if r.status_code != 200 or not all(isinstance(x, str) and x for x in (user_code, device_code, uri)):
        raise OnedriveFehler(MELDUNG_FEHLER)
    if not uri.startswith("https://") or not _USER_CODE.fullmatch(user_code):
        raise OnedriveFehler(MELDUNG_FEHLER)
    interval = _ganz(d.get("interval"), 5, 1, 60)
    return {
        "user_code": user_code,
        "verification_uri": uri,
        "expires_in": _ganz(d.get("expires_in"), PAKET_TTL_S, 60, PAKET_TTL_S),
        "interval": interval,
        "paket": _geraetepaket(user_id, device_code, interval, int(time.time())),
    }


def _geraetepaket(user_id: str, device_code: str, interval: int, seit: int) -> str:
    # ``seit`` ist der erste Ausstellungszeitpunkt: ein neues Paket nach slow_down verlängert die Frist nicht.
    return paket_verschluesseln({"zweck": ZWECK_GERAET, "user": user_id, "device_code": device_code,
                                 "interval": interval, "seit": seit})


def _fehlerstatus(d: dict, interval: int, neues_paket) -> dict:
    fehler = d.get("error") if isinstance(d.get("error"), str) else ""
    text = d.get("error_description") if isinstance(d.get("error_description"), str) else ""
    if fehler == "authorization_pending":
        return {"status": "wartet", "interval": interval}
    if fehler == "slow_down":
        # Microsoft will langsamer gefragt werden — und das gilt für alle weiteren Fragen.
        langsamer = min(interval + 5, 120)
        return {"status": "wartet", "interval": langsamer, "paket": neues_paket(langsamer)}
    if fehler in ("expired_token", "code_expired"):
        return {"status": "abgelaufen", "meldung": MELDUNG_ABGELAUFEN}
    # Vor „abgelehnt“: fehlende Zustimmung kommt auch als access_denied.
    if "AADSTS65001" in text or "consent" in text.lower() or "consent" in fehler:
        return {"status": "zustimmung", "meldung": MELDUNG_ZUSTIMMUNG}
    if fehler in ("access_denied", "authorization_declined"):
        return {"status": "abgelehnt", "meldung": MELDUNG_ABGELEHNT}
    return {"status": "fehler", "meldung": MELDUNG_FEHLER}


def _expiry(expires_in) -> str:
    sekunden = _ganz(expires_in, 3600, 0, 86400)
    return (datetime.now(timezone.utc) + timedelta(seconds=sekunden)).strftime("%Y-%m-%dT%H:%M:%SZ")


async def pruefen(paket: str, user_id: str) -> dict:
    """Bei Microsoft nachfragen. Fertig: Token und Laufwerk verpackt, nie im Klartext.

    ``UngueltigesPaket`` bei fremdem, abgelaufenem oder verändertem Paket."""
    d = _paket(paket, PAKET_TTL_S, ZWECK_GERAET, user_id)
    device_code = d.get("device_code")
    if not isinstance(device_code, str) or not device_code:
        raise UngueltigesPaket
    interval = _ganz(d.get("interval"), 5, 1, 120)
    seit = d.get("seit")
    if isinstance(seit, bool) or not isinstance(seit, int) or not 0 <= time.time() - seit <= PAKET_TTL_S:
        raise UngueltigesPaket
    try:
        async with _client() as c:
            r = await c.post(TOKEN_URL, data={
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "client_id": ONEDRIVE_CLIENT_ID,
                "device_code": device_code,
            })
            t = _json(r)
            if r.status_code != 200:
                return _fehlerstatus(t, interval, lambda i: _geraetepaket(user_id, device_code, i, seit))
    except httpx.HTTPError:
        return {"status": "fehler", "meldung": MELDUNG_FEHLER}
    access, refresh = t.get("access_token"), t.get("refresh_token")
    if not (isinstance(access, str) and access and isinstance(refresh, str) and refresh):
        return {"status": "fehler", "meldung": MELDUNG_FEHLER}
    try:
        drive_id, drive_type, drive = await _laufwerk(access)
    except LaufwerkFehler as exc:
        # Ein frisches Token, das Graph abweist, ist kein „Befehl erneut ausführen“.
        return {"status": "fehler", "meldung": MELDUNG_LAUFWERK if exc.abgelaufen else str(exc)}
    token = {"access_token": access, "token_type": "Bearer", "refresh_token": refresh,
             "expiry": _expiry(t.get("expires_in"))}
    if not _token_gueltig(_token_text(token)):
        return {"status": "fehler", "meldung": MELDUNG_FEHLER}
    owner = drive.get("owner")
    user = owner.get("user") if isinstance(owner, dict) else None
    konto = user.get("displayName") if isinstance(user, dict) else None
    zugang = paket_verschluesseln({"zweck": ZWECK_ZUGANG, "user": user_id, "token": token,
                                   "drive_id": drive_id, "drive_type": drive_type})
    antwort = {"status": "fertig", "paket": zugang, "drive_type": drive_type}
    if isinstance(konto, str) and konto:
        antwort["konto"] = konto[:120]
    return antwort


async def _laufwerk(access_token: str) -> tuple[str, str, dict]:
    try:
        async with _client() as c:
            r = await c.get(DRIVE_URL, headers={"Authorization": f"Bearer {access_token}"})
    except httpx.HTTPError:
        raise LaufwerkFehler(MELDUNG_FEHLER) from None
    if r.status_code == 401:
        raise LaufwerkFehler(MELDUNG_TOKEN_ABGELAUFEN, abgelaufen=True)
    drive = _json(r)
    drive_id, drive_type = drive.get("id"), drive.get("driveType")
    if (r.status_code != 200 or not isinstance(drive_id, str) or not _DRIVE_ID.fullmatch(drive_id)
            or drive_type not in _DRIVE_TYPEN):
        raise LaufwerkFehler(MELDUNG_LAUFWERK)
    return drive_id, drive_type, drive


async def laufwerk(access_token: str) -> tuple[str, str]:
    """``(drive_id, drive_type)`` des Kontos zum Token (Graph ``/me/drive``).

    Für den Gerätecode und für OneDrive per Token (``rclone authorize "onedrive"``, Art
    ``rclone_typ``) dieselbe Auswertung. ``LaufwerkFehler`` mit fester Meldung, nie mit Token."""
    drive_id, drive_type, _ = await _laufwerk(access_token)
    return drive_id, drive_type


def _token_text(token: dict) -> str:
    # Einzeilig und ASCII, wie rclone es in der Konfiguration nimmt.
    return json.dumps(token, separators=(",", ":"), ensure_ascii=True)


def _token_gueltig(text: str) -> bool:
    return (len(text) <= _TOKEN_MAX and text.isascii() and text.isprintable()
            and all(f'"{k}"' in text for k in ("access_token", "refresh_token", "expiry")))


def zugang_aus_paket(paket: str, user_id: str) -> dict[str, str]:
    """Auftragsfelder des Updaters (``onedrive_*`` → ``OFFSITE_ONEDRIVE_*``).

    ``UngueltigesPaket`` bei falschem Zweck, fremdem Benutzer, Ablauf oder unbrauchbarem Inhalt."""
    d = _paket(paket, ZUGANG_TTL_S, ZWECK_ZUGANG, user_id)
    token, drive_id, drive_type = d.get("token"), d.get("drive_id"), d.get("drive_type")
    if not isinstance(token, dict) or not all(isinstance(token.get(k), str) and token.get(k)
                                              for k in ("access_token", "refresh_token", "expiry")):
        raise UngueltigesPaket
    text = _token_text(token)
    if (not _token_gueltig(text) or not isinstance(drive_id, str) or not _DRIVE_ID.fullmatch(drive_id)
            or drive_type not in _DRIVE_TYPEN or not _CLIENT_ID.fullmatch(ONEDRIVE_CLIENT_ID)):
        raise UngueltigesPaket
    return {"onedrive_client_id": ONEDRIVE_CLIENT_ID, "onedrive_token": text,
            "onedrive_drive_id": drive_id, "onedrive_drive_type": drive_type}
