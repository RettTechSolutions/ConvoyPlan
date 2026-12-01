"""Leitstellen zwischen Instanzen abgleichen — die Entscheidungen.

Eine frisch installierte, selbst gehostete Instanz hat keine einzige Leitstelle,
der Hosting-Server den gepflegten Bestand. Der Abgleich holt dessen Katalog
(`GET /api/leitstellen/katalog`, siehe `api/routes/leitstellen_zentrale.py`) und
entscheidet hier, ohne Netz und ohne Datenbank, was damit geschieht. Ausgeführt
wird in `leitstellen_abgleich_lauf.py`. Plan und Hintergrund:
`docs/superpowers/plans/2026-10-09-leitstellen-abgleich.md`.

**Zwei Gruppen, zwei Prüfwerte.** Was übernommen wurde, steht als Prüfwert in
`zentral_hash`: einer für das Gebiet (Name, Gebietsschlüssel, Fläche), einer für
die Funkangaben (Anrufgruppe, Rufgruppen). Weicht der heutige Inhalt einer Gruppe
davon ab, wurde sie lokal geändert und wird nicht überschrieben. Getrennt, weil
eine Instanz ohne Lizenz keine Funkangaben bekommt (Entscheidung des Herstellers)
und sie selbst einträgt — mit einem gemeinsamen Prüfwert hielte dieses Eintragen
jede spätere Gebietsänderung der Zentrale für immer auf.

**Nichts wird still gedoppelt.** Überschneidet sich ein neuer zentraler Eintrag
mit einer lokalen, nicht verknüpften Leitstelle, wird er ausgelassen und
gemeldet: Der Kanalwechsel wüsste sonst nicht, welche gilt. Die lokale gewinnt.

**Ein leerer Katalog entfernt nichts.** Liefert die Zentrale keinen Eintrag,
obwohl hier verknüpfte stehen, ist eher dort etwas kaputt als alles gelöscht.
"""
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime

# Prüfwert einer Gruppe, die nie übernommen wurde (Funkangaben ohne Lizenz).
NIE = "-"


@dataclass(frozen=True)
class Inhalt:
    name: str
    district_codes: list[str] | None
    geometry: dict | None  # GeoJSON-Geometrie
    anrufgruppe: str
    zusatz_kanaele: list[dict]


@dataclass(frozen=True)
class ZentralEintrag:
    zentral_id: uuid.UUID
    aktualisiert_at: datetime
    name: str
    district_codes: list[str] | None
    geometry: dict | None
    # None = nicht geliefert (Instanz ohne Lizenz)
    anrufgruppe: str | None = None
    zusatz_kanaele: list[dict] | None = None

    @property
    def mit_funk(self) -> bool:
        return self.anrufgruppe is not None


@dataclass(frozen=True)
class LokalEintrag:
    id: uuid.UUID
    name: str
    inhalt: Inhalt
    zentral_id: uuid.UUID | None = None
    zentral_stand: datetime | None = None
    zentral_hash: str | None = None


# ── Prüfwerte ────────────────────────────────────────────────────────────


def _runden(x):
    if isinstance(x, float):
        return round(x, 6)
    if isinstance(x, (list, tuple)):
        return [_runden(v) for v in x]
    if isinstance(x, dict):
        return {k: _runden(v) for k, v in x.items()}
    return x


def _sha(obj) -> str:
    roh = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(roh.encode()).hexdigest()[:24]


def gebiet_hash(name: str, codes: list[str] | None, geometry: dict | None) -> str:
    # Koordinaten gerundet: Hin und zurück durch PostGIS ändert die letzte Stelle.
    return _sha({"n": name.strip(), "c": sorted(codes or []), "g": _runden(geometry)})


def funk_hash(anrufgruppe: str, kanaele: list[dict] | None) -> str:
    return _sha({
        "a": (anrufgruppe or "").strip(),
        "k": [[str(k.get("name", "")).strip(), str(k.get("kanal", "")).strip()] for k in (kanaele or [])],
    })


def hash_von(inhalt: Inhalt, mit_funk: bool) -> str:
    funk = funk_hash(inhalt.anrufgruppe, inhalt.zusatz_kanaele) if mit_funk else NIE
    return f"{gebiet_hash(inhalt.name, inhalt.district_codes, inhalt.geometry)}:{funk}"


def _teile(h: str | None) -> tuple[str | None, str | None]:
    if not h or ":" not in h:
        return None, None
    g, f = h.split(":", 1)
    return g, f


def gebiet_geaendert(lokal: LokalEintrag) -> bool:
    g, _ = _teile(lokal.zentral_hash)
    if g is None:
        return False  # nie übernommen (frisch verknüpft) — nichts Eigenes zu schützen
    i = lokal.inhalt
    return gebiet_hash(i.name, i.district_codes, i.geometry) != g


