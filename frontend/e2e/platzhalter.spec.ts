import { test, expect, type Locator, type Page } from '@playwright/test';
import { planung, tab } from './kontextmenue-attrappe';
import { zuSchwach } from './kontrast';

// Beispiele in leeren Feldern der weißen Dialoge sind als Beispiel zu erkennen: Sie bleiben
// lesbar (4,5:1), heben sich aber deutlich von einer Eingabe ab. Mit 72 % der fast schwarzen
// Feldschrift sah „z. B. GW-L 1" aus wie ein ausgefüllter Name.

/** Kontrast zwischen eingegebener Schrift und Platzhalter, je Feld mit Platzhalter. */
const abstand = (dialog: Locator) =>
	dialog.locator('input[placeholder], textarea[placeholder]').evaluateAll((felder) => {
		const ctx = document.createElement('canvas').getContext('2d', { willReadFrequently: true })!;
		const hell = (grund: string, farbe: string) => {
			for (const f of [grund, farbe]) { ctx.fillStyle = f; ctx.fillRect(0, 0, 1, 1); }
			const [r, g, b] = [...ctx.getImageData(0, 0, 1, 1).data].map((x) => (x / 255 <= 0.04045 ? x / 255 / 12.92 : ((x / 255 + 0.055) / 1.055) ** 2.4));
			return 0.2126 * r + 0.7152 * g + 0.0722 * b;
		};
		return felder.map((f) => {
			const { color, backgroundColor } = getComputedStyle(f);
			const [a, b] = [hell(backgroundColor, color), hell(backgroundColor, getComputedStyle(f, '::placeholder').color)].sort((x, y) => y - x);
			return (a + 0.05) / (b + 0.05);
		});
	});

const DIALOGE: [string, string, (page: Page) => Promise<void>][] = [
	['Neues Fahrzeug', '[role=dialog]', async (page) => {
		await tab(page, 'Fahrzeuge').click();
		await page.locator('.section', { hasText: 'Meine Fahrzeuge' }).getByRole('button', { name: '+ Neu' }).click();
	}],
	['Neuer Marschverband', '.modal', async (page) => {
		await page.getByRole('button', { name: '+ Neu' }).first().click();
	}],
	['Marschbefehl', '.befehl-modal', async (page) => {
		await tab(page, 'Export').click();
		await page.getByRole('button', { name: '📋 Marschbefehl' }).click();
	}],
	['Teilen', '.sl-modal', async (page) => {
		await tab(page, 'Export').click();
		await page.getByRole('button', { name: /Öffentlich teilen/ }).click();
		await page.locator('input[name=pwmode][value=set]').check();
	}],
];

for (const [name, auswahl, oeffnen] of DIALOGE) {
	test(`${name}: Platzhalter sehen nicht aus wie Eingaben`, async ({ page }) => {
		await planung(page);
		await oeffnen(page);
		const dialog = page.locator(auswahl).last();
		await expect(dialog).toBeVisible();
		const werte = await abstand(dialog);
		expect(werte.length).toBeGreaterThan(0);
		for (const w of werte) expect(w).toBeGreaterThan(3);
		const { schwach } = await zuSchwach(page, 'input[placeholder], textarea[placeholder]');
		expect(schwach).toEqual([]);
	});
}
