import { test, expect, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { grenzeText, stufeText, zeitraumText } from '../src/lib/route/baustellen';
import { CONVOY, HLF, KEINE_BAUSTELLE, KONVOI, MTW, imVerband, planung, tab } from './kontextmenue-attrappe';

// Breite und Gewicht an Autobahnbaustellen in der Planung (Backend:
// services/baustellen.py). Die Zusagen:
//  - geprüft wird von selbst nach dem Öffnen einer ungeprüften Route, eine frische
//    Prüfung wird nicht wiederholt;
//  - eine zu enge Baustelle steht rot und offen da, mit Zeitraum, und färbt den Reiter;
//  - eine Sperrung zur Durchfahrt ist rot, eine kurz davor oder ohne Startzeit gelb;
//  - „frei" steht nie da, wenn etwas fehlt: Ausfall, fehlende Breite, spätere
//    Bauphase, geänderte Fahrzeuge oder Startzeit;
//  - jede Schrift im Block hat in beiden Designs einen Kontrast von mindestens 4,5:1;
//  - die Texte sind wörtlich dieselben wie im Marschbefehl.

const PFAD = `/api/convoys/${CONVOY}/route/baustellen`;
const jetzt = () => new Date().toISOString();

const stelle = (extra: Record<string, unknown> = {}) => ({
	km: 42.3, m: 42300, lat: 50.1, lon: 9.9, laenge_m: 2950, linie: [[9.9, 50.1], [9.92, 50.12]],
	titel: 'A1 | Ratekau - Bad Schwartau', breite_m: 3, gewicht_t: null, spielraum_m: -0.05, reserve_t: null,
	stufe: 'gesperrt', zeit_unklar: false, gilt_von: '2026-10-10T00:00:00', gilt_bis: '2027-08-28T00:00:00', ...extra,
});
const pruefung = (extra: Record<string, unknown> = {}) => ({
	...KEINE_BAUSTELLE, geprueft_at: jetzt(), breite_m: 3.05, gewicht_t: 16, ohne_breite: 0, ...extra,
});
const route = (baustellen: unknown) => ({
	id: 'route-1', convoy_id: CONVOY, distance_m: 90000, duration_s: 5400, routing_params: null, kanalwechsel: [],
	durchfahrtshoehen: [], gewichtsgrenzen: [], durchfahrtsverbote: [], linksabbieger: [], baustellen,
	bruecken: { geprueft_at: jetzt(), anzahl: 0, eintraege: [], schnellstrasse: 0, schon_bekannt: 0 },
	geojson: { type: 'LineString', coordinates: [[9.8, 50], [9.9, 50.1], [10, 50.2]] }, fuel_analysis: null,
});
const BREIT = { ...HLF, width_cm: 305, weight_kg: 16000 };
const VERBAND = { ...KONVOI, convoy_vehicles: [imVerband(BREIT, 0)] };

const block = (page: Page) => page.getByRole('region', { name: 'Autobahn: Baustellen und Sperrungen' });
const eintraege = (page: Page) =>
	block(page).getByRole('list', { name: 'Baustellen und Sperrungen an der Route' }).getByRole('listitem');

async function oeffnen(page: Page, extra: Record<string, unknown>, konvoi: unknown = VERBAND) {
	const aufrufe = await planung(page, {
		'GET /api/vehicles/': [BREIT, MTW], 'GET /api/convoys/': [konvoi], [`GET /api/convoys/${CONVOY}`]: konvoi, ...extra,
	});
	await tab(page, 'Route').click();
	return aufrufe;
}
const pruefAufrufe = (a: { pfad: string }[]) => a.filter((x) => x.pfad === PFAD).length;

test('eine ungeprüfte Route wird beim Öffnen geprüft, eine zu enge Baustelle steht rot da', async ({ page }) => {
	const aufrufe = await oeffnen(page, {
		[`GET /api/convoys/${CONVOY}/route`]: route(null),
		[`POST ${PFAD}`]: pruefung({ eintraege: [stelle(), stelle({ km: 60, breite_m: 3.75, spielraum_m: 0.7, stufe: 'frei' })] }),
	});
	await expect(eintraege(page)).toHaveCount(1);
	const e = eintraege(page).first();
	for (const text of ['km 42,3', 'max. 3,00 m breit', '−5 cm', 'passt nicht durch', '10.10.26 – 27.08.27', 'A1 | Ratekau']) {
		await expect(e).toContainText(text);
	}
	await expect(block(page).locator('summary')).toContainText('1 zu eng');
	expect(pruefAufrufe(aufrufe)).toBe(1);
	await expect(tab(page, 'Route').getByRole('status')).toHaveText('1');

	await block(page).getByRole('button', { name: '1 weitere mit genug Platz zeigen' }).click();
	await expect(eintraege(page)).toHaveCount(2);
});

test('gesperrte Abfahrt zur Durchfahrt rot, nächtliche Vollsperrung gelb', async ({ page }) => {
	const sperre = { breite_m: null, spielraum_m: null, gilt_von: '2027-01-02T20:00:00', gilt_bis: '2027-01-03T05:00:00' };
	await oeffnen(page, { [`GET /api/convoys/${CONVOY}/route`]: route(pruefung({ eintraege: [
		stelle({ ...sperre, art: 'abfahrt', titel: 'A1 Grunderneuerung · AS Sereetz' }),
		stelle({ ...sperre, km: 60, art: 'sperrung', stufe: 'zeit' }),
	] })) });
	await expect(block(page).locator('summary')).toContainText('1 gesperrt');
	await expect(block(page).locator('summary')).toContainText('1 prüfen');
	await expect(block(page).locator('summary')).not.toContainText('zu eng');
	await expect(eintraege(page).first()).toContainText('Abfahrt gesperrt');
	await expect(eintraege(page).first()).toContainText('gesperrt zur Durchfahrt');
	await expect(eintraege(page).nth(1)).toContainText('Autobahn gesperrt');
	await expect(eintraege(page).nth(1)).toContainText('Zeitraum prüfen');
	await expect(block(page)).toContainText('auf eine andere Straße ziehen');
	await expect(tab(page, 'Route').getByRole('status')).toHaveText('2');
});

test('eine frische Prüfung wird nicht wiederholt, der Knopf prüft neu', async ({ page }) => {
	const aufrufe = await oeffnen(page, { [`GET /api/convoys/${CONVOY}/route`]: route(pruefung()), [`POST ${PFAD}`]: pruefung({ eintraege: [stelle()] }) });
	await expect(block(page).locator('summary')).toContainText('✓ frei');
	expect(pruefAufrufe(aufrufe)).toBe(0);
	await block(page).locator('summary').click();
	await expect(block(page)).toContainText('Nur Bundesautobahnen');
	await block(page).getByRole('button', { name: 'Neu prüfen' }).click();
	await expect(eintraege(page)).toHaveCount(1);
	expect(pruefAufrufe(aufrufe)).toBe(1);
});

test('geänderte Startzeit oder Fahrzeuge: veraltet statt frei', async ({ page }) => {
	const antwort = { [`GET /api/convoys/${CONVOY}/route`]: route(pruefung()) };
	await oeffnen(page, antwort, { ...VERBAND, start_time: '2027-01-15T08:00:00' });
	await expect(block(page).locator('summary')).toContainText('veraltet');
	await expect(block(page).locator('summary')).not.toContainText('frei');
	await expect(block(page)).toContainText('Fahrzeuge oder Startzeit haben sich seit der Prüfung geändert.');
});

test('Ausfall einzelner Autobahnen und spätere Bauphasen werden genannt', async ({ page }) => {
	await oeffnen(page, { [`GET /api/convoys/${CONVOY}/route`]: route(pruefung({ ausgefallen: ['A7'], folgephasen: 2 })) });
	await expect(block(page).locator('summary')).toContainText('unvollständig');
	await block(page).locator('summary').click();
	await expect(block(page)).toContainText('ungeprüft: A7');
	await expect(block(page)).toContainText('2 Baustellen wechseln bis zur Durchfahrt in eine spätere Bauphase');
});

test('Quelle nicht erreichbar: keine Entwarnung', async ({ page }) => {
	await planung(page, { [`GET /api/convoys/${CONVOY}/route`]: route(pruefung()) });
	await page.route(`**${PFAD}`, (r) => r.fulfill({ status: 502, json: { detail: 'aus' } }));
	await tab(page, 'Route').click();
	// Verband ohne Breite, geprüft mit 3,05 m: veraltet, der Block steht offen.
	await block(page).getByRole('button', { name: 'Neu prüfen' }).click();
	await expect(block(page).getByRole('alert')).toContainText('gerade nicht abrufbar');
	await expect(block(page).locator('summary')).not.toContainText('✓ frei');
});

for (const design of ['dark', 'light']) {
	test(`lesbar und mit Pfeil in der Titelzeile (${design})`, async ({ page }) => {
		await oeffnen(page, { [`GET /api/convoys/${CONVOY}/route`]: route(pruefung({ ausgefallen: ['A7'], eintraege: [
			stelle(), stelle({ km: 60, art: 'sperrung', breite_m: null, spielraum_m: null, stufe: 'zeit' }), stelle({ km: 70, breite_m: 3.75, spielraum_m: 0.7, stufe: 'frei' }),
		] })) });
		await page.evaluate((d) => document.documentElement.setAttribute('data-theme', d), design);
		await expect(eintraege(page)).toHaveCount(2);
		// Farben über eine Leinwand lesen (color-mix), Hintergründe bis zum deckenden übereinanderlegen.
		const zuSchwach = await block(page).evaluate((wurzel) => {
			const ctx = document.createElement('canvas').getContext('2d', { willReadFrequently: true })!;
			const pixel = (...farben: string[]) => {
				ctx.clearRect(0, 0, 1, 1);
				for (const f of farben) { ctx.fillStyle = f; ctx.fillRect(0, 0, 1, 1); }
				return [...ctx.getImageData(0, 0, 1, 1).data];
			};
			const hell = (p: number[]) => {
				const [r, g, b] = p.slice(0, 3).map((x) => (x / 255 <= 0.04045 ? x / 255 / 12.92 : ((x / 255 + 0.055) / 1.055) ** 2.4));
				return 0.2126 * r + 0.7152 * g + 0.0722 * b;
			};
			const schwach: string[] = [];
			let geprueft = 0;
			for (const el of wurzel.querySelectorAll<HTMLElement>('*')) {
				const text = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent!.trim()).join('');
				if (!text || !el.checkVisibility()) continue;
				const grund: string[] = [];
				for (let e: Element | null = el; e; e = e.parentElement) {
					const f = getComputedStyle(e).backgroundColor;
					grund.unshift(f);
					if (pixel(f)[3] === 255) break;
				}
				const [a, b] = [hell(pixel(...grund)), hell(pixel(...grund, getComputedStyle(el).color))].sort((x, y) => y - x);
				const k = (a + 0.05) / (b + 0.05);
				geprueft++;
				if (k < 4.5) schwach.push(`${k.toFixed(1)} ${el.className}: ${text.slice(0, 30)}`);
			}
			return geprueft > 15 ? schwach : [`nur ${geprueft} Texte geprüft`];
		});
		expect(zuSchwach).toEqual([]);
		// Titel samt Pfeil in einer Zeile.
		expect((await block(page).locator('.bs-titel').boundingBox())!.height).toBeLessThan(26);
	});
}

test('die Texte sind dieselben wie im Backend', () => {
	const faelle = JSON.parse(readFileSync(new URL('../../backend/tests/proben/baustellen_texte.json', import.meta.url), 'utf8'));
	for (const f of faelle) expect([grenzeText(f), zeitraumText(f), stufeText(f)]).toEqual([f.grenze, f.zeitraum, f.stufe_text]);
});
