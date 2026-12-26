import { test, expect, type Page } from '@playwright/test';
import {
	abgelehnt, absenden, datei, foto, galerie, kamera, kennung, mitExif, oeffnen, roh, stand, TOKEN, vor, vorlageErzeugen,
} from './foto-attrappe';
import { uebergaengeAbwarten, zuSchwach } from './kontrast';

/**
 * Der Foto-Link (Entwurf 2026-12-25): Fotos von unterwegs ohne App und Konto.
 * Zusagen, die man der Seite nicht ansieht:
 *
 * - „Angekommen“ steht erst da, wenn der Server es bestätigt hat.
 * - Das Token verlässt den Browser nur im Kopf der Anfrage.
 * - Aus dem Bild gehen Ort und Zeit nicht mit, nur als eigene Felder.
 * - Nach einem Funkloch kommt derselbe Beitrag, kein zweiter.
 *
 * Die Uhr ist gestellt, damit Alter und Wartezeiten nachrechenbar sind.
 */
const MB = 1024 * 1024;

test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, timezoneId: 'Europe/Berlin' });
vorlageErzeugen();

/** Breite und Höhe eines gesendeten JPEG, im Browser gelesen. */
const masse = (page: Page, bild: Buffer) =>
	page.evaluate(async (b64) => {
		const img = new Image();
		img.src = `data:image/jpeg;base64,${b64}`;
		await img.decode();
		return [img.naturalWidth, img.naturalHeight];
	}, bild.toString('base64'));

// ── Zusagen ────────────────────────────────────────────────────────────

test('auswählen, Text schreiben, senden: „angekommen“ erst nach der Antwort', async ({ page }) => {
	let antworten!: (a: { status: number; json: unknown }) => void;
	const { uploads } = await oeffnen(page, { antwort: () => new Promise((r) => { antworten = r; }) });
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Grenzkonvoi 2026');
	await expect(page.getByText('Konvoi Albanien')).toBeVisible();
	await expect(page.getByText('frühestens nach 2 Stunden')).toBeVisible();

	await galerie(page).setInputFiles([foto('a.jpg', 60, true), foto('b.jpg', 58), foto('c.jpg', 57)]);
	await expect(page.getByRole('img', { name: /^Foto \d$/ })).toHaveCount(3);
	await page.getByLabel('Text (optional)').fill('Grenze geschafft ❤️');
	await absenden(page, /^3 Fotos abschicken$/).click();

	await expect(stand(page)).toContainText('Wird gesendet … Seite offen lassen');
	await expect.poll(() => uploads.length).toBe(1);
	await expect(page.getByText('angekommen')).toHaveCount(0);
	antworten({ status: 201, json: { bilder: 3 } });
	await expect(stand(page)).toContainText('3 Fotos angekommen, liegen bei der Presse');

	const { felder, bilder, koepfe } = uploads[0];
	expect(bilder).toHaveLength(3);
	expect(felder).not.toHaveProperty('upload_id');
	expect(koepfe['x-foto-upload']).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
	expect(felder.text).toBe('Grenze geschafft ❤️');
	expect(Number(felder.alter_s)).toBeGreaterThanOrEqual(3600);
	expect(Number(felder.alter_s)).toBeLessThan(3660);
	expect(Number(felder.lat)).toBeCloseTo(48.5, 6);
	expect(Number(felder.lon)).toBeCloseTo(11.25, 6);
	expect(felder).not.toHaveProperty('name');
	expect(koepfe.authorization).toBe(`Bearer ${TOKEN}`);
	expect(koepfe['x-foto-geraet']).toMatch(/^[A-Za-z0-9_-]{43}$/);

	await page.getByRole('button', { name: 'Weitere schicken' }).click();
	await expect(galerie(page)).toBeEnabled();
	await expect(page.getByRole('img', { name: /^Foto \d$/ })).toHaveCount(0);
});

test('das gesendete Bild ist verkleinert, aufrecht und trägt keine Metadaten', async ({ page }) => {
	const { uploads } = await oeffnen(page);
	await galerie(page).setInputFiles([
		datei('quer.jpg', mitExif({ zeit: vor(10), gps: true })),
		datei('hochkant.jpg', mitExif({ zeit: vor(9), drehung: 6 })),
	]);
	await absenden(page).click();
	await expect(stand(page)).toContainText('2 Fotos angekommen');
	for (const bild of uploads[0].bilder) {
		expect(bild.subarray(0, 2).toString('hex')).toBe('ffd8');
		expect(bild.includes('Exif')).toBe(false);
		expect(bild.length).toBeLessThan(MB);
	}
	expect(await masse(page, uploads[0].bilder[0])).toEqual([1600, 800]);
	expect(await masse(page, uploads[0].bilder[1])).toEqual([800, 1600]);
});

