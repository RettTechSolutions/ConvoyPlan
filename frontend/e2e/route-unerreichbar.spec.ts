import { test, expect, type Page } from '@playwright/test';
import { CONVOY, KONVOI, planung, wegpunkt, type Aufruf } from './kontextmenue-attrappe';

// Route ohne Verbindung (Backend: `routing.diagnose`, `services/zufahrt.py`).
// Gemeldet war ein 12-Tonner, dessen Wegpunkt an einer Schule hinter einer
// 3,5-t-Grenze lag. Die Zusagen:
//  - die Meldung nennt den Punkt und die Sperre, nicht alles, was sperren könnte;
//  - „verschieben" schickt genau die vorgeschlagene Stelle und rechnet neu;
//  - die Ausnahme fragt erst nach (Sondergenehmigung, kürzester Weg hinein und
//    hinaus) und schickt dann nur `zufahrt_ausnahme: true`;
//  - hinter einer zu niedrigen Brücke gibt es keine Ausnahme;
//  - eine gesetzte Ausnahme steht am Wegpunkt und lässt sich entfernen.

const ROUTE = {
	id: 'route-1', convoy_id: CONVOY, distance_m: 159_900, duration_s: 10_080,
	routing_params: { max_weight_t: 12, zufahrt_ausnahmen: ['WP Erfurt'] }, fuel_analysis: null, kanalwechsel: [],
	durchfahrtshoehen: [], gewichtsgrenzen: [],
	geojson: { type: 'LineString', coordinates: [[9.93, 49.79], [11.03, 50.98], [12.37, 51.34]] },
};

function diagnose(ursache: 'gewicht' | 'hoehe') {
	const text =
		ursache === 'gewicht'
			? 'Wegpunkt „WP Erfurt“ ist mit dem Verband nicht erreichbar: jede Zufahrt führt über eine Gewichtsgrenze von 3,5 t ohne „Anlieger frei“ (Verband 12,0 t).'
			: 'Wegpunkt „WP Erfurt“ ist mit dem Verband nicht erreichbar: jede Zufahrt führt unter einer Durchfahrtshöhe von 3,50 m durch (Verband 3,80 m).';
	return {
		detail: {
			message: text,
			diagnose: {
				punkte: [{
					art: 'wegpunkt', name: 'WP Erfurt', waypoint_id: 'wp-erfurt', text,
					ursache, wert: 3.5,
					stelle: { lat: 50.979, lon: 11.031 },
					vorschlag: { lat: 50.978, lon: 11.032 },
					ausnahme_moeglich: ursache === 'gewicht',
					ausnahme_gesetzt: false,
				}],
				abschnitte: [],
			},
		},
	};
}

/** Erste Berechnung scheitert mit der Diagnose, jede weitere gelingt. */
async function berechnungScheitertErst(page: Page, ursache: 'gewicht' | 'hoehe') {
	let n = 0;
	await page.route(`**/api/convoys/${CONVOY}/calculate-route`, (r) => {
		n += 1;
		return n === 1 ? r.fulfill({ status: 422, json: diagnose(ursache) }) : r.fulfill({ json: ROUTE });
	});
}

const kasten = (page: Page) => page.getByRole('alert', { name: 'Keine Route gefunden' });
const berechnen = (page: Page) => page.getByRole('button', { name: /Route berechnen/ }).first();
const schreibend = (aufrufe: Aufruf[], pfad: string) => aufrufe.filter((a) => a.pfad === pfad);

