# Private Freigabekarte: Fotos aus Foto-Link und WhatsApp in Telegram freigeben

Stand: 26. Dezember 2026. **Freigegeben** („Ja, mit Schalter und Hinweis ist das ok“, danach „Mach alles fertig“). Vorgabe des
Auftraggebers: eine private Karte vom Bot an die Presse, mit Foto und Knöpfen,
nicht in der Gruppe.

## Wozu

Beiträge aus Telegram gibt die Presse mit einem Knopfdruck in der Gruppe frei.
Beiträge aus Foto-Link und WhatsApp bekommen dort nur eine Hinweiszeile, für die
Freigabe muss sie in den Browser. In der Gruppe soll das so bleiben: Über den
Foto-Link kann jeder mit dem QR-Code etwas schicken, und die Gruppe ist größer als
die Presse.

## Ziele

- Eingetragene Presseleute sehen jeden wartenden Beitrag aus Foto-Link und
  WhatsApp im **Privatchat mit dem Bot** und entscheiden dort.
- Entscheidet einer, sehen es alle anderen auf ihrer Karte, auch wenn die
  Entscheidung im Browser oder Org-Admin fiel.
- Anstößiges springt niemanden an: Bilder neuer Geräte kommen verdeckt.

## Nicht-Ziele

- Keine Karte in der Gruppe, die Hinweiszeile bleibt.
- Kein Ersatz für Presse-Link und Org-Admin. Wer kein Telegram hat, verliert nichts.
- Karten für Beiträge aus Telegram bleiben in der Gruppe, wie sie sind.

## Ansätze

| | Idee | Für und Wider |
|---|---|---|
| **A (Vorschlag)** | Eigene Karte je Presseperson im Privatchat | Foto und Knöpfe am selben Ort. Braucht eine Tabelle für die Karten und das Nachziehen bei allen |
| B | Karte mit verdecktem Bild in der Gruppe | Wenig Aufwand, aber jeder in der Gruppe kann das Bild aufdecken |
| C | Privat nur ein Knopf, der die Presse-Ansicht im Browser öffnet | Kein Bild bei Telegram. Dafür stünde ein dauerhafter Zugang im Chat, oder jeder müsste sich im Browser anmelden |

## Die wichtigste Entscheidung: Die Fotos gehen dann zu Telegram

Der Foto-Link verspricht heute, dass Fotos nur an die eigene Instanz gehen. Mit der
Karte schickt der Bot sie an Telegram, **auch solche, die noch niemand geprüft hat**
und deren Absender Telegram bewusst nicht benutzt. Deshalb:

- **Schalter je Aktionsseite**, Standard **aus**: „Fotos aus Foto-Link und WhatsApp
  der Presse privat in Telegram zeigen“.
- Ist er an, sagt die Seite `/foto` das vor dem Abschicken: „Zur Prüfung geht das
  Foto über Telegram an die Pressestelle.“
- Verschickt wird nur die verkleinerte Fassung ohne Metadaten. Keine Koordinate und
  keine Kennung des Geräts.

## Wer eine Karte bekommt

- Wer als Presse **dieser** Seite eingetragen ist und den Bot privat gestartet hat.
  Ein Bot darf niemanden zuerst anschreiben.
- Der Startlink aus dem Org-Admin (`presse_startlink`) erledigt beides. Wer sich in
  der Gruppe mit `/presse CODE` einträgt, bekommt dort einen Knopf „Karten privat
  bekommen“.
- Der Org-Admin zeigt je Person „bekommt Karten“ oder „Bot noch nicht gestartet“.
- `/karten aus` und `/karten an` im Privatchat, je Person. Antwortet Telegram mit
  403 (blockiert), gilt die Person als nicht gestartet, bis sie wieder schreibt.

## Die Karte

```
[ Foto, bei neuem Gerät verdeckt ]
Konvoi Bosnien · Foto-Link · neues Gerät
27.12., 14:50 Uhr · Ort aus GPS
„Pause am Tauern“
1 von 4 Fotos

[ Alle 4 zeigen ]
[ ✅ Freigeben ] [ ❌ Ablehnen ]
[ ✏️ Text ]      [ 🚫 Gerät sperren ]
```

- **Verdeckt** heißt Telegrams Spoiler (`has_spoiler`), ein Tipp deckt auf.
- **Mehrere Fotos:** Alben tragen in Telegram keine Knöpfe. Die Karte zeigt das
  erste Foto, „Alle 4 zeigen“ schickt den Rest als Album. Wer vorher auf
  *Freigeben* tippt, wird einmal gefragt: „3 Fotos hast du noch nicht gesehen.
  Trotzdem freigeben?“ Dieselbe Regel gilt im Browser.
