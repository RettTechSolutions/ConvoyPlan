# Verbindungsprotokoll

Anlass: Besatzungen mit der iPhone-App meldeten, dass ihre Position öfter ausbleibt. Von außen sehen Funkloch,
vom System angehaltene App und entzogene Freigabe gleich aus. Wer die Ursache sucht, braucht beide Seiten.

## Was festgehalten wird

Eine Tabelle, `verbindungs_ereignisse` (Migration `0113`): Konvoi, Fahrzeug, Zeit, Art, Grund, Dauer, Geräte-Hash,
Fassung der App. **Keine Koordinaten, kein Tempo, kein Slug, keine Gerätekennung im Klartext.**

| Quelle | Art | Grund |
|---|---|---|
| Server | `verbunden` | |
| Server | `getrennt` | `geschlossen`, `abgerissen`, `neustart` (aus dem Schließcode) |
| Server | `luecke` | `verbunden` (Kanal stand, Telefon ortete nicht), `getrennt` (Weg fehlte), `tracker` (Tracker schwieg) |
| App | `start` | `background`, `foreground` |
| App | `ende`, `app_beendet`, `vorn`, `hinten`, `ortung_stumm`, `hindernis_weg` | |
| App | `hindernis` | `services-disabled`, `foreground-denied`, `ungenau` |

Was der Server sieht, gilt für jeden Fahrer-Link, auch im Browser und mit älteren Apps. Protokoll der App:
`docs/tracking-app-plan.md`, „Verbindungsprotokoll“.

## Entscheidungen

- **Eine Lücke beginnt bei 180 s**, wie „Funkstille“ in der Tracking-Ansicht, und endet bei 24 h. Steht nach der letzten
  Position ein `ende`, ist es keine.
- **Es kostet keine Position.** Geschrieben wird danach und in eigener Transaktion; während der Fahrt kommt keine Abfrage
  dazu (`_zuletzt`).
- **Sichtbar für `admin` und `planer`**, in der Tracking-Ansicht. Kein MCP-Werkzeug, nicht am Link.
- **14 Tage** (`RETENTION_VERBINDUNG_DAYS`). Es zeigt mittelbar, wann jemand die App vorn hatte. Zur Fehlersuche reicht das,
  zur Verhaltenskontrolle ist es nicht da.
- **Höchstens 120 Ereignisse je Fahrzeug und Stunde.** Ein Link ist kein Schreibrecht auf die Platte.
