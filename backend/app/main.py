import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from app.api import docs_ui
from app.services import instanz_identitaet
from app.api.routes import (
    auth, convoys, vehicles, routing, organizations,
    tracking, weather, overpass, status, users, leitstellen, traffic, geocoding,
)
from app.api.routes import org_branding as org_branding_router
from app.api.routes import marschbefehl_vorlage as marschbefehl_vorlage_router
from app.api.routes import passkeys as passkeys_router
from app.api.routes import app_oauth as app_oauth_router
from app.api.routes import org_leitstellen as org_leitstellen_router
from app.api.routes import leitstellen_zentrale as leitstellen_zentrale_router
from app.api.routes import datenbezug as datenbezug_router
from app.api.routes import sicherung_verwaltung as sicherung_verwaltung_router
from app.api.routes import datenstaende as datenstaende_router
from app.api.routes import funktionen as funktionen_router
from app.api.routes import proxy_tls as proxy_tls_router
from app.api.routes import rastplaetze as rastplaetze_router
from app.api.routes import admin as admin_router
from app.api.routes import branding as branding_router
from app.api.routes import email_template as email_template_router
from app.api.routes import feedback as feedback_router
from app.api.routes import license as license_router
from app.api.routes import region as region_router
from app.api.routes import setup as setup_router
from app.api.routes import tiles as tiles_router
from app.api.routes import share_links as share_links_router
from app.api.routes import system_metrics as system_metrics_router
from app.api.routes import track as track_router
from app.api.routes import mcp_consent as mcp_consent_router
from app.api.routes import org_mcp as org_mcp_router
from app.api.routes import org_wiederherstellung as org_wiederherstellung_router
from app.api.routes import org_plans as org_plans_router
from app.api.routes import org_module as org_module_router
from app.api.routes import fahrt as fahrt_router
from app.api.routes import geplante_teilung as geplante_teilung_router
from app.api.routes import konvoi_teilen as konvoi_teilen_router
from app.api.routes import ueberfahrten as ueberfahrten_router
from app.api.routes import verbindung as verbindung_router
from app.api.routes import kartengebiet as kartengebiet_router
from app.api.routes import aktionsseite as aktionsseite_router
from app.api.routes import aktionsseite_bilanz as aktionsseite_bilanz_router
from app.api.routes import aktionsseite_telegram as aktionsseite_telegram_router
from app.api.routes import aktionsseite_presse as aktionsseite_presse_router
from app.api.routes import aktionsseite_foto_link as aktionsseite_foto_link_router
from app.api.routes import aktionsseite_whatsapp as aktionsseite_whatsapp_router
from app.api.routes import geraete as geraete_router
from app.api.routes import public_meta as public_meta_router
from app.api.routes import version as version_router
from app.config import settings
from app.services import knoten
from app.middleware.activity import ActivityMiddleware
from app.mcp import mount as mcp_mount
from app.middleware.license_guard import LicenseGuardMiddleware

logger = logging.getLogger(__name__)

_INSECURE_JWT_SECRETS = {"", "changeme-in-production", "change-me-generate-a-real-secret"}
_DEV_ENVS = {"dev", "development", "local", "test", "testing"}
# Tokens are symmetric (HMAC), so the verification key is the signing key. Any
# other family would either not verify against JWT_SECRET at all, or — for
# "none" — accept unsigned tokens, letting anyone mint `is_superadmin: true`.
_ALLOWED_JWT_ALGORITHMS = {"HS256", "HS384", "HS512"}

