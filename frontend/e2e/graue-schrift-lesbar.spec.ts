import { test, expect, type Page } from '@playwright/test';
import { blockExternal, fahrzeug, konvoiFahrzeug, mockOrgPortal, mockTrack, position } from './fixtures';
import { GRUNDLAGE, adminBereich, mockApi, orgAdmin, planung } from './kontextmenue-attrappe';
import { uebergaengeAbwarten, zuSchwach } from './kontrast';

// Graue Schrift (Hinweise, Zeitangaben, Spaltenköpfe) ist in beiden Designs lesbar. Vorher
// lag `--text-muted` bei 2,2–2,9:1. Die Zusage: in jedem Reiter von Planung, Org-Admin,
// Admin und Tracking hat graue Schrift auf neutralem Grund mindestens 4,5:1. Farbige Schrift
// (Status, Abzeichen) prüft dieser Test nicht.

const HUELLE = 'http://localhost:4174';
const CONVOY = '11111111-1111-1111-1111-111111111111';

async function messen(page: Page, design: string, wo: string, auswahl = 'body *') {
	await page.evaluate((d) => {
		document.documentElement.setAttribute('data-theme', d);
		for (const x of document.querySelectorAll('details')) x.open = true;
	}, design);
	await uebergaengeAbwarten(page);
	const { schwach, geprueft } = await zuSchwach(page, auswahl, true);
	return { schwach: schwach.map((s) => `${wo}: ${s}`), geprueft };
}

/** Alle Reiter nacheinander öffnen und messen; Klappkarten stehen am Schreibtisch offen. */
async function reiter(page: Page, design: string, mindestens: number) {
	const alle = page.locator('.tab');
	const schwach: string[] = [];
	const n = await alle.count();
	expect(n).toBeGreaterThanOrEqual(mindestens);
	for (let i = 0; i < n; i++) {
		const name = (await alle.nth(i).innerText()).trim();
		await alle.nth(i).click();
		await page.waitForLoadState('networkidle');
		const e = await messen(page, design, name);
		expect(e.geprueft, name).toBeGreaterThan(5);
		schwach.push(...e.schwach);
	}
	return schwach;
}

for (const design of ['dark', 'light']) {
	test.describe(design === 'dark' ? 'dunkel' : 'hell', () => {
		test.beforeEach(({ page }) => page.addInitScript((d) => localStorage.setItem('convoyplan-theme', d), design));

		test('Planung', async ({ page }) => {
			await planung(page);
			expect(await reiter(page, design, 5)).toEqual([]);
		});

		test('Org-Admin', async ({ page }) => {
			await orgAdmin(page);
			expect(await reiter(page, design, 8)).toEqual([]);
		});

		test('Admin-Portal', async ({ page }) => {
			await adminBereich(page);
			expect(await reiter(page, design, 10)).toEqual([]);
		});

		test('Tracking-Ansicht', async ({ page }) => {
			await blockExternal(page);
			await mockOrgPortal(page, {
				slug: 'thw-musterstadt', convoyId: CONVOY,
				fahrzeuge: [konvoiFahrzeug({ vehicle_status: 'en_route', vehicle: { id: 'v1', name: 'HLF 20', callsign: 'Florian 1/46' } })],
				positionen: [position('v1')],
			});
			await page.goto(`/o/thw-musterstadt/tracking/${CONVOY}`, { waitUntil: 'domcontentloaded' });
			await page.getByLabel('Meine Position').selectOption('v1');
			expect(await reiter(page, design, 2)).toEqual([]);
		});

		test('Fahrer-Link', async ({ page }) => {
			await blockExternal(page);
			await mockTrack(page, {
				scope: 'driver', fahrzeuge: [fahrzeug({ id: 'v1', name: 'HLF 20', callsign: 'Florian 1/46', vehicle_status: 'en_route' })], positionen: [position('v1')],
			});
			await page.goto('/track/6dA4KrUG', { waitUntil: 'domcontentloaded' });
			await page.locator('.sidebar select').first().selectOption('v1');
			expect((await messen(page, design, 'Fahrer-Link')).schwach).toEqual([]);
		});

		test('Anmeldung, Status, Handbücher und Einzelkarten', async ({ page }) => {
			const { 'GET /api/auth/me': _sitzung, ...ohneSitzung } = GRUNDLAGE;
			await mockApi(page, ohneSitzung);
			const schwach: string[] = [];
			for (const pfad of ['/', '/admin', '/demo', '/o/km-plan/login', '/status', '/handbuecher', '/gibt-es-nicht']) {
				await page.goto(pfad, { waitUntil: 'networkidle' });
				schwach.push(...(await messen(page, design, pfad)).schwach);
			}
			for (const k of ['tracker', 'aktion', 'passkey', 'totp', 'feedback', 'region', 'konvoi']) {
				await page.goto(`${HUELLE}/?k=${k}`, { waitUntil: 'networkidle' });
				schwach.push(...(await messen(page, design, `Karte ${k}`, 'body *:not(.filler)')).schwach);
			}
			expect(schwach).toEqual([]);
		});
	});
}
