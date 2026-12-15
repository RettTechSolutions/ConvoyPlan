import { test, expect, type Page, type Route } from '@playwright/test';
import { mockApi, GRUNDLAGE, BENUTZER, ORGS } from './kontextmenue-attrappe';
import { arten, artenAusliefern, GRUND_SKRIPTE } from './offsite-arten-attrappe';

/**
 * Die Zusagen des Assistenten „Ziel hinzufügen“ (Admin → System → Sicherung):
 * - je Art geht ein Körper mit genau den Feldern dieser Art an `POST …/offsite/ziele`, mit der
 *   Bestätigung im Header und dem crypt-Passwort aus `/geheimnis`;
 * - „anbieter“ gibt es nur bei S3;
 * - das neue Passwort gilt erst, wenn die letzten vier Zeichen stimmen; „Vorhandene Kopie weiter
 *   nutzen“ fragt kein Geheimnis ab;
 * - eine gescheiterte Probe bleibt im Assistenten, SFTP zeigt den Host-Key;
 * - nach dem Absenden steht kein Zugangswert mehr im DOM, nie in Storage oder Adresse;
 * - ohne Mailversand ist das Anlegen gesperrt, auch bei leerer Zielliste;
 * - die Arten kommen aus dem Register (`…/offsite/arten`): Gruppen in fester Reihenfolge, beliebte
 *   zuerst, Suche, ausgegraut mit Grund; hinaus geht immer `vorlage` und kein Feld außerhalb der Vorlage;
 * - ein abgelaufenes Token bleibt im Schritt „Daten“, die Meldung steht am Token-Feld.
 */

const SZ = '/api/admin/sicherung';
const CRYPT_PW = 'Kryp-Passwort-abcdefgh-W7xQ';
const CRYPT_SALT = 'Kryp-Salz-ijklmnopqr-Z9pL';

function stand(ziele: unknown[], extra: Record<string, unknown> = {}) {
	return {
		zustand: 'ok', grund: null, laeuft: false,
		letzter_lauf: { ergebnis: 'ok', meldung: null, ausloeser: 'timer', beginn: '2026-12-07T02:15:00Z', ende: '2026-12-07T02:30:00Z' },
		sicherungen: [], ziel: '/opt/convoyplan/backups', aufbewahrung_tage: 14, letzte_erfolgreiche: '2026-12-07T02:30:00Z',
		offsite: { zustand: ziele.length ? 'ok' : 'nicht_eingerichtet', grund: null, laeuft: false, modus: null,
			aufbewahrung_tage: null, anbieter: null, letzte_erfolgreiche: null, letzter_lauf: null, ziele },
		einbinden: null, zeitplan: { art: 'updater', uhrzeit: '03:15', aufbewahrung_tage: 14, tz: 'Europe/Berlin' },
		mailversand: true, onedrive_verfuegbar: false,
		...extra,
	};
}

type Anlegen = { koerper: Record<string, unknown>; bestaetigung: string | undefined };