_API_DESCRIPTION = """
REST-API für **ConvoyPlan** — Planung, Routing und Live-Tracking von Marschkolonnen.

Die meisten Endpunkte sind organisationsbezogen und erfordern einen
**Bearer-Token** (JWT), den du über `POST /api/auth/login` erhältst. Klicke in
Swagger UI oben rechts auf **Authorize** und füge den Token ein, um die
geschützten Endpunkte direkt auszuprobieren.

Alternativ akzeptieren organisationsbezogene Endpunkte einen **API-Key** per
Header `X-API-Key`. API-Keys werden im Superadmin-Portal je Organisation
erstellt, besitzen eine feste Rolle und sind für den programmatischen Zugriff
durch Fremdsysteme gedacht.

Für Monitoring gibt es zusätzlich **System-API-Keys** (Geltungsbereich *System*):
Sie gehören keiner Organisation und öffnen ausschließlich die lesenden Endpunkte
der Systemübersicht unter `/api/admin/system`. Beide Key-Arten sind strikt
getrennt — ein Org-Key erreicht die Systemkennzahlen nicht, ein System-Key keine
Organisationsdaten.

Ohne gültigen Lizenzschlüssel läuft die API im **Demo-Modus**: lesende Zugriffe
(GET) sind erlaubt, schreibende Zugriffe (POST/PUT/PATCH/DELETE) auf geschützte
Endpunkte antworten mit HTTP `402`.
""".strip()

# Tag-Metadaten: liefert Swagger/ReDoc saubere, gruppierte Abschnitte mit
# Beschreibungen. Die Reihenfolge hier bestimmt die Reihenfolge in der UI.
_TAGS_METADATA = [
    {"name": "auth", "description": "Login, MFA (TOTP), Passwortverwaltung und Token-Ausgabe."},
    {"name": "setup", "description": "Erstmalige Einrichtung der Instanz (Admin-Konto, Basisdaten)."},
    {"name": "license", "description": "Lizenzschlüssel hinterlegen, prüfen und Demo-Status abfragen."},
    {"name": "organizations", "description": "Organisationen (Mandanten) verwalten und Mitgliedschaften pflegen."},
    {"name": "users", "description": "Benutzerkonten innerhalb einer Organisation verwalten."},
    {"name": "convoys", "description": "Marschkolonnen anlegen, bearbeiten, Fahrzeuge und Wegpunkte zuordnen."},
    {"name": "vehicles", "description": "Fahrzeugstammdaten der Organisation verwalten."},
    {"name": "routing", "description": "Routen berechnen und optimieren (GraphHopper-Anbindung)."},
    {"name": "tracking", "description": "GPS-Positionen erfassen und abrufen."},
    {"name": "track", "description": "Live-Tracking inkl. WebSocket-Stream für Echtzeit-Updates."},
    {"name": "share-links", "description": "Öffentliche Freigabe-Links für Kolonnen erstellen und verwalten."},
    {"name": "leitstellen", "description": "Leitstellen/Dispositionszentren verwalten."},
    {"name": "weather", "description": "Wetterdaten entlang der Route abrufen."},
    {"name": "overpass", "description": "OpenStreetMap-/Overpass-Abfragen für Kartendaten."},
    {"name": "traffic", "description": "Live-Verkehrslage (HERE/TomTom) — aktiv bei gesetztem API-Key."},
    {"name": "branding", "description": "Organisationsspezifisches Branding (Logo, Farben) anpassen."},
    {"name": "email-template", "description": "E-Mail-Vorlagen verwalten (Admin)."},
    {"name": "admin", "description": "Administrative Endpunkte für Superadmins."},
    {"name": "status", "description": "System- und Gesundheitsstatus der Instanz."},
    {
        "name": "system-metrics",
        "description": (
            "Systemübersicht: Live-Zustand von Hardware und Containern, historische "
            "Kennzahlen (bis zu einem Jahr und mehr) sowie Monatsberichte als JSON, CSV "
            "oder PDF. Lesend erreichbar mit Superadmin-Token oder System-API-Key; das "
            "Auslösen einer Stichprobe bleibt Superadmins vorbehalten."
        ),
    },
    {"name": "version", "description": "Versions- und Build-Informationen."},
]


