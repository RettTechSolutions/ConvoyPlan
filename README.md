<p align="center">
  <img src="logo/Logo%20Horizontal.png" alt="ConvoyPlan Logo" width="420">
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0-blue.svg" alt="License"></a>
  <a href="https://github.com/RettTechSolutions/ConvoyPlan/releases/latest"><img src="https://img.shields.io/github/v/release/RettTechSolutions/ConvoyPlan?label=Version&color=green" alt="Latest Release"></a>
  <a href="https://github.com/RettTechSolutions/ConvoyPlan/actions/workflows/ci.yml"><img src="https://github.com/RettTechSolutions/ConvoyPlan/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/RettTechSolutions/ConvoyPlan/issues"><img src="https://img.shields.io/github/issues/RettTechSolutions/ConvoyPlan" alt="Issues"></a>
</p>

<p align="center">
  <strong>Browserbasierte Planungssoftware für Marschverbände, Konvois und Einsatzfahrten von BOS-Organisationen.</strong>
</p>

<p align="center">
  Kartenbasierte Routenplanung · Live-Tracking · Marschbefehl-PDF · Self-hosted · Docker
</p>

<p align="center">
  🌐 <a href="https://convoyplan.de/"><strong>convoyplan.de</strong></a>
  · <a href="https://web.convoyplan.de/demo">Demo ausprobieren</a>
  · <a href="https://convoyplan.de/marschbefehl/">Marschbefehl-Vorlage nach FwDV 100</a>
  · <a href="https://convoyplan.de/kolonnenfahrt/">Kolonnenfahrt nach StVO</a>
</p>

<p align="center">
  <img src="docs/screenshots/Routenplanung.png" alt="ConvoyPlan – Kartenbasierte Marschplanung mit Route, Zeitschätzung und empfohlenen technischen Halten" width="880">
</p>

<p align="center">
  <em>Marschplanung Berlin → München: Route über GraphHopper berechnet, Distanz und Dauer (583&nbsp;km · 8&nbsp;h&nbsp;58&nbsp;min), Reichweiten-Check und automatisch empfohlene technische Halte.</em>
</p>

---

## Was ist ConvoyPlan?

ConvoyPlan ist eine selbst gehostete Web-Anwendung, die Einsatzorganisationen (BOS) bei der strukturierten Planung und Durchführung von Marschverbänden und Konvoifahrten unterstützt. Die Software läuft vollständig on-premise und erfordert keine Cloud-Dienste.

