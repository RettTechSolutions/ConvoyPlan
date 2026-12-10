"""Die Cloud API von WhatsApp (Graph API von Meta), so schmal wie nötig.

Nur der Draht: Signatur des Webhooks prüfen, Text senden, Medien holen. Was mit
den Nachrichten geschieht, entscheidet die Schicht darüber.

Das Token steht im ``Authorization``-Kopf jedes Aufrufs. Es darf in keiner
Fehlermeldung landen — ``WhatsAppFehler`` trägt nur Metas Beschreibung, nie
Adresse, Token oder Empfängernummer, und httpx-Ausnahmen werden ohne ihre
Anfrage weitergereicht.
"""
import asyncio
import hashlib
import hmac
from urllib.parse import urlsplit

import httpx

from app.config import settings

TIMEOUT = httpx.Timeout(10.0, read=30.0)
# Obergrenze vor dem Herunterladen; feinere Grenzen setzen Bild und Video.
MEDIEN_MAX_BYTES = 100 * 1024 * 1024
# Woher Meta Medien ausliefert: dieser Host genau, dazu alles unter diesen Domains.
MEDIEN_HOST = "lookaside.fbsbx.com"
MEDIEN_HOST_ENDUNGEN = (".whatsapp.net", ".fbcdn.net")
# Gesamtfrist für einen Download: ``TIMEOUT`` gilt je Lesevorgang, ein Strom, der
# tröpfelt, hielte sonst beliebig lange (und mit ihm die Organisation gesperrt).
MEDIEN_GESAMT_S = 120
# Alles, was httpx wirft. ``InvalidURL``, ``CookieConflict`` und die ``StreamError``
# erben nicht von ``HTTPError``; ihr Text kann die Adresse tragen.
_HTTPX_FEHLER = (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError, httpx.CookieConflict)


# Meta lehnt den Token selbst ab (abgelaufen, entzogen). Nur das macht den Zugang
# „ungültig“; andere Codes (1/2 Dienst gestört, 4/80007 Drossel) gehen vorüber.
TOKEN_ABGELEHNT = frozenset({190, 401})


class WhatsAppFehler(Exception):
    """Meta hat abgelehnt oder war nicht erreichbar (``code`` 0 bei Netzfehlern)."""

    def __init__(self, code: int, beschreibung: str):
        super().__init__(f"WhatsApp {code}: {beschreibung}")
        self.code = code
        self.beschreibung = beschreibung


def signatur_gueltig(koerper: bytes, kopf: str | None, app_secret: str) -> bool:
    """``X-Hub-Signature-256`` (``sha256=<hex>``) gegen den Rohkörper prüfen."""
    if not kopf or not app_secret or not kopf.startswith("sha256="):
        return False
    erhalten = kopf[len("sha256="):].strip().lower()
    erwartet = hmac.new(app_secret.encode(), koerper, hashlib.sha256).hexdigest()
    try:
        return hmac.compare_digest(erhalten.encode("ascii"), erwartet.encode("ascii"))
    except UnicodeEncodeError:
        return False


def medien_adresse_erlaubt(url: str) -> bool:
    try:
        t = urlsplit(url)
        host = (t.hostname or "").lower()
        port = t.port
    except ValueError:
        return False
    if t.scheme != "https" or port not in (None, 443) or t.username or t.password:
        return False
    return host == MEDIEN_HOST or any(host.endswith(e) and len(host) > len(e) for e in MEDIEN_HOST_ENDUNGEN)


def _fehler(r: httpx.Response) -> WhatsAppFehler:
    try:
        err = r.json().get("error") or {}
    except (ValueError, AttributeError):
        err = {}
    if not isinstance(err, dict):
        err = {}
    code = err.get("code")
    return WhatsAppFehler(
        code if isinstance(code, int) else r.status_code,
        str(err.get("message") or "unbekannter Fehler")[:300],
    )


class WhatsAppApi:
    def __init__(
        self, token: str, phone_number_id: str, transport: httpx.AsyncBaseTransport | None = None
    ):
        self._token = token
        self._pid = phone_number_id
        self._basis = settings.whatsapp_api_url.rstrip("/")
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=TIMEOUT,
            transport=self._transport,
            follow_redirects=False,
            headers={"Authorization": f"Bearer {self._token}"},
        )

    async def _json(self, methode: str, pfad: str, **kw) -> dict:
        try:
            async with self._client() as c:
                r = await c.request(methode, f"{self._basis}/{pfad}", **kw)
        except _HTTPX_FEHLER as e:
            # Nur der Typ: ``str(e)`` kann die Adresse enthalten.
            raise WhatsAppFehler(0, type(e).__name__) from None
        if r.status_code != 200:
            raise _fehler(r)
        try:
            antwort = r.json()
        except ValueError:
            raise WhatsAppFehler(r.status_code, "keine JSON-Antwort") from None
        if not isinstance(antwort, dict):
            raise WhatsAppFehler(r.status_code, "keine JSON-Antwort")
        return antwort

    async def nummer(self) -> dict:
        return await self._json(
            "GET",
            self._pid,
            params={"fields": "display_phone_number,verified_name,quality_rating"},
        )

    async def text(self, an: str, text_: str) -> None:
        await self._json(
            "POST",
            f"{self._pid}/messages",
            json={
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": an,
                "type": "text",
                "text": {"body": text_, "preview_url": False},
            },
        )

    async def medium(self, media_id: str) -> tuple[bytes, str]:
        # Die Kennung landet im Pfad: nichts durchlassen, was ihn verlässt.
        # ``isascii``: ``isalnum`` allein ließe z. B. arabisch-indische Ziffern durch.
        if not (media_id.isascii() and media_id.isalnum()):
            raise WhatsAppFehler(400, "ungültige Medienkennung")
        info = await self._json("GET", media_id)
        groesse = info.get("file_size")
        if isinstance(groesse, bool) or not isinstance(groesse, int) or groesse > MEDIEN_MAX_BYTES:
            raise WhatsAppFehler(413, "Medium zu groß oder ohne Größenangabe")
        url = info.get("url")
        if not isinstance(url, str) or not medien_adresse_erlaubt(url):
            raise WhatsAppFehler(400, "Medienadresse nicht erlaubt")
        mime = str(info.get("mime_type") or "")
        try:
            async with asyncio.timeout(MEDIEN_GESAMT_S), self._client() as c, c.stream("GET", url) as r:
                if r.status_code != 200:
                    raise WhatsAppFehler(r.status_code, "Medium nicht abrufbar")
                teile: list[bytes] = []
                summe = 0
                async for teil in r.aiter_bytes():
                    summe += len(teil)
                    if summe > MEDIEN_MAX_BYTES:
                        raise WhatsAppFehler(413, "Medium zu groß")
                    teile.append(teil)
        except TimeoutError:
            raise WhatsAppFehler(0, "Zeitüberschreitung") from None
        except _HTTPX_FEHLER as e:
            raise WhatsAppFehler(0, type(e).__name__) from None
        return b"".join(teile), mime


# Tests setzen hier einen ``httpx.MockTransport``; im Betrieb bleibt es ``None``.
transport: httpx.AsyncBaseTransport | None = None


def api_fuer(token: str, phone_number_id: str) -> WhatsAppApi:
    return WhatsAppApi(token, phone_number_id, transport=transport)
