"""Was die Presse an einem Beitrag nachträglich richtet: Ort und einzelne Bilder.

Spec: ``docs/superpowers/specs/2026-12-26-presse-korrekturen-design.md``.

Ein Beitrag hat keinen eigenen Ort, sondern einen Zeitpunkt; ihn zu verschieben
heißt, einen anderen Zeitpunkt zu wählen. Zur Wahl steht die **echte Strecke bis
jetzt**, wie auf der Karte des Foto-Links (Entscheidung des Auftraggebers, Spec
2026-12-29): Fotos entstehen, bevor die öffentliche Strecke dort ankommt. Der
Presse-Link zeigt damit, wo der Konvoi ist. Auf die Seite kommt ein Beitrag deshalb
nicht früher (``beitrag_sichtbar``), aber genau dort, wo die Presse ihn hinlegt
(``ort_position``, ``gewaehlter_ort``); nur ein Halt selbst bleibt sein Parkplatz.
"""
import asyncio
import uuid
from dataclasses import dataclass, replace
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
from app.services.aktionsseite import STEHEN_RADIUS_M, Lage, Punkt
from app.services.aktionsseite_freigabe import FreigabeFehler
from app.services.positionsverlauf import abstand_m

AUDIT_ORT = "org.aktionsseite.beitrag_ort_geaendert"
AUDIT_BILD = "org.aktionsseite.beitrag_bild_geloescht"

# Dichter wählt kein Finger, und im Stau stünden sonst Hunderte aufeinander.
STELLEN_ABSTAND_M = 200.0
# Zwischen zwei Positionen (im Funkloch weit auseinander) und auf der vereinfachten
# Linie der Bilanz aufgefüllt: Wählbar ist die ganze gezeichnete Linie.
SCHRITT_M = 500.0
# So weit auseinander ist es eine andere Vorbeifahrt.
VORBEIFAHRT = timedelta(minutes=30)
# Weiter weg kam die Wahl nicht von der gezeigten Strecke.
WAHL_NAEHE_M = 2_000.0


@dataclass(frozen=True)
class Stelle:
    """Ein wählbarer Ort. ``von``/``bis``: So lange liegt alles an diesem Halt.
    ``genau``: Die Linie ist hier schon gezeichnet, die Seite zeigt ihn also genau hier.
    Ohne ``t`` stammt sie aus der Bilanz, die keine Zeiten kennt."""

    lat: float
    lon: float
    t: datetime | None = None
    von: datetime | None = None
    bis: datetime | None = None
    genau: bool = True


def _an_halt(s: Stelle, t: datetime) -> bool:
    return s.von is not None and s.von <= t and (s.bis is None or t < s.bis)


def stellen(lg: Lage, route: aktionsseite.Strecke | None = None) -> list[Stelle]:
    """Wo ein Beitrag liegen darf, der Zeit nach: alles, was der Konvoi gefahren ist,
    samt der Lücken zwischen zwei Positionen, wie die Karte sie zeichnet. Dort gilt die
    Zeit danach, sonst stünde der Beitrag vor dem Ende der Linie.
    Wann ihn die Seite dort zeigt, entscheidet sie selbst."""
    n = len(lg.punkte)
    halte = [h.halt for h in lg.haltungen if h.halt.anfang < n]
    im_halt = {i for h in halte for i in range(h.anfang, h.ende + 1)}
    raus: list[Stelle] = []
    for i, p in enumerate(lg.punkte):
        if i and not {i - 1, i} <= im_halt:
            raus += [
                s for s in _dazwischen(lg, lg.punkte[i - 1], p, route)
                if all(abstand_m(s.lat, s.lon, h.lat, h.lon) > STEHEN_RADIUS_M for h in halte)
            ]
        if i in im_halt:
            continue
        if raus and abstand_m(raus[-1].lat, raus[-1].lon, p.lat, p.lon) < STELLEN_ABSTAND_M:
            continue
        raus.append(Stelle(
            round(p.lat, 5), round(p.lon, 5), p.t, genau=aktionsseite.auf_der_linie(lg, p.t)
        ))
    for h in halte:
        von = lg.alle[h.anfang].t
        bis = lg.alle[h.ende].t if h.ende + 1 < len(lg.alle) else None
        raus.append(Stelle(round(h.lat, 5), round(h.lon, 5), von, von, bis, genau=False))
    return sorted(raus, key=lambda s: s.t)


def _dazwischen(lg: Lage, a: Punkt, b: Punkt, route: aktionsseite.Strecke | None) -> list[Stelle]:
    weit = abstand_m(a.lat, a.lon, b.lat, b.lon)
    if weit <= SCHRITT_M:
        return []
    linie = [[p.lon, p.lat] for p in (a, b)]
    holes = aktionsseite.loecher(linie, [0], route) if weit > aktionsseite.LOCH_AB_M else []
    genau = aktionsseite.auf_der_linie(lg, b.t)
    return [replace(s, t=b.t, genau=genau) for s in _aufgefuellt(_weg(linie, holes))[1:-1]]


