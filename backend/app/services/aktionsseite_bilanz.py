"""Bilanz der Aktionsseite: was nach der Rückkehr öffentlich stehen bleibt.

Eine Aktionsseite lebt vom Positionsverlauf, und den löscht die Retention nach
45 Tagen. Die Bilanz ist die Fassung, die ein Org-Admin geprüft und freigegeben
hat: gespeichert an Seite, Konvoi und Beitrag, unabhängig vom Verlauf. Spec:
``docs/superpowers/specs/2026-12-26-bilanz-der-aktionsseite-design.md``.

Hinaus gehen nur Summen je Konvoi und gesamt — nichts je Fahrzeug, keine Halte,
keine Zeiten. Aus Lenk- und Pausenzeiten ließe sich auf einzelne Fahrer
schließen.

Der erste Teil ist rein, ohne Datenbank und ohne Uhr; ``vorschlag`` und
``freigeben`` darunter setzen ihn mit den Daten zusammen.
"""
import asyncio
import math
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from shapely.geometry import LineString, Point, box, shape
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.fahrtaufzeichnung import FahrtPunkt
from app.models.public_tracker import PublicTracker, PublicTrackerConvoy, PublicTrackerPost, VehiclePositionTrail
from app.services import aktionsseite, geofabrik, gruppen, gruppen_fahrten
from app.services import kartengebiet as kg
from app.services.aktionsseite import Kandidat, Punkt, strecke_km
from app.services.positionsverlauf import abstand_m

BERLIN = ZoneInfo("Europe/Berlin")
# Die Umrisse von Geofabrik ragen über die Grenze: Wer an ihr entlangfährt, wäre
# sonst im Nachbarland gewesen.
LAND_AB_M = 25_000
RUNDEN_KM = 10
# Rund 100 m — genug, um Länder zu zählen, und es spart den größten Teil der Punkte.
_LINIE_TOLERANZ_GRAD = 0.001


def kilometer(verlauf: list[Punkt], fahrt: list[Punkt]) -> int:
    """Gefahrene Kilometer aus der vollständigeren der beiden Quellen, gerundet.

    Der größere Wert, weil jede für sich erst unterwegs begonnen haben kann:
    der Verlauf mit der Aktionsseite, die Fahrtaufzeichnung mit ihrem Schalter."""
    km = max(strecke_km(verlauf), strecke_km(fahrt))
    return round(km / RUNDEN_KM) * RUNDEN_KM


def _teile(g) -> list[LineString]:
    if isinstance(g, LineString):
        return [] if g.is_empty else [g]
    return [t for x in getattr(g, "geoms", ()) for t in _teile(x)]


def _meter(linie: LineString) -> float:
    c = list(linie.coords)
    return math.fsum(abstand_m(a[1], a[0], b[1], b[0]) for a, b in zip(c, c[1:]))


def laender(punkte: list[Punkt], umrisse: list[kg.Land]) -> list[str]:
    """Durchfahrene Länder in der Reihenfolge der Durchfahrt."""
    if len({(p.lat, p.lon) for p in punkte}) < 2:
        return []
    linie = LineString([(p.lon, p.lat) for p in punkte]).simplify(_LINIE_TOLERANZ_GRAD)
    rahmen = box(*linie.bounds)
    gefunden = []
    for land in umrisse:
        # Der Index kennt die ganze Welt; erst das Rechteck, dann der Umriss.
        if not box(*shape(land.geometrie).bounds).intersects(rahmen):
            continue
        geom = kg.speicherform(land.geometrie)
        if geom is None:
            continue
        teile = _teile(linie.intersection(shape(geom)))
        if sum(_meter(t) for t in teile) >= LAND_AB_M:
            erster = min(linie.project(Point(t.coords[i])) for t in teile for i in (0, -1))
            gefunden.append((erster, land.name))
    return [name for _, name in sorted(gefunden)]


def tage(punkte: Iterable[Punkt]) -> int:
    """Kalendertage in deutscher Ortszeit, erster und letzter mitgezählt."""
    zeiten = [p.t for p in punkte]
    if not zeiten:
        return 0
    return (max(zeiten).astimezone(BERLIN).date() - min(zeiten).astimezone(BERLIN).date()).days + 1


