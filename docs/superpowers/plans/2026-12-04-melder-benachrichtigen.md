# Melder benachrichtigen – Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Der Hauptserver mailt dem Melder einer Meldung bei relevanten Statuswechseln und bei einer Antwort.

**Architecture:** Regeln ohne Datenbank und SMTP in `services/melder_benachrichtigung.py`. `update_feedback` merkt nur vor (`benachrichtigung_faellig_at`), eine Schleife aus dem Lifespan sendet nach der Wartezeit den dann aktuellen Stand über `_send_html_email`. Das Feld `benachrichtigen` kommt aus dem Dialog und reist mit der Weiterleitung mit.

**Tech Stack:** FastAPI, SQLAlchemy async, Alembic, aiosmtplib (über `services/email.py`), SvelteKit 5, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-04-melder-benachrichtigen-design.md`

## Global Constraints

- Gemailt wird nur bei `INSTANCE_MODE=hosting` (`betriebsart.ist_hosting()`), auf `selfhost` sendet nichts.
- Relevante Status: `geplant`, `in_arbeit`, `erledigt`, `abgelehnt`, `duplikat`. Nicht `neu` und nicht `gesichtet`.
- Wartezeit 5 Minuten. Gesendet wird der Stand zum Sendezeitpunkt, nur wenn er vom zuletzt gemailten abweicht.
- `admin_note` und `priority` gehen nie in eine Mail.
- Versand nur über `email._send_html_email`, wegen Sperrliste und `X-ConvoyPlan-Ref`. Vorher `email_plausibel.zustellbar`.
- `FeedbackEingang` wird nur erweitert (`extra="forbid"` bleibt), ein fehlendes `benachrichtigen` gilt als `True`.
- Migration `0082`, `down_revision = "0081"`.
- Die Mail enthält keinen Link und den Satz „Antworten auf diese Mail werden nicht gelesen.“

## Review Focus

1. Der Admin klickt `geplant` → `neu` → `geplant` innerhalb der Wartezeit: genau eine Mail (`geplant`), nicht drei. → Task 2, `test_umklicken_ergibt_eine_mail`.
2. Gleicher Stand erneut gespeichert, also nur die Notiz geändert: keine zweite Mail. → Task 2, `test_notiz_allein_mailt_nicht`.
3. Kein SMTP konfiguriert oder Server nicht erreichbar: Die Meldung bleibt vorgemerkt, wird später erneut versucht und nach `FRIST` aufgegeben. Die Admin-Antwort scheitert nicht. → Task 2, `test_smtp_fehler_bleibt_vorgemerkt`, `test_nach_frist_aufgegeben`.
4. Weitergeleitete Meldung einer alten Instanz ohne `benachrichtigen`: wird angenommen und gilt als `True`. → Task 3, `test_eingang_ohne_benachrichtigen`.
5. Selbst gehostete Instanz, Status geändert: keine Vormerkung, keine Mail. Im Portal steht `aus`. → Task 2, `test_selfhost_merkt_nichts_vor`.

---

### Task 1: Regeln und Datenmodell

**Files:**
- Create: `backend/app/services/melder_benachrichtigung.py`
- Create: `backend/alembic/versions/0082_melder_benachrichtigen.py`
- Modify: `backend/app/models/feedback.py` (Spalten nach `admin_note`)
- Test: `backend/tests/test_melder_benachrichtigen.py`

**Interfaces:**
- Produces:
  - Spalten an `FeedbackReport`: `benachrichtigen: bool` (default/server_default true), `antwort: str | None` (Text), `benachrichtigung_faellig_at: datetime | None`, `benachrichtigt_at: datetime | None`, `benachrichtigt_stand: str | None` (String 80), `benachrichtigung_fehler: str | None` (String 32). Index auf `benachrichtigung_faellig_at`.
  - `MELDEN_BEI: tuple[str, ...]`, `WARTEZEIT = timedelta(minutes=5)`, `FRIST = timedelta(days=7)`, `INTERVALL_SEKUNDEN = 60`, `STAPEL = 20`
  - `relevanter_stand(status: str, antwort: str | None) -> str | None`: `None`, wenn nichts mitzuteilen ist (Status nicht in `MELDEN_BEI` und Antwort leer bzw. nur Leerraum). Sonst `"<status oder ->:<sha256(antwort.strip())[:16] oder ->"`.
  - `vormerken(bericht: FeedbackReport, jetzt: datetime) -> None`: setzt `benachrichtigung_faellig_at = jetzt + WARTEZEIT` und `benachrichtigung_fehler = None`, wenn `ist_hosting()`, `bericht.benachrichtigen`, `bericht.reporter_email` gesetzt sind und `relevanter_stand(...)` nicht `None` und ungleich `benachrichtigt_stand` ist. Sonst `benachrichtigung_faellig_at = None`.
  - `zustand(bericht) -> str`, einer von `"aus" | "abbestellt" | "keine_adresse" | "vorgemerkt" | "gesendet" | "unzustellbar" | "gesperrt" | "aufgegeben" | "keine"`. Prüfreihenfolge: aus (nicht hosting), abbestellt, keine_adresse, vorgemerkt (faellig gesetzt), Fehler (Wert von `benachrichtigung_fehler`), gesendet (`benachrichtigt_at` gesetzt), sonst keine.

- [ ] **Step 1: Failing tests schreiben** in `test_melder_benachrichtigen.py`, ohne Datenbank, mit `FeedbackReport(...)`-Objekten im Speicher und `monkeypatch` auf `betriebsart.ist_hosting`:
  - `test_relevanter_stand_gesichtet_ohne_antwort_ist_none`: `relevanter_stand("gesichtet", None) is None`, ebenso `("neu", "  ")`
  - `test_relevanter_stand_erledigt`: `relevanter_stand("erledigt", None) == "erledigt:-"`
  - `test_antwort_allein_reicht`: `relevanter_stand("gesichtet", "Danke!")` beginnt mit `"-:"`
  - `test_vormerken_setzt_wartezeit`: Hosting, Status `geplant` → `faellig == jetzt + timedelta(minutes=5)`
  - `test_vormerken_gleicher_stand_nicht`: `benachrichtigt_stand = relevanter_stand("geplant", None)` → `faellig is None`
  - `test_abbestellt_und_ohne_adresse`: `benachrichtigen=False` bzw. `reporter_email=None` → `faellig is None`, `zustand` = `"abbestellt"` bzw. `"keine_adresse"`
  - `test_selfhost_merkt_nichts_vor`: nicht Hosting → `faellig is None`, `zustand == "aus"`
- [ ] **Step 2:** `cd backend && pytest tests/test_melder_benachrichtigen.py -v`. Erwartet: FAIL (ImportError).
- [ ] **Step 3:** Modell-Spalten, Migration `0082` (add_column mit `server_default=sa.true()` für `benachrichtigen`, Index; downgrade in umgekehrter Reihenfolge) und das Modul mit den obigen Signaturen umsetzen. Modulkopf: Begründung für Vormerken statt Sofortversand (Umklicken) und für Hosting-only.
- [ ] **Step 4:** `pytest tests/test_melder_benachrichtigen.py -v && ruff check app/`. Erwartet: PASS.
- [ ] **Step 5: Commit** `feat(meldungen): Regeln und Spalten für die Benachrichtigung des Melders`

### Task 2: Admin-Änderung merkt vor, Schleife versendet

**Files:**
- Modify: `backend/app/services/melder_benachrichtigung.py` (Versand)
- Modify: `backend/app/services/email.py` (Vorlage und Render-Funktion, Muster wie `_render_demo_followup_email_async`)
- Modify: `backend/app/schemas/feedback.py` (`FeedbackUpdate.antwort`, `FeedbackReportOut`)
- Modify: `backend/app/api/routes/feedback.py` (`update_feedback`, `_out`)
- Modify: `backend/app/main.py:181-201` (Task starten und beim Herunterfahren abbrechen, wie `feedback_task`)
- Test: `backend/tests/test_melder_benachrichtigen.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `FeedbackUpdate.antwort: str | None = Field(default=None, max_length=8000)`. Ein leerer String löscht die Antwort (anders als bei den anderen Feldern zählt hier `""`).
  - `FeedbackReportOut`: `antwort: str | None`, `benachrichtigen: bool`, `benachrichtigung: str` (= `zustand(...)`), `benachrichtigung_faellig_at`, `benachrichtigt_at: datetime | None`.
  - `email.send_feedback_status_email(db, recipient_email: str, recipient_name: str | None, titel: str, kennung: str, status: str | None, antwort: str | None, gemeldet_am: datetime) -> None`. Template-Schlüssel `email.feedback_status.subject` / `.html`. Betreff-Vorgabe: `„Ihre Meldung: {titel}“`. Werte HTML-escaped. Statustexte: geplant „ist eingeplant“, in_arbeit „wird gerade bearbeitet“, erledigt „ist erledigt“, abgelehnt „wird nicht umgesetzt“, duplikat „ist bereits bekannt und wird mit einer anderen Meldung zusammen bearbeitet“.
  - `async versenden_faellige(db: AsyncSession, *, jetzt: datetime | None = None) -> int`: wählt Zeilen mit `benachrichtigung_faellig_at <= jetzt` (`with_for_update(skip_locked=True)`, `limit(STAPEL)`). Je Zeile: Stand neu berechnen. Ist er `None` oder gleich `benachrichtigt_stand`, wird `faellig` geleert, ohne Mail. `zustellbar(...)` nicht ok → Fehler `"unzustellbar"`, faellig leer. `AdresseGesperrt` → `"gesperrt"`. Erfolg → `benachrichtigt_stand`, `benachrichtigt_at`, faellig leer. Andere Ausnahme (SMTP, `ValueError` bei fehlendem Host) → bleibt vorgemerkt, außer `jetzt - faellig > FRIST` → `"aufgegeben"`. Ein Commit am Ende. Rückgabe: Zahl gesendeter Mails.
  - `async benachrichtigung_loop() -> None`: schläft `INTERVALL_SEKUNDEN`, läuft nur bei `ist_hosting()`, fängt Fehler wie `weiterleitung_loop`.
  - `update_feedback`: übernimmt `antwort` (strip; leer → `None`) und ruft danach `melder_benachrichtigung.vormerken(bericht, jetzt)`. Audit-Detail `nachher` bekommt `"antwort": bool(bericht.antwort)`.

