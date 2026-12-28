"""Aktionsseite: Foto-Link — Link, Gerät und Annahme.

Angenommen wird der ungünstige Fall: Der QR-Code wurde abfotografiert, und
Fremde haben den Link. Die Grenzen je Gerät und Link müssen dann auch halten,
wenn viele zugleich senden, und eine verlorene Antwort darf weder ein zweites
Foto noch eine Absage ergeben.

Spec: docs/superpowers/specs/2026-12-25-foto-link-design.md.
"""
import asyncio
import io
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image
from sqlalchemy import func, select, text, update

from app.database import AsyncSessionLocal
from app.models.convoy import Convoy
from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerFotoGeraet,
    PublicTrackerFotoLink,
    PublicTrackerPhoto,
    PublicTrackerPhotoData,
    PublicTrackerPost,
)
from app.models.route import Route
from app.services import aktionsseite, aktionsseite_beitrag, aktionsseite_bild, org_module
from app.services import aktionsseite_foto_link as fl
from app.services import aktionsseite_freigabe as fg
from app.services import aktionsseite_telegram as tg
from app.services import aktionsseite_whatsapp as aw
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    fahrt,
    h,
    reset_db_engine,
    seite_anlegen,
    verlauf,
)

LAT, LON0 = 48.5, 12.1
WER = fg.Pruefer()


def _jpeg(exif: Image.Exif | None = None) -> bytes:
    puffer = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 30, 30)).save(puffer, format="JPEG", exif=exif or Image.Exif())
    return puffer.getvalue()


JPEG = _jpeg()


def _jetzt() -> datetime:
    return datetime.now(timezone.utc)


def _geraet() -> str:
    return secrets.token_urlsafe(32)


@pytest.fixture
async def sid(aktion, client) -> uuid.UUID:
    return uuid.UUID((await seite_anlegen(client, aktion))["id"])


async def _link(sid, aktion, name="Fahrzeug 3") -> tuple[uuid.UUID, str]:
    async with AsyncSessionLocal() as db:
        seite = await db.get(PublicTracker, sid)
        link, token = await fl.anlegen(
            db, seite, aktion.convoy_id, name=name, von=None, jetzt=_jetzt()
        )
        await db.commit()
        return link.id, token


@pytest.fixture
async def link(sid, aktion) -> uuid.UUID:
    return (await _link(sid, aktion))[0]


async def _senden(link_id, geraet=None, *, upload=None, bilder=None, jetzt=None, **kw) -> int:
    """Ein Upload in eigener Sitzung, wie jede Anfrage eine hat."""
    async with AsyncSessionLocal() as db:
        link = await db.get(PublicTrackerFotoLink, link_id)
        seite = await db.get(PublicTracker, link.tracker_id)
        werte = dict(text=None, name=None, alter_s=None, gps=None)
        werte.update(kw)
        return await fl.annehmen(
            db, link, seite, geraet=geraet or _geraet(), upload_id=upload or uuid.uuid4(),
            bilder=[JPEG] if bilder is None else bilder, jetzt=jetzt or _jetzt(), **werte,
        )


async def _abgelehnt(link_id, geraet=None, **kw) -> tuple[int, str, str]:
    with pytest.raises(fl.Abgelehnt) as e:
        await _senden(link_id, geraet, **kw)
    return e.value.status, e.value.grund, e.value.meldung


async def _posts(sid) -> list[PublicTrackerPost]:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(
            select(PublicTrackerPost).where(PublicTrackerPost.tracker_id == sid)
            .order_by(PublicTrackerPost.created_at)
        )).scalars())


async def _geraete(link_id) -> list[PublicTrackerFotoGeraet]:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(
            select(PublicTrackerFotoGeraet).where(PublicTrackerFotoGeraet.link_id == link_id)
        )).scalars())


async def _wartende_anlegen(sid, aktion, link_id, anzahl) -> None:
    """``anzahl`` wartende Beiträge, jeder von einem anderen neuen Gerät."""
    async with AsyncSessionLocal() as db:
        for _ in range(anzahl):
            geraet = PublicTrackerFotoGeraet(link_id=link_id, kennung_hash=secrets.token_hex(32))
            db.add(aktionsseite_beitrag.neuer_beitrag(
                tracker_id=sid, convoy_id=aktion.convoy_id, quelle=fl.QUELLE, taken_at=_jetzt(),
                text_=None, sender_name=None, foto_link_id=link_id, foto_geraet=geraet,
                upload_id=uuid.uuid4(),
            ))
        await db.commit()


async def _pruefen(post_id, aktion_: str, wann=None) -> None:
    async with AsyncSessionLocal() as db:
        post = await db.get(PublicTrackerPost, post_id)
        seite = await db.get(PublicTracker, post.tracker_id)
        fg.aendern(
            post, seite, aktion=aktion_, text_public=fg.LEER, not_before=fg.LEER,
            wer=WER, jetzt=wann or _jetzt(),
        )
        await db.commit()


async def _bekannt(sid, link_id, geraet=None) -> str:
    """Ein Gerät, von dem die Presse schon etwas freigegeben hat."""
    geraet = geraet or _geraet()
    upload = uuid.uuid4()
    await _senden(link_id, geraet, upload=upload)
    [post] = [p for p in await _posts(sid) if p.upload_id == upload]
    await _pruefen(post.id, "frei")
    return geraet


