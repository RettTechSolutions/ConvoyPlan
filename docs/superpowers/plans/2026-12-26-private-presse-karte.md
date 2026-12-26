# Private Freigabekarte Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eingetragene Presseleute sehen und entscheiden wartende Beiträge aus Foto-Link und WhatsApp im Privatchat mit dem Bot.

**Architecture:** Neue Datei `backend/app/services/aktionsseite_presse_karte.py` hält Regeln und Durchgang; ein Abgleich in der Bot-Schleife (`einmal_abholen`) vergleicht je Karte den gewünschten Stand (Hash) mit dem gezeigten. Knöpfe gehen über `aktionsseite_freigabe.aendern`. Bestehende Freigabewege kennen die Karten nicht.

**Tech Stack:** FastAPI, SQLAlchemy async, Alembic, httpx (Bot-API), SvelteKit/Svelte 5, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-26-private-presse-karte-design.md`

## Global Constraints

- Schalter `public_trackers.presse_karten_privat`, Standard **aus**. Aus heißt: kein einziger Aufruf an Telegram mit Bild oder Text eines Beitrags aus `foto_link`/`whatsapp`.
- Nur Quellen `aktionsseite_whatsapp.HINWEIS_QUELLEN` (`whatsapp`, `foto_link`). Nie in eine Gruppe. Telegram-Beiträge und ihre Gruppenkarte bleiben unverändert, ebenso die Hinweiszeile.
- Bild nur aus `PublicTrackerPhotoData.klein` bzw. `gross` (neu kodiert, ohne Metadaten). Keine Koordinate, keine Geräte- oder Absenderkennung, keine Telefonnummer. `sender_name` nur bei `show_sender`.
- `callback_data` wird nichts geglaubt: jeder Knopfdruck prüft Presse dieser Seite, Organisation des Bots, Schalter, Karte gehört zu dieser Person (`telegram_user_id`, `message_id`), Chat ist privat. Modul prüft `einmal_abholen`.
- Übergänge nur über `aktionsseite_freigabe.aendern`; danach Audit und `freigabe.nachziehen`-Wirkung (`_vergessen(slug)`).
- Höchstens `KARTEN_OFFEN` = 10 offene Karten je Person und Seite; Ton höchstens alle `PRESSE_HINWEIS_PAUSE` (15 min) je Person und Seite.
- Fehlermeldungen und Log tragen nie Token, URL, Namen oder Beitragstext.
- Kein Senden an Telegram, während eine Zeilensperre gehalten wird.
- Migration `0102`, `down_revision = "0101"`. Kein `autocommit_block`.
- Antwortmodelle der öffentlichen Seite (EventTracker) bleiben unverändert.
- Texte deutsch, knapp, wie die vorhandenen. Kommentare erklären Gründe, nicht Abläufe. Zeilen wie im Bestand (ruff).

## Review Focus

1. Telegram antwortet mit Zeitüberschreitung, obwohl die Karte ankam: Eine zweite Karte ist hinnehmbar, eine Karte ohne Eintrag darf beim Knopfdruck nichts auslösen (Aufgabe 2, 3).
2. Dieselbe Person ist Presse zweier Seiten derselben Organisation: Karten, Zählung und `/karten aus` stimmen für beide (Aufgabe 1, 2).
3. Die Person blockiert den Bot mit offenen Karten und gibt ihn später frei: keine Dauerschleife, danach wird nachgezogen (Aufgabe 2).
4. Ein Beitrag ohne Foto (Link aus WhatsApp) oder mit Video: Karte kommt trotzdem, mit Vorschaubild, Standbild oder nur als Text (Aufgabe 2).
5. Bildunterschrift über 1024 Zeichen (langer Text plus Angaben): gekürzt statt abgelehnt (Aufgabe 2).

---

### Task 1: Daten, Zugang und Org-Admin-Schnittstelle

**Files:**
- Create: `backend/alembic/versions/0102_presse_karten.py`
- Modify: `backend/app/models/public_tracker.py`, `backend/app/models/__init__.py` (falls dort gelistet), `backend/app/services/org_export.py` (`NICHT_EXPORTIERT`), `backend/app/services/aktionsseite_telegram.py`, `backend/app/api/routes/aktionsseite.py`, `backend/app/api/routes/aktionsseite_telegram.py`
- Test: `backend/tests/test_aktionsseite_presse_karte_zugang.py`

**Interfaces (Produces):**
- `PublicTracker.presse_karten_privat: bool` (server_default false), in Anlegen/Ändern/Antwort der Org-Routen wie `show_sender`, Vorgabe `False`.
- `PublicTrackerPresse.privat_seit: datetime | None`, `.karten_aus: bool` (false), `.karte_laut_at: datetime | None`.
- `PublicTrackerPresseKarte` (`public_tracker_presse_karten`): `id` uuid PK; `organization_id` FK CASCADE; `tracker_id` FK SET NULL; `post_id` FK `public_tracker_posts.id` SET NULL; `telegram_user_id` BigInteger; `message_id` BigInteger; `mit_bild: bool`; `weitere_ids` JSONB-Liste (Vorgabe leer); `stand` String(64); `faellig_ab` timestamptz null; `created_at`. Unique (`post_id`, `telegram_user_id`), Index auf `organization_id`.
- `PresseZeile.karten: Literal["an", "aus", "nicht_gestartet"]` in `GET …/telegram`.
- Startparameter `START_KARTEN = "karten"`, `KNOPF_KARTEN = "🔔 Karten privat bekommen"`.

Verhalten:
- `/presse CODE` im Privatchat, jeder Startlink und jede private Nachricht mit Befehl setzen `privat_seit = jetzt` für **alle** Einträge dieser Person in der Organisation des Bots (falls NULL). `/presse CODE` in der Gruppe gibt es heute nicht oder doch: im Code nachsehen; wo eine Eintragung außerhalb des Privatchats möglich ist, bekommt die Antwort den Knopf `KNOPF_KARTEN` mit `startlink(bot, "karten")`.
- `/karten an`, `/karten aus` nur im Privatchat, für alle Einträge der Person in dieser Organisation. Ohne Eintrag: „Freigeben darf nur die Presse.“ Ohne Argument: aktueller Stand und beide Befehle. Der Befehl steht in `BEFEHLE` für den Privatchat.
- `my_chat_member` im **privaten** Chat (heute ignoriert oder als Gruppe behandelt, prüfen): Status `kicked` setzt `privat_seit = NULL`, `member` setzt es für vorhandene Einträge.
- `TEXT_PRESSE_EINGETRAGEN` sagt in einem Satz, dass Fotos aus Foto-Link und WhatsApp hier als Karte kommen, **nur wenn der Schalter der Seite an ist**.

- [ ] **Step 1: Tests schreiben** in der Art von `test_aktionsseite_telegram.py` (Fixtures dort: `telegram`, `seite`, `_update`, `_code`): `test_schalter_ist_aus_und_laesst_sich_setzen`, `test_start_merkt_den_privatchat_fuer_alle_seiten_der_organisation`, `test_karten_aus_und_an`, `test_karten_ohne_presse_wird_abgewiesen`, `test_blockiert_und_wieder_freigegeben`, `test_org_admin_sieht_wer_karten_bekommt`, `test_eingetragen_nennt_karten_nur_mit_schalter`, `test_zweite_organisation_bleibt_unberuehrt`.
- [ ] **Step 2: Tests laufen lassen**, erwartet: FAIL.
- [ ] **Step 3: Migration und Modelle**, dann Verhalten umsetzen. Upgrade, Downgrade, Upgrade an der Testdatenbank laufen lassen.
- [ ] **Step 4:** `pytest tests/test_aktionsseite_presse_karte_zugang.py tests/test_aktionsseite_telegram.py tests/test_aktionsseite_bot_befehle.py tests/test_aktionsseite_gruppe_einrichten.py -q`, dazu die Tests zu `NICHT_EXPORTIERT` (`-k export`), erwartet: PASS. `ruff check app/`.
- [ ] **Step 5: Commit** „Private Karte: Schalter, Zugang und Tabelle“.

### Task 2: Karten senden, nachziehen und entfernen

**Files:**
- Create: `backend/app/services/aktionsseite_presse_karte.py`
- Modify: `backend/app/services/telegram.py`, `backend/app/services/aktionsseite_telegram.py` (`einmal_abholen`)
- Test: `backend/tests/test_aktionsseite_presse_karte.py`

**Interfaces:**
- Consumes: Task 1.
- Produces in `telegram.py`: `TelegramApi.foto_senden(chat_id, bild: bytes, text, *, knoepfe, verdeckt=False, stumm=False) -> dict` (`sendPhoto`, `protect_content=True`); `foto_ersetzen(chat_id, message_id, bild: bytes, text, knoepfe, *, verdeckt=False) -> None` (`editMessageMedia` mit `attach://`); `unterschrift(chat_id, message_id, text, knoepfe) -> None` (`editMessageCaption`, „not modified“ ist kein Fehler); `album_senden(chat_id, bilder: list[bytes], *, verdeckt=False) -> list[int]` (`sendMediaGroup`, 2–10; bei einem Bild `sendPhoto`), `senden(..., stumm=False)`.
- Produces in `aktionsseite_presse_karte.py`: `KARTEN_OFFEN = 10`, `KARTEN_JE_DURCHGANG = 20`, `TEXT_MAX = 1024`; `@dataclass(frozen=True) Inhalt(text: str, knoepfe: list[list[dict]], bild: bool, verdeckt: bool)` mit `stand() -> str` (SHA-256); `inhalt(post, *, konvoi, bilder, video, verzoegerung_min, pruefer, neu, jetzt) -> Inhalt` (rein); `entfernt() -> Inhalt` („Diese Karte gilt nicht mehr.“, kein Bild, keine Knöpfe); `async abgleichen(db, api, org_id, jetzt=None) -> int`; `callback(karten_id: uuid.UUID, aktion: str) -> str` und `callback_lesen(daten) -> tuple[uuid.UUID, str] | None` mit Präfix `k:` (≤ 64 Bytes, verschieden vom Format der Gruppenkarte).

