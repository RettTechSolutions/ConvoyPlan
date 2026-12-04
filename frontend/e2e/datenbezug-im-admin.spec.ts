import { test, expect, type Page } from '@playwright/test';
import { GRUNDLAGE, BENUTZER, ORGS, mockApi, tab, type Aufruf } from './kontextmenue-attrappe';

// Datenbezug im Superadmin-Portal (`DatenbezugUebersicht.svelte`, Hosting-Server).
// Die Zusagen:
//
// - **Nur auf dem Hosting-Server.** Selbst gehostet antwortet der Pfad mit 404,
//   und es gibt keine Karte.
// - **Der Schlüssel steht nirgends**, nur der Fingerabdruck — gekürzt angezeigt,
//   vollständig gesperrt.
// - **Sperren und Entsperren schicken genau ihren Aufruf**, und die Karte zeigt den
//   neuen Stand.

const FP = 'a'.repeat(40) + 'b'.repeat(24);

const LIZENZ = {
	lizenz_fp: FP, lizenz_id: 'L-2026-017', kunde: 'FF Beispielstadt', instanzen: ['inst-7f3a'],
	abrufe: 31, abgelehnt: 1, ips: 1, zuletzt: '2026-12-02T03:15:00Z', letztes_ergebnis: 'ok', gesperrt: false,
};
const ABGELEHNT = {
	zeit: '2026-12-01T09:00:00Z', datensatz: 'leitstellen.katalog', instanz: 'inst-9999', lizenz_fp: null,
	kunde: null, ip: '203.0.113.9', ergebnis: 'lizenz_fehlt',
};
const SPERRE = {
	id: 's-1', art: 'instanz', wert: 'inst-9999', grund: 'Testinstallation', seit: '2026-12-01T10:00:00Z', von: 'chef@example.org',
};

function uebersicht(lizenzen: unknown[], sperren: unknown[]) {
	return { tage: 30, lizenzen, abgelehnt: [ABGELEHNT], sperren, gruende: { lizenz_fehlt: 'ohne Lizenz nichts' } };
}

async function admin(page: Page, datenbezug: boolean): Promise<Aufruf[]> {
	let stand = uebersicht([LIZENZ], [SPERRE]);
	const antworten: Record<string, unknown> = {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/leitstellen/': [],
		'GET /api/leitstellen/geojson': { type: 'FeatureCollection', features: [] },
		'GET /api/leitstellen/abgleich': { aktiv: false, zentrale: null, ergebnis: null },
	};
	if (datenbezug) {
		antworten['GET /api/admin/datenbezug'] = () => stand;
		antworten['POST /api/admin/datenbezug/sperren'] = () => {
			stand = uebersicht([{ ...LIZENZ, gesperrt: true }], [SPERRE]);
			return { id: 's-2', art: 'lizenz', wert: FP, grund: 'weitergegeben', seit: '2026-12-02T08:00:00Z', von: null };
		};
		antworten['DELETE /api/admin/datenbezug/sperren/s-1'] = () => {
			stand = uebersicht([LIZENZ], []);
			return {};
		};
	}
	const aufrufe = await mockApi(page, antworten);
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await tab(page, 'Leitstellen').click();
	return aufrufe;
}

test('die Karte zeigt Lizenzen, Ablehnungen und Sperren — den Schlüssel nie', async ({ page }) => {
	await admin(page, true);
	const karte = page.getByTestId('datenbezug');
	await expect(karte).toContainText('FF Beispielstadt');
	await expect(karte).toContainText('L-2026-017');
	await expect(karte).toContainText('inst-7f3a');
	await expect(karte).toContainText('aaaaaaaaaaaa…');
	await expect(karte).not.toContainText(FP);
	await expect(karte).toContainText('lizenz fehlt');
	await expect(karte).toContainText('Testinstallation');
});

test('Sperren fragt nach dem Grund und schickt den vollen Fingerabdruck', async ({ page }) => {
	const aufrufe = await admin(page, true);
	const karte = page.getByTestId('datenbezug');
	page.once('dialog', (d) => void d.accept('weitergegeben'));
	await karte.locator('tr', { hasText: 'FF Beispielstadt' }).getByRole('button', { name: 'Sperren' }).click();
	await expect.poll(() => aufrufe.filter((a) => a.methode !== 'GET')).toEqual([
		{ methode: 'POST', pfad: '/api/admin/datenbezug/sperren', koerper: { art: 'lizenz', wert: FP, grund: 'weitergegeben' } },
	]);
	await expect(karte.locator('tr', { hasText: 'FF Beispielstadt' })).toContainText('gesperrt');
});

test('Entsperren und Instanz sperren schicken genau ihren Aufruf', async ({ page }) => {
	const aufrufe = await admin(page, true);
	const karte = page.getByTestId('datenbezug');
	await karte.getByRole('listitem').filter({ hasText: 'Testinstallation' }).getByRole('button', { name: 'Entsperren' }).click();
	await expect(karte).not.toContainText('Testinstallation');

	await karte.getByPlaceholder('Instanzkennung sperren').fill('inst-0815');
	await karte.getByPlaceholder('Grund (optional)').fill('Probe');
	await karte.locator('form').getByRole('button', { name: 'Sperren' }).click();
	await expect.poll(() => aufrufe.filter((a) => a.methode !== 'GET').map((a) => [a.methode, a.pfad, a.koerper])).toEqual([
		['DELETE', '/api/admin/datenbezug/sperren/s-1', null],
		['POST', '/api/admin/datenbezug/sperren', { art: 'instanz', wert: 'inst-0815', grund: 'Probe' }],
	]);
});

test('selbst gehostet (404) gibt es keine Karte', async ({ page }) => {
	await admin(page, false);
	await expect(page.locator('.tab.active', { hasText: 'Leitstellen' })).toBeVisible();
	await expect(page.getByTestId('datenbezug')).toHaveCount(0);
});
