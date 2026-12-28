"""Was die Presse an einem Beitrag nachträglich richtet: Ort und einzelne Bilder.

Spec: ``docs/superpowers/specs/2026-12-26-presse-korrekturen-design.md``.

Ein Beitrag hat keinen eigenen Ort, sondern einen Zeitpunkt; ihn zu verschieben
heißt, einen anderen Zeitpunkt zu wählen. Zur Wahl steht **nur, was die Seite
schon zeigt**: Den Presse-Link haben Leute außerhalb der Organisation, und eine
Karte mit mehr wäre eine Ortung des Konvois.
"""
import asyncio
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerConvoy,
    PublicTrackerPhoto,
    PublicTrackerPost,
    PublicTrackerPresseKarte,
)
from app.services import aktionsseite, aktionsseite_bilanz
from app.services.aktionsseite import STEHEN_RADIUS_M, Lage
from app.services.aktionsseite_freigabe import FreigabeFehler
from app.services.positionsverlauf import abstand_m

AUDIT_ORT = "org.aktionsseite.beitrag_ort_geaendert"
AUDIT_BILD = "org.aktionsseite.beitrag_bild_geloescht"

# Dichter wählt kein Finger, und im Stau stünden sonst Hunderte aufeinander.
STELLEN_ABSTAND_M = 200.0
# Die gespeicherte Linie der Bilanz ist vereinfacht; dazwischen aufgefüllt.
BILANZ_SCHRITT_M = 500.0
# Weiter weg kam die Wahl nicht von der gezeigten Strecke.
WAHL_NAEHE_M = 2_000.0


@dataclass(frozen=True)
class Stelle:
    """Ein wählbarer Ort. ``von``/``bis``: So lange liegt alles an diesem Halt.
    Ohne ``t`` stammt sie aus der Bilanz, die keine Zeiten kennt."""

    lat: float
    lon: float
    t: datetime | None = None
    von: datetime | None = None
    bis: datetime | None = None


def stellen(
    lg: Lage,
    sichtbar: Callable[[datetime], bool],
    position: Callable[[datetime], dict | None],
    ende: datetime,
) -> list[Stelle]:
    """Wo ein Beitrag bis ``ende`` liegen darf, der Zeit nach.

    ``sichtbar`` und ``position`` sind ``beitrag_sichtbar`` und
    ``beitrag_position`` dieses Konvois: Was hier steht, legt die Seite genauso."""
    raus: list[Stelle] = []
    for p in lg.punkte[: lg.linie_bis]:
        if p.t > ende or aktionsseite.halt_bei(lg, p.t) is not None:
            continue
        if raus and abstand_m(raus[-1].lat, raus[-1].lon, p.lat, p.lon) < STELLEN_ABSTAND_M:
            continue
        raus.append(Stelle(round(p.lat, 5), round(p.lon, 5), p.t))
    for h in lg.haltungen:
        t = lg.alle[h.halt.anfang].t
        # Überlappen sich zwei Schutzbereiche, gilt der erste.
        if aktionsseite.halt_bei(lg, t) is not h or t > ende or not sichtbar(t):
            continue
        pos = position(t)
        if pos is not None:
            raus.append(Stelle(pos["lat"], pos["lon"], t, h.von, h.bis))
    return sorted(raus, key=lambda s: s.t)


@dataclass(frozen=True)
class Strecke:
    """Der öffentliche Weg eines Konvois der Seite und was darauf wählbar ist."""

    convoy_id: uuid.UUID
    name: str
    color: str | None
    weg: list[list[float]]
    stellen: list[Stelle]
    aktuell: Stelle | None


def waehlen(wege: list[Strecke], lat: float, lon: float, bisher: datetime) -> tuple[Strecke, Stelle] | None:
    """Die Stelle zum Tipp. Wo mehrere fast gleich nah liegen, bleibt der Beitrag bei
    seinem Konvoi (dem ersten), und auf doppelt befahrener Strecke gilt die, die
    zeitlich am nächsten am bisherigen Ort liegt."""
    nah = [(abstand_m(s.lat, s.lon, lat, lon), w, s) for w in wege for s in w.stellen]
    kleinster = min((d for d, *_ in nah), default=None)
    if kleinster is None or not kleinster <= WAHL_NAEHE_M:
        return None
    beste = [e for e in nah if e[0] <= kleinster + STEHEN_RADIUS_M]
    beste = [e for e in beste if e[1] is wege[0]] or beste
    _, weg, stelle = min(beste, key=lambda e: (abs(e[2].t - bisher) if e[2].t else timedelta(), e[0]))
    return weg, stelle


