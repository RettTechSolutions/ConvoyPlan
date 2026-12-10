import { test, expect, type Page, type Route } from '@playwright/test';
import { mockApi, GRUNDLAGE, BENUTZER, ORGS } from './kontextmenue-attrappe';
import { arten, artenAusliefern } from './offsite-arten-attrappe';

/**
 * Die Zusagen des OneDrive-Schritts im Assistenten „Ziel hinzufügen“:
 * - ohne `onedrive_verfuegbar` gibt es keine Gerätecode-Kachel, auch wenn das Register sie nennt —
 *   OneDrive per Token steht unabhängig davon da;
 * - der Code steht groß da, der Link geht in einen neuen Tab, und gefragt wird im Takt von `interval`,
 *   bei `slow_down` (neues `paket`, größeres `interval`) mit dem neuen Paket und dem neuen Abstand;
 * - nach `fertig` steht das Konto da, und `zielAnlegen` trägt als Zugang nur `onedrive: {paket}` —
 *   das Paket steht nie im DOM, in Storage, Adresse oder Konsole;
 * - fehlende Zustimmung nennt den Administrator, „Neu starten“ beginnt von vorn;
 * - mit dem Schließen oder nach `expires_in` fragt nichts mehr nach.
 */

const SZ = '/api/admin/sicherung';
const OD = `${SZ}/offsite/onedrive`;
const CRYPT_PW = 'Kryp-Passwort-abcdefgh-W7xQ';
const CRYPT_SALT = 'Kryp-Salz-ijklmnopqr-Z9pL';
const PAKET_1 = 'PAKET-EINS-geheim-8f3a';
const PAKET_2 = 'PAKET-ZWEI-geheim-77c1';
const PAKET_FERTIG = 'PAKET-FERTIG-geheim-d41e';

const START = { user_code: 'WDJB-MJHT', verification_uri: 'https://microsoft.com/devicelogin', expires_in: 900, interval: 5, paket: PAKET_1 };

function stand(extra: Record<string, unknown> = {}) {
	return {
		zustand: 'ok', grund: null, laeuft: false,
		letzter_lauf: { ergebnis: 'ok', meldung: null, ausloeser: 'timer', beginn: '2026-12-07T02:15:00Z', ende: '2026-12-07T02:30:00Z' },
		sicherungen: [], ziel: '/opt/convoyplan/backups', aufbewahrung_tage: 14, letzte_erfolgreiche: '2026-12-07T02:30:00Z',
		offsite: { zustand: 'nicht_eingerichtet', grund: null, laeuft: false, modus: null,
			aufbewahrung_tage: null, anbieter: null, letzte_erfolgreiche: null, letzter_lauf: null, ziele: [] },
		einbinden: null, zeitplan: { art: 'updater', uhrzeit: '03:15', aufbewahrung_tage: 14, tz: 'Europe/Berlin' },
		mailversand: true, onedrive_verfuegbar: true,
		...extra,
	};
}

type Antwort = { status?: number; json: unknown };
interface Opts {
	stand?: unknown;
	start?: Antwort | Antwort[];
	/** Antworten von `pruefen` der Reihe nach; die letzte gilt weiter. */
	pruefen?: Antwort[];
}