test('die Meldung nennt den Punkt, und die Ausnahme fragt erst nach', async ({ page }) => {
	const aufrufe = await planung(page);
	await berechnungScheitertErst(page, 'gewicht');

	await berechnen(page).click();
	await expect(kasten(page)).toContainText('Wegpunkt „WP Erfurt“ ist mit dem Verband nicht erreichbar');
	await expect(kasten(page)).toContainText('Gewichtsgrenze von 3,5 t');
	// Nicht mehr die Aufzählung aller denkbaren Sperren.
	await expect(page.getByText('Fahrzeugdaten, Start, Ziel und Wegpunkte prüfen')).toHaveCount(0);

	await kasten(page).getByRole('button', { name: /Ausnahme \(Sondergenehmigung\)/ }).click();
	const frage = page.getByTestId('kv-frage');
	await expect(frage).toContainText('kürzesten Weg');
	await expect(frage).toContainText('demselben Weg');
	expect(schreibend(aufrufe, `/api/convoys/${CONVOY}/waypoints/wp-erfurt`)).toHaveLength(0);

	const neu = page.waitForRequest(
		(r) => r.url().endsWith(`/api/convoys/${CONVOY}/calculate-route`) && r.method() === 'POST',
	);
	await frage.getByRole('button', { name: 'Ausnahme setzen und neu berechnen' }).click();
	await neu;
	await expect(kasten(page)).toHaveCount(0);

	const [gesetzt] = schreibend(aufrufe, `/api/convoys/${CONVOY}/waypoints/wp-erfurt`);
	expect(gesetzt.methode).toBe('PUT');
	expect(gesetzt.koerper).toEqual({ zufahrt_ausnahme: true });
});

test('verschieben schickt die vorgeschlagene Stelle und rechnet neu', async ({ page }) => {
	const aufrufe = await planung(page);
	await berechnungScheitertErst(page, 'gewicht');

	await berechnen(page).click();
	const neu = page.waitForRequest(
		(r) => r.url().endsWith(`/api/convoys/${CONVOY}/calculate-route`) && r.method() === 'POST',
	);
	await kasten(page).getByRole('button', { name: /Wegpunkt an erreichbare Stelle verschieben/ }).click();
	await neu;

	const [verschoben] = schreibend(aufrufe, `/api/convoys/${CONVOY}/waypoints/wp-erfurt`);
	expect(verschoben.koerper).toEqual({ lat: 50.978, lon: 11.032 });
	await expect(kasten(page)).toHaveCount(0);
});

test('hinter einer zu niedrigen Brücke gibt es keine Ausnahme', async ({ page }) => {
	await planung(page);
	await berechnungScheitertErst(page, 'hoehe');

	await berechnen(page).click();
	await expect(kasten(page)).toContainText('Durchfahrtshöhe von 3,50 m');
	await expect(kasten(page).getByRole('button', { name: /Ausnahme/ })).toHaveCount(0);
	await expect(kasten(page).getByRole('button', { name: /verschieben/ })).toBeVisible();
	await expect(kasten(page).getByRole('button', { name: 'Sperre zeigen' })).toBeVisible();
});

test('eine gesetzte Ausnahme steht am Wegpunkt und lässt sich entfernen', async ({ page }) => {
	const mitAusnahme = {
		...KONVOI,
		waypoints: KONVOI.waypoints.map((w) =>
			w.id === 'wp-erfurt' ? { ...wegpunkt('wp-erfurt', 'WP Erfurt', 50.98, 11.03, 1), zufahrt_ausnahme: true } : w,
		),
	};
	const aufrufe = await planung(page, {
		'GET /api/convoys/': [mitAusnahme],
		[`GET /api/convoys/${CONVOY}`]: mitAusnahme,
	});
	await page.locator('.tab', { hasText: 'Wegpunkte' }).first().click();

	const marke = page.getByTestId('ausnahme-wegpunkt');
	await expect(marke).toHaveCount(1);
	await marke.getByRole('button', { name: 'Ausnahme für WP Erfurt entfernen' }).click();
	await expect.poll(() => schreibend(aufrufe, `/api/convoys/${CONVOY}/waypoints/wp-erfurt`).length).toBe(1);
	expect(schreibend(aufrufe, `/api/convoys/${CONVOY}/waypoints/wp-erfurt`)[0].koerper).toEqual({ zufahrt_ausnahme: false });
});