Regeln für `abgleichen`:
- Empfänger: Einträge der Seiten mit Schalter an, `privat_seit` gesetzt, `karten_aus` falsch.
- Vorhandene Karten: Beitrag weg, Schalter aus, ausgetragen oder `karten_aus` ergibt `entfernt()`, danach wird die Zeile gelöscht. Sonst `inhalt(...)`; bei abweichendem `stand` nachziehen. `abgelehnt` und `zurueckgezogen`: neutrales Bild (einmal erzeugtes graues WebP/JPEG mit Pillow, ohne Schrift), auch die `weitere_ids` werden gelöscht, und wo Telegram das nicht mehr zulässt, durch das neutrale Bild ersetzt.
- Wird ein abgelehnter oder zurückgezogener Beitrag wieder freigegeben, zeigt die Karte das Bild wieder.
- Neue Karten: wartende Beiträge ohne Karte dieser Person, älteste zuerst, bis `KARTEN_OFFEN` offene (Status `wartet`) je Person und Seite. Stehen danach weitere aus, trägt die jüngste offene Karte die Zeile „… und N weitere warten im Browser.“ (Teil von `inhalt`/`stand`, also zieht sie nach).
- Verdeckt (`neu`): Foto-Link, wenn `foto_geraet` fehlt oder `freigegeben_at` NULL; WhatsApp, wenn von `sender_wa_id` noch kein Beitrag je `freigegeben` war (`reviewed_at` gesetzt und Status `freigegeben`).
- Text: „{Konvoi} · Foto-Link|WhatsApp[ · neues Gerät|neuer Absender]“, dann Zeit (`tg._uhrzeit`) und Herkunft des Orts (`ort_quelle`: „Ort aus GPS“, „Ort aus der Aufnahmezeit“, „Ort aus dem Eingang“, „Ort von Hand“), der Text in „…“ oder „(ohne Text)“, „1 von N Fotos“ ab zwei, Link samt Dienst, Video mit Länge und Ton-Hinweis wie `karte`. Status wie `karte`: wartet, freigegeben mit frühestem Zeitpunkt, öffentlich seit, abgelehnt, zurückgezogen, jeweils mit Prüfer. Zu lang: zuerst den Beitragstext kürzen („…“).
- Knöpfe, wartet: `alle` („Alle N zeigen“, ab zwei Fotos) bzw. `video` („Video zeigen“), `frei`, `ablehnen`, `text`, `sperren` (nur Foto-Link mit Gerät, nicht gesperrt). Freigegeben: `text`, `zurueck`. Abgelehnt/zurückgezogen: `frei` („Doch freigeben“).
- Fehler: 429/Netz/5xx beendet den Durchgang für diese **Person** und setzt bei vorhandener Karte `faellig_ab`; 429 beendet ihn für alle. 403 setzt `privat_seit` NULL (Karten bleiben stehen, es wird nicht weiter versucht, bis sie wieder schreibt). Karte gelöscht („message to edit not found“): Zeile bleibt mit neuem `stand`, keine zweite Karte.
- Nach jedem erfolgreichen Senden sofort committen.
- Bilder (Bytes) erst laden, wenn gesendet wird, nicht für den Hash.
- Aufruf in `einmal_abholen` nach `karten_nachholen`, mit demselben Muster (Ausnahme loggen, Rollback).