def _verify_security_config() -> None:
    """Fail-closed: refuse to start in production with a weak JWT secret.

    Generate a strong value with `openssl rand -hex 32` and set JWT_SECRET.
    Relax for local work with APP_ENV=development.
    """
    # Checked in every environment, development included: `alg=none` disables
    # signature verification outright, so there is no setup in which it is the
    # right value — an attacker could then self-sign `is_superadmin: true`.
    if settings.jwt_algorithm.upper() not in _ALLOWED_JWT_ALGORITHMS:
        raise RuntimeError(
            f"Unsupported JWT_ALGORITHM {settings.jwt_algorithm!r}: ConvoyPlan signs "
            f"tokens with a shared secret, so only {sorted(_ALLOWED_JWT_ALGORITHMS)} "
            "are accepted. Leave it unset to use the default (HS256)."
        )
    if settings.app_env.lower() in _DEV_ENVS:
        return
    secret = settings.jwt_secret
    if secret in _INSECURE_JWT_SECRETS or len(secret) < 32:
        raise RuntimeError(
            "Insecure JWT_SECRET in production: set a strong secret of at least "
            "32 characters (e.g. `openssl rand -hex 32`) via the JWT_SECRET "
            "environment variable, or set APP_ENV=development for local use."
        )
    if not settings.mfa_encryption_key.strip():
        logger.warning(
            "MFA_ENCRYPTION_KEY is not set. MFA secrets are encrypted using a key "
            "derived from JWT_SECRET, which means rotating JWT_SECRET will invalidate "
            "all existing MFA enrolments. Set MFA_ENCRYPTION_KEY to an independent "
            "Fernet key (generate with: python -c \"from cryptography.fernet import Fernet; "
            "print(Fernet.generate_key().decode())\") to decouple the two secrets."
        )


async def _gruppen_laden() -> None:
    """Welche Gruppe zu welchem Stamm gehört, steht im Speicher (services/gruppen.py)."""
    from app.database import get_db_session
    from app.services import gruppen

    try:
        async with get_db_session() as db:
            await gruppen.laden(db)
    except Exception:
        # Kein Grund, den Start zu verweigern: die Abfragen je Frame tragen den Stamm nach.
        logger.warning("Gruppen geteilter Konvois nicht geladen", exc_info=True)


