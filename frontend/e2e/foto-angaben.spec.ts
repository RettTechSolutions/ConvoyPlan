import { test, expect, type Page } from '@playwright/test';
import { abgelehnt, absenden, datei, foto, galerie, kamera, kennung, oeffnen, roh, stand, TOKEN, vorlageErzeugen } from './foto-attrappe';
import { uebergaengeAbwarten, zuSchwach } from './kontrast';

/**
 * Was die Seite `/foto` aus den Fotos gelesen hat, und was die Fahrerin selbst
 * setzt (Entwurf 2026-12-25). Zusagen:
 *
 * - Vor dem Abschicken ist zu sehen, welche Uhrzeit und ob ein Ort gilt.
 * - Von Hand gesetzt heißt auch so, auf der Seite wie in der Anfrage.
 * - Es gilt, was unter der Nadel liegt; markieren muss niemand.
 * - Die Karte zeigt die Strecke und wo der Konvoi zur Uhrzeit des Fotos war.
 */

test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, timezoneId: 'Europe/Berlin' });
vorlageErzeugen();

const zeit = (page: Page) => page.getByTestId('foto-zeit');
const ort = (page: Page) => page.getByTestId('foto-ort');
const feld = (page: Page) => page.getByLabel('Wann war das?');
const karte = (page: Page) => page.getByRole('dialog', { name: 'Wo war das?' });
const marke = (page: Page) => karte(page).locator('.maplibregl-marker');
const WEG: [number, number][] = [[12, 48], [12.5, 48.1], [13, 48]];
const knopf = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
const kartenknopf = (page: Page) => page.getByRole('button', { name: /^(Karte ansehen|Ort wählen)$/ });
const KEIN_ORT = 'Kein Ort im Foto. Wir nehmen die Stelle, an der der Konvoi zu dieser Zeit war.';

async function zeitSetzen(page: Page, wert: string) {
	await knopf(page, 'Uhrzeit ändern').click();
	await feld(page).fill(wert);
	await knopf(page, 'Übernehmen').click();
}
/** Öffnet die Karte und wartet, bis sie bedienbar ist. */
async function karteOeffnen(page: Page) {
	await kartenknopf(page).click();
	await expect(karte(page).locator('canvas')).toBeVisible();
	await expect(karte(page).getByText('Karte lädt')).toHaveCount(0);
}
/** Tippt neben die Mitte, Angaben in Pixeln. */
async function antippen(page: Page, rechts: number, runter: number) {
	const k = (await karte(page).locator('canvas').boundingBox())!;
	await page.touchscreen.tap(k.x + k.width / 2 + rechts, k.y + k.height / 2 + runter);
}
/** Schiebt die Karte mit dem Finger; die Nadel wandert dabei andersherum. */
async function schieben(page: Page, rechts: number, runter: number) {
	const k = (await karte(page).locator('canvas').boundingBox())!;
	const [x, y] = [k.x + k.width / 2, k.y + k.height / 2];
	await page.mouse.move(x, y);
	await page.mouse.down();
	await page.mouse.move(x + rechts / 2, y + runter / 2, { steps: 4 });
	await page.mouse.move(x + rechts, y + runter, { steps: 4 });
	// Stehen bleiben, sonst rollt die Karte nach.
	await page.waitForTimeout(250);
	await page.mouse.up();
}
async function senden(page: Page) {
	await absenden(page).click();
	await expect(stand(page)).toContainText('angekommen');
}

test('Uhrzeit und Ort aus dem Foto stehen da', async ({ page }) => {
	const { uploads } = await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 70, true)]);
	await expect(zeit(page)).toContainText('27.12., 13:50 Uhr · aus dem Foto');
	await expect(ort(page)).toContainText('Ort im Foto gefunden');
	await expect(kartenknopf(page)).toHaveText('Karte ansehen');
	await expect(page.getByRole('button', { name: 'Zurücksetzen' })).toHaveCount(0);
	await expect(page.locator('main')).not.toContainText(/48[.,]5|11[.,]25/);
	await senden(page);
	expect(uploads[0].felder).not.toHaveProperty('zeit_hand');
	expect(uploads[0].felder).not.toHaveProperty('ort_hand');
});