- **Videos:** Standbild und ein Knopf „Video zeigen“.
- *Gerät sperren* fragt nach und gibt es nur beim Foto-Link. Entsperren bleibt beim
  Org-Admin.
- **Nach der Entscheidung** steht statt der Knöpfe, wer wann entschieden hat, bei
  freigegebenen Beiträgen mit *Zurückziehen*. Bei einer Ablehnung verschwindet das
  Bild aus allen Chats: Der Bot ersetzt es durch ein neutrales Bild. Löschen kann ein
  Bot nur 48 Stunden lang, ersetzen ohne Frist (Bot-API 10.5).

## Regeln

- **Jeder Knopfdruck wird neu geprüft**: noch Presse dieser Seite, Schalter an, Modul
  frei, Karte gehört zu dieser Person. `callback_data` wird nichts geglaubt.
- **Eine Stelle für Übergänge:** Die privaten Knöpfe gehen über
  `aktionsseite_freigabe.aendern`. Damit gelten Protokoll, „Gerät ist jetzt bekannt“
  und die Verzögerung ohne eigene Regeln.
- **Zwei tippen gleichzeitig:** Der Erste gewinnt, der Zweite liest „Schon erledigt“
  und sieht den neuen Stand.
- **Wer ausgetragen wird**, dessen Karten verlieren die Knöpfe, und die Bilder werden
  entfernt.
- **Nicht im Sekundentakt klingeln:** Die erste Karte kommt mit Ton, weitere
  innerhalb von 15 Minuten stumm (`PRESSE_HINWEIS_PAUSE`). Höchstens zehn offene
  Karten je Person und Seite, danach eine Zeile „14 weitere warten im Presse-Link“.
  Wird eine Karte erledigt, rückt die älteste nach.
- Drosselt Telegram, wird aus dem dann gültigen Stand nachgeholt, wie bei
  `karten_nachholen`.
- Die Hinweiszeile in der Gruppe bleibt, auch weil sie Leute erreicht, die den Bot
  nicht gestartet haben.

## Daten

- `public_trackers.presse_karten_privat` (bool, Standard aus).
- `public_tracker_presse`: `privat_seit` (Bot gestartet, NULL = nein),
  `karten_aus` (bool), `karte_laut_at` (letzte Karte mit Ton).
- Neue Tabelle `public_tracker_presse_karten`: Organisation, Beitrag (SET NULL),
  Telegram-Kennung der Person, `message_id`, weitere Nachrichten des Albums, SHA-256
  des gezeigten Stands, `faellig_ab`. Eindeutig je Beitrag und Person. SET NULL statt
  CASCADE: Verschwindet der Beitrag, muss der Bot das Bild im Chat noch entfernen.
- Die Tabelle steht in `NICHT_EXPORTIERT`, wie alles aus Telegram.

Nachgezogen wird in einem Durchgang der Bot-Schleife, der den gewünschten Stand mit
dem Hash vergleicht, wie `anleitungen_nachziehen`. So wirkt jede Entscheidung auf
alle Karten, egal wo sie fiel, und kein Freigabeweg muss die Karten kennen.

## Tests

Mit gestellter Bot-API wie `test_aktionsseite_telegram.py`:

- Schalter aus: kein einziger Aufruf mit Bild. Schalter an: nur an gestartete Presse
  dieser Seite, nie in die Gruppe.
- Neues Gerät: verdeckt. Bekanntes Gerät: offen.
- Freigabe im Browser ändert alle Karten, Ablehnung entfernt die Bilder.
- Fremde Presse, ausgetragene Person, fremde Nachricht: Knopf wirkt nicht.
- Zwei gleichzeitige Tipps ergeben eine Entscheidung und einen Protokolleintrag.
- 403 hält niemanden sonst auf, 429 wird nachgeholt, elf Beiträge ergeben zehn
  Karten und eine Zeile.
- Ein freigegebenes Foto erscheint nicht früher als beim Weg über den Browser.
- `/foto` nennt Telegram genau dann, wenn der Schalter an ist.

## Entschieden

1. Ungeprüfte Fotos dürfen über Telegram an die Presse gehen, mit Schalter je
   Aktionsseite (Standard aus) und Hinweis auf `/foto`.
2. WhatsApp-Fotos laufen über denselben Schalter; dem Auftraggeber so genannt. Auch
   dort nennt der Bot beim Verbinden den Weg über Telegram, wenn der Schalter an ist.
3. Verdeckt ist ein Bild, solange von diesem Gerät (Foto-Link) bzw. diesem Absender
   (WhatsApp) noch nichts freigegeben wurde.
4. Schalter aus, `/karten aus`, ausgetragen oder Beitrag gelöscht: Der Bot nimmt das
   Bild und die Knöpfe aus jeder vorhandenen Karte.
