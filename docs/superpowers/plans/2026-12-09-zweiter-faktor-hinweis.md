# Hinweis auf den zweiten Faktor: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Konten ohne TOTP und ohne Passkey bekommen nach dem Login einen Dialog. Über ihn lässt sich beides einrichten, und „Später erinnern“ stellt ihn serverseitig für 7 Tage zurück.

**Architecture:** Eine reine Regel (`services/zweiter_faktor.py`) entscheidet, `/api/auth/me` liefert das Ergebnis, und `POST /api/auth/zweiter-faktor/spaeter` stellt zurück. Im Frontend fragt ein Dialog `/me` nur auf erlaubten Seiten ab. Er nutzt `PasskeyVerwaltung` und eine aus zwei Kopien herausgelöste `TotpEinrichtung`.

**Tech Stack:** FastAPI, SQLAlchemy async, Alembic, pytest (PostGIS); SvelteKit 5 (Runes), Playwright.

**Spec:** `docs/superpowers/specs/2026-12-09-zweiter-faktor-hinweis-design.md`

## Global Constraints

- Zurückstellen: genau 7 Tage (`ZURUECKSTELLEN = timedelta(days=7)`), serverseitig in `users.zweiter_faktor_hinweis_bis`.
- Ein Passkey allein zählt als vorhanden, ebenso TOTP allein (`mfa_enabled`).
- Demo-Konten (`users.is_demo`) bekommen den Hinweis nie, und `spaeter` wirkt bei ihnen nicht (204 ohne Schreiben).
- Der Dialog erscheint nur, wo `erlaubt(pfad)` aus `$lib/saison/store.ts` gilt (Planung, Org-Admin, Admin). Nie im Fahrer-Link, in der Tracking-Ansicht, im Share-Link, auf der Statusseite oder unter `/oauth/*`.
- X und Escape schließen nur für diese Seitensitzung, ohne Serveraufruf. Nur der Knopf „Später erinnern“ ruft `spaeter`.
- `spaeter` liegt nicht hinter der Plansperre (kein `get_org_context`, nur `get_current_user`).
- Fehlt `zweiter_faktor` in der `/me`-Antwort (alte Mocks, alter Server), erscheint kein Dialog.
- Migration `0089`, `down_revision = "0088"`.
- Wortlaut deutsch, Du-Form wie im übrigen Portal.

## Review Focus

- `/me` mit Org-Sitzung und mit Superadmin-Sitzung: Beide liefern `zweiter_faktor`. Test in Task 2.
- Konto richtet TOTP ein, nachdem es zurückgestellt hat: Der Hinweis bleibt aus, weil `vorhanden` vor `hinweis_bis` greift. Test in Task 1 (`test_vorhanden_schlaegt_alles`).
- Passkey wird wieder gelöscht: Der Hinweis kommt zurück, sofern er nicht zurückgestellt ist. Test in Task 2 (`test_passkey_entfernt_hinweis_wieder_faellig`).
- Dialog auf der Tracking-Ansicht derselben Organisation: Er darf nicht erscheinen. Test in Task 4.
- `spaeter` schlägt fehl (Netz oder 500): Der Dialog schließt trotzdem für diese Seitensitzung, statt hängen zu bleiben. Test in Task 4.

---

### Task 1: Reine Regel

**Files:**
- Create: `backend/app/services/zweiter_faktor.py`
- Test: `backend/tests/test_zweiter_faktor_hinweis.py`

**Interfaces:**
- Produces:
  - `ZURUECKSTELLEN: timedelta`
  - `vorhanden(mfa_enabled: bool, anzahl_passkeys: int) -> bool`
  - `hinweis_faellig(*, vorhanden: bool, is_demo: bool, hinweis_bis: datetime | None, jetzt: datetime) -> bool`
  - `zurueckgestellt_bis(jetzt: datetime) -> datetime`

- [ ] **Step 1: Write the failing tests** (no DB)

