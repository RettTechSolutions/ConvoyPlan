import { readFileSync } from 'node:fs';
import { test, expect, type Page } from '@playwright/test';
import { videoLesen, VIDEO_BYTES } from '../src/lib/foto/video';
import { gruppieren } from '../src/lib/foto/gruppen';
import { absenden, foto, galerie, JETZT, oeffnen, stand, TOKEN, vorlageErzeugen } from './foto-attrappe';

/**
 * Videos über den Foto-Link, in Stücken. Zusagen, die man der Seite nicht ansieht:
 *
 * - Nach einem Funkloch geht es dort weiter, wo der Server steht, nicht von vorn.
 * - „Angekommen“ steht erst da, wenn der Beitrag steht, nicht schon nach dem letzten Stück.
 * - Zu lange und zu große Videos kosten kein Datenvolumen.
 *
 * Die Proben sind die des Medien-Containers.
 */
const probe = (name: string) => readFileSync(new URL(`../../docker/medien/tests/proben/${name}`, import.meta.url));
const MB = 1024 * 1024;

test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, timezoneId: 'Europe/Berlin' });
vorlageErzeugen();

/** `gps.mov` mit Füllung am Ende: gleiche Angaben, mehrere Stücke. */
function gross(bytes: number): Buffer {
	const b = probe('gps.mov');
	const kopf = Buffer.alloc(8);
	kopf.writeUInt32BE(bytes - b.length);
	kopf.write('free', 4);
	return Buffer.concat([b, kopf, Buffer.alloc(bytes - b.length - 8, 7)]);
}
const film = (buffer: Buffer, name = 'film.mov') => ({ name, mimeType: 'video/quicktime', buffer });

type Anfrage = { art: 'stueck' | 'fertig'; stelle: number; laenge: number; koepfe: Record<string, string>; felder?: Record<string, string> };
type Eingriff = (nr: number, a: Anfrage) => 'kein Netz' | 'Antwort verloren' | { status: number; json: unknown } | void;

/** Der Server mit Videos: führt den Stand wie das Backend, als Länge des Angekommenen. */
async function mitVideos(page: Page, eingriff: Eingriff = () => {}, umwandeln = 1) {
	const basis = await oeffnenMitVideos(page);
	const server = { da: Buffer.alloc(0), anfragen: [] as Anfrage[], nachfragen: 0 };
	await page.route('**/api/foto/videos/*', async (route) => {
		const req = route.request();
		const koepfe = req.headers();
		const koerper = req.postDataBuffer() ?? Buffer.alloc(0);
		const art = req.url().endsWith('/fertig') ? 'fertig' : 'stueck';
		const a: Anfrage = {
			art, koepfe, stelle: Number(koepfe['x-foto-stelle']), laenge: koerper.length,
			felder: art === 'fertig' ? JSON.parse(koerper.toString()) : undefined,
		};
		server.anfragen.push(a);
		const was = eingriff(server.anfragen.length - 1, a);
		if (was === 'kein Netz') return route.abort('internetdisconnected');
		if (was && typeof was === 'object') return route.fulfill(was);
		if (art === 'stueck') {
			if (a.stelle === server.da.length) server.da = Buffer.concat([server.da, koerper]);
			if (was === 'Antwort verloren') return route.abort('connectionreset');
			return route.fulfill({ json: { stand: server.da.length } });
		}
		if (server.da.length < Number(koepfe['x-foto-groesse']) || server.nachfragen++ < umwandeln) {
			return route.fulfill({ status: 202, json: { stand: server.da.length } });
		}
		return route.fulfill({ status: 201, json: { bilder: 1 } });
	});
	return { ...basis, server };
}
const oeffnenMitVideos = (page: Page) => oeffnen(page, { seite: { videos: true } });
/** Schreibt eine andere Länge in den Kopf (`mvhd`) der Probe. */
function mitLaenge(datei: Buffer, sekunden: number): Buffer {
	const b = Buffer.from(datei);
	const mvhd = b.indexOf('mvhd') + 4;
	b.writeUInt32BE(sekunden * b.readUInt32BE(mvhd + 12), mvhd + 16);
	return b;
}
const knopf = (page: Page) => absenden(page, / abschicken$/);

// ── Datei lesen ────────────────────────────────────────────────────────