- [ ] **Step 1: Failing tests** (Datenbank über die App, Superadmin-Fixture wie in `test_feedback.py`; Versand über `patch.object(email, "_send_html_email", …)`, das Empfänger und HTML sammelt; Uhr über `jetzt=`):
  - `test_patch_merkt_vor`: PATCH `status=geplant` → `benachrichtigung == "vorgemerkt"`, noch keine Mail.
  - `test_versenden_nach_wartezeit`: `versenden_faellige(jetzt=+6 min)` → eine Mail an `reporter_email`. Der HTML-Text enthält Titel und „eingeplant“, aber weder `admin_note` noch einen Link (`"href" not in html`). Danach `benachrichtigung == "gesendet"`.
  - `test_vor_wartezeit_nichts`: `jetzt=+4 min` → 0 Mails.
  - `test_umklicken_ergibt_eine_mail`: PATCH geplant, neu, geplant, dann versenden → genau 1 Mail mit „eingeplant“.
  - `test_notiz_allein_mailt_nicht`: nach einer gesendeten Mail ein PATCH nur mit `admin_note` → `benachrichtigung == "gesendet"`, versenden → 0.
  - `test_antwort_wird_gemailt`: PATCH `antwort="Behoben in 2026.12"` bei Status `gesichtet` → nach dem Versand enthält die Mail die Antwort.
  - `test_gesperrte_adresse`: `_send_html_email` wirft `AdresseGesperrt` → `benachrichtigung == "gesperrt"`, ein zweiter Lauf sendet nicht.
  - `test_smtp_fehler_bleibt_vorgemerkt`: wirft `ValueError` → `"vorgemerkt"`; `test_nach_frist_aufgegeben`: Lauf bei `faellig + 8 Tage` → `"aufgegeben"`.
  - `test_selfhost_patch_ohne_vormerkung`: Fixture `selfhost` → `"aus"`.
