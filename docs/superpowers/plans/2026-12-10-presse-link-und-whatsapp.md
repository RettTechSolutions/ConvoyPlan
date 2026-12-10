# Presse-Link und WhatsApp-Eingang: Umsetzungsplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Ziel:** Die Presse gibt Beiträge ohne Konto über einen Link im Browser frei.
Fahrer ohne Telegram schicken Fotos, Videos und Links per WhatsApp.

**Architektur:** Teil 1 zieht die Freigabelogik aus `beitrag_aendern` in einen
Dienst, den Admin-Route und neue öffentliche Presse-Routen teilen. Ein
Mail-Hinweis kommt aus einer Schleife. Teil 2 zieht das Anlegen von Beiträgen
aus `aktionsseite_telegram.py` in `aktionsseite_beitrag.py` und baut daneben
ein WhatsApp-Modul: Webhook nimmt an und schreibt in eine Warteschlange, eine
Schleife verarbeitet. Telegram bleibt bis auf Importe unverändert.

**Technik:** FastAPI, SQLAlchemy 2 async, Alembic, PostgreSQL, httpx
(`MockTransport` in Tests), SvelteKit, Playwright.

**Entwurf:** `docs/superpowers/specs/2026-12-10-presse-link-und-whatsapp-design.md`.
Wer eine Aufgabe umsetzt, liest den Entwurf mit. Der Plan begründet nichts
neu, was dort steht.

## Globale Vorgaben

- Telegram-Tests (`tests/test_aktionsseite_*.py`) laufen nach jeder Aufgabe
  unverändert grün. Erlaubt sind nur geänderte Importe.
- Presse-Token: `secrets.token_urlsafe(32)`, gespeichert nur als SHA-256,
  Vergleich über den Hash-Index (kein Klartext in der DB).
- Presse-Link-Ablauf: höchstens `valid_until + 7 Tage`, ohne `valid_until`
  höchstens 90 Tage. Höchstens 5 E-Mail-Adressen je Link.
- WhatsApp-Code: `art = 'whatsapp'`, 24 h gültig, mehrfach nutzbar.
  Telegram-`verbinden` bleibt 15 min und einmalig.
- `PRESSE_HINWEIS_PAUSE = timedelta(minutes=15)`, `ALBUM_FENSTER = timedelta(seconds=30)`,
  `WA_VERBINDUNG_MAX_RUHE = timedelta(days=14)`, `WA_ANTWORTFENSTER = timedelta(hours=24)`,
  `WA_EINGANG_VERSUCHE = 3`.
- Tagesgrenzen: `BILDER_JE_TAG = 300`, `VIDEOS_JE_TAG = 50`, `LINKS_JE_TAG = 100`,
  gezählt je Konvoi **und** Kanal.
- Telefonnummern nie im Klartext in DB, Log, Export, Presse-Ansicht oder
  EventTracker. Im Log höchstens `wa_hash[:8]`.
- Keine Vorlagen-Nachrichten an Fahrer. Geschrieben wird nur, solange
  `letzte_nachricht_at` weniger als 24 h zurückliegt.
- Kein ffmpeg/PyAV im Backend. Videos nur über `aktionsseite_video` und den
  Medien-Container.
- Neue Umgebungsvariablen in `config.py`, `.env.example` und in der
  Doku zur Einrichtung. `whatsapp_enabled: bool = True`,
  `whatsapp_api_url: str = "https://graph.facebook.com/v<aktuell>"`
  (zum Zeitpunkt der Umsetzung die aktuelle Graph-API-Version laut Metas
  Changelog eintragen).
- Texte, Kommentare und Commit-Nachrichten auf Deutsch, im Ton des Repos.

## Prüfschwerpunkte

Was der Entwurf impliziert, aber leicht durchrutscht. Der Test dazu steht
jeweils in der genannten Aufgabe.

1. **Gesperrter Link mit noch offenem Tab**: Die nächste Aktion gibt 404, nicht
   „Schon erledigt“. → Aufgabe 4, `test_gesperrt_wirkt_sofort`.
2. **Meta wiederholt denselben Webhook** (auch gleichzeitig auf zwei Knoten):
   Es entsteht genau ein Beitrag. → Aufgabe 12, `test_dublette_ein_eintrag`, und
   Aufgabe 13, `test_zwei_laeufe_ein_beitrag`.
3. **Album über die Fenstergrenze**: Ein 31. Sekunde nach dem ersten
   eintreffendes Bild wird ein neuer Beitrag. Ein Album aus mehr als
   `BILDER_JE_BEITRAG` Bildern wird ebenfalls geteilt, nicht beschnitten. →
   Aufgabe 13, `test_album_fenster`.
4. **Fahrer verbindet sich neu mit einem anderen Konvoi**, während Bilder des
   alten noch in der Warteschlange liegen: Die schon angenommenen gehören zum
   alten Konvoi. → Aufgabe 13, `test_umverbinden_mitten_im_schwung`.
5. **Absender ohne Profilnamen oder mit Steuerzeichen/Emoji im Namen**: Kein
   Fehler, Name gekürzt und bereinigt wie in Telegram. → Aufgabe 13,
   `test_profilname_bereinigt`.

---

## Dateien

**Teil 1**
- Neu `backend/app/services/aktionsseite_freigabe.py`: Übergänge, Text, Termin
  eines Beitrags, für alle Wege gleich.
- Neu `backend/app/services/aktionsseite_presse.py`: Presse-Links (anlegen,
  prüfen, sperren) und Mail-Hinweis.
- Neu `backend/app/api/routes/aktionsseite_presse.py`: Admin-Routen der Links
  und öffentliche `/api/presse/{token}/…`.
- Neu `backend/alembic/versions/0090_presse_links.py`.
- Ändern `backend/app/models/public_tracker.py`, `backend/app/api/routes/aktionsseite_telegram.py`
  (`beitrag_aendern` nutzt Freigabe-Dienst), `backend/app/main.py`,
  `backend/app/services/org_export.py`.
- Frontend: neu `frontend/src/routes/presse/[token]/+page.svelte`,
  `frontend/src/lib/components/PresseFreigabe.svelte` (Beitragsliste, aus
  `FotosVonUnterwegs.svelte` herausgelöst und dort wiederverwendet),
  `frontend/src/lib/components/PresseLinks.svelte` (Org-Admin);
  ändern `frontend/src/lib/api/index.ts`.

**Teil 2**
- Neu `backend/app/services/aktionsseite_beitrag.py`: Beitrag aus Bild, Video
  oder Link anlegen, Tagesgrenzen, Absendername.
- Neu `backend/app/services/whatsapp.py`: Draht zur Graph API und Signatur.
- Neu `backend/app/services/aktionsseite_whatsapp.py`: Verbinden, Verarbeiten,
  Bestätigen, Aufräumen, Schleife.
