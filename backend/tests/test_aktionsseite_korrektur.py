"""Presse: Ort ändern und einzelne Bilder löschen.

Zusagen: Die Karte dazu zeigt die Strecke bis jetzt. Verschieben holt
nichts früher auf die Seite. Nach dem Löschen eines Bildes gilt in Telegram
nichts mehr als gesehen.
Spec: docs/superpowers/specs/2026-12-26-presse-korrekturen-design.md.
"""
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerConvoy,
    PublicTrackerPhoto,
    PublicTrackerPhotoData,
    PublicTrackerPost,
    PublicTrackerPresseLink,
    PublicTrackerVideo,
)
from app.services import aktionsseite_freigabe as freigabe
from app.services import aktionsseite_korrektur as ko
from app.services import aktionsseite_presse as presse
from app.services import aktionsseite_presse_karte as pk
from app.services import aktionsseite_telegram as tg
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    fahrt,
    h,
    reset_db_engine,
    seite_anlegen,
    verlauf,
)
from tests.test_aktionsseite_foto_link_schutz import (  # noqa: F401 — Fixtures und Helfer
    JE_MIN,
    LAT,
    LON0,
    _konvoi,
    _min,
    _posts,
    am_halt,
    in_fahrt,
)
from tests.test_aktionsseite_presse_karte import (  # noqa: F401 — Fixtures und Helfer
    ANNA,
    _abgleich,
    _beitrag as _kartenbeitrag,
    _geraet,
    _karten,
    an,
)
from tests.test_aktionsseite_presse_karte_knoepfe import _karte, _tippen
from tests.test_aktionsseite_telegram import seite, telegram  # noqa: F401 — Fixtures

T0 = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)


async def _beitrag(aktion, sid, taken_at, *, eingang=None, bilder=1, quelle="telegram", **mehr) -> uuid.UUID:
    async with AsyncSessionLocal() as db:
        p = PublicTrackerPost(
            public_id=secrets.token_urlsafe(16), tracker_id=sid, convoy_id=aktion.convoy_id, quelle=quelle,
            **{"taken_at": taken_at, "created_at": eingang or taken_at, "status": "freigegeben", **mehr},
        )
        db.add(p)
        await db.flush()
        for i in range(bilder):
            f = PublicTrackerPhoto(post_id=p.id, public_id=f"b{i}-{secrets.token_urlsafe(8)}", position=i, width=4, height=3)
            db.add(f)
            await db.flush()
            db.add(PublicTrackerPhotoData(photo_id=f.id, gross=b"RIFFg", klein=b"RIFFk"))
        await db.commit()
        return p.id


async def _bilder(post_id) -> list[tuple[uuid.UUID, int, str]]:
    async with AsyncSessionLocal() as db:
        return [tuple(z) for z in await db.execute(
            select(PublicTrackerPhoto.id, PublicTrackerPhoto.position, PublicTrackerPhoto.public_id)
            .where(PublicTrackerPhoto.post_id == post_id).order_by(PublicTrackerPhoto.position)
        )]


async def _link(sid) -> str:
    token = secrets.token_urlsafe(32)
    async with AsyncSessionLocal() as db:
        db.add(PublicTrackerPresseLink(
            tracker_id=sid, name="Pressestelle", token_hash=presse.token_hash(token),
            expires_at=datetime.now(timezone.utc) + timedelta(days=30),
        ))
        await db.commit()
    return token


async def _setzen(sid, post_id, lat, lon, jetzt):
    async with AsyncSessionLocal() as db:
        s = await db.get(PublicTracker, sid)
        ergebnis = await ko.ort_setzen(db, s, post_id, lat, lon, jetzt)
        await db.commit()
        return ergebnis


async def _strecke(sid, post_id, jetzt) -> ko.Strecke:
    async with AsyncSessionLocal() as db:
        return (await ko.strecken_zum_beitrag(db, await db.get(PublicTracker, sid), post_id, jetzt))[0]


# ── Wahl ───────────────────────────────────────────────────────────────────


def _wege(*stellen) -> list[ko.Strecke]:
    return [ko.Strecke(uuid.uuid4(), "", None, [], s, None) for s in stellen]