async function start(page: Page, opts: Opts = {}) {
	await page.clock.install({ time: new Date('2026-12-09T10:00:00Z') });
	await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		[`GET ${SZ}`]: opts.stand ?? stand(),
		[`POST ${SZ}/offsite/geheimnis`]: { crypt_passwort: CRYPT_PW, crypt_salt: CRYPT_SALT },
		[`POST ${SZ}/bestaetigen`]: { bestaetigung: 'tok-300', gueltig_bis: '2026-12-09T12:00:00Z' },
		[`GET ${SZ}/auftraege/a-1`]: { status: 'fertig', ok: true, aktiv_ab: '2026-12-10T12:00:00Z' },
	} as never);
	// Das Register nennt die Gerätecode-Kachel immer: ob sie erscheint, sagt `onedrive_verfuegbar`.
	await artenAusliefern(page, arten({ onedrive: true }));
	const starts: number[] = [];
	const pruefungen: { paket: string; um: number }[] = [];
	const angelegt: { koerper: Record<string, unknown>; bestaetigung: string | undefined }[] = [];
	const startAntworten = Array.isArray(opts.start) ? opts.start : [opts.start ?? { json: START }];
	await page.route(`**${OD}/start`, (r: Route) => {
		const a = startAntworten[Math.min(starts.length, startAntworten.length - 1)];
		starts.push(1);
		return r.fulfill({ status: a.status ?? 200, json: a.json });
	});
	const pruefAntworten = opts.pruefen ?? [{ json: { status: 'wartet' } }];
	await page.route(`**${OD}/pruefen`, async (r: Route) => {
		const a = pruefAntworten[Math.min(pruefungen.length, pruefAntworten.length - 1)];
		pruefungen.push({ paket: r.request().postDataJSON().paket, um: Date.now() });
		return r.fulfill({ status: a.status ?? 200, json: a.json });
	});
	await page.route(`**${SZ}/offsite/ziele`, (r: Route) => {
		if (r.request().method() !== 'POST') return r.fallback();
		angelegt.push({ koerper: r.request().postDataJSON(), bestaetigung: r.request().headers()['x-sicherung-bestaetigung'] });
		return r.fulfill({ status: 202, json: { auftrag: 'a-1', ziel_id: 'z-neu', aktiv_ab: '2026-12-10T12:00:00Z' } });
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await page.locator('.tab', { hasText: /^System(?!übersicht)/ }).click();
	const karte = page.locator('.section', { has: page.locator('strong', { hasText: /^Sicherung$/ }) });
	await expect(karte).toBeVisible();
	return { starts, pruefungen, angelegt, karte, a: karte.getByTestId('ziel-assistent') };
}

const weiter = (a: ReturnType<Page['locator']>) => a.getByTestId('assistent-weiter');

async function zuOnedrive(karte: ReturnType<Page['locator']>) {
	await karte.getByRole('button', { name: 'Ziel hinzufügen' }).click();
	const a = karte.getByTestId('ziel-assistent');
	await a.getByTestId('art-onedrive').click();
	await weiter(a).click();
	return a;
}

const sek = (page: Page, s: number) => page.clock.runFor(s * 1000);

for (const [titel, s] of [
	['ohne Client-ID keine OneDrive-Kachel', stand({ onedrive_verfuegbar: false })],
	['ohne das Feld keine OneDrive-Kachel', (() => { const x = stand(); delete (x as Record<string, unknown>).onedrive_verfuegbar; return x; })()],
] as const) {
	test(titel, async ({ page }) => {
		const { karte } = await start(page, { stand: s });
		await karte.getByRole('button', { name: 'Ziel hinzufügen' }).click();
		const a = karte.getByTestId('ziel-assistent');
		await expect(a.getByTestId('art-s3')).toBeVisible();
		await expect(a.getByTestId('art-onedrive')).toHaveCount(0);
		await expect(a.getByTestId('art-onedrive_token')).toBeVisible();
	});
}

test('mit Client-ID gibt es die Kachel', async ({ page }) => {
	const { karte } = await start(page);
	await karte.getByRole('button', { name: 'Ziel hinzufügen' }).click();
	await expect(karte.getByTestId('art-onedrive')).toBeVisible();
});

test('zeigt Code und fragt im Takt nach', async ({ page }) => {
	const { karte, a, pruefungen, starts } = await start(page);
	await zuOnedrive(karte);
	await expect(a.getByTestId('onedrive-code')).toHaveText('WDJB-MJHT');
	const link = a.getByTestId('onedrive-link');
	await expect(link).toHaveAttribute('href', 'https://microsoft.com/devicelogin');
	await expect(link).toHaveAttribute('target', '_blank');
	await expect(link).toHaveAttribute('rel', /noopener/);
	await expect(a.getByTestId('onedrive-ablauf')).toContainText('15 Minuten');
	expect(starts).toHaveLength(1);
	await sek(page, 4);
	expect(pruefungen).toHaveLength(0);
	await sek(page, 1.5);
	await expect.poll(() => pruefungen.length).toBe(1);
	expect(pruefungen[0].paket).toBe(PAKET_1);
	await sek(page, 4);
	expect(pruefungen).toHaveLength(1);
	await sek(page, 1.5);
	await expect.poll(() => pruefungen.length).toBe(2);
	await expect(a.getByTestId('onedrive-status')).toContainText('Warte');
});

test('slow_down verlängert den Abstand und ersetzt das Paket', async ({ page }) => {
	const { karte, a, pruefungen } = await start(page, {
		pruefen: [{ json: { status: 'wartet', interval: 10, paket: PAKET_2 } }, { json: { status: 'wartet' } }],
	});
	await zuOnedrive(karte);
	await expect(a.getByTestId('onedrive-code')).toBeVisible();
	await sek(page, 5.5);
	await expect.poll(() => pruefungen.length).toBe(1);
	await sek(page, 8);
	expect(pruefungen).toHaveLength(1);
	await sek(page, 2.5);
	await expect.poll(() => pruefungen.length).toBe(2);
	expect(pruefungen[1].paket).toBe(PAKET_2);
	// danach bleibt es bei 10 s
	await sek(page, 8);
	expect(pruefungen).toHaveLength(2);
	await sek(page, 2.5);
	await expect.poll(() => pruefungen.length).toBe(3);
	expect(pruefungen[2].paket).toBe(PAKET_2);
});

test('fertig: Konto sichtbar, Anlegen schickt nur das Paket', async ({ page }) => {
	const konsole: string[] = [];
	page.on('console', (m) => konsole.push(m.text()));
	const { karte, a, angelegt, pruefungen } = await start(page, {
		pruefen: [{ json: { status: 'fertig', paket: PAKET_FERTIG, konto: 'einsatz@example.org', drive_type: 'business' } }],
	});
	await zuOnedrive(karte);
	await sek(page, 5.5);
	await expect(a.getByTestId('onedrive-konto')).toContainText('einsatz@example.org');
	await expect(a.getByTestId('onedrive-konto')).toContainText('business');
	await expect(a.getByTestId('onedrive-code')).toHaveCount(0);
	await a.getByTestId('feld-name').fill('Mein OneDrive');
	await a.getByTestId('feld-aufbewahrung').fill('21');
	await expect(a.getByTestId('loeschen-fest')).toBeVisible();
	await weiter(a).click();
	await a.getByTestId('schluessel-neu').click();
	await expect(a.getByTestId('schluessel-passwort')).toHaveText(CRYPT_PW);
	await a.getByTestId('schluessel-bestaetigung').fill(CRYPT_PW.slice(-4));
	await weiter(a).click();
	await a.getByTestId('erneut-passwort').fill('super-geheim-1');
	await a.getByRole('button', { name: 'Bestätigen' }).click();
	await expect(a.getByTestId('wartend')).toBeVisible();
	expect(angelegt).toHaveLength(1);
	expect(angelegt[0].bestaetigung).toBe('tok-300');
	expect(angelegt[0].koerper).toEqual({
		name: 'Mein OneDrive', art: 'onedrive', vorlage: 'onedrive', loeschen: 'server', aufbewahrung_tage: 21,
		crypt_passwort: CRYPT_PW, crypt_salt: CRYPT_SALT,
		onedrive: { paket: PAKET_FERTIG },
	});
	// nach `fertig` fragt nichts mehr nach
	const n = pruefungen.length;
	await sek(page, 30);
	expect(pruefungen).toHaveLength(n);
	// das Paket steht nirgends
	expect(await page.content()).not.toContain(PAKET_FERTIG);
	expect(await page.content()).not.toContain(PAKET_1);
	expect(page.url()).not.toContain('PAKET');
	const speicher = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]));
	expect(speicher).not.toContain('PAKET');
	expect(konsole.join('\n')).not.toContain('PAKET');
});