- 🗺️ **Kartenbasierte Marschplanung** mit OpenStreetMap, MapLibre GL und selbst gehostetem GraphHopper-Routing – Standard DACH-Raum (DE, AT, CH, LI), im Admin-Panel auf beliebige Geofabrik-Regionen erweiterbar und mehrere Regionen zu einer Karte kombinierbar.
- 🚒 **Fahrzeug- und Verbandsverwaltung** mit Wegpunkten, Kontrollpunkten, technischen Halten und automatischer Zeitplanung, Halte wahlweise über Haltezeit oder **feste Abfahrtszeit**, dazu eine **Erinnerung zur Abmarschzeit** und auf Wunsch automatisches Aktivieren des Konvois; zu jedem empfohlenen Halt schlägt die Planung passende **Rastplätze für Großfahrzeuge** vor dem fälligen Punkt vor. Das Routing meidet Unterführungen, Gewichtsgrenzen, **Lkw-Verbote und Anliegerstraßen** passend zum größten Fahrzeug im Verband, benennt unerreichbare Punkte samt Ausweichstelle (mit Ausnahme für Sondergenehmigungen) und weist auf **Linksabbiegen über Gegenverkehr** hin; auf der Autobahn warnt es vor **zu engen Baustellen und Sperrungen** zur geplanten Durchfahrt. Wegpunkte, Start und Ziel lassen sich direkt auf der Karte verschieben.
- 🔀 **Konvoi teilen und wieder zusammenführen** – Gruppen mit eigenem Ziel, eigener Route und eigenem Zeitplan, unterwegs gebildet oder schon vor der Abfahrt mit Treffpunkt geplant, auf Wunsch automatisch; der Fahrer-Link gilt für alle weiter.
- 📄 **Marschbefehl-PDF nach FwDV 100, Anlage 4** (oder aus eigener Word-Vorlage), **Roadbook (Karte + Navigationsanweisungen) sowie GPX- und JSON-Export** für Weitergabe und Nachbearbeitung.
- 📡 **Live-Tracking per WebSocket** mit Fahrzeugstatus, Mannschaftsstärke, Betriebsstofflage (inkl. Reichweite für Verbrenner und E-Fahrzeuge), Projektion auf die Route, Restroute ab dem eigenen Fahrzeug, Wegpunkt-/Kanalwechsel-Meldungen und Alarmen mit Protokoll und Signal je Gerät; auf **Fähre und Autozug** ohne GPS-Empfang zeigt die Karte die Fahrzeuge geschätzt nach Fahrplan; ein **Verbindungsprotokoll** nennt je Fahrzeug, warum keine Position kam; optional **Fahrtaufzeichnung** der gefahrenen Strecke je Fahrzeug neben der geplanten Route, mit GPX und PDF-Fahrtbericht zur Nachbereitung.
- 📞 **Leitstellen und Kanalwechsel** – global gepflegt, je Organisation anpassbar mit Vorschlag an den Betreiber; selbst gehostete Instanzen gleichen den Bestand mit dem zentralen Katalog ab (signierte, geprüfte Stände; Lizenz mit dem Datenmodul `daten-leitstellen` bzw. `daten-rastplaetze`).
- 📣 **Öffentliche Aktionsseite** – Konvois verzögert und vergröbert öffentlich zeigen (Hilfskonvois, Presse); Fotos und Videos von unterwegs per QR-Code im Browser (**Foto-Link**), dazu Links per Telegram oder WhatsApp, freigegeben von der Pressestelle im Telegram-Bot (Fotos aus Foto-Link und WhatsApp auf Wunsch als private Karte) oder über einen **Presse-Link** ohne Konto. Nach der Rückkehr zeigt dieselbe Adresse eine geprüfte **Bilanz** der Fahrt.
- 🌤️ **Wetter- und Verkehrsdaten** über Open-Meteo, Overpass, Autobahn-API, offene Feeds und optional HERE/TomTom.
- 🏢 **Multi-Tenancy** mit Org-Code-Slug, org-spezifischem Branding, Rollenmodell, vollständiger Datenisolation und freischaltbarem Kartengebiet je Organisation.
- 🔒 **Sicherheit & Datenschutz** – MFA/TOTP, Passkeys (WebAuthn) mit Hinweis „Konto absichern“ für Konten ohne zweiten Faktor, Security-Härtung, Audit-Log, DSGVO-Werkzeuge, Backup/Restore, im Admin-Portal einzurichten und zu verwalten (Einbinden, Verzeichnis, Uhrzeit, Aufbewahrung, „Jetzt sichern“), optional verschlüsselter **Kopie außer Haus** an eines von 29 Zielen – S3 mit Object Lock, OneDrive, Google Drive, Dropbox, WebDAV, SFTP und weitere –, ebenfalls im Portal angelegt sowie nächtlichen **Wiederherstellungspunkten je Organisation** für versehentlich gelöschte Konvois und Fahrzeuge.
- 🔄 **Auto-Updater** mit Kanälen (Stable/Beta/Nightly, LTS mit Wartungsvertrag), Demo-Modus und Lizenzaktivierung über die Admin-UI.
- 📱 **PWA & Capacitor** für installierbare Web-App und native App-Wrapper.
- 🤖 **MCP-Server für KI-Programme** – Konvois, Fahrzeuge, Wegpunkte, Routen und Status über einen Model-Context-Protocol-Server anbinden; standardmäßig aus, Zugriff nur nach Zustimmung eines Benutzers und gedeckelt durch dessen Rolle, ohne jede Löschmöglichkeit.

<p align="center">
  <img src="docs/diagrams/workflow.svg" alt="Ablauf in vier Schritten: Route planen, Zeitplan, Marschbefehl, Live-Tracking" width="880">
</p>

> 📖 **Vollständige Feature-Übersicht mit Status und Roadmap:**
> **[Funktionsumfang](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Funktionsumfang)** im Wiki.

---

## Schnellinstallation

**Linux:**

```bash
curl -sSL https://convoyplan.de/install.sh | bash
```

**Windows (PowerShell als Administrator):**

```powershell
irm https://convoyplan.de/install.ps1 | iex
```