@dataclass(frozen=True)
class Strecke:
    """Der Weg eines Konvois der Seite und was darauf wählbar ist."""

    convoy_id: uuid.UUID
    name: str
    color: str | None
    weg: list[list[float]]
    stellen: list[Stelle]
    aktuell: Stelle | None


def waehlen(wege: list[Strecke], lat: float, lon: float, bisher: datetime) -> tuple[Strecke, Stelle] | None:
    """Die Stelle zum Tipp. Wo mehrere fast gleich nah liegen, bleibt der Beitrag bei
    seinem Konvoi (dem ersten). Auf doppelt befahrener Strecke gilt die Fahrt, bei der
    ihn auch die Seite dort zeigt, sonst die zeitlich nächste am bisherigen Ort."""
    nah = [(abstand_m(s.lat, s.lon, lat, lon), w, s) for w in wege for s in w.stellen]
    kleinster = min((d for d, *_ in nah), default=None)
    if kleinster is None or not kleinster <= WAHL_NAEHE_M:
        return None
    beste = [e for e in nah if e[0] <= kleinster + STEHEN_RADIUS_M]
    beste = [e for e in beste if e[1] is wege[0]] or beste
    beste = [e for e in beste if e[2].genau] or beste
    _, weg, fahrt = min(beste, key=lambda e: (abs(e[2].t - bisher) if e[2].t else timedelta(), e[0]))
    # Die Zeit wählt nur die Vorbeifahrt, darin gilt die Stelle unter der Nadel.
    _, stelle = min(
        ((d, s) for d, w, s in beste if w is weg and (s.t is None or abs(s.t - fahrt.t) <= VORBEIFAHRT)),
        key=lambda e: e[0],
    )
    return weg, stelle


def _weg(trail: list[list[float]], holes: list[dict]) -> list[list[float]]:
    """Die Linie als ein Zug, Funklöcher über die geplante Route."""
    loch = {h["after"]: h["route"] for h in holes}
    raus = []
    for i, p in enumerate(trail):
        raus.append(p)
        raus += loch.get(i, [])[1:-1]
    return raus


def _aufgefuellt(weg: list[list[float]]) -> list[Stelle]:
    raus = [Stelle(lat, lon) for lon, lat in weg[:1]]
    for (lon0, lat0), (lon1, lat1) in zip(weg, weg[1:]):
        n = max(int(abstand_m(lat0, lon0, lat1, lon1) / SCHRITT_M), 0) + 1
        raus += [
            Stelle(round(lat0 + i / n * (lat1 - lat0), 5), round(lon0 + i / n * (lon1 - lon0), 5))
            for i in range(1, n + 1)
        ]
    return raus


async def strecken(
    db: AsyncSession, seite: PublicTracker, post: PublicTrackerPost, jetzt: datetime
) -> list[Strecke]:
    """Die Wege aller Konvois der Seite; der, bei dem der Beitrag steht, zuerst.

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

    # Bis jetzt nur, solange die Seite läuft: Der Presse-Link gilt danach noch Tage.
    ende = jetzt if aktionsseite.ist_aktiv(seite, jetzt) else aktionsseite.stichzeit(jetzt, seite.delay_minutes)
    an = await aktionsseite.ansicht(db, seite, tc, ende, jetzt)

    def rechnen() -> Strecke:
        lg, _ = an.lagen(ende, jetzt)
        if lg is None:
            return Strecke(*kopf, [], [], None)
        linie, nach = aktionsseite.linie_mit_loechern(lg.punkte)
        wahl = stellen(lg, an.r.strecke)
        if pos := aktionsseite.gewaehlter_ort(post, lg):
            aktuell = Stelle(pos["lat"], pos["lon"])
        else:
            aktuell = next((s for s in wahl if _an_halt(s, post.taken_at)), None)
        if aktuell is None and (wo := aktionsseite.stelle_zur_zeit(lg.punkte, post.taken_at)):
            aktuell = Stelle(*wo)
        return Strecke(*kopf, _weg(linie, aktionsseite.loecher(linie, nach, an.r.strecke)), wahl, aktuell)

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
    elif umgelegt or not _an_halt(wahl, post.taken_at):
        # Sonst liegt er schon an diesem Halt, und seine Uhrzeit stimmt genauer.
        post.taken_at = wahl.t
    if umgelegt:
        post.gezeigt_bei = None
        if aktionsseite.eintrag_des_beitrags(post, await aktionsseite.rueckkehrer(db, seite.id)) != weg.convoy_id:
            post.gezeigt_bei = weg.convoy_id
    if wahl.t is not None:
        post.ort_position = None if wahl.von else {
            "lat": wahl.lat, "lon": wahl.lon, "bei": str(post.gezeigt_bei) if post.gezeigt_bei else None,
        }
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