- Neu `backend/app/api/routes/aktionsseite_whatsapp.py`: Webhook und Org-Admin.
- Neu `backend/alembic/versions/0091_aktionsseite_whatsapp.py`.
- Ändern `backend/app/services/crypto.py` (`kennung_hash`),
  `backend/app/services/aktionsseite_telegram.py` (nutzt
  `aktionsseite_beitrag`, ruft Benachrichtigung der WhatsApp-Absender),
  `backend/app/models/public_tracker.py`, `backend/app/main.py`,
  `backend/app/config.py`, `.env.example`, `backend/app/services/org_export.py`.
- Frontend: neu `frontend/src/lib/components/WhatsAppKarte.svelte`; ändern
  `AktionsseitenVerwaltung.svelte`, `FotosVonUnterwegs.svelte` (Quelle anzeigen),
  `frontend/src/lib/api/index.ts`.
- Doku: `wiki/WhatsApp-Fotos-posten.md`, `wiki/Presse-Link.md`,
  `wiki/WhatsApp-einrichten.md`, Änderungen an `wiki/Telegram-Presse-Freigabe.md`,
  `wiki/Sicherheit-und-Datenschutz.md`, `wiki/_Sidebar.md`, `CLAUDE.md`, `CHANGELOG.md`,
  `docs/handbuecher/build.py` (neue Seiten aufnehmen).

---

## Teil 1: Presse-Link

### Task 1 (Aufgabe 1): Freigabelogik als Dienst

**Dateien:**
- Neu: `backend/app/services/aktionsseite_freigabe.py`
- Ändern: `backend/app/api/routes/aktionsseite_telegram.py:439-502` (`beitrag_aendern`)
- Test: `backend/tests/test_aktionsseite_freigabe.py`

**Schnittstellen:**
- Erzeugt:
  ```python
  @dataclass(frozen=True)
  class Pruefer:
      user_id: uuid.UUID | None = None
      presse_link_id: uuid.UUID | None = None   # ab Aufgabe 2 gesetzt

  class FreigabeFehler(Exception):
      status: int        # 409 oder 422
      detail: str

  def aendern(post: PublicTrackerPost, seite: PublicTracker, *,
              aktion: str | None, text_public: str | None | _Leer,
              not_before: datetime | None | _Leer,
              wer: Pruefer, jetzt: datetime) -> list[tuple[str, dict]]
  ```
  Ändert `post` im Speicher und gibt die Audit-Ereignisse zurück, ohne zu
  committen. `_Leer` (Sentinel `LEER`) heißt: Feld nicht übergeben.
  Setzt bei einer Aktion `reviewed_by_user_id`, `reviewed_by_presse_link_id`
  (ab Aufgabe 2) aus `wer` und leert `reviewed_by_telegram_id`.
- `async def nachziehen(db, org_id: uuid.UUID, slug: str, post, jetzt) -> None`:
  Telegram-Karte aktualisieren (wenn Bot gültig) und `_vergessen(slug)`.

- [ ] **Schritt 1: Tests schreiben**

```python
def test_freigeben_setzt_pruefer_und_leert_telegram(): ...
    # post.status "wartet" → aendern(aktion="frei", wer=Pruefer(user_id=U))
    # → status "freigegeben", reviewed_by_user_id == U, reviewed_by_telegram_id is None,
    #   Ereignisse == [(tg.AUDIT_BEITRAG["frei"], {"von": "wartet"})]
def test_zweimal_freigeben_ist_409(): ...           # FreigabeFehler.status == 409, detail "Schon erledigt"
def test_termin_nach_oeffentlich_ist_409(): ...
def test_termin_ohne_zeitzone_ist_422(): ...
def test_termin_ueber_sieben_tage_ist_422(): ...
def test_termin_vor_regelzeit_wird_none(): ...
def test_text_setzt_edited_flag(): ...
def test_ablehnen_leert_public_since(): ...
```

- [ ] **Schritt 2: Ausführen, schlägt fehl**

Run: `cd backend && pytest tests/test_aktionsseite_freigabe.py -v`
Expected: FAIL, `ModuleNotFoundError: app.services.aktionsseite_freigabe`

- [ ] **Schritt 3: `aendern` und `nachziehen` umsetzen**, `beitrag_aendern` darauf umstellen

Die Logik ist die aus `beitrag_aendern` Zeile 461–494, unverändert im
Verhalten. Die Route übersetzt `FreigabeFehler` in `HTTPException`.

- [ ] **Schritt 4: Ausführen, alles grün**

Run: `cd backend && pytest tests/test_aktionsseite_freigabe.py tests/test_aktionsseite_telegram.py tests/test_aktionsseite_termin.py tests/test_aktionsseite_beitraege_oeffentlich.py -q`
Expected: alle PASS

- [ ] **Schritt 5: Commit**

```bash
git add backend/app/services/aktionsseite_freigabe.py backend/app/api/routes/aktionsseite_telegram.py backend/tests/test_aktionsseite_freigabe.py
git commit -m "Aktionsseite: Freigabe als Dienst, für Admin und künftigen Presse-Link"
```

### Task 2 (Aufgabe 2): Datenmodell Presse-Links

**Dateien:**
- Ändern: `backend/app/models/public_tracker.py`, `backend/app/models/__init__.py`,
  `backend/app/services/org_export.py`, `backend/app/services/aktionsseite_freigabe.py`
- Neu: `backend/alembic/versions/0090_presse_links.py`
- Test: `backend/tests/test_org_export.py` (bestehend), `backend/tests/test_aktionsseite_presse.py` (neu)

**Schnittstellen:**
- Erzeugt `PublicTrackerPresseLink` (Tabelle `public_tracker_presse_links`):
  `id: UUID PK`, `tracker_id: UUID FK public_trackers CASCADE, index`,
  `name: String(80)`, `token_hash: String(64) unique`,
  `expires_at: DateTime(tz)`, `revoked_at: DateTime(tz) | None`,
  `emails: ARRAY(String(254))`, server default `{}`,
  `hinweis_at: DateTime(tz) | None`,
  `created_by_id: UUID FK users SET NULL | None`, `created_at`.
  CHECK `cardinality(emails) <= 5`.
- `PublicTrackerPost.reviewed_by_presse_link_id: UUID | None`, FK SET NULL.
- `org_export`: Tabelle in `NICHT_EXPORTIERT`, Spalte
  `public_tracker_posts.reviewed_by_presse_link_id` in `_GEHEIM`.

