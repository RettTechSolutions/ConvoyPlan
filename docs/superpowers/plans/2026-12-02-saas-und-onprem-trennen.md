# SaaS und On-Prem trennen: Funktionen, Lizenz-Features, geschützte Datenstände

Stand: 2026-12-02. Entscheidungen des Herstellers (Christoph) in diesem Gespräch:

- SaaS-only-Funktionen: **beides kombiniert** — `INSTANCE_MODE` für Sichtbarkeit und
  Standard, Lizenz-Features für die wenigen bezahlten Zusätze on-prem.
- Leitstellen-Katalog ohne gültige Lizenz: **nichts** (auch kein Name, kein Gebiet).
- „Pipeline": **freigegebene Stände**, **Zugriffsschutz**, **weitere Datensätze** (welche,
  ist offen — siehe Offene Punkte).

## Ausgangslage

- `INSTANCE_MODE` (`services/betriebsart.py`) entscheidet über Standards: Agenten-Auskunft,
  Meldungen weiterleiten/annehmen, Module und Kartengebiet neuer Organisationen,
  Katalog/Eingang der Leitstellen. Die SaaS-Verwaltung (Pläne, Module, Kartengebiet,
  Demo-Leads, IMAP-Rückläufer) ist auf einer selbst gehosteten Instanz trotzdem
  sichtbar und bedienbar.
- Der Lizenzschlüssel (`services/license.py`, Payload v2 aus dem Lizenzmanager) schaltet
  den Demo-Modus ab und trägt `max_orgs`. Er kennt keine Funktionen.
- `GET /api/leitstellen/katalog` (nur `hosting`) liefert **ohne** Lizenz Name, Schlüssel
  und Gebiet; Funkangaben nur mit Lizenz. Gelesen wird die Live-Datenbank.

### Lücken, die beim Lesen aufgefallen sind

1. **Vertragsende zählt nicht.** `validate_license` prüft Signatur, `expires` und Bindung,
   aber nicht `contract_until`. Der Katalog ging damit auch nach Ende des Wartungsvertrags hinaus.
   (Zuerst stand hier, auch `expires` werde nicht geprüft — das war falsch.)
2. **Schlüssel ohne `instance_id` sind an nichts gebunden.** Die Instanzkennung im Kopf
   gibt der Client selbst an; ein weitergegebener Schlüssel funktioniert überall.
3. **Keine Sperre, kein Protokoll, keine Grenze.** Weder Sperrliste noch Abruflog noch
   Ratenlimit für den Katalog.
4. **Live-Daten statt Stand.** Eine halbe Bearbeitung im SaaS-Portal geht beim nächsten
   Abgleich an alle Instanzen.

## Grundsatz: Code vs. Daten

Unter AGPL ist eine Sperre **im Code** nur ein Zaun für Ehrliche — der Selbsthoster hat
den Quelltext. Wirksam schützen lässt sich nur, was **auf unserem Server** liegt: die
gepflegten Datensätze. Deshalb:

- Funktionen werden nach `INSTANCE_MODE` gezeigt oder verborgen (Ordnung, nicht Schutz).
- Lizenz-Features schalten **bezahlte Zusätze** on-prem frei, wohl wissend, dass das
  vertraglich wirkt, nicht technisch. Wenige, grob.
- Gepflegte Daten gehen **nur** gegen gültige Lizenz über unseren Server hinaus. Das ist
  der eigentliche Schutz.

## Phase 1 — Leitstellen-Katalog nur mit Lizenz (umgesetzt)

Entschieden: Datenbezug an **`contract_until` + 14 Tage**; ohne `contract_until` (Schlüssel vor v2)
gilt `expires` allein.

- `GET /api/leitstellen/katalog`: ohne gültige Lizenz **403** mit Grund (`lizenz_fehlt`,
  `lizenz_abgelaufen`, `lizenz_ungebunden`, `lizenz_gesperrt`), keine Daten.
- „Gültig" heißt: Signatur, **nicht abgelaufen** (`expires` bzw. `contract_until`, je
  nachdem, was den Datenbezug regelt — mit Kulanz wie beim Plan, 14 Tage), **an eine
  Instanz gebunden** (Schlüssel ohne `instance_id` bekommen keine Daten), nicht gesperrt.
- Die selbst gehostete Seite (`leitstellen_abgleich_lauf`) zeigt den Grund im Portal statt
  „Katalog leer" und **löscht nichts** (ein leerer Katalog entfernt schon heute nichts).
- Bestandsinstanzen ohne gültige Lizenz behalten, was sie haben; sie bekommen nur nichts Neues.

