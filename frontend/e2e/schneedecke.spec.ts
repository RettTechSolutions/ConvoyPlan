import { test, expect, type Locator, type Page } from '@playwright/test';
import { planung } from './kontextmenue-attrappe';

/**
 * Bei Schneefall (Advent, Winter) bleibt Schnee auf waagrechten Kanten liegen.
 * Geprüft wird an den Bildpunkten der Leinwand: über der Oberkante eines Feldes
 * liegt eine geschlossene Decke, die beim Scrollen am Element bleibt, unter einem
 * Dialog verschwindet, und das Feld darunter bleibt bedienbar.
 */
test.use({ storageState: { cookies: [], origins: [] } });

/** Anteil der Breite, auf dem `ueber` px über der Oberkante Schnee liegt. */
async function bedeckt(ziel: Locator, ueber = 1): Promise<number> {
	return ziel.evaluate((el, ueber) => {
		const leinwand = document.querySelector<HTMLCanvasElement>('canvas.saison-partikel');
		if (!leinwand) return -1;
		const r = el.getBoundingClientRect();
		const f = leinwand.width / window.innerWidth;
		const breite = Math.round((r.width - 24) * f);
		const bild = leinwand.getContext('2d')!.getImageData(Math.round((r.left + 12) * f), Math.round((r.top - ueber) * f), breite, 1).data;
		let voll = 0;
		for (let i = 3; i < bild.length; i += 4) if (bild[i] > 150) voll++;
		return voll / breite;
	}, ueber);
}

const spulen = (page: Page, minuten: number) =>
	page.evaluate((m) => ((window as unknown as { vorspulen: number }).vorspulen += m * 60_000), minuten);

async function winter(page: Page) {
	// Vorspulen: Die Partikel rechnen mit dem Zeitstempel des Bildes.
	await page.addInitScript(() => {
		const echt = window.requestAnimationFrame.bind(window);
		const w = window as unknown as { vorspulen: number };
		w.vorspulen = 0;
		window.requestAnimationFrame = (f) => echt((t) => f(t + w.vorspulen));
	});
	await planung(page);
	await page.goto(`${page.url()}?saison=winter`, { waitUntil: 'domcontentloaded' });
	await expect(page.locator('canvas.saison-partikel[data-art="schnee"]')).toBeAttached();
	return page.locator('.convoy-selector select');
}

test('auf einer waagrechten Kante wächst eine Schneedecke, das Feld bleibt bedienbar', async ({ page }) => {
	const auswahl = await winter(page);
	await page.waitForTimeout(1000);
	await spulen(page, 5);
	await expect.poll(() => bedeckt(auswahl), { timeout: 5_000 }).toBeGreaterThan(0.95);
	await auswahl.click({ trial: true });
});

test('unter einem Dialog liegt kein Schnee, und der frische Dialog ist noch schneefrei', async ({ page }) => {
	const auswahl = await winter(page);
	await page.waitForTimeout(1000);
	await spulen(page, 5);
	await expect.poll(() => bedeckt(auswahl), { timeout: 5_000 }).toBeGreaterThan(0.95);
	await page.evaluate(() => {
		const d = document.createElement('div');
		d.id = 'decke-test';
		d.style.cssText = 'position:fixed;inset:0;z-index:9100;background:#000';
		d.innerHTML = '<div style="position:absolute;left:300px;top:300px;width:300px;height:200px;background:#fff"></div>';
		document.body.append(d);
	});
	await expect.poll(() => bedeckt(auswahl), { timeout: 5_000 }).toBeLessThan(0.2);
	expect(await bedeckt(page.locator('#decke-test > div'), 5)).toBeLessThan(0.2);
});

test('die Decke wandert beim Scrollen mit ihrem Element', async ({ page }) => {
	await winter(page);
	await page.evaluate(() => {
		const d = document.createElement('div');
		d.id = 'rolle';
		d.style.cssText = 'position:fixed;left:400px;top:100px;width:400px;height:400px;overflow:auto;z-index:1500;background:#123';
		d.innerHTML = '<div style="height:200px"></div><div id="karte" style="margin:0 40px;height:120px;background:#345"></div><div style="height:900px"></div>';
		document.body.append(d);
	});
	const karte = page.locator('#karte');
	await page.waitForTimeout(1000);
	await spulen(page, 5);
	await expect.poll(() => bedeckt(karte), { timeout: 5_000 }).toBeGreaterThan(0.95);
	await page.locator('#rolle').evaluate((el) => (el.scrollTop = 120));
	await expect.poll(() => bedeckt(karte), { timeout: 1_000 }).toBeGreaterThan(0.95);
	// Aus dem Rollbereich hinausgescrollt: nichts bleibt in der Luft hängen.
	await page.locator('#rolle').evaluate((el) => (el.scrollTop = 230));
	await expect.poll(() => bedeckt(karte), { timeout: 3_000 }).toBeLessThan(0.2);
});

test('mit der Zeit wird die Decke höher, aber nicht beliebig', async ({ page }) => {
	await winter(page);
	await page.evaluate(() => {
		const d = document.createElement('div');
		d.id = 'karte';
		d.style.cssText = 'position:fixed;left:400px;top:200px;width:400px;height:300px;z-index:1500;background:#345';
		document.body.append(d);
	});
	/** Mittlere Höhe der Schneedecke in px. */
	const hoehe = () =>
		page.evaluate(() => {
			const c = document.querySelector<HTMLCanvasElement>('canvas.saison-partikel')!;
			const f = c.width / window.innerWidth;
			const b = c.getContext('2d')!.getImageData(420 * f, 160 * f, 360 * f, 40 * f);
			let voll = 0;
			for (let i = 3; i < b.data.length; i += 4) if (b.data[i] > 150) voll++;
			return voll / b.width / f;
		});
	await page.waitForTimeout(1000);
	await spulen(page, 1);
	await expect.poll(hoehe).toBeGreaterThan(5);
	const nachEinerMinute = await hoehe();
	await spulen(page, 9);
	await expect.poll(hoehe).toBeGreaterThan(nachEinerMinute + 3);
	await spulen(page, 600);
	await page.waitForTimeout(300);
	expect(await hoehe()).toBeLessThan(23);
});