test('fehlt beides, sagt die Seite, was stattdessen gilt', async ({ page }) => {
	await oeffnen(page);
	await galerie(page).setInputFiles([datei('IMG-WA0001.jpg', roh)]);
	await expect(zeit(page)).toContainText('Uhrzeit fehlt. Es gilt der Moment des Abschickens.');
	await expect(ort(page)).toContainText(KEIN_ORT);
	await expect(kartenknopf(page)).toHaveText('Ort wählen');
});

test('Überschrift und Zeile einer Gruppe nennen dieselbe Uhrzeit', async ({ page }) => {
	await oeffnen(page);
	// Es gilt das Foto mit Ort, auch wenn es nicht das erste ist.
	await galerie(page).setInputFiles([foto('a.jpg', 70), foto('b.jpg', 60, true), foto('c.jpg', 300)]);
	await expect(page.getByRole('group').nth(1).locator('legend')).toHaveText('27.12., 14:00 Uhr');
	await expect(zeit(page).nth(1)).toContainText('27.12., 14:00 Uhr · aus dem Foto');
});

test('kommt während der Kartenwahl ein früheres Foto dazu, gilt der Ort für die ganze Gruppe', async ({ page }) => {
	await page.addInitScript(() => {
		const echt = window.createImageBitmap.bind(window);
		const w = Object.assign(window, { anhalten: false, weiter: () => {} });
		window.createImageBitmap = (async (...a: Parameters<typeof echt>) => {
			if (w.anhalten) await new Promise<void>((f) => { w.weiter = f; });
			return echt(...a);
		}) as typeof echt;
	});
	const { uploads } = await oeffnen(page);
	await galerie(page).setInputFiles([foto('b.jpg', 30)]);
	await expect(absenden(page)).toBeEnabled();
	await page.evaluate(() => { Object.assign(window, { anhalten: true }); });
	await galerie(page).setInputFiles([foto('a.jpg', 35)]);
	await expect(page.getByText('Foto 1 von 1 wird vorbereitet')).toBeVisible();
	await karteOeffnen(page);
	await antippen(page, 10, 10);
	await page.evaluate(() => { const w = window as unknown as { anhalten: boolean; weiter: () => void }; w.anhalten = false; w.weiter(); });
	await expect(page.locator('.bilder img')).toHaveCount(2);
	await knopf(page, 'Übernehmen').click();
	await expect(ort(page)).toContainText('Ort von dir gesetzt');
	await expect(kartenknopf(page)).toBeFocused();
	// Hinge er nur am späteren Foto, ginge er mit ihm verloren.
	await page.getByRole('button', { name: 'Foto 2 entfernen' }).click();
	await expect(ort(page)).toContainText('Ort von dir gesetzt');
	await senden(page);
	expect(uploads[0].felder.ort_hand).toBe('1');
});

test('ein Kamerafoto heißt „gerade aufgenommen“, ein altes auch über diesen Knopf nicht', async ({ page }) => {
	await oeffnen(page);
	await kamera(page).setInputFiles([datei('image.jpg', roh)]);
	await expect(zeit(page)).toContainText('27.12., 15:00 Uhr · gerade aufgenommen');
	await expect(ort(page)).toContainText(KEIN_ORT);
	await page.getByRole('button', { name: 'Foto 1 entfernen' }).click();
	// Manche Telefone öffnen trotz `capture` die Galerie.
	await kamera(page).setInputFiles([foto('alt.jpg', 90)]);
	await expect(zeit(page)).toContainText('13:30 Uhr · aus dem Foto');
});