async function start(page: Page, opts: { stand?: unknown; standNachAnlegen?: unknown; auftrag?: unknown; anlegenStatus?: number; anlegenJson?: unknown; arten?: unknown } = {}) {
	let angenommen = false;
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		[`GET ${SZ}`]: () => (angenommen && opts.standNachAnlegen ? opts.standNachAnlegen : (opts.stand ?? stand([]))),
		[`POST ${SZ}/offsite/geheimnis`]: { crypt_passwort: CRYPT_PW, crypt_salt: CRYPT_SALT },
		[`POST ${SZ}/bestaetigen`]: { bestaetigung: 'tok-300', gueltig_bis: '2026-12-09T12:00:00Z' },
		[`GET ${SZ}/auftraege/a-1`]: opts.auftrag ?? { status: 'fertig', ok: true, aktiv_ab: '2026-12-10T12:00:00Z' },
	} as never);
	await artenAusliefern(page, opts.arten ?? arten());
	const angelegt: Anlegen[] = [];
	await page.route(`**${SZ}/offsite/ziele`, (r: Route) => {
		if (r.request().method() !== 'POST') return r.fallback();
		angelegt.push({
			koerper: r.request().postDataJSON(),
			bestaetigung: r.request().headers()['x-sicherung-bestaetigung'],
		});
		if ((opts.anlegenStatus ?? 202) === 202) angenommen = true;
		return r.fulfill({
			status: opts.anlegenStatus ?? 202,
			json: opts.anlegenJson ?? { auftrag: 'a-1', ziel_id: 'z-neu', aktiv_ab: '2026-12-10T12:00:00Z' },
		});
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await page.locator('.tab', { hasText: /^System(?!übersicht)/ }).click();
	const karte = page.locator('.section', { has: page.locator('strong', { hasText: /^Sicherung$/ }) });
	await expect(karte).toBeVisible();
	return { aufrufe, angelegt, karte, a: karte.getByTestId('ziel-assistent') };
}

const weiter = (a: ReturnType<Page['locator']>) => a.getByTestId('assistent-weiter');

async function artWaehlen(karte: ReturnType<Page['locator']>, art: string) {
	await karte.getByRole('button', { name: 'Ziel hinzufügen' }).click();
	const a = karte.getByTestId('ziel-assistent');
	await expect(a).toBeVisible();
	await a.getByTestId(`art-${art}`).click();
	await weiter(a).click();
	return a;
}

async function felder(a: ReturnType<Page['locator']>, werte: Record<string, string>) {
	for (const [k, v] of Object.entries(werte)) await a.getByTestId(`feld-${k}`).fill(v);
}

/** Daten → neuer Schlüssel (mit richtiger Bestätigung) → erneut anmelden → Probe. */
async function bisZurAnmeldung(a: ReturnType<Page['locator']>) {
	await weiter(a).click(); // Daten → Schlüssel
	await a.getByTestId('schluessel-neu').click();
	await expect(a.getByTestId('schluessel-passwort')).toHaveText(CRYPT_PW);
	await a.getByTestId('schluessel-bestaetigung').fill(CRYPT_PW.slice(-4));
	await weiter(a).click();
	await a.getByTestId('erneut-passwort').fill('super-geheim-1');
	await a.getByRole('button', { name: 'Bestätigen' }).click();
}

test('legt s3 an: Körper mit genau den Feldern der Art', async ({ page }) => {
	const { angelegt, karte } = await start(page);
	const a = await artWaehlen(karte, 's3');
	await felder(a, {
		name: 'Bucket Frankfurt', aufbewahrung: '45', endpoint: 'https://s3.example.org', bucket: 'convoyplan-kopie',
		region: 'eu-central-1', access_key: 'AKIAEXAMPLE', secret_key: 'secret-wert-123',
	});
	await a.getByTestId('feld-loeschen').selectOption('anbieter');
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('wartend')).toBeVisible();
	expect(angelegt).toHaveLength(1);
	expect(angelegt[0].bestaetigung).toBe('tok-300');
	expect(angelegt[0].koerper).toEqual({
		name: 'Bucket Frankfurt', art: 's3', vorlage: 's3', loeschen: 'anbieter', aufbewahrung_tage: 45,
		crypt_passwort: CRYPT_PW, crypt_salt: CRYPT_SALT,
		s3: { endpoint: 'https://s3.example.org', bucket: 'convoyplan-kopie', region: 'eu-central-1',
			access_key: 'AKIAEXAMPLE', secret_key: 'secret-wert-123' },
	});
	await expect(a.getByTestId('wartend')).toContainText('wirksam ab');
	await expect(a.getByTestId('wartend')).toContainText('Superadmins');
});

test('legt webdav an: Körper mit genau den Feldern der Art, Löschen fest server', async ({ page }) => {
	const { angelegt, karte } = await start(page);
	const a = await artWaehlen(karte, 'webdav');
	await expect(a.getByTestId('feld-loeschen')).toHaveCount(0);
	await felder(a, {
		name: 'Nextcloud', aufbewahrung: '30', url: 'https://cloud.example.org/remote.php/dav/files/x',
		benutzer: 'konvoi', passwort: 'web-pw-123',
	});
	await a.getByTestId('feld-vendor').selectOption('nextcloud');
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('wartend')).toBeVisible();
	expect(angelegt[0].koerper).toEqual({
		name: 'Nextcloud', art: 'webdav', vorlage: 'webdav', loeschen: 'server', aufbewahrung_tage: 30,
		crypt_passwort: CRYPT_PW, crypt_salt: CRYPT_SALT,
		webdav: { url: 'https://cloud.example.org/remote.php/dav/files/x', vendor: 'nextcloud',
			benutzer: 'konvoi', passwort: 'web-pw-123' },
	});
});

test('legt sftp an: Körper mit genau den Feldern der Art', async ({ page }) => {
	const { angelegt, karte } = await start(page);
	const a = await artWaehlen(karte, 'sftp');
	await felder(a, {
		name: 'Büro-NAS', aufbewahrung: '30', host: 'nas.example.org', port: '2222', benutzer: 'sicherung',
		passwort: 'sftp-pw-123', pfad: 'kopien',
	});
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('wartend')).toBeVisible();
	expect(angelegt[0].koerper).toEqual({
		name: 'Büro-NAS', art: 'sftp', vorlage: 'sftp', loeschen: 'server', aufbewahrung_tage: 30,
		crypt_passwort: CRYPT_PW, crypt_salt: CRYPT_SALT,
		sftp: { host: 'nas.example.org', port: 2222, benutzer: 'sicherung', passwort: 'sftp-pw-123', pfad: 'kopien' },
	});
});