test('das Token steht in keiner Adresse und keinem Referer, nichts lädt von außen', async ({ page }) => {
	const { anfragen } = await oeffnen(page);
	const log: string[] = [];
	page.on('console', (m) => log.push(m.text()));
	await galerie(page).setInputFiles([foto('a.jpg', 5)]);
	await absenden(page).click();
	await expect(stand(page)).toContainText('1 Foto angekommen, liegt bei der Presse');
	await page.reload();
	await expect(galerie(page)).toBeEnabled();

	expect(anfragen.length).toBeGreaterThan(5);
	for (const r of anfragen) {
		// Das Fragment der Seite selbst nennt Playwright mit, der Browser schickt es nicht.
		const url = new URL(r.url());
		expect(url.origin === 'http://localhost:4173' || ['data:', 'blob:'].includes(url.protocol), r.url()).toBe(true);
		expect(url.pathname + url.search).not.toContain(TOKEN);
		expect((await r.allHeaders()).referer ?? '').not.toContain(TOKEN);
		if (url.pathname.startsWith('/api/foto')) expect((await r.allHeaders()).cookie).toBeUndefined();
	}
	expect(log.join('\n')).not.toContain(TOKEN);
	const speicher = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]));
	expect(speicher).not.toContain(TOKEN);
	await expect(page.locator('meta[name="robots"]')).toHaveAttribute('content', 'noindex');
	await expect(page.locator('meta[name="referrer"]')).toHaveAttribute('content', 'no-referrer');
});

test('ohne Netz wartet die Seite und sendet danach denselben Beitrag', async ({ page, context }) => {
	const { uploads } = await oeffnen(page, {
		antwort: (nr) => (nr < 2 ? 'kein Netz' : { status: 201, json: { bilder: 1 } }),
	});
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await absenden(page).click();
	await expect(stand(page)).toContainText('Kein Netz. Ich versuche es weiter, Seite offen lassen.');
	expect(uploads).toHaveLength(1);

	// Von selbst nach fünf Sekunden, dann stehen 15 an.
	await page.clock.runFor(5_000);
	await expect.poll(() => uploads.length).toBe(2);
	await expect(page.getByRole('button', { name: 'Jetzt versuchen' })).toBeVisible();
	await page.clock.runFor(10_000);
	expect(uploads).toHaveLength(2);

	// Wieder Netz: sofort, ohne die restliche Wartezeit.
	await context.setOffline(true);
	await context.setOffline(false);
	await expect(stand(page)).toContainText('1 Foto angekommen');
	expect(uploads).toHaveLength(3);
	expect(new Set(uploads.map((u) => kennung(u))).size).toBe(1);
	// Das Alter wächst mit: Sonst läge das Foto um die Wartezeit zu spät.
	expect(Number(uploads[2].felder.alter_s) - Number(uploads[0].felder.alter_s)).toBeGreaterThanOrEqual(15);
});

test('„Jetzt versuchen“ wartet nicht, und ein überlasteter Server heißt nicht „Kein Netz“', async ({ page }) => {
	const { uploads } = await oeffnen(page, {
		antwort: (nr) => [{ status: 503 }, { status: 429, json: { detail: 'Zu viele Anfragen' } }][nr] ?? { status: 201, json: { bilder: 1 } },
	});
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await absenden(page).click();
	await expect(stand(page)).toContainText('Der Server nimmt gerade nichts an. Ich versuche es weiter, Seite offen lassen.');
	await expect(stand(page)).not.toContainText('Kein Netz');
	await page.getByRole('button', { name: 'Jetzt versuchen' }).click();
	await expect.poll(() => uploads.length).toBe(2);
	await page.getByRole('button', { name: 'Jetzt versuchen' }).click();
	await expect(stand(page)).toContainText('1 Foto angekommen');
});

test('eine Antwort, die nicht vom Server der Seite stammt, gilt nicht als angekommen', async ({ page }) => {
	await oeffnen(page, { antwort: () => ({ status: 200, json: 'Bitte im WLAN anmelden' }) });
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await absenden(page).click();
	await expect(stand(page)).toContainText('Ich versuche es weiter');
	await expect(page.getByText('angekommen')).toHaveCount(0);
});

test('Fotos mit großem Abstand gehen als eigene Beiträge, eine Absage trifft nur ihren', async ({ page }) => {
	const satz = 'Deine ersten Fotos liegen bei der Presse. Sobald eins freigegeben ist, kannst du mehr schicken.';
	const { uploads } = await oeffnen(page, {
		antwort: (nr) => (nr === 0 ? { status: 201, json: { bilder: 1 } } : abgelehnt(409, 'geraet_neu', satz)),
	});
	await galerie(page).setInputFiles([foto('spaet.jpg', 30), foto('frueh.jpg', 180), foto('spaet2.jpg', 29)]);
	const texte = page.getByLabel('Text (optional)');
	await expect(texte).toHaveCount(2);
	await texte.nth(0).fill('morgens');
	await texte.nth(1).fill('mittags');
	await absenden(page, /^3 Fotos abschicken$/).click();

	await expect(page.getByRole('alert')).toHaveText(satz);
	await expect(stand(page)).toContainText('1 Foto angekommen, liegt bei der Presse');
	await expect(stand(page)).toContainText('2 Fotos wurden nicht gesendet');
	expect(uploads.map((u) => [u.felder.text, u.bilder.length])).toEqual([['morgens', 1], ['mittags', 2]]);
	expect(kennung(uploads[0])).not.toBe(kennung(uploads[1]));
	// Die Auswahl bleibt samt Text stehen.
	await expect(page.getByRole('img', { name: /^Foto \d$/ })).toHaveCount(2);
	await expect(texte).toHaveValue('mittags');
	await expect(absenden(page, /^2 Fotos abschicken$/)).toBeEnabled();
});