- [ ] **Schritt 1: Test** `test_presse_link_entfaellt_mit_seite`: Seite löschen → Link weg; `test_pruefer_link_wird_null`: Link löschen → `reviewed_by_presse_link_id` is None.
- [ ] **Schritt 2: Ausführen, schlägt fehl** (`ImportError`).
- [ ] **Schritt 3: Modell, Migration `0090` (down_revision `0089`), Export-Einträge**; `aendern` setzt `reviewed_by_presse_link_id` aus `wer`.
- [ ] **Schritt 4: Ausführen**: `pytest tests/test_aktionsseite_presse.py tests/test_org_export.py tests/test_aktionsseite_freigabe.py -q`, dazu `alembic upgrade head && alembic downgrade -1 && alembic upgrade head` gegen die Test-DB. Expected: PASS, Migration hin und zurück ohne Fehler.
- [ ] **Schritt 5: Commit** `Aktionsseite: Tabelle für Presse-Links`.

### Task 3 (Aufgabe 3): Presse-Links im Org-Admin (Backend)

**Dateien:**
- Neu: `backend/app/services/aktionsseite_presse.py`, `backend/app/api/routes/aktionsseite_presse.py`
- Ändern: `backend/app/main.py` (Router **vor** `aktionsseite_router.org_router` einhängen, wie den Telegram-Router)
- Test: `backend/tests/test_aktionsseite_presse.py`

**Schnittstellen:**
- Dienst:
  ```python
  PRESSE_LINK_OHNE_ENDE = timedelta(days=90)
  PRESSE_LINK_NACHLAUF = timedelta(days=7)
  def hoechster_ablauf(seite: PublicTracker, jetzt: datetime) -> datetime
  def token_hash(token: str) -> str                   # sha256 hex
  async def anlegen(db, seite, *, name: str, expires_at: datetime | None,
                    emails: list[str], von: uuid.UUID, jetzt) -> tuple[PublicTrackerPresseLink, str]  # (Zeile, Klartext-Token)
  async def gueltig(db, token: str, jetzt) -> tuple[PublicTrackerPresseLink, PublicTracker] | None
  ```
  `gueltig` liefert `None`, wenn Link unbekannt, gesperrt, abgelaufen, Seite
  weg oder Modul `AKTIONSSEITEN` nicht freigegeben. Seite abgeschaltet oder
  abgelaufen zählt **nicht** als ungültig.
- Routen (Präfix `/api/org/aktionsseiten`, Admin, Modul):
  `GET /{tracker_id}/presse-links` → `list[PresseLinkZeile]` (`id, name, expires_at, revoked_at, emails, created_at, gueltig: bool`),
  `POST /{tracker_id}/presse-links` (`name`, `expires_at | None`, `emails`) → `PresseLinkNeu` (= Zeile + `link: str` mit `{PUBLIC_BASE_URL}/presse/{token}`),
  `DELETE /{tracker_id}/presse-links/{id}` → 204, setzt `revoked_at`.
  Audit: `org.aktionsseite.presse_link_angelegt`, `…_gesperrt`.

- [ ] **Schritt 1: Tests**

```python
async def test_link_nur_einmal_im_klartext(client, aktion): ...  # POST liefert link, GET nie, DB nur Hash
async def test_ablauf_wird_gekappt(...): ...       # valid_until=+3d, expires_at=+30d → expires_at == valid_until+7d
async def test_ohne_valid_until_hoechstens_90_tage(...): ...
async def test_mehr_als_fuenf_adressen_422(...): ...
async def test_adressen_ohne_smtp_422(...): ...    # detail nennt SMTP
async def test_nur_admin(...): ...                 # Mitglied ohne Admin → 403
async def test_gueltig_trotz_abgeschalteter_seite(...): ...
async def test_ungueltig_ohne_modul(...): ...
```

- [ ] **Schritt 2: Ausführen, schlägt fehl**: `pytest tests/test_aktionsseite_presse.py -v` → 404 / ImportError.
- [ ] **Schritt 3: Dienst und Routen umsetzen.** Adressen prüfen mit `email_plausibel` wie die übrigen Adressfelder.
- [ ] **Schritt 4: Ausführen, grün.**
- [ ] **Schritt 5: Commit** `Aktionsseite: Presse-Links anlegen und sperren`.

### Task 4 (Aufgabe 4): Öffentliche Presse-Routen

**Dateien:**
- Ändern: `backend/app/api/routes/aktionsseite_presse.py`, `backend/app/main.py`
- Test: `backend/tests/test_aktionsseite_presse_oeffentlich.py`

**Schnittstellen:**
- Konsumiert: `gueltig` (Aufgabe 3), `aendern`/`nachziehen`/`Pruefer` (Aufgabe 1),
  `BeitragZeile`, `BeitragAenderung` aus `aktionsseite_telegram` (Routen).
- Routen ohne Anmeldung, Präfix `/api/presse`:
  `GET /{token}` → `PresseSeite` (`title`, `link_name`, `expires_at`, `konvois: [{id, display_name, color}]`, `wartend: int`),
  `GET /{token}/beitraege?status=` → `list[PresseBeitrag]`,
  `GET /{token}/bilder/{photo_id}/{groesse}.webp`,
  `GET /{token}/videos/{video_id}.mp4` (mit Teilabrufen wie die Admin-Route),
  `PUT /{token}/beitraege/{post_id}` (`BeitragAenderung`) → `PresseBeitrag`.
- `PresseBeitrag` = `BeitragZeile` (samt `text_raw`, die Presse braucht den
  Originaltext). Keine
  Telegram- oder WhatsApp-Kennungen, `sender_name` nur bei `show_sender`
  (ist schon so gespeichert).
- Jede Antwort: `Cache-Control: no-store` (Bilder: `private, max-age=300`),
  `Referrer-Policy: no-referrer`, `X-Robots-Tag: noindex`.
- Drosselung: `rate_limit("presse", 20, 300)` als Dependency,
  `register_failure(request, "presse")` bei unbekanntem/ungültigem Token.
  Geloggt wird nie der Token, höchstens `token_hash[:8]`.
- Audit: `actor_id=None`, `actor_email=None`, `detail` enthält `presse_link: name`.

- [ ] **Schritt 1: Tests**

```python
async def test_unbekannter_token_404(...): ...
async def test_gesperrt_wirkt_sofort(...): ...         # Prüfschwerpunkt 1: GET ok → DELETE im Admin → PUT gibt 404
async def test_abgelaufen_404(...): ...
async def test_fremder_beitrag_404(...): ...           # post_id einer anderen Seite derselben Org → 404
async def test_fremdes_bild_404(...): ...
async def test_freigeben_vermerkt_link(...): ...       # reviewed_by_presse_link_id == link.id, Audit mit Name
async def test_admin_ansicht_zeigt_linkname(...): ...  # BeitragZeile.geprueft_von == "Pressestelle"
async def test_zurueckziehen_leert_zwischenspeicher(...): ...
async def test_kopfzeilen(...): ...                    # no-store, no-referrer, noindex
async def test_keine_kennungen(...): ...               # JSON enthält weder "telegram" noch "wa_"
async def test_zu_viele_fehlversuche_429(...): ...
async def test_token_nicht_im_log(caplog, ...): ...
```

  Dafür bekommt `BeitragZeile` das Feld `geprueft_von: str | None` (Name des
  Links, des Kontos oder `"Telegram"`). Das ist eine Erweiterung, kein Bruch.