test('Zustimmung fehlt: Hinweis auf den Administrator, Neu starten beginnt von vorn', async ({ page }) => {
	const { karte, a, starts } = await start(page, {
		start: [{ json: START }, { json: { ...START, user_code: 'ZWEI-CODE' } }],
		pruefen: [{ json: { status: 'zustimmung', meldung: 'Der Mandant verlangt eine Freigabe.' } }],
	});
	await zuOnedrive(karte);
	await sek(page, 5.5);
	const s = a.getByTestId('onedrive-status');
	await expect(s).toContainText('Der Mandant verlangt eine Freigabe.');
	await expect(s).toContainText('Administrator');
	await expect(a.getByTestId('onedrive-code')).toHaveCount(0);
	await expect(weiter(a)).toBeDisabled();
	await a.getByTestId('onedrive-neu').click();
	await expect.poll(() => starts.length).toBe(2);
	await expect(a.getByTestId('onedrive-code')).toHaveText('ZWEI-CODE');
});

test('abgelehnt und Fehler zeigen die Meldung des Backends', async ({ page }) => {
	const { karte, a } = await start(page, {
		pruefen: [{ json: { status: 'abgelehnt', meldung: 'Die Anmeldung wurde abgelehnt.' } }],
	});
	await zuOnedrive(karte);
	await sek(page, 5.5);
	await expect(a.getByTestId('onedrive-status')).toContainText('Die Anmeldung wurde abgelehnt.');
	await expect(a.getByTestId('onedrive-neu')).toBeVisible();
});