test('ohne Lizenz steht ein Satz für Fahrer da, beim Senden wie beim Öffnen', async ({ page }) => {
	const satz = 'Die Seite nimmt gerade keine Fotos an. Bitte sag deiner Organisation Bescheid.';
	const ohneLizenz = { status: 402, json: { detail: 'Lizenz erforderlich' } };
	const { uploads } = await oeffnen(page, { antwort: () => ohneLizenz });
	await galerie(page).setInputFiles([foto('a.jpg', 100), foto('b.jpg', 10)]);
	await absenden(page).click();
	await expect(page.getByRole('alert')).toHaveText(satz);
	await expect(stand(page)).toHaveText('2 Fotos wurden nicht gesendet.');
	await expect(absenden(page, /^2 Fotos abschicken$/)).toBeEnabled();
	expect(uploads).toHaveLength(1);

	await page.route('**/api/foto', (route) => route.fulfill(ohneLizenz));
	await page.reload();
	await expect(page.getByRole('alert')).toHaveText(satz);
	await expect(page.getByRole('button', { name: 'Jetzt versuchen' })).toBeVisible();
});

test('eine Absage wegen eines Bildes hält die übrigen Beiträge nicht auf', async ({ page }) => {
	const { uploads } = await oeffnen(page, {
		antwort: (nr) => (nr === 0 ? abgelehnt(422, 'zeit', 'Das Foto ist von vor der Abfahrt.') : { status: 201, json: { bilder: 1 } }),
	});
	await galerie(page).setInputFiles([foto('hof.jpg', 300), foto('strecke.jpg', 30)]);
	await absenden(page).click();
	await expect(page.getByRole('alert')).toHaveText('Das Foto ist von vor der Abfahrt.');
	await expect(stand(page)).toContainText('1 Foto angekommen');
	expect(uploads).toHaveLength(2);
	// Das bemängelte Foto lässt sich wegnehmen, die Meldung geht mit.
	await page.getByRole('button', { name: 'Foto 1 entfernen' }).click();
	await expect(page.getByRole('alert')).toHaveCount(0);
	await expect(absenden(page)).toHaveCount(0);
});

test('die Tagesgrenze kommt als 429 und wird nicht wiederholt', async ({ page }) => {
	const satz = 'Für heute sind genug Fotos da. Morgen geht es weiter.';
	const { uploads } = await oeffnen(page, { antwort: () => abgelehnt(429, 'tagesgrenze', satz) });
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await absenden(page).click();
	await expect(page.getByRole('alert')).toHaveText(satz);
	await page.clock.runFor(120_000);
	expect(uploads).toHaveLength(1);
});

test('ein unlesbares Bild von dreien: zwei gehen, das dritte ist benannt', async ({ page }) => {
	const { uploads } = await oeffnen(page);
	await galerie(page).setInputFiles([
		foto('a.jpg', 10), { name: 'IMG_0815.HEIC', mimeType: 'image/heic', buffer: Buffer.from('kein Bild') }, foto('c.jpg', 9),
	]);
	await expect(page.getByTestId('foto-hinweis')).toContainText('Foto 2 von 3 (IMG_0815.HEIC)');
	await absenden(page, /^2 Fotos abschicken$/).click();
	await expect(stand(page)).toContainText('2 Fotos angekommen');
	// Auch danach muss klar sein, dass eins fehlt.
	await expect(page.getByTestId('foto-hinweis')).toContainText('IMG_0815.HEIC');
	expect(uploads[0].bilder).toHaveLength(2);
});

test('wird der Link gesperrt, während die Seite wiederholt, endet die Schleife', async ({ page }) => {
	const { uploads } = await oeffnen(page, { antwort: (nr) => (nr === 0 ? 'kein Netz' : { status: 404, json: { detail: 'Not Found' } }) });
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await absenden(page).click();
	await expect(stand(page)).toContainText('Kein Netz');
	await page.clock.runFor(5_000);
	await expect(page.getByRole('alert')).toContainText('Dieser Link gilt nicht mehr');
	await expect(page.getByRole('alert')).toContainText('1 Foto ist vielleicht nicht angekommen');
	await page.clock.runFor(180_000);
	await page.evaluate(() => window.dispatchEvent(new Event('online')));
	expect(uploads).toHaveLength(2);
	await expect(galerie(page)).toHaveCount(0);
});

test('ein gesperrter Link ohne Versuch davor heißt sicher: nicht gesendet', async ({ page }) => {
	await oeffnen(page, { antwort: () => ({ status: 404, json: {} }) });
	await galerie(page).setInputFiles([foto('a.jpg', 100), foto('b.jpg', 10)]);
	await absenden(page).click();
	await expect(page.getByRole('alert')).toContainText('2 Fotos wurden nicht gesendet');
	await expect(page.getByRole('alert')).not.toContainText('vielleicht');
});