- [ ] **Schritt 2: Ausführen, schlägt fehl.**
- [ ] **Schritt 3: Routen umsetzen.** Bild- und Video-Auslieferung teilen sich die Logik mit den Admin-Routen (Hilfsfunktion in `aktionsseite_telegram`-Routen herausziehen), Abfrage immer über `tracker_id` des Links.
- [ ] **Schritt 4: Ausführen**: `pytest tests/test_aktionsseite_presse_oeffentlich.py tests/test_aktionsseite_presse.py tests/test_aktionsseite_telegram.py -q` → grün.
- [ ] **Schritt 5: Commit** `Aktionsseite: Freigabe über den Presse-Link`.

### Task 5 (Aufgabe 5): E-Mail-Hinweis an die Presse

**Dateien:**
- Ändern: `backend/app/services/aktionsseite_presse.py`, `backend/app/main.py`
- Test: `backend/tests/test_aktionsseite_presse_hinweis.py`

**Schnittstellen:**
- `PRESSE_HINWEIS_PAUSE = timedelta(minutes=15)`
- `def hinweis_mail(seite: PublicTracker, wartend: dict[str, int]) -> tuple[str, str]` → (Betreff, HTML), rein.
- `async def hinweise_senden(jetzt: datetime | None = None) -> int`: für jeden
  gültigen Link mit Adressen: wartende Beiträge mit `created_at > hinweis_at`
  (oder `hinweis_at` leer) und `hinweis_at` älter als Pause → je Adresse
  `_send_html_email`; `AdresseGesperrt` überspringen; `hinweis_at = jetzt`.
  Gibt die Zahl verschickter Mails zurück.
- `async def presse_hinweis_schleife(intervall: float = 60.0)`, mit
  `pg_try_advisory_lock` wie `_bot_laufen`, gestartet in `_lifespan`.

- [ ] **Schritt 1: Tests** (SMTP gestellt wie in `test_melder_benachrichtigung.py`)

```python
async def test_ein_hinweis_je_pause(...): ...        # 3 neue Beiträge → 1 Mail; 5 min später neuer → 0; nach 15 min → 1
async def test_mail_ohne_link_und_token(...): ...    # HTML enthält weder "/presse/" noch den Token
async def test_zahl_je_konvoi(...): ...              # "Konvoi Albanien: 2", "Konvoi Kosovo: 1"
async def test_kein_hinweis_wenn_schon_entschieden(...): ...
async def test_gesperrte_adresse_uebersprungen(...): ...
async def test_gesperrter_link_bekommt_nichts(...): ...
async def test_kein_text_raw_und_kein_absender_in_mail(...): ...
```

- [ ] **Schritt 2: Ausführen, schlägt fehl.**
- [ ] **Schritt 3: Umsetzen.** Text der Mail: Betreff `„{n} Beiträge warten auf Freigabe – {seite.title}“`, Inhalt Zahl je Konvoi und der Satz „Öffne deinen Presse-Link (Lesezeichen oder QR-Code), um sie freizugeben. Abbestellen: beim Org-Admin melden.“
- [ ] **Schritt 4: Ausführen, grün.**
- [ ] **Schritt 5: Commit** `Aktionsseite: E-Mail an die Presse, wenn Beiträge warten`.

### Task 6 (Aufgabe 6): Frontend Presse-Link

**Dateien:**
- Neu: `frontend/src/routes/presse/[token]/+page.svelte`, `+page.ts` (`ssr = false`, `prerender = false`),
  `frontend/src/lib/components/PresseFreigabe.svelte`, `frontend/src/lib/components/PresseLinks.svelte`
- Ändern: `frontend/src/lib/components/FotosVonUnterwegs.svelte` (nutzt `PresseFreigabe`),
  `frontend/src/lib/components/AktionsseitenVerwaltung.svelte`, `frontend/src/lib/api/index.ts`
- Test: `frontend/e2e/presse-link.spec.ts`, Stub in `frontend/e2e/harness/api-stub.ts`

**Schnittstellen:**
- `PresseFreigabe.svelte` Props: `{ laden: () => Promise<AktionsseiteBeitrag[]>, aendern: (id, BeitragAenderung) => Promise<AktionsseiteBeitrag>, bildUrl: (photoId, groesse) => string, videoUrl: (videoId) => string, konvois }`.
  Admin und Presse-Seite reichen nur andere Funktionen hinein.
- `api.presse = { seite(token), beitraege(token, status?), aendern(token, postId, a) }`,
  `api.aktionsseiten.presseLinks(id)`, `presseLinkAnlegen(id, daten)`, `presseLinkSperren(id, linkId)`.
- Presse-Seite: Kopf mit Seitentitel und „n warten“, eingeklappte Prüfhinweise
  (beim ersten Besuch offen, gemerkt in `localStorage`), Filter Status und Konvoi,
  Liste wie in der Skizze im Entwurf. `<meta name="robots" content="noindex">`.
  Bei 404: „Dieser Link gilt nicht mehr. Bitte bei der Organisation einen neuen holen.“
- Org-Admin: Abschnitt *Presse-Links* in *Fotos von unterwegs*: Liste, „Neuer Link“
  (Name, Ablauf, Adressen; Adressfeld nur bei eingerichtetem SMTP), danach
  Link einmal angezeigt mit Kopieren-Knopf und QR-Code (vorhandene QR-Komponente
  der Fahrer-Links verwenden), „Sperren“ mit Bestätigung.

- [ ] **Schritt 1: E2E-Tests**

```ts
test('Presse gibt am Telefon frei', ...)           // iPhone-Viewport: Liste, Freigeben, Status wechselt
test('Text ändern über den Link', ...)
test('Ungültiger Link zeigt Hinweis', ...)
test('Presse-Seite lädt nichts von außen', ...)    // wie aktionsseite-fotos.spec.ts
test('Org-Admin legt Link an und sieht ihn einmal', ...)
```

- [ ] **Schritt 2: Ausführen, schlägt fehl**: `cd frontend && npx playwright test e2e/presse-link.spec.ts --trace off`.
- [ ] **Schritt 3: Umsetzen.**
- [ ] **Schritt 4: Ausführen**: obiger Befehl, `e2e/aktionsseite-fotos.spec.ts` und `npm run check` → grün, 0 Fehler, 0 Warnungen.
- [ ] **Schritt 5: Commit** `Presse-Link: Freigabeansicht und Verwaltung`.

### Task 7 (Aufgabe 7): Doku Presse-Link