test('sftp verlangt genau eines: Passwort oder Schlüssel', async ({ page }) => {
	const { karte } = await start(page);
	const a = await artWaehlen(karte, 'sftp');
	await felder(a, { name: 'NAS', aufbewahrung: '30', host: 'nas.example.org', benutzer: 'sicherung' });
	await expect(weiter(a)).toBeDisabled();
	await felder(a, { passwort: 'pw-123456' });
	await expect(weiter(a)).toBeEnabled();
	await felder(a, { schluessel: '-----BEGIN OPENSSH PRIVATE KEY-----\nAAAA\n-----END OPENSSH PRIVATE KEY-----' });
	await expect(weiter(a)).toBeDisabled();
});

test('anbieter nur bei S3 wählbar', async ({ page }) => {
	const { karte } = await start(page);
	let a = await artWaehlen(karte, 's3');
	await expect(a.getByTestId('feld-loeschen').locator('option[value="anbieter"]')).toHaveCount(1);
	await a.getByTestId('assistent-abbrechen').click();
	await expect(karte.getByTestId('ziel-assistent')).toHaveCount(0);
	a = await artWaehlen(karte, 'webdav');
	await expect(a.getByTestId('feld-loeschen')).toHaveCount(0);
	await expect(a.getByTestId('loeschen-fest')).toContainText('Server');
});

test('falsche vier Zeichen sperren Weiter', async ({ page }) => {
	const { karte } = await start(page);
	const a = await artWaehlen(karte, 'webdav');
	await felder(a, { name: 'X', aufbewahrung: '30', url: 'https://c.example.org/dav', benutzer: 'u', passwort: 'p' });
	await weiter(a).click();
	await a.getByTestId('schluessel-neu').click();
	await expect(a.getByTestId('schluessel-salt')).toHaveText(CRYPT_SALT);
	await expect(weiter(a)).toBeDisabled();
	await a.getByTestId('schluessel-bestaetigung').fill('xxxx');
	await expect(weiter(a)).toBeDisabled();
	await a.getByTestId('schluessel-bestaetigung').fill(CRYPT_PW.slice(-4));
	await expect(weiter(a)).toBeEnabled();
});

test('Vorhandene Kopie weiter nutzen schickt eingegebene Werte und fragt kein Geheimnis ab', async ({ page }) => {
	const { aufrufe, angelegt, karte } = await start(page);
	const a = await artWaehlen(karte, 'webdav');
	await felder(a, { name: 'X', aufbewahrung: '30', url: 'https://c.example.org/dav', benutzer: 'u', passwort: 'p' });
	await weiter(a).click();
	await a.getByTestId('schluessel-vorhanden').click();
	await expect(weiter(a)).toBeDisabled();
	await a.getByTestId('schluessel-eingabe-passwort').fill('alt-passwort-1234567890');
	await a.getByTestId('schluessel-eingabe-salt').fill('alt-salz-1234567890abcd');
	await weiter(a).click();
	await a.getByTestId('erneut-passwort').fill('super-geheim-1');
	await a.getByRole('button', { name: 'Bestätigen' }).click();
	await expect(a.getByTestId('wartend')).toBeVisible();
	expect(aufrufe.some((x) => x.pfad.endsWith('/offsite/geheimnis'))).toBe(false);
	expect(angelegt[0].koerper).toMatchObject({ crypt_passwort: 'alt-passwort-1234567890', crypt_salt: 'alt-salz-1234567890abcd' });
});

test('SFTP zeigt den Host-Key aus dem Ergebnis', async ({ page }) => {
	const { karte } = await start(page, {
		auftrag: { status: 'fertig', ok: true, aktiv_ab: '2026-12-10T12:00:00Z', hostkey: 'SHA256:abcDEF123' },
	});
	const a = await artWaehlen(karte, 'sftp');
	await felder(a, { name: 'NAS', aufbewahrung: '30', host: 'nas.example.org', benutzer: 's', passwort: 'pw-123456' });
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('wartend-hostkey')).toHaveText('SHA256:abcDEF123');
});

