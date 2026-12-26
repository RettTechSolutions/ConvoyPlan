# WhatsApp für Fotos von unterwegs einrichten

Diese Anleitung ist für **Org-Admins** (und den Betreiber der Instanz). Sie
richtet WhatsApp als zweiten Eingang für Beiträge der
[Aktionsseite](Aktionsseite) ein: Fahrer schreiben Fotos, Videos und Links an die
WhatsApp-Business-Nummer eurer Organisation; freigegeben wird im Browser, mit dem
[Presse-Link](Presse-Link) oder im Org-Admin, auf Wunsch auch
[privat in Telegram](#freigabe-auch-in-telegram). Was Fahrer tun, steht in
[Fotos aus dem Konvoi posten (WhatsApp)](WhatsApp-Fotos-posten). Sollen Fahrer nur
Fotos schicken, geht es ohne Meta-Konto und ohne Business-Nummer: mit dem
[Foto-Link](Foto-Link).

## Was ihr braucht

- Eine **von außen erreichbare Instanz** mit gültigem HTTPS-Zertifikat. Meta
  schickt Nachrichten per Webhook an eure Adresse; abfragen kann ConvoyPlan sie
  nicht. Hinter einem Cloudflare-Tunnel geht das, ein reiner Heim-Anschluss ohne
  Adresse von außen nicht. Es gibt kein Relay.
- Eine **Telefonnummer für WhatsApp Business**, die bei Meta (Cloud API)
  registriert ist, und ein Konto bei [Meta for Developers](https://developers.facebook.com/apps).
- Die korrekte **`APP_BASE_URL`** der Instanz: Die Webhook-Adresse wird daraus
  gebildet.
- Das Modul **Aktionsseiten** der Organisation und die Rolle *Admin*.

Meta ist dabei Auftragsverarbeiter der Organisation: Nachrichten laufen über
deren Server. Dazu [Sicherheit und Datenschutz](Sicherheit-und-Datenschutz#whatsapp-fotos-von-unterwegs).

## Einrichten

**Org-Admin → Aktionsseiten**, oben die Karte **WhatsApp für Fotos von
unterwegs**. Sie führt durch dieselben Schritte:

1. **Meta-App anlegen.** In Meta for Developers eine App vom Typ *Business*
   anlegen und das Produkt *WhatsApp* hinzufügen.
2. **Systemnutzer und Token.** In den *Business-Einstellungen → Systemnutzer*
   einen Systemnutzer anlegen und ein Token **ohne Ablauf** mit der Berechtigung
   `whatsapp_business_messaging` erzeugen.
3. **In ConvoyPlan eintragen:** *Telefonnummer-ID*, *WhatsApp-Business-Konto-ID*,
   *Systemnutzer-Token* und das *App-Secret* (Meta-App → *App-Einstellungen →
   Allgemeines*). **Prüfen und speichern** fragt die Nummer bei Meta ab. Token
   und App-Secret werden verschlüsselt gespeichert und nie wieder angezeigt.
4. **Webhook bei Meta eintragen.** Die Karte zeigt jetzt die **Callback-URL**
   und das **Verifizierungstoken**. In der Meta-App unter *WhatsApp →
   Konfiguration* beides eintragen, bestätigen lassen und das Feld **`messages`**
   abonnieren.

Die Callback-URL hat die Form

```
{APP_BASE_URL}/api/whatsapp/webhook/{schlüssel}
```

Der Schlüssel im Pfad gehört zu eurer Organisation und wird beim Einrichten
erzeugt. So kennt ConvoyPlan das App-Secret schon, bevor es eine Nachricht liest,
und jede Organisation darf ihre eigene Meta-App haben.

> **Das Verifizierungstoken steht nur direkt nach dem ersten Einrichten da.**
> Kopieren und bei Meta eintragen, dann *Fertig*. Wer es verliert, trennt
> WhatsApp und richtet neu ein (mit neuer Webhook-Adresse). Beim späteren
> **Zugang ersetzen** (neues Token oder Secret) bleibt das bisherige gültig.

### Der Status der Karte

| Anzeige | Bedeutung |
|---|---|
| 🟢 bereit | Meta nimmt Zugang und Nummer an. |
| 🟡 noch nicht geprüft | Gespeichert, aber noch nicht erfolgreich geprüft. |
| 🔴 WhatsApp lehnt den Zugang ab | Token oder Nummer stimmen nicht; die Karte nennt Metas Meldung. |

Steht die Karte auf „ausgeschaltet (`WHATSAPP_ENABLED`)“, hat der Betreiber den
Eingang auf diesem Server abgeschaltet: Einrichten geht, Nachrichten werden aber
erst angenommen, wenn er ihn einschaltet.

**Trennen** entfernt Zugang und Webhook-Adresse; verbundene Fahrer, Beiträge und
Seiten bleiben. Ein neues Einrichten braucht eine neue Webhook-Adresse.

## Konvois verbinden

Unter **Fotos von unterwegs**, Abschnitt **WhatsApp**, steht jeder Konvoi der
Seite:

1. **WhatsApp-Link** erzeugt Code, Link (`https://wa.me/<nummer>?text=verbinden …`)
   und **QR-Code**. Der Code gilt **24 Stunden** und ist **mehrfach nutzbar** — ein
   QR-Code (auch zum Ausdrucken) reicht für alle Fahrer eines Konvois.
2. Link oder QR-Code an die Fahrer geben. Sie tippen, drücken in WhatsApp
   *Senden* und sind verbunden. Der Telegram-Code `/verbinden` gilt in WhatsApp
   **nicht**, und umgekehrt.
3. Daneben steht die **Zahl** verbundener Nummern — nie die Nummern selbst.
   **alle trennen** beendet alle Verbindungen des Konvois; wer wieder schreiben
   will, verbindet sich neu.

Wer den Link hat, kann Beiträge **einreichen**, nicht freigeben — die Presse
prüft jeden.

## Im Betrieb

- **Freigabe im Browser.** WhatsApp-Beiträge bekommen in Telegram-Gruppen keine
  Karte. Freigegeben wird mit dem [Presse-Link](Presse-Link), im Org-Admin oder über
  die [privaten Karten](#freigabe-auch-in-telegram); im Browser steht an jedem Beitrag, woher er kam (**WhatsApp**, **Telegram** oder **Foto-Link**).
- **Gemischte Konvois:** Hat ein Konvoi auch eine Telegram-Gruppe, schreibt der
  Bot dort eine Zeile mit der Zahl der Beiträge, die im Browser auf Freigabe
  warten. Beiträge aus WhatsApp und aus dem [Foto-Link](Foto-Link) zählt er
  zusammen. Siehe
  [Presse: Beiträge aus Telegram freigeben](Telegram-Presse-Freigabe#foto-link-und-whatsapp-der-hinweis-in-der-gruppe).
- **Dieselben Regeln wie Telegram:** Bilder werden neu kodiert (ohne GPS),
  Videos laufen durch den Dienst `medien`, Links werden bereinigt;
  Verzögerung, Platzierung und Tagesgrenzen gelten. Die Tagesgrenzen (300 Fotos,
  50 Videos, 100 Links in 24 Stunden) zählen je Konvoi **und Kanal**.
- **Alben:** Bilder derselben Nummer innerhalb von 30 Sekunden nach dem ersten
  sind ein Beitrag. **Weitergeleitetes** wird verworfen, **Bearbeiten und
  Löschen** in WhatsApp werden nicht ausgewertet.
- **Ohne `medien`** (`MEDIEN_URL=` leer) sagt die Nummer einmal am Tag, dass sie
  nur Fotos und Links annimmt.
- **Antworten an Fahrer** gehen nur innerhalb von 24 Stunden nach deren letzter
  Nachricht — das ist die kostenlose Frist bei Meta. ConvoyPlan verschickt keine
  bezahlten Vorlagen-Nachrichten. Die Benachrichtigung „ist jetzt öffentlich“ kommt entsprechend nur,
  wenn der Fahrer innerhalb dieser 24 Stunden geschrieben hat.
- **Wenn Meta kurz nicht antwortet:** Ein Bild oder Video, das nicht abgeholt
  werden konnte, wird nach etwa 0, 2 und 4 Minuten erneut versucht und dann
  verworfen; der Absender bekommt die Bitte, es noch einmal zu schicken.

## Freigabe auch in Telegram

Nutzt die Organisation auch den Telegram-Bot, kann sie im Formular der Aktionsseite
**Fotos aus Foto-Link und WhatsApp der Presse privat in Telegram zeigen** einschalten
(von Haus aus aus). Die eingetragene Presse bekommt dann
[private Karten](Telegram-Presse-Freigabe#private-karten-foto-link-und-whatsapp).

- Auch ungeprüfte Bilder gehen dann über Telegram. Der Bot sagt das den Fahrern in der
  Antwort auf `verbinden`.
- **Fahrer, die vorher verbunden waren, müssen noch einmal `verbinden CODE` schicken**,
  sonst bleiben ihre Beiträge nur im Browser. Verteilt dafür einen frischen Link.
- Beiträge von vor dem Einschalten kommen nicht nach Telegram.

## Datenschutz in Kürze

- Nummern liegen nur als Hash und verschlüsselt in der Datenbank, nie im Klartext,
  nie im Log, nie im Export, nie beim EventTracker, nie in der Presse-Ansicht.
- Eine Verbindung endet spätestens **14 Tage nach der letzten Nachricht**.
- Eingegangene, noch nicht verarbeitete Nachrichten (verschlüsselt) werden nach
  spätestens 24 Stunden gelöscht, verarbeitete sofort.

Einzelheiten und die Einordnung von Meta: [Sicherheit und Datenschutz](Sicherheit-und-Datenschutz#whatsapp-fotos-von-unterwegs).

## Für Betreiber

| Variable | Standard | Wirkung |
|---|---|---|
| `WHATSAPP_ENABLED` | `true` | `false`: Webhook und Versand ruhen, eingetragene Zugänge bleiben. Das **Aufräumen** (Fristen, siehe oben) läuft trotzdem. |
| `WHATSAPP_API_URL` | `https://graph.facebook.com/v26.0` | Nur für Tests ändern. |
| `APP_BASE_URL` | – | Grundlage der Webhook-Adresse. |

Der Webhook prüft die Signatur (`X-Hub-Signature-256`, HMAC mit dem App-Secret
der Organisation) vor jedem Parsen; ohne passende Signatur nimmt er nichts an
(401). Eine unbekannte Adresse gibt 404. Dass die Instanz-Adresse damit auch
Meta bekannt ist, ist der Preis des Webhooks.

## Kurz gefragt

**Meta meldet beim Eintragen des Webhooks einen Fehler.** Stimmen Callback-URL
(Schlüssel im Pfad!) und Verifizierungstoken? Ist die Instanz von außen
erreichbar und `APP_BASE_URL` richtig? Das Token gibt es nur einmal — im Zweifel
trennen und neu einrichten.

**Es kommt nichts an.** Ist das Feld `messages` abonniert? Steht die Karte auf
grün, und ist `WHATSAPP_ENABLED` an? Verwechselt nicht die Nummer: Nachrichten
an eine andere Nummer derselben Meta-App werden verworfen.