- [ ] **Step 2:** `pytest tests/test_melder_benachrichtigen.py -v`. Erwartet: die neuen Tests FAIL.
- [ ] **Step 3:** Umsetzen wie in den Interfaces beschrieben.
- [ ] **Step 4:** `pytest tests/test_melder_benachrichtigen.py tests/test_feedback.py tests/test_feedback_fixes.py tests/test_email_templates.py -v && ruff check app/`. Erwartet: PASS. Prüft `test_email_templates.py` eine vollständige Liste der Vorlagen, wird die neue dort eingetragen.
- [ ] **Step 5: Commit** `feat(meldungen): Melder per Mail über Status und Antwort informieren`

### Task 3: Einwilligung im Dialog und in der Weiterleitung

**Files:**
- Modify: `backend/app/schemas/feedback.py` (`FeedbackCreate.benachrichtigen: bool = True`, `FeedbackEingang.benachrichtigen: bool = True`)
- Modify: `backend/app/api/routes/feedback.py` (beide Annahmen übernehmen das Feld)
- Modify: `backend/app/services/feedback_weiterleitung.py` (`nutzlast` um `"benachrichtigen"`)
- Modify: `frontend/src/lib/api/index.ts` (`FeedbackPayload.benachrichtigen: boolean`, `FeedbackReport`-Felder aus Task 2)
- Modify: `frontend/src/lib/components/FeedbackModal.svelte` (Kästchen vor dem Ausklapper, Eintrag im Ausklapper)
- Modify: `frontend/e2e/feedback-melden.spec.ts`
- Test: `backend/tests/test_melder_benachrichtigen.py`, `backend/tests/test_feedback_weiterleitung.py`