Tests: `tests/test_leitstellen_abgleich_instanzen.py` erweitern (ohne Lizenz 403, abgelaufen,
ungebunden, gesperrt), Portalhinweis per E2E.

## Phase 2 — Zugriffsschutz für Datenbezug (umgesetzt)

Umgesetzt mit Grenze je Schlüssel **und Datensatz** (der Eingang zählt nicht gegen den Katalog).
Die Meldung „ein Schlüssel, mehrere Instanzen" entfällt: gebundene Schlüssel gelten nur für ihre
Instanz, ungebundene bekommen gar nichts. Die Übersicht zeigt stattdessen die Zahl der IPs.

Neue Tabellen auf dem Hosting-Server:

- `datenbezug_abrufe`: Instanz, Lizenz-Fingerabdruck (SHA-256, nie der Schlüssel), Datensatz,
  Stand, Zeit, IP, Ergebnis. Aufbewahrung 180 Tage.
- `lizenz_sperren`: Fingerabdruck oder Instanz, Grund, seit. Pflege im Superadmin-Portal.

Regeln:

- **Ratenlimit** je Lizenz und je IP (z. B. 30 Abrufe/Stunde; der Abgleich braucht einen am Tag).
- **Eine Lizenz, wenige Instanzen**: ruft derselbe Schlüssel unter mehr als N Instanzkennungen
  ab, wird das gemeldet (nicht still gesperrt — Neuinstallation ist der Normalfall).
- **Übersicht im Portal**: wer hat wann welchen Stand geholt; Sperren mit einem Klick.

## Phase 3 — Freigegebene, signierte Stände (umgesetzt)

Umgesetzt mit drei Abweichungen vom Entwurf unten:

- **Signiert wird je Auslieferung**, nicht je Stand: über Datensatz, Version, SHA-256 und
  die Instanzkennung des Empfängers. Damit ist das „Wasserzeichen" kein unsigniertes
  Metadatum, sondern Teil dessen, was die Instanz prüft — eine Kopie für eine andere
  Instanz besteht dort die Prüfung nicht, und ihre Herkunft ist belegt.
- **Kein Delta.** Der Stand kommt jedes Mal ganz (gzip); ein Abgleich am Tag braucht keins.
- **Schlüssel**: erzeugt lokal mit `scripts/datenschluessel-erzeugen.py`, nicht in einer
  Cloud-Sitzung. Solange `OEFFENTLICHER_SCHLUESSEL_B64` leer ist, holen Instanzen den
  Katalog wie in Phase 1/2; der alte Katalog liefert ab dem ersten Veröffentlichen
  ebenfalls den veröffentlichten Stand, nicht mehr die Live-Datenbank.


Statt der Live-Datenbank geht ein **veröffentlichter Stand** hinaus:

- Superadmin „Stand veröffentlichen" → `datenstaende` (Datensatz, Version, erstellt,
  Änderungsliste, Inhalt als komprimiertes JSON, Ed25519-Signatur mit eigenem Datenschlüssel —
  nicht dem Lizenzschlüssel).
- `GET /api/daten/<datensatz>/stand` nennt die aktuelle Version; `GET …/<version>` liefert sie,
  nur mit Lizenz. Auf Wunsch nur das Delta seit einer Version.
- Die Instanz prüft die Signatur, bevor sie etwas übernimmt. Der öffentliche Datenschlüssel
  steht im Code wie der Lizenzschlüssel.
- Der bestehende Abgleich (`leitstellen_abgleich`: Konflikte, Prüfwerte, nichts doppeln) bleibt
  die Logik auf der Instanzseite; er liest nur aus dem Stand statt aus der Live-Antwort.
- **Wasserzeichen**: Jede Auslieferung trägt die Instanzkennung in den Metadaten; ein
  aufgetauchter Stand ist zuzuordnen. (Kein Schutz, aber Nachweis.)

## Phase 4 — Allgemeiner Kanal für weitere Datensätze (Gerüst umgesetzt)

Bestandsaufnahme: Die Leitstellen sind der **einzige** zentral gepflegte Datensatz; alles
andere gehört einer Organisation oder kommt aus fremden Quellen. Ein weiterer Datensatz ist
deshalb jeweils eine neue Funktion (Modell, Pflegemaske, Übernahme, Nutzung in der Planung).
Entschieden: erst das Gerüst, den ersten neuen Datensatz später.