async def _heal_caddy_config() -> None:
    """Bring an already-installed instance up to the current proxy baseline.

    The setup wizard writes /certs/Caddyfile once and Caddy prefers it over its
    env-var fallback forever after, so an install predating a change would keep
    serving the old routing no matter how often the images are updated.
    Checking (and regenerating) it on boot is what actually delivers such
    changes to those deployments — first the hardening headers, now also the
    MCP/OAuth routes at the site root.
    """
    from app.database import get_db_session
    from app.services.caddy_config import ensure_caddyfile_current

    try:
        async with get_db_session() as db:
            await ensure_caddyfile_current(db)
    except Exception:
        # Never block startup on this — the DB may still be warming up, and an
        # unhardened proxy is strictly better than a backend that will not boot.
        logger.warning("Caddy security-header self-check skipped", exc_info=True)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    _verify_security_config()
    await _heal_caddy_config()
    await _gruppen_laden()
    # Update-Benachrichtigung (Modus "notify"): prüft periodisch, ob im
    # aktiven Kanal ein Update verfügbar ist, und mailt die Superadmins.
    # Schläft vor dem ersten Check, belastet den Start also nicht.
    from app.services.update_notify import update_notify_loop
    from app.services.deploy_alert import deploy_alert_loop
    from app.jobs.metrics import metrics_collector_loop
    from app.services.lizenz_ablauf import lizenz_ablauf_loop
    from app.services.feedback_weiterleitung import weiterleitung_loop
    from app.services.melder_benachrichtigung import benachrichtigung_loop
    from app.services.feedback_aufbewahrung import aufbewahrung_loop
    from app.services.anwesenheit import anwesenheit_loop
    from app.services.aktionsseite_telegram import telegram_schleife
    from app.services.aktionsseite_presse import presse_hinweis_schleife
    from app.services.aktionsseite_whatsapp import whatsapp_schleife
    from app.services.leitstellen_abgleich_lauf import abgleich_loop
    from app.services.lizenz_meldung_lauf import meldung_loop
    from app.services.lizenz_aktivierung_lauf import abholen_loop
    from app.services.wiederherstellung_lauf import nacht_loop
    from app.services.sicherung_lauf import sicherung_loop
    from app.services.auto_aktivierung import auto_aktivierung_loop
    from app.services.teilung_punkte import teilung_punkte_loop
    notify_task = asyncio.create_task(update_notify_loop())
    # Watches /update_status/deploy_alert.json for failed-deploy / auto-rollback
    # / aborted-boot markers written by the updater and entrypoint, and emails
    # the superadmins about them (once per event).
    alert_task = asyncio.create_task(deploy_alert_loop())
    # Erfasst periodisch Hardware-, Container- und Nutzungskennzahlen für die
    # Systemübersicht im Admin-Portal. Läuft hier (und nicht im retention-
    # Container), weil die Nutzungsdaten im Speicher dieses Prozesses liegen.
    metrics_task = asyncio.create_task(metrics_collector_loop())
    # Kündigt den Ablauf des Lizenzschlüssels an (30 und 7 Tage vorher, beim
    # Ablauf) — per Mail an die Superadmins, je Stufe einmal.
    expiry_task = asyncio.create_task(lizenz_ablauf_loop())
    # Selbst gehostet: Meldungen, deren sofortige Weiterleitung an den
    # Hersteller scheiterte, erneut zustellen (alle zehn Minuten).
    feedback_task = asyncio.create_task(weiterleitung_loop())
    # Hosting-Server: dem Melder den Stand seiner Meldung mailen, sobald die
    # Wartezeit nach einer Änderung im Portal um ist.
    melder_task = asyncio.create_task(benachrichtigung_loop())
    # Abgeschlossene Meldungen nach Ablauf der Frist samt Bild löschen — hier und
    # nicht im Retention-Container, weil nur das Backend die Bilder hat.
    aufbewahrung_task = asyncio.create_task(aufbewahrung_loop())
    # Meldet dem Updater, ob Nutzer angemeldet sind — solange hält er ein
    # automatisches Update zurück (docker/updater/anwesenheit.sh).
    anwesenheit_task = asyncio.create_task(anwesenheit_loop())
    # Holt die Beiträge der Aktionsseiten aus Telegram ab — eine Aufgabe je
    # Bot, im Cluster nur eine je Bot (pg_try_advisory_lock).
    telegram_task = asyncio.create_task(telegram_schleife())
    # Mailt der Presse, dass Beiträge warten — höchstens alle 15 Minuten je Link,
    # im Cluster nur ein Knoten (aktionsseite_presse.py).
    presse_hinweis_task = asyncio.create_task(presse_hinweis_schleife())
    # Verarbeitet, was der WhatsApp-Webhook angenommen hat (nur mit
    # WHATSAPP_ENABLED) — je Organisation im Cluster nur ein Knoten
    # (pg_try_advisory_lock); räumt stündlich auf, auch ohne WhatsApp.
    whatsapp_task = asyncio.create_task(whatsapp_schleife())
    # Selbst gehostet: Leitstellen aus dem Katalog des Hosting-Servers holen —
    # kurz nach dem Start (frische Instanz) und danach täglich.
    abgleich_task = asyncio.create_task(abgleich_loop())
    # Meldet dem Lizenzserver Fassung, Lizenz und Zahlen je Organisation, wenn
    # die Instanz online ist — offline scheitert das still (lizenz_meldung_lauf.py).
    meldung_task = asyncio.create_task(meldung_loop())
    # Holt eine per Aktivierungscode angefragte Lizenz ab, solange sie aussteht
    # (lizenz_aktivierung_lauf.py) — ohne offene Anfrage kein Netzverkehr.
    abholen_task = asyncio.create_task(abholen_loop())
    # Ab 02:30 Ortszeit je Organisation ein Wiederherstellungspunkt, danach alte
    # aufräumen — einmal je Tag, im Cluster nur ein Knoten (wiederherstellung_lauf.py).
    wiederherstellung_task = asyncio.create_task(nacht_loop())
    # Sicherung im Portal: verfallene Aufträge an den Updater aufräumen und jedes Ziel,
    # das nach der Wartezeit aktiv wurde, einmal allen Superadmins melden (sicherung_lauf.py).
    sicherung_task = asyncio.create_task(sicherung_loop())
    # Konvois mit gesetztem Schalter zur Startzeit aktivieren (auto_aktivierung.py).
    auto_aktivierung_task = asyncio.create_task(auto_aktivierung_loop())
    # Erreichte Teilungs- und Treffpunkte für den Hinweis in Planung und Tracking (teilung_punkte.py).
    teilung_punkte_task = asyncio.create_task(teilung_punkte_loop())
    # Hosting nur mit Lizenz (betriebsart.py): vor der ersten Anfrage prüfen,
    # danach regelmäßig — ein zweites Backend erfährt Lizenzänderungen so auch.
    from app.services import betriebsart

    erlaubnis_task = asyncio.create_task(betriebsart.erlaubnis_loop(await betriebsart.aktualisieren_sicher()))
    try:
        # Der Streamable-HTTP-Transport des MCP-Servers braucht eine laufende
        # Task-Group. Ohne das scheitert der erste MCP-Request mit einem
        # RuntimeError — bei abgeschaltetem MCP ist das ein No-op.
        async with mcp_mount.lifespan_context():
            yield
    finally:
        # Sauberes Herunterfahren: Tasks abbrechen und auf ihr Ende warten.
        # CancelledError ist dabei der Normalfall; gather liefert ihn (statt
        # ihn zu werfen), sodass der Shutdown nie an ihm scheitert.
        notify_task.cancel()
        alert_task.cancel()
        metrics_task.cancel()
        expiry_task.cancel()
        feedback_task.cancel()
        melder_task.cancel()
        aufbewahrung_task.cancel()
        anwesenheit_task.cancel()
        telegram_task.cancel()
        presse_hinweis_task.cancel()
        whatsapp_task.cancel()
        abgleich_task.cancel()
        meldung_task.cancel()
        abholen_task.cancel()
        wiederherstellung_task.cancel()
        sicherung_task.cancel()
        auto_aktivierung_task.cancel()
        teilung_punkte_task.cancel()
        erlaubnis_task.cancel()
        outcome = await asyncio.gather(
            notify_task, alert_task, metrics_task, expiry_task, feedback_task, melder_task, anwesenheit_task,
            telegram_task, presse_hinweis_task, abgleich_task, meldung_task, abholen_task, wiederherstellung_task, sicherung_task,
            erlaubnis_task, whatsapp_task, auto_aktivierung_task, teilung_punkte_task, aufbewahrung_task,
            return_exceptions=True,
        )
        logger.debug("Hintergrund-Tasks beendet: %r", outcome)