test('nach einer Absage gilt „nicht gesendet“ nur für Fotos, die gesendet werden sollten', async ({ page }) => {
	await oeffnen(page, { antwort: () => abgelehnt(409, 'geraet_neu', 'Deine ersten Fotos liegen bei der Presse.') });
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await absenden(page).click();
	await expect(stand(page)).toHaveText('1 Foto wurde nicht gesendet.');
	await galerie(page).setInputFiles([foto('b.jpg', 9)]);
	await expect(absenden(page, /^2 Fotos abschicken$/)).toBeEnabled();
	await expect(stand(page)).toHaveText('1 Foto wurde nicht gesendet.');
	await page.getByRole('button', { name: 'Foto 1 entfernen' }).click();
	await expect(stand(page)).toHaveText('');
	await page.getByRole('button', { name: 'Foto 1 entfernen' }).click();
	await galerie(page).setInputFiles([foto('c.jpg', 8)]);
	await expect(absenden(page, /^1 Foto abschicken$/)).toBeEnabled();
	await expect(stand(page)).toHaveText('');
});

test('„vielleicht angekommen“ bleibt über einen neuen Anlauf, bis der Server es klärt', async ({ page }) => {
	const antworten = ['kein Netz', { status: 400 }, { status: 404, json: {} }] as const;
	await oeffnen(page, { antwort: (nr) => antworten[nr] });
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await absenden(page).click();
	await page.clock.runFor(5_000);
	await expect(stand(page)).toHaveText('1 Foto ist vielleicht nicht angekommen.');
	await absenden(page).click();
	await expect(page.getByRole('alert')).toContainText('Dieser Link gilt nicht mehr');
	await expect(page.getByRole('alert')).toContainText('1 Foto ist vielleicht nicht angekommen.');
});

for (const geaendert of [false, true]) {
	test(`eine Absage mit Grund klärt nur denselben Beitrag${geaendert ? ', nicht einen geänderten' : ''}`, async ({ page }) => {
		const antworten = ['kein Netz' as const, { status: 400 }, abgelehnt(409, 'link_voll', 'Gerade warten sehr viele Fotos.')];
		const { uploads } = await oeffnen(page, { antwort: (nr) => antworten[nr] });
		await galerie(page).setInputFiles([foto('a.jpg', 10)]);
		await absenden(page).click();
		await page.clock.runFor(5_000);
		await expect(stand(page)).toHaveText('1 Foto ist vielleicht nicht angekommen.');
		if (geaendert) await page.getByLabel('Text (optional)').fill('Rast');
		await absenden(page).click();
		await expect(page.getByRole('alert')).toHaveText('Gerade warten sehr viele Fotos.');
		expect(uploads).toHaveLength(3);
		await expect(stand(page)).toHaveText(geaendert ? '1 Foto ist vielleicht nicht angekommen.' : '1 Foto wurde nicht gesendet.');
	});
}

test('ein zweiter QR-Code verwirft offene Fotos nicht ungefragt', async ({ page }) => {
	await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await expect(absenden(page)).toBeEnabled();
	const fragen: string[] = [];
	let antwort = false;
	page.on('dialog', (d) => { fragen.push(d.type()); return antwort ? d.accept() : d.dismiss(); });
	await page.evaluate(() => { location.hash = 'tok_falsch'; });
	await expect.poll(() => fragen).toEqual(['confirm']);
	await expect(page.getByRole('img', { name: 'Foto 1' })).toBeVisible();
	// Die Adresse gehört wieder zum Link, für den die Fotos gedacht sind.
	expect(new URL(page.url()).hash).toBe(`#${TOKEN}`);
	antwort = true;
	await page.evaluate(() => { location.hash = 'tok_falsch'; });
	await expect(page.getByRole('alert')).toContainText('Dieser Link gilt nicht mehr');
	// Einmal gefragt reicht, der Browser soll nicht noch einmal nachhaken.
	expect(fragen).toEqual(['confirm', 'confirm']);
});

for (const [fall, adresse] of [['ohne Token', '/foto'], ['mit falschem Token', '/foto#tok_falsch']]) {
	test(`${fall}: derselbe Hinweis, keine Anmeldung`, async ({ page }) => {
		await oeffnen(page, { adresse });
		await expect(page.getByRole('alert')).toHaveText('Dieser Link gilt nicht mehr. Bitte bei deiner Organisation einen neuen holen.');
		await page.clock.runFor(4_000);
		expect(new URL(page.url()).pathname).toBe('/foto');
	});
}

test('gesperrter Speicher: Hochladen geht trotzdem', async ({ page }) => {
	await page.addInitScript(() => {
		// So verhält sich Chrome mit gesperrten Websitedaten: Schon der Zugriff wirft.
		Object.defineProperty(window, 'localStorage', { get() { throw new DOMException('gesperrt', 'SecurityError'); } });
	});
	const { uploads } = await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await absenden(page).click();
	await expect(stand(page)).toContainText('1 Foto angekommen');
	expect(uploads[0].koepfe['x-foto-geraet']).toMatch(/^[A-Za-z0-9_-]{43}$/);
});