test('Probe gescheitert zeigt die Meldung und bleibt im Assistenten', async ({ page }) => {
	const { karte } = await start(page, {
		auftrag: { status: 'fertig', ok: false, code: 'probe', meldung: 'Anmeldung am Ziel abgelehnt.' },
	});
	const a = await artWaehlen(karte, 's3');
	await felder(a, { name: 'B', aufbewahrung: '30', bucket: 'convoyplan-kopie', access_key: 'AK', secret_key: 'geheim-wert-9' });
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('probe-fehler')).toContainText('Anmeldung am Ziel abgelehnt.');
	await expect(a.getByTestId('wartend')).toHaveCount(0);
	await expect(a).toBeVisible();
	// zurück bei den Daten; das Geheimnis ist weg und muss neu eingegeben werden
	await expect(a.getByTestId('feld-bucket')).toHaveValue('convoyplan-kopie');
	await expect(a.getByTestId('feld-secret_key')).toHaveValue('');
});

test('abgelaufene Bestätigung (403) zeigt die erneute Anmeldung wieder', async ({ page }) => {
	const { karte } = await start(page, {
		anlegenStatus: 403, anlegenJson: { detail: { grund: 'bestaetigung_noetig', meldung: 'Bitte erneut anmelden.' } },
	});
	const a = await artWaehlen(karte, 'webdav');
	await felder(a, { name: 'X', aufbewahrung: '30', url: 'https://c.example.org/dav', benutzer: 'u', passwort: 'p' });
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('erneut-anmelden')).toBeVisible();
	await expect(a.getByTestId('probe-fehler')).toContainText('erneut anmelden');
});

test('409 kein_mailversand zeigt den Mailhinweis', async ({ page }) => {
	const { karte } = await start(page, {
		anlegenStatus: 409, anlegenJson: { detail: { grund: 'kein_mailversand', meldung: 'Kein Mailversand.' } },
	});
	const a = await artWaehlen(karte, 'webdav');
	await felder(a, { name: 'X', aufbewahrung: '30', url: 'https://c.example.org/dav', benutzer: 'u', passwort: 'p' });
	await bisZurAnmeldung(a);
	await expect(karte.getByTestId('offsite-kein-mailversand')).toBeVisible();
});

test('422 nennt die Feldfehler des Backends', async ({ page }) => {
	const { karte } = await start(page, {
		anlegenStatus: 422,
		anlegenJson: { detail: { grund: 'eingabe', meldung: 'Eingabe ungültig.', fehler: [{ feld: 'webdav.url', meldung: 'Nur https.' }] } },
	});
	const a = await artWaehlen(karte, 'webdav');
	await felder(a, { name: 'X', aufbewahrung: '30', url: 'https://c.example.org/dav', benutzer: 'u', passwort: 'p' });
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('probe-fehler')).toContainText('webdav.url: Nur https.');
});

test('nach Absenden stehen Passwort und Secret nicht mehr im DOM, nie in Storage oder Adresse', async ({ page }) => {
	const konsole: string[] = [];
	page.on('console', (m) => konsole.push(m.text()));
	const { karte } = await start(page);
	const a = await artWaehlen(karte, 's3');
	await felder(a, { name: 'B', aufbewahrung: '30', bucket: 'convoyplan-kopie', access_key: 'AKIAGEHEIM', secret_key: 'secret-geheim-77' });
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('wartend')).toBeVisible();
	const geheim = ['secret-geheim-77', 'AKIAGEHEIM', CRYPT_PW, CRYPT_SALT, 'tok-300', 'super-geheim-1'];
	const dom = await page.evaluate(() => {
		const werte = Array.from(document.querySelectorAll('input,textarea')).map((e) => (e as HTMLInputElement).value);
		return document.documentElement.outerHTML + '\n' + werte.join('\n');
	});
	const speicher = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]) + location.href);
	for (const g of geheim) {
		expect(dom, `DOM enthält ${g}`).not.toContain(g);
		expect(speicher, `Storage/URL enthält ${g}`).not.toContain(g);
		expect(konsole.join('\n'), `Konsole enthält ${g}`).not.toContain(g);
	}
});

test('ohne Mailversand ist das Anlegen gesperrt, auch bei leerer Zielliste', async ({ page }) => {
	const { karte } = await start(page, { stand: stand([], { mailversand: false }) });
	await expect(karte.getByTestId('offsite-kein-mailversand')).toBeVisible();
	await expect(karte.getByRole('button', { name: 'Ziel hinzufügen' })).toBeDisabled();
});

test('der Einstieg besteht auch, wenn noch kein Ziel eingerichtet ist', async ({ page }) => {
	const { karte } = await start(page);
	await expect(karte.getByRole('button', { name: 'Ziel hinzufügen' })).toBeEnabled();
	await karte.getByRole('button', { name: 'Ziel hinzufügen' }).click();
	await expect(karte.getByTestId('ziel-assistent')).toBeVisible();
	await expect(karte.getByTestId('art-onedrive')).toHaveCount(0);
});

