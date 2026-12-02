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
    return sorted(eintraege, key=lambda e: e["zentral_id"])


async def live_inhalt(db: AsyncSession, datensatz: str) -> dict:
    if datensatz != "leitstellen":
        raise KeyError(datensatz)
    return {"datensatz": datensatz, "eintraege": await leitstellen_eintraege(db)}


async def aktueller(db: AsyncSession, datensatz: str) -> Datenstand | None:
    return (await db.execute(
        select(Datenstand).where(Datenstand.datensatz == datensatz).order_by(Datenstand.version.desc()).limit(1)
    )).scalar_one_or_none()


def inhalt_von(stand: Datenstand) -> dict:
    return json.loads(ds.entpacken(stand.inhalt))


async def entwurf(db: AsyncSession, datensatz: str) -> dict:
    """Was ein Veröffentlichen jetzt ändern würde."""
    stand = await aktueller(db, datensatz)
    alt = inhalt_von(stand)["eintraege"] if stand else []
    neu = (await live_inhalt(db, datensatz))["eintraege"]
    return ds.unterschiede(alt, neu)


async def veroeffentlichen(db: AsyncSession, datensatz: str, von: str | None) -> tuple[Datenstand, bool]:
    """Neuen Stand anlegen; bei unverändertem Inhalt den alten zurückgeben (zweites Feld False)."""
    inhalt = await live_inhalt(db, datensatz)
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
        aenderungen=ds.unterschiede(vorher, inhalt["eintraege"]),
    )
    db.add(stand)
    await db.commit()
    await db.refresh(stand)
    return stand, True