- [ ] **Step 1: Tests schreiben**, Karten über `foto_link`-Beiträge direkt in der Datenbank: `test_schalter_aus_kein_aufruf`, `test_nur_gestartete_presse_dieser_seite`, `test_nie_in_die_gruppe`, `test_neues_geraet_verdeckt_bekanntes_offen`, `test_neuer_whatsapp_absender_verdeckt`, `test_freigabe_im_browser_aendert_alle_karten`, `test_ablehnung_ersetzt_das_bild_und_raeumt_das_album`, `test_wieder_freigegeben_zeigt_das_bild`, `test_elf_beitraege_zehn_karten_und_eine_zeile`, `test_erledigt_rueckt_nach`, `test_zweite_karte_kommt_stumm`, `test_403_haelt_niemanden_auf`, `test_429_beendet_und_holt_nach`, `test_geloeschter_beitrag_nimmt_das_bild_heraus`, `test_schalter_aus_nimmt_karten_zurueck`, `test_ausgetragen_nimmt_karten_zurueck`, `test_langer_text_wird_gekuerzt`, `test_link_ohne_bild_und_video_mit_standbild`, `test_presse_zweier_seiten`, `test_blockiert_und_wieder_gestartet_zieht_nach`, `test_keine_koordinate_und_keine_kennung`. `FalscheBotApi` um `sendPhoto`/`sendMediaGroup`-Antworten und die Felder aus multipart erweitern.
- [ ] **Step 2: Laufen lassen**, erwartet: FAIL. **Step 3: Umsetzen.**
- [ ] **Step 4:** neue Datei und `-k aktionsseite` grün, `ruff check app/`.
- [ ] **Step 5: Commit** „Private Karte: senden, nachziehen, entfernen“.

