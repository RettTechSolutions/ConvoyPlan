"""Die Bot-API von Telegram, so schmal wie nötig.

Nur ausgehend und nur Long Polling (``getUpdates``): Viele Instanzen stehen
hinter NAT, ein Webhook bräuchte eine eingehende Route ins Backend. Was mit den
Updates geschieht, entscheidet ``services/aktionsseite_telegram.py``; hier steht
nur der Draht.

Das Token steht in der Adresse jedes Aufrufs (``/bot<token>/<methode>``). Es
darf deshalb in keiner Fehlermeldung landen — ``TelegramFehler`` trägt nur die
Beschreibung von Telegram, nie die URL, und httpx-Ausnahmen werden ohne ihre
Anfrage weitergereicht.
"""
import json
from dataclasses import dataclass

import httpx

from app.config import settings

# Länger als das Long Polling selbst (``POLL_SEKUNDEN``), sonst bricht der
# Client jede ruhige Minute als Fehler ab.
TIMEOUT = httpx.Timeout(10.0, read=40.0)
POLL_SEKUNDEN = 25
# Größer liefert ``getFile`` nicht aus.
DATEI_MAX_BYTES = 20 * 1024 * 1024


class TelegramFehler(Exception):
    """Telegram hat abgelehnt oder war nicht erreichbar.

    ``code`` ist der HTTP-/API-Fehlercode (0 bei Netzfehlern), ``warten`` die
    Sekunden aus ``retry_after`` bei 429."""

    def __init__(self, code: int, beschreibung: str, warten: int | None = None):
        super().__init__(f"Telegram {code}: {beschreibung}")
        self.code = code
        self.beschreibung = beschreibung
        self.warten = warten


@dataclass(frozen=True)
class BotInfo:
    id: int
    username: str
    # Ohne das sieht der Bot in Gruppen nur Befehle und Antworten an ihn —
    # keine Fotos. Abschalten bei BotFather: /setprivacy → Disable.
    liest_alles: bool


