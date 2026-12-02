# Lizenzserver: ausstellen, erneuern, sperren an einer Stelle

Stand 2026-12-02. Ergänzt `2026-12-02-saas-und-onprem-trennen.md` (Datenbezug nur gegen Lizenz,
signierte Datenstände). Nichts davon ist umgesetzt.

## Heute

- Der **Lizenzmanager** ist eine Anwendung beim Hersteller; der private Schlüssel liegt im
  Schlüsselbund. Er stellt Ed25519-signierte Schlüssel aus (`services/license.py`, Payload v2:
  `instance_id`, `expires`, `contract_until`, `max_orgs`, `lts_until`), die jede Instanz **ohne
  Netz** prüft; der öffentliche Schlüssel steht im Code (`_PUBLIC_KEY_B64`).
- Bindung an eine Instanz heißt: Kunde liest die Instanz-UUID ab, Hersteller stellt aus, Kunde
  trägt ein. Verlängern, Umziehen, Sperren: jedes Mal ein neuer Schlüssel von Hand.
- Gesperrt werden kann nur auf dem Hosting-Server, und nur für den Datenbezug
  (`datenbezug_sperren`, Migration `0082`).
- Rechnungen und Verträge liegen in **invoice.convoyplan.de**.

## Entschieden (2026-12-02)

1. **Eigener Dienst auf eigenem Server**, nicht Teil des Hosting-Servers. Der Hosting-Server bleibt
   Auslieferer von Daten; wer ihn übernimmt, kann sich keine Lizenzen ausstellen.
2. **Online-Pflicht nur bei Installation und Updates.** Dazwischen läuft eine Instanz offline mit
   ihrem Schlüssel, geprüft wie heute ohne Netz.
3. **Keine Rechnungsstellung im Lizenzserver** — die bleibt in invoice.convoyplan.de. Der
   Lizenzserver kennt höchstens eine Vertragsnummer als Verweis, nie Preise.

## Aufgaben des Lizenzservers

| Aufgabe | Heute | Mit Lizenzserver |
|---|---|---|
| Ausstellen | Lizenzmanager, von Hand | Lizenzserver, aus Kunde + Vorlage |
| An Instanz binden | UUID abtippen | **Aktivierungscode** bei der Installation; die Bindung entsteht beim Einlösen |
| Verlängern (`contract_until`, `expires`) | neuer Schlüssel, von Hand verteilt | Instanz holt ihn **beim Update** selbst ab |
| Umziehen (neue Hardware) | neuer Schlüssel | Aktivierung auf der neuen Instanz löst die alte |
| Sperren | nur Datenbezug, auf dem Hosting-Server | zentral; wirkt bei Updates und beim Datenbezug |
| Lizenz-Features (`mehrere_orgs`, `max_orgs`, LTS) | Vorlagen im Lizenzmanager | Vorlagen im Lizenzserver |

## Regeln

- **Der Schlüssel bleibt das Maß.** Der Lizenzserver ersetzt den Lizenzmanager als Aussteller,
  nicht die Prüfung ohne Netz. Was eine Instanz zwischen zwei Updates darf, steht in ihrem
  signierten Schlüssel. Fällt der Lizenzserver aus, läuft jede Instanz unverändert weiter; es gibt
  nur keine Aktivierung und keine Updates.
- **Eigener Ausstellerschlüssel.** Der Lizenzserver bekommt ein **neues** Schlüsselpaar, nicht
  den aus dem Schlüsselbund. Der Code vertraut künftig einer **Liste** öffentlicher Schlüssel
  (Lizenzmanager und Lizenzserver), weiterhin nur aus dem Code, nie aus der Umgebung. Der
  Schlüsselbund bleibt der Notweg (Ausstellen von Hand, falls der Server ausfällt oder
  kompromittiert ist). Ein kompromittierter Serverschlüssel wird durch ein Release entfernt —
  das ist der Preis der Prüfung ohne Netz, und er ist der Grund für einen eigenen Schlüssel.
- **Sperren wirken mit dem nächsten Kontakt**, nicht sofort: beim nächsten Update (kein neuer
  Schlüssel, kein Update) und beim nächsten Datenbezug. Ein Ausschalten laufender Instanzen
  gibt es nicht — das wäre Online-Pflicht im Betrieb.
- **Updates nur mit gültigem Vertrag.** Der Updater installiert nur, wenn die Erneuerung davor
  gelungen ist und `contract_until` (+ Kulanz) noch gilt. Die Anwendung läuft danach weiter —
  verkauft wird Wartung, nicht Betrieb. Ehrlich bleiben: die Images liegen öffentlich auf ghcr,
  und unter AGPL ist auch dieser Zaun nur einer für Ehrliche; er sperrt den bequemen Weg, nicht
  jeden.