test('das Gerät bleibt über Neuladen dasselbe', async ({ page }) => {
	const { uploads } = await oeffnen(page);
	for (let i = 0; i < 2; i++) {
		await galerie(page).setInputFiles([foto('a.jpg', 10)]);
		await absenden(page).click();
		await expect(stand(page)).toContainText('angekommen');
		await page.reload();
	}
	expect(uploads[0].koepfe['x-foto-geraet']).toBe(uploads[1].koepfe['x-foto-geraet']);
	expect(kennung(uploads[0])).not.toBe(kennung(uploads[1]));
});

test('31 Fotos: höchstens 30 auf einmal, der Rest ist genannt', async ({ page }) => {
	const { uploads } = await oeffnen(page);
	const viele = Array.from({ length: 31 }, (_, i) => foto(`${i}.jpg`, 60 - i));
	await galerie(page).setInputFiles(viele);
	await expect(page.getByTestId('foto-hinweis')).toContainText('Höchstens 30 auf einmal');
	await expect(page.getByTestId('foto-hinweis')).toContainText('1 Foto ist nicht dabei');
	await absenden(page, /^30 Fotos abschicken$/).click();
	await expect(stand(page)).toContainText('30 Fotos angekommen');
	expect(uploads.map((u) => u.bilder.length)).toEqual([10, 10, 10]);
});

test('ein Foto aus der Kamera ohne Aufnahmezeit gilt als gerade aufgenommen', async ({ page }) => {
	const { uploads } = await oeffnen(page);
	await expect(kamera(page)).toHaveAttribute('capture', 'environment');
	await kamera(page).setInputFiles([datei('image.jpg', roh)]);
	await expect(absenden(page)).toBeEnabled();
	await page.clock.runFor(20_000);
	await absenden(page).click();
	await expect(stand(page)).toContainText('1 Foto angekommen');
	expect(Number(uploads[0].felder.alter_s)).toBeGreaterThanOrEqual(20);
	expect(Number(uploads[0].felder.alter_s)).toBeLessThan(60);
});

test('ein Galeriefoto ohne Aufnahmezeit geht ohne Zeit, nichts wird erfunden', async ({ page }) => {
	const { uploads } = await oeffnen(page);
	await galerie(page).setInputFiles([datei('IMG-WA0001.jpg', roh)]);
	await absenden(page).click();
	await expect(stand(page)).toContainText('1 Foto angekommen');
	for (const feld of ['alter_s', 'lat', 'lon', 'text']) expect(uploads[0].felder).not.toHaveProperty(feld);
});

test('der Text bleibt bei seinen Fotos, wenn ein früheres dazukommt', async ({ page }) => {
	const { uploads } = await oeffnen(page);
	await galerie(page).setInputFiles([foto('b.jpg', 50)]);
	await page.getByLabel('Text (optional)').fill('Rast');
	await galerie(page).setInputFiles([foto('a.jpg', 55)]);
	await expect(page.getByRole('img', { name: /^Foto \d$/ })).toHaveCount(2);
	await expect(page.getByLabel('Text (optional)')).toHaveValue('Rast');
	await absenden(page).click();
	await expect(stand(page)).toContainText('2 Fotos angekommen');
	expect(uploads.map((u) => u.felder.text)).toEqual(['Rast']);
});

test('Seite nimmt nichts an: Meldung statt Knöpfen', async ({ page }) => {
	const meldung = 'Der Konvoi ist noch nicht losgefahren. Fotos gehen ab der Abfahrt.';
	await oeffnen(page, { seite: { annahme: false, meldung } });
	await expect(page.getByText(meldung)).toBeVisible();
	await expect(galerie(page)).toHaveCount(0);
	await expect(kamera(page)).toHaveCount(0);
});

test('nach dem Namen fragt die Seite nur, wenn sie Absender zeigt', async ({ page }) => {
	const { uploads } = await oeffnen(page, { seite: { name_erfragen: true } });
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await page.getByLabel('Name (optional)').fill('  Jonas ');
	await absenden(page).click();
	await expect(stand(page)).toContainText('1 Foto angekommen');
	expect(uploads[0].felder.name).toBe('Jonas');
});

test('ohne `name_erfragen` kein Namensfeld', async ({ page }) => {
	await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await expect(absenden(page)).toBeEnabled();
	await expect(page.getByLabel('Name (optional)')).toHaveCount(0);
});

const haelt = (page: Page) =>
	page.evaluate(() => !window.dispatchEvent(new Event('beforeunload', { cancelable: true })));