class TelegramApi:
    def __init__(self, token: str, transport: httpx.AsyncBaseTransport | None = None):
        self._token = token
        self._basis = settings.telegram_api_url.rstrip("/")
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=TIMEOUT, transport=self._transport)

    async def aufruf(
        self, methode: str, _dateien: dict[str, tuple[str, bytes, str]] | None = None, **params
    ) -> dict | list | bool:
        daten = {k: v for k, v in params.items() if v is not None}
        if _dateien:
            # Hochladen geht nur als multipart; die übrigen Felder dann als Text.
            felder = {k: v if isinstance(v, str) else json.dumps(v) for k, v in daten.items()}
            anfrage = {"data": felder, "files": _dateien}
        else:
            anfrage = {"json": daten}
        try:
            async with self._client() as c:
                r = await c.post(f"{self._basis}/bot{self._token}/{methode}", **anfrage)
        except httpx.HTTPError as e:
            # Nur der Typ: ``str(e)`` kann die Adresse samt Token enthalten.
            raise TelegramFehler(0, type(e).__name__) from None
        try:
            antwort = r.json()
        except ValueError:
            raise TelegramFehler(r.status_code, "keine JSON-Antwort") from None
        if not antwort.get("ok"):
            warten = (antwort.get("parameters") or {}).get("retry_after")
            raise TelegramFehler(
                antwort.get("error_code") or r.status_code,
                str(antwort.get("description") or "unbekannter Fehler")[:300],
                warten,
            )
        return antwort.get("result")

    async def ich(self) -> BotInfo:
        r = await self.aufruf("getMe")
        return BotInfo(
            id=r["id"],
            username=r.get("username") or "",
            liest_alles=bool(r.get("can_read_all_group_messages")),
        )

    async def befehle_setzen(self, befehle: list[tuple[str, str]], bereich: str) -> None:
        """Die Befehlsliste, die Telegram beim Tippen von „/“ zeigt — je
        ``bereich`` (``all_private_chats``, ``all_group_chats``) eine eigene."""
        await self.aufruf(
            "setMyCommands",
            commands=[{"command": c, "description": d} for c, d in befehle],
            scope={"type": bereich},
        )

    async def updates(self, offset: int, warten: int = POLL_SEKUNDEN) -> list[dict]:
        return await self.aufruf(
            "getUpdates",
            offset=offset,
            timeout=warten,
            # ``my_chat_member``: Der Bot erfährt, wann er in eine Gruppe kommt
            # und wann er dort Adminrechte bekommt.
            allowed_updates=["message", "edited_message", "callback_query", "my_chat_member"],
        )

    async def beschreibung_setzen(self, chat_id: int, text: str) -> None:
        try:
            await self.aufruf("setChatDescription", chat_id=chat_id, description=text)
        except TelegramFehler as e:
            if "not modified" not in e.beschreibung:
                raise

    async def bild_setzen(self, chat_id: int, jpeg: bytes) -> None:
        await self.aufruf("setChatPhoto", chat_id=chat_id, _dateien={"photo": ("gruppe.jpg", jpeg, "image/jpeg")})

    async def anheften(self, chat_id: int, message_id: int) -> None:
        await self.aufruf(
            "pinChatMessage", chat_id=chat_id, message_id=message_id, disable_notification=True
        )

    async def loeschen(self, chat_id: int, message_id: int) -> None:
        await self.aufruf("deleteMessage", chat_id=chat_id, message_id=message_id)

    async def senden(
        self,
        chat_id: int,
        text: str,
        *,
        thread_id: int | None = None,
        antwort_auf: int | None = None,
        knoepfe: list[list[dict]] | None = None,
        erzwinge_antwort: bool = False,
        stumm: bool = False,
    ) -> dict:
        markup = None
        if knoepfe is not None:
            markup = {"inline_keyboard": knoepfe}
        elif erzwinge_antwort:
            # ``selective``: nur für den, auf dessen Nachricht geantwortet wird.
            markup = {"force_reply": True, "selective": True}
        return await self.aufruf(
            "sendMessage",
            chat_id=chat_id,
            text=text,
            message_thread_id=thread_id,
            reply_parameters={"message_id": antwort_auf, "allow_sending_without_reply": True}
            if antwort_auf
            else None,
            reply_markup=markup,
            link_preview_options={"is_disabled": True},
            disable_notification=stumm or None,
        )

    async def foto_senden(
        self,
        chat_id: int,
        bild: bytes,
        text: str,
        *,
        knoepfe: list[list[dict]] | None,
        verdeckt: bool = False,
        stumm: bool = False,
    ) -> dict:
        """Ein JPEG mit Unterschrift und Knöpfen. Weiterleiten und Speichern
        sperrt Telegram (``protect_content``): Die Bilder sind ungeprüft."""
        return await self.aufruf(
            "sendPhoto",
            chat_id=chat_id,
            caption=text,
            reply_markup={"inline_keyboard": knoepfe} if knoepfe else None,
            has_spoiler=verdeckt or None,
            disable_notification=stumm or None,
            protect_content=True,
            _dateien={"photo": ("bild.jpg", bild, "image/jpeg")},
        )

    async def foto_ersetzen(
        self,
        chat_id: int,
        message_id: int,
        bild: bytes,
        text: str,
        knoepfe: list[list[dict]] | None,
        *,
        verdeckt: bool = False,
    ) -> None:
        """Tauscht Bild, Unterschrift und Knöpfe einer Nachricht. Anders als
        Löschen (48 Stunden) geht das ohne Frist."""
        try:
            await self.aufruf(
                "editMessageMedia",
                chat_id=chat_id,
                message_id=message_id,
                media={
                    "type": "photo", "media": "attach://bild", "caption": text, "has_spoiler": verdeckt,
                },
                reply_markup={"inline_keyboard": knoepfe or []},
                _dateien={"bild": ("bild.jpg", bild, "image/jpeg")},
            )
        except TelegramFehler as e:
            if "message is not modified" not in e.beschreibung:
                raise

    async def unterschrift(
        self, chat_id: int, message_id: int, text: str, knoepfe: list[list[dict]] | None
    ) -> None:
        try:
            await self.aufruf(
                "editMessageCaption",
                chat_id=chat_id,
                message_id=message_id,
                caption=text,
                reply_markup={"inline_keyboard": knoepfe or []},
            )
        except TelegramFehler as e:
            if "message is not modified" not in e.beschreibung:
                raise

    async def album_senden(
        self, chat_id: int, bilder: list[bytes], *, verdeckt: bool = False
    ) -> list[int]:
        """Mehrere JPEG als Album; zurück kommen die Nummern der Nachrichten.
        Ein Album hat mindestens zwei Bilder, ein einzelnes geht als Foto."""
        if len(bilder) == 1:
            return [(await self.foto_senden(chat_id, bilder[0], "", knoepfe=None, verdeckt=verdeckt))["message_id"]]
        gesendet = await self.aufruf(
            "sendMediaGroup",
            chat_id=chat_id,
            media=[
                {"type": "photo", "media": f"attach://bild{i}", "has_spoiler": verdeckt}
                for i in range(len(bilder))
            ],
            protect_content=True,
            _dateien={f"bild{i}": (f"bild{i}.jpg", b, "image/jpeg") for i, b in enumerate(bilder)},
        )
        return [n["message_id"] for n in gesendet]

    async def video_senden(self, chat_id: int, mp4: bytes, *, verdeckt: bool = False) -> int:
        """Ein MP4 ohne Text und Knöpfe; zurück kommt die Nummer der Nachricht."""
        gesendet = await self.aufruf(
            "sendVideo",
            chat_id=chat_id,
            has_spoiler=verdeckt or None,
            protect_content=True,
            supports_streaming=True,
            _dateien={"video": ("video.mp4", mp4, "video/mp4")},
        )
        return gesendet["message_id"]

    async def bearbeiten(
        self, chat_id: int, message_id: int, text: str, knoepfe: list[list[dict]] | None
    ) -> None:
        try:
            await self.aufruf(
                "editMessageText",
                chat_id=chat_id,
                message_id=message_id,
                text=text,
                reply_markup={"inline_keyboard": knoepfe or []},
                link_preview_options={"is_disabled": True},
            )
        except TelegramFehler as e:
            # Unverändert ist kein Fehler: Zwei Updates hintereinander können
            # dieselbe Karte ergeben.
            if "message is not modified" not in e.beschreibung:
                raise

    async def quittieren(self, callback_id: str, text: str | None = None, alarm: bool = False) -> None:
        await self.aufruf(
            "answerCallbackQuery", callback_query_id=callback_id, text=text, show_alert=alarm
        )

    async def datei(self, file_id: str) -> bytes:
        info = await self.aufruf("getFile", file_id=file_id)
        if (info.get("file_size") or 0) > DATEI_MAX_BYTES:
            raise TelegramFehler(413, "Datei zu groß")
        pfad = info.get("file_path")
        if not pfad:
            raise TelegramFehler(404, "Datei nicht abrufbar")
        try:
            async with self._client() as c:
                r = await c.get(f"{self._basis}/file/bot{self._token}/{pfad}")
        except httpx.HTTPError as e:
            raise TelegramFehler(0, type(e).__name__) from None
        if r.status_code != 200:
            raise TelegramFehler(r.status_code, "Datei nicht abrufbar")
        if len(r.content) > DATEI_MAX_BYTES:
            raise TelegramFehler(413, "Datei zu groß")
        return r.content
