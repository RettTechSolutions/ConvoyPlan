"""Weitere Namen der Instanz (``ADDITIONAL_HOSTS``).

Caddy kannte nur die Domain. Unter jedem anderen Namen — IP-Adresse, ``.local``,
zweiter DNS-Eintrag — fand er keine Site und kein Zertifikat, und der Browser
brach im TLS-Handshake ab. Jetzt bekommt jeder weitere Name einen Site-Block mit
denselben Routen und Kopfzeilen; IPs und lokale Namen mit Caddys eigener CA.

Dieselbe Regel steht zweimal: ``services/caddy_config.py`` (nach dem Setup) und
``caddy/entrypoint.sh`` (davor). ``test_entrypoint_und_backend_bauen_dasselbe``
hält beide deckungsgleich.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.config import settings
from app.services import caddy_config
from app.services.caddy_config import (
    default_sni,
    generate_caddyfile,
    host_gueltig,
    ist_lokal,
    zusatz_aus_caddyfile,
    zusatz_hosts,
)

ENTRYPOINT = Path(__file__).resolve().parents[2] / "caddy" / "entrypoint.sh"


def _sites(caddyfile: str) -> list[str]:
    return [z[:-2] for z in caddyfile.splitlines() if re.match(r"^[^\s#{}][^{]* \{$", z)]


def _tls_von(caddyfile: str, site: str) -> str:
    zeilen = caddyfile.splitlines()
    start = zeilen.index(f"{site} {{")
    for zeile in zeilen[start + 1:]:
        if zeile.startswith("}"):
            return ""
        if re.match(r"^\s+tls( |$)", zeile):
            return zeile.strip()
    return ""


# ── Eingabe ──────────────────────────────────────────────────────────────


def test_liste_wird_normalisiert():
    assert zusatz_hosts("192.168.1.10, ConvoyPlan.LOCAL  alias.example.de.,convoyplan.local") == [
        "192.168.1.10", "convoyplan.local", "alias.example.de",
    ]
    assert zusatz_hosts("") == []
    assert zusatz_hosts("  , ") == []


@pytest.mark.parametrize("eintrag", [
    "bad_host", "192.168.1.300", "10.0.5", "https://x.de", "x.de/pfad",
    'a.de"', "a.de;b", "-a.de", "a-.de", "a..de", "[::1]", "x" * 64 + ".de",
])
def test_ungueltiges_faellt_heraus(eintrag, caplog):
    """Der Name landet unverändert im Caddyfile — alles außer IPv4 und einem
    sauberen Hostnamen könnte die Datei brechen oder erweitern."""
    assert not host_gueltig(eintrag)
    assert zusatz_hosts(f"{eintrag} ok.lan") == ["ok.lan"]
    assert "ignoriert" in caplog.text


@pytest.mark.parametrize("host,lokal", [
    ("192.168.1.10", True),
    ("convoyplan.local", True),
    ("convoy.lan", True),
    ("server", True),
    ("x.home.arpa", True),
    ("x.internal", True),
    ("alias.example.de", False),
    ("localhost.example.de", False),
])
def test_lokale_namen_erkennen(host, lokal):
    assert ist_lokal(host) is lokal


def test_default_sni_ist_die_erste_ip():
    assert default_sni(["a.local", "10.0.0.1", "10.0.0.2"]) == "10.0.0.1"
    assert default_sni(["a.local"]) == ""


# ── Caddyfile ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("modus", ["auto", "internal", "custom"])
def test_ohne_zusatznamen_unveraendert(modus, monkeypatch):
    monkeypatch.setattr(settings, "additional_hosts", "")
    cf = generate_caddyfile("convoy.example.de", modus, "a@b.de")
    assert _sites(cf) == ["convoy.example.de"]
    assert "default_sni" not in cf
    assert zusatz_aus_caddyfile(cf) == []


def test_gemischte_liste_bei_lets_encrypt():
    cf = generate_caddyfile(
        "convoy.example.de", "auto", "a@b.de",
        ["192.168.1.10", "convoyplan.local", "alias.example.de"],
    )
    assert _sites(cf) == [
        "convoy.example.de", "alias.example.de", "192.168.1.10, convoyplan.local",
    ]
    # Öffentlich: wie die Domain (Let's Encrypt, keine tls-Zeile).
    assert _tls_von(cf, "alias.example.de") == ""
    # Lokal: dafür stellt keine öffentliche CA aus.
    assert _tls_von(cf, "192.168.1.10, convoyplan.local") == "tls internal"
    assert re.search(r"^\s+default_sni 192\.168\.1\.10$", cf, re.M)
    # Jeder Block kann alles, was die Domain kann.
    assert cf.count("handle /.well-known/oauth-*") == 3
    assert cf.count("X-Content-Type-Options") == 3
    assert cf.count("wss://convoyplan.local") == 3
    assert caddy_config.has_mcp_routes(cf) and caddy_config.has_security_headers(cf)


def test_interne_ca_gilt_auch_fuer_oeffentliche_zusatznamen():
    cf = generate_caddyfile("convoy.intern", "internal", "a@b.de", ["zweit.example.de"])
    assert _tls_von(cf, "zweit.example.de") == "tls internal"


def test_eigenes_zertifikat_nur_fuer_oeffentliche_zusatznamen():
    cf = generate_caddyfile("convoy.example.de", "custom", "a@b.de", ["www.example.de", "server"])
    assert _tls_von(cf, "www.example.de") == "tls /certs/cert.pem /certs/key.pem"
    assert _tls_von(cf, "server") == "tls internal"


def test_die_domain_selbst_bekommt_keinen_zweiten_block():
    """Caddy lehnt eine Datei ab, in der eine Adresse zweimal vorkommt."""
    cf = generate_caddyfile("convoy.example.de", "auto", "a@b.de", ["convoy.example.de", "x.local"])
    assert _sites(cf) == ["convoy.example.de", "x.local"]


def test_ohne_angabe_aus_der_umgebung(monkeypatch):
    """Setup-Assistent und „Proxy reparieren" rufen ohne Liste auf — sie dürfen
    die weiteren Namen nicht verlieren."""
    monkeypatch.setattr(settings, "additional_hosts", "10.0.0.5")
    cf = generate_caddyfile("convoy.example.de", "auto", "a@b.de")
    assert "10.0.0.5" in _sites(cf)
    assert zusatz_aus_caddyfile(cf) == ["10.0.0.5"]


@pytest.mark.skipif(not ENTRYPOINT.is_file(), reason="caddy/entrypoint.sh nicht im Baum")
@pytest.mark.skipif(os.path.exists("/certs/Caddyfile"), reason="/certs/Caddyfile vorhanden")
@pytest.mark.parametrize("modus", ["auto", "internal"])
def test_entrypoint_und_backend_bauen_dasselbe(modus, tmp_path):
    """Zwei Umsetzungen derselben Regel: vor dem Setup baut der Entrypoint,
    danach das Backend. Verglichen wird das Gerüst — Sites, tls, default_sni."""
    zusatz = "192.168.1.10, ConvoyPlan.local alias.example.de bad_host server 10.0.0.300"
    attrappe = tmp_path / "bin" / "caddy"
    attrappe.parent.mkdir()
    attrappe.write_text('#!/bin/sh\ncp /tmp/Caddyfile "$ERGEBNIS"\n')
    attrappe.chmod(0o755)
    ergebnis = tmp_path / "Caddyfile"
    env = {
        "PATH": f"{attrappe.parent}:/usr/bin:/bin",
        "ERGEBNIS": str(ergebnis),
        "DOMAIN": "convoy.example.de",
        "ADDITIONAL_HOSTS": zusatz,
    }
    if modus == "internal":
        env["CADDY_TLS_MODE"] = "internal"
    subprocess.run(["sh", str(ENTRYPOINT)], env=env, check=True, capture_output=True)

    def geruest(cf: str) -> list[str]:
        return [
            z.strip() for z in cf.splitlines()
            if re.match(r"^[^\s#{}][^{]* \{$", z)
            or re.match(r"^\s+(tls|default_sni)( |$)", z)
            or z.startswith("# ADDITIONAL_HOSTS:")
        ]

    aus_dem_backend = generate_caddyfile("convoy.example.de", modus, "a@b.de", zusatz_hosts(zusatz))
    assert geruest(ergebnis.read_text()) == geruest(aus_dem_backend)


# ── Hinterlegte Caddyfile ────────────────────────────────────────────────


@pytest.fixture
def hinterlegt(tmp_path, monkeypatch):
    caddyfile = tmp_path / "Caddyfile"
    monkeypatch.setattr(caddy_config, "CADDYFILE_PATH", caddyfile)
    monkeypatch.setattr(
        caddy_config, "_persisted_setup_values",
        AsyncMock(return_value=("convoy.example.de", "auto", "a@b.de")),
    )
    reload = AsyncMock(return_value=True)
    monkeypatch.setattr(caddy_config, "reload_caddy", reload)
    return caddyfile, reload


async def test_nachgetragener_name_kommt_beim_start_an(hinterlegt, monkeypatch):
    """Die Caddyfile entsteht einmal beim Setup; ADDITIONAL_HOSTS steht in der
    .env und kommt oft erst später dazu."""
    caddyfile, reload = hinterlegt
    monkeypatch.setattr(settings, "additional_hosts", "")
    caddyfile.write_text(generate_caddyfile("convoy.example.de", "auto", "a@b.de"))

    monkeypatch.setattr(settings, "additional_hosts", "192.168.1.10")
    assert await caddy_config.ensure_caddyfile_current(MagicMock()) is True
    assert "192.168.1.10" in _sites(caddyfile.read_text())
    reload.assert_awaited_once()


async def test_entfernter_name_verschwindet(hinterlegt, monkeypatch):
    caddyfile, _ = hinterlegt
    caddyfile.write_text(generate_caddyfile("convoy.example.de", "auto", "a@b.de", ["x.local"]))

    monkeypatch.setattr(settings, "additional_hosts", "")
    assert await caddy_config.ensure_caddyfile_current(MagicMock()) is True
    assert _sites(caddyfile.read_text()) == ["convoy.example.de"]


async def test_gleiche_namen_lassen_die_datei_stehen(hinterlegt, monkeypatch):
    caddyfile, reload = hinterlegt
    monkeypatch.setattr(settings, "additional_hosts", "x.local, convoy.example.de")
    caddyfile.write_text(generate_caddyfile("convoy.example.de", "auto", "a@b.de"))
    vorher = caddyfile.read_text()

    assert await caddy_config.ensure_caddyfile_current(MagicMock()) is False
    assert caddyfile.read_text() == vorher
    reload.assert_not_awaited()


# ── TLS-Modus aus der Datei (Portal, System → HTTPS-Zertifikat) ──────────


@pytest.mark.parametrize("modus,erwartet", [
    ("letsencrypt", "letsencrypt"), ("internal", "internal"), ("custom", "custom"),
])
def test_der_modus_ist_der_der_domain_nicht_der_zusatznamen(modus, erwartet):
    """Lokale Zusatznamen tragen immer `tls internal`. Las die Anzeige die
    ganze Datei, stand bei Let's Encrypt „interne CA" als eingestellt da."""
    from app.services import proxy_tls

    text = generate_caddyfile("convoy.example.de", modus, "a@b.de", ["192.168.1.10", "alias.example.de"])
    assert proxy_tls.modus_aus_caddyfile(text) == erwartet


