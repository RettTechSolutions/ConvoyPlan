"""Aktionsseite: öffentliche Presse-Routen (Freigabe ohne Konto, nur mit Token).

Unauthentifizierte Routen über unveröffentlichten Fotos: geprüft wird jeder
Aufruf frisch, jede Kennung nur über die Seite des Links.
"""
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.public_tracker import (
    PublicTrackerPhoto,
    PublicTrackerPhotoData,
    PublicTrackerPost,
    PublicTrackerPresseLink,
)
from app.services import aktionsseite_presse as presse
from app.services import rate_limit
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    h,
    reset_db_engine,
    seite_anlegen,
)


async def _link(seite_id, name="Pressestelle", **kw) -> tuple[uuid.UUID, str]:
    token = secrets.token_urlsafe(32)
    async with AsyncSessionLocal() as db:
        z = PublicTrackerPresseLink(
            tracker_id=seite_id, name=name, token_hash=presse.token_hash(token),
            expires_at=kw.pop("expires_at", datetime.now(timezone.utc) + timedelta(days=3)), **kw,
        )
        db.add(z)
        await db.commit()
        return z.id, token


async def _beitrag(seite_id, convoy_id, status="wartet", **kw) -> tuple[uuid.UUID, uuid.UUID, str]:
    async with AsyncSessionLocal() as db:
        p = PublicTrackerPost(
            public_id=secrets.token_urlsafe(16), tracker_id=seite_id, convoy_id=convoy_id,
            taken_at=datetime.now(timezone.utc) - timedelta(hours=3), status=status,
            text_raw="Original Text", text_public="Text", sender_name="Jonas",
            sender_telegram_id=4711, quelle="telegram", **kw,
        )
        foto = PublicTrackerPhoto(public_id=secrets.token_urlsafe(16), position=0, width=10, height=10)
        p.photos.append(foto)
        db.add(p)
        await db.flush()
        db.add(PublicTrackerPhotoData(photo_id=foto.id, gross=b"RIFFgross", klein=b"RIFFklein"))
        await db.commit()
        return p.id, foto.id, foto.public_id


@pytest.fixture
async def aufbau(client, aktion):
    seite = await seite_anlegen(client, aktion)
    sid = uuid.UUID(seite["id"])
    link_id, token = await _link(sid)
    post_id, foto_id, _ = await _beitrag(sid, aktion.convoy_id)
    return seite, sid, link_id, token, post_id, foto_id


async def test_seite_und_liste(client, aktion, aufbau):
    seite, sid, link_id, token, post_id, foto_id = aufbau
    r = await client.get(f"/api/presse/{token}")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["title"] == seite["title"]
    assert j["link_name"] == "Pressestelle"
    assert j["wartend"] == 1
    assert [k["display_name"] for k in j["konvois"]] == ["Konvoi Bosnien"]
    assert str(aktion.convoy_id) == j["konvois"][0]["id"]
    r = await client.get(f"/api/presse/{token}/beitraege")
    assert r.status_code == 200
    [b] = r.json()
    assert b["id"] == str(post_id)
    assert b["text_raw"] == "Original Text"
    assert b["sender_name"] == "Jonas"
    r = await client.get(f"/api/presse/{token}/beitraege?status=freigegeben")
    assert r.json() == []
    assert (await client.get(f"/api/presse/{token}/beitraege?status=quatsch")).status_code == 422


async def test_unbekannter_token_404(client, aufbau):
    for pfad in ("", "/beitraege", f"/bilder/{uuid.uuid4()}/klein.webp"):
        r = await client.get(f"/api/presse/{secrets.token_urlsafe(32)}{pfad}")
        assert r.status_code == 404, pfad
    r = await client.put(
        f"/api/presse/{secrets.token_urlsafe(32)}/beitraege/{uuid.uuid4()}", json={"aktion": "frei"}
    )
    assert r.status_code == 404


async def test_gesperrt_wirkt_sofort(client, aktion, aufbau):
    seite, sid, link_id, token, post_id, _ = aufbau
    assert (await client.get(f"/api/presse/{token}")).status_code == 200
    r = await client.delete(f"/api/org/aktionsseiten/{sid}/presse-links/{link_id}", headers=h(aktion.admin))
    assert r.status_code == 204
    assert (await client.get(f"/api/presse/{token}")).status_code == 404
    r = await client.put(f"/api/presse/{token}/beitraege/{post_id}", json={"aktion": "frei"})
    assert r.status_code == 404
    async with AsyncSessionLocal() as db:
        assert (await db.get(PublicTrackerPost, post_id)).status == "wartet"