test('der Assistent überlebt den ersten Stand mit Ziel: „wartend“ und Host-Key bleiben', async ({ page }) => {
	const neuesZiel = {
		id: 'z-neu', name: 'NAS', art: 'sftp', modus: 'server', aufbewahrung_tage: 30, pausiert: false,
		aktiv_ab: '2026-12-10T12:00:00Z', aenderung_ab: null, hostkey: 'SHA256:abcDEF123', angelegt_von: 'super@example.org',
		zustand: 'wartend', grund: null, letzter_lauf: null, letzte_erfolgreiche: null, anbieter: 'sftp',
	};
	const { karte } = await start(page, {
		standNachAnlegen: stand([neuesZiel]),
		auftrag: { status: 'fertig', ok: true, aktiv_ab: '2026-12-10T12:00:00Z', hostkey: 'SHA256:abcDEF123' },
	});
	const a = await artWaehlen(karte, 'sftp');
	await felder(a, { name: 'NAS', aufbewahrung: '30', host: 'nas.example.org', benutzer: 's', passwort: 'pw-123456' });
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('wartend')).toBeVisible();
	// der Stand mit dem Ziel ist geladen (die Liste zeigt es) und der Assistent steht noch
	await expect(karte.getByTestId('offsite-ziel')).toHaveCount(1);
	await expect(a.getByTestId('wartend')).toBeVisible();
	await expect(a.getByTestId('wartend-hostkey')).toHaveText('SHA256:abcDEF123');
});

test('eine 422 behält die Eingaben im Formular', async ({ page }) => {
	const { karte } = await start(page, {
		anlegenStatus: 422, anlegenJson: { detail: { grund: 'eingabe', meldung: 'Eingabe ungültig.' } },
	});
	const a = await artWaehlen(karte, 'webdav');
	await felder(a, { name: 'X', aufbewahrung: '30', url: 'https://c.example.org/dav', benutzer: 'u', passwort: 'web-pw-9' });
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('probe-fehler')).toBeVisible();
	await expect(a.getByTestId('feld-passwort')).toHaveValue('web-pw-9');
	await expect(a.getByTestId('feld-url')).toHaveValue('https://c.example.org/dav');
});

test('beim Schließen stehen eingegebene Zugangswerte nicht mehr im DOM', async ({ page }) => {
	const { karte } = await start(page);
	const a = await artWaehlen(karte, 'webdav');
	await felder(a, { name: 'X', aufbewahrung: '30', url: 'https://c.example.org/dav', benutzer: 'u', passwort: 'web-pw-geheim' });
	await a.getByTestId('assistent-abbrechen').click();
	await expect(karte.getByTestId('ziel-assistent')).toHaveCount(0);
	const dom = await page.evaluate(() => document.documentElement.outerHTML +
		Array.from(document.querySelectorAll('input,textarea')).map((e) => (e as HTMLInputElement).value).join('\n'));
	expect(dom).not.toContain('web-pw-geheim');
});

test('ein anderes 403 ist ein Fehler, keine erneute Anmeldung', async ({ page }) => {
	const { karte } = await start(page, {
		anlegenStatus: 403, anlegenJson: { detail: { grund: 'verboten', meldung: 'Keine Berechtigung.' } },
	});
	const a = await artWaehlen(karte, 'webdav');
	await felder(a, { name: 'X', aufbewahrung: '30', url: 'https://c.example.org/dav', benutzer: 'u', passwort: 'p' });
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('probe-fehler')).toContainText('Keine Berechtigung.');
	await expect(a.getByTestId('erneut-anmelden')).toHaveCount(0);
});

test('abgelaufene Bestätigung fragt höchstens einmal je Absenden erneut', async ({ page }) => {
	const { angelegt, karte } = await start(page, {
		anlegenStatus: 403, anlegenJson: { detail: { grund: 'bestaetigung_noetig', meldung: 'Bitte erneut anmelden.' } },
	});
	const a = await artWaehlen(karte, 'webdav');
	await felder(a, { name: 'X', aufbewahrung: '30', url: 'https://c.example.org/dav', benutzer: 'u', passwort: 'p' });
	await bisZurAnmeldung(a);
	// Erst die Maske nach dem 403, nicht die erste: Die steht noch da, solange `/bestaetigen` läuft.
	// Wer dort schon tippt, tippt in eine Maske, die gleich verschwindet, und die neue bleibt leer
	// (ihr „Bestätigen“ gesperrt, bis der Test ins Zeitlimit läuft). Den Hinweis trägt nur die zweite.
	await expect(a.getByTestId('probe-fehler')).toContainText('erneut anmelden');
	expect(angelegt).toHaveLength(1);
	await expect(a.getByTestId('erneut-anmelden')).toBeVisible();
	await a.getByTestId('erneut-passwort').fill('super-geheim-1');
	await a.getByRole('button', { name: 'Bestätigen' }).click();
	await expect(a.getByTestId('feld-url')).toBeVisible();
	await expect(a.getByTestId('erneut-anmelden')).toHaveCount(0);
	expect(angelegt).toHaveLength(2);
});