```python
JETZT = datetime(2026, 12, 9, 12, tzinfo=UTC)

@pytest.mark.parametrize("mfa,passkeys,erwartet", [(False,0,False),(True,0,True),(False,1,True),(True,2,True)])
def test_vorhanden(mfa, passkeys, erwartet):
    assert zweiter_faktor.vorhanden(mfa, passkeys) is erwartet

def test_ohne_faktor_faellig():
    assert zweiter_faktor.hinweis_faellig(vorhanden=False, is_demo=False, hinweis_bis=None, jetzt=JETZT)

def test_demo_nie():
    assert not zweiter_faktor.hinweis_faellig(vorhanden=False, is_demo=True, hinweis_bis=None, jetzt=JETZT)

def test_zurueckgestellt_nicht_faellig():
    assert not zweiter_faktor.hinweis_faellig(vorhanden=False, is_demo=False, hinweis_bis=JETZT + timedelta(seconds=1), jetzt=JETZT)

def test_zurueckstellung_abgelaufen_wieder_faellig():
    assert zweiter_faktor.hinweis_faellig(vorhanden=False, is_demo=False, hinweis_bis=JETZT, jetzt=JETZT)

def test_vorhanden_schlaegt_alles():
    assert not zweiter_faktor.hinweis_faellig(vorhanden=True, is_demo=False, hinweis_bis=None, jetzt=JETZT)

def test_zurueckstellen_sind_sieben_tage():
    assert zweiter_faktor.zurueckgestellt_bis(JETZT) == JETZT + timedelta(days=7)
```

- [ ] **Step 2: Run, expect ImportError.** `cd backend && pytest tests/test_zweiter_faktor_hinweis.py -q`
- [ ] **Step 3: Implement.** Module docstring in German: why, and that stage 2 (Pflicht) builds on it. `hinweis_bis == jetzt` counts as expired (`hinweis_bis > jetzt` blocks).
- [ ] **Step 4: Run, expect PASS.** Also run `ruff check app/`.
- [ ] **Step 5: Commit** `feat: Regel für den Hinweis auf den zweiten Faktor`

### Task 2: Spalte, `/me` und „Später“

**Files:**
- Create: `backend/alembic/versions/0089_zweiter_faktor_hinweis.py`
- Modify: `backend/app/models/user.py` (Spalte neben `mfa_enabled`)
- Modify: `backend/app/api/routes/auth.py` (`MeResponse`, `me`, neuer Endpunkt nach `/mfa/status`)
- Test: `backend/tests/test_zweiter_faktor_hinweis.py` (DB-Teil, Fixture wie `konto` in `test_passkey_anmeldung.py`, mit `reset_db_engine`)

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `User.zweiter_faktor_hinweis_bis: Mapped[datetime | None]` (timestamptz, nullable)
  - `class ZweiterFaktor(BaseModel): vorhanden: bool; totp: bool; passkeys: int; hinweis_faellig: bool`
  - `MeResponse.zweiter_faktor: ZweiterFaktor` (immer gesetzt)
  - `POST /api/auth/zweiter-faktor/spaeter` → 204; Abhängigkeit nur `get_current_user`, `get_db`; Rate-Limit `rate_limit("zweiter-faktor-spaeter", max_attempts=20, window_seconds=300)`

- [ ] **Step 1: Write failing tests** (real DB, via `AsyncClient(ASGITransport)`, Bearer wie `_bearer` dort; Superadmin-Token mit `create_token(str(user.id), True, None, None, None, user.token_version)`; Signatur von `create_token` vorher in `auth.py` nachsehen)
  - `test_me_ohne_faktor_faellig`: `r.json()["zweiter_faktor"] == {"vorhanden": False, "totp": False, "passkeys": 0, "hinweis_faellig": True}`
  - `test_me_superadmin_bekommt_feld`: Superadmin-Token, das Feld ist da, `hinweis_faellig` ist True.
  - `test_me_mit_totp_nicht_faellig`: `mfa_enabled=True` direkt in der DB gesetzt, dann `vorhanden` True und `hinweis_faellig` False.
  - `test_me_mit_passkey_nicht_faellig`: `Passkey`-Zeile direkt eingefügt (credential_id=os.urandom(16), public_key=b"x", name="Test"), dann `passkeys == 1` und `hinweis_faellig` False.
  - `test_passkey_entfernt_hinweis_wieder_faellig`: Zeile löschen, danach ist `hinweis_faellig` wieder True.
  - `test_spaeter_stellt_sieben_tage_zurueck`: POST ergibt 204. `/me` zeigt danach `hinweis_faellig` False, und in der DB liegt `hinweis_bis` zwischen jetzt+7d−60s und jetzt+7d+60s.
  - `test_spaeter_bei_demo_ohne_wirkung`: `is_demo=True`, dann 204 und `hinweis_bis` bleibt None.
  - `test_spaeter_bei_abgelaufenem_plan`: Ein `OrganizationPlan` mit `valid_until` vor 30 Tagen (Modell und Felder in `services/org_plan.py` bzw. Migration `0051` nachsehen), danach ist POST mit Org-Token trotzdem 204.
  - `test_spaeter_ohne_anmeldung_401`.