test('liest Länge, Uhrzeit und Ort aus echten Handyvideos', async () => {
	const gps = await videoLesen(new Blob([probe('gps.mov')]));
	expect(gps.sekunden).toBeCloseTo(3, 0);
	expect(gps.gps).toEqual({ lat: 48.1374, lon: 11.5755 });
	expect(new Date(gps.aufnahme!).toISOString()).toMatch(/^2026-12-27T/);
	const lang = await videoLesen(new Blob([probe('lang.mp4')]));
	expect(lang).toEqual({ sekunden: 65, aufnahme: null, gps: null });
	await expect(videoLesen(new Blob([probe('text.mp4')]))).rejects.toThrow();
	await expect(videoLesen(new Blob([probe('gps.mov').subarray(0, 5000)]))).rejects.toThrow();
	await expect(videoLesen(new Blob([]))).rejects.toThrow();
});

test('ein Video ist ein eigener Beitrag und trennt keine Fotos', () => {
	const f = (id: string, min: number | null, video?: Blob) => ({ id, aufnahme: min === null ? null : min * 60_000, gps: null, video });
	const v = new Blob();
	const ids = (liste: ReturnType<typeof f>[]) => gruppieren(liste).map((g) => g.map((x) => x.id).join(''));
	expect(ids([f('a', 1), f('v', 2, v), f('b', 3), f('w', 0, v), f('x', null, v), f('c', null)])).toEqual(['w', 'ab', 'v', 'c', 'x']);
});

// ── Senden ─────────────────────────────────────────────────────────────

test('ein Video geht in Stücken hinaus, „angekommen“ erst nach dem Umwandeln', async ({ page }) => {
	const datei = gross(5 * MB);
	const { server, anfragen } = await mitVideos(page, undefined, 2);
	await galerie(page).setInputFiles([film(datei)]);
	await expect(page.getByLabel('Video 1', { exact: true })).toBeVisible();
	await expect(page.getByTestId('foto-ort')).toContainText('Ort im Video gefunden');
	await expect(page.getByTestId('foto-zeit')).toContainText('aus dem Video');
	await page.getByLabel('Text (optional)').fill('Abfahrt');
	await expect(knopf(page)).toHaveText('1 Video abschicken');
	await knopf(page).click();

	await expect(stand(page)).toContainText('wird umgewandelt');
	await expect(page.getByText('angekommen')).toHaveCount(0);
	await page.clock.runFor(3_000);
	await expect.poll(() => server.nachfragen).toBe(2);
	await page.clock.runFor(3_000);
	await expect(stand(page)).toContainText('1 Video angekommen, liegt bei der Presse');

	expect(server.da.equals(datei)).toBe(true);
	const stuecke = server.anfragen.filter((a) => a.art === 'stueck');
	expect(stuecke.map((a) => [a.stelle, a.laenge])).toEqual([[0, 0], [0, 2 * MB], [2 * MB, 2 * MB], [4 * MB, MB]]);
	expect(new Set(server.anfragen.map((a) => a.koepfe['x-foto-upload'])).size).toBe(1);
	const fertig = server.anfragen.at(-1)!;
	expect(fertig.felder).toMatchObject({ text: 'Abfahrt', lat: '48.1374', lon: '11.5755' });
	expect(fertig.felder).not.toHaveProperty('pruefung_telegram');
	for (const r of anfragen) expect(new URL(r.url()).pathname).not.toContain(TOKEN);
	// Der Dateiname kann Namen verraten.
	expect(JSON.stringify(server.anfragen)).not.toContain('film.mov');
});

test('nach einem Funkloch geht es am Stand weiter', async ({ page }) => {
	const datei = gross(5 * MB);
	// Das zweite Stück kommt an, nur die Antwort nicht. Dann ist das Netz ganz weg.
	const { server } = await mitVideos(page, (nr) => (nr === 2 ? 'Antwort verloren' : nr === 3 ? 'kein Netz' : undefined), 0);
	await galerie(page).setInputFiles([film(datei)]);
	await knopf(page).click();
	await expect(stand(page)).toContainText('Kein Netz. Ich versuche es weiter');
	await page.clock.runFor(5_000);
	await expect.poll(() => server.anfragen.length).toBe(4);
	await expect(page.getByRole('button', { name: 'Jetzt versuchen' })).toBeVisible();
	await page.getByRole('button', { name: 'Jetzt versuchen' }).click();
	await expect(stand(page)).toContainText('1 Video angekommen');
	expect(server.da.equals(datei)).toBe(true);
	// Kein Stück zweimal.
	expect(server.anfragen.filter((a) => a.laenge > 0 && a.art === 'stueck').map((a) => a.stelle)).toEqual([0, 2 * MB, 4 * MB]);
});

