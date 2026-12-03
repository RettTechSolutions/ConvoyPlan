import { test, expect, type Page, type Request } from '@playwright/test';
import { mockApi, GRUNDLAGE, BENUTZER, ORGS } from './kontextmenue-attrappe';

/**
 * Aktivieren mit Code im Admin-Portal (src/lib/lizenz/LizenzAktivierung.svelte).
 * Zusagen, die man einem Bildschirmfoto nicht ansieht:
 * - der Code steht nur im Körper des POST, nie in einer Adresse;
 * - die Seite fragt nach, solange die Anfrage offen ist, und lädt danach den
 *   Lizenzstatus neu;
 * - ein unvollständiger Code geht gar nicht erst hinaus;
 * - eine Absage des Servers steht in der Karte;
 * - die Aktivierungsdatei kommt als Download, der Code darin per POST;
 * - eine Lizenzdatei landet im Schlüsselfeld und geht erst per Knopf an `/activate`.
 */

const CODE = 'ABCD-EFGH-JKMN-PQRS';

const LIZENZ_DEMO = {
	valid: false, demo_mode: true, license_id: null, customer: null, email: null,
	issued: null, expires: null, expires_in_days: null, expiry_warning: false,
	max_users: null, instance_id: 'inst-1', key_source: 'db', error: 'No license key',
	contract: null, contract_until: null, contract_ended: false,
	max_orgs: null, orgs_limit: 1, orgs_count: 1, license_version: 0, kunde: null, module: [], revoked: false,
};
const LIZENZ = {
	...LIZENZ_DEMO, valid: true, demo_mode: false, customer: 'FF Musterstadt', error: null,
	expires: '2027-12-31', license_version: 3, kunde: 'K-0042', contract: 'wartung_basis',
};

function aktivierung(extra: Record<string, unknown> = {}) {
	return {
		lizenzserver: 'https://lizenz.convoyplan.de', anfrage: false, zustand: null, code_ende: null,
		angefragt: null, ausgestellt: null, letzte_abfrage: null, letzter_fehler: null, offen: false,
		umgebung: false, betreiber_vorschlag: 'FF Musterstadt',
		...extra,
	};
}

const ANGEFRAGT = aktivierung({
	anfrage: true, zustand: 'angefragt', code_ende: 'PQRS', angefragt: '2026-12-03T10:00:00+00:00', offen: true,
});
const AKTIVIERT = aktivierung({
	anfrage: true, zustand: 'aktiviert', code_ende: 'PQRS', angefragt: '2026-12-03T10:00:00+00:00',
	ausgestellt: '2026-12-03T10:01:00+00:00',
});

async function systemReiter(page: Page, antworten: Record<string, unknown> = {}) {
	const adressen: string[] = [];
	page.on('request', (r) => adressen.push(r.url()));
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/license/status': LIZENZ_DEMO,
		'GET /api/license/meldung': { aktiv: false, lizenzserver: null, hinweise: [], vorschau: {} },
		'GET /api/license/aktivierung': aktivierung(),
		...antworten,
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await page.locator('.tab', { hasText: /^System(?!übersicht)/ }).click();
	const karte = page.getByTestId('lizenz-aktivierung');
	await expect(karte).toBeVisible();
	return { aufrufe, karte, adressen };
}

test('Code einlösen: nur im Körper, nachfragen bis zur Lizenz, dann Status neu', async ({ page }) => {
	let abfragen = 0;
	let status = 0;
	await page.clock.install();
	const { aufrufe, karte, adressen } = await systemReiter(page, {
		'POST /api/license/aktivierung': ANGEFRAGT,
		// Erst beim zweiten Nachfragen ist die Lizenz da.
		'GET /api/license/aktivierung': () => (++abfragen >= 3 ? AKTIVIERT : abfragen === 1 ? aktivierung() : ANGEFRAGT),
		'GET /api/license/status': () => (++status > 1 && abfragen >= 3 ? LIZENZ : LIZENZ_DEMO),
	});

	// Vorschlag des Betreibers steht im Feld; der Code wird beim Tippen gruppiert.
	await expect(karte.getByTestId('aktivierung-betreiber')).toHaveValue('FF Musterstadt');
	await karte.getByTestId('aktivierung-code').pressSequentially('abcdefghjkmnpqrs');
	await expect(karte.getByTestId('aktivierung-code')).toHaveValue(CODE);
	await karte.getByTestId('aktivierung-senden').click();

	await expect(karte.getByTestId('aktivierung-zustand')).toContainText('Angefragt');
	await expect(karte.getByTestId('aktivierung-zustand')).toContainText('PQRS');
	const post = aufrufe.filter((a) => a.methode === 'POST' && a.pfad === '/api/license/aktivierung');
	expect(post).toHaveLength(1);
	expect(post[0].koerper).toEqual({ code: CODE, betreiber: 'FF Musterstadt' });

	// Jede Nachfrage plant die nächste erst nach ihrer Antwort — Uhr in Schritten.
	await expect(async () => {
		await page.clock.fastForward(6000);
		await expect(karte.getByTestId('aktivierung-zustand')).toContainText('Aktiviert', { timeout: 500 });
	}).toPass();
	await expect(page.locator('.license-status-row').first()).toContainText('FF Musterstadt');
	// Einmal neu laden, nicht im Kreis: Die Karte wird dabei neu eingehängt.
	const nachher = status;
	await page.waitForTimeout(1000);
	expect(status - nachher).toBe(0);

	for (const url of adressen) expect(url.replace(/-/g, '')).not.toContain('ABCDEFGHJKMNPQRS');
});