# Interactive docs are always on in development. In production they are off by
# default so the API surface is not exposed publicly; enable them either openly
# via ENABLE_DOCS=true or — preferred for externally reachable hosts —
# protected by setting DOCS_API_KEY (which implies the docs are served).
# Gate, Anmeldeformular und Cookie liegen in app/api/docs_ui.py.
_docs_enabled = docs_ui.docs_enabled()

# We render the docs ourselves (docs_ui.register below) so they can be gated
# behind DOCS_API_KEY, so the built-in routes are always disabled here.
app = FastAPI(
    title="ConvoyPlan API",
    version=settings.app_version,
    description=_API_DESCRIPTION,
    openapi_tags=_TAGS_METADATA,
    contact={"name": "RettTech Solutions", "url": "https://convoyplan.de"},
    license_info={"name": "Proprietär — RettTech Solutions"},
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=_lifespan,
)

if _docs_enabled:
    docs_ui.register(app)


@app.exception_handler(instanz_identitaet.NichtLesbar)
async def _instanzschluessel_nicht_lesbar(request: Request, exc: instanz_identitaet.NichtLesbar):
    # Signieren (Aktivieren, Meldedatei) geht nicht ohne Schlüssel. Ein klarer 409
    # statt eines 500 — und nie ein neuer Schlüssel (instanz_identitaet.py).
    return JSONResponse(
        status_code=409,
        content={"detail": f"{instanz_identitaet.MELDUNG}. {instanz_identitaet.HINWEIS}"},
    )