def gesamt(konvois: list[dict]) -> dict:
    """Die Summen über alle Konvois.

    Kilometer mal Fahrzeugzahl, nicht die Summe der Aufzeichnungen: Es sendet
    nicht jeder Lkw. Die Seite schreibt deshalb „rund“ davor. Wer aus einer Gruppe
    zurückkam, steht in zwei Konvois; ``lkw`` und ``lkw_anteil`` zählen ihn einmal
    (``_anteile``). Fassungen von davor haben beides nicht."""
    return {
        "km": round(sum(k["km"] * k.get("lkw_anteil", k["fahrzeuge"]) for k in konvois)),
        "fahrzeuge": sum(k.get("lkw", k["fahrzeuge"]) for k in konvois),
        "konvois": len(konvois),
        "laender": list(dict.fromkeys(land for k in konvois for land in k["laender"])),
    }


# ── Datenbank ──────────────────────────────────────────────────────────────


class Gesperrt(ValueError):
    """Die Bilanz darf noch nicht hinaus."""


class UngueltigeEingabe(ValueError):
    pass


@dataclass(frozen=True)
class _Fahrt:
    """Die Fahrt eines Konvois, gesehen von einem seiner Fahrzeuge.

    ``strecke`` ist dessen Positionsverlauf, vorn und hinten ergänzt um die
    Fahrtaufzeichnung: Der Verlauf beginnt erst mit der Aktionsseite. Wo es ihn
    gibt, gilt er, denn aus ihm rechnete die Live-Seite die Halte — zwei
    verschiedene Parkplätze für denselben Halt grenzten ihn ein."""

    strecke: list[Punkt]
    km: int
    quelle: str
    # Alle Fahrzeuge, für die gemeinsamen Halte; ``wer`` ist das mit ``strecke``.
    kandidaten: list[Kandidat]
    wer: Kandidat | None
    verlauf_ab: datetime | None


# So viel der längsten Strecke muss das Spitzenfahrzeug haben, um den Konvoi zu
# vertreten. Sonst hat sein Gerät unterwegs aufgehört, und es gilt das längste.
SPITZE_ANTEIL = 0.8


def _waehlen(km: dict[uuid.UUID, float], spitzen: list[uuid.UUID]) -> uuid.UUID | None:
    """Wessen Strecke für den Konvoi steht: Spitzenfahrzeug vor längster Strecke.

    Nicht ``aktionsseite.vertreter``: Der nimmt das zuletzt sendende, und nach
    der Rückkehr ist das der, der sein Telefon als Letzter ausschaltet."""
    laengste = max(km.values(), default=0.0)
    if not laengste:
        return None
    for v in spitzen:
        if km.get(v, 0.0) >= SPITZE_ANTEIL * laengste:
            return v
    return max(km, key=lambda v: km[v])