def test_hin_und_zurueck_gewinnt_die_zeitlich_naechste():
    hin, zurueck = ko.Stelle(48.5, 12.1, T0), ko.Stelle(48.5005, 12.1, T0 + timedelta(hours=9))
    auswahl = [hin, ko.Stelle(48.5, 12.4, T0 + timedelta(hours=1)), zurueck]
    # Der Tipp trifft „hin“ genau; der Beitrag ist aber von der Rückfahrt.
    eigene = _wege(auswahl)
    assert ko.waehlen(eigene, 48.5, 12.1, T0 + timedelta(hours=8))[1] is zurueck
    assert ko.waehlen(eigene, 48.5, 12.1, T0 + timedelta(hours=2))[1] is hin


def test_die_fahrt_ohne_halt_in_der_naehe_geht_vor():
    """Sonst läge der Beitrag auf der Seite bis zu 30 km neben der Nadel."""
    hin = ko.Stelle(48.5, 12.1, T0)
    zurueck = ko.Stelle(48.5, 12.1, T0 + timedelta(hours=9), genau=False)
    jetzt = T0 + timedelta(hours=9)
    assert ko.waehlen(_wege([hin, zurueck]), 48.5, 12.1, jetzt)[1] is hin
    assert ko.waehlen(_wege([zurueck]), 48.5, 12.1, jetzt)[1] is zurueck


def test_auf_derselben_fahrt_gilt_die_stelle_unter_der_nadel():
    links, rechts = ko.Stelle(48.5, 12.1, T0), ko.Stelle(48.5, 12.103, T0 + timedelta(minutes=1))
    assert ko.waehlen(_wege([links, rechts]), 48.5, 12.103, T0)[1] is rechts


def test_auf_gemeinsamer_strecke_bleibt_der_konvoi():
    hier, dort = ko.Stelle(48.5, 12.1, T0), ko.Stelle(48.5005, 12.1, T0 + timedelta(hours=9))
    weiter = ko.Stelle(48.5, 12.4, T0)
    wege = _wege([hier], [dort, weiter])
    # Die andere liegt zeitlich und räumlich näher, der Beitrag bleibt trotzdem.
    assert ko.waehlen(wege, 48.5005, 12.1, T0 + timedelta(hours=9)) == (wege[0], hier)
    assert ko.waehlen(wege, 48.5, 12.4, T0) == (wege[1], weiter)


@pytest.mark.parametrize("lat, lon", [(50.0, 12.1), (float("nan"), 12.1)])
def test_abseits_der_strecke_keine_wahl(lat, lon):
    assert ko.waehlen(_wege([ko.Stelle(48.5, 12.1, T0)]), lat, lon, T0) is None
    assert ko.waehlen(_wege([]), 48.5, 12.1, T0) is None


# ── Ort ────────────────────────────────────────────────────────────────────


async def test_beitrag_liegt_danach_wo_getippt_wurde(aktion, in_fahrt):
    _, sid, jetzt = in_fahrt
    post_id = await _beitrag(aktion, sid, jetzt - _min(300))
    ziel = LON0 + 200 * JE_MIN
    await _setzen(sid, post_id, LAT + 0.002, ziel + 0.001, jetzt)
    [post] = await _posts(sid, jetzt)
    assert (post["position"]["lat"], post["position"]["lon"]) == (LAT, pytest.approx(ziel))
    async with AsyncSessionLocal() as db:
        p = await db.get(PublicTrackerPost, post_id)
        assert p.ort_quelle == "presse" and post["at"] == p.taken_at


async def test_die_karte_zeigt_die_strecke_bis_jetzt(aktion, in_fahrt):
    """Weiter als die Seite: Fotos entstehen, bevor die öffentliche Strecke dort ankommt."""
    _, sid, jetzt = in_fahrt
    post_id = await _beitrag(aktion, sid, jetzt - _min(300))
    s = await _strecke(sid, post_id, jetzt)
    # Der letzte Punkt vor ``jetzt``; was danach kommt, kennt auch die Presse nicht.
    vorne = LON0 + 359 * JE_MIN
    assert (await _konvoi(sid, jetzt))["position"]["lon"] < vorne - 100 * JE_MIN
    assert max(p[0] for p in s.weg) == pytest.approx(vorne, abs=2 * JE_MIN)
    assert max(x.lon for x in s.stellen) == pytest.approx(vorne, abs=2 * JE_MIN)
    assert s.aktuell.lon == (await _posts(sid, jetzt))[0]["position"]["lon"]

    # Dorthin gelegt, erscheint er erst, wenn die Seite dort ist.
    await _setzen(sid, post_id, LAT, vorne, jetzt)
    assert await _posts(sid, jetzt) == [] and await _posts(sid, jetzt + _min(110)) == []
    [post] = await _posts(sid, jetzt + _min(125))
    assert post["position"]["lon"] == pytest.approx(vorne, abs=2 * JE_MIN)
    with pytest.raises(ko.FreigabeFehler) as e:
        await _setzen(sid, post_id, LAT, vorne + 0.5, jetzt)
    assert e.value.status == 409