test('beim Verlassen warnt der Browser, solange Fotos da sind und nicht angekommen', async ({ page }) => {
	const { uploads } = await oeffnen(page, { antwort: (nr) => (nr === 0 ? 'kein Netz' : { status: 201, json: { bilder: 1 } }) });
	expect(await haelt(page)).toBe(false);
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await expect(absenden(page)).toBeEnabled();
	expect(await haelt(page)).toBe(true);
	await page.getByRole('button', { name: 'Foto 1 entfernen' }).click();
	expect(await haelt(page)).toBe(false);

	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await absenden(page).click();
	await expect.poll(() => uploads.length).toBe(1);
	expect(await haelt(page)).toBe(true);
	await page.getByRole('button', { name: 'Jetzt versuchen' }).click();
	await expect(stand(page)).toContainText('1 Foto angekommen');
	expect(await haelt(page)).toBe(false);
});

test('auch nach einer Absage warnt der Browser, und die Seite sagt es', async ({ page }) => {
	await oeffnen(page, { antwort: () => abgelehnt(409, 'geraet_neu', 'Deine ersten Fotos liegen bei der Presse.') });
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await absenden(page).click();
	await expect(page.getByRole('alert')).toBeVisible();
	await expect(stand(page)).toHaveText('1 Foto wurde nicht gesendet.');
	expect(await haelt(page)).toBe(true);
});

test('schon beim Vorbereiten warnt der Browser', async ({ page }) => {
	await page.addInitScript(() => { window.createImageBitmap = () => new Promise(() => {}); });
	await oeffnen(page);
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await expect(page.getByText('Foto 1 von 1 wird vorbereitet')).toBeVisible();
	expect(await haelt(page)).toBe(true);
});

test('hängt die Verbindung beim Senden, bietet die Seite nach 20 Sekunden einen neuen Versuch an', async ({ page }) => {
	const { uploads } = await oeffnen(page, {
		antwort: (nr) => (nr === 0 ? new Promise(() => {}) : { status: 201, json: { bilder: 1 } }),
	});
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await absenden(page).click();
	await expect.poll(() => uploads.length).toBe(1);
	const knopf = page.getByRole('button', { name: 'Jetzt versuchen' });
	await page.clock.runFor(15_000);
	await expect(knopf).toHaveCount(0);
	await page.clock.runFor(6_000);
	await expect(stand(page)).toContainText('Das dauert länger. Seite offen lassen.');
	// Langsam ist nicht tot: Solange der Server noch annähme, bricht nichts von selbst ab.
	await page.clock.runFor(10 * 60_000);
	expect(uploads).toHaveLength(1);
	await knopf.click();
	await expect(stand(page)).toContainText('1 Foto angekommen');
	expect(uploads).toHaveLength(2);
	expect(kennung(uploads[0])).toBe(kennung(uploads[1]));
});

test('stockt das Senden unbeaufsichtigt, beginnt nach elf Minuten von selbst ein neuer Versuch', async ({ page }) => {
	const { uploads } = await oeffnen(page, {
		antwort: (nr) => (nr < 2 ? new Promise(() => {}) : { status: 201, json: { bilder: 1 } }),
	});
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await absenden(page).click();
	await expect.poll(() => uploads.length).toBe(1);
	await page.clock.runFor(10 * 60_000 + 30_000);
	await expect(stand(page)).toContainText('Das dauert länger');
	expect(uploads).toHaveLength(1);
	await page.clock.runFor(30_000);
	await expect(stand(page)).toContainText('Ich versuche es weiter');
	await page.clock.runFor(5_000);
	await expect.poll(() => uploads.length).toBe(2);
	// Die Frist gilt je Versuch, und keine alte Uhr trifft den neuen.
	await page.clock.runFor(10 * 60_000);
	await expect(stand(page)).toContainText('Das dauert länger');
	expect(uploads).toHaveLength(2);
	await page.clock.runFor(60_000);
	await expect(stand(page)).toContainText('Ich versuche es weiter');
	await page.clock.runFor(15_000);
	await expect(stand(page)).toContainText('1 Foto angekommen');
	expect(new Set(uploads.map(kennung)).size).toBe(1);
	expect(Number(uploads[2].felder.alter_s) - Number(uploads[0].felder.alter_s)).toBeGreaterThanOrEqual(22 * 60);
});

test('kommt das Netz während eines hängenden Versuchs zurück, geht sofort der nächste los', async ({ page }) => {
	const { uploads } = await oeffnen(page, {
		antwort: (nr) => (nr === 0 ? new Promise(() => {}) : { status: 201, json: { bilder: 1 } }),
	});
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await absenden(page).click();
	await expect.poll(() => uploads.length).toBe(1);
	await page.evaluate(() => window.dispatchEvent(new Event('online')));
	await expect(stand(page)).toContainText('1 Foto angekommen');
	expect(kennung(uploads[0])).toBe(kennung(uploads[1]));
});

test('derselbe Beitrag behält seine Kennung auch nach einer Absage, ein geänderter bekommt eine neue', async ({ page }) => {
	const { uploads } = await oeffnen(page, { antwort: () => abgelehnt(409, 'link_voll', 'Gerade warten sehr viele Fotos.') });
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	for (let i = 1; i <= 2; i++) {
		await absenden(page).click();
		await expect.poll(() => uploads.length).toBe(i);
		await expect(absenden(page)).toBeEnabled();
	}
	await page.getByLabel('Text (optional)').fill('Rast');
	await absenden(page).click();
	await expect.poll(() => uploads.length).toBe(3);
	expect(kennung(uploads[1])).toBe(kennung(uploads[0]));
	expect(kennung(uploads[2])).not.toBe(kennung(uploads[0]));
});

