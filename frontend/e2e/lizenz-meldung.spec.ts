import { test, expect, type Page } from '@playwright/test';
import { mockApi, GRUNDLAGE, BENUTZER, ORGS } from './kontextmenue-attrappe';

/**
 * Die Meldung an den Lizenzserver im Admin-Portal (src/lib/lizenz/LizenzMeldung.svelte).
 * Zusagen, die man einem Bildschirmfoto nicht ansieht:
 * - „Was gemeldet wird" zeigt die Nutzlast, die zuletzt wirklich hinausging —
 *   Feld für Feld, nicht eine Beschreibung davon;
 * - vor der ersten Meldung steht dort die Vorschau, und so heißt sie auch;
 * - „Jetzt melden" schickt genau einen POST, ein Fehlschlag steht in der Karte;
 * - die Meldedatei kommt als Download, auch ohne Lizenzserver;
 * - ein Widerruf heißt Widerruf, nicht „keine gültige Lizenz";
 * - Hinweise des Lizenzservers erscheinen.
 */

const NUTZLAST = {
	instance_id: 'inst-1',
	instance_pub: 'pub-1',
	seq: 7,
	zeit: '2026-12-02T10:00:00+00:00',
	demo_modus: false,
	version: '2026.12.0',
	organisationen: [
		{ id: 'o-1', name: 'FF Musterstadt', demo: false, fahrzeuge: 12, planer: 3, mitglieder: 20, tracker: 2, konvois_30_tage: 4, module: ['tracker'] },
	],
	summen: { organisationen: 1, demo_organisationen: 2, fahrzeuge: 12, planer: 3, mitglieder: 20, tracker: 2, konvois_30_tage: 4 },
};

function meldung(extra: Record<string, unknown> = {}) {
	return {
		aktiv: true, lizenzserver: 'https://lizenz.convoyplan.de', abschaltbar: false, abgeschaltet: false,
		seq: 7, letzter_versuch: '2026-12-02T10:00:00+00:00', letzter_erfolg: '2026-12-02T10:00:00+00:00',
		letzter_fehler: null, naechste: '2026-12-03T10:00:00+00:00', geprueft: true, hinweise: [],
		lizenz_neu_umgebung: false, letzte_meldedatei: null,
		letzte_nutzlast: NUTZLAST, vorschau: { ...NUTZLAST, seq: 0 },
		...extra,
	};
}

const LIZENZ = {
	valid: true, demo_mode: false, license_id: 'l-1', customer: 'FF Musterstadt', email: null,
	issued: null, expires: '2027-12-31', expires_in_days: 394, expiry_warning: false,
	max_users: null, instance_id: 'inst-1', key_source: 'db', error: null,
	contract: 'wartung_basis', contract_until: null, contract_ended: false,
	max_orgs: 1, orgs_limit: 1, orgs_count: 1, license_version: 3, kunde: 'K-0042', module: [], revoked: false,
};

async function systemReiter(page: Page, antworten: Record<string, unknown> = {}) {
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/license/status': LIZENZ,
		'GET /api/license/meldung': meldung(),
		...antworten,
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await page.locator('.tab', { hasText: /^System(?!übersicht)/ }).click();
	const karte = page.getByTestId('lizenz-meldung');
	await expect(karte).toBeVisible();
	return { aufrufe, karte };
}

test('„Was gemeldet wird" ist die zuletzt gesendete Nutzlast, Feld für Feld', async ({ page }) => {
	const { karte } = await systemReiter(page);
	await expect(karte.getByTestId('meldung-zustand')).toHaveText('aktiv');
	await karte.locator('summary', { hasText: 'Was gemeldet wird' }).click();
	await expect(karte).toContainText('Genau das ging zuletzt an den Lizenzserver');
	const text = await karte.getByTestId('meldung-nutzlast').textContent();
	expect(JSON.parse(text ?? '')).toEqual(NUTZLAST);
});

test('vor der ersten Meldung steht dort die Vorschau', async ({ page }) => {
	const { karte } = await systemReiter(page, {
		'GET /api/license/meldung': meldung({ letzte_nutzlast: null, letzter_erfolg: null, seq: 0 }),
	});
	await karte.locator('summary', { hasText: 'Was gemeldet wird' }).click();
	await expect(karte).toContainText('Noch nichts gemeldet');
	expect(JSON.parse((await karte.getByTestId('meldung-nutzlast').textContent()) ?? '').seq).toBe(0);
});

test('„Jetzt melden" schickt einen POST, ein Fehlschlag steht in der Karte', async ({ page }) => {
	const { aufrufe, karte } = await systemReiter(page, {
		'POST /api/license/meldung/jetzt': meldung({
			ok: false, fehler: 'Lizenzserver nicht erreichbar (ConnectError)',
			letzter_fehler: 'Lizenzserver nicht erreichbar (ConnectError)',
		}),
	});
	await karte.getByTestId('meldung-jetzt').click();
	await expect(karte.getByTestId('meldung-fehlerleiste')).toContainText('nicht erreichbar');
	await expect(karte.getByTestId('meldung-fehler')).toContainText('nicht erreichbar');
	expect(aufrufe.filter((a) => a.pfad === '/api/license/meldung/jetzt')).toHaveLength(1);
});

test('die Meldedatei kommt als Download, auch ohne Lizenzserver', async ({ page }) => {
	const { karte } = await systemReiter(page, {
		'GET /api/license/meldung': meldung({ aktiv: false, lizenzserver: null }),
		'GET /api/license/meldedatei': { v: 1, art: 'convoyplan-meldedatei', zeit: 'z', koerper: '{}', signatur: 's' },
	});
	await expect(karte.getByTestId('meldung-zustand')).toHaveText('kein Lizenzserver eingestellt');
	await expect(karte.getByTestId('meldung-jetzt')).toHaveCount(0);
	const [download] = await Promise.all([page.waitForEvent('download'), karte.getByTestId('meldung-datei').click()]);
	expect(download.suggestedFilename()).toMatch(/^convoyplan-meldung-\d{4}-\d{2}-\d{2}\.json$/);
});

test('ein Widerruf heißt Widerruf', async ({ page }) => {
	await systemReiter(page, {
		'GET /api/license/status': { ...LIZENZ, valid: false, demo_mode: true, revoked: true, error: 'License revoked' },
	});
	await expect(page.getByTestId('lizenz-widerrufen')).toContainText('widerrufen');
});

test('Hinweise des Lizenzservers erscheinen, und ohne Lizenz steht, wie man abschaltet', async ({ page }) => {
	const { karte } = await systemReiter(page, {
		'GET /api/license/meldung': meldung({
			abschaltbar: true,
			hinweise: [{ id: 'h1', stufe: 'warnung', text: 'Diese Fassung ist alt. Bitte aktualisieren.' }],
		}),
	});
	await expect(karte.getByTestId('meldung-hinweis')).toHaveText('Diese Fassung ist alt. Bitte aktualisieren.');
	await expect(karte).toContainText('LIZENZ_MELDUNG=false');
});
