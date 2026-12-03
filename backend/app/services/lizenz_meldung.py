"""Meldung an den Lizenzserver: was hineingeht, wie signiert wird, was die Antwort bewirkt.

Hier nur die Regeln, ohne Netz und Datenbank; die Ausführung steht in
``lizenz_meldung_lauf.py`` (dieselbe Trennung wie beim Leitstellen-Abgleich).
Das Format ist ``docs/PROTOKOLL.md`` im Repo ConvoyPlan-Lizenzserver; wer daran
dreht, zieht beide Seiten.

**Was hineingeht** ist die Zusage an den Betreiber, und das Admin-Portal zeigt
sie wörtlich (Ausklapper „Was gemeldet wird“): Fassung, Lizenz (nur ihr
SHA-256 und ihre ID), Betriebsart, Region und je Organisation Name und Zahlen.
**Nie** Personen (Namen, Mail-Adressen), Positionen, Konvoi- oder Ortsnamen.
Demo-Organisationen gehen nur als Zahl hinein: Ihre Namen tippt ein Besucher
der Demo, und was dort steht, weiß niemand.

**Offline ist der Normalfall**, kein Fehler: Eine Meldung blockiert nie den
Start und nie eine Anfrage, und ihr Scheitern ändert an der Lizenz nichts (E2,
E3 im Lizenzserver-Plan). Wirkung hat nur eine signierte, geprüfte Antwort.
"""
import json
import random
from dataclasses import dataclass, field
from datetime import date

from app.services import lizenz_kette

MELDE_PFAD = "/v1/meldung"
KOPF_ZEIT = "X-CP-Zeit"
KOPF_SIGNATUR = "X-CP-Signatur"
KOPF_ZERTIFIKAT = "X-CP-Zertifikat"

# Zeitplan (PROTOKOLL.md, „Zeitplan in der Instanz“).
START_VERZUG_S = (30, 120)
STANDARD_ABSTAND_S = 24 * 3600
# Was der Server als Abstand vorgibt, wird eingefasst: Ein Fehler dort soll
# weder eine Meldung je Sekunde noch nie wieder eine ergeben.
ABSTAND_GRENZEN_S = (3600, 7 * 24 * 3600)
RUECKZUG_S = (3600, 6 * 3600, 24 * 3600)
FRIST_S = 10.0

MELDEDATEI_ART = "convoyplan-meldedatei"


@dataclass(frozen=True)
class OrgZahlen:
    id: str
    name: str
    demo: bool
    fahrzeuge: int = 0
    planer: int = 0
    mitglieder: int = 0
    tracker: int = 0
    konvois_30_tage: int = 0
    module: tuple[str, ...] = ()


ZAEHLFELDER = ("fahrzeuge", "planer", "mitglieder", "tracker", "konvois_30_tage")


@dataclass(frozen=True)
class Stand:
    """Was die Instanz über sich weiß, ohne Zeit und Nummer."""

    instance_id: str
    instance_pub: str
    lizenz_schluessel: str = ""
    lizenz_id: str = ""
    version: str = ""
    kanal: str = ""
    commit: str = ""
    betriebsart: str = ""
    demo_modus: bool = True
    region: str = ""
    knoten: str = ""
    organisationen: tuple[OrgZahlen, ...] = ()


def nutzlast(stand: Stand, seq: int, zeit: str) -> dict:
    """Der Körper der Meldung. Felder ohne Wert fallen weg, statt leer mitzugehen."""
    orgs = [o for o in stand.organisationen if not o.demo]
    demo = [o for o in stand.organisationen if o.demo]
    summen = {f: sum(getattr(o, f) for o in orgs) for f in ZAEHLFELDER}
    summen["organisationen"] = len(orgs)
    summen["demo_organisationen"] = len(demo)
    koerper: dict = {
        "instance_id": stand.instance_id,
        "instance_pub": stand.instance_pub,
        "seq": seq,
        "zeit": zeit,
        "demo_modus": stand.demo_modus,
        "organisationen": [
            {
                "id": o.id,
                "name": o.name,
                "demo": False,
                **{f: getattr(o, f) for f in ZAEHLFELDER},
                "module": sorted(o.module),
            }
            for o in sorted(orgs, key=lambda o: o.id)
        ],
        "summen": summen,
    }
    if stand.lizenz_schluessel.strip():
        koerper["lizenz_sha256"] = lizenz_kette.lizenz_sha256(stand.lizenz_schluessel)
    for feld in ("lizenz_id", "version", "kanal", "commit", "betriebsart", "region", "knoten"):
        wert = getattr(stand, feld)
        if wert:
            koerper[feld] = wert
    return koerper


def koerper_bytes(koerper: dict) -> bytes:
    return lizenz_kette.kanonisch(koerper)


def signierte_bytes(zeit: str, koerper: bytes) -> bytes:
    """Was die Instanz signiert: Zeitkopf, Zeilenumbruch, Körper."""
    return zeit.encode("utf-8") + b"\n" + koerper


# ── Antwort ──────────────────────────────────────────────────────────────


class AntwortFehler(Exception):
    """Die Antwort gilt nicht — für die Instanz dasselbe wie ein Netzfehler."""