async def _setzen(modell, kennung, **werte) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(update(modell).where(modell.id == kennung).values(**werte))
        await db.commit()


# ── Link ───────────────────────────────────────────────────────────────────


async def test_link_endet_mit_der_seite(aktion, client):
    bis = _jetzt() + timedelta(days=3)
    sid = uuid.UUID((await seite_anlegen(client, aktion, valid_until=bis.isoformat()))["id"])
    link_id, _ = await _link(sid, aktion)
    async with AsyncSessionLocal() as db:
        assert (await db.get(PublicTrackerFotoLink, link_id)).expires_at == bis


async def test_link_ohne_seitenende_90_tage(sid, aktion):
    link_id, _ = await _link(sid, aktion)
    async with AsyncSessionLocal() as db:
        ablauf = (await db.get(PublicTrackerFotoLink, link_id)).expires_at
    assert abs(ablauf - _jetzt() - timedelta(days=90)) < timedelta(minutes=1)


async def test_link_ohne_namen_heisst_foto_link(sid, aktion):
    link_id, _ = await _link(sid, aktion, name="  ")
    async with AsyncSessionLocal() as db:
        assert (await db.get(PublicTrackerFotoLink, link_id)).name == "Foto-Link"


async def _gueltig(token):
    async with AsyncSessionLocal() as db:
        return await fl.gueltig(db, token, _jetzt())


async def test_gueltig_nur_solange_der_link_wirkt(sid, aktion):
    link_id, token = await _link(sid, aktion)
    treffer = await _gueltig(token)
    assert (treffer[0].id, treffer[1].id) == (link_id, sid)

    for falsch in ("", token[:-1], token + "x", secrets.token_urlsafe(32)):
        assert await _gueltig(falsch) is None

    await _setzen(PublicTrackerFotoLink, link_id, revoked_at=_jetzt())
    assert await _gueltig(token) is None
    await _setzen(
        PublicTrackerFotoLink, link_id, revoked_at=None, expires_at=_jetzt() - timedelta(seconds=1)
    )
    assert await _gueltig(token) is None


async def test_gueltig_nicht_ohne_modul(sid, aktion):
    _, token = await _link(sid, aktion)
    async with AsyncSessionLocal() as db:
        await org_module.setzen(db, aktion.org_id, {org_module.AKTIONSSEITEN: False})
        await db.commit()
    assert await _gueltig(token) is None


# ── Was die Annahme ablehnt ────────────────────────────────────────────────


async def _annahme(link_id):
    async with AsyncSessionLocal() as db:
        link = await db.get(PublicTrackerFotoLink, link_id)
        return await fl.annahme(db, link, await db.get(PublicTracker, link.tracker_id), _jetzt())


async def _nichts_angelegt(sid, link_id) -> None:
    assert await _posts(sid) == []
    # Auch kein Gerät: Sonst füllte jemand die Tabelle mit lauter Absagen.
    assert await _geraete(link_id) == []


async def test_seite_nicht_aktiv(sid, link):
    assert await _annahme(link) is None
    await _setzen(PublicTracker, sid, enabled=False)
    assert await _annahme(link) == "nicht_aktiv"
    assert await _abgelehnt(link) == (
        409, "nicht_aktiv", "Die Aktion ist beendet oder pausiert."
    )
    await _nichts_angelegt(sid, link)


async def test_konvoi_in_planung(sid, aktion, link):
    await _setzen(Convoy, aktion.convoy_id, status="planning")
    assert await _annahme(link) == "planung"
    assert await _abgelehnt(link) == (
        409, "planung", "Der Konvoi ist noch nicht losgefahren. Fotos gehen ab der Abfahrt."
    )
    await _nichts_angelegt(sid, link)


async def test_foto_zu_alt(sid, link):
    status, grund, meldung = await _abgelehnt(link, alter_s=15 * 86400.0)
    assert (status, grund, meldung) == (422, "zeit", "Das Foto ist zu alt für diese Karte.")
    await _nichts_angelegt(sid, link)


async def test_foto_von_vor_der_abfahrt(sid, aktion, link):
    await _setzen(Convoy, aktion.convoy_id, aktiv_seit=_jetzt() - timedelta(hours=1))
    status, grund, meldung = await _abgelehnt(link, alter_s=7200.0)
    assert (status, grund) == (422, "zeit")
    assert "vor der Abfahrt" in meldung
    await _nichts_angelegt(sid, link)


async def test_kaputtes_bild_wird_benannt_und_nichts_angelegt(sid, link):
    status, grund, meldung = await _abgelehnt(link, bilder=[JPEG, b"kein Bild", JPEG])
    assert (status, grund) == (422, "bild")
    assert meldung == "Bild 2: Kein Bild im Format JPEG, PNG oder WebP"
    await _nichts_angelegt(sid, link)


async def test_unerwarteter_bildfehler_ist_endgueltig(sid, link, monkeypatch):
    """Eine 5xx wiederholte der Browser im Minutentakt; das Bild wird davon
    nicht besser."""
    def kaputt(_):
        raise SyntaxError("broken PNG file")

    monkeypatch.setattr(aktionsseite_bild, "verarbeiten", kaputt)
    assert await _abgelehnt(link) == (422, "bild", "Bild 1: Bild lässt sich nicht lesen")