test('5xx nach dem Absenden: Endzustand „unklar“, nur Schließen, Geheimnisse geleert', async ({ page }) => {
	const { angelegt, karte } = await start(page, {
		anlegenStatus: 502, anlegenJson: { detail: 'Bad Gateway' },
	});
	const a = await artWaehlen(karte, 'webdav');
	await felder(a, { name: 'X', aufbewahrung: '30', url: 'https://c.example.org/dav', benutzer: 'u', passwort: 'web-pw-geheim' });
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('unklar')).toContainText('unklar');
	await expect(a.getByTestId('unklar')).toContainText('Liste prüfen');
	await expect(a.getByRole('button')).toHaveCount(1);
	await expect(a.getByRole('button', { name: 'Schließen' })).toBeVisible();
	expect(angelegt).toHaveLength(1);
	const dom = await page.evaluate(() => document.documentElement.outerHTML +
		Array.from(document.querySelectorAll('input,textarea')).map((e) => (e as HTMLInputElement).value).join('\n'));
	for (const g of ['web-pw-geheim', CRYPT_PW, CRYPT_SALT]) expect(dom).not.toContain(g);
	await a.getByRole('button', { name: 'Schließen' }).click();
	await expect(karte.getByTestId('ziel-assistent')).toHaveCount(0);
});

// ── Register ───────────────────────────────────────────────────────────

const RCLONE_AUSGABE = `Paste the following into your remote machine --->
{"access_token":"sl.Abc-geheim","token_type":"bearer","refresh_token":"Rfr-geheim","expiry":"2026-12-10T12:00:00Z"}
<---End paste`;

async function assistentOeffnen(karte: ReturnType<Page['locator']>) {
	await karte.getByRole('button', { name: 'Ziel hinzufügen' }).click();
	const a = karte.getByTestId('ziel-assistent');
	await expect(a.getByTestId('art-s3')).toBeVisible();
	return a;
}

const testids = (l: ReturnType<Page['locator']>) => l.evaluateAll((es) => es.map((e) => e.getAttribute('data-testid')));

test('Kacheln aus dem Register: Gruppen in fester Reihenfolge, beliebte zuerst', async ({ page }) => {
	const { karte } = await start(page);
	const a = await assistentOeffnen(karte);
	expect(await testids(a.locator('[data-testid^="gruppe-"]'))).toEqual(
		['gruppe-objekt', 'gruppe-laufwerk', 'gruppe-eigen', 'gruppe-protokoll']);
	await expect(a.getByTestId('gruppe-objekt').locator('h4')).toHaveText('Objektspeicher (S3 & Co.)');
	await expect(a.getByTestId('gruppe-laufwerk').locator('h4')).toHaveText('Cloud-Laufwerke');
	await expect(a.getByTestId('gruppe-eigen').locator('h4')).toHaveText('Eigener Server & NAS');
	await expect(a.getByTestId('gruppe-protokoll').locator('h4')).toHaveText('Server-Protokolle');
	// ohne OneDrive-Client-ID fehlt die Gerätecode-Kachel; die per Token steht da
	expect(await testids(a.getByTestId('gruppe-laufwerk').locator('[data-testid^="art-"]'))).toEqual(
		['art-gdrive', 'art-dropbox', 'art-onedrive_token', 'art-box', 'art-pcloud', 'art-mega']);
	expect(await testids(a.getByTestId('gruppe-protokoll').locator('[data-testid^="art-"]'))).toEqual(
		['art-hetzner_storagebox', 'art-sftp', 'art-webdav', 'art-ftp']);
	await expect(a.getByTestId('art-hetzner_os')).toContainText('Objektspeicher von Hetzner');
});

test('Suche nach Name und Beschreibung, ohne Groß/Klein', async ({ page }) => {
	const { karte } = await start(page);
	const a = await assistentOeffnen(karte);
	await a.getByTestId('art-suche').fill('WaSaBi');
	expect(await testids(a.locator('button[data-testid^="art-"]'))).toEqual(['art-wasabi']);
	expect(await testids(a.locator('[data-testid^="gruppe-"]'))).toEqual(['gruppe-objekt']);
	await a.getByTestId('art-suche').fill('synology');
	expect(await testids(a.locator('button[data-testid^="art-"]'))).toEqual(['art-smb']);
	await a.getByTestId('art-suche').fill('gibt es nicht');
	await expect(a.getByTestId('art-keine')).toBeVisible();
});