def _weg(trail: list[list[float]], holes: list[dict]) -> list[list[float]]:
    """Die öffentliche Linie als ein Zug, Funklöcher über die geplante Route."""
    loch = {h["after"]: h["route"] for h in holes}
    raus = []
    for i, p in enumerate(trail):
        raus.append(p)
        raus += loch.get(i, [])[1:-1]
    return raus


def _aufgefuellt(weg: list[list[float]]) -> list[Stelle]:
    raus = [Stelle(lat, lon) for lon, lat in weg[:1]]
    for (lon0, lat0), (lon1, lat1) in zip(weg, weg[1:]):
        n = max(int(abstand_m(lat0, lon0, lat1, lon1) / BILANZ_SCHRITT_M), 0) + 1
        raus += [
            Stelle(round(lat0 + i / n * (lat1 - lat0), 5), round(lon0 + i / n * (lon1 - lon0), 5))
            for i in range(1, n + 1)
        ]
    return raus


async def strecken(
    db: AsyncSession, seite: PublicTracker, post: PublicTrackerPost, jetzt: datetime
) -> list[Strecke]:
    """Die öffentlichen Wege aller Konvois der Seite; der, bei dem der Beitrag steht, zuerst.

    Alle, weil der Zugang nicht sagt, wo ein Foto entstand: Ein Foto-Link gilt nach
    dem Teilen weiter, und so kommt ein Foto der Gruppe über den Link des Stamms."""
    eintrag = aktionsseite.eintrag_des_beitrags(post, await aktionsseite.rueckkehrer(db, seite.id))
    konvois = (await db.execute(
        select(PublicTrackerConvoy).where(PublicTrackerConvoy.tracker_id == seite.id)
        .order_by(PublicTrackerConvoy.convoy_id != eintrag, PublicTrackerConvoy.position)
    )).scalars().all()
    wege = [await _strecke_von(db, seite, post, tc, jetzt) for tc in konvois]
    return wege[:1] + [w for w in wege[1:] if w.stellen]


async def _strecke_von(
    db: AsyncSession, seite: PublicTracker, post: PublicTrackerPost, tc: PublicTrackerConvoy, jetzt: datetime
) -> Strecke:
    kopf = tc.convoy_id, tc.display_name, tc.color
    if _in_bilanz(seite, post):
        if tc.bilanz is None:
            return Strecke(*kopf, [], [], None)
        weg, pos = _weg(tc.bilanz["trail"], tc.bilanz["holes"]), aktionsseite_bilanz.ort(seite, tc, post)
        return Strecke(*kopf, weg, _aufgefuellt(weg), Stelle(pos["lat"], pos["lon"]) if pos else None)

    stich = aktionsseite.stichzeit(jetzt, seite.delay_minutes)
    an = await aktionsseite.ansicht(db, seite, tc, stich, jetzt)
    r, kandidaten = an.r, an.kandidaten
    zeiten = aktionsseite.zeiten_fuer_sichtbarkeit(post)

    def rechnen() -> Strecke:
        wie = an.wie(jetzt)
        lg_karte, lg = an.lagen(stich, jetzt)
        if lg_karte is None or lg is None:
            return Strecke(*kopf, [], [], None)

        def sichtbar(t: datetime) -> bool:
            return aktionsseite.beitrag_sichtbar(kandidaten, t, stich, r.ziel, lg=lg, **wie)

        def position(t: datetime) -> dict | None:
            return aktionsseite.beitrag_position(kandidaten, t, stich, r.ziel, lg=lg, **wie)

        stand = aktionsseite.konvoi(kandidaten, an.stich, r.ziel, lg=lg_karte, **wie)
        # Nur, was die Seite zeigen dürfte: Sonst verriete ein wartendes Foto,
        # wo der Konvoi gerade hält.
        pos = position(post.taken_at) if all(map(sichtbar, zeiten)) else None
        return Strecke(
            *kopf, _weg(stand["trail"], stand["holes"]),
            stellen(lg, sichtbar, position, an.stich) if stand["trail"] else [],
            Stelle(pos["lat"], pos["lon"]) if pos else None,
        )

    # Zwei Wochen Verlauf und viele Fahrzeuge: nicht in der Event-Loop.
    return await asyncio.to_thread(rechnen)


def _in_bilanz(seite: PublicTracker, post: PublicTrackerPost) -> bool:
    return seite.bilanz_freigegeben_at is not None and post.in_bilanz


async def _laden(
    db: AsyncSession, seite: PublicTracker, post_id: uuid.UUID, *, sperren: bool = False
) -> PublicTrackerPost:
    stmt = (
        select(PublicTrackerPost)
        .where(PublicTrackerPost.id == post_id, PublicTrackerPost.tracker_id == seite.id)
        .options(selectinload(PublicTrackerPost.photos), selectinload(PublicTrackerPost.video))
        .execution_options(populate_existing=True)
    )
    if sperren:
        stmt = stmt.with_for_update(of=PublicTrackerPost)
    post = (await db.execute(stmt)).scalar_one_or_none()
    if post is None:
        raise FreigabeFehler(404, "Beitrag nicht gefunden")
    return post