test('Uhrzeit setzen: als Moment, der beim Warten weiter altert, und zurück zum Foto', async ({ page }) => {
	const { uploads } = await oeffnen(page, { antwort: (nr) => (nr === 0 ? 'kein Netz' : { status: 201, json: { bilder: 1 } }) });
	await galerie(page).setInputFiles([foto('a.jpg', 70)]);
	await knopf(page, 'Uhrzeit ändern').click();
	await expect(feld(page)).toBeFocused();
	await expect(feld(page)).toHaveValue('2026-12-27T13:50');
	await feld(page).fill('2026-12-27T12:00');
	// Offen geblieben ginge die Änderung beim Abschicken still verloren.
	await expect(absenden(page)).toBeDisabled();
	await expect(page.getByText('Erst die Uhrzeit übernehmen oder abbrechen.')).toBeVisible();
	await knopf(page, 'Übernehmen').click();
	await expect(zeit(page)).toContainText('27.12., 12:00 Uhr · von dir gesetzt');
	await expect(knopf(page, 'Uhrzeit ändern')).toBeFocused();

	await knopf(page, 'Uhrzeit zurücksetzen').click();
	await expect(zeit(page)).toContainText('13:50 Uhr · aus dem Foto');
	await zeitSetzen(page, '2026-12-27T12:00');
	await absenden(page).click();
	await expect(stand(page)).toContainText('Kein Netz');
	await page.clock.runFor(5_000);
	await expect(stand(page)).toContainText('1 Foto angekommen');
	const alter = uploads.map((u) => Number(u.felder.alter_s));
	expect(alter[0]).toBeGreaterThanOrEqual(3 * 3600);
	expect(alter[0]).toBeLessThan(3 * 3600 + 60);
	expect(alter[1] - alter[0]).toBeGreaterThanOrEqual(5);
	expect(uploads.map((u) => u.felder.zeit_hand)).toEqual(['1', '1']);
	expect(uploads[1].felder).not.toHaveProperty('ort_hand');
	expect(kennung(uploads[1])).toBe(kennung(uploads[0]));
});

test('Zukunft, älter als 14 Tage und leer gehen nicht, Abbrechen ändert nichts', async ({ page }) => {
	await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 70)]);
	await knopf(page, 'Uhrzeit ändern').click();
	await expect(feld(page)).toHaveAttribute('max', '2026-12-27T15:00');
	await expect(feld(page)).toHaveAttribute('min', /^2026-12-13T15:0[01]$/);
	// Bleibt das Feld offen, wandern die Grenzen mit.
	await page.clock.runFor(5 * 60_000);
	await expect(feld(page)).toHaveAttribute('max', '2026-12-27T15:05');
	for (const [wert, satz] of [
		['2026-12-27T15:30', 'Das liegt in der Zukunft.'],
		['2026-12-13T14:00', 'Das ist länger als 14 Tage her.'],
		['', 'Bitte Datum und Uhrzeit angeben.'],
	]) {
		await feld(page).fill(wert);
		await knopf(page, 'Übernehmen').click();
		await expect(page.getByRole('alert')).toHaveText(satz);
	}
	await knopf(page, 'Abbrechen').click();
	await expect(feld(page)).toHaveCount(0);
	await expect(zeit(page)).toContainText('13:50 Uhr · aus dem Foto');
	await expect(absenden(page)).toBeEnabled();
});

test('unverändert übernommen bleibt es die Zeit aus dem Foto', async ({ page }) => {
	await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 70)]);
	await knopf(page, 'Uhrzeit ändern').click();
	await knopf(page, 'Übernehmen').click();
	await expect(zeit(page)).toContainText('aus dem Foto');
});

test('Karte schieben und übernehmen, ohne zu markieren; zurücksetzen, abbrechen', async ({ page }) => {
	const { uploads, anfragen } = await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 70, true)]);
	await expect(absenden(page)).toBeEnabled();
	// Ohne Tipp keine Karte: Sie kostet Datenvolumen. Und keine Strecke.
	const kartenteile = () => anfragen.filter((r) => /\/api\/(tiles|foto\/strecke)|maplibre/i.test(r.url()));
	expect(kartenteile()).toEqual([]);

	await karteOeffnen(page);
	await expect.poll(() => kartenteile().length).toBeGreaterThan(0);
	await expect(marke(page)).toHaveText('Ort aus dem Foto');
	await expect(knopf(page, 'Kartenmitte markieren')).toHaveCount(0);
	await schieben(page, 80, -60);
	await knopf(page, 'Abbrechen').click();
	await expect(karte(page)).toHaveCount(0);
	await expect(ort(page)).toContainText('Ort im Foto gefunden');
	await expect(knopf(page, 'Karte ansehen')).toBeFocused();

	await karteOeffnen(page);
	await schieben(page, 80, -60);
	await knopf(page, 'Übernehmen').click();
	await expect(ort(page)).toContainText('Ort von dir gesetzt');
	await knopf(page, 'Ort zurücksetzen').click();
	await expect(ort(page)).toContainText('Ort im Foto gefunden');

	await karteOeffnen(page);
	await schieben(page, 80, -60);
	await knopf(page, 'Übernehmen').click();
	await senden(page);
	const { lat, lon, ort_hand, zeit_hand } = uploads[0].felder;
	expect(ort_hand).toBe('1');
	expect(zeit_hand).toBeUndefined();
	// Links unterhalb des Orts aus dem Foto, aber in der Nähe.
	expect(Number(lon)).toBeLessThan(11.249);
	expect(Number(lon)).toBeGreaterThan(11.2);
	expect(Number(lat)).toBeLessThan(48.4995);
	expect(Number(lat)).toBeGreaterThan(48.45);
});