**Dateien:** neu `wiki/Presse-Link.md`; ändern `wiki/Telegram-Presse-Freigabe.md`
(„Ohne Telegram“ verweist auf den Presse-Link), `wiki/Aktionsseite.md`,
`wiki/_Sidebar.md`, `docs/handbuecher/build.py`, `CLAUDE.md` (Absatz
**Presse-Link** nach **Beiträge**: Dienst `aktionsseite_freigabe` ist die
einzige Stelle für Übergänge; Gültigkeitsregeln; Mail ohne Link), `CHANGELOG.md` `[Unreleased]`.

- [ ] **Schritt 1:** Seiten schreiben. `Presse-Link.md` übernimmt „Vor dem Freigeben: kurze Prüfung“ wörtlich (eine Quelle: dort als Abschnitt, von der Telegram-Seite verlinkt).
- [ ] **Schritt 2:** `python docs/handbuecher/build.py` → baut ohne Fehler.
- [ ] **Schritt 3: Commit** `Doku: Presse-Link`.

---

## Teil 2: WhatsApp

### Task 8 (Aufgabe 8): Gemeinsames Anlegen von Beiträgen

**Dateien:**
- Neu: `backend/app/services/aktionsseite_beitrag.py`
- Ändern: `backend/app/services/aktionsseite_telegram.py` (`_beitrag`, `_link_beitrag`, `_video_beitrag`, `_bilder_heute`, `_links_heute`, `_videos_heute`, `_absender`, `kuerzen`)
- Test: `backend/tests/test_aktionsseite_beitrag.py`

**Schnittstellen:**
- Erzeugt:
  ```python
  BILDER_JE_TAG = 300; VIDEOS_JE_TAG = 50; LINKS_JE_TAG = 100  # hierher verschoben, tg re-exportiert
  def kuerzen(text_: str | None) -> str | None
  def absender(seite: PublicTracker, name: str | None) -> str | None   # None bei show_sender aus
  async def heute(db, tracker_id, convoy_id, quelle: str, art: Literal["bild","video","link"], jetzt) -> int
  async def bild_anhaengen(db, post: PublicTrackerPost, bild: aktionsseite_bild.Bild) -> PublicTrackerPhoto
  def neuer_beitrag(*, tracker_id, convoy_id, quelle: str, taken_at: datetime,
                    text_: str | None, sender_name: str | None, **kanal) -> PublicTrackerPost
  ```
  `**kanal` nimmt die kanalspezifischen Spalten (`chat_id`, `message_id`,
  `media_group_id`, `sender_telegram_id`, später `wa_message_id`, `sender_wa_id`).
  Video- und Link-Beitrag bekommen je eine Funktion nach demselben Muster
  (`video_beitrag(...)`, `link_beitrag(...)`); Namen und Schnitt sind
  Sache der Umsetzung, solange Telegram nur noch diese aufruft.
- **Achtung Grenzen:** Telegram zählt heute je `chat_id`. Neu je
  `(tracker_id, convoy_id, quelle)`. In einem Konvoi mit einer Gruppe ist das
  dasselbe. Mit mehreren Themen derselben Gruppe auf verschiedene Konvois
  ändert es sich minimal; das ist gewollt (Entwurf: „je Konvoi und Kanal“).
  Läuft dadurch ein Telegram-Test rot, ist das kein Testfehler, sondern
  zurückmelden.

- [ ] **Schritt 1: Tests** `test_grenze_je_kanal_getrennt` (300 Telegram-Bilder im Konvoi → WhatsApp-Zähler 0), `test_absender_aus`, `test_kuerzen_500`.
- [ ] **Schritt 2: Ausführen, schlägt fehl.**
- [ ] **Schritt 3: Herausziehen**, Telegram ruft die neuen Funktionen.
- [ ] **Schritt 4: Ausführen**: `pytest tests/test_aktionsseite_beitrag.py tests/test_aktionsseite_*.py -q` → alles grün.
- [ ] **Schritt 5: Commit** `Aktionsseite: Beiträge anlegen unabhängig vom Kanal`.

### Task 9 (Aufgabe 9): Draht zur WhatsApp Cloud API

**Dateien:**
- Neu: `backend/app/services/whatsapp.py`
- Ändern: `backend/app/config.py`, `.env.example`, `backend/app/services/crypto.py`
- Test: `backend/tests/test_whatsapp_draht.py`

**Schnittstellen:**
- ```python
  MEDIEN_MAX_BYTES = 100 * 1024 * 1024   # Obergrenze vor dem Herunterladen; feinere Grenzen in bild/video
  class WhatsAppFehler(Exception): code: int; beschreibung: str     # nie Token oder URL im Text
  def signatur_gueltig(koerper: bytes, kopf: str | None, app_secret: str) -> bool   # "sha256=<hex>", hmac.compare_digest
  class WhatsAppApi:
      def __init__(self, token: str, phone_number_id: str, transport=None)
      async def nummer(self) -> dict                         # GET /{phone_number_id}?fields=display_phone_number,verified_name,quality_rating
      async def text(self, an: str, text_: str) -> None      # POST /{phone_number_id}/messages, type "text"
      async def medium(self, media_id: str) -> tuple[bytes, str]   # GET /{media_id} → url,mime_type,file_size; dann GET url mit Bearer
  ```
  `medium` prüft `file_size` gegen `MEDIEN_MAX_BYTES` vor dem Laden, folgt
  keiner Weiterleitung und lädt nur, wenn der Host der Medienadresse auf
  `lookaside.fbsbx.com` oder einem Host unter `whatsapp.net`/`fbcdn.net` endet.
  Liste als Konstante `MEDIEN_HOSTS`; bei der Umsetzung gegen Metas Doku
  abgleichen.
- `crypto.kennung_hash(wert: str, zweck: str) -> str`: HMAC-SHA256, Schlüssel
  abgeleitet aus dem Fernet-Schlüssel und `zweck` (z. B. `"wa-nummer"`), hex.
- Config: `whatsapp_api_url`, `whatsapp_enabled` (siehe Globale Vorgaben).

- [ ] **Schritt 1: Tests** gegen `httpx.MockTransport`:

```python
def test_signatur_gueltig(): ...             # richtig, falsch, fehlend, ohne "sha256=" → True/False/False/False
async def test_text_sendet_richtig(): ...    # Pfad, Bearer, JSON {"messaging_product":"whatsapp","to":...,"type":"text"}
async def test_medium_zu_gross(): ...        # file_size > MAX → WhatsAppFehler, zweiter Abruf findet nicht statt
async def test_medium_fremder_host(): ...
async def test_fehler_ohne_token(): ...      # str(WhatsAppFehler) enthält das Token nicht
def test_kennung_hash_stabil_und_zweckgebunden(): ...
```

- [ ] **Schritt 2: Ausführen, schlägt fehl.**
- [ ] **Schritt 3: Umsetzen.**
- [ ] **Schritt 4: Ausführen, grün.**
- [ ] **Schritt 5: Commit** `WhatsApp: Draht zur Cloud API`.

