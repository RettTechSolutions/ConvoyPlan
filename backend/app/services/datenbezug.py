"""Datenbezug: gepflegte Datensätze des Hosting-Servers nur gegen gültige Lizenz.

Was der Hersteller pflegt (heute der Leitstellen-Katalog), ist die Arbeit, die
er schützen will. Unter AGPL schützt eine Sperre im Code nichts — der
Selbsthoster hat den Quelltext. Wirksam ist nur, was **auf diesem Server**
liegt und ihn nur gegen gültige Lizenz verlässt. Plan (intern, Repo
ConvoyPlan-Lizenzserver): docs/architektur/2026-12-02-saas-und-onprem-trennen.md,
Phase 1 und 2.

Gültig heißt (`pruefen`, ohne Datenbank und Uhr):

- **Signatur** und `expires` — `license.validate_license`.
- **Gebunden.** Die Instanzkennung im Kopf gibt der Client selbst an; ein
  Schlüssel ohne `instance_id` wäre deshalb überall gültig. Solche Schlüssel
  bekommen keine Daten.
- **Vertrag läuft** — `contract_until` plus `KULANZ_TAGE`, wie die Kulanz eines
  Plans. Ohne `contract_until` (Schlüssel vor v2) entscheidet `expires` allein.
- **Nicht gesperrt** — Fingerabdruck des Schlüssels oder Instanzkennung in
  `datenbezug_sperren`, gepflegt vom Superadmin.

Jede Anfrage steht im Protokoll (`datenbezug_abrufe`, auch Ablehnungen), und je
Schlüssel gilt `GRENZE_JE_STUNDE` — gezählt in der Datenbank, damit die Grenze
auch über mehrere Backends hält. Der Schlüssel selbst wird nie gespeichert, nur
sein SHA-256.
"""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.datenbezug import DatenbezugAbruf, DatenbezugSperre
from app.services.license import LicenseInfo, validate_license

KULANZ_TAGE = 14
GRENZE_JE_STUNDE = 30
AUFBEWAHRUNG_TAGE = 180

OK = "ok"
# Gründe und was die anfragende Instanz ihrem Admin dazu sagt. Die Texte gehen
# als `detail.meldung` hinaus und stehen dort im Portal.
GRUENDE: dict[str, str] = {
    "lizenz_fehlt": "Gepflegte Daten des Herstellers gibt es nur mit gültigem Lizenzschlüssel. "
                    "Lizenz im Admin-Bereich unter System → Lizenz eintragen.",
    "instanz_fehlt": "Die Anfrage nennt keine Instanzkennung.",
    "lizenz_ungueltig": "Der Lizenzschlüssel ist ungültig.",
    "lizenz_abgelaufen": "Der Lizenzschlüssel ist abgelaufen.",
    "lizenz_andere_instanz": "Der Lizenzschlüssel gehört zu einer anderen Installation.",
    "lizenz_ungebunden": "Der Lizenzschlüssel ist an keine Installation gebunden. "
                         "Bitte beim Hersteller einen Schlüssel für diese Instanz anfordern.",
    "vertrag_abgelaufen": "Der Wartungsvertrag ist abgelaufen; gepflegte Daten gibt es erst nach Verlängerung.",
    "gesperrt": "Der Datenbezug für diese Lizenz bzw. Instanz ist gesperrt. Bitte den Hersteller kontaktieren.",
    "zu_viele_abrufe": "Zu viele Abrufe in der letzten Stunde. Der tägliche Abgleich braucht einen.",
}


@dataclass(frozen=True)
class Befund:
    grund: str
    fingerabdruck: str | None = None
    lizenz: LicenseInfo | None = None

    @property
    def ok(self) -> bool:
        return self.grund == OK

    @property
    def meldung(self) -> str:
        return GRUENDE.get(self.grund, "")


def fingerabdruck(schluessel: str) -> str:
    return hashlib.sha256(schluessel.strip().encode()).hexdigest()


def bezug_bis(info: LicenseInfo) -> date | None:
    """Letzter Tag mit Datenbezug aus dem Vertrag; None = kein Vertragsdatum."""
    if not info.contract_until:
        return None
    return date.fromisoformat(info.contract_until) + timedelta(days=KULANZ_TAGE)


