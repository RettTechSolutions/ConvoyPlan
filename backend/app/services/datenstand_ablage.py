"""Datenstände auf dem Hosting-Server: Inhalt bauen, veröffentlichen, lesen.

Die Regeln (kanonisches JSON, Hash, Signatur, Prüfung) stehen in
`services/datenstand.py`; hier nur Datenbank.
"""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.datenstand import Datenstand
from app.models.leitstelle import Leitstelle
from app.services import datensaetze
from app.services import datenstand as ds


def _geojson(geom) -> dict | None:
    from app.services.leitstellen_abgleich_lauf import _geojson as umwandeln

    return umwandeln(geom)


async def leitstellen_eintraege(db: AsyncSession) -> list[dict]:
    """Die globalen Leitstellen, wie sie der Katalog ausliefert — sortiert, damit der Hash stabil ist."""
    zeilen = (await db.execute(
        select(Leitstelle).where(Leitstelle.status == "global", Leitstelle.org_id.is_(None))
    )).scalars().all()
    eintraege = [
        {
            "zentral_id": str(ls.id),
            "aktualisiert_at": ls.aktualisiert_at.isoformat(),
            "name": ls.name,
            "district_codes": ls.district_codes,
            "geometry": _geojson(ls.geometry),
            "anrufgruppe": ls.anrufgruppe,
            "zusatz_kanaele": [{"name": k.get("name"), "kanal": k.get("kanal")} for k in (ls.zusatz_kanaele or [])],
        }
        for ls in zeilen
    ]
    return eintraege


def _datensatz(name: str) -> datensaetze.Datensatz:
    d = datensaetze.holen(name)
    if d is None:
        raise KeyError(name)
    return d


async def aktueller(db: AsyncSession, datensatz: str) -> Datenstand | None:
    return (await db.execute(
        select(Datenstand).where(Datenstand.datensatz == datensatz).order_by(Datenstand.version.desc()).limit(1)
    )).scalar_one_or_none()


def inhalt_von(stand: Datenstand) -> dict:
    return json.loads(ds.entpacken(stand.inhalt))


async def entwurf(db: AsyncSession, datensatz: str) -> dict:
    """Was ein Veröffentlichen jetzt ändern würde."""
    d = _datensatz(datensatz)
    stand = await aktueller(db, datensatz)
    alt = inhalt_von(stand)["eintraege"] if stand else []
    neu = (await datensaetze.inhalt(db, d))["eintraege"]
    return ds.unterschiede(alt, neu, d.schluessel, d.anzeigename)


async def veroeffentlichen(db: AsyncSession, datensatz: str, von: str | None) -> tuple[Datenstand, bool]:
    """Neuen Stand anlegen; bei unverändertem Inhalt den alten zurückgeben (zweites Feld False)."""
    d = _datensatz(datensatz)
    inhalt = await datensaetze.inhalt(db, d)
    roh = ds.kanonisch(inhalt)
    hash_ = ds.sha256(roh)
    alt = await aktueller(db, datensatz)
    if alt is not None and alt.sha256 == hash_:
        return alt, False
    vorher = inhalt_von(alt)["eintraege"] if alt else []
    stand = Datenstand(
        datensatz=datensatz,
        version=(alt.version + 1) if alt else 1,
        erstellt_von=von,
        inhalt=ds.packen(roh),
        sha256=hash_,
        anzahl=len(inhalt["eintraege"]),
        aenderungen=ds.unterschiede(vorher, inhalt["eintraege"], d.schluessel, d.anzeigename),
    )
    db.add(stand)
    await db.commit()
    await db.refresh(stand)
    return stand, True
