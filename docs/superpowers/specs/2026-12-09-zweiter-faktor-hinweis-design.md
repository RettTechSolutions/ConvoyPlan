# Hinweis auf den zweiten Faktor nach dem Login

Stand: 2026-12-09 · Größe: kleine Änderung (Stufe 1 von 2)

## Warum

Konten, die sich nur mit Passwort anmelden, sind die Schwachstelle jeder Instanz. TOTP und
Passkeys gibt es schon, aber nur, wer den Reiter „Konto“ findet, richtet sie ein. Wer weder
TOTP noch einen Passkey hat, soll deshalb direkt nach dem Login darauf angesprochen werden und
beides an Ort und Stelle einrichten können.

**Stufe 1 (dieses Dokument):** Hinweis, der sich zurückstellen lässt. **Stufe 2 (später, eigene
Spec):** optional eine Pflicht je Organisation. Stufe 1 wird so gebaut, dass Stufe 2 nur
noch aufsetzt: derselbe Dialog ohne „Später“, dazu eine Sperre im Backend.

## Ziele, Nicht-Ziele, Anti-Ziele

- Ziel: Jedes echte Konto ohne zweiten Faktor sieht nach dem Login einen Dialog. Aus diesem
  Dialog lassen sich ein Passkey oder eine Authenticator-App einrichten.
- Ziel: „Später erinnern“ gilt serverseitig, also auf jedem Gerät, für 7 Tage.
- Nicht-Ziel: Pflicht, Sperren, Einstellung je Organisation (das ist Stufe 2).
- Anti-Ziel: Der Dialog darf den Einsatz nicht stören. Fahrer-Link, Tracking-Ansicht,
  Share-Link und Statusseite bleiben frei davon. Ebenso OAuth-Weiterleitungen (`/oauth/*`,
  Begleit-App, MCP-Zustimmung), damit kein Redirect hängen bleibt.
- Anti-Ziel: Demo-Konten (`is_demo`) bekommen ihn nie.

## Ansätze

- A) Eigener Schritt auf der Login-Seite. Abgelehnt: Es gibt zwei Login-Seiten und dazu die
  OAuth-Wege, und der Schritt würde den Redirect der Begleit-App blockieren.
- B) Banner im Layout wie `OrgPlanHinweis`. Abgelehnt: wird übersehen, und für die Pflicht
  bräuchte es doch einen zweiten Mechanismus.
- **C) Dialog nach dem Login, vom Server gesteuert. Gewählt.** Er greift auf jedem Anmeldeweg,
  die Entscheidung fällt an einer Stelle im Backend, und Stufe 2 setzt direkt darauf auf.

## Entwurf

**Backend**
- Migration `0089`: `users.zweiter_faktor_hinweis_bis` (timestamptz, nullable).
- Regel rein in `services/zweiter_faktor.py`:
  - `vorhanden(mfa_enabled, anzahl_passkeys) -> bool`
  - `hinweis_faellig(vorhanden, is_demo, hinweis_bis, jetzt) -> bool`

  Konstante `ZURUECKSTELLEN = 7 Tage`.
- `GET /api/auth/me` liefert zusätzlich
  `zweiter_faktor: { vorhanden: bool, totp: bool, passkeys: int, hinweis_faellig: bool }`.
  Das gilt für das Org-Portal und den Superadmin, denn beide laden `/me`.
- `POST /api/auth/zweiter-faktor/spaeter` setzt `hinweis_bis = jetzt + 7 Tage` (204). Das
  schreibt keine Lizenz- oder Plan-Daten und steht deshalb auch einer Organisation mit
  abgelaufenem Plan offen, so wie das Passwortändern. Gilt das Konto als Demo, gibt es 204
  ohne Wirkung.
- Audit nur beim Einrichten selbst (gibt es schon: `MFA_ENABLED`, Passkey angelegt). Das
  Zurückstellen wird nicht auditiert, es ist keine Sicherheitsänderung.

**Frontend**
- `$lib/components/TotpEinrichtung.svelte`: QR, Geheimnis, Bestätigen und Deaktivieren, aus
  der doppelten Fassung in `plan/+page.svelte` und `admin/+page.svelte` herausgelöst. Beide
  Stellen und der Dialog nutzen sie.
- `$lib/components/ZweiterFaktorDialog.svelte`: Er erklärt in zwei Sätzen, warum. Darunter
  die Wahl „Passkey (empfohlen)“, die `PasskeyVerwaltung` bzw. deren Anlegen-Ablauf nutzt,
  nur wo `passkeysVerfuegbar()`, und „Authenticator-App“, die `TotpEinrichtung` nutzt.
  Dazu der Knopf „Später erinnern“. Nach dem Einrichten bestätigt der Dialog kurz und
  schließt. Schließen per Escape oder X wirkt wie „Später“ für diese Sitzung, schreibt aber
  nichts zum Server. Nur der Knopf stellt für 7 Tage zurück.
- Eingehängt im Org-Layout (`routes/o/[slug]/+layout.svelte`) und im Superadmin-Bereich, nur
  auf Planung, Org-Admin und Admin, also auf denselben Seiten wie bei `saison/store.ts`
  `erlaubt()`.
- Passkey-Hinweis: Passkey ist der bevorzugte Weg (Benutzerverifikation ist Pflicht, es folgt
  kein TOTP). Kann der Browser keine Passkeys, bleibt nur TOTP.

**Tests**
- `backend/tests/test_zweiter_faktor_hinweis.py`: Regel ohne DB (TOTP, Passkey, beides,
  keins, Demo, zurückgestellt, abgelaufen). Danach durch die App: `/me`-Feld, `spaeter`
  wirkt, eingerichtetes TOTP oder Passkey beendet den Hinweis.
- `frontend/e2e/zweiter-faktor-hinweis.spec.ts`: Der Dialog erscheint bei
  `hinweis_faellig`, nicht bei Demo und nicht im Fahrer-Link. „Später“ schickt den Aufruf.
  TOTP-Einrichtung im Dialog schließt ihn. Die bestehenden Konto- und Admin-MFA-Tests bleiben
  grün nach dem Herauslösen.
- Anwenderdoku: `wiki/Sicherheit-und-Datenschutz.md`, neuer Absatz „Hinweis auf den zweiten
  Faktor“. Ein Abschnitt in `CLAUDE.md` unter „Passkeys“.

## Dem Bauenden überlassen

Wortlaut der Texte, Gestaltung des Dialogs im bestehenden Stil der Modale, genaue Aufteilung
von `PasskeyVerwaltung` (Liste vs. Anlegen), falls der Dialog nur das Anlegen braucht.