### Task 3: Knöpfe der privaten Karte

**Files:**
- Modify: `backend/app/services/aktionsseite_presse_karte.py`, `backend/app/services/aktionsseite_telegram.py` (`_knopf`, `_neuer_text`, `_privat`), `backend/app/services/aktionsseite_freigabe.py` (`Pruefer.telegram_id`), ggf. `backend/app/services/aktionsseite_foto_link.py` (gemeinsame Gerätesperre)
- Test: `backend/tests/test_aktionsseite_presse_karte_knoepfe.py`

**Interfaces:**
- Consumes: Task 2.
- Produces: `Pruefer(telegram_id: int | None = None, …)`, `aendern` setzt `reviewed_by_telegram_id` daraus (andere leer); `async knopf(lauf, cq) -> None` in `aktionsseite_presse_karte.py`, gerufen aus `_knopf`, wenn `callback_data` mit `k:` beginnt.

Verhalten:
- Prüfung nach Global Constraints; unbekannt: „Diese Karte gilt nicht mehr.“, nicht mehr Presse: `TEXT_NUR_PRESSE` als Alarm.
- `frei`/`ablehnen`/`zurueck`: Beitrag mit `with_for_update()` neu laden (`populate_existing`), `aendern` rufen, committen, Audit wie `_knopf` heute (`telegram_user_id`, `name`), `_vergessen(slug)`, quittieren, dann nur **diese** Karte gleich nachziehen; die übrigen zieht `abgleichen`. `FreigabeFehler` 409: „Schon erledigt.“ und Karte nachziehen.
- `frei` bei mehreren Fotos, deren Rest diese Person nicht gezeigt bekam (`weitere_ids` leer), und bei ungesehenem Video: Karte zeigt „3 Fotos hast du noch nicht gesehen. Trotzdem freigeben?“ (Einzahl beachten) mit `alle`/`video`, `frei!`, `doch_nicht`. Erst `frei!` gibt frei. Beim Video zählt „gezeigt“ ebenso über `weitere_ids`.
- `alle`: übrige Fotos (Position ≥ 1) als Album in den Privatchat, `verdeckt` wie die Karte, IDs in `weitere_ids`; ein zweiter Druck sendet nicht noch einmal. `video`: Datei per `sendVideo` (`TelegramApi.video_senden(chat_id, mp4: bytes, *, verdeckt=False) -> int`), fehlt sie: Quittung „Dieses Video ist gerade nicht abrufbar.“
- `text`: Aufforderung mit `force_reply` im Privatchat über `_eingabe_merken`; die Antwort wird in `_privat` **vor** den Befehlen erkannt und geht durch denselben Weg wie `_neuer_text`. Danach zieht die Karte nach.
- `sperren`: Rückfrage auf der Karte („Dieses Gerät sperren? Es kann dann nichts mehr schicken.“) mit `sperren!` und `doch_nicht`; dann dieselbe Funktion wie `POST /presse/{token}/beitraege/{id}/geraet-sperre` (dafür eine gemeinsame Dienstfunktion herausziehen, Verhalten der Route unverändert), Audit mit `telegram_user_id`.
- Rückfragen ändern `stand` der Karte so, dass `abgleichen` sie nicht im nächsten Durchgang wegwischt, sondern erst nach 10 Minuten oder bei geändertem Beitrag.