test('nach expires_in wird nicht mehr gefragt', async ({ page }) => {
	const { karte, a, pruefungen } = await start(page, {
		start: { json: { ...START, expires_in: 12 } },
	});
	await zuOnedrive(karte);
	await expect(a.getByTestId('onedrive-code')).toBeVisible();
	await sek(page, 20);
	await expect(a.getByTestId('onedrive-status')).toContainText('abgelaufen');
	await expect(a.getByTestId('onedrive-neu')).toBeVisible();
	const n = pruefungen.length;
	expect(n).toBeLessThanOrEqual(3);
	await sek(page, 60);
	expect(pruefungen).toHaveLength(n);
});

test('beim Schließen läuft nichts weiter', async ({ page }) => {
	const { karte, a, pruefungen } = await start(page);
	await zuOnedrive(karte);
	await sek(page, 5.5);
	await expect.poll(() => pruefungen.length).toBe(1);
	await a.getByTestId('assistent-abbrechen').click();
	await expect(a).toHaveCount(0);
	await sek(page, 60);
	expect(pruefungen).toHaveLength(1);
});

test('Start scheitert mit 502: Meldung, Neu starten', async ({ page }) => {
	const { karte, a } = await start(page, {
		start: { status: 502, json: { detail: { grund: 'onedrive', meldung: 'Microsoft ist nicht erreichbar.' } } },
	});
	await zuOnedrive(karte);
	await expect(a.getByTestId('onedrive-status')).toContainText('Microsoft ist nicht erreichbar.');
	await expect(a.getByTestId('onedrive-neu')).toBeVisible();
	await expect(weiter(a)).toBeDisabled();
});

test('ungültiges Paket (422) beim Anlegen: Meldung, Anmeldung bei OneDrive neu', async ({ page }) => {
	const { karte, a } = await start(page, {
		pruefen: [{ json: { status: 'fertig', paket: PAKET_FERTIG, konto: 'x@example.org', drive_type: 'personal' } }],
	});
	await page.route(`**${SZ}/offsite/ziele`, (r: Route) => {
		if (r.request().method() !== 'POST') return r.fallback();
		return r.fulfill({ status: 422, json: { detail: { grund: 'onedrive_paket', meldung: 'Das OneDrive-Paket ist ungültig.' } } });
	});
	await zuOnedrive(karte);
	await sek(page, 5.5);
	await expect(a.getByTestId('onedrive-konto')).toBeVisible();
	await a.getByTestId('feld-name').fill('X');
	await weiter(a).click();
	await a.getByTestId('schluessel-neu').click();
	await a.getByTestId('schluessel-bestaetigung').fill(CRYPT_PW.slice(-4));
	await weiter(a).click();
	await a.getByTestId('erneut-passwort').fill('super-geheim-1');
	await a.getByRole('button', { name: 'Bestätigen' }).click();
	await expect(a.getByTestId('probe-fehler')).toContainText('Das OneDrive-Paket ist ungültig.');
	await expect(a.getByTestId('onedrive-konto')).toHaveCount(0);
});