test('ein unvollständiger Code geht nicht hinaus', async ({ page }) => {
	const { aufrufe, karte } = await systemReiter(page);
	await karte.getByTestId('aktivierung-code').fill('ABCD-EFGH');
	await expect(karte.getByTestId('aktivierung-senden')).toBeDisabled();
	expect(aufrufe.filter((a) => a.pfad === '/api/license/aktivierung')).toHaveLength(0);
});

test('eine Absage des Servers steht in der Karte', async ({ page }) => {
	const { karte } = await systemReiter(page);
	await page.route('**/api/license/aktivierung', (route) =>
		route.request().method() === 'POST'
			? route.fulfill({ status: 409, json: { detail: 'Dieser Code wurde schon von einer anderen Instanz eingelöst.' } })
			: route.fallback(),
	);
	await karte.getByTestId('aktivierung-code').fill(CODE);
	await karte.getByTestId('aktivierung-senden').click();
	await expect(karte.getByTestId('aktivierung-fehlerleiste')).toContainText('anderen Instanz');
});

test('ohne Lizenzserver: Aktivieren gesperrt, Aktivierungsdatei als Download mit Code im Körper', async ({ page }) => {
	const { aufrufe, karte } = await systemReiter(page, {
		'GET /api/license/aktivierung': aktivierung({ lizenzserver: null }),
		'POST /api/license/aktivierungsdatei': (req: Request) => ({
			v: 1, art: 'convoyplan-aktivierung', zeit: '2026-12-03T10:00:00+00:00',
			koerper: JSON.stringify(req.postDataJSON()), signatur: 's',
		}),
	});
	await karte.getByTestId('aktivierung-code').fill(CODE);
	await expect(karte.getByTestId('aktivierung-senden')).toBeDisabled();
	await expect(karte).toContainText('LIZENZSERVER_URL');

	const [download] = await Promise.all([page.waitForEvent('download'), karte.getByTestId('aktivierung-datei').click()]);
	expect(download.suggestedFilename()).toBe('convoyplan-aktivierung-2026-12-03.json');
	const post = aufrufe.filter((a) => a.pfad === '/api/license/aktivierungsdatei');
	expect(post).toHaveLength(1);
	expect(post[0].koerper).toEqual({ code: CODE, betreiber: 'FF Musterstadt' });
});

test('eine Lizenzdatei landet im Schlüsselfeld und geht erst per Knopf an /activate', async ({ page }) => {
	const { aufrufe } = await systemReiter(page, { 'POST /api/license/activate': LIZENZ });
	await page.getByTestId('lizenz-datei').setInputFiles({
		name: 'lizenz.txt', mimeType: 'text/plain', buffer: Buffer.from('CPL3.abc.def.ghi\n'),
	});
	await expect(page.getByTestId('lizenz-schluessel')).toHaveValue('CPL3.abc.def.ghi');
	expect(aufrufe.filter((a) => a.pfad === '/api/license/activate')).toHaveLength(0);
	await page.getByTestId('lizenz-schluessel').press('Enter');
	const activate = () => aufrufe.filter((a) => a.pfad === '/api/license/activate');
	await expect.poll(() => activate().length).toBe(1);
	expect(activate()[0].koerper).toEqual({ license_key: 'CPL3.abc.def.ghi' });
});