def _resolve_cors_origins() -> list[str]:
    """Determine the allowed CORS origins.

    - explicit `CORS_ORIGINS` (comma list or "*") always wins;
    - otherwise in production we lock down to the app's own origin
      (frontend and API are same-origin behind Caddy, so this never breaks
      the UI while refusing a wildcard);
    - otherwise (development) we allow "*".
    """
    raw = settings.cors_origins.strip()
    if raw:
        if raw == "*":
            if settings.app_env.lower() not in _DEV_ENVS:
                logger.warning(
                    "CORS_ORIGINS='*' in production is discouraged — set an explicit "
                    "origin allowlist."
                )
            return ["*"]
        return [o.strip() for o in raw.split(",") if o.strip()]
    if settings.app_env.lower() in _DEV_ENVS:
        return ["*"]
    # Production default: the app's own origin — und die weiteren Namen aus
    # ADDITIONAL_HOSTS, unter denen Caddy dieselbe Instanz ausliefert.
    from app.services.caddy_config import zusatz_hosts

    eigene = settings.app_base_url.rstrip("/")
    return [eigene] + [
        f"https://{h}" for h in zusatz_hosts() if f"https://{h}" != eigene
    ]


_allow_origins = _resolve_cors_origins()

app.add_middleware(LicenseGuardMiddleware)
# Zählt Requests und aktive Benutzer für die Systemübersicht. Bewusst *innerhalb*
# von CORS eingehängt: OPTIONS-Preflights beantwortet die CORS-Middleware selbst
# und sollen nicht als Portalnutzung erscheinen.
app.add_middleware(ActivityMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allow_origins,
    allow_credentials=_allow_origins != ["*"],
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization", "Content-Type", "X-API-Key", "X-Requested-With",
        # Streamable HTTP: der Client führt die Sitzung über diesen Header,
        # und ab Protokollversion 2025-06-18 schickt er zusätzlich die
        # ausgehandelte Version mit.
        "Mcp-Session-Id", "MCP-Protocol-Version", "Last-Event-ID",
    ],
    # Ohne expose_headers kommt der Browser nicht an die Session-Id heran —
    # rein serverseitige Clients merken das nicht, der MCP Inspector schon.
    expose_headers=["Mcp-Session-Id"],
)