async def test_laeuft_die_seite_nicht_mehr_endet_die_karte_mit_ihr(aktion, in_fahrt):
    """Der Presse-Link gilt nach der Aktion noch Tage, der Konvoi fährt womöglich weiter."""
    _, sid, jetzt = in_fahrt
    post_id = await _beitrag(aktion, sid, jetzt - _min(300))
    spitze = (await _konvoi(sid, jetzt))["position"]["lon"]
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTracker).where(PublicTracker.id == sid).values(enabled=False))
        await db.commit()
    s = await _strecke(sid, post_id, jetzt)
    assert s.stellen and max([x.lon for x in s.stellen] + [p[0] for p in s.weg]) <= spitze + 1e-4


async def test_der_jetzige_halt_ist_waehlbar_auf_der_seite_aber_nicht_zu_sehen(aktion, am_halt):
    sid, jetzt, abfahrt = am_halt
    halt_lon = LON0 + 599 * JE_MIN
    post_id = await _beitrag(aktion, sid, jetzt - _min(600))
    [halt] = [x for x in (await _strecke(sid, post_id, jetzt)).stellen if x.von is not None]
    assert (halt.lon, halt.bis) == (pytest.approx(halt_lon, abs=0.001), None)
    await _setzen(sid, post_id, halt.lat, halt.lon, jetzt)
    assert (await _strecke(sid, post_id, jetzt)).aktuell == halt
    assert await _posts(sid, jetzt) == [] and await _posts(sid, abfahrt + _min(125)) == []
    [post] = await _posts(sid, abfahrt + _min(165))
    assert abs(post["position"]["lon"] - halt_lon) > 0.001


@pytest.mark.parametrize("quelle", ["telegram", "whatsapp", "foto_link"])
async def test_verschieben_holt_nichts_frueher_auf_die_seite(aktion, am_halt, quelle):
    sid, jetzt, abfahrt = am_halt
    post_id = await _beitrag(aktion, sid, jetzt - _min(150), quelle=quelle)
    assert await _posts(sid, jetzt) == []
    await _setzen(sid, post_id, LAT, LON0 + 100 * JE_MIN, jetzt)
    assert await _posts(sid, jetzt) == []
    [post] = await _posts(sid, abfahrt + _min(165))
    assert post["position"]["lon"] == pytest.approx(LON0 + 100 * JE_MIN)


async def test_verlassener_halt_ist_waehlbar_und_bleibt_versetzt(aktion, am_halt):
    sid, _, abfahrt = am_halt
    spaeter = abfahrt + _min(230)
    halt_lon = LON0 + 599 * JE_MIN
    post_id = await _beitrag(aktion, sid, abfahrt - _min(500))
    halte = [x for x in (await _strecke(sid, post_id, spaeter)).stellen if x.von is not None]
    [platz] = halte
    # Die Karte zeigt den Halt selbst, die Seite dessen Parkplatz.
    assert platz.lon == pytest.approx(halt_lon, abs=0.001)
    post, _ = await _setzen(sid, post_id, platz.lat, platz.lon, spaeter)
    [oeffentlich] = [p for p in await _posts(sid, spaeter)]
    assert abs(oeffentlich["position"]["lon"] - halt_lon) > 0.001
    # Noch einmal derselbe Halt: Die Uhrzeit bleibt.
    vorher = post.taken_at
    post, _ = await _setzen(sid, post_id, platz.lat, platz.lon, spaeter)
    assert post.taken_at == vorher


