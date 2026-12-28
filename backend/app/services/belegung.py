"""Belegung: welches Gerät für welches Fahrzeug eines Verbands sendet.

Ohne sie konnten zwei Geräte dasselbe Fahrzeug wählen — die App den KdoW, die
Trackingseite im Browser noch einmal den KdoW —, und beide schrieben in dieselbe
Positionszeile. Die Karte sprang zwischen zwei Standorten hin und her, und ein
Status des einen überschrieb den des anderen. Der alte Schutz im Web („ein
Fahrzeug mit Position ist vergeben") war keiner: er stand nur in einer von drei
Oberflächen, und eine Position bleibt in der Datenbank liegen, lange nachdem
niemand mehr sendet.

Die Belegung sitzt deshalb **am Server** und gilt für alle Kanäle zugleich —
Fahrer-Link (App und Web) und angemeldetes Tracking. Ein Gerät weist sich mit
einer selbst erzeugten Kennung aus (Query-Parameter ``client`` am WebSocket),
beansprucht sein Fahrzeug beim **Wählen** (Frame ``belegen``), hält die
Belegung mit jedem Frame für dieses Fahrzeug und gibt sie beim Abwählen frei
(Frame ``freigeben``). Frames eines anderen Geräts für ein belegtes Fahrzeug
werden verworfen, und nur der Absender erfährt davon.

Warum ein Ablauf und kein „solange die Verbindung steht": ein Funkloch trennt
die Verbindung, und das Fahrzeug darf dabei nicht frei werden. Umgekehrt darf
ein abgestürztes Telefon es nicht für immer blockieren. Fünf Minuten ohne jeden
Frame sind länger als jedes Funkloch, das der Keepalive (jede Minute) nicht
überbrückt, und kurz genug, dass eine Besatzung nach einem Gerätetausch nicht
lange wartet. Für den Fall, dass es eilt, gibt die Führung das Fahrzeug mit
„GPS-Freigabe zurücksetzen" sofort frei.

Warum im Speicher und nicht in der Datenbank: Die Belegung lebt so lange wie
die Verbindungen, zu denen sie gehört, und die hält ``tracking_manager`` auch
nur im Speicher. Nach einem Neustart meldet sich jedes sendende Gerät binnen
einer Minute mit seinem Keepalive zurück und hat sein Fahrzeug wieder.

Ein Fahrzeug hat bis zu zwei Plätze (Erstgerät und Reserve für die Position, siehe
:class:`Belegungen`); „belegt" meldet der Server, solange mindestens einer hält.

Die Entscheidung steht in :class:`Belegungen`, ohne Netz und ohne Uhr von
außen, und wird von ``tests/test_fahrzeug_belegung.py`` geprüft.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from typing import Callable, Literal

from fastapi import WebSocket

from app.services import gruppen
from app.services.tracking import tracking_manager

logger = logging.getLogger(__name__)

#: So lange hält eine Belegung ohne jeden Frame ihres Geräts.
ABLAUF_S = 300.0

#: So lange muss die Reserve Positionen liefern, während der Halter schweigt, bevor sie
#: die Position übernimmt.
UEBERNAHME_S = 60.0

#: Liegen zwischen zwei Positionen der Reserve mehr als so viele Sekunden, beginnt ihre Spanne
#: neu. Sonst ergäben ein verirrter Punkt im Halt und der erste beim Anfahren schon „eine Minute".
RESERVE_LUECKE_S = 30.0

_KENNUNG = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

Ergebnis = Literal["neu", "geteilt", "erneuert", "fremd"]
Positionsrecht = Literal["annehmen", "erster", "uebernommen", "reserve"]


def kennung_pruefen(roh: str | None) -> str | None:
    """Die Gerätekennung aus dem Query-Parameter, oder ``None``.

    ``None`` heißt: ein Client von vor der Belegung. Er bekommt eine Kennung je
    Verbindung (:func:`alt_kennung`) und wird **nicht** abgewiesen — eine App aus
    dem Store, die noch nicht aktualisiert ist, soll im Einsatz weiter senden.
    Sichtbar ist er trotzdem: was er sendet, belegt das Fahrzeug für alle
    anderen.
    """
    if roh and _KENNUNG.match(roh):
        return roh
    return None


def alt_kennung() -> str:
    return f"alt-{uuid.uuid4().hex}"


class Belegungen:
    """Wer hält welches Fahrzeug. Je Verband, im Speicher, mit Ablauf.

    Geführt unter dem Stamm (``services/gruppen.py``), in jeder Methode: Wird der Konvoi
    geteilt, bleiben Halter, Reserve und letzter Halter, ohne dass etwas umziehen muss.

    Ein Fahrzeug hat bis zu **zwei** Plätze: das Erstgerät und eine Reserve für die Position
    (Zweitgerät). Ein Gerät, das mit Kennzeichen belegt (``teilen=True``), erklärt sich
    einverstanden, sein Fahrzeug zu teilen; das ist Einverständnis, kein Rang. Ein Gerät ohne
    Kennzeichen bekommt den zweiten Platz nur, wenn der erste von einem Gerät mit Kennzeichen
    gehalten wird — so kommt nach einem Neustart auch ein Erstgerät zurück, wenn sich die
    Reserve zuerst gemeldet hat. Jeder Platz läuft für sich ab.
    """

    def __init__(
        self,
        uhr: Callable[[], float] = time.monotonic,
        ablauf_s: float = ABLAUF_S,
        stamm: Callable[[str], str] = lambda convoy_id: convoy_id,
    ):
        self._stamm = stamm
        self._uhr = uhr
        self._ablauf_s = ablauf_s
        # (convoy_id, vehicle_id) → geordnete Plätze [Kennung, zuletzt gesehen, teilt, kann_reserve]; wer
        # zuerst kam, steht vorn. Rückt Platz 1 weg, rückt Platz 2 auf.
        self._halter: dict[tuple[str, str], list[list]] = {}
        # (convoy_id, vehicle_id) → das Gerät, das das Fahrzeug zuletzt hielt (vorderer Platz) —
        # auch über den Ablauf hinaus. Daran hängt der Nahfunk-Schlüssel (services/nahfunk.py):
        # Eine Besatzung im Funkloch verliert nach fünf Minuten ihre Belegung, aber nicht den
        # Weg über den Tracker. Neu wird er erst, wenn ein anderes Gerät belegt oder jemand
        # freigibt.
        self._letzter: dict[tuple[str, str], str] = {}
        # (convoy_id, vehicle_id) → [Positionshalter, Uhr seiner letzten angenommenen Position,
        # Uhr der ersten Reserve-Position seither (oder None), Uhr der letzten Reserve-Position
        # (oder None)]. Der Halter fällt nur weg, wenn sein Platz verschwindet (freigeben,
        # ablaufen, leeren), nie schon in beanspruchen.
        self._recht: dict[tuple[str, str], list] = {}

    def _schluessel(self, convoy_id: str, vehicle_id: str) -> tuple[str, str]:
        return self._stamm(convoy_id), vehicle_id

    def _recht_pruefen(self, schluessel: tuple[str, str]) -> None:
        """Räumt den Halter ab, dessen Platz verschwunden ist.

        Bleibt ein anderes Gerät übrig, merkt sich der Eintrag den abgetretenen Halter weiter:
        Das übrige Gerät wird mit seiner nächsten Position Halter und erfährt es (``uebernommen``).
        """
        recht = self._recht.get(schluessel)
        if recht and recht[0] not in [p[0] for p in self._halter.get(schluessel, [])]:
            if self._halter.get(schluessel):
                return
            del self._recht[schluessel]

    def _aktiv(self, platz: list, jetzt: float) -> bool:
        return jetzt - platz[1] <= self._ablauf_s

    def beanspruchen(
        self,
        convoy_id: str,
        vehicle_id: str,
        kennung: str,
        teilen: bool = False,
        kann_reserve: bool = False,
    ) -> Ergebnis:
        """Beansprucht oder erneuert.

        ``neu``: erster Platz, ``geteilt``: zweiter Platz, ``erneuert``: das Gerät hielt schon,
        ``fremd``: abgewiesen (ein Gerät ohne Kennzeichen hält, oder beide Plätze sind besetzt).
        """
        jetzt = self._uhr()
        schluessel = self._schluessel(convoy_id, vehicle_id)
        plaetze = self._halter.get(schluessel, [])
        eigener = next((p for p in plaetze if p[0] == kennung), None)
        # Abgelaufene Plätze anderer Geräte sind frei und rücken nicht mehr nach.
        andere = [p for p in plaetze if p[0] != kennung and self._aktiv(p, jetzt)]
        if eigener is not None:
            eigener[1] = jetzt
            # Das Einverständnis wird nur gesetzt, nie von einem Frame ohne Kennzeichen gesenkt.
            eigener[2] = eigener[2] or teilen
            eigener[3] = eigener[3] or kann_reserve
            ergebnis: Ergebnis = "erneuert"
            plaetze = [p for p in plaetze if p is eigener or p in andere]
        elif not andere:
            plaetze = [[kennung, jetzt, teilen, kann_reserve]]
            ergebnis = "neu"
        elif len(andere) == 1 and (teilen or andere[0][2]):
            plaetze = [andere[0], [kennung, jetzt, teilen, kann_reserve]]
            ergebnis = "geteilt"
        else:
            # Abgelaufenes wegräumen, ohne dass das fremde Gerät etwas bekommt.
            if andere:
                self._halter[schluessel] = andere
            return "fremd"
        self._halter[schluessel] = plaetze
        self._letzter[schluessel] = plaetze[0][0]
        return ergebnis

    def freigeben(self, convoy_id: str, vehicle_id: str, kennung: str | None) -> bool:
        """Gibt frei. ``kennung=None`` gibt ohne Ansehen des Halters frei (Führung, beide Plätze).

        Ein fremdes Gerät kann nichts freigeben, was es nicht hält — sonst reichte
        ein ``freigeben``-Frame, um jemandem sein Fahrzeug wegzunehmen. Gibt das Erstgerät
        frei, rückt das zweite auf.
        """
        schluessel = self._schluessel(convoy_id, vehicle_id)
        plaetze = self._halter.get(schluessel)
        if not plaetze:
            # Abgelaufen, aber ausdrücklich freigegeben: Der Weg über den Tracker endet auch.
            if kennung is None or self._letzter.get(schluessel) == kennung:
                self._letzter.pop(schluessel, None)
            self._recht.pop(schluessel, None)
            return False
        if kennung is None:
            del self._halter[schluessel]
            self._letzter.pop(schluessel, None)
            self._recht.pop(schluessel, None)
            return True
        rest = [p for p in plaetze if p[0] != kennung]
        if len(rest) == len(plaetze):
            return False
        if rest:
            self._halter[schluessel] = rest
            self._letzter[schluessel] = rest[0][0]
        else:
            del self._halter[schluessel]
            self._letzter.pop(schluessel, None)
        self._recht_pruefen(schluessel)
        return True

    def ablaufen(self, convoy_id: str) -> list[tuple[str, int]]:
        """Räumt abgelaufene Plätze dieses Verbands ab.

        Nennt je betroffenem Fahrzeug, wie viele Geräte es danach noch hält (0 = frei).
        """
        grenze = self._uhr() - self._ablauf_s
        betroffen: list[tuple[str, int]] = []
        stamm = self._stamm(convoy_id)
        for s in [s for s in self._halter if s[0] == stamm]:
            plaetze = self._halter[s]
            rest = [p for p in plaetze if p[1] >= grenze]
            if len(rest) == len(plaetze):
                continue
            if rest:
                self._halter[s] = rest
                self._letzter[s] = rest[0][0]
            else:
                del self._halter[s]
            self._recht_pruefen(s)
            betroffen.append((s[1], len(rest)))
        return betroffen

    def position(self, convoy_id: str, vehicle_id: str, kennung: str) -> Positionsrecht:
        """Darf die Position dieses Geräts geschrieben werden?

        ``annehmen``: Halter (oder einziges Gerät), ``erster``: annehmen, und das Gerät ist eben
        Halter geworden, ohne dass es vorher einen gab (erste Position nach dem Belegen, nach
        einem Neustart, nach der Freigabe durch die Führung) — es muss das erfahren, weil es sich
        vielleicht für die Reserve hält. ``uebernommen``: die Reserve hat den Halter nach
        :data:`UEBERNAHME_S` eigener Positionen abgelöst — oder sein Platz ist verschwunden
        (Freigabe, Ablauf) —, ``reserve``: verwerfen. Wer keinen aktiven Platz hält, wird
        angenommen und ändert nichts. Eine Lücke von mehr als :data:`RESERVE_LUECKE_S` zwischen
        zwei Reserve-Positionen startet deren Spanne neu.
        Frischt den Platz nicht auf; das tut vorher ``beanspruchen``.
        """
        jetzt = self._uhr()
        schluessel = self._schluessel(convoy_id, vehicle_id)
        aktive = [p[0] for p in self._halter.get(schluessel, []) if self._aktiv(p, jetzt)]
        if kennung not in aktive:
            # Ein Gerät ohne Platz (älterer Client, den die Belegung nie abweist) ändert nichts.
            return "annehmen"
        recht = self._recht.get(schluessel)
        if len(aktive) < 2 or recht is None or recht[0] not in aktive:
            # Wechselt der Halter von einem anderen Gerät, erfährt es das neue (``uebernommen``);
            # gab es keinen, erfährt es der erste (``erster``).
            if recht is not None and recht[0] == kennung:
                ergebnis: Positionsrecht = "annehmen"
            else:
                ergebnis = "erster" if recht is None else "uebernommen"
            self._recht[schluessel] = [kennung, jetzt, None, None]
            return ergebnis
        if recht[0] == kennung:
            recht[1] = jetzt
            recht[2] = None
            recht[3] = None
            return "annehmen"
        if recht[2] is None or jetzt - recht[3] > RESERVE_LUECKE_S:
            recht[2] = jetzt
        recht[3] = jetzt
        if jetzt - recht[2] >= UEBERNAHME_S:
            self._recht[schluessel] = [kennung, jetzt, None, None]
            return "uebernommen"
        return "reserve"

    def positionshalter(self, convoy_id: str, vehicle_id: str) -> str | None:
        """Wer die Position gerade schreiben darf, oder ``None``."""
        schluessel = self._schluessel(convoy_id, vehicle_id)
        recht = self._recht.get(schluessel)
        jetzt = self._uhr()
        if recht and any(p[0] == recht[0] and self._aktiv(p, jetzt) for p in self._halter.get(schluessel, [])):
            return recht[0]
        return None

    def teilt(self, convoy_id: str, vehicle_id: str, kennung: str) -> bool:
        """Hat dieses Gerät sein Fahrzeug mit Kennzeichen belegt (und hält es noch)?"""
        grenze = self._uhr() - self._ablauf_s
        return any(
            p[0] == kennung and p[1] >= grenze and p[2]
            for p in self._halter.get(self._schluessel(convoy_id, vehicle_id), [])
        )

    def kann_reserve(self, convoy_id: str, vehicle_id: str, kennung: str) -> bool:
        """Hat dieses Gerät gemeldet, dass es Reserve-Hinweise versteht (und hält es noch)?"""
        grenze = self._uhr() - self._ablauf_s
        return any(
            p[0] == kennung and p[1] >= grenze and p[3]
            for p in self._halter.get(self._schluessel(convoy_id, vehicle_id), [])
        )

    def geraete(self, convoy_id: str, vehicle_id: str) -> int:
        """Wie viele Geräte das Fahrzeug gerade halten (0–2)."""
        grenze = self._uhr() - self._ablauf_s
        return sum(1 for p in self._halter.get(self._schluessel(convoy_id, vehicle_id), []) if p[1] >= grenze)

    def belegte(self, convoy_id: str, ausser: str | None = None) -> list[str]:
        """Fahrzeuge, die ein anderes Gerät hält — ohne die, die ``ausser`` selbst hält."""
        grenze = self._uhr() - self._ablauf_s
        stamm = self._stamm(convoy_id)
        ergebnis = []
        for (cid, vehicle_id), plaetze in self._halter.items():
            if cid != stamm:
                continue
            aktiv = [p[0] for p in plaetze if p[1] >= grenze]
            if aktiv and ausser not in aktiv:
                ergebnis.append(vehicle_id)
        return sorted(ergebnis)

    def voll(self, convoy_id: str, ausser: str | None = None) -> list[str]:
        """Fahrzeuge mit zwei aktiven Plätzen, von denen ``ausser`` keinen hält."""
        grenze = self._uhr() - self._ablauf_s
        stamm = self._stamm(convoy_id)
        ergebnis = []
        for (cid, vehicle_id), plaetze in self._halter.items():
            if cid != stamm:
                continue
            aktiv = [p[0] for p in plaetze if p[1] >= grenze]
            if len(aktiv) >= 2 and ausser not in aktiv:
                ergebnis.append(vehicle_id)
        return sorted(ergebnis)

    def gehalten(self, convoy_id: str, kennung: str) -> list[str]:
        """Fahrzeuge, die ``kennung`` selbst hält — für „wer hat quittiert"."""
        grenze = self._uhr() - self._ablauf_s
        stamm = self._stamm(convoy_id)
        return sorted(
            vehicle_id
            for (cid, vehicle_id), plaetze in self._halter.items()
            if cid == stamm and any(p[0] == kennung and p[1] >= grenze for p in plaetze)
        )

    def letzter_halter(self, convoy_id: str, vehicle_id: str) -> str | None:
        """Wer das Fahrzeug zuletzt hielt, auch wenn die Belegung abgelaufen ist (Nahfunk)."""
        return self._letzter.get(self._schluessel(convoy_id, vehicle_id))

    def leeren(self) -> None:
        self._halter.clear()
        self._letzter.clear()
        self._recht.clear()