app.include_router(auth.router, prefix="/api")
app.include_router(passkeys_router.router, prefix="/api")
app.include_router(app_oauth_router.router, prefix="/api")
app.include_router(vehicles.router, prefix="/api")
app.include_router(convoys.router, prefix="/api")
app.include_router(konvoi_teilen_router.router, prefix="/api")
app.include_router(geplante_teilung_router.router, prefix="/api")
app.include_router(fahrt_router.router, prefix="/api")
app.include_router(ueberfahrten_router.router, prefix="/api")
app.include_router(verbindung_router.router, prefix="/api")
app.include_router(fahrt_router.org_router, prefix="/api")
app.include_router(routing.router, prefix="/api")
app.include_router(organizations.router, prefix="/api")
app.include_router(tracking.router, prefix="/api")
app.include_router(weather.router, prefix="/api")
app.include_router(tiles_router.router, prefix="/api")
app.include_router(overpass.router, prefix="/api")
app.include_router(traffic.router, prefix="/api")
app.include_router(geocoding.router, prefix="/api")
app.include_router(status.router, prefix="/api")
app.include_router(users.router, prefix="/api")
app.include_router(admin_router.router, prefix="/api")
app.include_router(sicherung_verwaltung_router.router, prefix="/api")
app.include_router(datenbezug_router.router, prefix="/api")
app.include_router(datenstaende_router.router, prefix="/api")
app.include_router(datenstaende_router.admin_router, prefix="/api")
app.include_router(rastplaetze_router.router, prefix="/api")
app.include_router(region_router.router, prefix="/api")
app.include_router(region_router.admin_router, prefix="/api")
# Oeffentlich (kein require_superadmin): der Regionsumriss fuer die
# Kartenmaske. Wird auch von den Tracking- und Freigabekarten gebraucht, die
# ohne Anmeldung laufen — siehe Kommentar an `region_router.public_router`.
app.include_router(region_router.public_router, prefix="/api")
app.include_router(system_metrics_router.router, prefix="/api")
app.include_router(setup_router.router, prefix="/api")
# Vor `leitstellen`: dessen `/{leitstelle_id}` finge `/katalog` und `/abgleich` ab.
app.include_router(leitstellen_zentrale_router.router, prefix="/api")
app.include_router(leitstellen.router, prefix="/api")
app.include_router(org_leitstellen_router.router, prefix="/api")
app.include_router(branding_router.router, prefix="/api")
app.include_router(org_branding_router.router, prefix="/api")
app.include_router(marschbefehl_vorlage_router.router, prefix="/api")
app.include_router(email_template_router.router, prefix="/api")
# Melden und Auswerten liegen im selben Modul — siehe dessen Kopfkommentar.
app.include_router(feedback_router.router, prefix="/api")
app.include_router(feedback_router.link_router, prefix="/api")
app.include_router(feedback_router.admin_router, prefix="/api")
app.include_router(license_router.router, prefix="/api")
app.include_router(share_links_router.router, prefix="/api")
app.include_router(track_router.router, prefix="/api")
app.include_router(track_router.ws_router, prefix="/api")
app.include_router(version_router.router, prefix="/api")
app.include_router(mcp_consent_router.router, prefix="/api")
app.include_router(org_mcp_router.router, prefix="/api")
app.include_router(org_wiederherstellung_router.router, prefix="/api")
app.include_router(funktionen_router.admin_router, prefix="/api")
app.include_router(funktionen_router.org_router, prefix="/api")
app.include_router(proxy_tls_router.router, prefix="/api")
app.include_router(org_plans_router.admin_router, prefix="/api")
app.include_router(org_plans_router.org_router, prefix="/api")
app.include_router(org_module_router.admin_router, prefix="/api")
app.include_router(org_module_router.org_router, prefix="/api")
app.include_router(kartengebiet_router.admin_router, prefix="/api")
app.include_router(kartengebiet_router.org_router, prefix="/api")
# Öffentliche Aktionsseiten: der Abruf durch den EventTracker (eigenes Token,
# keine Anmeldung) und die Verwaltung im Org-Admin.
app.include_router(aktionsseite_router.public_router, prefix="/api")
# Vor org_router: dessen /{tracker_id} finge /telegram sonst ab.
app.include_router(aktionsseite_telegram_router.router, prefix="/api")
app.include_router(aktionsseite_presse_router.router, prefix="/api")
app.include_router(aktionsseite_whatsapp_router.router, prefix="/api")
app.include_router(aktionsseite_whatsapp_router.webhook_router, prefix="/api")
app.include_router(aktionsseite_presse_router.public_router, prefix="/api")
app.include_router(aktionsseite_foto_link_router.router, prefix="/api")
app.include_router(aktionsseite_foto_link_router.public_router, prefix="/api")
app.include_router(aktionsseite_bilanz_router.router, prefix="/api")
app.include_router(aktionsseite_router.org_router, prefix="/api")
app.include_router(geraete_router.geraet_router, prefix="/api")
app.include_router(geraete_router.org_router, prefix="/api")
app.include_router(geraete_router.track_router, prefix="/api")
# Selbstauskunft für Maschinen: die öffentliche OpenAPI-Teilmenge unter
# /api/public/openapi.json und die Protected Resource Metadata der REST-API
# an der Wurzel. Beide bewusst ohne Anmeldung — sie sind der Einstieg, den
# ein Agent braucht, bevor er überhaupt Zugangsdaten hat.
app.include_router(public_meta_router.router, prefix="/api")
app.include_router(public_meta_router.wellknown_router)

# MCP-Server. Hängt /mcp sowie die OAuth- und Well-Known-Routen an die
# Wurzel — und tut nichts, solange MCP_ENABLED nicht gesetzt ist.
mcp_mount.mount(app)

# Kein statischer Mount für /uploads: Caddy reicht den Pfad nie ans Backend
# durch, und unter /uploads liegen auch die Bildschirmfotos aus Meldungen.
# Logos kommen über GET /api/branding/logos/{name}, Screenshots nur über den
# Superadmin-Endpunkt in api/routes/feedback.py.


@app.get("/health")
async def health():
    # Nicht öffentlich: Caddy reicht /health nicht durch, gefragt wird nur aus
    # dem Compose-Netz (Healthcheck, Updater, künftig der Load Balancer).
    return {"status": "ok", "version": settings.app_version, "node": knoten.node_id()}