@pytest.mark.parametrize("minute", [585, 605])
async def test_neben_einem_verlassenen_halt_liegt_er_genau_unter_der_nadel(aktion, am_halt, minute):
    """Gemeldet: Rund um einen Halt sprang die Nadel weit weg, die Linie lief aber durch."""
    sid, _, abfahrt = am_halt
    spaeter = abfahrt + _min(230)
    lon = LON0 + minute * JE_MIN
    post_id = await _beitrag(aktion, sid, abfahrt - _min(500))
    await _setzen(sid, post_id, LAT, lon, spaeter)
    [post] = await _posts(sid, spaeter)
    assert (post["position"]["lon"], post["coarse"]) == (pytest.approx(lon, abs=0.004), False)
    assert (await _strecke(sid, post_id, spaeter)).aktuell.lon == post["position"]["lon"]


@pytest.mark.parametrize("minute", range(0, 190, 15))
async def test_am_jetzigen_halt_steht_nichts_genauer_als_die_linie(aktion, am_halt, minute):
    sid, jetzt, abfahrt = am_halt
    post_id = await _beitrag(aktion, sid, jetzt - _min(600))
    await _setzen(sid, post_id, LAT, LON0 + 594 * JE_MIN, jetzt)
    wann = jetzt + _min(minute)
    konvoi = await _konvoi(sid, wann)
    for post in konvoi["posts"]:
        assert post["coarse"] or post["position"]["lon"] <= max(p[0] for p in konvoi["trail"]) + 1e-4


async def test_im_funkloch_ist_die_ganze_linie_waehlbar(aktion, client):
    """Gemeldet: Auf der ergänzten Linie rastete die Nadel erst an deren Ende ein."""
    sid = uuid.UUID((await seite_anlegen(client, aktion))["id"])
    jetzt = datetime.now(timezone.utc)
    await verlauf(aktion, [
        p for i, p in enumerate(fahrt(aktion.spitze, jetzt + _min(60), 420, LAT, LON0)) if not 100 < i < 160
    ])
    post_id = await _beitrag(aktion, sid, jetzt - _min(340))
    mitte = LON0 + 130 * JE_MIN
    await _setzen(sid, post_id, LAT, mitte, jetzt)
    [post] = await _posts(sid, jetzt)
    assert post["position"]["lon"] == pytest.approx(mitte, abs=0.005) and not post["coarse"]
    # Nicht vor dem Ende der Linie: erst, wenn sie über das Loch hinaus ist.
    assert post["at"] == pytest.approx(jetzt + _min(60 - 420 + 160), abs=_min(2))


async def test_die_stelle_faellt_mit_dem_konvoi_auf_dessen_weg_sie_liegt(aktion, in_fahrt):
    _, sid, jetzt = in_fahrt
    post_id = await _beitrag(aktion, sid, jetzt - _min(300))
    vorher = (await _posts(sid, jetzt))[0]["position"]
    async with AsyncSessionLocal() as db:
        p = await db.get(PublicTrackerPost, post_id)
        p.ort_position = {"lat": 40.0, "lon": 20.0, "bei": str(uuid.uuid4())}
        await db.commit()
    assert (await _posts(sid, jetzt))[0]["position"] == vorher


async def test_in_der_bilanz_zaehlt_die_gespeicherte_linie(aktion, in_fahrt):
    _, sid, jetzt = in_fahrt
    aufnahme = jetzt - _min(300)
    post_id = await _beitrag(
        aktion, sid, aufnahme, in_bilanz=True, bilanz_position={"lat": 48.0, "lon": 12.0, "coarse": False}
    )
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTracker).where(PublicTracker.id == sid).values(
            bilanz_freigegeben_at=jetzt, bilanz={"dank": None, "zahlen": [], "tage": 1}))
        await db.execute(update(PublicTrackerConvoy).where(PublicTrackerConvoy.tracker_id == sid).values(
            bilanz={"trail": [[12.0, 48.0], [13.0, 48.0]], "holes": [], "km": 10, "fahrzeuge": 2, "laender": []}))
        await db.commit()
    s = await _strecke(sid, post_id, jetzt)
    assert (s.aktuell.lat, s.aktuell.lon) == (48.0, 12.0)
    await _setzen(sid, post_id, 48.001, 12.5, jetzt)
    [post] = await _posts(sid, jetzt)
    assert post["position"]["lon"] == pytest.approx(12.5, abs=0.01) and post["at"] == aufnahme


