import { expect, test } from '@playwright/test';
import { blockExternal } from './fixtures';

/**
 * „Aktive Nutzer" im Systemstatus der Planung.
 *
 * Gezählt wird je Organisation (Backend: `api/routes/users.py`). In einer
 * Demo-Sitzung ist das immer genau der Interessent selbst — die Zahl sagt
 * dort nichts, also steht sie nicht da. Die Zusage, die man dem Bild nicht
 * ansieht: ausgeblendet heißt auch **nicht verbunden**, die Demo öffnet den
 * Zählstrom gar nicht erst.
 *
 * Hülle `?k=infopill`, gestellter Strom meldet 3; geöffnete Ströme stehen in
 * `window.__nutzerStroeme`.
 */

const HUELLE = 'http://localhost:4174/?k=infopill';

function stroeme(page: import('@playwright/test').Page) {
	return page.evaluate(() => (window as unknown as { __nutzerStroeme?: number }).__nutzerStroeme ?? 0);
}

test.beforeEach(async ({ page }) => {
	await blockExternal(page);
});

test('außerhalb der Demo: Zahl im Knopf und im aufgeklappten Status', async ({ page }) => {
	await page.goto(HUELLE);
	const knopf = page.locator('.pill');
	await expect(knopf.locator('.pill-users')).toHaveText('👥 3');
	await knopf.click();
	await expect(page.getByText('Aktive Nutzer')).toBeVisible();
	await expect(page.getByText('in eurer Organisation online')).toBeVisible();
	expect(await stroeme(page)).toBe(1);
});

test('in der Demo: kein Nutzerblock und keine Verbindung', async ({ page }) => {
	await page.goto(`${HUELLE}&demo=1`);
	const knopf = page.locator('.pill');
	await expect(knopf).toBeVisible();
	await expect(knopf.locator('.pill-users')).toHaveCount(0);
	await knopf.click();
	// Der aufgeklappte Status ist da, nur der Nutzerblock fehlt.
	await expect(page.getByText('Dienste')).toBeVisible();
	await expect(page.getByText('Aktive Nutzer')).toHaveCount(0);
	expect(await stroeme(page)).toBe(0);
});
