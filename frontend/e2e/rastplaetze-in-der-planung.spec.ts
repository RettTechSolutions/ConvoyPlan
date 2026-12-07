import { test, expect } from '@playwright/test';
import { CONVOY, planung, tab } from './kontextmenue-attrappe';

// Rastplätze für Großfahrzeuge unter den empfohlenen Halten. Ausgewählt im Backend
// (services/rastplatz_empfehlung.py, nur vor dem fälligen Punkt); die Zusagen hier:
//  - unter einem Halt stehen seine Rastplätze mit Lage („… km früher"), Stellplätzen
//    und einer Warnung, wenn die Lkw-Stellplätze nicht für den Verband reichen;
//  - „Hier halten" legt einen gewöhnlichen geplanten Halt **am Rastplatz** an — ohne
//    Herkunft eines Vorschlags, damit „Halte neu verteilen" ihn nie ersetzt —, mit der
//    Dauer und dem Grund des Halts; die nächste Berechnung sortiert ihn ein;
//  - ohne Rastplätze bleibt der Halt, wie er war.

const RASTPLATZ = {
	id: 'rp-1', name: 'Autohof Kassel-Ost', art: 'autohof', lat: 51.29, lon: 9.62, km: 116.4, vor_km: 10.1,
	abstand_m: 1200, stellplaetze_lkw: 3, reicht: false, richtung: 'Richtung Erfurt',
	versorgung: ['tanken', 'dusche'], hinweis: null,
};
const HALT = {
	stop_km: 126.5, stop_position: { lat: 50.2, lon: 10.4 }, duration_min: 45, kind: 'break',
	is_rest: true, after_drive_s: 16_200, covers_break: false,
};

function route(halte: unknown[]) {
	return {
		id: 'route-1', convoy_id: CONVOY, distance_m: 412_000, duration_s: 16_200, routing_params: null,
		kanalwechsel: [], durchfahrtshoehen: [], gewichtsgrenzen: [], bruecken: null,
		geojson: { type: 'LineString', coordinates: [[9.93, 49.79], [11.03, 50.98], [12.37, 51.34]] },
		fuel_analysis: {
			vehicles_with_range: [], min_range_km: null, route_distance_km: 412, fuel_stop_needed: false,
			fuel_stop_km: null, fuel_stop_position: null, limiting_vehicle: null, has_default_values: false,
			vehicles_without_data: 0, recommended_stop_duration_min: null, duration_halt_needed: true,
			duration_halts: halte, zusammengelegt: [], neu_verteilen: null, rest_needed: true,
		},
	};
}

test('Rastplätze unter dem Halt, „Hier halten" legt einen eigenen Halt am Rastplatz an', async ({ page }) => {
	const aufrufe = await planung(page, {
		[`GET /api/convoys/${CONVOY}/route`]: route([{ ...HALT, rastplaetze: [RASTPLATZ] }]),
	});
	await tab(page, 'Route').click();
	const box = page.getByTestId('rastplaetze');
	await expect(box).toContainText('Autohof Kassel-Ost');
	await expect(box).toContainText('10,1 km früher');
	await expect(box).toContainText('1,2 km abseits');
	await expect(box).toContainText('Richtung Erfurt');
	await expect(box).toContainText('Tanken');
	await expect(box.getByTestId('rastplatz-plaetze')).toContainText('3 Lkw-Stellplätze – 3 Fahrzeuge im Verband');
	await expect(box.getByTestId('rastplatz-plaetze')).toHaveClass(/knapp/);
	// Kein Eintrag aus OSM: keine Quellenangabe.
	await expect(box.getByTestId('rastplaetze-quelle')).toHaveCount(0);

	await box.getByRole('button', { name: 'Hier halten' }).click();
	const pfad = `/api/convoys/${CONVOY}/waypoints`;
	await expect.poll(() => aufrufe.find((a) => a.pfad === pfad && a.methode === 'POST')).toBeTruthy();
	const koerper = aufrufe.find((a) => a.pfad === pfad && a.methode === 'POST')!.koerper as Record<string, unknown>;
	expect(koerper).toMatchObject({
		name: 'Autohof Kassel-Ost', type: 'technical_stop', halt_purpose: 'rest', lat: 51.29, lon: 9.62,
		hold_duration_min: 45, pending_placement: true,
	});
	expect(koerper).not.toHaveProperty('vorschlag_art');
});

test('ohne Rastplätze bleibt der Halt wie bisher', async ({ page }) => {
	await planung(page, { [`GET /api/convoys/${CONVOY}/route`]: route([{ ...HALT, rastplaetze: [] }]) });
	await tab(page, 'Route').click();
	await expect(page.getByRole('button', { name: '+ Halt' })).toBeVisible();
	await expect(page.getByTestId('rastplaetze')).toHaveCount(0);
});

test('Rastplätze aus OpenStreetMap nennen die Quelle', async ({ page }) => {
	await planung(page, {
		[`GET /api/convoys/${CONVOY}/route`]: route([{ ...HALT, rastplaetze: [{ ...RASTPLATZ, quelle: 'osm' }] }]),
	});
	await tab(page, 'Route').click();
	await expect(page.getByTestId('rastplaetze-quelle')).toContainText('OpenStreetMap-Mitwirkende');
	await expect(page.getByTestId('rastplaetze-quelle').getByRole('link')).toHaveAttribute('href', 'https://www.openstreetmap.org/copyright');
});

test('Rastplätze mit Daten aus dem Stellplatz-Informationsdienst nennen Toll Collect samt Qualitätshinweis', async ({ page }) => {
	// Nutzungsbedingungen von Toll Collect: Quellenangabe bei jeder Verwendung, und wer
	// weitergibt, weist auf mögliche Ungenauigkeit hin (Ziffer 4.2, 8.7).
	await planung(page, {
		[`GET /api/convoys/${CONVOY}/route`]: route([{ ...HALT, rastplaetze: [{ ...RASTPLATZ, quelle_sid: true }] }]),
	});
	await tab(page, 'Route').click();
	const quelle = page.getByTestId('rastplaetze-quelle-sid');
	await expect(quelle).toContainText('Toll Collect GmbH, Stellplatz-Informationsdienst');
	await expect(quelle).toContainText('ungenau, unvollständig oder veraltet');
	await expect(page.getByTestId('rastplaetze-quelle')).toHaveCount(0);
});