@pytest.mark.parametrize("anzahl", [0, 11])
async def test_anzahl_der_bilder(sid, link, anzahl):
    status, grund, _ = await _abgelehnt(link, bilder=[JPEG] * anzahl)
    assert (status, grund) == (422, "bild")
    await _nichts_angelegt(sid, link)


async def test_tagesgrenze_zaehlt_die_ganze_sendung(sid, link, monkeypatch):
    geraet = await _bekannt(sid, link)
    monkeypatch.setattr(aktionsseite_beitrag, "BILDER_JE_TAG", 3)
    assert await _abgelehnt(link, geraet, bilder=[JPEG] * 3) == (
        429, "tagesgrenze", "Für heute sind genug Fotos da. Morgen geht es weiter."
    )
    assert len(await _posts(sid)) == 1
    assert await _senden(link, geraet, bilder=[JPEG] * 2) == 2


async def test_neue_geraete_verbrauchen_bekannten_nichts(sid, link, monkeypatch):
    """Fremde mit dem QR-Code füllen die Tagesgrenze, auch mit Abgelehntem — die
    Fahrer, von denen schon etwas freigegeben ist, senden weiter."""
    monkeypatch.setattr(aktionsseite_beitrag, "BILDER_JE_TAG", 3)
    bekannt = await _bekannt(sid, link)
    await _senden(link, bilder=[JPEG] * 2)
    [fremd] = [p for p in await _posts(sid) if p.status == "wartet"]
    await _pruefen(fremd.id, "ablehnen")

    assert (await _abgelehnt(link))[1] == "tagesgrenze"
    assert await _senden(link, bekannt, bilder=[JPEG] * 2) == 2
    # Ihre eigene Grenze haben sie auch.
    assert (await _abgelehnt(link, bekannt))[1] == "tagesgrenze"


async def test_bekannte_geraete_teilen_sich_ihre_grenze_ueber_links(sid, aktion, link, monkeypatch):
    zweiter, _ = await _link(sid, aktion)
    a, b = await _bekannt(sid, link), await _bekannt(sid, zweiter)
    monkeypatch.setattr(aktionsseite_beitrag, "BILDER_JE_TAG", 3)
    assert await _senden(link, a) == 1
    assert (await _abgelehnt(zweiter, b))[1] == "tagesgrenze"


async def test_beitraege_ohne_geraet_zaehlen_nur_fuer_neue(sid, aktion, link, monkeypatch):
    """Ist der Link aufgeräumt, weiß niemand mehr, ob das Gerät bekannt war."""
    weg, _ = await _link(sid, aktion)
    await _bekannt(sid, weg)
    bekannt = await _bekannt(sid, link)
    async with AsyncSessionLocal() as db:
        await db.delete(await db.get(PublicTrackerFotoLink, weg))
        await db.commit()
    monkeypatch.setattr(aktionsseite_beitrag, "BILDER_JE_TAG", 2)
    assert (await _abgelehnt(link))[1] == "tagesgrenze"
    assert await _senden(link, bekannt) == 1


async def test_dritter_wartender_beitrag_eines_neuen_geraets(sid, link):
    geraet = _geraet()
    await _senden(link, geraet)
    await _senden(link, geraet)
    status, grund, meldung = await _abgelehnt(link, geraet)
    assert (status, grund) == (409, "geraet_neu")
    assert meldung.startswith("Deine ersten Fotos liegen bei der Presse.")
    assert len(await _posts(sid)) == 2
    assert len(await _geraete(link)) == 1
    # Ein anderes neues Gerät ist davon nicht betroffen.
    assert await _senden(link) == 1


async def test_link_voll(sid, aktion, link):
    await _wartende_anlegen(sid, aktion, link, fl.WARTEND_NEUE_JE_LINK)
    assert await _abgelehnt(link) == (
        409, "link_voll",
        "Gerade warten sehr viele Fotos auf die Presse. Bitte später noch einmal versuchen.",
    )
    assert len(await _posts(sid)) == fl.WARTEND_NEUE_JE_LINK
    assert len(await _geraete(link)) == fl.WARTEND_NEUE_JE_LINK


async def test_bekanntes_geraet_trotz_vollem_link(sid, aktion, link):
    geraet = await _bekannt(sid, link)
    await _wartende_anlegen(sid, aktion, link, fl.WARTEND_NEUE_JE_LINK)
    for _ in range(fl.WARTEND_JE_NEUEM_GERAET + 1):
        assert await _senden(link, geraet) == 1


async def test_link_waehrend_der_verarbeitung_gesperrt(sid, link, monkeypatch):
    """Zwischen der ersten Prüfung und dem Anlegen liegen Sekunden."""
    echt = fl._bilder_verarbeiten

    async def dabei_gesperrt(bilder):
        await _setzen(PublicTrackerFotoLink, link, revoked_at=_jetzt())
        return await echt(bilder)

    monkeypatch.setattr(fl, "_bilder_verarbeiten", dabei_gesperrt)
    status, grund, _ = await _abgelehnt(link)
    assert (status, grund) == (404, "link_ungueltig")
    await _nichts_angelegt(sid, link)


# ── Was angelegt wird ──────────────────────────────────────────────────────


