"""Der TLS-Modus des Proxy ist nach der Einrichtung im Portal änderbar.

Gemeldet 2026-12-07: Installiert mit ``--tls internal`` für eine Domain, die nur
im eigenen Netz auflöst, im Assistenten Let's Encrypt gewählt. Caddy lieferte
weiter das interne Zertifikat aus seinem Zwischenspeicher aus — bis der
Container beim nächsten Update neu erstellt wurde: kein Zertifikat, kein
Portal. Korrigieren ging nur per SQL, eine Handänderung an der Caddyfile
überschrieb die nächste Reparatur.

Die Zusagen:

- Der Modus lässt sich setzen; Datenbank und Datei folgen, Caddy lädt neu.
- Übernimmt Caddy nicht, ändert sich **nichts** — weder die Datenbank noch
  die Datei noch ein vorhandenes Zertifikat.
- Die Anzeige sagt, was Caddy *ausliefert*, und warnt, wenn das nicht zum
  eingestellten Modus passt (der gemeldete Fall, vor dem Update erkennbar).
- Eine von Hand geänderte Datei und ein Widerspruch zum Installer werden
  genannt.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import delete, select

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.settings import SystemSetting
from app.services import caddy_config, proxy_tls
from tests.aktionsseite_fixtures import client  # noqa: F401
from tests.test_org_plan_grenzen import _h, org, reset_db_engine  # noqa: F401

DOMAIN = "beta.intern.example"
SETUP_KEYS = ("domain", "tls_mode", "acme_email")


# ── Hilfen ───────────────────────────────────────────────────────────────


def _paar(aussteller: str = "Test CA", cn: str = DOMAIN):
    key = ec.generate_private_key(ec.SECP256R1())
    jetzt = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, aussteller)]))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(jetzt - timedelta(days=1))
        .not_valid_after(jetzt + timedelta(days=30))
        .sign(key, hashes.SHA256())
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM).decode()
    key_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    return cert, cert_pem, key_pem


@pytest.fixture
def certs(tmp_path, monkeypatch):
    monkeypatch.setattr(caddy_config, "CERTS_DIR", tmp_path)
    monkeypatch.setattr(caddy_config, "CADDYFILE_PATH", tmp_path / "Caddyfile")
    return tmp_path


@pytest.fixture
async def setup_werte():
    """Domain und TLS-Modus wie nach der Ersteinrichtung; danach der alte Stand."""
    async with AsyncSessionLocal() as db:
        alt = {r.key: r.value for r in (await db.scalars(
            select(SystemSetting).where(SystemSetting.key.in_(SETUP_KEYS))
        ))}

    async def setzen(tls_mode: str | None = "letsencrypt"):
        async with AsyncSessionLocal() as db:
            await db.execute(delete(SystemSetting).where(SystemSetting.key.in_(SETUP_KEYS)))
            werte = {"domain": DOMAIN, "acme_email": "it@example.org"}
            if tls_mode is not None:
                werte["tls_mode"] = tls_mode
            db.add_all([SystemSetting(key=k, value=v) for k, v in werte.items()])
            await db.commit()

    yield setzen
    async with AsyncSessionLocal() as db:
        await db.execute(delete(SystemSetting).where(SystemSetting.key.in_(SETUP_KEYS)))
        db.add_all([SystemSetting(key=k, value=v) for k, v in alt.items()])
        await db.commit()


async def _db_modus() -> str | None:
    async with AsyncSessionLocal() as db:
        return await db.scalar(select(SystemSetting.value).where(SystemSetting.key == "tls_mode"))


def _caddy(laedt: bool = True, ausgeliefert=None):
    """Caddys Admin-API und den TLS-Port stellen."""
    return (
        patch.object(caddy_config, "reload_caddy", AsyncMock(return_value=laedt)),
        patch.object(proxy_tls, "ausgeliefertes_zertifikat", AsyncMock(return_value=ausgeliefert)),
    )


INTERN_AUSGELIEFERT = proxy_tls.Ausgeliefert(
    aussteller="Caddy Local Authority - ECC Intermediate", gueltig_bis="2026-12-08T00:00:00+00:00", intern=True,
)


# ── Regeln ohne Datenbank ────────────────────────────────────────────────


@pytest.mark.parametrize("modus,erwartet", [
    ("letsencrypt", "letsencrypt"), ("internal", "internal"), ("custom", "custom"),
])
def test_der_modus_einer_erzeugten_datei_wird_erkannt(modus, erwartet):
    text = caddy_config.generate_caddyfile(DOMAIN, modus, "a@b.de")
    assert proxy_tls.modus_aus_caddyfile(text) == erwartet


def test_die_gemeldete_datei_mit_leerer_tls_zeile_ist_lets_encrypt():
    assert proxy_tls.modus_aus_caddyfile(f"{DOMAIN} {{\n    \n\n    header {{\n") == "letsencrypt"


def test_auto_und_leer_heissen_lets_encrypt():
    assert proxy_tls.modus_normalisieren("auto") == "letsencrypt"
    assert proxy_tls.modus_normalisieren("") == "letsencrypt"
    assert proxy_tls.modus_normalisieren(None) == "letsencrypt"


def test_zertifikat_der_internen_ca_wird_erkannt():
    cert, _, _ = _paar(aussteller="Caddy Local Authority - ECC Intermediate")
    a = proxy_tls.zertifikat_beschreiben(cert.public_bytes(serialization.Encoding.DER))
    assert a.intern is True
    cert, _, _ = _paar(aussteller="R11")
    assert proxy_tls.zertifikat_beschreiben(cert.public_bytes(serialization.Encoding.DER)).intern is False


def test_fremder_schluessel_wird_abgelehnt():
    _, cert_pem, _ = _paar()
    _, _, fremder = _paar()
    with pytest.raises(proxy_tls.Abgelehnt, match="nicht zusammen"):
        proxy_tls.zertifikat_pruefen(cert_pem, fremder)


def _befund(**kw):
    basis = dict(domain=DOMAIN, modus="letsencrypt", datei_modus="letsencrypt", installer="",
                 eigenes_zertifikat=False, ausgeliefert=None)
    return proxy_tls.TlsBefund(**{**basis, **kw})


def test_der_gemeldete_fall_ist_vor_dem_update_sichtbar():
    """Eingestellt Let's Encrypt, ausgeliefert die interne CA: der Zustand, der
    erst beim Neustart des Proxy zum Ausfall wird."""
    hinweise = _befund(ausgeliefert=INTERN_AUSGELIEFERT).hinweise
    assert any("nächsten Neustart" in h for h in hinweise)


def test_widerspruch_zum_installer_wird_genannt():
    assert any("CADDY_TLS_MODE=internal" in h for h in _befund(installer="internal").hinweise)
    assert _befund(installer="internal", modus="internal", datei_modus="internal").hinweise == []


def test_von_hand_geaenderte_datei_wird_genannt():
    """Der Workaround aus der Meldung: `tls internal` von Hand eingefügt."""
    assert any("von Hand" in h for h in _befund(datei_modus="internal").hinweise)


def test_alles_stimmig_ergibt_keinen_hinweis():
    assert _befund().hinweise == []


async def test_das_ausgelieferte_zertifikat_kommt_vom_tls_port(tmp_path, monkeypatch):
    """Gegen einen echten TLS-Server, nicht gestellt: SNI ist die Domain."""
    import asyncio
    import ssl

    cert, cert_pem, key_pem = _paar(aussteller="Caddy Local Authority - ECC Intermediate")
    (tmp_path / "c.pem").write_text(cert_pem)
    (tmp_path / "k.pem").write_text(key_pem)
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(tmp_path / "c.pem", tmp_path / "k.pem")
    gesehen: list[str | None] = []
    ctx.sni_callback = lambda sock, name, _ctx: gesehen.append(name)

    async def bedienen(reader, writer):
        writer.close()

    server = await asyncio.start_server(bedienen, "127.0.0.1", 0, ssl=ctx)
    port = server.sockets[0].getsockname()[1]
    monkeypatch.setattr(settings, "caddy_admin_url", "http://127.0.0.1:2019")
    monkeypatch.setattr(proxy_tls, "TLS_PORT", port)
    try:
        a = await proxy_tls.ausgeliefertes_zertifikat(DOMAIN)
    finally:
        server.close()
        await server.wait_closed()
    assert gesehen == [DOMAIN]
    assert a is not None and a.intern is True
    assert a.gueltig_bis == cert.not_valid_after_utc.isoformat()


async def test_ohne_erreichbaren_proxy_ist_das_zertifikat_unbekannt(monkeypatch):
    monkeypatch.setattr(settings, "caddy_admin_url", "http://127.0.0.1:2019")
    monkeypatch.setattr(proxy_tls, "TLS_PORT", 1)
    assert await proxy_tls.ausgeliefertes_zertifikat(DOMAIN) is None


# ── Setzen ───────────────────────────────────────────────────────────────


async def test_auf_interne_ca_wechseln(certs, setup_werte):
    await setup_werte("letsencrypt")
    reload, live = _caddy()
    async with AsyncSessionLocal() as db:
        with reload as r, live:
            ergebnis = await proxy_tls.setzen(db, "internal")
    assert ergebnis.dauerhaft is True
    assert await _db_modus() == "internal"
    datei = (certs / "Caddyfile").read_text()
    assert "tls internal" in datei
    assert r.await_args.args[0] == datei


async def test_ohne_uebernahme_durch_caddy_aendert_sich_nichts(certs, setup_werte):
    await setup_werte("letsencrypt")
    (certs / "Caddyfile").write_text("ALT")
    reload, live = _caddy(laedt=False)
    async with AsyncSessionLocal() as db:
        with reload, live, pytest.raises(proxy_tls.Abgelehnt, match="nichts"):
            await proxy_tls.setzen(db, "internal")
    assert await _db_modus() == "letsencrypt"
    assert (certs / "Caddyfile").read_text() == "ALT"


async def test_abgelehntes_neues_zertifikat_laesst_das_alte_liegen(certs, setup_werte):
    await setup_werte("custom")
    _, alt_cert, alt_key = _paar()
    (certs / "cert.pem").write_text(alt_cert)
    (certs / "key.pem").write_text(alt_key)
    _, neu_cert, neu_key = _paar()
    reload, live = _caddy(laedt=False)
    async with AsyncSessionLocal() as db:
        with reload, live, pytest.raises(proxy_tls.Abgelehnt):
            await proxy_tls.setzen(db, "custom", neu_cert, neu_key)
    assert (certs / "cert.pem").read_text() == alt_cert
    assert (certs / "key.pem").read_text() == alt_key


async def test_eigenes_zertifikat_wird_abgelegt(certs, setup_werte):
    await setup_werte("letsencrypt")
    _, cert_pem, key_pem = _paar()
    reload, live = _caddy()
    async with AsyncSessionLocal() as db:
        with reload, live:
            await proxy_tls.setzen(db, "custom", cert_pem, key_pem)
    assert (certs / "cert.pem").read_text() == cert_pem
    assert (certs / "key.pem").stat().st_mode & 0o777 == 0o600
    assert "tls /certs/cert.pem /certs/key.pem" in (certs / "Caddyfile").read_text()
    assert await _db_modus() == "custom"


async def test_eigenes_zertifikat_ohne_paar_braucht_ein_vorhandenes(certs, setup_werte):
    await setup_werte("letsencrypt")
    reload, live = _caddy()
    async with AsyncSessionLocal() as db:
        with reload as r, live, pytest.raises(proxy_tls.Abgelehnt, match="angeben"):
            await proxy_tls.setzen(db, "custom")
    r.assert_not_awaited()


async def test_ohne_ersteinrichtung_gibt_es_nichts_zu_setzen(certs):
    async with AsyncSessionLocal() as db:
        with patch.object(caddy_config, "_persisted_setup_values", AsyncMock(return_value=None)):
            with pytest.raises(proxy_tls.Abgelehnt, match="Ersteinrichtung"):
                await proxy_tls.setzen(db, "internal")


async def test_die_reparatur_behaelt_den_gesetzten_modus(certs, setup_werte):
    """Der Kern der Meldung: Was hier gesetzt wird, überlebt jedes Neuschreiben."""
    await setup_werte("letsencrypt")
    reload, live = _caddy()
    async with AsyncSessionLocal() as db:
        with reload, live:
            await proxy_tls.setzen(db, "internal")
            with patch.object(caddy_config, "mcp_routes_live", AsyncMock(return_value=True)):
                await caddy_config.repair_mcp_routes(db)
    assert "tls internal" in (certs / "Caddyfile").read_text()


# ── Durch die App ────────────────────────────────────────────────────────


async def test_stand_und_wechsel_ueber_das_portal(org, client, certs, setup_werte, monkeypatch):
    await setup_werte("letsencrypt")
    monkeypatch.setattr(settings, "setup_tls_mode", "internal")
    (certs / "Caddyfile").write_text(caddy_config.generate_caddyfile(DOMAIN, "letsencrypt", "a@b.de"))

    reload, live = _caddy(ausgeliefert=INTERN_AUSGELIEFERT)
    with reload, live:
        r = await client.get("/api/admin/proxy/tls", headers=_h(org.chef))
        assert r.status_code == 200, r.text
        stand = r.json()
        assert stand["modus"] == "letsencrypt"
        assert stand["installer_modus"] == "internal"
        assert stand["ausgeliefert"]["intern"] is True
        assert len(stand["hinweise"]) == 2

        r = await client.put("/api/admin/proxy/tls", json={"modus": "internal"}, headers=_h(org.chef))
        assert r.status_code == 200, r.text
        stand = r.json()
    assert stand["modus"] == "internal"
    assert stand["datei_modus"] == "internal"
    assert stand["dauerhaft"] is True
    assert stand["hinweise"] == []

    async with AsyncSessionLocal() as db:
        eintrag = await db.scalar(
            select(AuditLog).where(AuditLog.action == "admin.proxy.tls_mode")
            .order_by(AuditLog.created_at.desc()).limit(1)
        )
    assert eintrag.detail["vorher"] == "letsencrypt"
    assert eintrag.detail["gewuenscht"] == "internal"


async def test_schluessel_geht_nicht_ins_audit_log(org, client, certs, setup_werte):
    await setup_werte("letsencrypt")
    _, cert_pem, key_pem = _paar()
    reload, live = _caddy()
    with reload, live:
        r = await client.put(
            "/api/admin/proxy/tls",
            json={"modus": "custom", "cert_pem": cert_pem, "key_pem": key_pem},
            headers=_h(org.chef),
        )
    assert r.status_code == 200, r.text
    async with AsyncSessionLocal() as db:
        eintrag = await db.scalar(
            select(AuditLog).where(AuditLog.action == "admin.proxy.tls_mode")
            .order_by(AuditLog.created_at.desc()).limit(1)
        )
    assert "PRIVATE KEY" not in str(eintrag.detail)
    assert eintrag.detail["neues_zertifikat"] is True


async def test_ablehnung_kommt_als_satz(org, client, certs, setup_werte):
    await setup_werte("letsencrypt")
    reload, live = _caddy(laedt=False)
    with reload, live:
        r = await client.put("/api/admin/proxy/tls", json={"modus": "internal"}, headers=_h(org.chef))
    assert r.status_code == 422
    assert "Geändert wurde nichts" in r.json()["detail"]


async def test_nur_fuer_superadmins(org, client):
    assert (await client.get("/api/admin/proxy/tls", headers=_h(org.admin))).status_code == 403
    assert (await client.put(
        "/api/admin/proxy/tls", json={"modus": "internal"}, headers=_h(org.admin)
    )).status_code == 403
    assert (await client.get("/api/admin/proxy/tls")).status_code in (401, 403)