- [ ] **Step 1: Tests schreiben:** `test_freigeben_aus_der_karte` (Status, Prüfer, Protokoll, Gerät bekannt), `test_erscheint_nicht_frueher_als_ueber_den_browser`, `test_fremde_presse_und_fremde_nachricht_wirken_nicht`, `test_ausgetragen_wirkt_sofort`, `test_schalter_aus_wirkt_sofort`, `test_zwei_tippen_gleichzeitig_eine_entscheidung` (zwei Sitzungen, ein Audit-Eintrag), `test_mehrere_fotos_fragen_nach`, `test_nach_alle_zeigen_ohne_rueckfrage`, `test_alle_zeigen_nur_einmal`, `test_video_zeigen_und_fehlende_datei`, `test_text_aendern_im_privatchat`, `test_geraet_sperren_mit_rueckfrage`, `test_rueckfrage_ueberlebt_den_abgleich`, `test_gruppenkarte_unveraendert`.
- [ ] **Step 2: Laufen lassen**, erwartet: FAIL. **Step 3: Umsetzen.**
- [ ] **Step 4:** neue Datei, `-k aktionsseite` und `ruff check app/` grün.
- [ ] **Step 5: Commit** „Private Karte: Knöpfe“.

### Task 4: Oberfläche und Hinweise an die Fahrer