- [ ] **Step 2: Run, expect FAIL** (Feld fehlt, 404).
- [ ] **Step 3: Migration 0089** (`add_column users.zweiter_faktor_hinweis_bis DateTime(timezone=True) nullable`; downgrade `drop_column`); Docstring verweist auf die Spec.
- [ ] **Step 4: Modell, `me`, Endpunkt.** In `me`: `anzahl = await db.scalar(select(func.count()).select_from(Passkey).where(Passkey.user_id == current_user.id))`, Zeit über `datetime.now(UTC)`. Im Endpunkt: bei `is_demo` ohne Schreiben 204, sonst `zurueckgestellt_bis` setzen und committen.
- [ ] **Step 5: Run Task-1- und Task-2-Tests, dazu `tests/test_passkey_anmeldung.py` und `tests/test_mfa_cookie_name.py` (MagicMock(spec=User) muss weiter funktionieren). Expect PASS; `ruff check app/`.**
- [ ] **Step 6: Commit** `feat: /me meldet den zweiten Faktor, „Später erinnern“ stellt zurück`

### Task 3: TOTP-Einrichtung als Komponente

**Files:**
- Create: `frontend/src/lib/components/TotpEinrichtung.svelte`
- Modify: `frontend/src/routes/o/[slug]/plan/+page.svelte` (Zustand und Funktionen `mfa*` ab ~Zeile 179 sowie das zugehörige Markup im Reiter `konto` entfernen und durch `<TotpEinrichtung />` ersetzen; `QRCode`- und `mfaApi`-Import entfernen, falls danach ungenutzt)
- Modify: `frontend/src/routes/admin/+page.svelte` (dasselbe ab ~Zeile 1598, Reiter `mfa`)
- Modify: `frontend/src/lib/components/PasskeyVerwaltung.svelte` (Prop `onEingerichtet`)
- Test: `frontend/e2e/totp-einrichtung.spec.ts`

**Interfaces:**
- Produces:
  - `TotpEinrichtung.svelte` Props: `{ nurEinrichten?: boolean = false; onAktiviert?: () => void }`. Lädt den Status selbst (`mfaApi.status()`) beim Mounten. Mit `nurEinrichten` gibt es keinen Deaktivieren-Weg. Nach erfolgreichem `confirm` wird `onAktiviert?.()` aufgerufen.
  - `PasskeyVerwaltung.svelte` Prop `{ onEingerichtet?: (p: PasskeyInfo) => void }`, aufgerufen nach erfolgreichem `register`.

- [ ] **Step 1: Write failing e2e test.** Er nutzt die Komponentenhülle (`e2e/harness/`, Muster einer bestehenden Harness-Spec übernehmen) mit gestubbtem `mfaApi`:
  - `einrichten zeigt QR und aktiviert mit Code`: Klick auf „Einrichten“ macht ein `img` (QR) und das Geheimnis sichtbar. Code `123456` eingeben und „Aktivieren“ klicken. Danach ging `POST /api/auth/mfa/confirm` mit `{code:'123456'}` hinaus, und „MFA erfolgreich aktiviert“ steht da.
  - `nurEinrichten bietet kein Deaktivieren`: Status `mfa_enabled: true` mit `nurEinrichten`, dann hat der Knopf „Deaktivieren“ die Anzahl 0.
- [ ] **Step 2: Run, expect FAIL.** `cd frontend && npx playwright test e2e/totp-einrichtung.spec.ts`
- [ ] **Step 3: Extract.** Markup, Klassen und Texte aus der Planung übernehmen (die maßgebliche Fassung). Die Admin-Fassung weicht womöglich im Text ab; dann gilt der Planungs-Text. Beide Seiten auf die Komponente umstellen, `onEingerichtet` in `PasskeyVerwaltung` ergänzen.
- [ ] **Step 4: Run** the new spec, plus `npm run check` and the specs that touch these pages: `npx playwright test e2e/passkey-anmeldung.spec.ts e2e/planung-am-telefon.spec.ts e2e/admin-am-telefon.spec.ts`. Expect PASS.
- [ ] **Step 5: Commit** `refactor: TOTP-Einrichtung als gemeinsame Komponente`

### Task 4: Dialog, Einhängen, Doku

