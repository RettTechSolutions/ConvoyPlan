"""Register der gepflegten Datensätze, die der Hosting-Server ausliefert.

Phase 4 im Plan (intern, Repo ConvoyPlan-Lizenzserver,
docs/architektur/2026-12-02-saas-und-onprem-trennen.md): Ein
neuer Datensatz ist **ein Eintrag hier**. Veröffentlichen, Änderungsliste,
Lizenzprüfung (`datenbezug`, Datensatz `<name>.stand`), signierte Auslieferung
(`datenstand`), die Portal-Karte und das Abholen samt Prüfung auf der Instanz
(`datenstand_abruf`) laufen dann mit. Eigener Code bleibt nur, was fachlich ist:
woraus der Inhalt entsteht (`eintraege`) und wie die Instanz ihn übernimmt — die
Übernahme der Leitstellen steht in `leitstellen_abgleich_lauf.py`.

Ein Eintrag braucht:

- `eintraege(db)`: die Einträge, wie sie hinausgehen — JSON-fähige dicts, jedes mit
  dem Feld `schluessel` (stabil über Versionen, daran hängt die Änderungsliste) und
  `anzeigename` (für die Änderungsliste im Portal). Sortierung egal; der Stand wird
  nach `schluessel` sortiert, damit derselbe Inhalt denselben Hash ergibt.
- optional `beilage(db, instanz)`: was je Instanz **neben** dem Stand mitgeht,
  unsigniert und nicht Teil der Version (bei den Leitstellen der Stand der eigenen
  Einreichungen).

Datensatznamen sind Teil der Adresse und des Protokolls — nur Kleinbuchstaben,
Ziffern und Bindestrich, und einmal ausgeliefert nie umbenennen.
"""
from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

_NAME = re.compile(r"^[a-z][a-z0-9-]{1,40}$")


@dataclass(frozen=True)
class Datensatz:
    name: str
    label: str
    eintraege: Callable[[AsyncSession], Awaitable[list[dict]]]
    schluessel: str = "id"
    anzeigename: str = "name"
    beilage: Callable[[AsyncSession, str], Awaitable[dict]] | None = None


REGISTER: dict[str, Datensatz] = {}


def registrieren(d: Datensatz) -> Datensatz:
    if not _NAME.match(d.name):
        raise ValueError(f"Datensatzname {d.name!r} ist nicht erlaubt")
    if d.name in REGISTER and REGISTER[d.name] is not d:
        raise ValueError(f"Datensatz {d.name!r} ist schon registriert")
    REGISTER[d.name] = d
    return d


def holen(name: str) -> Datensatz | None:
    return REGISTER.get(name)


async def inhalt(db: AsyncSession, d: Datensatz) -> dict:
    """Der Live-Inhalt eines Datensatzes in der Form, die veröffentlicht wird."""
    eintraege = sorted(await d.eintraege(db), key=lambda e: str(e[d.schluessel]))
    return {"datensatz": d.name, "eintraege": eintraege}


# ── Leitstellen ──────────────────────────────────────────────────────────


async def _leitstellen(db: AsyncSession) -> list[dict]:
    from app.services.datenstand_ablage import leitstellen_eintraege

    return await leitstellen_eintraege(db)


async def _leitstellen_beilage(db: AsyncSession, instanz: str) -> dict:
    from app.api.routes.leitstellen_zentrale import einreichungen

    return {"einreichungen": [e.model_dump(mode="json") for e in await einreichungen(db, instanz)]}


LEITSTELLEN = registrieren(Datensatz(
    name="leitstellen",
    label="Leitstellen",
    eintraege=_leitstellen,
    schluessel="zentral_id",
    anzeigename="name",
    beilage=_leitstellen_beilage,
))


# ── Rastplätze für Großfahrzeuge ─────────────────────────────────────────


async def _rastplaetze(db: AsyncSession) -> list[dict]:
    from sqlalchemy import select

    from app.models.rastplatz import Rastplatz
    from app.schemas.rastplatz import RastplatzEintrag

    from app.services import rastplatz_sid as sid
    from app.services import rastplatz_sid_lauf as sid_lauf

    zeilen = (await db.execute(select(Rastplatz))).scalars().all()
    frei = await sid_lauf.freigegeben(db)
    # Genau die Felder des Vertrags (`RastplatzEintrag`), ohne `aktualisiert_at`:
    # ein Speichern ohne Änderung ergibt so keinen neuen Stand. SID-Daten nur mit
    # Freigabe (`rastplatz_sid.wirksam`).
    eintraege = []
    for r in zeilen:
        basis = RastplatzEintrag.model_validate(r, from_attributes=True)
        d = sid.wirksam(basis, sid_daten=r.sid_daten, sid_eigen=r.sid_eigen, frei=frei)
        if d is None:
            continue
        e = basis.model_copy(update=d.model_dump()).model_dump(mode="json")
        # Nur mitschicken, wenn gesetzt: sonst änderte das neue Feld jeden Eintrag des Stands.
        e.pop("quelle_sid", None)
        if sid.sid_beteiligt(sid_daten=r.sid_daten, sid_eigen=r.sid_eigen, frei=frei):
            e["quelle_sid"] = True
        eintraege.append(e)
    return eintraege


RASTPLAETZE = registrieren(Datensatz(
    name="rastplaetze",
    label="Rastplätze",
    eintraege=_rastplaetze,
    schluessel="id",
    anzeigename="name",
))
