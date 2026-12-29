import { test, expect, type Page } from '@playwright/test';
import { GRUNDLAGE, mockApi, type Antwort } from './kontextmenue-attrappe';
import { uebergaengeAbwarten, zuSchwach } from './kontrast';

// Die Presse richtet Beiträge nachträglich (Entwurf 2026-12-26). Zusagen:
//
// - Der Ort rastet auf der Strecke ein, abseits davon geht nichts.
// - Ohne Änderung wird nichts geschickt.
// - Ein Bild löscht nur, wer nachgefragt wurde, und nie das letzte.
//
// Presse-Seite in der echten App mit gestellter API, Org-Admin in der Hülle.

const TOKEN = 'tok_Kr2Tz9Mv4Xq7';
const API = `/api/presse/${TOKEN}`;
const HUELLE = 'http://localhost:4174/?k=aktion&mit_seite=1';
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64');
const WEG = [[12, 48], [12.5, 48.1], [13, 48]];

const beitrag = () => ({
	id: 'eins', convoy_id: 'c-alb', taken_at: '2026-12-27T11:00:00Z', status: 'freigegeben', text_public: 'Rast',
	text_raw: null, sender_name: null, reviewed_at: '2026-12-27T11:30:00Z', public_since: '2026-12-27T13:30:00Z',
	photos: [0, 1, 2].map((position) => ({ id: `f-${position}`, position, width: 1600, height: 1200 })),
	not_before: null, geprueft_von: 'Pressestelle', quelle: 'telegram', ort_quelle: null as string | null,
});

async function oeffnen(page: Page, extra: Record<string, Antwort> = {}) {
	const b = beitrag();
	const gesendet = await mockApi(page, {
		...GRUNDLAGE,
		[`GET ${API}`]: {
			title: 'Grenzkonvoi 2026', link_name: 'Pressestelle', expires_at: '2027-01-30T00:00:00Z',
			konvois: [{ id: 'c-alb', display_name: 'Konvoi Albanien', color: null }], wartend: 0,
		},
		[`GET ${API}/beitraege`]: () => [b],
		[`GET ${API}/beitraege/eins/strecke`]: { weg: WEG, stellen: WEG, aktuell: WEG[0] },
		[`PUT ${API}/beitraege/eins/ort`]: () => Object.assign(b, { ort_quelle: 'presse', taken_at: '2026-12-27T12:10:00Z' }),
		...Object.fromEntries(b.photos.map((f) => [
			`DELETE ${API}/beitraege/eins/bilder/${f.id}`,
			() => ({ ...b, photos: (b.photos = b.photos.filter((x) => x.id !== f.id)) }),
		])),
		...extra,
	});
	await page.route(`**${API}/bilder/**`, (r) => r.fulfill({ body: PNG, contentType: 'image/png' }));
	await page.goto(`/presse/${TOKEN}`);
	await page.getByLabel('Status').selectOption('alle');
	return { gesendet, karte: page.getByTestId('beitrag') };
}

const ortDialog = (page: Page) => page.getByRole('dialog', { name: 'Ort ändern' });

async function karteOeffnen(page: Page) {
	await page.getByRole('button', { name: 'Ort ändern' }).click();
	await expect(ortDialog(page).locator('canvas')).toBeVisible();
	await expect(ortDialog(page).getByText('Karte lädt')).toHaveCount(0);
}