**Files:**
- Create: `frontend/src/lib/components/ZweiterFaktorDialog.svelte`
- Modify: `frontend/src/lib/api/index.ts` (`MeResult.zweiter_faktor?`, `authApi.zweiterFaktorSpaeter`)
- Modify: `frontend/src/routes/o/[slug]/+layout.svelte` (neben `FeedbackModal`)
- Modify: `frontend/src/routes/admin/+page.svelte` (einmal am Ende des Markups)
- Modify: `wiki/Sicherheit-und-Datenschutz.md` (Absatz „Hinweis auf den zweiten Faktor“ nach „Passkeys“)
- Modify: `CLAUDE.md` (Absatz am Ende von „### Passkeys …“: Regel, Feld, 7 Tage, Seiten, Tests, Stufe 2 setzt hier auf)
- Test: `frontend/e2e/zweiter-faktor-hinweis.spec.ts`

**Interfaces:**
- Consumes: Task 2 (`/me`-Feld, `POST …/spaeter`), Task 3 (beide Props).
- Produces:
  - `interface ZweiterFaktor { vorhanden: boolean; totp: boolean; passkeys: number; hinweis_faellig: boolean }`, `MeResult.zweiter_faktor?: ZweiterFaktor`
  - `authApi.zweiterFaktorSpaeter: () => api.post<void>('/api/auth/zweiter-faktor/spaeter', {})`
  - `ZweiterFaktorDialog.svelte`, ohne Props. Beim Mounten prüft er `erlaubt(page.url.pathname)`; nur dann ruft er `authApi.me()` auf. Er öffnet sich bei `zweiter_faktor?.hinweis_faellig === true`.

- [ ] **Step 1: Write failing e2e tests.** Basis ist `mockOrgPortal`, dessen `/me`-Antwort um eine Option `zweiterFaktor?: object` erweitert wird; ohne Angabe fehlt das Feld wie heute. Dazu `**/api/auth/zweiter-faktor/spaeter` abfangen und mitzählen.
  - `erscheint in der Planung, wenn fällig`: `/o/<slug>/plan`, dann ist `role=dialog` mit Namen „Konto absichern“ sichtbar.
  - `erscheint nicht ohne Feld` (alter Server oder Mock): Dialog hat Anzahl 0.
  - `erscheint nicht auf der Tracking-Ansicht`: `/o/<slug>/tracking/<id>` mit fälligem Hinweis, Dialog hat Anzahl 0.
  - `erscheint nicht bei hinweis_faellig false`.
  - `Später erinnern schickt den Aufruf und schließt`: genau 1 Aufruf, danach ist der Dialog weg.
  - `Escape schließt ohne Aufruf`: 0 Aufrufe, Dialog weg.
  - `Später bei Fehler schließt trotzdem`: Route antwortet 500, Dialog weg.
  - `Authenticator-App im Dialog einrichten schließt ihn`: Wahl „Authenticator-App“, dann QR, Code, Aktivieren. Danach erscheint der Erfolgstext, der Dialog schließt nach Klick auf „Fertig“, und es gab keinen `spaeter`-Aufruf.
  - `Passkey-Wahl nur, wo der Browser es kann`: Ohne `PublicKeyCredential` (per `addInitScript` löschen) ist nur „Authenticator-App“ angeboten.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement dialog.** Er nutzt das Modalmuster von `FeedbackModal.svelte` (`role="dialog"`, `aria-modal`, `aria-labelledby` → Titel „Konto absichern“). Er schließt nicht per Klick daneben. Inhalt: zwei Sätze Begründung (sinngemäß: „Dein Konto ist nur mit einem Passwort geschützt. Mit einem Passkey oder einer Authenticator-App kommt niemand hinein, der nur dein Passwort kennt.“). Dann die Wahl „Passkey (empfohlen)“ (nur bei `passkeysVerfuegbar()`) und „Authenticator-App“. Die gewählte Variante zeigt `<PasskeyVerwaltung onEingerichtet=…>` bzw. `<TotpEinrichtung nurEinrichten onAktiviert=…>`. Nach dem Einrichten kommt die Erfolgsansicht mit „Fertig“. Fußzeile: „Später erinnern“ (ruft `zweiterFaktorSpaeter`, Fehler werden geschluckt, schließt in jedem Fall). X und Escape schließen ohne Aufruf.
- [ ] **Step 4: Mount** in Org-Layout und Admin-Seite. Wiki und `CLAUDE.md` schreiben.
- [ ] **Step 5: Run** the new spec, `npm run check`, and all e2e tests that use `mockOrgPortal` (`grep -l mockOrgPortal e2e/*.ts`). Expect PASS.
- [ ] **Step 6: Commit** `feat: Dialog „Konto absichern“ nach dem Login`
