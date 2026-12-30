"""
Pre-populate the license cache so all tests see a valid license.

The CI LICENSE_KEY in ci.yml was issued before the Ed25519 keypair was
rotated (ef096d0). Rather than regenerate that key (requires the Lizenzmanager
macOS app), we short-circuit the middleware cache here so AsyncClient-based
tests are not affected by license validation.

This fixture does NOT affect any production code path.
"""
import time

import pytest
import app.middleware.license_guard as _lgm
from app.config import settings
from app.services import rate_limit


@pytest.fixture(autouse=True, scope="session")
def bypass_license_for_tests():
    # Der Zeitstempel muss mitgesetzt werden: `_cache_fresh()` prüft neben dem
    # Wert auch das Alter gegen `time.monotonic()`, und das ist unter Linux die
    # Zeit seit dem Boot. Ohne den Zeitstempel gilt der Cache auf jeder Maschine
    # mit mehr als einer Stunde Uptime als abgelaufen — die Middleware validiert
    # dann doch, findet keine Lizenz und beantwortet jeden schreibenden Aufruf
    # mit 402. CI-Runner sind immer frisch gestartet, dort fällt das nie auf.
    _lgm._license_valid = True
    _lgm._license_checked_at = time.monotonic()
    yield
    _lgm._license_valid = None
    _lgm._license_checked_at = 0.0


@pytest.fixture(autouse=True)
def disable_rate_limiting():
    """Rate limiting is keyed by client IP and persists across requests; disable
    it by default so unrelated auth tests don't interfere with each other.
    Tests that exercise the limiter re-enable it explicitly."""
    previous = settings.rate_limit_enabled
    settings.rate_limit_enabled = False
    rate_limit.reset()
    yield
    settings.rate_limit_enabled = previous
    rate_limit.reset()


@pytest.fixture(autouse=True)
def disable_breach_check():
    """Disable the HIBP breach check by default so tests never hit the network.
    Tests for the check itself re-enable it and mock httpx."""
    previous = settings.password_breach_check_enabled
    settings.password_breach_check_enabled = False
    yield
    settings.password_breach_check_enabled = previous


@pytest.fixture(autouse=True)
def no_geofabrik_backoff():
    """Wartezeiten zwischen den Geofabrik-Wiederholungen abschalten.

    `geofabrik._with_retry` pausiert in Produktion 1 s und 3 s zwischen den
    Versuchen. In Tests wären das pro Fehlerfall vier Sekunden Schlaf, in
    denen nichts geprüft wird. Ein Test, der genau diese Wartezeit prüft,
    setzt sie selbst wieder.
    """
    from app.services import geofabrik

    previous = geofabrik._RETRY_BACKOFF_SECONDS
    geofabrik._RETRY_BACKOFF_SECONDS = (0, 0)
    yield
    geofabrik._RETRY_BACKOFF_SECONDS = previous


@pytest.fixture(autouse=True)
def keine_link_vorschau():
    """Vorschaubilder für Link-Beiträge nicht bei YouTube oder TikTok holen.
    Tests der Vorschau schalten sie wieder an und stellen den Dienst."""
    previous = settings.link_vorschau_enabled
    settings.link_vorschau_enabled = False
    yield
    settings.link_vorschau_enabled = previous


@pytest.fixture(autouse=True)
def keine_adressen_pruefung():
    """Keine DNS-Abfragen für E-Mail-Adressen — die Tests benutzen
    `example.org` und laufen ohne Netz. Tests der Prüfung schalten sie wieder
    an und stellen den Resolver."""
    previous = settings.email_plausibility_check
    settings.email_plausibility_check = False
    yield
    settings.email_plausibility_check = previous


@pytest.fixture(autouse=True)
def leerer_overpass_cache():
    """Der Zwischenspeicher der Overpass-Abfragen lebt im Modul; ohne Leeren
    bekäme ein Test die gestellte Antwort des vorigen."""
    from app.services import overpass

    overpass.cache_leeren()
    yield
    overpass.cache_leeren()


@pytest.fixture(autouse=True)
def disable_update_check():
    """Disable the GitHub release update check so the /api/version endpoint
    never hits the network during tests."""
    previous = settings.update_check_enabled
    settings.update_check_enabled = False
    yield
    settings.update_check_enabled = previous


@pytest.fixture(autouse=True)
def keine_firmware_ablage(monkeypatch):
    """Die Firmware-Ablage der Tracker nicht aus dem Netz holen.

    `services/firmware_angebot.ablage` zeigt in der Vorgabe auf
    firmware.convoyplan.de; jedes `hallo` eines Testgeräts fragte sonst dort
    nach. Tests, die das Angebot prüfen, setzen ihre eigene Ablage ein.
    """
    from app.services import firmware_angebot

    monkeypatch.setattr(firmware_angebot, "ablage", firmware_angebot.Ablage(""))


@pytest.fixture(autouse=True)
def keine_app_fassung(monkeypatch):
    """Die Fassung der Begleit-App nicht aus dem Netz holen."""
    from app.services import app_fassung

    monkeypatch.setattr(app_fassung, "quelle", app_fassung.Quelle(""))


@pytest.fixture(autouse=True)
def keine_weiterleitung_an_den_hersteller():
    """Meldungen nicht an den zentralen Server weiterleiten.

    ``CENTRAL_URL`` zeigt in der Vorgabe auf web.convoyplan.de; jede Meldung
    eines Tests ginge sonst ins Netz, und die Hintergrundaufgabe öffnete eine
    eigene Datenbanksitzung. Tests der Weiterleitung setzen die Adresse selbst.
    """
    previous = settings.central_url
    settings.central_url = ""
    yield
    settings.central_url = previous


@pytest.fixture(autouse=True)
def hosting_erlaubt():
    """Hosting braucht eine Lizenz mit dem Modul ``hosting`` (``betriebsart.py``).
    Tests, die ``instance_mode`` auf ``hosting`` setzen, prüfen den Hosting-Server,
    nicht die Lizenz — für sie gilt die Erlaubnis. ``test_hosting_nur_mit_lizenz.py``
    setzt sie selbst."""
    from app.services import betriebsart

    vorher = betriebsart._erlaubnis
    betriebsart.setzen(betriebsart.Erlaubnis(True, "Testvorgabe"))
    yield
    betriebsart._erlaubnis = vorher


@pytest.fixture(autouse=True)
def keine_meldung_an_den_lizenzserver():
    """Nicht an lizenz.convoyplan.de melden. Tests der Meldung setzen die
    Adresse selbst und stellen den Server."""
    previous = settings.lizenzserver_url
    settings.lizenzserver_url = ""
    yield
    settings.lizenzserver_url = previous
