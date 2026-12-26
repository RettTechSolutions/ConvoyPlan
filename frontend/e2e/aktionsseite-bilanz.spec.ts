import { test, expect, type Page } from '@playwright/test';

import { zuSchwach } from './kontrast';

// Bilanz einer Aktionsseite (Spec 2026-12-26). Zusagen, die man einem
// Bildschirmfoto nicht ansieht:
//
// - Veröffentlicht wird nur, was der Admin auf dem Schirm hatte und nach einer
//   Rückfrage bestätigt — auch die Fotos, die er abgewählt hat, fehlen.
// - Die Rückfrage sagt, wenn „Gültig bis" die Bilanz bald wieder verschwinden lässt.
// - Solange ein Konvoi fährt, lässt sich nichts veröffentlichen, und der Grund steht da.
//
// Gemountet in der Hülle (`e2e/harness/`, `?k=aktion`), `$lib/api` gestubbt.

const HUELLE = 'http://localhost:4174/?k=aktion&mit_seite=1';

async function oeffnen(page: Page, mehr = '') {
	await page.goto(HUELLE + mehr);
	const bilanz = page.getByTestId('bilanz');
	await bilanz.locator('summary').click();
	await expect(bilanz.getByLabel('Kilometer').first()).toBeVisible();
	return bilanz;
}

const aufrufe = (page: Page) => page.evaluate(() => window.__bilanzAufrufe ?? []);

test('geladen wird erst beim Aufklappen', async ({ page }) => {
	await page.goto(HUELLE);
	await expect(page.getByTestId('bilanz')).toBeVisible();
	expect(await aufrufe(page)).toEqual([]);
	await page.getByTestId('bilanz').locator('summary').click();
	await expect.poll(() => aufrufe(page)).toEqual([['bilanz', 'a-1']]);
});

test('veröffentlicht genau, was auf dem Schirm steht', async ({ page }) => {
	const fragen: string[] = [];
	page.on('dialog', (d) => {
		fragen.push(d.message());
		void d.accept();
	});
	const bilanz = await oeffnen(page);
	const bosnien = bilanz.getByRole('group', { name: 'Konvoi Bosnien' });
	await expect(bosnien).toContainText('aus dem Positionsverlauf');
	await bosnien.getByLabel('Kilometer').fill('1400');
	await bosnien.getByLabel('Länder').fill('Österreich, Slowenien ,, Kroatien');
	await bilanz.getByLabel('Tage').fill('7');
	await bilanz.getByLabel('Dank').fill('Danke an alle!');
	await bilanz.getByRole('button', { name: 'Zahl hinzufügen' }).click();
	await bilanz.getByLabel('Wert').fill('68.000');
	await bilanz.getByLabel('Bezeichnung').fill('Päckchen');
	await bilanz.getByRole('checkbox', { name: /Grenze geschafft/ }).uncheck();
	// 1400 × 12 + 1000 × 3
	await expect(bilanz.getByTestId('bilanz-summe')).toContainText('rund 19.800 km');
	await expect(bilanz.getByTestId('bilanz-summe')).toContainText('15 Lkw');

	await bilanz.getByRole('button', { name: 'Bilanz veröffentlichen' }).click();
	await expect(bilanz.locator('summary')).toContainText('veröffentlicht');
	expect(fragen).toHaveLength(1);
	expect((await aufrufe(page)).at(-1)).toEqual(['bilanzFreigeben', 'a-1', {
		dank: 'Danke an alle!',
		zahlen: [{ wert: '68.000', bezeichnung: 'Päckchen' }],
		tage: 7,
		konvois: [
			{ convoy_id: 'c-bih', km: 1400, laender: ['Österreich', 'Slowenien', 'Kroatien'] },
			{ convoy_id: 'c-rou', km: 1000, laender: ['Österreich', 'Ungarn', 'Rumänien'] },
		],
		beitraege: ['b-uebergabe'],
	}]);
});