**Files:**
- Modify: `frontend/src/lib/api/index.ts`, `frontend/src/lib/components/AktionsseitenVerwaltung.svelte` (Schalter und Presseliste, wo sie heute steht), `frontend/src/routes/foto/+page.svelte`, `frontend/src/lib/foto/api.ts`, `backend/app/api/routes/aktionsseite_foto_link.py` (`FotoSeite`), `backend/app/services/aktionsseite_whatsapp.py`
- Test: `frontend/e2e/foto-link.spec.ts`, `frontend/e2e/foto-link-verwaltung.spec.ts` bzw. die Spec der Aktionsseiten-Verwaltung, `backend/tests/test_aktionsseite_foto_link*.py`, `backend/tests/test_aktionsseite_whatsapp*.py`

**Interfaces:** `FotoSeite.pruefung_telegram: bool` = Schalter der Seite. Wer die Antwort ohne das Feld bekommt (alter Server), zeigt nichts.

- Schalter-Text: „Fotos aus Foto-Link und WhatsApp der Presse privat in Telegram zeigen“, darunter „Auch ungeprüfte Fotos gehen dann über Telegram. Die Fahrer sehen das vor dem Abschicken.“ Ausgegraut mit Grund, solange kein Bot eingetragen ist (ein schon gesetzter Schalter lässt sich trotzdem ausschalten).
- Presseliste je Person: „bekommt Karten“, „Karten abgeschaltet“, „Bot noch nicht gestartet“, nur bei eingeschaltetem Schalter.
- `/foto`: „Zur Prüfung geht das Foto über Telegram an die Pressestelle.“ sichtbar über dem Absendeknopf, genau dann, wenn das Feld `true` ist.
- WhatsApp: Antwort auf `verbinden` trägt bei eingeschaltetem Schalter den Satz „Zur Prüfung gehen deine Beiträge über Telegram an die Pressestelle.“; `hilfe` bleibt.
- Farben und Schrift nach den Regeln in `CLAUDE.md` (keine festen Hexwerte, 4,5:1).

- [ ] **Step 1: Tests schreiben** (E2E: Hinweis an/aus, Schalter schickt das Feld, ausgegraut ohne Bot, Status je Person; Backend: Feld in `GET /api/foto`, WhatsApp-Satz an/aus). **Step 2:** FAIL. **Step 3:** umsetzen.
- [ ] **Step 4:** `npm run check`, betroffene Specs, `schrift-lesbar.spec.ts`, Backend `-k "foto_link or whatsapp"`, `ruff check app/` grün.
- [ ] **Step 5: Commit** „Private Karte: Schalter im Org-Admin, Hinweis für Fahrer“.

### Task 5: Dokumentation

**Files:** `wiki/Telegram-Presse-Freigabe.md`, `wiki/Foto-Link.md`, `wiki/WhatsApp-Fotos-posten.md`, `wiki/WhatsApp-einrichten.md`, `wiki/Sicherheit-und-Datenschutz.md`, `CLAUDE.md` (Abschnitt Aktionsseite), `CHANGELOG.md` ([Unreleased]), Handbücher und `katalog.json` per `docs/handbuecher/build.py ConvoyPlan-Anwenderhandbuch ConvoyPlan-Betriebshandbuch`.

- Für die Presse: starten, Karte lesen, verdeckte Bilder, alle Fotos zeigen, Gerät sperren, `/karten aus`.
- Datenschutz: Bei eingeschaltetem Schalter gehen auch ungeprüfte Fotos an Telegram; was nicht mitgeht; dass Telegram eine Kopie behalten kann, obwohl der Bot das Bild ersetzt.
- Jede Stelle, die bisher sagt, Foto-Link-Fotos gingen nur an die eigene Instanz, bekommt die Ausnahme (`grep -rn -i "telegram" wiki/Foto-Link.md docs/superpowers/specs/2026-12-25-foto-link-design.md`).

- [ ] Schreiben, `tests/test_aktionsseite_gruppe_einrichten.py` und `frontend/e2e/handbuecher.spec.ts` laufen lassen, Commit „Private Karte: Anleitung und Datenschutz“.