### Task 10 (Aufgabe 10): Datenmodell WhatsApp

**Dateien:**
- Ändern: `backend/app/models/public_tracker.py`, `backend/app/models/__init__.py`, `backend/app/services/org_export.py`
- Neu: `backend/alembic/versions/0091_aktionsseite_whatsapp.py`
- Test: `backend/tests/test_aktionsseite_whatsapp_daten.py`, `tests/test_org_export.py`

**Schnittstellen:** (Spalten wie im Entwurf, Abschnitt „Daten“ in Teil 2)
- `PublicTrackerWhatsApp` (`public_tracker_whatsapp`, PK `organization_id`):
  `phone_number_id String(32) unique`, `webhook_schluessel String(43) unique`,
  `waba_id String(32)`, `token_enc`, `app_secret_enc`, `verify_token_hash String(64)`,
  `status String(20) default "ungeprueft"`, `last_error`, `checked_at`, `created_at`.
- `PublicTrackerWaAbsender` (`public_tracker_wa_absender`): `id UUID PK`,
  `organization_id`, `tracker_id`, `convoy_id` (FK zusammen auf
  `public_tracker_convoys`, CASCADE), `wa_hash String(64)`, `wa_enc Text`,
  `profil_name String(255) | None`, `letzte_nachricht_at`, `ansage_grund`,
  `ansage_at`, `created_at`. Unique `(organization_id, wa_hash)`.
- `PublicTrackerWaEingang` (`public_tracker_wa_eingang`): `wamid String(128) PK`,
  `organization_id`, `nutzlast JSONB`, `versuche Integer default 0`, `created_at`.
- `PublicTrackerPost`: `wa_message_id String(128) | None` (unique partiell
  `WHERE wa_message_id IS NOT NULL`), `sender_wa_id UUID | None` (FK SET NULL),
  CHECK `quelle IN ('telegram', 'whatsapp')`.
- `PublicTrackerCode`: CHECK `art IN ('verbinden', 'presse', 'whatsapp')`, und
  `(art IN ('verbinden','whatsapp')) = (convoy_id IS NOT NULL)`.
- Export: drei Tabellen in `NICHT_EXPORTIERT`, `wa_message_id`, `sender_wa_id` in `_GEHEIM`.

- [ ] **Schritt 1: Tests** `test_absender_faellt_mit_konvoi`, `test_beitrag_bleibt_ohne_absender` (Absender löschen → `sender_wa_id` None), `test_nummer_einmal_je_org`, `test_whatsapp_code_braucht_konvoi`, Export-Test grün.
- [ ] **Schritt 2: Ausführen, schlägt fehl.**
- [ ] **Schritt 3: Modell und Migration** (down_revision `0090`).
- [ ] **Schritt 4: Ausführen** wie Aufgabe 2, Schritt 4.
- [ ] **Schritt 5: Commit** `WhatsApp: Tabellen`.

### Task 11 (Aufgabe 11): WhatsApp im Org-Admin

**Dateien:**
- Neu: `backend/app/api/routes/aktionsseite_whatsapp.py` (Teil Org-Admin), `frontend/src/lib/components/WhatsAppKarte.svelte`
- Ändern: `backend/app/main.py` (vor `org_router`), `frontend/src/lib/components/AktionsseitenVerwaltung.svelte`, `frontend/src/lib/api/index.ts`
- Test: `backend/tests/test_aktionsseite_whatsapp_admin.py`, `frontend/e2e/aktionsseiten-verwaltung.spec.ts` (erweitern)

**Schnittstellen:**
- `GET /api/org/aktionsseiten/whatsapp` → `WaStand` (`eingerichtet, phone_number_id, anzeige_nummer, status, last_error, checked_at, webhook_url, verify_token | None`). `verify_token` nur direkt nach dem Anlegen.
- `PUT …/whatsapp` (`phone_number_id, waba_id, token, app_secret`) → prüft mit `WhatsAppApi.nummer()`, speichert verschlüsselt, erzeugt `webhook_schluessel` (`token_urlsafe(32)`) und Prüftoken (nur beim ersten Anlegen, Hash gespeichert).
- `DELETE …/whatsapp` → 204.
- `POST …/{tracker_id}/konvois/{convoy_id}/whatsapp-code` → `{code, link, gueltig_bis}`; `link = "https://wa.me/{nummer_ohne_plus}?text=" + quote(f"verbinden {code}")`. Code 6 Zeichen aus `code_erzeugen()`, 24 h.
- `GET …/{tracker_id}/whatsapp` → je Konvoi `verbunden: int`.
- `DELETE …/{tracker_id}/konvois/{convoy_id}/whatsapp` → trennt alle Absender des Konvois.
- Frontend: Karte neben `TelegramBotKarte.svelte` mit Anleitung (Meta-App,
  Systemnutzer-Token, Feld `messages` abonnieren, Webhook-Adresse und Prüftoken
  kopieren). Je Konvoi Knopf „WhatsApp-Link“ mit QR-Code, Zahl verbundener
  Nummern, „alle trennen“. Nie eine Nummer.

- [ ] **Schritt 1: Tests** `test_token_nie_zurueck`, `test_pruefung_fehlgeschlagen_speichert_fehler`, `test_code_link_format`, `test_code_24h_mehrfach` (zwei Absender verbinden mit demselben Code, Aufgabe 13 nutzt das; hier nur Ablauf und `art`), `test_zahl_ohne_nummern`.
- [ ] **Schritt 2: Ausführen, schlägt fehl.**
- [ ] **Schritt 3: Umsetzen.**
- [ ] **Schritt 4: Ausführen**: Backend-Tests und `npx playwright test e2e/aktionsseiten-verwaltung.spec.ts --trace off`, `npm run check` → grün.
- [ ] **Schritt 5: Commit** `WhatsApp: Einrichtung im Org-Admin`.

### Task 12 (Aufgabe 12): Webhook

**Dateien:**
- Ändern: `backend/app/api/routes/aktionsseite_whatsapp.py`
- Test: `backend/tests/test_aktionsseite_whatsapp_webhook.py`

**Schnittstellen:**
- `GET /api/whatsapp/webhook/{schluessel}`: `hub.mode == "subscribe"` und
  `sha256(hub.verify_token) == verify_token_hash` → Klartext `hub.challenge`,
  sonst 403. Unbekannter Schlüssel → 404.
- `POST /api/whatsapp/webhook/{schluessel}`: rohen Körper lesen (≤ 1 MB, sonst
  413), Signatur mit `signatur_gueltig`; ungültig → 401. Dann je
  `entry[].changes[].value`: `metadata.phone_number_id` muss passen, sonst
  überspringen. Je `messages[]`: Zeile in `public_tracker_wa_eingang` mit
  `nutzlast = {"message": m, "contact": passender contacts[]-Eintrag}`,
  `INSERT … ON CONFLICT (wamid) DO NOTHING`. `statuses` ignorieren.
  Antwort immer 200, sobald die Signatur stimmt.