test('Fotos und Video zusammen: getrennte Beiträge, eine Absage zum Video hält die Fotos nicht auf', async ({ page }) => {
	const satz = 'Für heute sind genug Videos da. Fotos gehen noch.';
	const { uploads } = await mitVideos(page, () => ({ status: 429, json: { detail: { grund: 'tagesgrenze_video', meldung: satz } } }));
	await galerie(page).setInputFiles([foto('a.jpg', 3), film(probe('gps.mov')), foto('b.jpg', 2)]);
	await expect(knopf(page)).toHaveText('2 Fotos und 1 Video abschicken');
	await knopf(page).click();
	await expect(stand(page)).toContainText('2 Fotos angekommen');
	await expect(stand(page)).toContainText('1 Video wurde nicht gesendet.');
	await expect(page.getByRole('alert')).toContainText(satz);
	expect(uploads.map((u) => u.bilder.length)).toEqual([2]);
});

test('was der Medien-Container ablehnt, steht am Video', async ({ page }) => {
	const satz = 'Das Video lässt sich nicht umwandeln.';
	await mitVideos(page, (_, a) => (a.art === 'fertig' ? { status: 422, json: { detail: { grund: 'video', meldung: satz } } } : undefined));
	await galerie(page).setInputFiles([film(probe('gps.mov'))]);
	await knopf(page).click();
	await expect(page.getByRole('alert')).toContainText(satz);
	await expect(stand(page)).toContainText('1 Video wurde nicht gesendet.');
});

// ── Vor dem Senden ─────────────────────────────────────────────────────

test('zu lang, zu groß oder kaputt sagt die Seite sofort', async ({ page }) => {
	const { server } = await mitVideos(page);
	const hinweis = page.getByTestId('foto-hinweis');
	await galerie(page).setInputFiles([film(mitLaenge(probe('lang.mp4'), 301), 'lang.mp4'), film(probe('text.mp4'), 'kaputt.mp4')]);
	await expect(hinweis).toContainText('Das Video (lang.mp4) ist 5:01 Minuten lang, höchstens 5 Minuten.');
	await expect(hinweis).toContainText('Das Video (kaputt.mp4) kann die Seite nicht lesen.');
	// 200 MB durch Playwright zu schicken dauert; der Browser legt die Datei selbst an.
	await galerie(page).evaluate((feld: HTMLInputElement, bytes) => {
		const dt = new DataTransfer();
		dt.items.add(new File([new Uint8Array(bytes)], 'riesig.mov', { type: 'video/quicktime' }));
		feld.files = dt.files;
		feld.dispatchEvent(new Event('change', { bubbles: true }));
	}, VIDEO_BYTES + 1);
	await expect(hinweis).toContainText('Das Video (riesig.mov) ist mit 201 MB zu groß, höchstens 200 MB.');
	await expect(knopf(page)).toHaveCount(0);
	expect(server.anfragen).toHaveLength(0);
});

test('ohne Medien-Container oder mit älterem Server bleibt es bei Fotos', async ({ page }) => {
	for (const videos of [false, undefined]) {
		await oeffnen(page, { seite: { videos } });
		await expect(galerie(page)).toHaveAttribute('accept', 'image/*');
		await expect(page.getByLabel('Video aufnehmen')).toHaveCount(0);
		await galerie(page).setInputFiles([film(probe('gps.mov'))]);
		await expect(page.getByTestId('foto-hinweis')).toContainText('geht hier nicht, nur Fotos');
		await page.unrouteAll();
		await page.goto('about:blank');
		if (videos === false) await page.clock.setSystemTime(JETZT);
	}
});

test('eben aufgenommen: ohne Uhrzeit in der Datei gilt dieser Moment', async ({ page }) => {
	await mitVideos(page);
	const kurz = Buffer.from(probe('gps.mov'));
	// Aufnahmezeit in `mvhd` und im Text löschen.
	const mvhd = kurz.indexOf('mvhd');
	kurz.fill(0, mvhd + 8, mvhd + 12);
	for (let i = kurz.indexOf('2026-12-27T'); i >= 0; i = kurz.indexOf('2026-12-27T')) kurz.write('xxxx', i);
	await page.getByLabel('Video aufnehmen').setInputFiles([film(kurz)]);
	await expect(page.getByTestId('foto-zeit')).toContainText('gerade aufgenommen');
});
