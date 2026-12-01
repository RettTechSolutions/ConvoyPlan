# E-Mail-Versand und Rückläufer

ConvoyPlan verschickt Mails für Zugangsdaten, Einladungen, Hinweise an die
Superadmins und die Nachfrage nach einer Demo. Eingerichtet wird das im
Admin-Portal unter **System**.

## SMTP: Versand

**System → E-Mail (SMTP)**: Server, Port, Sicherheit, Zugang und Absender.
Ein leeres Passwortfeld lässt das gespeicherte stehen. „Verbindung testen"
meldet sich am Server an, ohne eine Mail zu schicken.

## Adressen werden vor dem Anlegen geprüft

Wo eine Adresse eingetragen wird, an die später Mails gehen (Demo-Start,
Benutzer anlegen, Mitglied einladen), prüft ConvoyPlan vorher, ob dort
überhaupt etwas ankommen kann:

- Beispiel- und Wegwerfdomains (`example.com`, `test.de`, Mailinator …) und
  `noreply@…` werden abgewiesen.
- Eine Domain ohne Mailserver (kein MX-Eintrag, keine Adresse) ebenso.
- Sieht die Domain nach einem Tippfehler bei einem großen Anbieter aus
  (`gmial.com`), steht „Meintest du …?" am Feld. Den Vorschlag übernehmen
  oder mit „Nein, stimmt so" bei der eingegebenen Adresse bleiben.

Ob das **Postfach** selbst existiert, lässt sich vorher nicht verlässlich
prüfen. Das erfährt man erst aus dem Rückläufer, und dafür gibt es den
nächsten Abschnitt.

Instanzen ohne DNS nach außen schalten die Prüfung mit
`EMAIL_PLAUSIBILITY_CHECK=false` ab.

## Rückläufer (IMAP): unzustellbare Adressen sperren

Geht eine Mail an ein Postfach, das es nicht gibt, schickt der Mailserver
des Empfängers einen Rückläufer („Undelivered Mail Returned to Sender") an den
Absender. **System → Rückläufer (IMAP)** gibt ConvoyPlan Lesezugriff auf dieses
Postfach. Stündlich (im Retention-Durchgang) und auf Knopfdruck („Jetzt
abrufen") liest die Instanz neue Rückläufer und sperrt die Adresse. An eine
gesperrte Adresse geht danach keine Mail mehr.

| Feld | Bedeutung |
|---|---|
| Host, Port, Sicherheit | IMAP-Server des Absenderpostfachs, meist Port 993 mit SSL/TLS |
| Ordner | In der Regel `INBOX`. Wer Rückläufer per Filter in einen eigenen Ordner sortiert, trägt den hier ein |
| Benutzername, Passwort | Leer heißt: wie beim SMTP-Zugang. Das Passwort liegt verschlüsselt in der Datenbank |

**Was die Auswertung nicht tut:**

- **Sie schreibt nichts ins Postfach.** Das Postfach wird schreibgeschützt
  geöffnet; nichts wird als gelesen markiert, verschoben oder gelöscht. Wie weit
  gelesen wurde, merkt sich die Instanz selbst. Der erste Durchgang sieht die
  letzten 30 Tage durch.
- **Sie sperrt nicht bei vorübergehenden Fehlern.** „Delayed Mail (still being
  retried)", volles Postfach, Server gerade nicht erreichbar: Das kann morgen
  anders sein. Gesperrt wird nur bei endgültigen Fehlern (Status 5.x.x).
- **Sie sperrt nur für Mails von ConvoyPlan.** Jede Mail der Instanz trägt eine
  Kennung, die zum Empfänger passt. Ein Rückläufer zu einer Mail, die jemand
  von Hand aus demselben Postfach geschrieben hat, sperrt nichts. Ältere
  Rückläufer zu Mails von vor dieser Funktion zählen im stündlichen Abruf
  deshalb auch nicht — siehe nächster Abschnitt.

### Ältere Rückläufer übernehmen

Rückläufer zu Mails, die vor der Rückläufer-Auswertung verschickt wurden, tragen
die Kennung noch nicht. Unter **Ältere Rückläufer übernehmen** in derselben
Karte lassen sie sich einmalig übernehmen. Statt der Kennung gelten drei
strengere Bedingungen:

- endgültig zurückgekommen (Status 5.x.x),
- die ursprüngliche Mail kam vom eingestellten Absender (SMTP „Absender-Adresse"),
  und die zurückgewiesene Adresse steht in ihrem Empfängerfeld,
- ConvoyPlan kennt die Adresse — als Konto oder als Demo-Anfrage. Ein gefälschter
  Rückläufer kann so höchstens eine Adresse sperren, an die ConvoyPlan ohnehin
  schreibt.

**Postfach durchsuchen** sieht ein Jahr zurück und zeigt eine Vorschau; gesperrt
wird dabei nichts. **Ausgewählte sperren** liest das Postfach noch einmal und
sperrt nur, was dort weiterhin als Rückläufer gilt. Der Vorgang steht im
Audit-Log (`email.sperre.altbestand`); der Stand des stündlichen Abrufs bleibt
unberührt.

**Gesperrte Adressen** stehen in derselben Karte mit dem Grund des
Empfängerservers (z. B. `5.1.1 — The email account … does not exist`).
**Entsperren** ist richtig, wenn das Postfach wieder eingerichtet oder die
Adresse im Konto korrigiert wurde; kommt erneut ein Rückläufer, wird sie
wieder gesperrt. Ein Jahr nach dem letzten Rückläufer verfällt eine Sperre
von selbst (`RETENTION_EMAIL_SPERREN_DAYS`, Standard 365).

Will ein Superadmin einem gesperrten Konto ein neues Passwort per Mail
schicken, sagt das Admin-Portal, dass und warum die Adresse gesperrt ist. Die
Demo-Nachfrage an eine gesperrte Adresse entfällt.