**Interfaces:**
- Consumes: Spalte `benachrichtigen` (Task 1).
- Produces: Kästchen mit Beschriftung „Mich per E-Mail über den Stand informieren“, standardmäßig an, im Aufruf als `benachrichtigen`. Im Ausklapper eine `dt`-Zeile `benachrichtigen` mit dem gewählten Wert.

- [ ] **Step 1: Failing tests:**
  - Backend: `test_eingang_ohne_benachrichtigen` (Nutzlast ohne das Feld → 201, Zeile `benachrichtigen is True`), `test_eingang_abbestellt` (`False` übernommen), `test_dialog_abbestellt` (POST `/api/feedback` mit `False` → Zeile `False`); in `test_feedback_weiterleitung.py` erwartet die Nutzlast `"benachrichtigen"`.
  - E2E: In `feedback-melden.spec.ts` die erwarteten Schlüssel um `'benachrichtigen'` erweitern (Ausklapper-Liste und Nutzlast). Neuer Test `abgewähltes Kästchen geht als false hinaus`.
- [ ] **Step 2:** `pytest tests/test_melder_benachrichtigen.py tests/test_feedback_weiterleitung.py -v` und `cd frontend && npx playwright test e2e/feedback-melden.spec.ts`. Erwartet: FAIL.
- [ ] **Step 3:** Umsetzen. Der Absatz `data-empfaenger="hersteller"` im Ausklapper bekommt den Satz: „Wenn Sie es wünschen, informiert Sie der Hersteller per E-Mail, wenn sich der Stand ändert.“ Ist `anHersteller` false (keine Weiterleitung, also mailt niemand), wird das Kästchen ausgeblendet und `benachrichtigen: false` gesendet. Ausnahme: Auf dem Hosting-Server selbst ist `anHersteller` ebenfalls false, dort mailt aber er. `GET /api/feedback/empfaenger` bekommt deshalb `benachrichtigt: bool` (= `ist_hosting() or weiterleitung.ist_aktiv()`), und das Kästchen hängt an diesem Feld. Dazu ein Backend-Test `test_empfaenger_nennt_benachrichtigung`.
- [ ] **Step 4:** Tests aus Step 2 und `npm run check` in `frontend/`. Erwartet: PASS.
- [ ] **Step 5: Commit** `feat(meldungen): Einwilligung zur Benachrichtigung im Dialog und in der Weiterleitung`

