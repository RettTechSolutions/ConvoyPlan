import { test, expect, type Page } from '@playwright/test';

// Lkw-Verbote und Zufahrtsbeschränkungen in der Planungsansicht. Gemieden hat
// das Routing sie schon (Backend: services/durchfahrtsverbote.py); was hier
// steht, ließ sich nicht umfahren. Gemeldet war eine Sammeltour mit einem
// 12-Tonner über die TÖL 5 (hgv=no) und durch Anliegerstraßen. Die Zusagen:
//  - jede Stelle, durch die die Route trotzdem führt, steht mit Kilometer,
//    Art der Beschränkung und Länge da, und der Block ist aufgeklappt und rot;
//  - ein Lkw-Verbot, das für den Verband nicht gilt (bis 3,5 t), steht nicht da —
//    eine Anliegerstraße schon, die gilt für jeden;
//  - ohne Fahrzeuggewicht sagt der Block, dass Lkw-Verbote nicht gemieden wurden;
//  - „nicht ermittelt" zeigt nichts — „kein Verbot" wäre eine Behauptung;
//  - der Kilometer holt die Stelle auf die Karte.

const HUELLE = 'http://localhost:4174';
const block = (page: Page) => page.getByRole('region', { name: 'Lkw-Verbote und Zufahrtsbeschränkungen' });
const eintraege = (page: Page) =>
	block(page).getByRole('list', { name: 'Lkw-Verbote und Zufahrtsbeschränkungen an der Route' }).getByRole('listitem');

async function oeffnen(page: Page, fall: string) {
	await page.goto(`${HUELLE}/?k=verbote&fall=${fall}`);
	await expect(page.getByText('Route berechnet.')).toBeVisible();
}

test('jede Stelle steht mit Kilometer, Art und Länge da', async ({ page }) => {
	await oeffnen(page, 'lkw');
	await expect(block(page).locator('summary')).toContainText('2 Stellen');
	await expect(eintraege(page)).toHaveCount(2);
	await expect(eintraege(page).nth(0)).toContainText('km 35,6');
	await expect(eintraege(page).nth(0)).toContainText('Nur Anlieger');
	await expect(eintraege(page).nth(1)).toContainText('km 112,3');
	await expect(eintraege(page).nth(1)).toContainText('Lkw-Verbot');
	await expect(eintraege(page).nth(1)).toContainText('1,4 km');
});

test('eine betroffene Stelle färbt den Block', async ({ page }) => {
	await oeffnen(page, 'lkw');
	const rot = await block(page).evaluate((el) => getComputedStyle(el).borderTopColor);
	await oeffnen(page, 'leer');
	const grau = await block(page).evaluate((el) => getComputedStyle(el).borderTopColor);
	expect(rot).not.toBe(grau);
});

test('bis 3,5 t gilt das Lkw-Verbot nicht, die Anliegerstraße schon', async ({ page }) => {
	await oeffnen(page, 'mtw');
	await expect(block(page)).toContainText('Alle Fahrzeuge bis 3,5 t – Lkw-Verbote gelten nicht.');
	await expect(eintraege(page)).toHaveCount(1);
	await expect(eintraege(page).first()).toContainText('Nur Anlieger');
});

test('ohne Fahrzeuggewicht wird nichts als unbedenklich gezeigt', async ({ page }) => {
	await oeffnen(page, 'ohne_gewicht');
	await expect(block(page)).toContainText('Kein Fahrzeuggewicht erfasst – die Route meidet Lkw-Verbote deshalb nicht.');
	await expect(eintraege(page).first()).toContainText('Gewicht fehlt');
});

test('ohne Beschränkung auf der Strecke: eingeklappt, der Befund steht in der Kopfzeile', async ({ page }) => {
	await oeffnen(page, 'leer');
	const kopf = block(page).locator('summary');
	await expect(kopf).toContainText('✓ frei');
	const text = block(page).getByText('Kein Lkw-Verbot und keine Zufahrtsbeschränkung auf der Strecke.');
	await expect(text).toBeHidden();
	await kopf.click();
	await expect(text).toBeVisible();
});

test('nicht ermittelt zeigt keinen Block', async ({ page }) => {
	await oeffnen(page, 'alt');
	await expect(block(page)).toHaveCount(0);
});

test('der Kilometer zeigt die Stelle auf der Karte', async ({ page }) => {
	await oeffnen(page, 'lkw');
	await eintraege(page).nth(1).getByRole('button', { name: 'km 112,3 auf der Karte zeigen' }).click();
	await expect(page.getByText('Gezeigt: 48.123, 11.200')).toBeVisible();
});