test('stellt sich die Uhr zurück, ist ein Kamerafoto nie aus der Zukunft', async ({ page }) => {
	const { uploads } = await oeffnen(page);
	await kamera(page).setInputFiles([datei('image.jpg', roh)]);
	await expect(absenden(page)).toBeEnabled();
	await page.clock.setSystemTime(vor(60));
	await absenden(page).click();
	await expect(stand(page)).toContainText('1 Foto angekommen');
	expect(uploads[0].felder.alter_s).toBe('0');
});

test('wer die Seite verlässt, bricht die laufende Anfrage ab', async ({ page }) => {
	const { uploads } = await oeffnen(page, { antwort: () => new Promise(() => {}) });
	await galerie(page).setInputFiles([foto('a.jpg', 10)]);
	await absenden(page).click();
	await expect.poll(() => uploads.length).toBe(1);
	const abbruch = page.waitForEvent('requestfailed', (r) => r.url().endsWith('/api/foto/beitraege'));
	// Innerhalb der App, denn beim echten Verlassen bricht der Browser selbst ab.
	await page.evaluate(() => {
		const a = document.body.appendChild(document.createElement('a'));
		a.href = '/status';
		a.click();
	});
	await abbruch;
	expect(new URL(page.url()).pathname).toBe('/status');
	await page.clock.runFor(120_000);
	expect(uploads).toHaveLength(1);
});

test('hängt das Laden, meldet sich die Seite nach 15 Sekunden und versucht es weiter', async ({ page }) => {
	let versuche = 0;
	await oeffnen(page, { adresse: '/foto' });
	await page.route('**/api/foto', (route) => (++versuche === 1 ? undefined : versuche === 2 ? route.abort('internetdisconnected') : route.fallback()));
	await page.goto('about:blank');
	await page.goto(`/foto#${TOKEN}`);
	await expect.poll(() => versuche).toBe(1);
	await page.clock.runFor(16_000);
	await expect(page.getByRole('alert')).toContainText('Kein Netz. Ich versuche es weiter');
	await expect(page.getByRole('button', { name: 'Jetzt versuchen' })).toBeVisible();
	await page.clock.runFor(5_000);
	await expect.poll(() => versuche).toBe(2);
	await page.clock.runFor(15_000);
	await expect(galerie(page)).toBeEnabled();
});

test('ohne Netz beim Öffnen lädt die Seite nach, sobald es wieder geht', async ({ page }) => {
	let weg = true;
	await oeffnen(page, { adresse: '/foto' });
	await page.route('**/api/foto', (route) => (weg ? route.abort('internetdisconnected') : route.fallback()));
	await page.goto('about:blank');
	await page.goto(`/foto#${TOKEN}`);
	await expect(page.getByRole('alert')).toContainText('Kein Netz');
	weg = false;
	await page.evaluate(() => window.dispatchEvent(new Event('online')));
	await expect(galerie(page)).toBeEnabled();
});

test('ein zweiter QR-Code im selben Tab gilt sofort', async ({ page }) => {
	await oeffnen(page, { adresse: '/foto#tok_falsch' });
	await expect(page.getByRole('alert')).toBeVisible();
	await page.evaluate((t) => { location.hash = t; }, TOKEN);
	await expect(galerie(page)).toBeEnabled();
});

test('Fotos aus der Vorschau geben ihren Speicher wieder frei', async ({ page }) => {
	await page.addInitScript(() => {
		const offen = new Set<string>();
		const { createObjectURL, revokeObjectURL } = URL;
		URL.createObjectURL = (o: Blob | MediaSource) => { const u = createObjectURL.call(URL, o); offen.add(u); return u; };
		URL.revokeObjectURL = (u: string) => { offen.delete(u); revokeObjectURL.call(URL, u); };
		Object.assign(window, { offeneAdressen: offen });
	});
	await oeffnen(page);
	const offen = () => page.evaluate(() => (window as unknown as { offeneAdressen: Set<string> }).offeneAdressen.size);
	await galerie(page).setInputFiles([foto('a.jpg', 10), foto('b.jpg', 9)]);
	await expect(absenden(page)).toBeEnabled();
	expect(await offen()).toBe(2);
	// Die Vorschau ist klein, sonst hielte das Telefon dreißig große Bilder dekodiert.
	expect(await page.getByRole('img', { name: 'Foto 1' }).evaluate((i: HTMLImageElement) => i.naturalWidth)).toBeLessThanOrEqual(320);
	await page.getByRole('button', { name: 'Foto 1 entfernen' }).click();
	expect(await offen()).toBe(1);
	await absenden(page).click();
	await expect(stand(page)).toContainText('1 Foto angekommen');
	expect(await offen()).toBe(0);
});