@dataclass(frozen=True)
class Antwort:
    daten: dict
    # False, solange die Instanz keine Wurzeln kennt (vor Phase 0): angenommen
    # hat der Server, aber was er sagt, bewirkt nichts.
    geprueft: bool


def antwort_pruefen(
    koerper: bytes,
    signatur: str | None,
    zertifikat: str | None,
    instance_id: str,
    seq: int,
    heute: date,
    gesperrt: frozenset[str] | set[str] = frozenset(),
) -> Antwort:
    """Reihenfolge wie im Protokoll: Zertifikat, Signatur über die empfangenen
    Bytes, dann ``instance_id`` und ``seq`` gleich der eigenen Meldung."""
    try:
        daten = json.loads(koerper)
    except ValueError as e:
        raise AntwortFehler("Antwort ist kein JSON") from e
    if not isinstance(daten, dict) or daten.get("ok") is not True:
        raise AntwortFehler("Antwort ohne ok")
    geprueft = bool(lizenz_kette.WURZELN)
    if geprueft:
        if not signatur or not zertifikat:
            raise AntwortFehler("Antwort ist nicht signiert")
        try:
            lizenz_kette.signiert_pruefen(koerper, signatur, zertifikat, "antwort", heute, gesperrt)
        except lizenz_kette.KettenFehler as e:
            raise AntwortFehler(f"Antwort nicht vertrauenswürdig: {e}") from e
    if daten.get("instance_id") != instance_id or daten.get("seq") != seq:
        raise AntwortFehler("Antwort gehört zu einer anderen Meldung")
    return Antwort(daten=daten, geprueft=geprueft)


@dataclass
class Wirkung:
    """Was eine geprüfte Antwort in der Instanz ändert."""

    abstand_s: int = STANDARD_ABSTAND_S
    widerrufen: bool | None = None  # None = keine Aussage (ungeprüft)
    gesperrte_aussteller: frozenset[str] = frozenset()
    hinweise: list[dict] = field(default_factory=list)
    lizenz_neu: str | None = None


def _abstand(wert: object) -> int:
    try:
        s = int(wert)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return STANDARD_ABSTAND_S
    return max(ABSTAND_GRENZEN_S[0], min(ABSTAND_GRENZEN_S[1], s))


def _hinweise(wert: object) -> list[dict]:
    if not isinstance(wert, list):
        return []
    aus = []
    for h in wert[:20]:
        if isinstance(h, dict) and h.get("text"):
            aus.append(
                {
                    "id": str(h.get("id", ""))[:64],
                    "stufe": h.get("stufe") if h.get("stufe") in ("info", "warnung", "dringend") else "info",
                    "text": str(h["text"])[:2000],
                }
            )
    return aus


def auswerten(antwort: Antwort, bisher_gesperrt: frozenset[str]) -> Wirkung:
    """Aus einer Antwort die Wirkung. Eine ungeprüfte bewirkt nur den Abstand."""
    d = antwort.daten
    if not antwort.geprueft:
        return Wirkung(abstand_s=_abstand(d.get("naechste_meldung_s")), gesperrte_aussteller=bisher_gesperrt)
    neu = d.get("gesperrte_aussteller") or []
    gesperrt = bisher_gesperrt | frozenset(str(k) for k in neu if isinstance(k, str))
    lizenz_neu = d.get("lizenz_neu")
    return Wirkung(
        abstand_s=_abstand(d.get("naechste_meldung_s")),
        widerrufen=d.get("widerrufen") is True,
        gesperrte_aussteller=gesperrt,
        hinweise=_hinweise(d.get("hinweise")),
        lizenz_neu=lizenz_neu.strip() if isinstance(lizenz_neu, str) and lizenz_neu.strip() else None,
    )


# ── Zeitplan ─────────────────────────────────────────────────────────────


def mit_zufall(abstand_s: int, rng: random.Random | None = None) -> float:
    """Abstand plus bis zu 10 % — sonst meldeten alle Instanzen nach einem
    Ausfall des Servers im selben Augenblick."""
    return abstand_s * (1 + (rng or random).random() * 0.1)


def rueckzug_s(fehler_in_folge: int) -> int:
    """Wartezeit nach dem n-ten Fehlschlag in Folge (1 h, 6 h, dann 24 h)."""
    return RUECKZUG_S[min(max(fehler_in_folge, 1), len(RUECKZUG_S)) - 1]


# ── Meldedatei ───────────────────────────────────────────────────────────


def meldedatei(identitaet_signieren, koerper: dict) -> dict:
    """Die Meldung als Datei, für Instanzen ohne Netz (Mail oder USB-Stick).

    Derselbe Körper und dieselbe Signatur wie online; ``koerper`` steht als
    exakter Text darin, weil die Signatur über genau diese Bytes läuft.
    """
    zeit = koerper["zeit"]
    roh = koerper_bytes(koerper)
    return {
        "v": 1,
        "art": MELDEDATEI_ART,
        "zeit": zeit,
        "koerper": roh.decode("utf-8"),
        "signatur": identitaet_signieren(signierte_bytes(zeit, roh)),
    }