test('die Spitze der Nadel steht genau in der Mitte der Karte', async ({ page }) => {
	await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 70, true)]);
	await karteOeffnen(page);
	const k = (await karte(page).locator('canvas').boundingBox())!;
	const n = (await karte(page).locator('.nadel').boundingBox())!;
	const m = (await marke(page).boundingBox())!;
	expect(Math.abs(n.x + n.width / 2 - (k.x + k.width / 2))).toBeLessThan(1.5);
	expect(Math.abs(n.y + 41 - (k.y + k.height / 2))).toBeLessThan(1.5);
	// Und damit auf dem Ort aus dem Foto.
	expect(Math.abs(m.x + m.width / 2 - (n.x + n.width / 2))).toBeLessThan(1.5);
	expect(Math.abs(m.y + m.height / 2 - (n.y + 41))).toBeLessThan(1.5);
});

test('ein Tipp rückt die Stelle unter die Nadel', async ({ page }) => {
	const { uploads } = await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 70, true)]);
	await karteOeffnen(page);
	await antippen(page, -80, 60);
	// Sofort, auch wenn die Karte noch rollt.
	await knopf(page, 'Übernehmen').click();
	await senden(page);
	expect(uploads[0].felder.ort_hand).toBe('1');
	expect(Number(uploads[0].felder.lon)).toBeCloseTo(11.25 - 80 * 360 / (512 * 2 ** 13), 4);
	expect(Number(uploads[0].felder.lat)).toBeLessThan(48.4995);
});

test('unverändert übernommen bleibt es der Ort aus dem Foto, Escape bricht ab', async ({ page }) => {
	await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 70, true)]);
	await karteOeffnen(page);
	// Zoomen verschiebt nichts unter der Nadel.
	await page.getByRole('button', { name: 'Vergrößern' }).click();
	await page.waitForTimeout(500);
	const k = (await karte(page).locator('canvas').boundingBox())!;
	await page.mouse.move(k.x + 40, k.y + 40);
	await page.mouse.wheel(0, 200);
	await page.waitForTimeout(500);
	await knopf(page, 'Übernehmen').click();
	await expect(ort(page)).toContainText('Ort im Foto gefunden');
	await karteOeffnen(page);
	await page.keyboard.press('Escape');
	await expect(karte(page)).toHaveCount(0);
});