Der Installer prüft Voraussetzungen (Docker, Docker Compose), fragt interaktiv nach Domain, E-Mail, Datenbankpasswort und OSM-Region, generiert einen `JWT_SECRET` automatisch und startet den Stack. Nach Abschluss öffnet sich der Setup-Wizard unter `https://<DOMAIN>/setup`. Weitere Namen der Instanz (IP, `.local`, zweite Domain) nimmt der Installer per `--additional-hosts` auf; der TLS-Modus (Let's Encrypt oder interne CA) lässt sich später im Admin-Portal unter *System → HTTPS-Zertifikat* ändern.

**Deinstallation:** `curl -fsSL https://convoyplan.de/uninstall.sh | bash` bzw. `irm https://convoyplan.de/uninstall.ps1 | iex`. Daten, `.env` und Backups bleiben standardmäßig erhalten; gelöscht wird nur mit `--delete-data` (und `--delete-backups`).

> 📖 **Voraussetzungen, manuelle Installation, Portainer und alle Umgebungsvariablen:**
> **[Installation und Setup](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Installation-und-Setup)** im Wiki.

---

## Architektur

<p align="center">
  <img src="docs/diagrams/architektur.svg" alt="Systemarchitektur: Browser/PWA über Caddy zu Frontend und Backend, dahinter PostgreSQL/PostGIS, GraphHopper und externe Datenquellen – alles self-hosted in Docker Compose" width="900">
</p>

Caddy terminiert TLS und leitet `/api/*` und `/ws/*` ans FastAPI-Backend, alles andere ans SvelteKit-Frontend. Dahinter speichert PostgreSQL + PostGIS alle Daten, GraphHopper berechnet Routen, und ein Updater- sowie ein Retention-Container übernehmen Auto-Deploy und Datenaufbewahrung.

> 📖 **Architektur und Tech-Stack im Detail:** **[Home](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Home)** im Wiki.

---

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/Routenplanung.png" alt="Kartenbasierte Marschplanung mit Route, Reichweiten-Check und empfohlenen Halten"><br><sub><b>🗺️ Marschplanung</b> – Wegpunkte, GraphHopper-Route, Reichweiten-Check, empfohlene Halte.</sub></td>
    <td width="50%"><img src="docs/screenshots/LiveTracking.png" alt="Live-Tracking-Ansicht mit sendendem Fahrzeug und Live-Status"><br><sub><b>📡 Live-Tracking</b> – Position, Status und Verbandsfortschritt in Echtzeit.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/Leitstellen.png" alt="Leitstellen-Tabelle mit Anrufgruppe, Zusatzkanälen und Grenzen"><br><sub><b>📞 Leitstellen</b> – Anrufgruppen, Zusatzkanäle und automatische Kanalwechselpunkte.</sub></td>
    <td width="50%"><img src="docs/screenshots/Branding.png" alt="Branding-Konfiguration mit App-Name, Logos und Farbpalette"><br><sub><b>🎨 Branding</b> – App-Name, Logos und Farbschema pro Organisation.</sub></td>
  </tr>
</table>

> Die Screenshots stammen aus dem Demo-Modus. Logo- und Design-Assets liegen unter [`logo/`](logo/).

---

## Dokumentation

Die vollständige Anwender- und Betriebsdokumentation liegt im **[GitHub Wiki](https://github.com/RettTechSolutions/ConvoyPlan/wiki)**.

**Als PDF** zum Ausdrucken und Mitnehmen gibt es sie in drei Handbüchern. Jede Instanz liefert sie selbst aus, unter `/handbuecher` (verlinkt unter der Anmeldung, in der Seitenleiste der Planung und im Org-Admin):

| Handbuch | Für |
|---|---|
| [Anwenderhandbuch](https://github.com/RettTechSolutions/ConvoyPlan/raw/main/frontend/static/handbuecher/ConvoyPlan-Anwenderhandbuch.pdf) | Planer, Fahrer und Beobachter |
| [Betriebs- und Administrationshandbuch](https://github.com/RettTechSolutions/ConvoyPlan/raw/main/frontend/static/handbuecher/ConvoyPlan-Betriebshandbuch.pdf) | Betreiber und Administratoren einer Instanz |
| [Begleit-App](https://github.com/RettTechSolutions/ConvoyPlan/raw/main/frontend/static/handbuecher/ConvoyPlan-Begleit-App.pdf) | Besatzungen und Planer unterwegs |

Erzeugt werden sie aus `wiki/` und `docs/` mit [`docs/handbuecher/build.py`](docs/handbuecher/README.md).

Die Markdown-Quellen dazu liegen im Ordner [`wiki/`](wiki/). Bei jedem Push auf `main` werden sie über den Workflow [`.github/workflows/sync-wiki.yml`](.github/workflows/sync-wiki.yml) automatisch ins GitHub Wiki gespiegelt — Bearbeitungen also bitte immer in `wiki/` vornehmen, nicht direkt im Wiki.

| Seite | Inhalt |
|---|---|
| [Home](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Home) | Projektübersicht, Architektur, Tech-Stack |
| [Funktionsumfang](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Funktionsumfang) | Vollständige Feature-Übersicht mit Status und Roadmap |
| [Installation und Setup](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Installation-und-Setup) | Installer, Konfiguration, Deployment |
| [API-Dokumentation](https://github.com/RettTechSolutions/ConvoyPlan/wiki/API-Dokumentation) | REST- und WebSocket-Endpunkte, Datenmodell |
| [MCP-Server (KI-Schnittstelle)](https://github.com/RettTechSolutions/ConvoyPlan/wiki/MCP-Server) | KI-Programme anbinden, Berechtigungen, Widerruf, Datenschutz |
| [Entwicklung](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Entwicklung) | Projektstruktur, lokaler Workflow, CI/Releases |
| [Benutzerhandbuch](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Benutzerhandbuch) | Anleitung für Planer, Fahrer und Admins |
| [Erste Schritte](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Erste-Schritte) | Registrierung, Login und erster Überblick |
| [Konvoi-Planung](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Konvoi-Planung) | Konvois anlegen, Wegpunkte und Route berechnen, Konvoi teilen und zusammenführen |
| [Fahrzeuge](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Fahrzeuge) | Fahrzeuge anlegen und verwalten |
| [Live-Tracking](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Live-Tracking) | Echtzeit-Verfolgung der Fahrzeuge |
| [Marschbefehl & Export](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Marschbefehl-Export) | PDF-Marschbefehl sowie GPX-/JSON-Export |
| [Rollen & Berechtigungen](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Rollen) | Rollenmodell und Zugriffsrechte |
| [Teilen](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Teilen) | Öffentliche Freigabelinks ohne Login |
| [Aktionsseite](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Aktionsseite) | Konvois öffentlich zeigen, Fotos per Foto-Link, Telegram oder WhatsApp, Bilanz nach der Rückkehr |
| [Foto-Link](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Foto-Link) | Fotos und Videos von unterwegs per QR-Code im Browser hochladen |
| [Presse-Link](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Presse-Link) | Beiträge ohne Konto und ohne Telegram freigeben |
| [Fehler melden & Wünsche](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Meldungen) | Melde-Knopf in der App mit Bildschirmfoto, Auswertung im Adminportal |
| [Systemübersicht](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Systemuebersicht) | Hardware-, Container- und Nutzungskennzahlen, System-API-Keys, PRTG-Anbindung, öffentliche Statusseite |
| [Verkehrsdaten](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Verkehrsdaten) | Baustellen/Sperrungen und Live-Verkehrslage einrichten |
| [Multi-Tenancy](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Multi-Tenancy) | Organisationen, Org-Code-Slug, Datenisolation |
| [Auto-Updater](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Auto-Updater) | Update-Kanäle, Update-Modi und manueller Trigger |
| [Lizenz und Demo-Modus](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Lizenz-und-Demo-Modus) | Lizenzaktivierung, Demo-Modus, Instanz-UUID |
| [Sicherheit und Datenschutz](https://github.com/RettTechSolutions/ConvoyPlan/wiki/Sicherheit-und-Datenschutz) | Härtung, Audit-Log, DSGVO, Backup/Restore, Retention |
| [FAQ](https://github.com/RettTechSolutions/ConvoyPlan/wiki/FAQ) | Häufige Fragen |

---

## Lizenz

ConvoyPlan wird unter einem **Dual-Lizenz-Modell** veröffentlicht:

- **Open Source — AGPL-3.0:** Der Quelltext steht unter der [GNU Affero General Public License v3.0](LICENSE). Wer ConvoyPlan nutzt, modifiziert oder als Dienst betreibt, muss eigene Änderungen ebenfalls unter AGPL-3.0 veröffentlichen. Diese Lizenz gilt für interne, nicht-kommerzielle oder vollständig quelloffene Nutzung.
- **Kommerzielle Lizenz:** Für Organisationen, die ConvoyPlan in proprietäre Produkte einbetten, als SaaS betreiben oder Änderungen nicht veröffentlichen möchten — ohne Copyleft-Pflichten. Details in [COMMERCIAL_LICENSE.md](COMMERCIAL_LICENSE.md), Anfragen an **anfrage@convoyplan.de**.

---

## Beitragen

Pull Requests sind willkommen. Bitte öffne zuerst ein Issue für größere Änderungen.

Alle Beiträge unterliegen dem [Contributor License Agreement (CLA)](CLA.md), das durch das Einreichen eines Pull Requests automatisch akzeptiert wird. Die CLA stellt sicher, dass Beiträge sowohl unter AGPL-3.0 als auch im Rahmen kommerzieller Lizenzen genutzt werden können.

---

<p align="center">
  <strong>ConvoyPlan</strong> – strukturierte Marschverbandsplanung für moderne Einsatzorganisationen.
</p>