async def test_beitrag_wartet_mit_bildern_und_ort(sid, aktion, link):
    jetzt = _jetzt()
    await verlauf(aktion, fahrt(aktion.spitze, jetzt, 120, LAT, LON0))
    # Das zweite Fahrzeug fuhr zur selben Zeit woanders: Es darf nicht mitreden.
    await verlauf(aktion, fahrt(aktion.schluss, jetzt, 120, LAT + 1, LON0))
    assert await _senden(
        link, bilder=[JPEG, JPEG], text="  Grüße!  ", alter_s=3600.0,
        gps=(LAT, LON0 + 59 * 0.01), jetzt=jetzt,
    ) == 2
    [post] = await _posts(sid)
    assert (post.quelle, post.status, post.ort_quelle) == ("foto_link", "wartet", "gps")
    assert abs(post.taken_at - (jetzt - timedelta(minutes=60))) <= timedelta(minutes=1)
    assert post.created_at == jetzt
    assert (post.text_public, post.foto_link_id) == ("Grüße!", link)
    async with AsyncSessionLocal() as db:
        plaetze = (await db.execute(
            select(PublicTrackerPhoto.position).where(PublicTrackerPhoto.post_id == post.id)
            .order_by(PublicTrackerPhoto.position)
        )).scalars().all()
    assert plaetze == [0, 1]


async def test_ort_nur_aus_dem_verlauf_eines_fahrzeugs(sid, aktion, link):
    """Das GPS liegt an der Strecke des zweiten Fahrzeugs, nicht an der des
    Vertreters: kein Treffer, statt zwei Verläufe zu mischen."""
    jetzt = _jetzt()
    await verlauf(aktion, fahrt(aktion.spitze, jetzt, 60, LAT, LON0))
    await verlauf(aktion, fahrt(aktion.schluss, jetzt, 60, LAT + 1, LON0))
    await _senden(link, gps=(LAT + 1, LON0 + 0.3), jetzt=jetzt)
    [post] = await _posts(sid)
    assert (post.ort_quelle, post.taken_at) == ("eingang", jetzt)


def _spur(fahrzeug, ende, minuten, lat):
    return fahrt(fahrzeug, ende, minuten, lat, LON0)


@pytest.mark.parametrize("fall", [
    "ohne Verlauf", "Spitze frisch", "Spitze veraltet", "Spitze ohne Verlauf",
    "Schluss frischer", "erst ab Abfahrt", "Spitze nur vor der Abfahrt", "in Planung",
    "Punkte aus der Zukunft", "uralt", "Spitze abgehängt", "Spitze abgebogen",
])
async def test_verlauf_ist_der_des_vertreters(sid, aktion, fall):
    """Dasselbe Fahrzeug und dieselben Punkte wie auf der Karte, nur ohne die
    Verläufe aller anderen zu laden."""
    jetzt = _jetzt()
    minuten = lambda n: jetzt - timedelta(minutes=n)  # noqa: E731
    spitze = lambda ende, n=30: _spur(aktion.spitze, ende, n, LAT)  # noqa: E731
    schluss = lambda ende, n=30: _spur(aktion.schluss, ende, n, LAT + 1)  # noqa: E731
    punkte, konvoi = {
        "ohne Verlauf": ([], {}),
        "Spitze frisch": ([*spitze(minuten(10)), *schluss(jetzt)], {}),
        "Spitze veraltet": ([*spitze(minuten(16)), *schluss(jetzt)], {}),
        "Spitze ohne Verlauf": (schluss(minuten(5)), {}),
        "Schluss frischer": ([*spitze(minuten(300)), *schluss(minuten(200))], {}),
        "erst ab Abfahrt": ([*spitze(jetzt), *schluss(jetzt)], {"aktiv_seit": minuten(12)}),
        "Spitze nur vor der Abfahrt": (
            [*spitze(minuten(6)), *schluss(jetzt)], {"aktiv_seit": minuten(5)}
        ),
        "in Planung": (spitze(jetzt), {"status": "planning"}),
        "Punkte aus der Zukunft": ([*spitze(minuten(20)), *schluss(minuten(-40), 60)], {}),
        "Spitze abgehängt": (
            [*spitze(jetzt), *fahrt(aktion.schluss, jetzt, 30, LAT, LON0 + 0.5)], {}
        ),
        "Spitze abgebogen": (
            [
                *fahrt(aktion.spitze, minuten(60), 30, LAT, LON0),
                *fahrt(aktion.spitze, jetzt, 60, LAT + 0.5, LON0),
                *fahrt(aktion.schluss, jetzt, 90, LAT, LON0),
            ], {}
        ),
        "uralt": ([*spitze(minuten(15 * 1440)), *schluss(minuten(14 * 1440 - 10))], {}),
    }[fall]
    await verlauf(aktion, punkte)
    async with AsyncSessionLocal() as db:
        db.add(Route(
            convoy_id=aktion.convoy_id, distance_m=150_000,
            geometry=f"SRID=4326;LINESTRING({LON0} {LAT}, {LON0 + 2} {LAT})",
        ))
        await db.commit()
    if konvoi:
        await _setzen(Convoy, aktion.convoy_id, **konvoi)
    async with AsyncSessionLocal() as db:
        erwartet = aktionsseite.vertreter(
            await aktionsseite._kandidaten(db, aktion.convoy_id, jetzt, jetzt),
            aktionsseite.strecke([(LON0, LAT), (LON0 + 2, LAT)]),
        )
        if fall in ("Spitze abgehängt", "Spitze abgebogen"):
            assert not erwartet.spitze
        zeilen = await aktionsseite.verlauf_des_vertreters(db, aktion.convoy_id, jetzt)
    assert [aktionsseite.Punkt(*z) for z in zeilen] == (erwartet.punkte if erwartet else [])
    assert bool(zeilen) == (fall not in ("ohne Verlauf", "in Planung"))