test('ohne Ort beginnt die Karte dort, wo der Konvoi zur Uhrzeit des Fotos war', async ({ page }) => {
	const { anfragen, uploads } = await oeffnen(page, { strecke: { weg: WEG, hier: [12.5, 48.1] } });
	await galerie(page).setInputFiles([foto('a.jpg', 70)]);
	await expect(absenden(page)).toBeEnabled();
	anfragen.length = 0;
	await karteOeffnen(page);
	await expect(marke(page)).toHaveText('Konvoi am 27.12., 13:50 Uhr');
	const strecke = () => anfragen.filter((r) => r.url().includes('/api/foto/strecke'));
	expect(strecke()).toHaveLength(1);
	const alter = Number(new URL(strecke()[0].url()).searchParams.get('alter_s'));
	expect(alter).toBeGreaterThanOrEqual(70 * 60);
	expect(alter).toBeLessThan(71 * 60);

	// Passt es, ändert sich nichts: Es gilt weiter die Uhrzeit.
	await knopf(page, 'Übernehmen').click();
	await expect(ort(page)).toContainText(KEIN_ORT);

	await karteOeffnen(page);
	await expect(marke(page)).toBeVisible();
	await schieben(page, -60, 0);
	await knopf(page, 'Übernehmen').click();
	await expect(ort(page)).toContainText('Ort von dir gesetzt');
	await senden(page);
	expect(Number(uploads[0].felder.lat)).toBeCloseTo(48.1, 3);
	expect(Number(uploads[0].felder.lon)).toBeGreaterThan(12.505);
	expect(Number(uploads[0].felder.lon)).toBeLessThan(12.52);
	for (const r of anfragen) {
		const url = new URL(r.url());
		if (['blob:', 'data:'].includes(url.protocol)) continue;
		expect(url.origin).toBe('http://localhost:4173');
		expect(url.pathname + url.search).not.toContain(TOKEN);
	}
	expect(new URL(page.url()).hash).toBe(`#${TOKEN}`);
});

test('mit Ort im Foto zeigt nur er den Hinweis, die Karte springt nicht zum Konvoi', async ({ page }) => {
	await oeffnen(page, { strecke: { weg: WEG, hier: [12.5, 48.1] } });
	await galerie(page).setInputFiles([foto('a.jpg', 70, true)]);
	const da = page.waitForResponse(/\/api\/foto\/strecke/);
	await karteOeffnen(page);
	await da;
	await expect(marke(page)).toHaveText(['Ort aus dem Foto']);
	await knopf(page, 'Übernehmen').click();
	await expect(ort(page)).toContainText('Ort im Foto gefunden');
});

test('fehlt die Position zur Uhrzeit, ist die ganze Strecke zu sehen, und zu grob gilt nicht', async ({ page }) => {
	const { uploads } = await oeffnen(page, { strecke: { weg: WEG, hier: null } });
	await galerie(page).setInputFiles([foto('a.jpg', 70)]);
	await karteOeffnen(page);
	await expect(karte(page).getByRole('status')).toContainText('fehlt die Position des Konvois');
	await expect(knopf(page, 'Übernehmen')).toBeDisabled();
	await schieben(page, 30, 0);
	await expect(karte(page).getByRole('status')).toContainText('Zoom näher heran');
	await expect(knopf(page, 'Übernehmen')).toBeDisabled();
	// Ein Tipp aus der Übersicht holt die Stelle gleich näher heran.
	await antippen(page, 0, 0);
	await expect(knopf(page, 'Übernehmen')).toBeEnabled();
	await knopf(page, 'Übernehmen').click();
	await senden(page);
	expect(Number(uploads[0].felder.lon)).toBeGreaterThan(12);
	expect(Number(uploads[0].felder.lon)).toBeLessThan(13);
});

test('auch die Wege der anderen Konvois sind zu sehen, mit Namen', async ({ page }) => {
	const ost: [number, number][] = [[12.5, 48.1], [12.6, 47], [12.7, 46]];
	const { uploads } = await oeffnen(page, {
		strecke: { weg: WEG, hier: null, andere: [{ name: 'Gruppe Ost', color: '#2e7d32', weg: ost }] },
	});
	await galerie(page).setInputFiles([foto('a.jpg', 70)]);
	await karteOeffnen(page);
	await expect(marke(page)).toHaveText('Gruppe Ost');
	// Beide Wege sind eingepasst: Das Ende der Gruppe liegt im Bild und lässt sich antippen.
	const k = (await karte(page).locator('canvas').boundingBox())!;
	const m = (await marke(page).boundingBox())!;
	expect(m.y + 8).toBeLessThan(k.y + k.height);
	await page.touchscreen.tap(m.x + 8, m.y + 8);
	await knopf(page, 'Übernehmen').click();
	await senden(page);
	expect(Number(uploads[0].felder.lat)).toBeCloseTo(46, 1);
	expect(Number(uploads[0].felder.lon)).toBeCloseTo(12.7, 1);
});