- `whatsapp_enabled = False` → 404 für beide.

- [ ] **Schritt 1: Tests**

```python
async def test_pruefung_ok_und_falsch(...): ...
async def test_ohne_signatur_401(...): ...
async def test_falsche_signatur_401_ohne_koerper_im_log(caplog, ...): ...
async def test_dublette_ein_eintrag(...): ...          # Prüfschwerpunkt 2: zweimal derselbe POST → 1 Zeile
async def test_fremde_phone_number_id_verworfen(...): ...  # 200, 0 Zeilen
async def test_statuses_verworfen(...): ...
async def test_zu_gross_413(...): ...
```

- [ ] **Schritt 2: Ausführen, schlägt fehl.**
- [ ] **Schritt 3: Umsetzen.**
- [ ] **Schritt 4: Ausführen, grün.**
- [ ] **Schritt 5: Commit** `WhatsApp: Webhook nimmt an`.

### Task 13 (Aufgabe 13): Verarbeitung

**Dateien:**
- Neu: `backend/app/services/aktionsseite_whatsapp.py`
- Ändern: `backend/app/main.py` (`whatsapp_schleife` in `_lifespan`)
- Test: `backend/tests/test_aktionsseite_whatsapp.py`

**Schnittstellen:**
- Konsumiert: `aktionsseite_beitrag` (Aufgabe 8), `WhatsAppApi`, `kennung_hash` (Aufgabe 9), Modelle (Aufgabe 10).
- Erzeugt:
  ```python
  ALBUM_FENSTER = timedelta(seconds=30)
  WA_VERBINDUNG_MAX_RUHE = timedelta(days=14)
  WA_ANTWORTFENSTER = timedelta(hours=24)
  WA_EINGANG_VERSUCHE = 3
  def befehl(text_: str | None) -> tuple[str, str] | None   # ("verbinden","K7Q2XM") | ("stopp","") | ("hilfe","")
  async def einmal_verarbeiten(org_id: uuid.UUID, jetzt: datetime | None = None, transport=None) -> int
  async def aufraeumen(jetzt: datetime | None = None) -> None
  async def whatsapp_schleife(intervall: float = 5.0) -> None
  ```
  `einmal_verarbeiten` nimmt die Einträge einer Organisation nach `created_at`,
  unter `pg_try_advisory_lock` je Organisation (eigener Schlüsselraum, nicht
  der des Telegram-Bots), verarbeitet je Eintrag in eigener Transaktion und
  löscht ihn danach. Fehler → `versuche += 1`, ab `WA_EINGANG_VERSUCHE`
  löschen mit Logzeile (Grund, `wa_hash[:8]`).
- Regeln wie im Entwurf, Teil 2, „Ablauf für den Fahrer“ und „Regeln“. Was
  der Plan zusätzlich festlegt:
  - Album: Bild an den letzten Beitrag desselben Absenders hängen, wenn dessen
    `taken_at` höchstens `ALBUM_FENSTER` vor dem Zeitstempel liegt, er noch
    `wartet`, Quelle `whatsapp` und Konvoi gleich ist und weniger als
    `BILDER_JE_BEITRAG` Bilder hat. Sonst neuer Beitrag. Videos und Links sind
    immer eigene Beiträge.
  - Bestätigung: eine Nachricht je Durchgang und Absender, wenn in diesem
    Durchgang Beiträge angelegt wurden („{n} Fotos angekommen, warten auf die
    Presse“, Videos und Links analog).
  - Unbekannte Nummer: Antwort-Sperre im Speicher (`dict[str, float]` über
    `wa_hash`, 24 h), wie `_willkommen`.
  - `letzte_nachricht_at` bei jeder Nachricht eines verbundenen Absenders setzen.
  - Bereinigung des Profilnamens mit derselben Funktion wie Telegram (`_name` → nach `aktionsseite_beitrag` ziehen, falls dort nötig).
- `aufraeumen`: Absender mit `letzte_nachricht_at` (oder `created_at`) älter
  als `WA_VERBINDUNG_MAX_RUHE` löschen; Eingang älter als 24 h löschen. Aufruf
  aus der Schleife höchstens stündlich.
- Texte (`TEXT_WA_VERBUNDEN`, `TEXT_WA_HILFE`, `TEXT_WA_GETRENNT`,
  `TEXT_WA_UNBEKANNT`, `TEXT_WA_CODE_FALSCH`, `TEXT_WA_NICHT_UNTERSTUETZT`,
  Seite zu, Tagesgrenze) als Konstanten oben im Modul.

- [ ] **Schritt 1: Tests** (gestellte Graph API, echte DB, Eingangszeilen direkt angelegt)

```python
async def test_verbinden_mit_whatsapp_code(...): ...     # Absender angelegt, wa_enc entschlüsselt == Nummer, Antwort TEXT_WA_VERBUNDEN
async def test_telegram_code_gilt_nicht(...): ...
async def test_code_von_zwei_fahrern(...): ...
async def test_stopp_trennt(...): ...
async def test_unbekannte_nummer_eine_antwort_je_tag(...): ...   # zwei Nachrichten → eine Antwort, kein Medienabruf
async def test_bild_wird_beitrag(...): ...                # quelle "whatsapp", taken_at == timestamp, EXIF weg, status "wartet"
async def test_album_fenster(...): ...                    # Prüfschwerpunkt 3: 0 s, 10 s, 25 s → 1 Beitrag; 56 s → neuer; > BILDER_JE_BEITRAG → neuer
async def test_eine_bestaetigung_je_schwung(...): ...
async def test_weitergeleitet_verworfen(...): ...         # context.forwarded und frequently_forwarded
async def test_link_beitrag(...): ...
async def test_video_beitrag(...): ...                    # Medien-Container gestellt wie test_aktionsseite_videos.py
async def test_sticker_audio_standort_hinweis(...): ...
async def test_tagesgrenze_je_kanal(...): ...
async def test_seite_zu_ansage_einmal(...): ...
async def test_umverbinden_mitten_im_schwung(...): ...    # Prüfschwerpunkt 4
async def test_profilname_bereinigt(...): ...             # Prüfschwerpunkt 5: leer, Steuerzeichen, 300 Zeichen, Emoji
async def test_show_sender_aus_kein_name(...): ...
async def test_zwei_laeufe_ein_beitrag(...): ...          # Prüfschwerpunkt 2: zwei einmal_verarbeiten gleichzeitig
async def test_fehler_dreimal_dann_weg(...): ...
async def test_nummer_nie_im_klartext(caplog, ...): ...   # weder in Log noch in irgendeiner Spalte außer wa_enc (verschlüsselt)
async def test_aufraeumen_nach_14_tagen(...): ...
```

