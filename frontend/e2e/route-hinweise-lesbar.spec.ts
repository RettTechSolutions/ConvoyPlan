import { test, expect, type Page } from '@playwright/test';
import { CONVOY, HLF, KEINE_BAUSTELLE, KONVOI, MTW, imVerband, planung, tab } from './kontextmenue-attrappe';

// Die Hinweise im Reiter „Route" sind lesbar. Vorher stand dort graue Schrift auf
// rotem Grund (Kontrast um 2:1) und im hellen Design fest weiße Schrift auf fast
// weißem Grund. Die Zusagen, in beiden Designs:
//  - jeder Text in jedem Hinweisblock hat einen Kontrast von mindestens 4,5:1;
//  - der Aufklapp-Pfeil steht in der Titelzeile, nicht allein darüber.

const jetzt = new Date().toISOString();
const stelle = (km: number, extra: Record<string, unknown>) => ({ km, m: km * 1000, lat: 50.1, lon: 9.9, laenge_m: 1200, linie: null, ...extra });
const halt = (stop_km: number, kind: string, extra: Record<string, unknown> = {}) => ({
	stop_km, stop_position: null, duration_min: 45, kind, is_rest: kind === 'rest', after_drive_s: 7200, covers_break: kind === 'tech', ...extra,
});
const analyse = {
	vehicles_with_range: [{ vehicle_id: 'v-hlf', name: 'HLF 20', range_km: 300 }], min_range_km: 300, route_distance_km: 420, fuel_stop_needed: true, fuel_stop_km: 240,
	fuel_stop_position: null, limiting_vehicle: 'HLF 20', has_default_values: true, vehicles_without_data: 1, recommended_stop_duration_min: 15,
	duration_halt_needed: true, rest_needed: true, zusammengelegt: [],
	neu_verteilen: { veraltet: ['w1'], neu: 2 },
	duration_halts: [
		halt(120, 'tech', { rastplaetze: [
			{ id: 'r1', name: 'Autohof Nord', art: 'autohof', lat: 50, lon: 9.8, km: 115, vor_km: 5, abstand_m: 200, stellplaetze_lkw: 40, reicht: true, versorgung: ['tanken'], hinweis: 'Zufahrt über B 1', fahrtrichtung: null },
			{ id: 'r2', name: 'Parkplatz Süd', art: 'parkplatz', lat: 50, lon: 9.8, km: 110, vor_km: 10, abstand_m: 100, stellplaetze_lkw: 1, reicht: false, versorgung: [], hinweis: null, fahrtrichtung: null },
		] }),
		halt(240, 'break'), halt(400, 'rest'),
	],
};
const baustelle = (km: number, extra: Record<string, unknown>) => stelle(km, {
	titel: 'A1 | Ratekau - Bad Schwartau', breite_m: 3, gewicht_t: null, spielraum_m: -0.05, reserve_t: null, stufe: 'gesperrt',
	zeit_unklar: false, gilt_von: '2026-10-10T00:00:00', gilt_bis: '2027-08-28T00:00:00', ...extra,
});

/** `ernst`: überall etwas Rotes und Gelbes. Sonst: alles frei, grün. */
const route = (ernst: boolean) => ({
	id: 'route-1', convoy_id: CONVOY, distance_m: 420000, duration_s: 25200, routing_params: null, kanalwechsel: [],
	fahrzeughoehe_m: 3.65, fahrzeuggewicht_t: 16, achslast_t: 9.5,
	durchfahrtshoehen: ernst
		? [stelle(12.4, { hoehe_m: 3.7, spielraum_m: 0.05, stufe: 'eng' }), stelle(48.9, { hoehe_m: 3.9, spielraum_m: 0.25, stufe: 'knapp' }), stelle(60, { hoehe_m: 4.5, spielraum_m: 0.85, stufe: 'frei' })]
		: [],
	gewichtsgrenzen: ernst
		? [stelle(3.1, { grenze_t: 7.5, reserve_t: -8.5, ausnahme: 'destination', stufe: 'ueberschritten', art: 'gewicht' }), stelle(17.2, { grenze_t: 10, reserve_t: 0.5, ausnahme: null, stufe: 'knapp', art: 'achslast' })]
		: [],
	durchfahrtsverbote: ernst ? [stelle(35.6, { art: 'lkw', wert: 'no', stufe: 'betroffen' })] : [],
	linksabbieger: ernst
		? [stelle(4.1, { strasse: 'B 17', von_strasse: 'St 2055', stufe: 'offen' }), stelle(9, { strasse: 'B 472', von_strasse: null, stufe: 'nicht_umfahrbar' })]
		: [],
	baustellen: {
		...KEINE_BAUSTELLE, geprueft_at: jetzt, breite_m: 3.05, gewicht_t: 16, ohne_breite: 0, ausgefallen: ernst ? ['A7'] : [],
		eintraege: ernst ? [baustelle(42.3, {}), baustelle(60, { art: 'sperrung', breite_m: null, spielraum_m: null, stufe: 'zeit' }), baustelle(70, { breite_m: 3.75, spielraum_m: 0.7, stufe: 'frei' })] : [],
	},
	bruecken: {
		geprueft_at: jetzt, anzahl: 1, schnellstrasse: 0, schon_bekannt: 0,
		eintraege: ernst ? [{ km: 20, m: 20000, lat: 50, lon: 9.9, art: 'Eisenbahnbrücke', name: 'Nordbahn', osm_ids: [1], schnellstrasse: false }, { km: 25, m: 25000, lat: 50, lon: 9.9, art: 'Straßenbrücke', name: null, osm_ids: [2], schnellstrasse: true }] : [],
	},
	faehren: ernst ? [{ km: 200, von_m: 200000, bis_m: 220000, laenge_km: 20, dauer_s: 3600, lat: 50, lon: 9.9, ziel_lat: 50.1, ziel_lon: 10, geschaetzt: true }] : [],
	geojson: { type: 'LineString', coordinates: [[9.8, 50], [9.9, 50.1], [10, 50.2]] },
	fuel_analysis: ernst ? analyse : { ...analyse, fuel_stop_needed: false, duration_halt_needed: false, duration_halts: [], neu_verteilen: null },
});