- **Sparsam melden.** Eine Instanz schickt bei Aktivierung und Erneuerung: Instanzkennung,
  Lizenz-ID (bzw. Aktivierungscode), Version, Kanal. Keine Zahlen über Organisationen,
  Fahrzeuge, Nutzer — das ist Einsatzinformation einer Behörde. Gespeichert wird je Instanz
  der letzte Kontakt und die Version.
- **Bestandsschlüssel bleiben gültig.** Wer heute einen Schlüssel aus dem Lizenzmanager hat,
  wird beim ersten Update mit Lizenzserver **umgetauscht**: die Instanz schickt ihren alten
  Schlüssel, der Lizenzserver erkennt Lizenz-ID und Bindung und gibt einen neuen aus. Ohne
  Kontakt gilt der alte bis zu seinem `expires`.

## Abläufe

**Installation.** `install.sh`/`install.ps1` fragen nach dem Aktivierungscode (`--aktivierung`,
unbeaufsichtigt wie `--license`). Nach dem Start löst das Backend ihn beim Lizenzserver ein
(`POST /v1/aktivieren`: Code, Instanzkennung, Version) und speichert den Schlüssel wie heute einen
eingetragenen. Ohne Netz zum Lizenzserver bricht der Installer mit klarer Meldung ab — so
entschieden. `--license <schlüssel>` bleibt als Notweg (Schlüsselbund).

**Update.** Vor jedem Update (automatisch und manuell) erneuert das Backend den Schlüssel
(`POST /v1/erneuern`: aktueller Schlüssel, Instanzkennung, Version) und schreibt das Ergebnis nach
`/update_status/lizenz` (`stand=`, `ergebnis=ok|abgelaufen|gesperrt|nicht_erreichbar`) — derselbe
Weg wie `anwesenheit`. Der Updater entscheidet in einem eigenen `lizenz.sh` (von beiden Varianten
gesourct, mit Test ohne Docker) und meldet „zurückgehalten: Lizenz" wie `held_back`.

**Datenbezug (Hosting-Server).** Der Hosting-Server holt alle 15 min die **signierte Sperrliste**
des Lizenzservers (Lizenz-IDs und Instanzen) und prüft sie in `datenbezug.pruefen` zusätzlich zu
den lokalen Sperren. Nicht erreichbar: die letzte Liste gilt weiter. Die lokalen Sperren bleiben
für den Übergang und werden danach in den Lizenzserver übernommen.

**Rechnung.** Optional später: invoice.convoyplan.de meldet eine Vertragsverlängerung per
signiertem Webhook, der Lizenzserver setzt `contract_until`. Bis dahin von Hand im Lizenzserver.

## Phasen

| Phase | Wo | Inhalt |
|---|---|---|
| L1 | neues Repo (z. B. `ConvoyPlan-Lizenzserver`) | Dienst: Kunden, Lizenzen, Vorlagen, Instanzen, Aktivierungscodes (nur als SHA-256), Sperren, Audit; API `aktivieren`, `erneuern`, `sperrliste`; Admin-Oberfläche; Ausstellerschlüssel; Umzug der Daten aus dem Lizenzmanager |
| L2 | dieses Repo, Backend | Liste vertrauenswürdiger Schlüssel; Aktivierung und Erneuerung (`services/lizenz_server.py`, rein + Lauf); Umtausch alter Schlüssel; Status nach `/update_status/lizenz`; Portal: Aktivierungscode statt Schlüssel eintragen |
| L3 | dieses Repo, Installer und Updater | `--aktivierung`; `lizenz.sh` im Updater; Anzeige im Portal (Update zurückgehalten: Lizenz) |
| L4 | dieses Repo, Hosting-Server | Sperrliste in `datenbezug`; lokale Sperren übernehmen |
| L5 | Lizenzserver + invoice | Webhook für Vertragsverlängerung |

L2–L4 lassen sich gegen einen gestellten Lizenzserver testen (wie der Hosting-Server in
`test_leitstellen_abgleich_instanzen.py`); L1 braucht den Dienst.

## Offen

- **Instanzen ganz ohne Internet** (Behördennetz): Mit der Online-Pflicht bei der Installation
  gibt es für sie nur den Notweg (Schlüssel von Hand). Reicht das, oder braucht es eine
  Offline-Aktivierung per Datei (Anfrage exportieren, beim Hersteller signieren, Antwort
  importieren)? Und Updates kommen dort ohnehin nicht über den Updater.
- **Manuelles Update** ohne erreichbaren Lizenzserver: sperren wie das automatische, oder mit
  Warnung erlauben?
- **Kulanz** nach `contract_until` für Updates: dieselben 14 Tage wie beim Datenbezug?
- **Betrieb des Lizenzservers**: wo, Backup, und wo der private Ausstellerschlüssel liegt (HSM
  oder zumindest nicht im Datenbank-Backup).
- **Domain**: z. B. `lizenz.convoyplan.de`; die Instanzen brauchen sie fest im Code oder als
  Vorgabe wie `CENTRAL_URL`.