- **Register** (`services/datensaetze.py`): Name, Bezeichnung, `eintraege(db)`, Schlüssel- und
  Anzeigefeld, optional `beilage(db, instanz)`. Damit laufen Veröffentlichen, Änderungsliste,
  Lizenzprüfung (`<name>.stand`), signierte Auslieferung, Portal-Karte (eine je Datensatz) und
  das Abholen samt Prüfung auf der Instanz (`services/datenstand_abruf.py`) ohne weiteren Code.
- **Eigener Code je Datensatz** bleibt nur fachlich: woraus der Inhalt entsteht und wie die
  Instanz ihn übernimmt (Leitstellen: `leitstellen_abgleich_lauf.py`). Die Beilage geht neben
  dem Stand und kann kein Feld des signierten Stands überschreiben.
- `tests/test_datensaetze_register.py` registriert einen erfundenen Datensatz und schickt ihn
  ganz durch, gegen die echte App — bricht das, braucht ein neuer Datensatz mehr als versprochen.
- **Erster weiterer Datensatz: Rastplätze für Großfahrzeuge** (umgesetzt). Tabelle `rastplaetze`
  (Migration `0084`), Pflege nur auf dem Hosting-Server (`api/routes/rastplaetze.py`, Reiter
  *Rastplätze*, GeoJSON-Import), Registereintrag `rastplaetze`. Die Instanz übernimmt anders als
  bei den Leitstellen **ganz** (`services/rastplatz_abgleich.py`: Spiegel ohne lokale Änderungen,
  nur signiert, kein Katalog-Rückfall). Genutzt in der Halte-Empfehlung
  (`services/rastplatz_empfehlung.py`): nur vor dem fälligen Punkt, im Korridor, in Fahrtrichtung.
- **Import aus OpenStreetMap** (umgesetzt, `services/rastplatz_osm.py`, Migration `0085`). Wichtig
  für das Schutzziel dieses Plans: OSM-Daten stehen unter der **ODbL**. Wer eine daraus
  abgeleitete Datenbank öffentlich nutzt oder weitergibt, muss die Quelle nennen und sie (bzw. das
  Verfahren zu ihrer Herstellung) unter der ODbL anbieten. Der Lizenzschutz des Datenstands regelt
  für diese Einträge deshalb nur den **Zugang** zu unserer Auslieferung, nicht, was Empfänger damit
  tun. Schützbar bleibt die eigene Redaktionsarbeit (`quelle = "redaktion"`) — und auch die nur,
  solange sie nicht mit OSM-Daten zu einer Datenbank verschmilzt; ob die Trennung über `quelle`
  dafür genügt, ist eine Rechtsfrage und vor dem ersten veröffentlichten Stand mit OSM-Anteil zu klären.

## Phase 5 — SaaS-only-Funktionen nach Betriebsart, Zusätze per Lizenz-Feature

| Funktion | `hosting` | `selfhost` |
|---|---|---|
| Demo-Modus mit Leads, Nachfrage-Mails, IMAP-Rückläufer | an | aus (Demo nur „ohne Schlüssel“, ohne Leads) |
| Pläne/Kontingente je Organisation | an | aus |
| Module je Organisation | an | aus (alles frei) |
| Kartengebiet je Organisation | an | aus (ganze Region) |
| Agenten-Auskunft, ChatGPT-Domainprüfung | an | aus (wie heute, abschaltbar) |
| Annahme Meldungen/Einreichungen, Katalog ausliefern | an | aus (wie heute) |
| Mehrere Organisationen | an | nur mit Lizenz-Feature `mehrere_orgs` bzw. `max_orgs` |

„Aus" heißt: Router nicht eingehängt (wie MCP — 404 statt verdeckt), Reiter im Portal nicht da,
Hintergrundschleifen starten nicht. Eine Stelle (`betriebsart.saas_funktionen()`), ein Test, der die
Routentabelle in beiden Betriebsarten prüft (wie `test_mcp_toggle.py`).

Lizenz-Features: Payload v3 mit `features: [...]`; fehlt das Feld, gilt der heutige Umfang
(nichts wird einem Bestandskunden weggenommen). **Braucht eine Änderung am Lizenzmanager**
(nicht in diesem Repo).

## Offene Punkte

- Welche **weiteren Datensätze** (Phase 4)? Rastplätze sind umgesetzt; Kandidaten: Grenzübergänge/Zoll,
  Sondernutzungen/Sperrzeiten (Feiertagsfahrverbote), Fähren, Tankstellen mit Großfahrzeug-Zufahrt.
- Welche **Lizenz-Features** außer `mehrere_orgs`? (Tracker, Aktionsseite, KI-Zugriff sind heute
  Module der Organisation — on-prem frei oder Feature?)