const BLOECKE = ['Durchfahrtshöhen', 'Gewichtsgrenzen', 'Lkw-Verbote und Zufahrtsbeschränkungen', 'Autobahn: Baustellen und Sperrungen', 'Linksabbiegen'];

/** Texte unter 4,5:1. Farben über eine Leinwand gelesen (color-mix), Hintergründe bis zum deckenden übereinander. */
function zuSchwach(page: Page) {
	return page.locator('#sidebar').evaluate((leiste) => {
		const ctx = document.createElement('canvas').getContext('2d', { willReadFrequently: true })!;
		const pixel = (grund: string[], schrift?: string, deckung = 1) => {
			ctx.clearRect(0, 0, 1, 1);
			for (const f of grund) { ctx.fillStyle = f; ctx.fillRect(0, 0, 1, 1); }
			if (schrift) { ctx.globalAlpha = deckung; ctx.fillStyle = schrift; ctx.fillRect(0, 0, 1, 1); ctx.globalAlpha = 1; }
			return [...ctx.getImageData(0, 0, 1, 1).data];
		};
		const hell = (p: number[]) => {
			const [r, g, b] = p.slice(0, 3).map((x) => (x / 255 <= 0.04045 ? x / 255 / 12.92 : ((x / 255 + 0.055) / 1.055) ** 2.4));
			return 0.2126 * r + 0.7152 * g + 0.0722 * b;
		};
		const schwach: string[] = [];
		let geprueft = 0;
		for (const el of leiste.querySelectorAll<HTMLElement>('section[aria-label] *, .fuel-warning *, .th-warning *, .fuel-ok, .fuel-ok *')) {
			const text = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent!.trim()).join('');
			if (!text || !el.checkVisibility() || el.matches(':disabled')) continue;
			const grund: string[] = [];
			let deckung = 1;
			for (let e: Element | null = el; e; e = e.parentElement) {
				const stil = getComputedStyle(e);
				deckung *= Number(stil.opacity);
				grund.unshift(stil.backgroundColor);
				if (pixel([stil.backgroundColor])[3] === 255) break;
			}
			const [a, b] = [hell(pixel(grund)), hell(pixel(grund, getComputedStyle(el).color, deckung))].sort((x, y) => y - x);
			const k = (a + 0.05) / (b + 0.05);
			geprueft++;
			if (k < 4.5) schwach.push(`${k.toFixed(1)} ${el.className}: ${text.slice(0, 30)}`);
		}
		return { geprueft, schwach };
	});
}

for (const design of ['dark', 'light']) {
	for (const ernst of [true, false]) {
		test(`${ernst ? 'mit Warnungen' : 'alles frei'}, ${design === 'dark' ? 'dunkel' : 'hell'}`, async ({ page }) => {
			const breit = { ...HLF, width_cm: 305, weight_kg: 16000, height_cm: 365 };
			const konvoi = { ...KONVOI, convoy_vehicles: [imVerband(breit, 0)] };
			await page.addInitScript((d) => document.addEventListener('DOMContentLoaded', () => document.documentElement.setAttribute('data-theme', d)), design);
			await planung(page, {
				'GET /api/vehicles/': [breit, MTW], 'GET /api/convoys/': [konvoi], [`GET /api/convoys/${CONVOY}`]: konvoi,
				[`GET /api/convoys/${CONVOY}/route`]: route(ernst),
			});
			await tab(page, 'Route').click();
			for (const name of BLOECKE) {
				const block = page.getByRole('region', { name, exact: true });
				const titel = block.locator('summary > span').first();
				expect((await titel.boundingBox())!.height, name).toBeLessThan(26);
				await block.locator('details').evaluate((d: HTMLDetailsElement) => { d.open = true; });
			}
			await page.evaluate((d) => document.documentElement.setAttribute('data-theme', d), design);
			// Übergänge (Knöpfe) auslaufen lassen, bevor Farben gelesen werden.
			await page.evaluate(() => Promise.all(document.getAnimations().filter((a) => a instanceof CSSTransition).map((a) => a.finished)));
			const ergebnis = await zuSchwach(page);
			expect(ergebnis.schwach).toEqual([]);
			// Die Überschrift trägt ihre Farbe, nicht die des Fließtexts (`.section p` gewann einmal).
			if (ernst) {
				const farbe = (sel: string) => page.locator(sel).first().evaluate((el) => getComputedStyle(el).color);
				expect(await farbe('.fuel-rec-title')).not.toBe(await farbe('.fuel-detail'));
				expect(await farbe('.th-title')).not.toBe(await farbe('.th-detail'));
			}
			expect(ergebnis.geprueft).toBeGreaterThan(ernst ? 60 : 15);
		});
	}
}
