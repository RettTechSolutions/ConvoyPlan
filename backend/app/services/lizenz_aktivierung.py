"""Aktivieren beim Lizenzserver: Code, Anfrage, Antwort, Aktivierungsdatei.

Hier nur die Regeln, ohne Netz und Datenbank; die Ausführung steht in
``lizenz_aktivierung_lauf.py`` (dieselbe Trennung wie bei der Meldung). Das Format
ist ``docs/PROTOKOLL.md`` im Repo ConvoyPlan-Lizenzserver, „Aktivieren“; wer daran
dreht, zieht beide Seiten.

Der Ablauf: Der Kunde bekommt einen **Aktivierungscode**. Die Instanz löst ihn mit
einer signierten Anfrage ein (``POST /v1/aktivieren``) und bekommt eine Kennung
(``anfrage``); ausgestellt wird im Takt der Verwaltung, nicht sofort (E6). Die
Instanz fragt mit ``GET /v1/lizenz/<anfrage>`` nach, bis die Lizenz da ist. Ohne
Netz geht dieselbe Anfrage als **Aktivierungsdatei** per Mail oder Stick; die Lizenz
kommt als Datei zurück und wird wie jeder Schlüssel eingespielt.

Die Lizenz selbst prüft ``instance.lizenz_pruefen`` wie jede andere — eine Antwort
des Servers macht sie nicht gültiger. Die Signatur der Antwort sichert nur, dass
Zustand und Kennung vom Server stammen.
"""
import json
import re
from dataclasses import dataclass
from datetime import date

from app.services import lizenz_kette
from app.services import lizenz_meldung as lm

AKTIVIEREN_PFAD = "/v1/aktivieren"
ABHOLEN_PFAD = "/v1/lizenz/"
DATEI_ART = "convoyplan-aktivierung"

# Wie der Lizenzserver (``regeln.CODE_ZEICHEN``): ohne 0/O, 1/I/L.
CODE_ZEICHEN = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LAENGE = 16
BETREIBER_MAX = 200
ANFRAGE_MUSTER = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

# Zustände der Anfrage, wie der Server sie meldet, und was die Instanz daraus macht.
ANGEFRAGT = "angefragt"
AUSGESTELLT = "ausgestellt"
ZURUECKGEZOGEN = "zurueckgezogen"
AKTIVIERT = "aktiviert"  # Lizenz geprüft und gespeichert
UNGUELTIG = "ungueltig"  # Lizenz kam, gilt hier aber nicht


class AktivierungFehler(Exception):
    """Etwas, das der Superadmin lesen soll — ``status`` für die API."""

    def __init__(self, text: str, status: int = 422):
        super().__init__(text)
        self.text = text
        self.status = status


def code_normalisieren(eingabe: str) -> str:
    """Wie der Server: Großbuchstaben, nur Buchstaben und Ziffern."""
    return "".join(z for z in eingabe.upper() if z.isascii() and z.isalnum())


def code_pruefen(eingabe: str) -> str:
    """Den Code für die Anfrage — oder ein Fehler, den man vor dem Senden sieht.

    Der Server sagt bei einem falschen Code nur „unbekannt oder abgelaufen“.
    Ein Tippfehler (0 statt O, zu kurz) soll nicht so aussehen.
    """
    code = code_normalisieren(eingabe)
    if len(code) != CODE_LAENGE:
        raise AktivierungFehler(
            f"Der Aktivierungscode hat {CODE_LAENGE} Zeichen (vier Gruppen zu vier), "
            f"hier sind es {len(code)}."
        )
    fremd = sorted({z for z in code if z not in CODE_ZEICHEN})
    if fremd:
        raise AktivierungFehler(
            "Diese Zeichen kommen in Aktivierungscodes nicht vor: "
            + ", ".join(fremd)
            + ". (Verwechslungsgefahr: Es gibt kein 0, 1, I, L oder O.)"
        )
    return code


def code_ende(code: str) -> str:
    """Die letzten vier Zeichen — genug, um ihn wiederzuerkennen, zu wenig, um ihn zu benutzen."""
    return code[-4:]