test.describe('Presse am Telefon', () => {
	test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

	test('der Ort rastet auf der Strecke ein', async ({ page }) => {
		const { gesendet, karte } = await oeffnen(page);
		await karteOeffnen(page);
		const d = ortDialog(page);
		await expect(d).toContainText('erscheint er dort erst, wenn sie so weit ist');
		await expect(d.getByRole('button', { name: 'Mein Standort' })).toHaveCount(0);
		await expect(d.locator('.maplibregl-marker')).toHaveText(['Bisher']);
		// Noch nichts gewählt: Es gibt nichts zu übernehmen.
		const fertig = d.getByRole('button', { name: 'Übernehmen' });
		await expect(fertig).toBeDisabled();
		await uebergaengeAbwarten(page);
		expect((await zuSchwach(page, 'dialog *')).schwach).toEqual([]);

		// Weit unterhalb der Linie, rechts von der Mitte: am nächsten liegt das Ende.
		const k = (await d.locator('canvas').boundingBox())!;
		await page.touchscreen.tap(k.x + k.width - 40, k.y + k.height * 0.7);
		await expect(fertig).toBeEnabled();
		await expect(d.locator('.maplibregl-marker')).toHaveText(['Bisher', 'Neuer Ort']);
		expect((await fertig.boundingBox())!.height).toBeGreaterThanOrEqual(44);
		await fertig.tap();
		await expect(karte.getByTestId('ort-quelle')).toHaveText('Ort von der Presse gesetzt');
		expect(gesendet).toEqual([{ methode: 'PUT', pfad: `${API}/beitraege/eins/ort`, koerper: { lat: 48, lon: 13 } }]);
	});

	test('auch der Weg eines anderen Konvois ist zu sehen und wählbar', async ({ page }) => {
		const ost: [number, number][] = [[12.5, 48.1], [12.6, 47], [12.7, 46]];
		const b = { ...beitrag(), ort_quelle: 'presse', gezeigt_bei: 'c-ost' };
		const { gesendet, karte } = await oeffnen(page, {
			[`GET ${API}`]: {
				title: 'Grenzkonvoi 2026', link_name: 'Pressestelle', expires_at: '2027-01-30T00:00:00Z', wartend: 0,
				konvois: [{ id: 'c-alb', display_name: 'Konvoi Albanien', color: null }, { id: 'c-ost', display_name: 'Gruppe Ost', color: '#2e7d32' }],
			},
			[`GET ${API}/beitraege/eins/strecke`]: {
				weg: WEG, stellen: WEG, aktuell: WEG[0], andere: [{ name: 'Gruppe Ost', color: '#2e7d32', weg: ost, stellen: ost }],
			},
			[`PUT ${API}/beitraege/eins/ort`]: b,
		});
		await expect(karte).toContainText('Konvoi Albanien');
		await karteOeffnen(page);
		const d = ortDialog(page);
		await expect(d).toContainText('auch auf der eines anderen Konvois');
		await expect(d.locator('.maplibregl-marker')).toHaveText(['Gruppe Ost', 'Bisher']);
		// Ganz unten im Bild liegt nur das Ende der Gruppe: Beide Wege sind eingepasst.
		const k = (await d.locator('canvas').boundingBox())!;
		await page.touchscreen.tap(k.x + k.width / 2, k.y + k.height - 60);
		await expect(d.getByRole('status')).toHaveText('Der Beitrag steht dann bei „Gruppe Ost“.');
		await d.getByRole('button', { name: 'Übernehmen' }).tap();
		expect(gesendet).toEqual([{ methode: 'PUT', pfad: `${API}/beitraege/eins/ort`, koerper: { lat: 46, lon: 12.7 } }]);
		await expect(karte).toContainText('Gruppe Ost');
		await page.getByRole('combobox', { name: /^Konvoi/ }).selectOption('c-ost');
		await expect(karte).toHaveCount(1);
	});

	test('Abbrechen schickt nichts; ohne Strecke geht keine Karte auf', async ({ page }) => {
		let leer = false;
		const { gesendet } = await oeffnen(page, {
			[`GET ${API}/beitraege/eins/strecke`]: () =>
				leer ? { weg: [], stellen: [], aktuell: null } : { weg: WEG, stellen: WEG, aktuell: null },
		});
		await karteOeffnen(page);
		await expect(ortDialog(page).locator('.maplibregl-marker')).toHaveCount(0);
		await ortDialog(page).getByRole('button', { name: 'Abbrechen' }).tap();
		await expect(ortDialog(page)).toHaveCount(0);
		leer = true;
		await page.getByRole('button', { name: 'Ort ändern' }).tap();
		await expect(page.getByText('Vom Konvoi gibt es noch keine Strecke')).toBeVisible();
		await expect(ortDialog(page)).toHaveCount(0);
		expect(gesendet).toEqual([]);
	});

	test('einzelne Bilder löschen, nie das letzte', async ({ page }) => {
		let ja = false;
		const fragen: string[] = [];
		page.on('dialog', (d) => { fragen.push(d.message()); return ja ? d.accept() : d.dismiss(); });
		const { gesendet, karte } = await oeffnen(page);
		await expect(karte.getByRole('button', { name: 'Foto 2 von 3 löschen' })).toHaveCount(0);
		await karte.getByRole('button', { name: 'Bilder löschen …' }).tap();
		const kreuz = karte.getByRole('button', { name: 'Foto 2 von 3 löschen' });
		expect((await kreuz.boundingBox())!.height).toBeGreaterThanOrEqual(44);
		await kreuz.tap();
		expect(fragen[0]).toContain('Foto 2 von 3 endgültig löschen?');
		expect(gesendet).toEqual([]);

		ja = true;
		await kreuz.tap();
		await expect(karte.locator('img')).toHaveCount(2);
		await karte.getByRole('button', { name: 'Foto 1 von 2 löschen' }).tap();
		await expect(karte.locator('img')).toHaveCount(1);
		await expect(karte.getByRole('button', { name: /löschen/ })).toHaveCount(0);
		expect(gesendet.map((a) => [a.methode, a.pfad])).toEqual([
			['DELETE', `${API}/beitraege/eins/bilder/f-1`], ['DELETE', `${API}/beitraege/eins/bilder/f-0`],
		]);
		expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
	});
});

test('Org-Admin: ein Album aus Telegram zeigt zum Löschen alle Bilder', async ({ page }) => {
	page.on('dialog', (d) => d.accept());
	await page.goto(HUELLE);
	const fotos = page.getByTestId('fotos-von-unterwegs');
	await fotos.locator('summary').click();
	const album = fotos.getByTestId('beitrag').filter({ has: page.locator('.anzahl') }).first();
	const id = await album.evaluate((e) => [...e.parentElement!.children].indexOf(e));
	const zeile = fotos.getByTestId('beitrag').nth(id);
	await zeile.getByRole('button', { name: 'Bilder löschen …' }).click();
	await expect(zeile.locator('img')).toHaveCount(2);
	await zeile.getByRole('button', { name: 'Foto 1 von 2 löschen' }).click();
	await expect(zeile.locator('img')).toHaveCount(1);
	const aufrufe = (await page.evaluate(() => window.__telegramAufrufe)) ?? [];
	expect(aufrufe.filter((a) => a[0] === 'bildLoeschen')).toHaveLength(1);
});
