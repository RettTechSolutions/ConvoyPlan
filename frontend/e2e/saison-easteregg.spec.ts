import { test, expect, type Page } from '@playwright/test';
import { blockExternal, fahrzeug, mockTrack, position, trackPayload } from './fixtures';
import { orgAdmin, planung } from './kontextmenue-attrappe';

/**
 * Saison-Designs. Die Zusagen, die man ihnen nicht ansieht:
 *
 * 1. **Von selbst an, mit Blase.** Im Fenster einer Saison ist das Design an,
 *    und einmal je Saison und Jahr sagt eine Blase, wo es ausgeht. Außerhalb
 *    gibt es nicht einmal den Knopf.
 * 2. **Gemerkt je Saison und Jahr.** Wer Halloween 2026 ausgeschaltet hat,
 *    hat es 2027 wieder an. „Nie automatisch" gilt dagegen für immer.
 * 3. **Nicht im Einsatz.** Fahrer-Link und Tracking bleiben neutral, auch
 *    wenn die Saison eingeschaltet ist. Einzige Ausnahme: die Kartenansicht
 *    als Zuschauer-Bildschirm, und nur, wenn die Adresse selbst `?saison=`
 *    trägt — nie von selbst, nie mit `?fahrzeug=` (Begleit-App im Fahrzeug).
 *    Dort nur Farben, Band und Partikel, nichts zum Bedienen.
 * 4. **Das Branding bleibt.** Die Primärfarbe der Organisation ändert sich nicht.
 * 5. **Reduzierte Bewegung heißt keine Partikel.**
 */

// Ohne den globalen Schalter „Nie automatisch" aus `playwright.config.ts`.
test.use({ timezoneId: 'Europe/Berlin', storageState: { cookies: [], origins: [] } });

const knopf = (page: Page, name: RegExp | string = /Saison-Design/) => page.getByRole('button', { name });
const blase = (page: Page) => page.getByRole('dialog', { name: /Saison-Design/ });
const saison = (page: Page) => page.evaluate(() => document.documentElement.dataset.saison ?? null);

async function am(page: Page, datum: string) {
	await page.clock.setFixedTime(new Date(datum));
}

test('außerhalb einer Saison gibt es keinen Knopf', async ({ page }) => {
	await am(page, '2026-10-29T12:00:00+01:00');
	await planung(page);
	await expect(page.getByRole('button', { name: 'Fehler melden oder Funktion vorschlagen' })).toBeVisible();
	await expect(knopf(page)).toHaveCount(0);
	expect(await saison(page)).toBeNull();
});

test('an Halloween ist das Design von selbst an, und die Blase sagt einmal, wo es ausgeht', async ({ page }) => {
	await am(page, '2026-10-31T18:00:00+01:00');
	await planung(page);
	const primaer = () => page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--color-primary').trim());

	await expect.poll(() => saison(page)).toBe('halloween');
	await expect(knopf(page, 'Saison-Design Halloween ausschalten')).toHaveAttribute('aria-pressed', 'true');
	await expect(page.locator('.saison-band')).toBeVisible();
	await expect(page.locator('canvas.saison-partikel[data-art="fledermaeuse"]')).toBeAttached();
	await expect(blase(page)).toContainText('unten in der Seitenleiste');
	// Gegrüßt wird nur, wer selbst einschaltet.
	await expect(page.getByRole('status').filter({ hasText: 'Süßes oder Saures' })).toHaveCount(0);

	await blase(page).getByRole('button', { name: 'Passt so' }).click();
	await expect(blase(page)).toHaveCount(0);
	expect(await saison(page)).toBe('halloween');

	// Einmal je Saison und Jahr: nach dem Neuladen keine Blase mehr, Design bleibt.
	await page.reload({ waitUntil: 'domcontentloaded' });
	await expect.poll(() => saison(page)).toBe('halloween');
	await expect(blase(page)).toHaveCount(0);
	const mit = await primaer();

	await knopf(page, 'Saison-Design Halloween ausschalten').click();
	expect(await saison(page)).toBeNull();
	await expect(page.locator('canvas.saison-partikel')).toHaveCount(0);
	expect(await primaer()).toBe(mit);

	// Ausgeschaltet bleibt ausgeschaltet.
	await page.reload({ waitUntil: 'domcontentloaded' });
	await expect(knopf(page, 'Saison-Design Halloween einschalten')).toBeVisible();
	expect(await saison(page)).toBeNull();

	// Wieder eingeschaltet: jetzt mit Gruß.
	await knopf(page, 'Saison-Design Halloween einschalten').click();
	expect(await saison(page)).toBe('halloween');
	await expect(page.getByRole('status').filter({ hasText: 'Süßes oder Saures' })).toBeVisible();
});