def koerper(
    *,
    instance_id: str,
    instance_pub: str,
    zeit: str,
    code: str = "",
    betreiber: str = "",
    version: str = "",
) -> dict:
    """Der Körper der Anfrage. Felder ohne Wert fallen weg."""
    k: dict = {"instance_id": instance_id, "instance_pub": instance_pub, "zeit": zeit}
    if code:
        k["code"] = code
    betreiber = " ".join(betreiber.split())[:BETREIBER_MAX]
    if betreiber:
        k["betreiber"] = betreiber
    if version:
        k["version"] = version
    return k


def aktivierungsdatei(signieren, k: dict) -> dict:
    """Die Anfrage als Datei — Form wie die Meldedatei, ``art`` sagt, was sie ist."""
    zeit = k["zeit"]
    roh = lm.koerper_bytes(k)
    return {
        "v": 1,
        "art": DATEI_ART,
        "zeit": zeit,
        "koerper": roh.decode("utf-8"),
        "signatur": signieren(lm.signierte_bytes(zeit, roh)),
    }


@dataclass(frozen=True)
class Antwort:
    daten: dict
    geprueft: bool


def antwort_pruefen(
    roh: bytes,
    signatur: str | None,
    zertifikat: str | None,
    instance_id: str,
    heute: date,
    gesperrt: frozenset[str] | set[str] = frozenset(),
    anfrage: str | None = None,
) -> Antwort:
    """Zertifikat (Zweck ``antwort``), Signatur über die empfangenen Bytes, dann
    ``instance_id`` und — beim Abholen — ``anfrage`` gleich der eigenen.

    Ohne Wurzeln (vor Phase 0) ist nichts prüfbar; die Antwort gilt dann als
    ungeprüft und taugt nur als Zustandsanzeige. Eine Lizenz darin wird trotzdem
    nur gespeichert, wenn ``lizenz_pruefen`` sie annimmt.
    """
    try:
        daten = json.loads(roh)
    except ValueError as e:
        raise AktivierungFehler("Antwort des Lizenzservers ist kein JSON", 502) from e
    if not isinstance(daten, dict):
        raise AktivierungFehler("Antwort des Lizenzservers ist unlesbar", 502)
    geprueft = bool(lizenz_kette.WURZELN)
    if geprueft:
        if not signatur or not zertifikat:
            raise AktivierungFehler("Antwort des Lizenzservers ist nicht signiert", 502)
        try:
            lizenz_kette.signiert_pruefen(roh, signatur, zertifikat, "antwort", heute, gesperrt)
        except lizenz_kette.KettenFehler as e:
            raise AktivierungFehler(f"Antwort des Lizenzservers nicht vertrauenswürdig: {e}", 502) from e
    if daten.get("instance_id") != instance_id:
        raise AktivierungFehler("Antwort des Lizenzservers gehört zu einer anderen Instanz", 502)
    if anfrage is not None and daten.get("anfrage") != anfrage:
        raise AktivierungFehler("Antwort des Lizenzservers gehört zu einer anderen Anfrage", 502)
    wert = daten.get("anfrage")
    if not isinstance(wert, str) or not ANFRAGE_MUSTER.match(wert):
        raise AktivierungFehler("Antwort des Lizenzservers ohne gültige Anfrage", 502)
    if daten.get("zustand") not in (ANGEFRAGT, AUSGESTELLT, ZURUECKGEZOGEN):
        raise AktivierungFehler("Antwort des Lizenzservers mit unbekanntem Zustand", 502)
    return Antwort(daten=daten, geprueft=geprueft)


def fehler_aus_status(status: int) -> AktivierungFehler:
    """Was eine Absage des Servers dem Superadmin sagt. Der Server begründet
    absichtlich knapp (404 ist für unbekannt, abgelaufen und zurückgezogen dieselbe)."""
    texte = {
        404: ("Der Lizenzserver kennt diesen Code nicht, oder er ist abgelaufen oder zurückgezogen.", 404),
        409: ("Dieser Code wurde schon von einer anderen Instanz eingelöst.", 409),
        401: (
            "Der Lizenzserver hat die Anfrage abgelehnt. Geht die Uhr dieser Instanz richtig?",
            502,
        ),
        413: ("Der Lizenzserver konnte die Anfrage nicht lesen.", 502),
        422: ("Der Lizenzserver konnte die Anfrage nicht lesen.", 502),
    }
    text, status_aus = texte.get(status, (f"Der Lizenzserver antwortete {status}.", 502))
    return AktivierungFehler(text, status_aus)