@pytest.mark.skipif(not ENTRYPOINT.is_file(), reason="caddy/entrypoint.sh nicht im Baum")
def test_entrypoint_warnt_trotz_lokaler_zusatznamen(tmp_path):
    """CADDY_TLS_MODE=internal, Domain mit Let's Encrypt: die Warnung des
    Entrypoints darf nicht am `tls internal` eines Zusatzblocks hängen bleiben."""
    hinterlegt = tmp_path / "Caddyfile"
    hinterlegt.write_text(generate_caddyfile("convoy.example.de", "auto", "a@b.de", ["192.168.1.10"]))
    attrappe = tmp_path / "bin" / "caddy"
    attrappe.parent.mkdir()
    attrappe.write_text("#!/bin/sh\nexit 0\n")
    attrappe.chmod(0o755)
    lauf = subprocess.run(
        ["sh", str(ENTRYPOINT)],
        env={
            "PATH": f"{attrappe.parent}:/usr/bin:/bin",
            "CADDY_PERSISTED_CADDYFILE": str(hinterlegt),
            "CADDY_TLS_MODE": "internal",
        },
        capture_output=True, text=True, check=True,
    )
    assert "CADDY_TLS_MODE=internal" in lauf.stderr


# ── CORS ─────────────────────────────────────────────────────────────────


def test_cors_nimmt_die_weiteren_namen_auf(monkeypatch):
    from app import main

    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "cors_origins", "")
    monkeypatch.setattr(settings, "app_base_url", "https://convoy.example.de")
    monkeypatch.setattr(settings, "additional_hosts", "192.168.1.10 convoy.example.de")
    assert main._resolve_cors_origins() == ["https://convoy.example.de", "https://192.168.1.10"]

    # Eine ausdrückliche Liste gewinnt weiter.
    monkeypatch.setattr(settings, "cors_origins", "https://a.de")
    assert main._resolve_cors_origins() == ["https://a.de"]