async def _fahrt(
    db: AsyncSession, convoy_id: uuid.UUID, jetzt: datetime, *, wie: uuid.UUID | None = None
) -> _Fahrt:
    """``wie``: der Konvoi, dessen Beginn gilt, wenn es nicht der eigene ist."""
    # Dieselbe Grenze für beide Quellen: Hof und Probefahrt vor dem Aktivieren
    # gehen nie hinaus.
    ab = await aktionsseite.verlauf_ab(db, wie or convoy_id, jetzt, fenster=None)
    if (familie := await gruppen_fahrten.laden(db, convoy_id)) is not None:
        return await _fahrt_mit_rueckkehr(db, familie, convoy_id, ab, jetzt)
    plan = (await db.execute(
        select(
            ConvoyVehicle.vehicle_id, ConvoyVehicle.sonderfunktion, ConvoyVehicle.position,
            aktionsseite.UMGEZOGEN.label("umgezogen"),
        )
        .join(Convoy, Convoy.id == ConvoyVehicle.convoy_id)
        .where(ConvoyVehicle.convoy_id == convoy_id).order_by(ConvoyVehicle.position)
    )).all() if ab is not None else []
    dabei = [z.vehicle_id for z in plan]

    def zeilen(tabelle, fahrzeuge):
        return (
            select(tabelle.vehicle_id, tabelle.recorded_at, tabelle.lat, tabelle.lon)
            .where(tabelle.convoy_id == convoy_id, tabelle.vehicle_id.in_(fahrzeuge),
                   tabelle.recorded_at.between(ab, jetzt))
        )

    verlauf = (await db.execute(
        zeilen(VehiclePositionTrail, dabei).order_by(VehiclePositionTrail.recorded_at)
    )).all() if dabei else []
    # Zum Auswählen genügt ein Punkt je Minute; aufgezeichnet wird bis alle fünf Sekunden.
    minute = func.date_trunc("minute", FahrtPunkt.recorded_at)
    grob = (await db.execute(
        zeilen(FahrtPunkt, dabei).distinct(FahrtPunkt.vehicle_id, minute)
        .order_by(FahrtPunkt.vehicle_id, minute, FahrtPunkt.recorded_at)
    )).all() if dabei else []

    def gruppiert(rohe) -> dict[uuid.UUID, list[Punkt]]:
        je: dict[uuid.UUID, list[Punkt]] = {}
        for v, t, lat, lon in rohe:
            je.setdefault(v, []).append(Punkt(t, lat, lon))
        return je

    def auswaehlen():
        a, b = gruppiert(verlauf), gruppiert(grob)
        km = {v: max(strecke_km(a.get(v, [])), strecke_km(b.get(v, []))) for v in dabei}
        spitzen = [z.vehicle_id for z in plan if z.sonderfunktion == "spitzenführer"]
        return a, _waehlen(km, spitzen)

    je_fahrzeug, wer = await asyncio.to_thread(auswaehlen)
    fein = (await db.execute(
        zeilen(FahrtPunkt, [wer]).order_by(FahrtPunkt.recorded_at)
    )).all() if wer else []

    def bauen() -> _Fahrt:
        eigen = je_fahrzeug.get(wer, [])
        aufgezeichnet = gruppiert(fein).get(wer, [])
        davor = [p for p in aufgezeichnet if not eigen or p.t < eigen[0].t]
        danach = [p for p in aufgezeichnet if eigen and p.t > eigen[-1].t]
        strecke = davor + eigen + danach
        verlaengert = strecke_km(strecke) > strecke_km(eigen)
        kandidaten = [
            Kandidat(
                spitze=z.sonderfunktion == "spitzenführer", reihenfolge=z.position,
                punkte=strecke if z.vehicle_id == wer else je_fahrzeug.get(z.vehicle_id, []),
                umgezogen=z.umgezogen,
            )
            for z in plan
        ]
        return _Fahrt(
            strecke=strecke,
            km=kilometer(strecke, aufgezeichnet),
            quelle="keine" if not strecke
            else "fahrt" if verlaengert or strecke_km(aufgezeichnet) > strecke_km(strecke)
            else "verlauf",
            kandidaten=kandidaten,
            wer=next((k for k, z in zip(kandidaten, plan) if z.vehicle_id == wer), None),
            verlauf_ab=min((p[0].t for p in je_fahrzeug.values()), default=None),
        )

    return await asyncio.to_thread(bauen)


