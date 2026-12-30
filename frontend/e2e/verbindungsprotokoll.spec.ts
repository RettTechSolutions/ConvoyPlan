import { test, expect, type Page } from '@playwright/test';
import { blockExternal, konvoiFahrzeug, mockOrgPortal } from './fixtures';
import { uebergaengeAbwarten, zuSchwach } from './kontrast';
import { dauerText, zeile, zusammenfassung } from '../src/lib/tracking/verbindung';

// Verbindungsprotokoll in der Tracking-Ansicht. Die Zusagen:
//  - Planer sehen je Fahrzeug, wann und warum keine Position kam, Beobachter nicht einmal den Knopf;
//  - „Verbindung stand" und „Verbindung war weg" stehen auseinander;
//  - ein gescheiterter Abruf heißt nicht „keine Einträge".

const vor = (min: number) => new Date(Date.now() - min * 60_000).toISOString();
const e = (min: number, art: string, mehr: object = {}) => ({ zeit: vor(min), art, grund: null, dauer_s: null, geraet: 1, app: null, ...mehr });

const STAND = {
	aufbewahrung_tage: 14,
	fahrzeuge: [
		{ vehicle_id: 'v1', name: 'ELW', ereignisse: [e(5, 'verbunden')] },
		{
			vehicle_id: 'v2', name: 'GW', ereignisse: [
				e(3, 'luecke', { grund: 'verbunden', dauer_s: 420 }),
				e(4, 'ortung_stumm', { dauer_s: 415, app: 'iOS 1.4.0' }),
				e(20, 'luecke', { grund: 'getrennt', dauer_s: 200, geraet: 2 }),
				e(25, 'etwas_neues'),
				e(30, 'getrennt', { grund: 'abgerissen', dauer_s: 3700 }),
			],
		},
	],
};

async function oeffnen(page: Page, verbindung: () => object | null, rolle: 'planer' | 'beobachter' = 'planer') {
	await blockExternal(page);
	await page.routeWebSocket(/\/api\/ws\//, () => {});
	await mockOrgPortal(page, {
		slug: 'v-org', convoyId: 'c-v', rolle, verbindung,
		fahrzeuge: [
			konvoiFahrzeug({ position: 1, vehicle: { id: 'v1', name: 'ELW', callsign: 'Akkon 10/1' } }),
			konvoiFahrzeug({ position: 2, vehicle: { id: 'v2', name: 'GW', callsign: 'Akkon 10/2' } }),
		],
	});
	await page.goto('/o/v-org/tracking/c-v', { waitUntil: 'domcontentloaded' });
	await expect(page.locator('.vehicle-row')).toHaveCount(2);
}

test('Rechnung: Dauer, Zusammenfassung und Unbekanntes', () => {
	expect([dauerText(45), dauerText(420), dauerText(3700), dauerText(3599)]).toEqual(['45 s', '7 min', '1 h 2 min', '1 h 0 min']);
	expect(zusammenfassung(STAND.fahrzeuge[1].ereignisse, Date.now())).toBe('2 Lücken in 24 h, längste 7 min');
	expect(zusammenfassung([e(25 * 60, 'luecke', { dauer_s: 900 })], Date.now())).toBe('keine Lücke in 24 h');
	expect(zeile(e(1, 'etwas_neues'))).toBeNull();
	expect(zeile(e(1, 'start', { grund: 'foreground' }))?.ton).toBe('schlecht');
});

test('ein Planer sieht den Grund jeder Lücke', async ({ page }) => {
	await oeffnen(page, () => STAND);
	await page.getByRole('button', { name: 'Verbindungsprotokoll' }).click();
	const dialog = page.getByRole('dialog', { name: 'Verbindungsprotokoll' });
	await expect(dialog).toContainText('gespeichert für 14 Tage');
	const gw = dialog.getByTestId('verbindung-v2');
	await expect(gw.locator('summary')).toContainText('2 Lücken in 24 h, längste 7 min');
	await expect(gw.locator('li').first()).toBeHidden();
	await gw.locator('summary').click();
	await expect(gw.locator('li')).toHaveCount(4);
	await expect(gw.locator('li').nth(0)).toContainText('Keine Position für 7 min, obwohl die Verbindung stand');
	await expect(gw.locator('li').nth(1)).toContainText('Gerät 1 · iOS 1.4.0');
	await expect(gw.locator('li').nth(2)).toContainText('die Verbindung war weg');
	await expect(gw.locator('li').nth(3)).toContainText('abgerissen nach 1 h 2 min');
	await uebergaengeAbwarten(page);
	expect((await zuSchwach(page, '.kt-dialog *')).schwach).toEqual([]);
	await page.keyboard.press('Escape');
	await expect(dialog).toHaveCount(0);
});

test('aus dem Menü des Fahrzeugs steht es aufgeklappt oben', async ({ page }) => {
	await oeffnen(page, () => STAND);
	await page.locator('.vehicle-row').nth(1).click({ button: 'right' });
	await page.getByRole('menuitem', { name: 'Verbindungsprotokoll' }).click();
	const erstes = page.getByRole('dialog', { name: 'Verbindungsprotokoll' }).locator('details').first();
	await expect(erstes).toHaveAttribute('data-testid', 'verbindung-v2');
	await expect(erstes.locator('li').first()).toBeVisible();
});

test('gescheiterter Abruf ist kein leeres Protokoll', async ({ page }) => {
	let stand: object | null = null;
	await oeffnen(page, () => stand);
	await page.getByRole('button', { name: 'Verbindungsprotokoll' }).click();
	const dialog = page.getByRole('dialog', { name: 'Verbindungsprotokoll' });
	await expect(dialog.getByRole('alert')).toContainText('konnte nicht geladen werden');
	await expect(dialog).not.toContainText('Noch keine Einträge');
	stand = { aufbewahrung_tage: 14, fahrzeuge: [] };
	await dialog.getByRole('button', { name: 'Aktualisieren' }).click();
	await expect(dialog).toContainText('Noch keine Einträge');
});

test('ein Beobachter bekommt es nicht angeboten', async ({ page }) => {
	await oeffnen(page, () => STAND, 'beobachter');
	await expect(page.getByRole('button', { name: 'Verbindungsprotokoll' })).toHaveCount(0);
	await page.locator('.vehicle-row').nth(1).click({ button: 'right' });
	await expect(page.getByRole('menuitem', { name: 'Verbindungsprotokoll' })).toHaveCount(0);
});

test.describe('am Telefon', () => {
	test.use({ viewport: { width: 375, height: 667 } });
	test('passt der Dialog in den Schirm', async ({ page }) => {
		await oeffnen(page, () => STAND);
		await page.getByRole('button', { name: 'Verbindungsprotokoll' }).evaluate((b: HTMLElement) => b.click());
		const dialog = page.getByRole('dialog', { name: 'Verbindungsprotokoll' });
		await dialog.getByTestId('verbindung-v2').locator('summary').click();
		await expect(dialog.getByRole('button', { name: 'Schließen' }).last()).toBeInViewport();
		expect(await dialog.evaluate((d) => d.scrollWidth <= d.clientWidth)).toBe(true);
		await page.screenshot({ path: '/tmp/claude-0/s/578801725234/scratchpad/vp.png' });
	});
});