test('„Ausschalten" in der Blase schaltet ab und merkt es sich', async ({ page }) => {
	await am(page, '2026-12-12T12:00:00+01:00');
	await planung(page);
	await blase(page).getByRole('button', { name: 'Ausschalten' }).click();
	expect(await saison(page)).toBeNull();
	await expect(blase(page)).toHaveCount(0);
	expect(await page.evaluate(() => localStorage.getItem('convoyplan-saison:advent-2026'))).toBe('aus');
	await page.reload({ waitUntil: 'domcontentloaded' });
	await expect(knopf(page, 'Saison-Design Advent einschalten')).toBeVisible();
	await expect(blase(page)).toHaveCount(0);
});

test('„Nie automatisch" gilt auch für die nächste Saison; der Knopf bleibt', async ({ page }) => {
	await am(page, '2026-12-12T12:00:00+01:00');
	await planung(page);
	await blase(page).getByRole('button', { name: 'Nie automatisch' }).click();
	expect(await saison(page)).toBeNull();

	await am(page, '2026-12-30T12:00:00+01:00');
	await page.reload({ waitUntil: 'domcontentloaded' });
	await expect(knopf(page, 'Saison-Design Winter einschalten')).toBeVisible();
	expect(await saison(page)).toBeNull();
	await expect(blase(page)).toHaveCount(0);

	await knopf(page, 'Saison-Design Winter einschalten').click();
	await page.reload({ waitUntil: 'domcontentloaded' });
	await expect.poll(() => saison(page)).toBe('winter');
});

test('die Wahl gilt für ein Jahr: 2027 ist Halloween wieder an', async ({ page }) => {
	await page.addInitScript(() => localStorage.setItem('convoyplan-saison:halloween-2026', 'aus'));
	await am(page, '2027-10-31T12:00:00+01:00');
	await planung(page);
	await expect.poll(() => saison(page)).toBe('halloween');
	await expect(blase(page)).toBeVisible();
});

test('mit reduzierter Bewegung gibt es Farben, aber keine Partikel', async ({ page }) => {
	await page.emulateMedia({ reducedMotion: 'reduce' });
	await page.addInitScript(() => localStorage.setItem('convoyplan-saison:advent-2026', 'an'));
	await am(page, '2026-12-12T12:00:00+01:00');
	await planung(page);
	await expect.poll(() => saison(page)).toBe('advent');
	await expect(page.locator('.saison-band')).toBeVisible();
	await expect(page.locator('canvas.saison-partikel')).toHaveCount(0);
});

test('der Fahrer-Link bleibt neutral, auch wenn die Saison eingeschaltet ist', async ({ page }) => {
	await page.addInitScript(() => localStorage.setItem('convoyplan-saison:halloween-2026', 'an'));
	await am(page, '2026-10-31T12:00:00+01:00');
	await blockExternal(page);
	await mockTrack(page, { scope: 'driver', fahrzeuge: [fahrzeug()] });
	await page.goto('/track/6dA4KrUG', { waitUntil: 'domcontentloaded' });
	await expect(page.getByRole('combobox', { name: 'Fahrzeug' })).toBeVisible();
	expect(await saison(page)).toBeNull();
	await expect(page.locator('.saison-band')).toHaveCount(0);
	await expect(page.locator('canvas.saison-partikel')).toHaveCount(0);
	await expect(knopf(page)).toHaveCount(0);
});

test('im Org-Admin steht der Knopf in der Kopfzeile, und die Blase sagt das', async ({ page }) => {
	await am(page, '2026-12-24T12:00:00+01:00');
	await orgAdmin(page);
	await expect(blase(page)).toContainText('oben rechts in der Kopfzeile');
	await knopf(page, 'Saison-Design Advent ausschalten').click();
	expect(await saison(page)).toBeNull();
	expect(await page.evaluate(() => localStorage.getItem('convoyplan-saison:advent-2026'))).toBe('aus');
});

test('der Konami-Code schaltet ebenfalls um', async ({ page }) => {
	await page.addInitScript(() => localStorage.setItem('convoyplan-saison:april-2026', 'aus'));
	await am(page, '2026-04-01T09:00:00+02:00');
	await planung(page);
	await page.locator('body').click({ position: { x: 5, y: 5 } }).catch(() => {});
	for (const taste of ['ArrowUp', 'ArrowUp', 'ArrowUp', 'ArrowDown', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'ArrowLeft', 'ArrowRight', 'b', 'a']) {
		await page.keyboard.press(taste);
	}
	expect(await saison(page)).toBe('april');
	await expect(page.getByRole('status')).toContainText('Sylt');
	await expect(page.getByRole('status')).toContainText('April, April', { timeout: 6000 });
});