async def _fahrt_mit_rueckkehr(
    db: AsyncSession, familie: gruppen_fahrten.Familie, convoy_id: uuid.UUID,
    ab: datetime | None, jetzt: datetime,
) -> _Fahrt:
    """Wie ``_fahrt`` für eine Familie, in der Fahrzeuge zurückkamen: mit den Fahrzeugen,
    die dabei waren, und ohne im Stamm, was sie in der Gruppe fuhren."""
    ende = await _laeuft_bis(db, convoy_id, jetzt)
    rollen = familie.rollen(convoy_id, ende)
    kandidaten = await aktionsseite._kandidaten_mit_rueckkehr(db, familie, convoy_id, ende, ab, jetzt)
    if convoy_id != familie.stamm_id:
        # Die Gruppe endet mit dem Zusammenführen; die Halte kommen weiter vom ganzen Verlauf.
        kandidaten = [replace(k, punkte=[p for p in k.punkte if p.t <= ende]) for k in kandidaten]
    aufgezeichnet: dict[uuid.UUID, list[Punkt]] = {}
    if ab is not None:
        for v, t, lat, lon in await db.execute(gruppen_fahrten.spuren(
            FahrtPunkt, [convoy_id], [r.mitglied.id for r in rollen], ab, jetzt
        )):
            aufgezeichnet.setdefault(v, []).append(Punkt(t, lat, lon))

    def bauen() -> _Fahrt:
        spuren, km = {}, {}
        for r, k in zip(rollen, kandidaten):
            fahrt = aufgezeichnet.get(r.mitglied.id, [])
            if convoy_id == familie.stamm_id and r.mitglied.fahrten:
                # Davor fuhr es womöglich schon abseits, ehe jemand teilte.
                fahrt = [p for p in fahrt if p.t >= r.mitglied.fahrten[-1].bis]
            davor = [p for p in fahrt if not k.punkte or p.t < k.punkte[0].t]
            danach = [p for p in fahrt if k.punkte and p.t > k.punkte[-1].t]
            spuren[r.mitglied.id] = (davor + k.punkte + danach, fahrt)
            km[r.mitglied.id] = max(strecke_km(davor + k.punkte + danach), strecke_km(fahrt))
        # Wer im Stamm blieb, geht vor: Seine Strecke ist ganz.
        geblieben = {r.mitglied.id: km[r.mitglied.id] for r in rollen if not r.mitglied.fahrten}
        if convoy_id != familie.stamm_id or not any(geblieben.values()):
            geblieben = km
        wer = _waehlen(geblieben, [r.mitglied.id for r in rollen if r.spitze and r.mitglied.id in geblieben])
        strecke, fahrt = spuren.get(wer, ([], []))
        i = next((i for i, r in enumerate(rollen) if r.mitglied.id == wer), None)
        anfaenge = [k.punkte[0].t for k in kandidaten if k.punkte]
        if i is not None:
            verlaengert = strecke_km(strecke) > strecke_km(kandidaten[i].punkte)
            kandidaten[i] = replace(kandidaten[i], punkte=strecke, nur_fuellen=False)
        return _Fahrt(
            strecke=strecke, km=kilometer(strecke, fahrt),
            quelle="keine" if not strecke
            else "fahrt" if verlaengert or strecke_km(fahrt) > strecke_km(strecke)
            else "verlauf",
            kandidaten=kandidaten, wer=None if i is None else kandidaten[i],
            verlauf_ab=min(anfaenge, default=None),
        )

    return await asyncio.to_thread(bauen)


async def _laeuft_bis(db: AsyncSession, convoy_id: uuid.UUID, jetzt: datetime) -> datetime:
    return aktionsseite._eingefroren(
        jetzt, await db.scalar(select(Convoy.zusammengefuehrt_at).where(Convoy.id == convoy_id))
    )


async def _anteile(
    db: AsyncSession, tracker: PublicTracker, convoy_id: uuid.UUID, strecke: list[Punkt], jetzt: datetime
) -> dict:
    """``lkw``: wie viele erst hier zählen. ``lkw_anteil``: mit wie vielen Lkw die Kilometer
    zu nehmen sind — wer zurückkam, bringt nur noch mit, was er seitdem fuhr."""
    familie = await gruppen_fahrten.laden(db, convoy_id)
    if familie is None:
        n = await _fahrzeugzahl(db, convoy_id)
        return {"lkw": n, "lkw_anteil": float(n)}
    gezeigt = {c.convoy_id for c in tracker.convoys} - {convoy_id}
    gesamt_km = strecke_km(strecke)
    lkw, anteil = 0, 0.0
    for r in familie.rollen(convoy_id, await _laeuft_bis(db, convoy_id, jetzt)):
        ende = None if r.mitglied.konvoi == convoy_id else max(
            (f.bis for f in r.mitglied.fahrten if f.gruppe_id == convoy_id), default=None
        )
        davor = [
            f.bis for f in r.mitglied.fahrten
            if f.gruppe_id in gezeigt and (ende is None or f.bis < ende)
        ]
        lkw += not davor
        if not davor and ende is None:
            anteil += 1
        elif gesamt_km:
            # Nur, was es hier mitfuhr: seit der letzten Gruppe, bis es selbst zurückkam.
            anteil += strecke_km([
                p for p in strecke if (not davor or p.t >= max(davor)) and (ende is None or p.t < ende)
            ]) / gesamt_km
    return {"lkw": lkw, "lkw_anteil": round(anteil, 4)}