test('ohne Netz für die Strecke lässt sich der Ort trotzdem wählen', async ({ page }) => {
	await oeffnen(page, { strecke: 'kein Netz' });
	await galerie(page).setInputFiles([foto('a.jpg', 70)]);
	await karteOeffnen(page);
	await expect(karte(page).getByRole('status')).toContainText('Die Strecke lädt gerade nicht.');
	await antippen(page, 0, 0);
	await knopf(page, 'Übernehmen').click();
	await expect(ort(page)).toContainText('Ort von dir gesetzt');
});

test('eine späte Strecke zieht die Karte nicht weg', async ({ page }) => {
	let da!: (s: { weg: [number, number][]; hier: [number, number] }) => void;
	const { uploads } = await oeffnen(page, { strecke: new Promise((f) => { da = f; }) });
	await galerie(page).setInputFiles([foto('a.jpg', 70)]);
	await karteOeffnen(page);
	await antippen(page, 0, 0);
	da({ weg: WEG, hier: [12.5, 48.1] });
	await expect(marke(page)).toHaveCount(1);
	await knopf(page, 'Übernehmen').click();
	await senden(page);
	expect(Number(uploads[0].felder.lat)).toBeCloseTo(51.1, 0);
});

test('mit der Tastatur: Karte schieben, übernehmen', async ({ page }) => {
	const { uploads } = await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 70, true)]);
	await karteOeffnen(page);
	await karte(page).locator('canvas').focus();
	await page.keyboard.press('ArrowRight');
	await page.clock.runFor(1_000);
	await knopf(page, 'Übernehmen').press('Enter');
	await senden(page);
	expect(Number(uploads[0].felder.lon)).toBeGreaterThan(11.251);
	expect(Number(uploads[0].felder.lat)).toBeCloseTo(48.5, 3);
});

test('der eigene Standort erst auf Knopfdruck', async ({ page, context }) => {
	await context.grantPermissions(['geolocation']);
	await context.setGeolocation({ latitude: 47.25, longitude: 12.75 });
	await page.addInitScript(() => {
		const echt = navigator.geolocation.getCurrentPosition.bind(navigator.geolocation);
		Object.assign(window, { standortFragen: 0 });
		navigator.geolocation.getCurrentPosition = (...a) => { (window as unknown as { standortFragen: number }).standortFragen++; echt(...a); };
	});
	const { uploads } = await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 70)]);
	await karteOeffnen(page);
	expect(await page.evaluate(() => (window as unknown as { standortFragen: number }).standortFragen)).toBe(0);
	await knopf(page, 'Mein Standort').click();
	await expect(karte(page).getByRole('status')).toContainText('Die Nadel steht an deinem Standort.');
	await knopf(page, 'Übernehmen').click();
	await senden(page);
	expect([uploads[0].felder.lat, uploads[0].felder.lon].map(Number)).toEqual([47.25, 12.75]);
});

test('Standort abgelehnt: Hinweis, die Karte bleibt bedienbar', async ({ page }) => {
	await page.addInitScript(() => {
		navigator.geolocation.getCurrentPosition = (_ja, nein) => nein?.({ code: 1, PERMISSION_DENIED: 1 } as GeolocationPositionError);
	});
	await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 70)]);
	await karteOeffnen(page);
	await knopf(page, 'Mein Standort').click();
	await expect(karte(page).getByRole('status')).toContainText('Dein Standort ist nicht freigegeben. Schieb die Karte an die Stelle.');
	await antippen(page, 20, 20);
	await knopf(page, 'Übernehmen').click();
	await expect(ort(page)).toContainText('Ort von dir gesetzt');
});

test('ein später Standort überschreibt nicht, was schon gewählt ist', async ({ page }) => {
	await page.addInitScript(() => {
		navigator.geolocation.getCurrentPosition = (ja) => { Object.assign(window, { ja }); };
	});
	const { uploads } = await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 70)]);
	await karteOeffnen(page);
	await knopf(page, 'Mein Standort').click();
	await antippen(page, 0, 0);
	await page.evaluate(() => (window as unknown as { ja: PositionCallback }).ja({ coords: { latitude: 1, longitude: 2, accuracy: 5 } } as GeolocationPosition));
	await knopf(page, 'Übernehmen').click();
	await senden(page);
	expect(Number(uploads[0].felder.lat)).toBeCloseTo(51.1, 0);
});

