import asyncio
import logging
import time
from collections import defaultdict
from typing import Callable

from fastapi import WebSocket

from app.services import gruppen

logger = logging.getLogger(__name__)


class TrackingManager:
    """In-process WebSocket connection manager for live vehicle tracking."""

    # After an admin clears a position, ignore late position updates for the same
    # vehicle for this many seconds. Covers the driver's in-flight GPS tick that is
    # sent before its app receives the position_cleared event and stops.
    _CLEAR_SUPPRESS_S = 8.0

    # So lange erkennt der Server eine wiederholte Meldung wieder. Ein Fahrer im
    # Funkloch schickt nach, sobald der Kanal steht — das ist eine Sache von
    # Minuten, nicht von Stunden.
    _ACK_TTL_S = 600.0
    # Obergrenze, damit ein Client mit immer neuen Kennungen den Speicher nicht
    # füllen kann. Bei Überlauf gehen die ältesten zuerst.
    _ACK_MAX = 5000

    def __init__(self):
        self._connections: dict[str, list[WebSocket]] = defaultdict(list)
        self._cleared: dict[tuple[str, str], float] = {}
        # Zusätzliche Interessenten an jedem Broadcast, die keine WebSocket
        # sind. Eingeführt für die MCP-Subscriptions: die brauchen dieselben
        # Ereignisse, aber dieses Modul soll nichts von MCP wissen — es läuft
        # auch auf Instanzen, auf denen MCP abgeschaltet ist.
        self._listeners: list[Callable[[str, dict], None]] = []
        # Verbindungen, die sich mit einer Gerätekennung gemeldet haben. Nur sie
        # bekommen Belegungsnachrichten (``broadcast_belegung``): ältere Clients
        # kennen den Typ nicht, und die angemeldete Weboberfläche las jede
        # unbekannte Nachricht als Position.
        self._mit_kennung: set[WebSocket] = set()
        # Über welchen Link (Slug) eine Verbindung kam. Nach einem Umzug steht sie in einem
        # anderen Raum, gesperrt wird trotzdem ihr Link (``link_trennen``).
        self._links: dict[WebSocket, str] = {}
        # Angemeldete Ansichten, die ``gruppen=1`` nicht mitschickten: Ein vor dem Update
        # geöffneter Tab hat schon eine Kennung, liest Unbekanntes aber als Position ohne
        # Koordinaten, und seine Karte bricht bis zum Neuladen.
        self._ohne_gruppen: set[WebSocket] = set()
        # Quittungen nach (Stamm, client_id), damit eine Meldung, die nach dem Teilen
        # wiederholt wird, nicht zweimal zählt. Ein Future statt des Werts,
        # damit ein Duplikat, das eintrifft, während das Original noch in der
        # Datenbank steckt, auf dessen Ergebnis wartet, statt es zu wiederholen.
        self._acks: dict[tuple[str, str], tuple[float, asyncio.Future]] = {}

    def anzahl_verbindungen(self) -> int:
        """Offene Live-Verbindungen dieses Prozesses (Fahrer-Links, Tracking-
        Ansicht, Begleit-App) — Messgröße der Systemübersicht. Im Verbund je
        Knoten, nicht für die Instanz."""
        return sum(len(v) for v in self._connections.values())

    def add_broadcast_listener(self, listener: "Callable[[str, dict], None]") -> None:
        """Einen Beobachter für jeden Broadcast anmelden.

        Der Beobachter läuft synchron auf der Event-Loop und darf deshalb
        weder blockieren noch werfen — ein Fehler dort würde sonst die
        Live-Verfolgung mitreißen, und die ist der Teil, bei dem ein Ausfall
        im Einsatz unmittelbar weh tut.

        Derselbe Beobachter lässt sich nicht zweimal anmelden: die Montage
        des MCP-Servers läuft in Tests mehrfach gegen denselben Prozess, und
        doppelte Zustellung wäre dort ein Fehler, der erst später auffiele."""
        if listener not in self._listeners:
            self._listeners.append(listener)

    def reset_listeners(self) -> None:
        self._listeners.clear()

    @staticmethod
    def ack_schluessel(convoy_id: str, client_id: str) -> tuple[str, str]:
        """Der Schlüssel für die Quittungen unten. Je Frame **einmal** bilden: Verschwindet die
        Gruppe währenddessen, ergäbe er danach etwas anderes, und die Quittung bliebe offen."""
        return gruppen.stamm(convoy_id), client_id

    def claim_ack(self, key: tuple[str, str]) -> "asyncio.Future | None":
        """Reserviert eine Kennung — oder liefert die Quittung, die schon dafür läuft.

        ``None`` heißt: neu, der Aufrufer verarbeitet den Frame und meldet das
        Ergebnis über ``settle_ack`` (oder gibt die Kennung mit ``forget_ack``
        wieder frei).
        """
        now = time.monotonic()
        entry = self._acks.get(key)
        if entry is not None and now - entry[0] <= self._ACK_TTL_S:
            return entry[1]
        self._prune_acks(now)
        self._acks[key] = (now, asyncio.get_running_loop().create_future())
        return None

    def bekannte_quittung(self, key: tuple[str, str]) -> "asyncio.Future | None":
        """Die Quittung zu einer Kennung, die schon verarbeitet wird oder wurde — ohne zu
        reservieren. Für ``meldungen``: Eine Meldung, die der Kanal schon hatte, ist nicht
        veraltet, nur weil sie über den Tracker spät ankommt."""
        entry = self._acks.get(key)
        if entry is not None and time.monotonic() - entry[0] <= self._ACK_TTL_S:
            return entry[1]
        return None

    def settle_ack(self, key: tuple[str, str], ack: dict) -> None:
        entry = self._acks.get(key)
        if entry is not None and not entry[1].done():
            entry[1].set_result(ack)

    def forget_ack(self, key: tuple[str, str], ack: dict) -> None:
        """Gibt eine Kennung frei, ohne ihr Ergebnis zu merken.

        Wer schon auf sie wartet, bekommt ``ack`` — dieselbe Antwort wie das
        Original — und darf danach erneut versuchen.
        """
        entry = self._acks.pop(key, None)
        if entry is not None and not entry[1].done():
            entry[1].set_result(ack)

    def _prune_acks(self, now: float) -> None:
        expired = [k for k, (at, _) in self._acks.items() if now - at > self._ACK_TTL_S]
        for k in expired:
            del self._acks[k]
        # dict hält die Einfügereihenfolge — vorne stehen die ältesten.
        while len(self._acks) >= self._ACK_MAX:
            del self._acks[next(iter(self._acks))]

    async def connect(self, convoy_id: str, ws: WebSocket, mit_kennung: bool = False, link: str | None = None,
                      ohne_gruppen: bool = False):
        await ws.accept()
        self._connections[convoy_id].append(ws)
        if mit_kennung:
            self._mit_kennung.add(ws)
        if link is not None:
            self._links[ws] = link
        if ohne_gruppen:
            self._ohne_gruppen.add(ws)

    def kennt_gruppen(self, ws: WebSocket) -> bool:
        """Ob diese Verbindung ``gruppe`` und ``gruppen_geaendert`` bekommen darf."""
        return ws in self._mit_kennung and ws not in self._ohne_gruppen

    def umziehen(self, ws: WebSocket, von: str, nach: str) -> None:
        """In den Raum einer anderen Gruppe; Kennung und Link behält die Verbindung.

        Eine schon ausgetragene (Zustellung gescheitert, Link gesperrt) kommt nicht zurück."""
        if ws in self._connections.get(von, []):
            self._connections[von].remove(ws)
            self._connections[nach].append(ws)

    def disconnect(self, convoy_id: str, ws: WebSocket):
        self._mit_kennung.discard(ws)
        self._links.pop(ws, None)
        self._ohne_gruppen.discard(ws)
        try:
            self._connections[convoy_id].remove(ws)
        except ValueError:
            pass

    def mark_cleared(self, convoy_id: str, vehicle_id: str) -> None:
        """Remember that a vehicle's GPS sharing was just reset by an admin.

        Unter dem Stamm: Der verspätete Tick kommt womöglich über einen anderen Konvoi der
        Familie als das Zurücksetzen."""
        self._cleared[(gruppen.stamm(convoy_id), vehicle_id)] = time.monotonic()

    def is_recently_cleared(self, convoy_id: str, vehicle_id: str) -> bool:
        schluessel = (gruppen.stamm(convoy_id), vehicle_id)
        ts = self._cleared.get(schluessel)
        if ts is None:
            return False
        if time.monotonic() - ts > self._CLEAR_SUPPRESS_S:
            self._cleared.pop(schluessel, None)
            return False
        return True

    async def link_trennen(self, slug: str) -> None:
        """Trennt nach dem Sperren eines Links alle Verbindungen, die über ihn kamen — in jedem
        Raum, denn sie ziehen mit ihrem Fahrzeug um. Andere Verbindungen dort bleiben."""
        for ws in [ws for ws, link in self._links.items() if link == slug]:
            for convoy_id in [k for k, offen in self._connections.items() if ws in offen]:
                self.disconnect(convoy_id, ws)
            try:
                await ws.close(code=4403)
            except Exception:
                logger.debug("Verbindung über einen gesperrten Link war schon zu", exc_info=True)

    async def broadcast(self, convoy_id: str, data: dict):
        # Zuerst die Beobachter, jeder für sich abgeschirmt: ein MCP-Abonnent,
        # dessen Zustellung scheitert, darf die WebSocket-Verteilung an die
        # Fahrzeuge nicht aufhalten.
        for listener in self._listeners:
            try:
                listener(convoy_id, data)
            except Exception:
                logger.warning(
                    "Broadcast-Beobachter hat geworfen (convoy_id=%s) — ignoriert",
                    convoy_id, exc_info=True,
                )

        dead: list[WebSocket] = []
        for ws in list(self._connections.get(convoy_id, [])):
            try:
                await ws.send_json(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(convoy_id, ws)

    async def broadcast_neu(self, convoy_id: str, data: dict):
        """Ein Ereignis im Verband, das nur Clients mit Gerätekennung kennen.

        Wie ``broadcast`` — mit den Beobachtern —, aber an WebSockets nur, wo
        eine Kennung mitkam. Aus demselben Grund wie ``broadcast_belegung``:
        Die angemeldete Weboberfläche älterer Fassung las jede unbekannte
        Nachricht als Position, und eine App aus dem Store kennt den Typ nicht."""
        for listener in self._listeners:
            try:
                listener(convoy_id, data)
            except Exception:
                logger.warning(
                    "Broadcast-Beobachter hat geworfen (convoy_id=%s) — ignoriert",
                    convoy_id, exc_info=True,
                )
        await self.broadcast_belegung(convoy_id, data)

    async def broadcast_familie(self, convoy_id: str, data: dict):
        """Wie ``broadcast_belegung``, aber an die Räume des Stamms und aller seiner Gruppen."""
        stamm = gruppen.stamm(convoy_id)
        for raum in [k for k in self._connections if gruppen.stamm(k) == stamm]:
            await self.broadcast_belegung(raum, data)

    async def broadcast_belegung(self, convoy_id: str, data: dict):
        """Wie ``broadcast``, aber nur an Verbindungen mit Gerätekennung.

        Ohne die Beobachter: eine Belegung ist Bedienzustand der Fahrzeugwahl,
        kein Ereignis im Verband."""
        dead: list[WebSocket] = []
        for ws in list(self._connections.get(convoy_id, [])):
            if ws not in self._mit_kennung:
                continue
            if data.get("type") == "gruppen_geaendert" and not self.kennt_gruppen(ws):
                continue
            try:
                await ws.send_json(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(convoy_id, ws)


tracking_manager = TrackingManager()