async def _herkunft(
    db: AsyncSession, convoy_id: uuid.UUID, r: aktionsseite.Rahmen, jetzt: datetime
) -> aktionsseite.Herkunft | None:
    """Wie auf der Live-Seite, aber mit den Verläufen aus ``_fahrt``: Mit anderen
    fänden Stamm und Gruppe für einen gemeinsamen Halt nicht denselben Beginn. Ohne
    ``auf_seite``: Die Fahrt ist vorbei, kein Halt ist mehr besetzt. Und wie in
    ``freigeben`` kein genauer Zielpunkt."""
    if r.herkunft is None:
        return None
    andere = [
        # Halte zählen, wo die Fahrzeuge wirklich waren.
        replace(k, punkte=k.echt or k.punkte) for i in await gruppen.familie(db, convoy_id) if i != convoy_id
        for k in (await _fahrt(db, i, jetzt, wie=convoy_id)).kandidaten
    ]
    return replace(
        r.herkunft, andere=andere, zweige=[replace(z, stern=None) for z in r.herkunft.zweige],
        ankunft=r.herkunft.ankunft and aktionsseite.vergroebern(*r.ziel),
    )


async def _fahrzeugzahl(db: AsyncSession, convoy_id: uuid.UUID) -> int:
    if (familie := await gruppen_fahrten.laden(db, convoy_id)) is not None:
        return len(familie.rollen(convoy_id, datetime.max.replace(tzinfo=timezone.utc)))
    return (await db.execute(
        select(func.count()).select_from(ConvoyVehicle).where(ConvoyVehicle.convoy_id == convoy_id)
    )).scalar_one()


async def sperre(db: AsyncSession, tracker: PublicTracker, jetzt: datetime) -> str | None:
    """Warum die Bilanz noch nicht hinausdarf; None, wenn nichts dagegen spricht.

    Geprüft werden Konvois ohne gespeicherte Fassung. Was freigegeben ist, darf
    auch dann geändert werden, wenn der Konvoi wieder eingesetzt ist."""
    if not tracker.convoys:
        return "Die Seite hat keinen Konvoi."
    offen = {c.convoy_id: c.display_name for c in tracker.convoys if c.bilanz is None}
    zustand = dict((await db.execute(
        select(Convoy.id, Convoy.status).where(Convoy.id.in_(offen))
    )).tuples().all())
    unterwegs = [name for i, name in offen.items() if zustand.get(i) != "completed"]
    if unterwegs:
        return f"Noch nicht abgeschlossen: {', '.join(unterwegs)}."
    letzter = max((t for t in [
        (await db.execute(
            select(func.max(tabelle.recorded_at)).where(tabelle.convoy_id.in_(offen))
        )).scalar_one()
        for tabelle in (VehiclePositionTrail, FahrtPunkt)
    ] if t is not None), default=None)
    if letzter is None or letzter <= aktionsseite.stichzeit(jetzt, tracker.delay_minutes):
        return None
    ab = (letzter + (jetzt - aktionsseite.stichzeit(jetzt, tracker.delay_minutes))).astimezone(BERLIN)
    # Aufgerundet: Zur genannten Minute muss es gehen.
    ab += timedelta(minutes=1)
    return f"Wegen der Verzögerung der Seite erst ab {ab:%d.%m.%Y, %H:%M} Uhr."


async def _beitraege(
    db: AsyncSession, tracker: PublicTracker, jetzt: datetime
) -> list[PublicTrackerPost]:
    """Freigegebene Beiträge zur Auswahl, neueste zuerst.

    Anders als auf der Live-Seite zählt hier kein Schutzbereich eines Halts: Der
    Konvoi steht dort nicht mehr. Sonst fehlte alles, was Fahrer nach der
    Rückkehr schicken. Der Ort bleibt trotzdem der vergröberte."""
    return list((await db.execute(
        select(PublicTrackerPost)
        .where(
            PublicTrackerPost.tracker_id == tracker.id,
            PublicTrackerPost.status == "freigegeben",
            PublicTrackerPost.taken_at <= aktionsseite.stichzeit(jetzt, tracker.delay_minutes),
            or_(PublicTrackerPost.not_before.is_(None), PublicTrackerPost.not_before <= jetzt),
            or_(PublicTrackerPost.photos.any(), PublicTrackerPost.link_url.is_not(None)),
        )
        .options(selectinload(PublicTrackerPost.photos))
        .order_by(PublicTrackerPost.taken_at.desc())
    )).scalars())