### Task 4: Antwortfeld und Zustand im Admin-Portal

**Files:**
- Modify: `frontend/src/routes/admin/+page.svelte` (Detail bei Zeile ~3443: neues Feld vor „Interne Notiz“; `patchFeedback` um `antwort`)
- Create: `frontend/e2e/feedback-antwort-im-admin.spec.ts`

**Interfaces:**
- Consumes: `FeedbackReport.antwort`, `.benachrichtigung`, `.benachrichtigung_faellig_at`, `.benachrichtigt_at` (Task 2/3).
- Produces: Feld „Antwort an den Melder“ mit Hinweis „wird per E-Mail verschickt“, Knopf „Antwort speichern“. Darunter `data-benachrichtigung="<zustand>"` mit Text: vorgemerkt „Mail geht um hh:mm hinaus“, gesendet „zuletzt benachrichtigt am …“, abbestellt „möchte keine E-Mail“, keine_adresse „keine Adresse“, unzustellbar/gesperrt/aufgegeben „nicht zustellbar“. Bei `aus` werden Feld und Zustand nicht angezeigt.

- [ ] **Step 1: Failing E2E** (Muster und Stubs wie in den bestehenden Admin-Specs, z. B. `ruecklaeufer-im-admin.spec.ts`):
  - `Antwort geht als eigenes Feld hinaus, nicht als Notiz`: Antwort eintippen und speichern. Der abgefangene PATCH-Körper ist genau `{ antwort: '…' }` und enthält kein `admin_note`.
  - `Zustand der Benachrichtigung wird genannt`: Stub `benachrichtigung: 'vorgemerkt'` → Text „Mail geht um“.
  - `selbst gehostet kein Antwortfeld`: `benachrichtigung: 'aus'` → kein Feld „Antwort an den Melder“.
- [ ] **Step 2:** `npx playwright test e2e/feedback-antwort-im-admin.spec.ts`. Erwartet: FAIL.
- [ ] **Step 3:** Umsetzen. Feld und Notiz klar unterschieden (Überschrift und Hinweis).
- [ ] **Step 4:** Spec und `npm run check`. Erwartet: PASS.
- [ ] **Step 5: Commit** `feat(admin): Antwort an den Melder und Stand der Benachrichtigung`

### Task 5: Doku

**Files:**
- Modify: `wiki/Meldungen.md` (Abschnitt „Was Sie danach hören“ für Anwender; im Betreiberteil Antwortfeld, Wartezeit, Zustände)
- Modify: `CLAUDE.md` (Abschnitt „Meldungen aus der Anwendung“: ein Absatz mit Regeln und Tests)

- [ ] **Step 1:** Texte schreiben (Regeln: hosting-only, Status-Liste, 5 min, kein Link, `admin_note` nie hinaus, Vertrag nur erweitert).
- [ ] **Step 2: Commit** `docs(meldungen): Benachrichtigung des Melders`