test('startet die Karte nicht, sagt die Seite es und bleibt benutzbar', async ({ page }) => {
	await page.addInitScript(() => {
		const echt = HTMLCanvasElement.prototype.getContext;
		HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, art: string, ...rest: unknown[]) {
			return art.startsWith('webgl') ? null : echt.call(this, art as '2d', ...(rest as []));
		} as typeof echt;
	});
	await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 70, true)]);
	await knopf(page, 'Karte ansehen').click();
	await expect(karte(page).getByRole('alert')).toContainText('Die Karte startet auf diesem Telefon nicht.');
	await expect(knopf(page, 'Übernehmen')).toHaveCount(0);
	await knopf(page, 'Schließen').click();
	await expect(ort(page)).toContainText('Ort im Foto gefunden');
	await senden(page);
});

test('lässt sich die Karte nicht laden, sagt die Seite es und bleibt benutzbar', async ({ page }) => {
	await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 70)]);
	await expect(absenden(page)).toBeEnabled();
	await page.route('**/_app/**', (r) => r.abort('internetdisconnected'));
	await kartenknopf(page).click();
	await expect(karte(page).getByRole('alert')).toContainText('Die Karte lässt sich gerade nicht laden.');
	await knopf(page, 'Schließen').click();
	await expect(absenden(page)).toBeEnabled();
	await expect(page.getByRole('img', { name: 'Foto 1' })).toBeVisible();
});

test('gesetzte Angaben gelten je Gruppe und bleiben, wenn Fotos dazukommen oder gehen', async ({ page }) => {
	const { uploads } = await oeffnen(page);
	await galerie(page).setInputFiles([foto('frueh.jpg', 300), foto('spaet.jpg', 30)]);
	const spaet = page.getByRole('group').nth(1);
	await expect(zeit(page)).toHaveCount(2);
	await spaet.getByRole('button', { name: 'Uhrzeit ändern' }).click();
	await feld(page).fill('2026-12-27T11:00');
	await knopf(page, 'Übernehmen').click();
	await spaet.getByRole('button', { name: 'Ort wählen' }).click();
	await expect(karte(page).locator('canvas')).toBeVisible();
	await antippen(page, 10, 10);
	await knopf(page, 'Übernehmen').click();

	// Zu den Fotos von damals, nicht zu denen der gesetzten Zeit.
	await galerie(page).setInputFiles([foto('dazu.jpg', 32)]);
	await expect(page.getByRole('img', { name: /^Foto \d$/ })).toHaveCount(3);
	await expect(zeit(page)).toHaveCount(2);
	await expect(zeit(page).nth(1)).toContainText('27.12., 11:00 Uhr · von dir gesetzt');
	await expect(zeit(page).nth(0)).toContainText('10:00 Uhr · aus dem Foto');
	await expect(ort(page).nth(0)).toContainText(KEIN_ORT);
	// Auch ohne das Foto, an dem sie gesetzt wurden.
	await page.getByRole('button', { name: 'Foto 3 entfernen' }).click();
	await expect(zeit(page).nth(1)).toContainText('von dir gesetzt');
	await expect(ort(page).nth(1)).toContainText('Ort von dir gesetzt');
	await senden(page);
	await expect(stand(page)).toContainText('2 Fotos angekommen');
	expect(uploads.map((u) => [u.felder.zeit_hand, u.felder.ort_hand])).toEqual([[undefined, undefined], ['1', '1']]);
});

test('eine Absage wegen der Zeit lässt sich mit einer neuen Uhrzeit beheben, als neuer Beitrag', async ({ page }) => {
	const { uploads } = await oeffnen(page, {
		antwort: (nr) => (nr === 0 ? abgelehnt(422, 'zeit', 'Das Foto ist von vor der Abfahrt.') : { status: 201, json: { bilder: 1 } }),
	});
	await galerie(page).setInputFiles([foto('a.jpg', 300)]);
	await absenden(page).click();
	await expect(page.getByRole('alert')).toHaveText('Das Foto ist von vor der Abfahrt.');
	await zeitSetzen(page, '2026-12-27T14:00');
	await expect(page.getByRole('alert')).toHaveCount(0);
	await senden(page);
	expect(kennung(uploads[1])).not.toBe(kennung(uploads[0]));
});

