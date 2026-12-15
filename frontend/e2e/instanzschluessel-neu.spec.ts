import { test, expect, type Page } from '@playwright/test';
import { mockApi, GRUNDLAGE, BENUTZER, ORGS } from './kontextmenue-attrappe';

/**
 * Hinweis im Admin-Portal, wenn die Instanz ihren Schlüssel neu erzeugt hat
 * (instanz_identitaet.NEU_ERZEUGT). Bis 2026.12.5 geschah das bei jedem automatischen
 * Update still, und die gebundene Lizenz galt danach nicht mehr — sichtbar nur im Log.
 * Zusagen:
 * - der Hinweis steht da, solange das Backend ihn meldet, und nennt die Ursache;
 * - „Lizenz neu aktivieren" steht nur, wenn die Lizenz wirklich betroffen ist;
 * - „Verstanden" schickt genau ein DELETE und blendet ihn aus;
 * - ohne Meldung gibt es keinen Hinweis.
 */

const LIZENZ = {
	valid: true, demo_mode: false, license_id: 'l-1', customer: 'FF Musterstadt', email: null,
	issued: null, expires: '2027-12-31', expires_in_days: 394, expiry_warning: false,
	max_users: null, instance_id: 'inst-1', key_source: 'db', error: null,
	contract: 'wartung_basis', contract_until: null, contract_ended: false,
	max_orgs: 1, orgs_limit: 1, orgs_count: 1, license_version: 3, kunde: 'K-0042', module: [], revoked: false,
	instanzschluessel_neu: null as null | { seit: string; lizenz_betroffen: boolean },
};

async function systemReiter(page: Page, status: Record<string, unknown>) {
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/license/status': status,
		'DELETE /api/license/instanzschluessel-hinweis': { ok: true },
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await page.locator('.tab', { hasText: /^System(?!übersicht)/ }).click();
	return aufrufe;
}

test('der Hinweis nennt Ursache und Folgen, „Verstanden" quittiert einmal', async ({ page }) => {
	const aufrufe = await systemReiter(page, {
		...LIZENZ, valid: false, demo_mode: true, error: 'Lizenz gilt für eine andere Instanz',
		instanzschluessel_neu: { seit: '2026-12-04T08:15:00+00:00', lizenz_betroffen: true },
	});
	const hinweis = page.getByTestId('instanzschluessel-neu');
	await expect(hinweis).toBeVisible();
	await expect(hinweis).toContainText('MFA_ENCRYPTION_KEY');
	await expect(hinweis).toContainText('Zwei-Faktor');
	await expect(page.getByTestId('instanzschluessel-lizenz-betroffen')).toContainText('neu aktivieren');

	await hinweis.getByRole('button', { name: 'Verstanden' }).click();
	await expect(hinweis).toHaveCount(0);
	expect(aufrufe.filter((a) => a.pfad === '/api/license/instanzschluessel-hinweis')).toEqual([
		{ methode: 'DELETE', pfad: '/api/license/instanzschluessel-hinweis', koerper: null },
	]);
});

test('ist die Lizenz nicht betroffen, verlangt der Hinweis keine neue Aktivierung', async ({ page }) => {
	await systemReiter(page, {
		...LIZENZ, instanzschluessel_neu: { seit: '2026-12-04T08:15:00+00:00', lizenz_betroffen: false },
	});
	await expect(page.getByTestId('instanzschluessel-neu')).toBeVisible();
	await expect(page.getByTestId('instanzschluessel-lizenz-betroffen')).toHaveCount(0);
});

test('ohne Meldung kein Hinweis', async ({ page }) => {
	await systemReiter(page, LIZENZ);
	await expect(page.locator('.license-status-row')).toBeVisible();
	await expect(page.getByTestId('instanzschluessel-neu')).toHaveCount(0);
});

/*
 * Instanzschlüssel nicht lesbar (seit 2026.12.12): Das Backend überschreibt ihn nicht mehr,
 * sondern meldet es. Zusagen:
 * - der Hinweis nennt die .env als Abhilfe und sagt, dass die Lizenz bis dahin nicht gilt,
 *   aber nicht neu aktiviert werden muss;
 * - ersetzen geht nur nach Eingabe von „NEU ERZEUGEN" und schickt genau dieses Wort;
 * - ein älteres Backend ohne das Feld zeigt nichts.
 */
const NICHT_LESBAR = {
	meldung: 'Instanzschlüssel nicht lesbar',
	hinweis: 'Meist fehlt dem Backend die .env der Installation.',
	lizenz_betroffen: true,
};

test('nicht lesbar: Hinweis auf die .env, ersetzen erst nach Bestätigung', async ({ page }) => {
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/license/status': {
			...LIZENZ, valid: false, demo_mode: true, error: 'Instanzschlüssel nicht lesbar',
			instanzschluessel_nicht_lesbar: NICHT_LESBAR,
		},
		'POST /api/license/instanzschluessel/neu': { ok: true, instance_pub: 'neu' },
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await page.locator('.tab', { hasText: /^System(?!übersicht)/ }).click();

	const hinweis = page.getByTestId('instanzschluessel-nicht-lesbar');
	await expect(hinweis).toBeVisible();
	await expect(hinweis).toContainText('.env');
	await expect(hinweis).toContainText('docker compose --env-file .env up -d backend');
	await expect(page.getByTestId('instanzschluessel-nicht-lesbar-lizenz')).toContainText('Nicht neu aktivieren');

	await hinweis.locator('summary').click();
	const knopf = hinweis.getByRole('button', { name: 'Schlüssel ersetzen' });
	await expect(knopf).toBeDisabled();
	await page.getByTestId('instanzschluessel-neu-bestaetigung').fill('ja');
	await expect(knopf).toBeDisabled();
	await page.getByTestId('instanzschluessel-neu-bestaetigung').fill('NEU ERZEUGEN');
	await knopf.click();
	await expect.poll(() => aufrufe.filter((a) => a.pfad === '/api/license/instanzschluessel/neu')).toEqual([
		{ methode: 'POST', pfad: '/api/license/instanzschluessel/neu', koerper: { bestaetigung: 'NEU ERZEUGEN' } },
	]);
});

test('ohne das Feld (älteres Backend) kein Hinweis auf einen unlesbaren Schlüssel', async ({ page }) => {
	await systemReiter(page, LIZENZ);
	await expect(page.locator('.license-status-row')).toBeVisible();
	await expect(page.getByTestId('instanzschluessel-nicht-lesbar')).toHaveCount(0);
});