async def test_abgelaufen_404(client, aufbau):
    _, sid, *_ = aufbau
    _, token = await _link(sid, expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
    assert (await client.get(f"/api/presse/{token}")).status_code == 404


async def test_fremder_beitrag_404(client, aktion, aufbau):
    seite, sid, link_id, token, post_id, foto_id = aufbau
    # Zweite Seite derselben Organisation, eigener Beitrag.
    zweite = await seite_anlegen(client, aktion, title="Andere Seite")
    zid = uuid.UUID(zweite["id"])
    fremd_post, fremd_foto, _ = await _beitrag(zid, aktion.convoy_id)
    r = await client.put(f"/api/presse/{token}/beitraege/{fremd_post}", json={"aktion": "frei"})
    assert r.status_code == 404
    async with AsyncSessionLocal() as db:
        assert (await db.get(PublicTrackerPost, fremd_post)).status == "wartet"
    ids = [b["id"] for b in (await client.get(f"/api/presse/{token}/beitraege")).json()]
    assert str(fremd_post) not in ids


async def test_fremdes_bild_404(client, aktion, aufbau):
    seite, sid, link_id, token, post_id, foto_id = aufbau
    zweite = await seite_anlegen(client, aktion, title="Andere Seite")
    _, fremd_foto, _ = await _beitrag(uuid.UUID(zweite["id"]), aktion.convoy_id)
    r = await client.get(f"/api/presse/{token}/bilder/{fremd_foto}/klein.webp")
    assert r.status_code == 404
    r = await client.get(f"/api/presse/{token}/bilder/{foto_id}/klein.webp")
    assert (r.status_code, r.content) == (200, b"RIFFklein")
    assert r.headers["cache-control"] == "private, max-age=300"
    assert r.headers["content-type"] == "image/webp"
    r = await client.get(f"/api/presse/{token}/bilder/{foto_id}/gross.webp")
    assert r.content == b"RIFFgross"
    assert (await client.get(f"/api/presse/{token}/bilder/{foto_id}/riesig.webp")).status_code == 422


async def test_fremdes_video_404(client, aktion, aufbau):
    token = aufbau[3]
    assert (await client.get(f"/api/presse/{token}/videos/{uuid.uuid4()}.mp4")).status_code == 404


async def test_freigeben_vermerkt_link(client, aktion, aufbau):
    seite, sid, link_id, token, post_id, _ = aufbau
    r = await client.put(f"/api/presse/{token}/beitraege/{post_id}", json={"aktion": "frei"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "freigegeben"
    assert r.json()["geprueft_von"] == "Pressestelle"
    async with AsyncSessionLocal() as db:
        p = await db.get(PublicTrackerPost, post_id)
        assert p.reviewed_by_presse_link_id == link_id
        assert p.reviewed_by_user_id is None and p.reviewed_by_telegram_id is None
        eintrag = (await db.execute(
            select(AuditLog).where(AuditLog.target_id == str(post_id))
        )).scalars().all()
    assert len(eintrag) == 1
    e = eintrag[0]
    assert e.actor_id is None and e.actor_email is None
    assert e.org_id == aktion.org_id
    assert e.detail["presse_link"] == "Pressestelle"
    assert e.detail["presse_link_id"] == str(link_id)
    assert e.detail["von"] == "wartet"
    # Zweimal ist ein Fehler, kein zweiter Eintrag.
    r = await client.put(f"/api/presse/{token}/beitraege/{post_id}", json={"aktion": "frei"})
    assert r.status_code == 409


async def test_admin_ansicht_zeigt_linkname(client, aktion, aufbau):
    seite, sid, link_id, token, post_id, _ = aufbau
    admin_liste = f"/api/org/aktionsseiten/{sid}/beitraege"
    [z] = (await client.get(admin_liste, headers=h(aktion.admin))).json()
    assert z["geprueft_von"] is None
    await client.put(f"/api/presse/{token}/beitraege/{post_id}", json={"aktion": "frei"})
    [z] = (await client.get(admin_liste, headers=h(aktion.admin))).json()
    assert z["geprueft_von"] == "Pressestelle"
    # Entscheidung im Admin: Name des Kontos; in Telegram: „Telegram“.
    r = await client.put(
        f"/api/org/aktionsseiten/{sid}/beitraege/{post_id}", json={"aktion": "zurueck"},
        headers=h(aktion.admin),
    )
    assert r.status_code == 200
    assert "@test.invalid" in r.json()["geprueft_von"]
    async with AsyncSessionLocal() as db:
        p = await db.get(PublicTrackerPost, post_id)
        p.reviewed_by_user_id = None
        p.reviewed_by_telegram_id = 99
        await db.commit()
    [z] = (await client.get(admin_liste, headers=h(aktion.admin))).json()
    assert z["geprueft_von"] == "Telegram"


async def test_zurueckziehen_leert_zwischenspeicher(client, aktion, aufbau):
    seite, sid, link_id, token, post_id, _ = aufbau
    async with AsyncSessionLocal() as db:
        p = await db.get(PublicTrackerPost, post_id)
        p.status = "freigegeben"
        p.public_since = datetime.now(timezone.utc) - timedelta(hours=1)
        await db.commit()
    from app.api.routes import aktionsseite as routen

    routen._cache[seite["slug"]] = (0.0, {"alt": True})
    r = await client.put(f"/api/presse/{token}/beitraege/{post_id}", json={"aktion": "zurueck"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "zurueckgezogen"
    assert seite["slug"] not in routen._cache


async def test_text_und_termin(client, aufbau):
    seite, sid, link_id, token, post_id, _ = aufbau
    r = await client.put(f"/api/presse/{token}/beitraege/{post_id}", json={"text_public": "Neu"})
    assert r.status_code == 200
    assert r.json()["text_public"] == "Neu"
    r = await client.put(
        f"/api/presse/{token}/beitraege/{post_id}", json={"not_before": "2030-01-01T10:00:00"}
    )
    assert r.status_code == 422


async def test_kopfzeilen(client, aufbau):
    seite, sid, link_id, token, post_id, foto_id = aufbau
    fehlt = await client.get(f"/api/presse/{secrets.token_urlsafe(32)}")
    for r, cache in (
        (await client.get(f"/api/presse/{token}"), "no-store"),
        (await client.get(f"/api/presse/{token}/beitraege"), "no-store"),
        (await client.put(f"/api/presse/{token}/beitraege/{post_id}", json={}), "no-store"),
        (fehlt, "no-store"),
        (await client.get(f"/api/presse/{token}/bilder/{foto_id}/klein.webp"), "private, max-age=300"),
    ):
        assert r.headers["cache-control"] == cache
        assert r.headers["referrer-policy"] == "no-referrer"
        assert r.headers["x-robots-tag"] == "noindex"


async def test_keine_kennungen(client, aufbau):
    seite, sid, link_id, token, post_id, _ = aufbau
    async with AsyncSessionLocal() as db:
        p = await db.get(PublicTrackerPost, post_id)
        p.status = "freigegeben"
        p.reviewed_by_telegram_id = 987654321
        await db.commit()
    for pfad in ("", "/beitraege"):
        text = (await client.get(f"/api/presse/{token}{pfad}")).text.lower()
        # Der Kanal („quelle“) ist gewollt sichtbar, Telegram-Kennungen nicht.
        text = text.replace('"quelle":"telegram"', "").replace('"quelle":"whatsapp"', "")
        assert "telegram" not in text
        assert "wa_" not in text
        assert "4711" not in text
        assert "987654321" not in text
        assert token not in text


async def test_zu_viele_fehlversuche_429(client, aufbau, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    rate_limit.reset()
    try:
        for _ in range(20):
            assert (await client.get(f"/api/presse/{secrets.token_urlsafe(32)}")).status_code == 404
        r = await client.get(f"/api/presse/{secrets.token_urlsafe(32)}")
        assert r.status_code == 429
        assert "retry-after" in r.headers
        # Auch der gültige Link kommt von dieser Adresse nicht mehr durch.
        assert (await client.get(f"/api/presse/{aufbau[3]}")).status_code == 429
    finally:
        rate_limit.reset()


async def test_gueltige_aufrufe_zaehlen_nicht(client, aufbau, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    rate_limit.reset()
    try:
        for _ in range(30):
            assert (await client.get(f"/api/presse/{aufbau[3]}")).status_code == 200
    finally:
        rate_limit.reset()


async def test_token_nicht_im_log(client, aufbau, caplog):
    token = aufbau[3]
    falsch = secrets.token_urlsafe(32)
    with caplog.at_level(logging.DEBUG):
        await client.get(f"/api/presse/{falsch}")
        await client.get(f"/api/presse/{token}/beitraege")
        await client.put(f"/api/presse/{token}/beitraege/{aufbau[4]}", json={"aktion": "frei"})
    # Die Zeile des Test-Clients (httpx) ist nicht die der Anwendung.
    log = "\n".join(r.getMessage() for r in caplog.records if r.name != "httpx")
    assert token not in log
    assert falsch not in log


def test_zugriffslog_schwaerzt_das_token():
    from app.api.routes.aktionsseite_presse import _TokenSchwaerzen

    r = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5", "GET", "/api/presse/GEHEIMES-token_123/beitraege?status=wartet", "1.1", 200), None,
    )
    _TokenSchwaerzen().filter(r)
    zeile = r.getMessage()
    assert "GEHEIMES" not in zeile
    assert "/api/presse/…/beitraege?status=wartet" in zeile


async def test_keine_email_fuer_die_presse(client, aktion, aufbau):
    seite, sid, link_id, token, post_id, _ = aufbau
    from app.models.user import User

    async with AsyncSessionLocal() as db:
        admin = await db.get(User, aktion.users[0])
        admin.first_name = admin.last_name = None
        p = await db.get(PublicTrackerPost, post_id)
        p.status = "freigegeben"
        p.reviewed_by_user_id = admin.id
        await db.commit()
        email = admin.email
    r = await client.get(f"/api/presse/{token}/beitraege")
    assert r.json()[0]["geprueft_von"] == "Organisation"
    assert "@" not in r.text
    r = await client.put(f"/api/presse/{token}/beitraege/{post_id}", json={"aktion": "zurueck"})
    assert r.status_code == 200 and "@" not in r.text
    # Der Admin sieht weiter, wer es war.
    async with AsyncSessionLocal() as db:
        p = await db.get(PublicTrackerPost, post_id)
        p.reviewed_by_presse_link_id = None
        p.reviewed_by_user_id = aktion.users[0]
        await db.commit()
    [z] = (await client.get(f"/api/org/aktionsseiten/{sid}/beitraege", headers=h(aktion.admin))).json()
    assert z["geprueft_von"] == email