test('?saison= zeigt ein Design außerhalb seines Fensters, zum Ansehen', async ({ page }) => {
	await am(page, '2026-10-29T12:00:00+01:00');
	await planung(page);
	await page.goto(page.url() + '?saison=ostern', { waitUntil: 'domcontentloaded' });
	await expect.poll(() => saison(page)).toBe('ostern');
	await knopf(page, 'Saison-Design Ostern ausschalten').click();
	expect(await saison(page)).toBeNull();
});

const KARTE = '/track/Qat9zBYn/karte';

async function karte(page: Page, adresse: string) {
	await blockExternal(page);
	await page.routeWebSocket('**/api/ws/track/**', () => {});
	await page.route('**/api/track/*', (route) =>
		route.fulfill({
			json: {
				...trackPayload('track', [fahrzeug({ id: 'v1' })], [position('v1')]),
				geojson: { type: 'LineString', coordinates: [[13.4, 52.5], [13.5, 52.6]] },
			},
		}),
	);
	await page.goto(adresse, { waitUntil: 'domcontentloaded' });
	await expect(page.getByRole('button', { name: 'Ganze Route' })).toBeVisible();
}

test('Kartenansicht als Zuschauer-Bildschirm: ?saison=<id> zeigt Farben, Band und Partikel, sonst nichts', async ({ page }) => {
	await am(page, '2026-12-15T18:00:00+01:00');
	await karte(page, `${KARTE}?saison=advent`);
	await expect.poll(() => saison(page)).toBe('advent');
	await expect(page.locator('.saison-band')).toBeVisible();
	await expect(page.locator('canvas.saison-partikel[data-art="schnee"]')).toBeAttached();
	// Nichts zum Bedienen: keine Blase, kein Knopf, kein Türchen.
	await expect(blase(page)).toHaveCount(0);
	await expect(knopf(page)).toHaveCount(0);
	await expect(page.locator('[class^="advent-"]')).toHaveCount(0);
});

test('Kartenansicht: ?saison=auto nimmt die laufende Saison, außerhalb keine', async ({ page }) => {
	await am(page, '2026-10-31T18:00:00+01:00');
	await karte(page, `${KARTE}?saison=auto`);
	await expect.poll(() => saison(page)).toBe('halloween');
	// Keine Geisterjagd und keine Spinne am Bildschirm.
	await expect(page.locator('.saison-spinne')).toHaveCount(0);

	await am(page, '2026-10-29T12:00:00+01:00');
	await page.reload({ waitUntil: 'domcontentloaded' });
	await expect(page.getByRole('button', { name: 'Ganze Route' })).toBeVisible();
	expect(await saison(page)).toBeNull();
});

test('Kartenansicht bleibt neutral ohne Parameter, und mit ?fahrzeug= (Begleit-App) auch mit', async ({ page }) => {
	// Von selbst an und ausdrücklich eingeschaltet — zählt hier beides nicht.
	await page.addInitScript(() => localStorage.setItem('convoyplan-saison:advent-2026', 'an'));
	await am(page, '2026-12-15T18:00:00+01:00');
	await karte(page, KARTE);
	expect(await saison(page)).toBeNull();
	await expect(page.locator('.saison-band')).toHaveCount(0);

	await page.goto(`${KARTE}?fahrzeug=v1&saison=advent`, { waitUntil: 'domcontentloaded' });
	await expect(page.getByRole('button', { name: 'Ganze Route' })).toBeVisible();
	expect(await saison(page)).toBeNull();
	await expect(page.locator('canvas.saison-partikel')).toHaveCount(0);
});

test('?saison= am Fahrer-Link bleibt wirkungslos', async ({ page }) => {
	await am(page, '2026-12-15T18:00:00+01:00');
	await blockExternal(page);
	await mockTrack(page, { scope: 'driver', fahrzeuge: [fahrzeug()] });
	await page.goto('/track/6dA4KrUG?saison=advent', { waitUntil: 'domcontentloaded' });
	await expect(page.getByRole('combobox', { name: 'Fahrzeug' })).toBeVisible();
	expect(await saison(page)).toBeNull();
	await expect(page.locator('.saison-band')).toHaveCount(0);
});
