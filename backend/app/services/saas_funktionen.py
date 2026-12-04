"""Welche Betreiberfunktionen auf dieser Instanz gelten.

Derselbe Code läuft beim Selbsthoster und auf dem Hosting-Server
(`services/betriebsart.py`). Ein Teil davon ist Geschäft des Hosting-Betreibers
und hat auf einer eigenen Instanz keinen Sinn — dort stünde er nur im Weg.
Plan (intern, Repo ConvoyPlan-Lizenzserver):
docs/architektur/2026-12-02-saas-und-onprem-trennen.md, Phase 5.

- **Pakete je Organisation** (`org_plan`: Kontingente, Laufzeit, Sperre nach
  Ablauf) gibt es nur auf dem Hosting-Server. Selbst gehostet ist die API 404,
  und ein Eintrag, der dort trotzdem in der Datenbank steht (Sicherung vom
  Hosting-Server eingespielt), sperrt niemanden — niemand könnte ihn ändern.
- **Module und Kartengebiet je Organisation** regeln das Verhältnis *zwischen*
  Organisationen. Auf dem Hosting-Server immer; selbst gehostet nur, wenn es
  mehr als eine (echte) Organisation gibt — mehr als eine erlaubt dort nur die
  Lizenz (`max_orgs`, `services/org_kontingent.py`). Das ist die Kopplung an die
  Lizenz, ohne eine zweite Funktionssperre im Code: Unter AGPL wäre die nur ein
  Zaun für Ehrliche. Die Regeln selbst (`org_module`, `kartengebiet`) bleiben,
  wie sie sind; bei einer Organisation gilt ihr Standard (alles frei, ganze Region).

Demo-Organisationen zählen nicht: Sie entstehen und verschwinden von selbst.
"""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.organization import Organization
from app.services import betriebsart


@dataclass(frozen=True)
class Funktionen:
    betriebsart: str
    plaene: bool
    module: bool
    kartengebiet: bool


def plaene(art: str | None = None) -> bool:
    return (art or betriebsart.aktuell()) == betriebsart.HOSTING


def verwaltung_je_org(organisationen: int, art: str | None = None) -> bool:
    """Module und Kartengebiet je Organisation zeigen? Rein — die Zahl kommt herein."""
    return (art or betriebsart.aktuell()) == betriebsart.HOSTING or organisationen > 1


async def anzahl_organisationen(db: AsyncSession) -> int:
    return (await db.execute(
        select(func.count(Organization.id)).where(Organization.is_demo.is_(False))
    )).scalar_one()


async def stand(db: AsyncSession) -> Funktionen:
    art = betriebsart.aktuell()
    je_org = verwaltung_je_org(await anzahl_organisationen(db), art)
    return Funktionen(betriebsart=art, plaene=plaene(art), module=je_org, kartengebiet=je_org)


# ── Abhängigkeiten für die Router der Betreiberfunktionen ────────────────


async def nur_plaene() -> None:
    if not plaene():
        raise HTTPException(status_code=404, detail="Not Found")


async def nur_verwaltung_je_org(db: AsyncSession = Depends(get_db)) -> None:
    if not verwaltung_je_org(await anzahl_organisationen(db)):
        raise HTTPException(status_code=404, detail="Not Found")