- [ ] **Schritt 2: Ausführen, schlägt fehl.**
- [ ] **Schritt 3: Umsetzen.**
- [ ] **Schritt 4: Ausführen**: `pytest tests/test_aktionsseite_whatsapp*.py tests/test_aktionsseite_*.py -q` → grün.
- [ ] **Schritt 5: Commit** `WhatsApp: Beiträge annehmen`.

### Task 14 (Aufgabe 14): Benachrichtigungen

**Dateien:**
- Ändern: `backend/app/services/aktionsseite_whatsapp.py`, `backend/app/services/aktionsseite_telegram.py` (`oeffentlich_markieren` ruft zusätzlich `aktionsseite_whatsapp.absender_benachrichtigen`), `backend/app/models/public_tracker.py` (CHECK von `ansage_grund`, falls vorhanden, um `'whatsapp'` erweitern, sonst nichts)
- Test: `backend/tests/test_aktionsseite_whatsapp_benachrichtigung.py`

**Schnittstellen:**
- `async def absender_benachrichtigen(db, seite, posts: list[PublicTrackerPost], jetzt) -> int`:
  je Absender **eine** Nachricht für seine öffentlich gewordenen WhatsApp-Beiträge,
  nur wenn `jetzt - letzte_nachricht_at < WA_ANTWORTFENSTER`. Zitiert
  `text_public`, nie `text_raw`, nie bei Ablehnung. Fehler nur ins Log.
- `async def telegram_hinweis(db, org_id, jetzt) -> int`: je Konvoi mit
  wartenden WhatsApp-Beiträgen **und** verbundener Telegram-Gruppe/Thema:
  wenn `ansage_grund != "whatsapp"` oder `ansage_at` älter als
  `PRESSE_HINWEIS_PAUSE`, eine Zeile über `TelegramApi.aufruf("sendMessage", …)`
  (mit `message_thread_id` bei Themen), dann `ansage_grund = "whatsapp"`,
  `ansage_at = jetzt`. Text: `"📱 {n} Beiträge per WhatsApp warten auf Presse — freigeben im Presse-Link."` (`n == 1`: „1 Beitrag … wartet“).
  Ohne Bot, ohne `telegram_enabled` oder Bot `ungueltig` → nichts. `TelegramFehler` → nichts nachholen.
  Aufruf aus `whatsapp_schleife` nach `einmal_verarbeiten`.
- Achtung: `ansage_grund`/`ansage_at` am Chat werden auch von Telegram-Ansagen
  genutzt. Prüfen, ob eine WhatsApp-Zeile eine anstehende Telegram-Ansage
  (`seite_zu`, `tagesgrenze`) unterdrücken könnte. Wenn ja: eigene Spalten
  `wa_hinweis_at` an `public_tracker_chats` in Migration `0091` statt
  Wiederverwendung, und im Entwurf als Abweichung vermerken.

- [ ] **Schritt 1: Tests**

```python
async def test_oeffentlich_eine_nachricht_je_absender(...): ...
async def test_nach_24h_keine_nachricht(...): ...
async def test_ablehnung_keine_nachricht(...): ...
async def test_hinweis_ohne_foto_name_knoepfe(...): ...    # sendMessage-Aufruf: kein reply_markup, Text ohne Profilnamen, kein sendPhoto
async def test_hinweis_gebuendelt(...): ...               # 3 Beiträge in 5 min → 1 Zeile
async def test_kein_hinweis_ohne_gruppe_oder_bot(...): ...
async def test_hinweis_im_thema(...): ...
async def test_telegram_ansage_unberuehrt(...): ...
```

- [ ] **Schritt 2: Ausführen, schlägt fehl.**
- [ ] **Schritt 3: Umsetzen.**
- [ ] **Schritt 4: Ausführen**: `pytest tests/test_aktionsseite_*.py -q` → grün.
- [ ] **Schritt 5: Commit** `WhatsApp: Absender und Telegram-Gruppe benachrichtigen`.

### Task 15 (Aufgabe 15): Quelle in der Ansicht, Doku, Changelog

**Dateien:**
- Ändern: `backend/app/api/routes/aktionsseite_telegram.py` (`BeitragZeile.quelle`), `frontend/src/lib/components/PresseFreigabe.svelte` (Abzeichen „Telegram“/„WhatsApp“)
- Neu: `wiki/WhatsApp-Fotos-posten.md`, `wiki/WhatsApp-einrichten.md`
- Ändern: `wiki/Presse-Link.md`, `wiki/Telegram-Presse-Freigabe.md` (Abschnitt gemischte Konvois und Hinweiszeile), `wiki/Sicherheit-und-Datenschutz.md` (Meta als Auftragsverarbeiter, Nummern gehasht/verschlüsselt, 14 Tage), `wiki/Aktionsseite.md`, `wiki/_Sidebar.md`, `docs/handbuecher/build.py`, `CLAUDE.md`, `CHANGELOG.md`
- Test: `backend/tests/test_aktionsseite_whatsapp.py` (Textprüfung), `frontend/e2e/presse-link.spec.ts`

- [ ] **Schritt 1: Tests**: `test_kurzfassungen_sagen_das_noetige` (wie in `test_aktionsseite_gruppe_einrichten.py`: `TEXT_WA_VERBUNDEN` nennt Verzögerung, Presse, `stopp`; `TEXT_WA_HILFE` nennt Fotos, Videos bis 60 s, Links). E2E: Abzeichen „WhatsApp“ sichtbar.
- [ ] **Schritt 2: Ausführen, schlägt fehl.**
- [ ] **Schritt 3: Umsetzen und Seiten schreiben.** CLAUDE.md: Absatz **WhatsApp** nach **Beiträge**: Webhook statt Polling (Ausnahme zur Telegram-Regel, Grund Cloudflare-Tunnel), Eingang über Tabelle, Nummern nur als `kennung_hash`/`encrypt_secret`, Code `whatsapp` getrennt von `verbinden`, keine Vorlagen, Hinweiszeile ohne Inhalt, `aktionsseite_beitrag` ist der einzige Weg zu neuen Beiträgen.
- [ ] **Schritt 4: Ausführen**: Backend-Suite `pytest -q`, `npm run check`, `npx playwright test e2e/presse-link.spec.ts e2e/aktionsseite-fotos.spec.ts --trace off`, `python docs/handbuecher/build.py` → grün.
- [ ] **Schritt 5: Commit** `WhatsApp: Doku und Quelle in der Ansicht`.

---

## Was nach dem Plan kommt

- EventTracker: nichts. Prüfen, dass `test_aktionsseite_felder.py` grün ist:
  `quelle` geht nicht hinaus.
- Vor dem Release einmal mit einer echten Meta-Test-Nummer durchspielen
  (Verbinden per QR, Foto, Album, Video, Link, Freigabe per Presse-Link,
  Hinweis in Telegram, Benachrichtigung bei Veröffentlichung).