test('nicht angeboten: ausgegraut, mit Grund, nicht wählbar', async ({ page }) => {
	const { karte } = await start(page, { arten: arten({ nichtAngeboten: ['dropbox', 'smb'] }) });
	const a = await assistentOeffnen(karte);
	await expect(a.getByTestId('art-dropbox')).toBeDisabled();
	await expect(a.getByTestId('art-dropbox')).toContainText(GRUND_SKRIPTE);
	await expect(a.getByTestId('art-smb')).toBeDisabled();
	await a.getByTestId('art-dropbox').click({ force: true });
	await expect(weiter(a)).toBeDisabled();
	await expect(a.getByTestId('art-gdrive')).toBeEnabled();
	await expect(a.getByTestId('art-gdrive').getByTestId('art-grund')).toHaveCount(0);
});

test('Wasabi: Endpunkt vorbelegt, Körper mit art s3 und vorlage wasabi', async ({ page }) => {
	const { angelegt, karte } = await start(page);
	const a = await artWaehlen(karte, 'wasabi');
	await expect(a.getByTestId('feld-endpoint')).toHaveValue('s3.eu-central-1.wasabisys.com');
	await felder(a, { name: 'Wasabi', aufbewahrung: '30', bucket: 'convoyplan-kopie', access_key: 'WAKEY', secret_key: 'wa-geheim-1' });
	await expect(a.getByTestId('feld-loeschen')).toBeVisible();
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('wartend')).toBeVisible();
	expect(angelegt[0].koerper).toEqual({
		name: 'Wasabi', art: 's3', vorlage: 'wasabi', loeschen: 'server', aufbewahrung_tage: 30,
		crypt_passwort: CRYPT_PW, crypt_salt: CRYPT_SALT,
		s3: { endpoint: 's3.eu-central-1.wasabisys.com', bucket: 'convoyplan-kopie', region: 'eu-central-1',
			access_key: 'WAKEY', secret_key: 'wa-geheim-1' },
	});
});

test('Dropbox per Token: Befehl zum Kopieren, Körper genau mit felder.token und Ordner', async ({ page }) => {
	const { angelegt, karte } = await start(page);
	const a = await artWaehlen(karte, 'dropbox');
	await expect(a.getByTestId('token-befehl')).toHaveText('rclone authorize "dropbox"');
	await expect(a.getByTestId('token-block').getByRole('link', { name: 'rclone' })).toHaveAttribute('href', 'https://rclone.org/downloads/');
	await expect(a.getByTestId('feld-basis')).toHaveValue('convoyplan');
	await expect(a.getByTestId('feld-loeschen')).toHaveCount(0);
	await felder(a, { name: 'Dropbox', aufbewahrung: '30' });
	await expect(weiter(a)).toBeDisabled();
	await felder(a, { token: RCLONE_AUSGABE });
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('wartend')).toBeVisible();
	expect(angelegt[0].koerper).toEqual({
		name: 'Dropbox', art: 'rclone_typ', vorlage: 'dropbox', loeschen: 'server', aufbewahrung_tage: 30,
		crypt_passwort: CRYPT_PW, crypt_salt: CRYPT_SALT,
		rclone_typ: { felder: { token: RCLONE_AUSGABE }, basis: 'convoyplan' },
	});
	// nach dem Absenden steht das Token nicht mehr im DOM
	const dom = await page.evaluate(() => document.documentElement.outerHTML +
		Array.from(document.querySelectorAll('input,textarea')).map((e) => (e as HTMLInputElement).value).join('\n'));
	expect(dom).not.toContain('Rfr-geheim');
});

test('Google Drive: Hinweis auf die Drosselung, eigene App ergänzt den Befehl', async ({ page }) => {
	const { angelegt, karte } = await start(page);
	const a = await artWaehlen(karte, 'gdrive');
	await expect(a.getByTestId('vorlage-hilfe')).toContainText('gedrosselt');
	await expect(a.getByTestId('token-befehl')).toHaveText('rclone authorize "drive"');
	await felder(a, { client_id: '1234-abc.apps.googleusercontent.com', client_secret: 'GOCSPX-abc_1' });
	await expect(a.getByTestId('token-befehl')).toHaveText('rclone authorize "drive" 1234-abc.apps.googleusercontent.com GOCSPX-abc_1');
	await felder(a, { name: 'Drive', aufbewahrung: '30', token: RCLONE_AUSGABE });
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('wartend')).toBeVisible();
	expect(angelegt[0].koerper.rclone_typ).toEqual({
		felder: { token: RCLONE_AUSGABE, client_id: '1234-abc.apps.googleusercontent.com', client_secret: 'GOCSPX-abc_1' },
		basis: 'convoyplan',
	});
});