async def test_ohne_angaben_wird_kein_verlauf_geladen(sid, link, monkeypatch):
    async def nie(*_):
        raise AssertionError("Verlauf geladen")

    monkeypatch.setattr(aktionsseite, "verlauf_des_vertreters", nie)
    assert await _senden(link, alter_s=float("nan"), gps=(91.0, 0.0)) == 1


@pytest.mark.parametrize("alter_s, gps", [
    (float("nan"), None),
    (float("inf"), None),
    (float("-inf"), None),
    (None, (float("nan"), 12.0)),
    (None, (48.0, float("inf"))),
    (None, (91.0, 12.0)),
    (None, (48.0, -181.0)),
])
async def test_unsinnige_angaben_gelten_als_fehlend(sid, link, alter_s, gps):
    await _senden(link, alter_s=alter_s, gps=gps)
    [post] = await _posts(sid)
    assert post.ort_quelle == "eingang"


AN_DER_STRECKE, DANEBEN = (LAT, LON0 + 59 * 0.01), (LAT + 0.45, LON0 + 0.3)  # ~50 km


@pytest.mark.parametrize("alter_s, gps, zeit, ort, quelle", [
    (3600.0, AN_DER_STRECKE, False, True, "hand"),
    (None, AN_DER_STRECKE, False, True, "hand"),
    (3600.0, AN_DER_STRECKE, True, True, "hand"),
    (3600.0, None, True, False, "hand"),
    (3600.0, DANEBEN, True, True, "hand"),
    # Das GPS steht im Foto; die Zeit wählt nur zwischen Vorbeifahrten.
    (3600.0, AN_DER_STRECKE, True, False, "gps"),
    # Der gesetzte Ort taugte nichts, es zählt die Zeit aus dem Foto.
    (3600.0, DANEBEN, False, True, "aufnahme"),
    (None, DANEBEN, False, True, "eingang"),
    (10 * 3600.0, DANEBEN, True, True, "eingang"),
])
async def test_von_hand_heisst_was_den_platz_bestimmt_hat(
    sid, aktion, link, alter_s, gps, zeit, ort, quelle
):
    jetzt = _jetzt()
    await verlauf(aktion, fahrt(aktion.spitze, jetzt, 120, LAT, LON0))
    await _senden(link, alter_s=alter_s, gps=gps, jetzt=jetzt)
    [aus_dem_foto] = await _posts(sid)
    await _senden(
        link, alter_s=alter_s, gps=gps, jetzt=jetzt, zeit_von_hand=zeit, ort_von_hand=ort
    )
    # Beide tragen dieselbe Eingangszeit, die Reihenfolge der Liste sagt nichts.
    [von_hand] = [p for p in await _posts(sid) if p.id != aus_dem_foto.id]
    assert von_hand.ort_quelle == quelle
    assert aus_dem_foto.ort_quelle != "hand"
    # Dieselben Regeln: Von Hand ändert nur, was die Presse liest.
    assert von_hand.taken_at == aus_dem_foto.taken_at


async def test_text_und_name_bereinigt_und_gekuerzt(sid, link):
    await _senden(link, text="\x00 " + "ä" * 5000, name=" Jo\x00nas\u202e  " + "x" * 5000)
    [post] = await _posts(sid)
    assert len(post.text_public) == 500 and post.text_public.startswith("ä")
    assert len(post.text_raw) == 500
    assert len(post.sender_name) == 255 and post.sender_name.startswith("Jo nas x")


async def test_name_nur_wenn_seite_ihn_zeigt(sid, link):
    await _senden(link, name="Jonas")
    await _senden(link, name="  ")
    await _setzen(PublicTracker, sid, show_sender=False)
    await _senden(link, name="Jonas")
    assert [p.sender_name for p in await _posts(sid)] == ["Jonas", None, None]


async def test_name_faellt_auch_wenn_gerade_abgeschaltet_wird(sid, link):
    """Das Abschalten löscht die gespeicherten Namen. Ein Upload, der in diesem
    Moment anlegt, darf danach keinen hinterlassen."""
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(PublicTracker).where(PublicTracker.id == sid).values(show_sender=False)
        )
        await db.execute(
            update(PublicTrackerPost).where(PublicTrackerPost.tracker_id == sid)
            .values(sender_name=None)
        )
        upload = asyncio.create_task(_senden(link, name="Jonas"))
        await asyncio.wait({upload}, timeout=0.7)
        await db.commit()
    assert await upload == 1
    assert (await _posts(sid))[0].sender_name is None


async def test_seite_loeschen_waehrend_eines_uploads(sid, aktion, client, link):
    """Beide sperren Seite und Konvoi; in verschiedener Reihenfolge wäre das ein
    Deadlock."""
    async with AsyncSessionLocal() as db:
        zeile = await db.get(PublicTrackerFotoLink, link)
        await db.execute(
            select(PublicTracker.id).where(PublicTracker.id == sid).with_for_update(read=True)
        )
        loeschen = asyncio.create_task(
            client.delete(f"/api/org/aktionsseiten/{sid}", headers=h(aktion.admin))
        )
        await asyncio.wait({loeschen}, timeout=0.5)
        assert not loeschen.done()
        assert await fl._sperren(db, zeile.tracker_id, zeile.convoy_id, zeile.id) is not None
        await db.commit()
    assert (await loeschen).status_code == 204


