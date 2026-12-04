# Melder über den Stand seiner Meldung informieren (Weg A: Mail vom Hauptserver)

## Wozu

Wer einen Fehler oder Wunsch meldet, hört heute nie wieder etwas davon. Den Status
(`neu` … `erledigt`) sieht nur der Superadmin auf dem Hauptserver. Künftig erfährt
der Melder per Mail, was aus seiner Meldung wird, und zwar unabhängig davon, ob er
auf dem Hauptserver selbst oder auf einer selbst gehosteten Instanz gemeldet hat.
Bei weitergeleiteten Meldungen liegt `reporter_email` dort bereits vor.

## Ziele

- Bei einem relevanten Statuswechsel und bei einer Antwort bekommt der Melder eine Mail
  vom Hauptserver (SMTP dieser Instanz, über `_send_html_email`, also mit Sperrliste und
  Kopfzeile).
- Ein neues Feld **„Antwort an den Melder“** (`antwort`), getrennt von der internen
  `admin_note`. Nur `antwort` verlässt den Server.
- Der Melder kann im Dialog wählen, ob er Mails bekommen will.

## Nicht-Ziele

- Kein Rückkanal zur Instanz, keine Ansicht „Meine Meldungen“ in der App (Weg B, später).
- Inseln ohne Internet bekommen nichts; die Meldung erreicht den Hauptserver ohnehin nicht.
- Antworten des Melders auf die Mail werden nicht verarbeitet. Die Mail sagt das auch.

## Anti-Ziele

- Keine Mailflut, wenn der Admin den Status mehrmals hintereinander umklickt.
- Nichts aus `admin_note`, der Priorität oder Daten anderer Melder in der Mail.
- Keine Mail an eine Adresse, die nicht zustellbar ist oder gesperrt wurde.

## Ansätze

- **A) Mail direkt vom Hauptserver** (gewählt): klein, wirkt sofort für alle
  Instanzen mit Internet.
- B) Status zurück in die Instanz, Anzeige in der App, Mail vom eigenen Server:
  deutlich größer, braucht ein Geheimnis je Meldung und für Inseln die Meldedatei.
  Später als zweiter Schritt.
- (Verworfen: ein Ticketsystem wie osTicket, Zammad oder GitHub Issues. Gründe:
  Datenschutz und die öffentliche Sichtbarkeit des Repos.)

## Entwurf

**Wann gemailt wird** (meine Entscheidung): beim Wechsel auf `geplant`, `in_arbeit`,
`erledigt`, `abgelehnt` oder `duplikat` sowie bei einer neuen oder geänderten `antwort`.
Nicht bei `neu` oder `gesichtet`, das sagt dem Melder nichts.

**Erst vormerken, dann senden**, wie bei der Weiterleitung: `update_feedback` setzt nur
`benachrichtigung_faellig_at = jetzt + 5 min`. Eine Schleife verschickt danach den
**dann aktuellen** Stand, aber nur, wenn er sich vom zuletzt gemailten unterscheidet
(`benachrichtigt_stand` = Status plus Hash der Antwort). Wer innerhalb der fünf Minuten
umklickt, löst damit eine Mail aus oder gar keine. Fehlversuche wiederholen; nach
`FRIST` aufgeben. Im Cluster sendet nur ein Prozess (`FOR UPDATE SKIP LOCKED` oder
`pg_try_advisory_lock`).

**Vor dem Senden geprüft:** `benachrichtigen` ist an, `reporter_email` ist gesetzt,
`email_plausibel.zustellbar` ist erfüllt. `AdresseGesperrt` und eine unzustellbare
Adresse bedeuten: still verwerfen und den Stand vermerken, nicht wiederholen.

**Einwilligung:** ein Kästchen im Dialog, „Mich per E-Mail über den Stand informieren“,
standardmäßig an (`benachrichtigen`). Es geht in `FeedbackCreate` und `FeedbackEingang`
und in die `nutzlast` der Weiterleitung. Der Vertrag wird nur erweitert. Fehlt das Feld
(alte Instanz), gilt es als **an** (meine Entscheidung: Eine Mail über die eigene Meldung
ist erwartbar, und die Adresse liegt schon beim Hersteller). Ohne Adresse zeigt der
Dialog das Kästchen nicht. Der Ausklapper „Was mitgeschickt wird“ nennt das Feld.

**Mail:** Titel der Meldung, kurze Kennung (erste 8 Zeichen der ID), Datum, Status in
Worten mit einem Satz Erklärung, falls vorhanden die Antwort, der Hinweis „Antworten auf
diese Mail werden nicht gelesen“. Kein Link, denn ein Melder einer anderen Instanz
könnte hier nichts öffnen. Die Vorlage folgt dem Muster der anderen Mails (Branding,
`get_template`).

**Admin-Portal:** in der Detailansicht ein eigenes Feld „Antwort an den Melder (wird per
Mail verschickt)“ neben der internen Notiz, deutlich unterschieden. Darunter der Zustand
der Benachrichtigung: möchte keine Mail / keine Adresse / vorgemerkt für hh:mm /
zuletzt benachrichtigt am … / nicht zustellbar.

**Daten (Migration `0082`):** `feedback_reports.benachrichtigen` (bool, default true),
`antwort` (Text), `benachrichtigung_faellig_at`, `benachrichtigt_at`,
`benachrichtigt_stand`, `benachrichtigung_fehler`.

**Gilt auch für Meldungen, die direkt auf dem Hauptserver entstehen**, auf einer selbst
gehosteten Instanz aber nicht: Dort sendet nur der Hauptserver. Auf `selfhost` bleibt
die Schleife aus.

## Tests und Doku

- `backend/tests/test_melder_benachrichtigen.py`: Regeln ohne SMTP (wann fällig, Stand
  unverändert → keine Mail, umklicken → eine Mail, Opt-out, gesperrt/unzustellbar), dann
  durch die App mit gestelltem SMTP; die Annahme alter Nutzlasten ohne `benachrichtigen`.
- `frontend/e2e/feedback-melden.spec.ts` erweitern (Kästchen, Feld in der Nutzlast);
  neue Spec für das Antwortfeld im Admin.
- `wiki/Meldungen.md`: Abschnitt „Was Sie danach hören“; CLAUDE.md, Abschnitt Meldungen.

## Dem Bauenden überlassen

Wortlaut der Mail, Zeitpunkt des Aufgebens, genaue Namen der Spalten.