async def _umrisse(hinweise: list[str]) -> list[kg.Land]:
    try:
        features = await geofabrik.index_features()
    except ConnectionError:
        hinweise.append("Die Länder ließen sich gerade nicht ermitteln. Bitte von Hand eintragen.")
        return []
    return await asyncio.to_thread(kg.laender_im_index, features, geofabrik.path_from_pbf_url)


async def vorschlag(db: AsyncSession, tracker: PublicTracker, jetzt: datetime) -> dict:
    """Was die Verwaltung zeigt: je Konvoi die gespeicherte Fassung, sonst gerechnet."""
    hinweise: list[str] = []
    fahrten = {
        c.convoy_id: await _fahrt(db, c.convoy_id, jetzt)
        for c in tracker.convoys if c.bilanz is None
    }
    umrisse = await _umrisse(hinweise) if any(f.strecke for f in fahrten.values()) else []
    konvois = []
    for c in tracker.convoys:
        zeile = {"convoy_id": c.convoy_id, "name": c.display_name}
        if c.bilanz is not None:
            zeile |= {
                "km": c.bilanz["km"], "km_quelle": "gespeichert",
                "fahrzeuge": c.bilanz["fahrzeuge"], "laender": c.bilanz["laender"],
                "lkw": c.bilanz.get("lkw", c.bilanz["fahrzeuge"]),
                "lkw_anteil": c.bilanz.get("lkw_anteil", c.bilanz["fahrzeuge"]),
            }
        else:
            f = fahrten[c.convoy_id]
            zeile |= {
                "km": f.km, "km_quelle": f.quelle,
                "fahrzeuge": await _fahrzeugzahl(db, c.convoy_id),
                "laender": await asyncio.to_thread(laender, f.strecke, umrisse),
                **await _anteile(db, tracker, c.convoy_id, f.strecke, jetzt),
            }
        konvois.append(zeile)

    frei = tracker.bilanz_freigegeben_at is not None
    gespeichert = tracker.bilanz or {}
    je_konvoi: dict[uuid.UUID, int] = {}
    beitraege = []
    zurueck = await aktionsseite.rueckkehrer(db, tracker.id)
    for p in await _beitraege(db, tracker, jetzt):
        convoy_id = aktionsseite.eintrag_des_beitrags(p, zurueck)
        je_konvoi[convoy_id] = je_konvoi.get(convoy_id, 0) + 1
        beitraege.append({
            "id": p.public_id, "convoy_id": convoy_id, "at": p.taken_at, "text": p.text_public,
            "bild_id": p.photos[0].id if p.photos else None,
            # Vorschlag vor der ersten Freigabe: was die Live-Seite auch zeigte.
            "in_bilanz": p.in_bilanz if frei
            else je_konvoi[convoy_id] <= aktionsseite.BEITRAEGE_JE_KONVOI,
        })
    erster = min((f.verlauf_ab for f in fahrten.values() if f.verlauf_ab), default=None)
    return {
        "freigegeben_at": tracker.bilanz_freigegeben_at,
        "valid_until": tracker.valid_until,
        "daten_bis": erster and erster + timedelta(days=settings.retention_position_trail_days),
        "sperre": await sperre(db, tracker, jetzt),
        "hinweise": hinweise,
        "dank": gespeichert.get("dank"),
        "zahlen": gespeichert.get("zahlen", []),
        "tage": gespeichert["tage"] if gespeichert
        else tage(p for f in fahrten.values() for p in f.strecke),
        "konvois": konvois,
        "beitraege": beitraege,
    }