test('während des Sendens ist nichts zu ändern', async ({ page }) => {
	await oeffnen(page, { antwort: () => new Promise(() => {}) });
	await galerie(page).setInputFiles([foto('a.jpg', 70)]);
	await absenden(page).click();
	await expect(stand(page)).toContainText('Wird gesendet');
	await expect(zeit(page)).toContainText('13:50 Uhr');
	await expect(knopf(page, 'Uhrzeit ändern')).toHaveCount(0);
	await expect(kartenknopf(page)).toHaveCount(0);
});

for (const breite of [320, 390]) {
	test(`Uhrzeit und Karte passen auf ${breite} px, mit großen Zielen`, async ({ page }) => {
		await page.setViewportSize({ width: breite, height: 568 });
		await oeffnen(page);
		await galerie(page).setInputFiles([foto('a.jpg', 70, true)]);
		await zeitSetzen(page, '2026-12-27T11:00');
		await knopf(page, 'Uhrzeit ändern').click();
		const pruefen = async (auswahl: string) => {
			expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(breite);
			for (const z of await page.locator(auswahl).all()) {
				const k = (await z.boundingBox())!;
				expect(Math.min(k.width, k.height), await z.evaluate((e) => e.outerHTML)).toBeGreaterThanOrEqual(44);
				expect(k.x).toBeGreaterThanOrEqual(0);
				expect(k.x + k.width).toBeLessThanOrEqual(breite);
			}
		};
		await pruefen('main button, main input[type="datetime-local"]');
		expect(await feld(page).evaluate((e) => parseFloat(getComputedStyle(e).fontSize))).toBeGreaterThanOrEqual(16);
		await knopf(page, 'Abbrechen').click();
		await karteOeffnen(page);
		await pruefen('dialog button');
		// Alles ohne Rollen, und von der Karte bleibt genug zum Zielen.
		const b = (await knopf(page, 'Übernehmen').boundingBox())!;
		expect(b.y + b.height).toBeLessThanOrEqual(568);
		expect((await karte(page).locator('canvas').boundingBox())!.height).toBeGreaterThan(200);
	});
}

test('quer gehalten bleibt genug Karte zum Zielen', async ({ page }) => {
	await page.setViewportSize({ width: 667, height: 330 });
	await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 70, true)]);
	await karteOeffnen(page);
	expect((await karte(page).locator('canvas').boundingBox())!.height).toBeGreaterThanOrEqual(180);
	const ziele = await Promise.all((await karte(page).locator('.paar button').all()).map((z) => z.boundingBox()));
	expect(ziele).toHaveLength(3);
	expect(new Set(ziele.map((k) => k!.y)).size).toBe(1);
	for (const k of ziele) {
		expect(k!.height).toBeGreaterThanOrEqual(44);
		expect(k!.y + k!.height).toBeLessThanOrEqual(330);
	}
});

for (const design of ['dark', 'light']) {
	test(`Angaben und Karte sind lesbar, Design ${design}`, async ({ page }) => {
		await page.addInitScript((d) => localStorage.setItem('convoyplan-theme', d), design);
		await oeffnen(page);
		await galerie(page).setInputFiles([foto('a.jpg', 70)]);
		await knopf(page, 'Uhrzeit ändern').click();
		await feld(page).fill('');
		await knopf(page, 'Übernehmen').click();
		await expect(page.getByRole('alert')).toBeVisible();
		const pruefen = async (auswahl: string) => {
			await uebergaengeAbwarten(page);
			const { geprueft, schwach } = await zuSchwach(page, auswahl);
			expect(schwach).toEqual([]);
			expect(geprueft).toBeGreaterThan(4);
		};
		await pruefen('main, main *');
		await knopf(page, 'Abbrechen').click();
		await karteOeffnen(page);
		await pruefen('dialog h2, dialog p, dialog button, .maplibregl-ctrl-attrib-inner');
	});
}