@pytest.mark.parametrize("hand", [False, True])
async def test_nichts_geheimes_gespeichert(sid, aktion, caplog, hand):
    caplog.set_level("DEBUG")
    exif = Image.Exif()
    exif[0x010F] = "Handyhersteller"
    ifd = exif.get_ifd(0x8825)
    ifd[1], ifd[2], ifd[3], ifd[4] = "N", (48.0, 8.0, 30.0), "E", (11.0, 34.0, 10.0)
    link_id, token = await _link(sid, aktion)
    geraet = _geraet()
    lat, lon = 48.141592, 11.569444
    await _senden(link_id, geraet, bilder=[_jpeg(exif)], gps=(lat, lon), alter_s=60.0,
                  zeit_von_hand=hand, ort_von_hand=hand)

    async with AsyncSessionLocal() as db:
        inhalt = ""
        for tabelle in (
            "public_tracker_foto_links", "public_tracker_foto_geraete", "public_tracker_posts",
        ):
            zeilen = (await db.execute(text(f"SELECT to_jsonb(t)::text FROM {tabelle} t"))).scalars()
            inhalt += "\n".join(zeilen)
        daten = (await db.execute(
            select(PublicTrackerPhotoData.gross, PublicTrackerPhotoData.klein)
            .join(PublicTrackerPhoto, PublicTrackerPhoto.id == PublicTrackerPhotoData.photo_id)
            .join(PublicTrackerPost).where(PublicTrackerPost.tracker_id == sid)
        )).one()
    assert str(link_id) in inhalt
    for geheim in (token, geraet, "48.1415", "11.5694"):
        assert geheim not in inhalt
        assert geheim not in caplog.text
    for fassung in daten:
        assert b"Exif" not in fassung and b"Handyhersteller" not in fassung


# ── Wiederholung und Gleichzeitigkeit ──────────────────────────────────────


async def test_wiederholung_nach_verlorener_antwort(sid, link):
    geraet, upload, erster = _geraet(), uuid.uuid4(), _jetzt()
    assert await _senden(link, geraet, upload=upload, bilder=[JPEG, JPEG], jetzt=erster) == 2
    await _senden(link, geraet)  # jetzt am Kontingent
    assert (await _abgelehnt(link, geraet))[1] == "geraet_neu"
    # Auch eine inzwischen angehaltene Seite ändert nichts daran, was ankam.
    await _setzen(PublicTracker, sid, enabled=False)
    for _ in range(2):
        assert await _senden(link, geraet, upload=upload, bilder=[JPEG, JPEG]) == 2
    posts = await _posts(sid)
    assert len(posts) == 2
    [post] = [p for p in posts if p.upload_id == upload]
    # Sonst schöbe jede Wiederholung das Erscheinen hinaus.
    assert post.created_at == erster


async def test_zwei_gleichzeitig_ein_beitrag(sid, link):
    geraet, upload = _geraet(), uuid.uuid4()
    antworten = await asyncio.gather(*(
        _senden(link, geraet, upload=upload, bilder=[JPEG, JPEG]) for _ in range(4)
    ))
    assert antworten == [2] * 4
    assert len(await _posts(sid)) == 1
    assert len(await _geraete(link)) == 1


async def test_doppelte_kennung_in_der_datenbank_heisst_schon_da(sid, link, monkeypatch):
    """Das Netz unter der Sperre: Greift erst der eindeutige Index, ist die
    Antwort dieselbe und die Sitzung danach noch zu gebrauchen."""
    upload = uuid.uuid4()
    await _senden(link, upload=upload)
    echt, aufrufe = fl.schon_da, []

    async def blind(*a):
        aufrufe.append(1)
        return None if len(aufrufe) <= 2 else await echt(*a)

    monkeypatch.setattr(fl, "schon_da", blind)
    async with AsyncSessionLocal() as db:
        zeile = await db.get(PublicTrackerFotoLink, link)
        seite = await db.get(PublicTracker, sid)
        assert await fl.annehmen(
            db, zeile, seite, geraet=_geraet(), upload_id=upload, bilder=[JPEG],
            text=None, name=None, alter_s=None, gps=None, jetzt=_jetzt(),
        ) == 1
        assert seite.title and zeile.name
    assert len(await _posts(sid)) == 1
    assert len(await _geraete(link)) == 1


async def _ergebnisse(*uploads) -> tuple[int, list[str]]:
    antworten = await asyncio.gather(*uploads, return_exceptions=True)
    for a in antworten:
        assert isinstance(a, (int, fl.Abgelehnt)), repr(a)
    return (
        sum(isinstance(a, int) for a in antworten),
        [a.grund for a in antworten if isinstance(a, fl.Abgelehnt)],
    )