async def freigeben(
    db: AsyncSession, tracker: PublicTracker, *, dank: str | None, zahlen: list[dict], tage: int,
    konvois: dict[uuid.UUID, dict], beitraege: set[str], user_id: uuid.UUID, jetzt: datetime,
) -> None:
    """Die Bilanz festschreiben. Committet nicht.

    ``konvois`` trägt je Konvoi der Seite ``km`` und ``laender``. Strecke und
    Fahrzeugzahl kommen von hier, nie vom Client, und bleiben bei einer Änderung
    stehen: Der Verlauf dahinter kann dann schon gelöscht sein."""
    if konvois.keys() != {c.convoy_id for c in tracker.convoys}:
        raise UngueltigeEingabe("Die Konvois der Seite haben sich geändert. Bitte neu laden.")
    grund = await sperre(db, tracker, jetzt)
    if grund:
        raise Gesperrt(grund)
    waehlbar = await _beitraege(db, tracker, jetzt)
    if beitraege - {p.public_id for p in waehlbar}:
        raise UngueltigeEingabe("Ein Beitrag ist nicht mehr freigegeben. Bitte neu laden.")

    stich = aktionsseite.stichzeit(jetzt, tracker.delay_minutes)
    zurueck = await aktionsseite.rueckkehrer(db, tracker.id)
    for c in tracker.convoys:
        gewaehlt = [
            p for p in waehlbar
            if aktionsseite.eintrag_des_beitrags(p, zurueck) == c.convoy_id and p.public_id in beitraege
        ]
        if len(gewaehlt) > aktionsseite.BEITRAEGE_JE_KONVOI:
            raise UngueltigeEingabe(
                f"Höchstens {aktionsseite.BEITRAEGE_JE_KONVOI} Beiträge je Konvoi."
            )
        ohne_ort = [p for p in gewaehlt if not p.in_bilanz]
        fassung = dict(c.bilanz or {})
        if not fassung or ohne_ort:
            f = await _fahrt(db, c.convoy_id, jetzt)
            r = await aktionsseite.rahmen(db, tracker, c, stich, jetzt)
            herkunft = await _herkunft(db, c.convoy_id, r, jetzt)
            wie = {"jetzt": jetzt, "route": r.strecke, "schluessel": r.schluessel}
            # Einmal für alle Fotos: Die Seite ist hier gesperrt, und bei einer
            # langen Aufzeichnung kostet das eine Sekunde. Ohne ``stern``: Was hier
            # gespeichert wird, überlebt den Schalter „Ziel genau zeigen“.
            lg = await asyncio.to_thread(
                lambda: aktionsseite.lage(
                    f.kandidaten, stich, r.ziel, fuer=f.wer, start=r.start, herkunft=herkunft, **wie
                )
            ) if f.wer else None
            if not fassung:
                stand = await asyncio.to_thread(
                    lambda: aktionsseite.konvoi(f.kandidaten if lg else [], stich, r.ziel, lg=lg, **wie)
                )
                fassung = {
                    "fahrzeuge": await _fahrzeugzahl(db, c.convoy_id), "trail": stand["trail"],
                    "holes": stand["holes"], **await _anteile(db, tracker, c.convoy_id, f.strecke, jetzt),
                }
            for p in ohne_ort:
                if lg and (gewaehlt := aktionsseite.gewaehlter_ort(p, lg)):
                    p.bilanz_position = gewaehlt
                    continue
                p.bilanz_position = await asyncio.to_thread(
                    lambda t: aktionsseite.beitrag_position(f.kandidaten, t, stich, r.ziel, lg=lg, **wie),
                    p.taken_at,
                ) if lg else None
                if p.bilanz_position and aktionsseite.beitrag_am_ziel(lg, p.taken_at, r.ziel):
                    p.bilanz_position = {**p.bilanz_position, "am_ziel": True}
        c.bilanz = {**fassung, **konvois[c.convoy_id]}
    for p in waehlbar:
        p.in_bilanz = p.public_id in beitraege
        if not p.in_bilanz:
            p.bilanz_position = None
    tracker.bilanz = {"dank": dank, "zahlen": zahlen, "tage": tage}
    tracker.bilanz_freigegeben_at = tracker.bilanz_freigegeben_at or jetzt
    tracker.bilanz_von_id = user_id


async def zuruecknehmen(db: AsyncSession, tracker: PublicTracker) -> None:
    """Zurück zur Live-Ansicht. Committet nicht."""
    tracker.bilanz = tracker.bilanz_freigegeben_at = tracker.bilanz_von_id = None
    for c in tracker.convoys:
        c.bilanz = None
    await db.execute(
        update(PublicTrackerPost)
        .where(PublicTrackerPost.tracker_id == tracker.id)
        .values(in_bilanz=False, bilanz_position=None)
    )