def funk_geaendert(lokal: LokalEintrag) -> bool:
    """Eigene Funkangaben, die eine Übernahme überschriebe?

    Nie übernommen (`-`): eigen ist, was eingetragen wurde — eine leere
    Anrufgruppe ohne Rufgruppen ist nichts Eigenes.
    """
    _, f = _teile(lokal.zentral_hash)
    i = lokal.inhalt
    if f is None:
        return False
    if f == NIE:
        return bool(i.anrufgruppe.strip() or i.zusatz_kanaele)
    return funk_hash(i.anrufgruppe, i.zusatz_kanaele) != f


# ── Aktionen ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Neu:
    eintrag: ZentralEintrag


@dataclass(frozen=True)
class Aktualisieren:
    lokal_id: uuid.UUID
    eintrag: ZentralEintrag
    gebiet: bool  # Gebiet überschreiben
    funk: bool  # Funkangaben überschreiben


@dataclass(frozen=True)
class Entfernen:
    lokal_id: uuid.UUID


@dataclass(frozen=True)
class Loesen:
    """Zentral entfernt, lokal geändert: bleibt als eigene Leitstelle stehen."""
    lokal_id: uuid.UUID


@dataclass(frozen=True)
class Konflikt:
    """Zentral geändert, lokal auch: nichts überschrieben, im Portal gezeigt."""
    lokal_id: uuid.UUID
    eintrag: ZentralEintrag
    gruppen: tuple[str, ...]  # "gebiet", "funk"


@dataclass(frozen=True)
class Kollision:
    """Neuer zentraler Eintrag überschneidet sich mit lokalen Leitstellen."""
    eintrag: ZentralEintrag
    mit: tuple[str, ...]


@dataclass
class Plan:
    aktionen: list = field(default_factory=list)
    unveraendert: int = 0
    fehler: str | None = None

    def von(self, art: type) -> list:
        return [a for a in self.aktionen if isinstance(a, art)]


def planen(
    lokal: list[LokalEintrag],
    zentral: list[ZentralEintrag],
    kollisionen: dict[uuid.UUID, list[str]] | None = None,
    erzwingen: set[uuid.UUID] | None = None,
) -> Plan:
    """Was mit dem Katalog geschieht.

    `lokal` sind die verknüpften Einträge dieser Instanz (`zentral_id` gesetzt),
    `kollisionen` je noch nicht verknüpftem zentralen Eintrag die Namen lokaler
    Leitstellen mit überlappendem Gebiet (die Datenbank rechnet das aus),
    `erzwingen` lokale Kennungen, für die der Superadmin den zentralen Stand
    ausdrücklich übernimmt.
    """
    kollisionen = kollisionen or {}
    erzwingen = erzwingen or set()
    plan = Plan()
    verknuepft = {e.zentral_id: e for e in lokal if e.zentral_id}

    if not zentral and verknuepft:
        plan.fehler = "Der zentrale Katalog ist leer — nichts entfernt."
        return plan

    for z in zentral:
        le = verknuepft.get(z.zentral_id)
        if le is None:
            mit = kollisionen.get(z.zentral_id)
            plan.aktionen.append(Kollision(z, tuple(mit)) if mit else Neu(z))
            continue
        neuer = le.zentral_stand is None or le.zentral_hash is None or z.aktualisiert_at > le.zentral_stand
        # Funk erstmals geliefert (Lizenz neu): auch ohne neueren Stand nachziehen.
        _, f = _teile(le.zentral_hash)
        funk_neu = z.mit_funk and f == NIE
        if not (neuer or funk_neu or le.id in erzwingen):
            plan.unveraendert += 1
            continue
        if le.id in erzwingen:
            plan.aktionen.append(Aktualisieren(le.id, z, gebiet=True, funk=z.mit_funk))
            continue
        gebiet_eigen = gebiet_geaendert(le)
        funk_eigen = z.mit_funk and funk_geaendert(le)
        gebiet = neuer and not gebiet_eigen
        funk = z.mit_funk and not funk_eigen
        gruppen = tuple(g for g, eigen in (("gebiet", neuer and gebiet_eigen), ("funk", funk_eigen)) if eigen)
        if gebiet or funk:
            plan.aktionen.append(Aktualisieren(le.id, z, gebiet=gebiet, funk=funk))
        if gruppen:
            plan.aktionen.append(Konflikt(le.id, z, gruppen))
        if not (gebiet or funk or gruppen):
            plan.unveraendert += 1

    im_katalog = {z.zentral_id for z in zentral}
    for zid, le in verknuepft.items():
        if zid in im_katalog:
            continue
        eigen = gebiet_geaendert(le) or funk_geaendert(le)
        plan.aktionen.append(Loesen(le.id) if eigen else Entfernen(le.id))
    return plan


def neuer_hash(alt: str | None, inhalt: Inhalt, gebiet: bool, funk: bool) -> str:
    """Prüfwert nach einer Übernahme: übernommene Gruppen neu, die anderen wie bisher."""
    g_alt, f_alt = _teile(alt)
    g = gebiet_hash(inhalt.name, inhalt.district_codes, inhalt.geometry) if gebiet or g_alt is None else g_alt
    f = funk_hash(inhalt.anrufgruppe, inhalt.zusatz_kanaele) if funk else (f_alt or NIE)
    return f"{g}:{f}"