async def test_abgelehntes_laesst_sich_nicht_verschieben(aktion, in_fahrt):
    _, sid, jetzt = in_fahrt
    post_id = await _beitrag(aktion, sid, jetzt - _min(300), status="abgelehnt")
    with pytest.raises(ko.FreigabeFehler) as e:
        await _strecke(sid, post_id, jetzt)
    assert e.value.status == 409


def test_regelzeit_nennt_den_eingang_nach_dem_verschieben():
    post = PublicTrackerPost(quelle="telegram", taken_at=T0, created_at=T0 + _min(200), ort_quelle="presse")
    assert tg.regelzeit(post, 60) == T0 + _min(260)


# ── Bilder ─────────────────────────────────────────────────────────────────


async def test_ein_bild_geht_die_uebrigen_ruecken_auf(client, aktion, in_fahrt):
    _, sid, jetzt = in_fahrt
    post_id = await _beitrag(aktion, sid, jetzt - _min(300), bilder=4)
    vorher = await _bilder(post_id)
    token = await _link(sid)
    r = await client.delete(f"/api/presse/{token}/beitraege/{post_id}/bilder/{vorher[1][0]}")
    assert r.status_code == 200, r.text
    assert [f["position"] for f in r.json()["photos"]] == [0, 1, 2]
    assert [f[2] for f in await _bilder(post_id)] == [vorher[i][2] for i in (0, 2, 3)]
    [post] = await _posts(sid, jetzt)
    assert [f["id"] for f in post["photos"]] == [vorher[i][2] for i in (0, 2, 3)]
    assert (await client.get(f"/api/presse/{token}/bilder/{vorher[1][0]}/gross.webp")).status_code == 404


async def test_das_letzte_bild_und_standbilder_bleiben(client, aktion, in_fahrt):
    _, sid, jetzt = in_fahrt
    token = await _link(sid)
    eins = await _beitrag(aktion, sid, jetzt - _min(300))
    link = await _beitrag(
        aktion, sid, jetzt - _min(301), bilder=2, link_url="https://youtu.be/x", link_dienst="youtube"
    )
    film = await _beitrag(aktion, sid, jetzt - _min(302), bilder=2)
    async with AsyncSessionLocal() as db:
        db.add(PublicTrackerVideo(
            post_id=film, public_id=secrets.token_urlsafe(16), width=4, height=3, seconds=1, sound=False, bytes=1
        ))
        await db.commit()
    for post_id in (eins, link, film):
        [foto, *_] = await _bilder(post_id)
        assert (await client.delete(f"/api/presse/{token}/beitraege/{post_id}/bilder/{foto[0]}")).status_code == 409


async def test_nach_dem_loeschen_gilt_in_telegram_nichts_als_gesehen(aktion, an, telegram):
    post_id = await _kartenbeitrag(an, aktion, geraet=await _geraet(an, aktion.convoy_id, True), bilder=3)
    await _abgleich(aktion)
    [alt] = await _karten(aktion)
    async with AsyncSessionLocal() as db:
        await pk.album_merken(db, alt.id, [7001, 7002])
    foto = (await _bilder(post_id))[1][0]
    async with AsyncSessionLocal() as db:
        await ko.bild_loeschen(db, await db.get(PublicTracker, an), post_id, foto, datetime.now(timezone.utc))
        await db.commit()
    telegram.aufrufe.clear()
    await _abgleich(aktion, datetime.now(timezone.utc))
    await _abgleich(aktion, datetime.now(timezone.utc))
    [neu] = await _karten(aktion)
    assert neu.id != alt.id and neu.post_id == post_id and neu.weitere_ids == []
    # Die gezeigten Bilder sind aus dem Chat.
    geloescht = {d.get("message_id") for m, d in telegram.aufrufe if m == "deleteMessage"}
    assert {7001, 7002} <= geloescht
    assert any(m == "sendPhoto" and d["chat_id"] == ANNA for m, d in telegram.aufrufe)