test('andere 422 beim Anlegen behalten das Paket: erneutes Anlegen ohne neue Microsoft-Anmeldung', async ({ page }) => {
	const { karte, a, starts, angelegt } = await start(page, {
		pruefen: [{ json: { status: 'fertig', paket: PAKET_FERTIG, konto: 'x@example.org', drive_type: 'personal' } }],
	});
	let n = 0;
	await page.route(`**${SZ}/offsite/ziele`, (r: Route) => {
		if (r.request().method() !== 'POST') return r.fallback();
		angelegt.push({ koerper: r.request().postDataJSON(), bestaetigung: undefined });
		if (n++ === 0) return r.fulfill({ status: 422, json: { detail: { grund: 'eingabe', meldung: 'Name ungültig.' } } });
		return r.fulfill({ status: 202, json: { auftrag: 'a-1', ziel_id: 'z-neu', aktiv_ab: '2026-12-10T12:00:00Z' } });
	});
	await zuOnedrive(karte);
	await sek(page, 5.5);
	await expect(a.getByTestId('onedrive-konto')).toBeVisible();
	await a.getByTestId('feld-name').fill('X');
	await weiter(a).click();
	await a.getByTestId('schluessel-neu').click();
	await a.getByTestId('schluessel-bestaetigung').fill(CRYPT_PW.slice(-4));
	await weiter(a).click();
	await a.getByTestId('erneut-passwort').fill('super-geheim-1');
	await a.getByRole('button', { name: 'Bestätigen' }).click();
	await expect(a.getByTestId('probe-fehler')).toContainText('Name ungültig.');
	await expect(a.getByTestId('onedrive-konto')).toBeVisible();
	await weiter(a).click();
	await weiter(a).click();
	await a.getByTestId('erneut-passwort').fill('super-geheim-1');
	await a.getByRole('button', { name: 'Bestätigen' }).click();
	await expect(a.getByTestId('wartend')).toBeVisible();
	expect(starts).toHaveLength(1);
	expect(angelegt).toHaveLength(2);
	expect((angelegt[1].koerper as { onedrive: unknown }).onedrive).toEqual({ paket: PAKET_FERTIG });
});

test('ein 503 beim Abfragen beendet die Anmeldung nicht, danach fertig', async ({ page }) => {
	const { karte, a, pruefungen } = await start(page, {
		pruefen: [
			{ status: 503, json: { detail: 'nicht erreichbar' } },
			{ json: { status: 'fertig', paket: PAKET_FERTIG, konto: 'x@example.org', drive_type: 'personal' } },
		],
	});
	await zuOnedrive(karte);
	await sek(page, 5.5);
	await expect.poll(() => pruefungen.length).toBe(1);
	await expect(a.getByTestId('onedrive-code')).toBeVisible();
	await sek(page, 5.5);
	await expect(a.getByTestId('onedrive-konto')).toContainText('x@example.org');
	expect(pruefungen).toHaveLength(2);
});

test('fertig ohne Paket ist ein Fehler, das Geräte-Paket gilt nicht', async ({ page }) => {
	const { karte, a } = await start(page, { pruefen: [{ json: { status: 'fertig', konto: 'x@example.org' } }] });
	await zuOnedrive(karte);
	await sek(page, 5.5);
	await expect(a.getByTestId('onedrive-status')).toContainText('kein Zugangspaket');
	await expect(a.getByTestId('onedrive-konto')).toHaveCount(0);
});