def _aenderbar(post: PublicTrackerPost) -> None:
    if post.status not in ("wartet", "freigegeben"):
        raise FreigabeFehler(409, "Der Beitrag ist nicht freigegeben")


async def strecken_zum_beitrag(
    db: AsyncSession, seite: PublicTracker, post_id: uuid.UUID, jetzt: datetime
) -> list[Strecke]:
    post = await _laden(db, seite, post_id)
    _aenderbar(post)
    return await strecken(db, seite, post, jetzt)


async def ort_setzen(
    db: AsyncSession, seite: PublicTracker, post_id: uuid.UUID, lat: float, lon: float, jetzt: datetime
) -> tuple[PublicTrackerPost, list[tuple[str, dict]]]:
    """Legt den Beitrag an die Stelle zum Tipp. Committet nicht."""
    post = await _laden(db, seite, post_id)
    _aenderbar(post)
    # Vor der Sperre gerechnet: Das kann eine Sekunde dauern.
    wege = await strecken(db, seite, post, jetzt)
    bilanz, bei = _in_bilanz(seite, post), post.gezeigt_bei
    post = await _laden(db, seite, post_id, sperren=True)
    _aenderbar(post)
    gewaehlt = waehlen(wege, lat, lon, post.taken_at)
    if gewaehlt is None or (bilanz, bei) != (_in_bilanz(seite, post), post.gezeigt_bei):
        raise FreigabeFehler(409, "Die Strecke hat sich geändert. Bitte die Karte neu öffnen.")
    weg, wahl = gewaehlt
    umgelegt = weg is not wege[0]
    if wahl.t is None:
        post.bilanz_position = {"lat": wahl.lat, "lon": wahl.lon, "coarse": False}
    elif umgelegt or not (wahl.von is not None and wahl.von <= post.taken_at and (
        wahl.bis is None or post.taken_at < wahl.bis
    )):
        # Sonst liegt er schon an diesem Halt, und seine Uhrzeit stimmt genauer.
        post.taken_at = wahl.t
    if umgelegt:
        post.gezeigt_bei = None
        if aktionsseite.eintrag_des_beitrags(post, await aktionsseite.rueckkehrer(db, seite.id)) != weg.convoy_id:
            post.gezeigt_bei = weg.convoy_id
    post.ort_quelle = "presse"
    return post, [(AUDIT_ORT, {"konvoi": weg.name} if umgelegt else {})]


async def bild_loeschen(
    db: AsyncSession, seite: PublicTracker, post_id: uuid.UUID, photo_id: uuid.UUID, jetzt: datetime
) -> tuple[PublicTrackerPost, list[tuple[str, dict]]]:
    """Ein Bild einer Serie, endgültig. Committet nicht."""
    post = await _laden(db, seite, post_id, sperren=True)
    if post.link_url or post.video:
        raise FreigabeFehler(409, "Dieses Bild gehört zum Link oder Video")
    foto = next((f for f in post.photos if f.id == photo_id), None)
    if foto is None:
        raise FreigabeFehler(404, "Bild nicht gefunden")
    anzahl, platz = len(post.photos), foto.position
    if anzahl == 1:
        raise FreigabeFehler(409, "Das letzte Bild bleibt. Bitte den ganzen Beitrag ablehnen oder zurückziehen.")
    dahinter = [f.id for f in post.photos if f.position > platz]
    await db.execute(delete(PublicTrackerPhoto).where(PublicTrackerPhoto.id == photo_id))
    # Aufrücken: Das nächste Bild eines Albums bekommt ``len(photos)``. Einzeln
    # und der Reihe nach, sonst stießen zwei kurz auf denselben Platz.
    for nr, f in enumerate(dahinter, start=platz):
        await db.execute(update(PublicTrackerPhoto).where(PublicTrackerPhoto.id == f).values(position=nr))
    # Private Karten zählen nur, wie viele Bilder jemand sah, nicht welche.
    # Gelöst räumt der Bot sie samt Bildern aus dem Chat, und ein wartender
    # Beitrag bekommt eine neue.
    await db.execute(
        update(PublicTrackerPresseKarte)
        .where(PublicTrackerPresseKarte.post_id == post_id)
        .values(post_id=None, rueckfrage_bis=None, faellig_ab=None)
    )
    post.updated_at = jetzt
    await db.flush()
    return await _laden(db, seite, post_id), [(AUDIT_BILD, {"bild": platz + 1, "von": anzahl})]