async def test_deckel_haelt_gleichzeitig(sid, aktion, link):
    await _wartende_anlegen(sid, aktion, link, fl.WARTEND_NEUE_JE_LINK - 1)
    angenommen, gruende = await _ergebnisse(*(_senden(link) for _ in range(5)))
    assert (angenommen, gruende) == (1, ["link_voll"] * 4)
    assert len(await _posts(sid)) == fl.WARTEND_NEUE_JE_LINK
    assert len(await _geraete(link)) == fl.WARTEND_NEUE_JE_LINK


async def test_kontingent_je_geraet_haelt_gleichzeitig(sid, link):
    geraet = _geraet()
    angenommen, gruende = await _ergebnisse(*(_senden(link, geraet) for _ in range(5)))
    assert (angenommen, gruende) == (2, ["geraet_neu"] * 3)


async def test_tagesgrenze_haelt_gleichzeitig_ueber_mehrere_links(sid, aktion, monkeypatch):
    """Die Grenze gilt je Konvoi; eine Sperre nur am Link reichte nicht."""
    links = [(await _link(sid, aktion))[0] for _ in range(4)]
    monkeypatch.setattr(aktionsseite_beitrag, "BILDER_JE_TAG", 2)
    angenommen, gruende = await _ergebnisse(*(_senden(k) for k in links))
    assert (angenommen, gruende) == (2, ["tagesgrenze"] * 2)


async def test_hoechstens_zwei_bilder_zugleich_und_ohne_sperre(sid, aktion, link, monkeypatch):
    echt, schloss = aktionsseite_bild.verarbeiten, threading.Lock()
    laufend = hoechstens = 0

    def langsam(daten):
        nonlocal laufend, hoechstens
        with schloss:
            laufend += 1
            hoechstens = max(hoechstens, laufend)
        time.sleep(0.15)
        try:
            return echt(daten)
        finally:
            with schloss:
                laufend -= 1

    monkeypatch.setattr(aktionsseite_bild, "verarbeiten", langsam)
    uploads = asyncio.gather(*(_senden(link) for _ in range(6)))
    while not laufend:
        await asyncio.sleep(0.01)
    async with AsyncSessionLocal() as db:
        # NOWAIT scheiterte, hielte ein Upload die Zeile während der Bildarbeit.
        await db.execute(
            select(PublicTrackerFotoLink.id).where(PublicTrackerFotoLink.id == link)
            .with_for_update(nowait=True)
        )
    await uploads
    assert hoechstens == 2


# ── Gerät: bekannt, gesperrt ───────────────────────────────────────────────


async def test_freigabe_macht_geraet_bekannt(sid, link):
    geraet = _geraet()
    await _senden(link, geraet)
    await _senden(link, geraet)
    erster, zweiter = await _posts(sid)

    await _pruefen(erster.id, "ablehnen")
    assert (await _geraete(link))[0].freigegeben_at is None
    wann = _jetzt()
    await _pruefen(erster.id, "frei", wann)
    await _pruefen(zweiter.id, "frei", wann + timedelta(hours=1))
    assert (await _geraete(link))[0].freigegeben_at == wann
    # Zurückziehen macht das Gerät nicht wieder neu.
    await _pruefen(erster.id, "zurueck")
    assert (await _geraete(link))[0].freigegeben_at == wann


async def test_freigabe_wartet_nie_auf_das_geraet(sid, link):
    """Fällt der Konvoi aus der Seite, greift die Datenbank erst nach den
    Beiträgen, dann nach den Geräten; beim Aufräumen alter Links umgekehrt.
    Wartete die Freigabe auf das Gerät, wäre eins von beiden ein Deadlock."""
    await _senden(link)
    [post] = await _posts(sid)
    async with AsyncSessionLocal() as db:
        await db.execute(
            select(PublicTrackerFotoGeraet.id).where(PublicTrackerFotoGeraet.link_id == link)
            .with_for_update()
        )
        await asyncio.wait_for(_pruefen(post.id, "frei"), 3)
    assert (await _posts(sid))[0].status == "freigegeben"


async def _geraet_sperren(post_id):
    async with AsyncSessionLocal() as db:
        post = await db.get(PublicTrackerPost, post_id)
        seite = await db.get(PublicTracker, post.tracker_id)
        _, ereignisse = await fl.geraet_sperren(db, post, seite, WER, _jetzt())
        await db.commit()
        return ereignisse


async def test_sperren_trifft_nur_dieses_geraet(sid, link):
    boese = await _bekannt(sid, link)
    [frei] = await _posts(sid)
    await _senden(link, boese)
    await _senden(link, boese)
    eigene = {p.id for p in await _posts(sid)} - {frei.id}
    anderer = _geraet()
    await _senden(link, anderer)

    ereignisse = await _geraet_sperren(frei.id)

    assert {e[0] for e in ereignisse} == eigene
    assert {(e[1], e[2]["von"]) for e in ereignisse} == {(tg.AUDIT_BEITRAG["ablehnen"], "wartet")}
    status = {p.id: p.status for p in await _posts(sid)}
    assert status.pop(frei.id) == "freigegeben"
    assert {status.pop(i) for i in eigene} == {"abgelehnt"}
    assert list(status.values()) == ["wartet"]

    assert await _abgelehnt(link, boese) == (
        403, "geraet_gesperrt",
        "Von diesem Gerät nehmen wir keine Fotos mehr an. "
        "Bei Fragen melde dich bei deiner Organisation.",
    )
    assert await _senden(link, anderer) == 1

    async with AsyncSessionLocal() as db:
        await fl.geraet_entsperren(db, await db.get(PublicTrackerPost, frei.id))
        await db.commit()
    assert await _senden(link, boese) == 1


