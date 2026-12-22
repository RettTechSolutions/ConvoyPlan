# Fahrzeugverwaltung

## Fahrzeug anlegen

1. Tab **Fahrzeuge** in der Planung → **+ Neu**
2. Optional eine **Vorlage** antippen: Pkw, Mini-Bus, 7,5 t, 16 t oder 40 t
3. Namen eintragen, Werte prüfen, **Speichern**

Zum Bearbeiten öffnet ✏️ denselben Dialog.

### Vorlagen

Eine Vorlage füllt Höhe, Breite, Länge, Gewicht und Achslast. Alles bleibt änderbar.

| Vorlage | Höhe | Breite mit Spiegeln | Länge | Gewicht | Achslast |
|---|---|---|---|---|---|
| Pkw | 170 cm | 210 cm | 490 cm | 2.500 kg | 1.400 kg |
| Mini-Bus | 280 cm | 245 cm | 600 cm | 3.500 kg | 2.250 kg |
| 7,5 t | 340 cm | 290 cm | 850 cm | 7.500 kg | 5.600 kg |
| 16 t | 360 cm | 300 cm | 950 cm | 16.000 kg | 11.500 kg |
| 40 t | 400 cm | 300 cm | 1.875 cm | 40.000 kg | 11.500 kg |

> **Das sind Richtwerte, keine Daten deines Fahrzeugs.** Aufbauten, Dachgepäck und Blaulicht machen schnell 20 cm aus. Höhe und Breite nachmessen, Gewicht und Achslast aus dem Fahrzeugschein übernehmen.

### Stammdaten

| Feld | Beschreibung |
|------|-------------|
| **Name** | Bezeichnung des Fahrzeugs (z. B. „GKW 1") |
| **Funkrufname** | Taktische Kennung (z. B. „Florian Muster 48/1") |
| **Kennzeichen** | Amtliches Kennzeichen |

### Abmessungen & Gewicht

| Feld | Beschreibung |
|------|-------------|
| **Höhe** | Fahrzeughöhe in cm — die Route meidet Unterführungen unter dem höchsten Fahrzeug im Verband (siehe [Durchfahrtshöhen](Konvoi-Planung#durchfahrtshöhen)) |
| **Länge** | Fahrzeuglänge in cm |
| **Breite mit Spiegeln** | Tatsächliche Breite in cm, mit ausgeklappten Spiegeln. Der Fahrzeugschein nennt die Breite *ohne* Spiegel (bei Lkw meist 255 cm, mit Spiegeln rund 300 cm). ConvoyPlan warnt damit vor engen [Autobahnbaustellen](Konvoi-Planung#autobahn-baustellen-und-sperrungen) |
| **Gewicht** | Gesamtgewicht in kg — die Route meidet Gewichtsgrenzen unter dem schwersten Fahrzeug im Verband (siehe [Gewichtsgrenzen](Konvoi-Planung#gewichtsgrenzen)); das zulässige Gesamtgewicht ist die sichere Angabe |
| **Größte Achslast** | Last der am stärksten belasteten Achse in kg (Fahrzeugschein: zulässige Achslast, der größte Wert) — die Route meidet Achslastgrenzen (Zeichen 263) unter der größten Achslast im Verband |

### Kraftstoffdaten

| Feld | Beschreibung |
|------|-------------|
| **Tankinhalt** | Maximales Tankvolumen in Litern |
| **Verbrauch** | Kraftstoffverbrauch in L/100 km |
| **Aktueller Füllstand** | Aktuell verfügbarer Kraftstoff in Litern |

> Die Kraftstoffdaten werden für die automatische **Kraftstoffanalyse** und die Empfehlung eines Tankstopps verwendet.

### Regelbesatzung

| Feld | Beschreibung |
|------|-------------|
| **F** | Führer der üblichen Besatzung |
| **U** | Unterführer |
| **M** | Mannschaften |

Die Regelbesatzung gehört zum Fahrzeug und wird einmal eingetragen — in der
Notation `Führer/Unterführer/Mannschaften`, also etwa `0/1/8` für eine
Gesamtstärke von 9. Wird das Fahrzeug einem Konvoi zugewiesen, übernimmt
ConvoyPlan sie dort als **Sollstärke**; für den einzelnen Marsch bleibt sie in
der Tabelle *Sollstärke* änderbar (Tab **Fahrzeuge**, unterhalb der
Marschfolge).

Bleiben die Felder leer, heißt das **nicht angegeben** — nicht „unbesetzt".
Wer ein Feld beim Bearbeiten leert, löscht die Angabe wieder; `0/0/0` ist
dagegen eine Aussage und bedeutet „fährt unbesetzt". Das gilt für die übrigen
Fahrzeugdaten genauso: **was im Formular steht, wird gespeichert** — ein
geleertes Feld löscht den alten Wert. (Ausgenommen sind **Name** und
**Antriebsart**; sie müssen gesetzt bleiben.)

Eine später geänderte Regelbesatzung gilt für neue Zuweisungen; bereits
geplante Konvois behalten ihre Sollstärke, damit ein fertiger Marschbefehl
nicht nachträglich anders aussieht.

---

## Fahrzeug einem Konvoi zuweisen

1. Öffne den gewünschten Konvoi
2. Wechsle zum Tab **Fahrzeuge**
3. Klicke auf **Fahrzeug hinzufügen** und wähle ein Fahrzeug aus
4. Lege die **Sonderfunktion** und die **Position** in der Formation fest
5. Die **Sollstärke** steht bereits da, wenn das Fahrzeug eine Regelbesatzung hat

### Sonderfunktionen

| Funktion | Bedeutung |
|----------|-----------|
| **Spitzenführer** | Führendes Fahrzeug an der Spitze des Konvois |
| **Schließender** | Letztes Fahrzeug, sichert das Ende des Verbands |
| **Sanitäter** | Medizinisches Fahrzeug |
| **Ablaufführer** | Verantwortlicher für den Marschabschnitt |

### Formationsreihenfolge

Die Reihenfolge der Fahrzeuge im Konvoi kann per **Drag & Drop** angepasst werden. Die Positionsnummer bestimmt die Reihenfolge im PDF-Marschbefehl und in der Fahrzeugliste.

---

## Mobiler Kontakt

Pro Fahrzeugzuweisung kann eine **Mobiltelefonnummer** eingetragen werden. Diese wird im Marschbefehl ausgegeben und dient als Kontaktdaten für den Einsatz.

---

## Fahrzeuge aus anderen Organisationen

Mitglieder derselben Organisation können Fahrzeuge aus dem gemeinsamen Fahrzeugpool nutzen. Fahrzeuge sind innerhalb einer Organisation sichtbar und können von allen berechtigten Planern zugewiesen werden.

---

## Nächste Schritte

- [Live-Tracking starten →](Live-Tracking)
- [Marschbefehl exportieren →](Marschbefehl-Export)