test('eigene OAuth-App nur ganz: eine Hälfte sperrt Weiter, Meldung am leeren Feld, Befehl ohne App', async ({ page }) => {
	const { angelegt, karte } = await start(page);
	const a = await artWaehlen(karte, 'gdrive');
	await felder(a, { name: 'Drive', aufbewahrung: '30', token: RCLONE_AUSGABE });
	await expect(weiter(a)).toBeEnabled();
	await felder(a, { client_id: '1234-abc.apps.googleusercontent.com' });
	// Mit nur einer Hälfte käme das Token aus der gemeinsamen App: kein halber Befehl, kein Weiter.
	await expect(a.getByTestId('token-befehl')).toHaveText('rclone authorize "drive"');
	await expect(weiter(a)).toBeDisabled();
	await expect(a.getByTestId('feld-client_id')).toHaveAttribute('aria-invalid', 'true');
	await expect(a.getByTestId('feld-client_secret')).toHaveAttribute('aria-invalid', 'true');
	await expect(a.getByTestId('paar-fehler-client_secret')).toContainText('nur zusammen');
	await expect(a.getByTestId('paar-fehler-client_id')).toHaveCount(0);
	// Andersherum ebenso.
	await felder(a, { client_id: '', client_secret: 'GOCSPX-abc_1' });
	await expect(weiter(a)).toBeDisabled();
	await expect(a.getByTestId('paar-fehler-client_id')).toContainText('nur zusammen');
	// Beide leer: wieder frei, ohne Meldung.
	await felder(a, { client_secret: '' });
	await expect(weiter(a)).toBeEnabled();
	await expect(a.getByTestId('feld-client_id')).not.toHaveAttribute('aria-invalid', 'true');
	await expect(a.locator('[data-testid^="paar-fehler-"]')).toHaveCount(0);
	expect(angelegt).toHaveLength(0);
});

test('kein Feld außerhalb der Vorlage, auch nach einem Wechsel der Kachel', async ({ page }) => {
	const { angelegt, karte } = await start(page);
	const a = await artWaehlen(karte, 'wasabi');
	await felder(a, { name: 'X', aufbewahrung: '30', bucket: 'convoyplan-kopie', access_key: 'WAKEY', secret_key: 'wa-geheim-1' });
	await a.getByTestId('assistent-zurueck').click();
	await a.getByTestId('art-smb').click();
	await weiter(a).click();
	await expect(a.getByTestId('feld-bucket')).toHaveCount(0);
	await expect(a.getByTestId('feld-port')).toHaveValue('445');
	await felder(a, { name: 'NAS', host: 'nas.example.org', user: 'sicherung', pass: 'Passwort 1', basis: 'sicherung/cp' });
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('wartend')).toBeVisible();
	const k = angelegt[0].koerper;
	expect(Object.keys(k).sort()).toEqual(
		['art', 'aufbewahrung_tage', 'crypt_passwort', 'crypt_salt', 'loeschen', 'name', 'rclone_typ', 'vorlage']);
	expect(k).toMatchObject({ art: 'rclone_typ', vorlage: 'smb' });
	expect(k.rclone_typ).toEqual({
		felder: { host: 'nas.example.org', port: '445', user: 'sicherung', pass: 'Passwort 1', domain: 'WORKGROUP' },
		basis: 'sicherung/cp',
	});
});

test('Token abgelaufen: bleibt im Schritt Daten, Meldung am Token-Feld', async ({ page }) => {
	const meldung = 'Das Token ist abgelaufen — bitte den Befehl erneut ausführen und die neue Ausgabe einfügen.';
	const { angelegt, karte } = await start(page, {
		anlegenStatus: 422, anlegenJson: { detail: { grund: 'token_abgelaufen', meldung } },
	});
	const a = await artWaehlen(karte, 'onedrive_token');
	await felder(a, { name: 'OneDrive', aufbewahrung: '30', token: RCLONE_AUSGABE });
	await bisZurAnmeldung(a);
	await expect(a.getByTestId('token-fehler')).toHaveText(meldung);
	await expect(a.getByTestId('probe-fehler')).toHaveCount(0);
	await expect(a.getByTestId('feld-name')).toHaveValue('OneDrive');
	await expect(a.getByTestId('feld-token')).toHaveValue('');
	await expect(weiter(a)).toBeDisabled();
	expect(angelegt).toHaveLength(1);
	await felder(a, { token: RCLONE_AUSGABE });
	await expect(weiter(a)).toBeEnabled();
});