async def test_sperren_waehrend_eines_uploads_laesst_nichts_warten(sid, link):
    """Ein Foto, das gerade hochgeladen wird, darf nicht an der Sperre vorbei
    in der Liste landen."""
    geraet = await _bekannt(sid, link)
    [frei] = await _posts(sid)
    (angenommen, gruende), _ = await asyncio.gather(
        _ergebnisse(*(_senden(link, geraet) for _ in range(4))), _geraet_sperren(frei.id)
    )
    assert angenommen + len(gruende) == 4 and set(gruende) <= {"geraet_gesperrt"}
    assert "wartet" not in {p.status for p in await _posts(sid)}


async def test_sperren_ohne_geraet(sid, aktion):
    """Beiträge aus Telegram haben keins, und der Link kann aufgeräumt sein."""
    async with AsyncSessionLocal() as db:
        post = aktionsseite_beitrag.neuer_beitrag(
            tracker_id=sid, convoy_id=aktion.convoy_id, quelle="telegram", taken_at=_jetzt(),
            text_=None, sender_name=None,
        )
        db.add(post)
        await db.commit()
    with pytest.raises(fl.Abgelehnt) as e:
        await _geraet_sperren(post.id)
    assert (e.value.status, e.value.grund) == (409, "kein_geraet")


# ── Link ersetzen ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("ablehnen", [True, False])
async def test_ersetzen(sid, aktion, ablehnen):
    link_id, alt = await _link(sid, aktion, name="Fahrzeug 7")
    bekannt = await _bekannt(sid, link_id)
    await _senden(link_id, bekannt, text="bekannt")
    await _senden(link_id, text="neu")
    anderer_link, _ = await _link(sid, aktion)
    await _senden(anderer_link, text="anderer Link")

    async with AsyncSessionLocal() as db:
        link = await db.get(PublicTrackerFotoLink, link_id)
        seite = await db.get(PublicTracker, sid)
        neu, token, ereignisse = await fl.ersetzen(
            db, link, seite, wartende_ablehnen=ablehnen, wer=WER, jetzt=_jetzt()
        )
        await db.commit()
    abgelehnt = [p.id for p in await _posts(sid) if p.status == "abgelehnt"]
    assert ereignisse == [(i, tg.AUDIT_BEITRAG["ablehnen"], {"von": "wartet"}) for i in abgelehnt]
    assert len(ereignisse) == ablehnen

    assert await _gueltig(alt) is None
    zeile, _ = await _gueltig(token)
    assert (zeile.id, zeile.name, zeile.convoy_id) == (neu.id, "Fahrzeug 7", aktion.convoy_id)
    assert {p.text_public: p.status for p in await _posts(sid)} == {
        None: "freigegeben", "bekannt": "wartet", "anderer Link": "wartet",
        "neu": "abgelehnt" if ablehnen else "wartet",
    }


async def test_zweimal_ersetzen_gibt_einen_link(sid, link):
    """Doppelklick: Der zweite Aufruf darf keinen Link anlegen, den niemand sieht."""
    async def ersetzen():
        async with AsyncSessionLocal() as db:
            zeile = await db.get(PublicTrackerFotoLink, link)
            seite = await db.get(PublicTracker, sid)
            await fl.ersetzen(
                db, zeile, seite, wartende_ablehnen=False, wer=WER, jetzt=_jetzt()
            )
            await db.commit()
            return 1

    assert await _ergebnisse(ersetzen(), ersetzen()) == (1, ["schon_gesperrt"])
    async with AsyncSessionLocal() as db:
        offen = (await db.execute(
            select(func.count()).select_from(PublicTrackerFotoLink).where(
                PublicTrackerFotoLink.tracker_id == sid, PublicTrackerFotoLink.revoked_at.is_(None)
            )
        )).scalar_one()
    assert offen == 1


# ── Aufräumen ──────────────────────────────────────────────────────────────


async def test_alte_links_verschwinden_beitraege_bleiben(sid, aktion):
    jetzt = _jetzt()
    lang, kurz = timedelta(days=31), timedelta(days=2)
    faelle = {
        "gesperrt-alt": {"revoked_at": jetzt - lang},
        "gesperrt-frisch": {"revoked_at": jetzt - kurz},
        "abgelaufen-alt": {"expires_at": jetzt - lang},
        "abgelaufen-frisch": {"expires_at": jetzt - kurz},
        "aktiv": {},
    }
    for name, werte in faelle.items():
        link_id, _ = await _link(sid, aktion, name=name)
        await _senden(link_id)
        if werte:
            await _setzen(PublicTrackerFotoLink, link_id, **werte)
    await aw.aufraeumen(jetzt)
    async with AsyncSessionLocal() as db:
        namen = (await db.execute(
            select(PublicTrackerFotoLink.name).where(PublicTrackerFotoLink.tracker_id == sid)
        )).scalars().all()
        beitraege = (await db.execute(
            select(func.count()).select_from(PublicTrackerPost)
            .where(PublicTrackerPost.tracker_id == sid)
        )).scalar_one()
    assert sorted(namen) == ["abgelaufen-frisch", "aktiv", "gesperrt-frisch"]
    assert beitraege == len(faelle)