def pruefen(
    schluessel: str,
    instanz: str,
    heute: date,
    gesperrte_lizenzen: frozenset[str] = frozenset(),
    gesperrte_instanzen: frozenset[str] = frozenset(),
) -> Befund:
    """Darf diese Anfrage Daten bekommen? Rein — Sperren und Datum kommen herein."""
    schluessel = (schluessel or "").strip()
    if not schluessel:
        return Befund("lizenz_fehlt")
    fp = fingerabdruck(schluessel)
    if not instanz:
        return Befund("instanz_fehlt", fp)
    info = validate_license(schluessel, instanz)
    if not info.valid:
        # Die Gründe stehen nur im Fehlertext von validate_license; Signatur und
        # Felder waren dann schon geprüft.
        if info.error.startswith("License expired"):
            return Befund("lizenz_abgelaufen", fp, info)
        if info.error == "License is not valid for this installation":
            return Befund("lizenz_andere_instanz", fp, info)
        return Befund("lizenz_ungueltig", fp)
    if not info.instance_id:
        return Befund("lizenz_ungebunden", fp, info)
    if fp in gesperrte_lizenzen or instanz in gesperrte_instanzen:
        return Befund("gesperrt", fp, info)
    try:
        bis = bezug_bis(info)
    except ValueError:
        # Unlesbares Vertragsdatum: lieber keine Daten als unbefristete.
        return Befund("vertrag_abgelaufen", fp, info)
    if bis is not None and heute > bis:
        return Befund("vertrag_abgelaufen", fp, info)
    return Befund(OK, fp, info)


# ── Datenbank ────────────────────────────────────────────────────────────


async def sperren_laden(db: AsyncSession) -> tuple[frozenset[str], frozenset[str]]:
    zeilen = (await db.execute(select(DatenbezugSperre.art, DatenbezugSperre.wert))).all()
    return (
        frozenset(w for a, w in zeilen if a == "lizenz"),
        frozenset(w for a, w in zeilen if a == "instanz"),
    )


async def abrufe_letzte_stunde(db: AsyncSession, fp: str, datensatz: str, jetzt: datetime) -> int:
    return (await db.execute(
        select(func.count()).select_from(DatenbezugAbruf).where(
            DatenbezugAbruf.lizenz_fp == fp,
            DatenbezugAbruf.datensatz == datensatz,
            DatenbezugAbruf.ergebnis == OK,
            DatenbezugAbruf.zeit > jetzt - timedelta(hours=1),
        )
    )).scalar_one()


def _ip(request: Request) -> str | None:
    from app.services.audit import client_ip

    return client_ip(request)


async def zulassen(db: AsyncSession, request: Request, datensatz: str, instanz: str, schluessel: str) -> Befund:
    """Prüfen, protokollieren, bei Ablehnung 403 bzw. 429 mit Grund werfen."""
    jetzt = datetime.now(timezone.utc)
    lizenzen, instanzen = await sperren_laden(db)
    befund = pruefen(schluessel, instanz, jetzt.date(), lizenzen, instanzen)
    if befund.ok and await abrufe_letzte_stunde(db, befund.fingerabdruck, datensatz, jetzt) >= GRENZE_JE_STUNDE:
        befund = Befund("zu_viele_abrufe", befund.fingerabdruck, befund.lizenz)
    info = befund.lizenz
    db.add(DatenbezugAbruf(
        id=uuid.uuid4(), zeit=jetzt, datensatz=datensatz, instanz=(instanz or None),
        lizenz_fp=befund.fingerabdruck, lizenz_id=(info.license_id or None) if info else None,
        kunde=(info.customer or None) if info else None, ip=_ip(request), ergebnis=befund.grund,
    ))
    await db.commit()
    if not befund.ok:
        status = 429 if befund.grund == "zu_viele_abrufe" else 403
        raise HTTPException(status_code=status, detail={"grund": befund.grund, "meldung": befund.meldung})
    return befund


async def alte_abrufe_loeschen(db: AsyncSession, max_age_days: int = AUFBEWAHRUNG_TAGE) -> int:
    from sqlalchemy import delete

    grenze = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    res = await db.execute(delete(DatenbezugAbruf).where(DatenbezugAbruf.zeit < grenze))
    return res.rowcount or 0  # committet run_all