test('kein Saison-Design, kein Installationsbanner, keine Neuigkeiten', async ({ page }) => {
	await page.addInitScript(() => localStorage.setItem('cp-changelog-seen-version', '0.0.1'));
	const { anfragen } = await oeffnen(page, { adresse: `/foto?saison=advent#${TOKEN}` });
	await expect(galerie(page)).toBeEnabled();
	await page.clock.runFor(5_000);
	await expect(page.locator('html')).not.toHaveAttribute('data-saison', /.*/);
	await expect(page.locator('canvas')).toHaveCount(0);
	await expect(page.getByLabel('App installieren')).toHaveCount(0);
	await expect(page.locator('link[rel="manifest"]')).toHaveCount(0);
	expect(anfragen.filter((r) => r.url().includes('/api/version/changelog'))).toEqual([]);
});

for (const breite of [320, 390]) {
	test(`große Ziele und nichts ragt heraus bei ${breite} px`, async ({ page }) => {
		await page.setViewportSize({ width: breite, height: 700 });
		await oeffnen(page, { seite: { name_erfragen: true, title: 'Weihnachtstruckerhilfskonvoiunterstützung 2026' } });
		await galerie(page).setInputFiles([foto('a.jpg', 200), foto('b.jpg', 10), foto('c.jpg', 9)]);
		await expect(absenden(page)).toBeEnabled();
		expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(breite);
		const ziele = page.locator('main button, main label.wahl, main textarea, main input[type="text"]');
		expect(await ziele.count()).toBeGreaterThanOrEqual(9);
		for (const z of await ziele.all()) {
			const k = (await z.boundingBox())!;
			expect(Math.min(k.width, k.height)).toBeGreaterThanOrEqual(44);
			expect(k.x + k.width).toBeLessThanOrEqual(breite);
		}
		// Unter 16 px zoomt iOS beim Antippen in das Feld.
		for (const feld of await page.locator('main textarea, main input[type="text"]').all()) {
			expect(await feld.evaluate((e) => parseFloat(getComputedStyle(e).fontSize))).toBeGreaterThanOrEqual(16);
		}
	});
}

for (const design of ['dark', 'light']) {
	test(`alle Texte sind lesbar, Design ${design}`, async ({ page }) => {
		await page.addInitScript((d) => localStorage.setItem('convoyplan-theme', d), design);
		await oeffnen(page, { antwort: (nr) => (nr === 0 ? 'kein Netz' : abgelehnt(409, 'link_voll', 'Gerade warten sehr viele Fotos auf die Presse.')) });
		await galerie(page).setInputFiles([foto('a.jpg', 200), foto('b.jpg', 10), datei('x.jpg', Buffer.from('kaputt'))]);
		const pruefen = async () => {
			await uebergaengeAbwarten(page);
			const { geprueft, schwach } = await zuSchwach(page, 'main, main *');
			expect(schwach).toEqual([]);
			expect(geprueft).toBeGreaterThan(5);
		};
		await expect(absenden(page)).toBeEnabled();
		await pruefen();
		await absenden(page).click();
		await expect(stand(page)).toContainText('Kein Netz');
		await pruefen();
		await page.getByRole('button', { name: 'Jetzt versuchen' }).click();
		await expect(page.getByRole('alert')).toBeVisible();
		await pruefen();
	});
}

test('die Seite sagt vor dem Abschicken, wenn die Prüfung über Telegram läuft', async ({ page }) => {
	await oeffnen(page, { seite: { pruefung_telegram: true } });
	await galerie(page).setInputFiles(foto('a.jpg', 5));
	const hinweis = page.getByText('Zur Prüfung geht das Foto über Telegram an die Pressestelle.');
	await expect(hinweis).toBeVisible();
	const [oben, unten] = [await hinweis.boundingBox(), await absenden(page).boundingBox()];
	expect(oben!.y + oben!.height).toBeLessThanOrEqual(unten!.y);
});

test('mit dem Hinweis geht mit, dass er zu sehen war, auch bei jedem neuen Versuch', async ({ page }) => {
	const { uploads } = await oeffnen(page, {
		seite: { pruefung_telegram: true },
		antwort: (nr, u) => (nr === 0 ? 'kein Netz' : { status: 201, json: { bilder: u.bilder.length } }),
	});
	await galerie(page).setInputFiles(foto('a.jpg', 5));
	await absenden(page).click();
	await page.getByRole('button', { name: 'Jetzt versuchen' }).click();
	await expect(stand(page)).toContainText('angekommen');
	expect(uploads.map((u) => u.felder.pruefung_telegram)).toEqual(['1', '1']);
});

// `undefined`: ein älterer Server, der das Feld nicht kennt.
for (const wert of [false, undefined]) {
	test(`ohne Zusage kein Wort von Telegram (${wert})`, async ({ page }) => {
		const { uploads } = await oeffnen(page, { seite: { pruefung_telegram: wert } });
		await galerie(page).setInputFiles(foto('a.jpg', 5));
		await expect(absenden(page)).toBeVisible();
		await expect(page.locator('body')).not.toContainText('Telegram');
		await absenden(page).click();
		await expect(stand(page)).toContainText('angekommen');
		expect(uploads[0].felder).not.toHaveProperty('pruefung_telegram');
	});
}