async def test_loeschen_waehrend_jemand_in_telegram_freigibt(aktion, an, telegram, monkeypatch):
    """Zwei Bilder, gesehen ist das erste — und genau das löscht jemand, während
    der Druck auf die Sperre wartet. Das zweite ginge sonst ungesehen hinaus."""
    post_id = await _kartenbeitrag(an, aktion, geraet=await _geraet(an, aktion.convoy_id, True), bilder=2)
    karte = await _karte(aktion, telegram)
    echt, [erstes, _] = freigabe.gesperrt_laden, await _bilder(post_id)

    async def dazwischen(db, pid):
        monkeypatch.setattr(freigabe, "gesperrt_laden", echt)
        async with AsyncSessionLocal() as andere:
            seite_ = await andere.get(PublicTracker, an)
            await ko.bild_loeschen(andere, seite_, post_id, erstes[0], datetime.now(timezone.utc))
            await andere.commit()
        return await echt(db, pid)

    monkeypatch.setattr(freigabe, "gesperrt_laden", dazwischen)
    await _tippen(karte, "frei")
    async with AsyncSessionLocal() as db:
        assert (await db.get(PublicTrackerPost, post_id)).status == "wartet"


# ── Rechte und Protokoll ───────────────────────────────────────────────────


async def test_nur_ueber_die_eigene_seite(client, aktion, in_fahrt):
    _, sid, jetzt = in_fahrt
    post_id = await _beitrag(aktion, sid, jetzt - _min(300), bilder=2)
    foto = (await _bilder(post_id))[0][0]
    token = await _link(sid)
    fremd = uuid.uuid4()
    ort = {"lat": LAT, "lon": LON0}
    assert (await client.put(f"/api/presse/{token}/beitraege/{fremd}/ort", json=ort)).status_code == 404
    assert (await client.get(f"/api/presse/{token}/beitraege/{fremd}/strecke")).status_code == 404
    assert (await client.delete(f"/api/presse/{token}/beitraege/{post_id}/bilder/{fremd}")).status_code == 404
    assert (await client.get(f"/api/presse/falsch/beitraege/{post_id}/strecke")).status_code == 404
    org = f"/api/org/aktionsseiten/{sid}/beitraege/{post_id}"
    for ruf in (
        client.get(f"{org}/strecke", headers=h(aktion.fahrer)),
        client.put(f"{org}/ort", json=ort, headers=h(aktion.fahrer)),
        client.delete(f"{org}/bilder/{foto}", headers=h(aktion.fahrer)),
    ):
        assert (await ruf).status_code == 403


async def test_wirkt_sofort_und_steht_im_protokoll(client, aktion, in_fahrt):
    seite_, sid, jetzt = in_fahrt
    post_id = await _beitrag(aktion, sid, jetzt - _min(300), bilder=2)
    adresse, kopf = f"/api/public/aktion/{seite_['slug']}", h(seite_["fetch_token"])
    vorher = (await client.get(adresse, headers=kopf)).json()["convoys"][0]["posts"][0]
    org = f"/api/org/aktionsseiten/{sid}/beitraege/{post_id}"
    strecke = (await client.get(f"{org}/strecke", headers=h(aktion.admin))).json()
    lon, lat = strecke["stellen"][5]
    r = await client.put(f"{org}/ort", json={"lat": lat, "lon": lon}, headers=h(aktion.admin))
    assert r.status_code == 200 and r.json()["ort_quelle"] == "presse", r.text
    foto = (await _bilder(post_id))[0][0]
    token = await _link(sid)
    assert (await client.delete(f"/api/presse/{token}/beitraege/{post_id}/bilder/{foto}")).status_code == 200
    nachher = (await client.get(adresse, headers=kopf)).json()["convoys"][0]["posts"][0]
    assert vorher["position"] != nachher["position"] == {"lat": lat, "lon": lon}
    assert len(nachher["photos"]) == 1 and "ort_quelle" not in nachher
    async with AsyncSessionLocal() as db:
        eintraege = {e.action: e for e in (await db.execute(
            select(AuditLog).where(AuditLog.target_id == str(post_id))
        )).scalars()}
    assert set(eintraege) == {ko.AUDIT_ORT, ko.AUDIT_BILD}
    assert str(lat) not in str(eintraege[ko.AUDIT_ORT].detail)
    assert eintraege[ko.AUDIT_BILD].detail["presse_link"] == "Pressestelle"