def ort(tracker: PublicTracker, c: PublicTrackerConvoy | None, p: PublicTrackerPost) -> dict | None:
    """Wo ein Foto der Bilanz liegt. Genau am Ziel nur, solange der Schalter es sagt.

    Gespeichert ist der grobe Ort mit ``am_ziel``. 2026.12.32 speicherte den
    genauen Zielpunkt selbst; der wird hier wieder grob."""
    pos = p.bilanz_position
    if not pos or not pos["coarse"] or c is None:
        return pos
    genau = aktionsseite.ziel_genau(tracker, c)
    if pos.get("am_ziel"):
        return {**pos, "lat": genau[0], "lon": genau[1]} if genau else pos
    if genau is None and c.destination_lat is not None and c.destination_lon is not None and (
        (pos["lat"], pos["lon"]) == (round(c.destination_lat, 5), round(c.destination_lon, 5))
    ):
        lat, lon = aktionsseite.vergroebern(pos["lat"], pos["lon"])
        return {**pos, "lat": lat, "lon": lon}
    return pos


async def nutzlast(db: AsyncSession, tracker: PublicTracker, jetzt: datetime) -> dict:
    """Die öffentliche Antwort nach der Freigabe — nur aus der gespeicherten Fassung.

    Ein Konvoi, der erst danach auf die Seite kam, fehlt bis zur nächsten
    Freigabe; einer, der herausgenommen wurde, fällt aus den Summen."""
    dabei = [c for c in tracker.convoys if c.bilanz is not None]
    je_konvoi = {c.convoy_id: c for c in dabei}
    posts: dict[uuid.UUID, list[dict]] = {}
    zurueck = await aktionsseite.rueckkehrer(db, tracker.id)
    for p in (await db.execute(
        select(PublicTrackerPost)
        .where(
            PublicTrackerPost.tracker_id == tracker.id,
            PublicTrackerPost.in_bilanz.is_(True),
            # Zurückgezogen heißt weg, auch aus der Bilanz.
            PublicTrackerPost.status == "freigegeben",
        )
        .options(selectinload(PublicTrackerPost.photos), selectinload(PublicTrackerPost.video))
        .order_by(PublicTrackerPost.taken_at.desc())
    )).scalars():
        if p.photos or p.link_url:
            convoy_id = aktionsseite.eintrag_des_beitrags(p, zurueck)
            posts.setdefault(convoy_id, []).append(
                aktionsseite.beitrag_oeffentlich(p, ort(tracker, je_konvoi.get(convoy_id), p))
            )
    konvois = []
    for nr, c in enumerate(dabei, start=1):
        ziel = None
        if tracker.show_destination:
            ziel = aktionsseite.ziel_oeffentlich(
                tracker, c, await aktionsseite.ziel_der_seite(db, c)
            )
        konvois.append({
            "key": str(nr),
            "name": c.display_name,
            "destination": c.destination_label,
            "destination_point": ziel,
            "color": c.color,
            "status": "angekommen",
            "position": None,
            "trail": c.bilanz["trail"],
            "holes": c.bilanz["holes"],
            "gap": [],
            "ferry": None,
            "merged": False,
            "returning": False,
            "driven_km": float(c.bilanz["km"]),
            "total_km": None,
            "vehicles": c.bilanz["fahrzeuge"],
            "countries": c.bilanz["laender"],
            "posts": posts.get(c.convoy_id, []),
        })
    summen = gesamt([c.bilanz for c in dabei])
    return {
        "title": tracker.title,
        "subtitle": tracker.subtitle,
        "facts": tracker.facts,
        "theme": tracker.theme,
        "delay_minutes": max(tracker.delay_minutes, aktionsseite.MIN_VERZOEGERUNG_MIN),
        "as_of": tracker.bilanz_freigegeben_at,
        "generated_at": jetzt,
        "valid_until": tracker.valid_until,
        "convoys": konvois,
        "bilanz": {
            "released_at": tracker.bilanz_freigegeben_at,
            "thanks": tracker.bilanz["dank"],
            "km_together": summen["km"],
            "vehicles": summen["fahrzeuge"],
            "convoys": summen["konvois"],
            "countries": len(summen["laender"]),
            "days": tracker.bilanz["tage"],
            "figures": tracker.bilanz["zahlen"],
        },
    }