belegungen = Belegungen(stamm=gruppen.stamm)


async def _melden(convoy_id: str, vehicle_id: str, geraete: int) -> None:
    """Meldet die Platzzahl eines Fahrzeugs (0 = frei) an alle Verbindungen mit Kennung.

    An die ganze Familie: Der Fahrer-Link bietet die Fahrzeuge aller Gruppen zur Wahl an."""
    await tracking_manager.broadcast_familie(
        convoy_id,
        {"type": "belegung", "vehicle_id": vehicle_id, "belegt": geraete > 0, "geraete": geraete},
    )


async def _abgelaufene_melden(convoy_id: str) -> None:
    for vehicle_id, verbleibend in belegungen.ablaufen(convoy_id):
        await _melden(convoy_id, vehicle_id, verbleibend)


async def pruefen(
    convoy_id: str,
    vehicle_id: str,
    kennung: str,
    ws: WebSocket | None,
    durchsetzen: bool,
    teilen: bool = False,
    kann_reserve: bool = False,
) -> bool:
    """Darf dieses Gerät für dieses Fahrzeug senden? Beansprucht dabei.

    ``durchsetzen=False`` für Clients ohne Kennung: ihr Frame geht immer durch,
    belegt aber ein freies Fahrzeug. Wird ein Frame abgewiesen, erfährt es nur
    der Absender (``belegung_abgelehnt``) — alle anderen haben nichts verpasst.
    ``teilen``: das Gerät belegt mit Kennzeichen (Zweitgerät) und bekommt, wenn es den
    zweiten Platz erhält, ``positionshalter eigen: false`` — es ist Reserve.
    """
    await _abgelaufene_melden(convoy_id)
    if (
        not durchsetzen
        and belegungen.geraete(convoy_id, vehicle_id) > 0
        and vehicle_id not in belegungen.gehalten(convoy_id, kennung)
    ):
        # Ein Client ohne Kennung nimmt ein freies Fahrzeug, aber nie einen zweiten Platz:
        # Sein Frame geht durch wie bisher, ohne Platz und ohne Meldung.
        return True
    ergebnis = belegungen.beanspruchen(convoy_id, vehicle_id, kennung, teilen, kann_reserve)
    if ergebnis == "neu":
        await _melden(convoy_id, vehicle_id, 1)
        return True
    if ergebnis == "geteilt":
        await _melden(convoy_id, vehicle_id, 2)
        if teilen and durchsetzen and ws is not None:
            try:
                await ws.send_json({"type": "positionshalter", "vehicle_id": vehicle_id, "eigen": False})
            except Exception:
                logger.debug("positionshalter nicht zustellbar (convoy_id=%s)", convoy_id, exc_info=True)
        return True
    if ergebnis == "erneuert":
        return True
    if not durchsetzen:
        return True
    if ws is not None:
        try:
            await ws.send_json({"type": "belegung_abgelehnt", "vehicle_id": vehicle_id})
        except Exception:
            # Die Verbindung ist schon weg — verworfen ist der Frame trotzdem,
            # und das Gerät bekommt beim Wiederverbinden den Stand.
            logger.debug("belegung_abgelehnt nicht zustellbar (convoy_id=%s)", convoy_id, exc_info=True)
    return False


async def freigeben(convoy_id: str, vehicle_id: str, kennung: str | None) -> None:
    """Gibt frei und meldet es — nur, wenn wirklich etwas frei wurde."""
    if belegungen.freigeben(convoy_id, vehicle_id, kennung):
        await _melden(convoy_id, vehicle_id, belegungen.geraete(convoy_id, vehicle_id))


async def stand_senden(convoy_id: str, kennung: str, ws: WebSocket) -> None:
    """Schickt einer neuen Verbindung, was andere Geräte gerade halten."""
    await _abgelaufene_melden(convoy_id)
    try:
        await ws.send_json({
            "type": "belegungen",
            "vehicle_ids": belegungen.belegte(convoy_id, ausser=kennung),
            "voll": belegungen.voll(convoy_id, ausser=kennung),
        })
    except Exception:
        # Gleich nach dem Aufbau wieder getrennt — der nächste Aufbau schickt ihn neu.
        logger.debug("Belegungsstand nicht zustellbar (convoy_id=%s)", convoy_id, exc_info=True)
