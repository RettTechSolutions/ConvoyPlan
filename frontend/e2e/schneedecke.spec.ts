import { test, expect, type Locator, type Page } from '@playwright/test';
import { planung } from './kontextmenue-attrappe';

/**
 * Bei Schneefall (Advent, Winter) bleibt Schnee auf waagrechten Kanten liegen.
 * Geprüft wird an den Bildpunkten der Decke: über der Oberkante eines Feldes liegt
 * eine geschlossene Schicht, die beim Scrollen am Element bleibt, unter einem Dialog
 * verschwindet, und das Feld darunter bleibt bedienbar.
 */
test.use({ storageState: { cookies: [], origins: [] } });

/** Anteil der Breite, auf dem `ueber` px über der Oberkante Schnee liegt. */
async function bedeckt(ziel: Locator, ueber = 1): Promise<number> {
	return ziel.evaluate((el, ueber) => {
		const r = el.getBoundingClientRect();
		for (const c of document.querySelectorAll<HTMLCanvasElement>('.saison-schnee canvas')) {
			const b = c.getBoundingClientRect();
			if (c.style.opacity !== '1' || Math.abs(b.left - r.left) > 1 || b.top > r.top || b.bottom < r.top) continue;
			const f = c.width / b.width;
			const breite = Math.round((r.width - 24) * f);
			const bild = c.getContext('2d')!.getImageData(Math.round(12 * f), Math.round((r.top - ueber - b.top) * f), breite, 1).data;
			let voll = 0;
			for (let i = 3; i < bild.length; i += 4) if (bild[i] > 150) voll++;
			return voll / breite;
		}
		return 0;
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
	// Der Dialog liegt über der Schneeebene: Wo eben noch Schnee war, ist es so schwarz wie daneben.
	const feld = (await auswahl.boundingBox())!;
	const ausschnitt = (y: number) => page.screenshot({ clip: { x: Math.round(feld.x), y, width: 200, height: 12 } });
	expect((await ausschnitt(Math.round(feld.y) - 10)).equals(await ausschnitt(600))).toBe(true);
	expect(await bedeckt(page.locator('#decke-test > div'), 5)).toBeLessThan(0.2);
});

test('beim Scrollen der Seite klebt die Decke an ihrem Element, ohne dass ein Skript nachhilft', async ({ page }) => {
	await winter(page);
	await page.evaluate(() => {
		document.documentElement.style.cssText += ';height:auto;overflow:auto';
		document.body.style.cssText += ';height:auto;overflow:visible';
		const d = document.createElement('div');
		d.id = 'karte';
		d.style.cssText = 'position:absolute;left:400px;top:400px;width:400px;height:300px;background:#345;z-index:1';
		const lang = document.createElement('div');
		lang.style.cssText = 'height:4000px';
		document.body.append(d, lang);
	});
	const karte = page.locator('#karte');
	await page.waitForTimeout(1000);
	await spulen(page, 5);
	await expect.poll(() => bedeckt(karte)).toBeGreaterThan(0.95);
	// Im selben Zug gescrollt und gemessen: kein Bild, kein Scroll-Ereignis dazwischen.
	// Lag der Schnee auf einer fixierten Leinwand, hinkte er am iPhone sichtbar nach.
	const versatz = await karte.evaluate((el) => {
		const decke = [...document.querySelectorAll('.saison-schnee canvas')].find(
			(c) => Math.abs(c.getBoundingClientRect().left - el.getBoundingClientRect().left) < 1 && Math.abs(c.getBoundingClientRect().top - el.getBoundingClientRect().top) < 40,
		)!;
		const abstand = () => decke.getBoundingClientRect().top - el.getBoundingClientRect().top;
		const vorher = abstand();
		window.scrollBy({ top: 250, behavior: 'instant' });
		return { gescrollt: window.scrollY, versatz: abstand() - vorher };
	});
	expect(versatz.gescrollt).toBe(250);
	expect(Math.abs(versatz.versatz)).toBeLessThan(0.5);
	// Und sie bleibt dabei sichtbar.
	await page.waitForTimeout(100);
	expect(await bedeckt(karte)).toBeGreaterThan(0.95);
});

test('in einem inneren Rollbereich verschwindet die Decke beim Scrollen und kommt danach wieder', async ({ page }) => {
	await winter(page);
	await page.evaluate(() => {
		const d = document.createElement('div');
		d.id = 'rolle';
		d.style.cssText = 'position:fixed;left:400px;top:100px;width:400px;height:400px;overflow:auto;z-index:1500;background:#123';
		d.innerHTML = '<div style="height:200px"></div><div id="karte" style="margin:0 40px;height:120px;background:#345"></div><div style="height:900px"></div>';
		document.body.append(d);
	});
	const karte = page.locator('#karte');
	const rolle = page.locator('#rolle');
	await page.waitForTimeout(1000);
	await spulen(page, 5);
	await expect.poll(() => bedeckt(karte)).toBeGreaterThan(0.95);
	// Zwei Bilder nach dem Scrollen ist sie ausgeblendet, statt hinterherzurutschen.
	const deckung = await rolle.evaluate(async (el) => {
		const decke = [...document.querySelectorAll<HTMLElement>('.saison-schnee canvas')].find((c) => Math.abs(c.getBoundingClientRect().left - 440) < 1)!;
		el.scrollTop = 120;
		await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
		return decke.style.opacity;
	});
	expect(deckung).toBe('0');
	await expect.poll(() => bedeckt(karte), { timeout: 2_000 }).toBeGreaterThan(0.95);
	// Aus dem Rollbereich hinausgescrollt: nichts bleibt in der Luft hängen.
	await rolle.evaluate((el) => (el.scrollTop = 230));
	await page.waitForTimeout(1500);
	expect(await bedeckt(karte)).toBeLessThan(0.2);
});

test('ausgeschaltet verschwindet auch der liegende Schnee', async ({ page }) => {
	const auswahl = await winter(page);
	await page.waitForTimeout(1000);
	await spulen(page, 5);
	await expect.poll(() => bedeckt(auswahl)).toBeGreaterThan(0.95);
	await page.getByRole('button', { name: 'Saison-Design Winter ausschalten' }).click();
	await expect(page.locator('.saison-schnee')).toHaveCount(0);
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
			const c = [...document.querySelectorAll<HTMLCanvasElement>('.saison-schnee canvas')].find((c) => Math.abs(c.getBoundingClientRect().left - 400) < 1);
			if (!c) return 0;
			const f = c.width / c.getBoundingClientRect().width;
			const b = c.getContext('2d')!.getImageData(20 * f, 0, 360 * f, 26 * f);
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