test('ohne Bestätigung geht nichts hinaus', async ({ page }) => {
	page.on('dialog', (d) => d.dismiss());
	const bilanz = await oeffnen(page);
	await bilanz.getByRole('button', { name: 'Bilanz veröffentlichen' }).click();
	expect(await aufrufe(page)).toEqual([['bilanz', 'a-1']]);
});

test('die Rückfrage nennt das Ende der Seite', async ({ page }) => {
	let frage = '';
	page.on('dialog', (d) => {
		frage = d.message();
		void d.dismiss();
	});
	const bilanz = await oeffnen(page, '&bilanz_ende=1');
	await bilanz.getByRole('button', { name: 'Bilanz veröffentlichen' }).click();
	expect(frage).toContain('Die Seite endet am 10.1.2027. Danach ist auch die Bilanz weg.');
});

test('gesperrt, solange ein Konvoi fährt, mit Grund', async ({ page }) => {
	const bilanz = await oeffnen(page, '&bilanz_sperre=1');
	await expect(bilanz.getByRole('button', { name: 'Bilanz veröffentlichen' })).toBeDisabled();
	await expect(bilanz).toContainText('Noch nicht abgeschlossen: Konvoi Bosnien.');
});

test('scheitert die Freigabe, bleiben die Eingaben und der Grund steht da', async ({ page }) => {
	page.on('dialog', (d) => d.accept());
	const bilanz = await oeffnen(page, '&bilanz_fehler=1');
	await bilanz.getByLabel('Dank').fill('Danke!');
	await bilanz.getByRole('button', { name: 'Bilanz veröffentlichen' }).click();
	await expect(bilanz.getByRole('alert')).toContainText('Bitte neu laden');
	await expect(bilanz.getByLabel('Dank')).toHaveValue('Danke!');
});

test('zurücknehmen warnt vor verlorener Strecke und führt zurück', async ({ page }) => {
	const fragen: string[] = [];
	page.on('dialog', (d) => {
		fragen.push(d.message());
		void d.accept();
	});
	const bilanz = await oeffnen(page, '&bilanz_frei=1');
	await expect(bilanz.locator('summary')).toContainText('veröffentlicht');
	await expect(bilanz.getByRole('button', { name: 'Änderungen veröffentlichen' })).toBeVisible();
	await bilanz.getByRole('button', { name: 'Bilanz zurücknehmen' }).click();
	expect(fragen[0]).toContain('Strecke');
	expect(fragen[0]).toContain('Fotos');
	await expect(bilanz.getByRole('button', { name: 'Bilanz veröffentlichen' })).toBeVisible();
	await expect(bilanz.locator('summary')).not.toContainText('veröffentlicht');
	expect((await aufrufe(page)).map((a) => a[0])).toEqual(['bilanz', 'bilanzZuruecknehmen', 'bilanz']);
});

test('ein veröffentlichtes Foto abzuwählen warnt, dass es gelöscht werden kann', async ({ page }) => {
	const bilanz = await oeffnen(page, '&bilanz_frei=1');
	const warnung = bilanz.getByText('endgültig gelöscht');
	await expect(warnung).toHaveCount(0);
	await bilanz.getByRole('checkbox', { name: /Grenze geschafft/ }).uncheck();
	await expect(warnung).toBeVisible();
});

test('am Telefon ohne seitliches Scrollen, in beiden Designs lesbar', async ({ page }) => {
	// Erst öffnen: Am Telefon startet die Karte zugeklappt.
	const bilanz = await oeffnen(page, '&bilanz_sperre=1');
	await page.setViewportSize({ width: 390, height: 844 });
	await bilanz.getByRole('button', { name: 'Zahl hinzufügen' }).click();
	expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
	for (const design of ['light', 'dark'] as const) {
		await page.evaluate((d) => document.documentElement.setAttribute('data-theme', d), design);
		expect((await zuSchwach(page, '[data-testid=bilanz] *', true)).schwach).toEqual([]);
	}
});
