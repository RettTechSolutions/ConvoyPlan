import { test, expect, type Page, type Request } from '@playwright/test';
import { GRUNDLAGE, BENUTZER, ORGS, mockApi, tab, type Aufruf } from './kontextmenue-attrappe';

// Rastplätze aus OpenStreetMap übernehmen (`RastplaetzeOsmImport.svelte`, Hosting-Server).
// Die Zusagen:
//  - erst die Vorschau, sie schreibt nichts; „Übernehmen" fragt nach und schickt **nur
//    das Land** — den Plan rechnet der Server selbst neu;
//  - die Vorschau nennt, was von Hand geändert ist und bleibt, und warnt, wenn wegen
//    einer verdächtig kleinen Antwort nichts entfernt wird;
//  - OSM-Einträge tragen in der Liste ihre Quelle; ohne Pflegerecht (selbst gehostet)
//    gibt es den Import nicht;
//  - Vorschau und Übernahme sind Hintergrundaufträge: der Start antwortet sofort, die Karte
//    fragt `…/osm/auftrag` ab, bis er fertig ist — ein Fehler steht dann als Text da (gemeldet
//    war „Request failed (HTTP 502)" ohne Grund), ein laufender überlebt das Neuladen.

const G = (anzahl: number, namen: string[] = []) => ({ anzahl, namen });
const VORSCHAU = {
	land: 'AT', neu: G(2, ['Rastanlage Ansfelden', 'Autohof Wels']), aktualisiert: G(1, ['Parkplatz Haag']),
	unveraendert: 40, von_hand: G(1, ['Rastanlage Mondsee']), entfernt: G(0),
	neben_redaktion: G(0), entfernen_ausgesetzt: true,
};
const OSM_RP = {
	id: 'rp-osm', name: 'Rastanlage Mondsee', lat: 47.85, lon: 13.35, art: 'rastanlage', stellplaetze_lkw: 30,
	max_laenge_m: null, fahrtrichtung_grad: 270, richtung: null, versorgung: [], hinweis: null,
	aktualisiert_at: null, quelle: 'osm', osm_ref: 'way/42',
};

/** Der Server als kleiner Zustandsautomat: ein Auftrag, der nach `abfragen` Abfragen fertig ist. */
function server(ende: (art: string) => Record<string, unknown> = (art) => ({ zustand: 'fertig', ergebnis: VORSCHAU, art })) {
	let auftrag: Record<string, unknown> | null = null;
	let offen = 0;
	const starten = (art: string) => (req: Request) => {
		auftrag = { id: `a-${art}`, art, land: (req.postDataJSON() as { land: string }).land, zustand: 'laeuft',
			gestartet: '2026-12-06T12:00:00Z', beendet: null, ergebnis: null, fehler: null };
		offen = 0;
		return auftrag;
	};
	return {
		'POST /api/admin/rastplaetze/osm/vorschau': starten('vorschau'),
		'POST /api/admin/rastplaetze/osm/uebernehmen': starten('uebernehmen'),
		'GET /api/admin/rastplaetze/osm/auftrag': () => {
			if (auftrag && auftrag.zustand === 'laeuft' && offen-- <= 0) {
				auftrag = { ...auftrag, beendet: '2026-12-06T12:02:00Z', ...ende(auftrag.art as string) };
			}
			return auftrag;
		},
		setzen: (a: Record<string, unknown> | null, abfragen = 1) => { auftrag = a; offen = abfragen; },
	};
}

async function admin(page: Page, pflege = true, srv = server()): Promise<Aufruf[]> {
	const { setzen: _setzen, ...auftragsweg } = srv;
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/leitstellen/': [],
		'GET /api/leitstellen/geojson': { type: 'FeatureCollection', features: [] },
		'GET /api/leitstellen/abgleich': { aktiv: false, zentrale: null, ergebnis: null },
		'GET /api/admin/rastplaetze': { pflege, eintraege: [OSM_RP], abgleich: null, abgleich_aktiv: false },
		'GET /api/admin/rastplaetze/osm/laender': [{ code: 'DE', name: 'Deutschland' }, { code: 'AT', name: 'Österreich' }],
		...auftragsweg,
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await tab(page, 'Rastplätze').click();
	return aufrufe;
}

test('Vorschau, dann Übernehmen mit nur dem Land', async ({ page }) => {
	const aufrufe = await admin(page);
	const box = page.getByTestId('rastplaetze-osm');
	await expect(box).toContainText('ODbL');
	await box.getByLabel('Land').selectOption('AT');
	await box.getByRole('button', { name: '🔍 Vorschau' }).click();
	await expect(box.getByRole('button', { name: /Fragt OSM/ })).toBeDisabled();

	const v = page.getByTestId('osm-vorschau');
	await expect(v.locator('[data-gruppe="neu"]')).toContainText('2 neu: Rastanlage Ansfelden, Autohof Wels');
	await expect(v.locator('[data-gruppe="von_hand"]')).toContainText('Rastanlage Mondsee');
	await expect(v).toContainText('40 unverändert');
	await expect(page.getByTestId('osm-entfernen-ausgesetzt')).toBeVisible();
	expect(aufrufe.filter((a) => a.pfad.endsWith('/uebernehmen'))).toHaveLength(0);

	let frage = '';
	page.once('dialog', (d) => { frage = d.message(); void d.accept(); });
	await v.getByRole('button', { name: 'Übernehmen' }).click();
	await expect(page.getByTestId('osm-ergebnis')).toContainText('2 neu, 1 aktualisiert, 0 entfernt');
	expect(frage).toContain('3 Änderungen aus OpenStreetMap (Österreich)');
	const ueb = aufrufe.filter((a) => a.pfad === '/api/admin/rastplaetze/osm/uebernehmen');
	expect(ueb.map((a) => a.koerper)).toEqual([{ land: 'AT' }]);
});

test('OSM-Einträge tragen ihre Quelle; selbst gehostet kein Import', async ({ page }) => {
	await admin(page, false);
	await expect(page.locator('[data-rastplatz="rp-osm"] .osm')).toHaveText('OSM');
	await expect(page.getByTestId('rastplaetze-osm')).toHaveCount(0);
});

test('Ein gescheiterter Auftrag nennt seinen Grund', async ({ page }) => {
	await admin(page, true, server(() => ({
		zustand: 'fehler', fehler: 'Overpass nicht erreichbar (ReadTimeout) — nichts übernommen.',
	})));
	const box = page.getByTestId('rastplaetze-osm');
	await box.getByRole('button', { name: '🔍 Vorschau' }).click();
	await expect(box.getByRole('alert')).toHaveText('Overpass nicht erreichbar (ReadTimeout) — nichts übernommen.');
	await expect(box.getByRole('button', { name: '🔍 Vorschau' })).toBeEnabled();
	await expect(page.getByTestId('osm-vorschau')).toHaveCount(0);
});

test('Ein laufender Auftrag wird nach dem Neuladen wieder aufgenommen', async ({ page }) => {
	const srv = server();
	srv.setzen({ id: 'a-alt', art: 'uebernehmen', land: 'AT', zustand: 'laeuft', gestartet: '2026-12-06T12:00:00Z',
		beendet: null, ergebnis: null, fehler: null }, 1);
	await admin(page, true, srv);
	const box = page.getByTestId('rastplaetze-osm');
	await expect(page.getByTestId('osm-laeuft')).toBeVisible();
	await expect(box.getByLabel('Land')).toHaveValue('AT');
	await expect(box.getByLabel('Land')).toBeDisabled();
	await expect(page.getByTestId('osm-ergebnis')).toContainText('2 neu, 1 aktualisiert, 0 entfernt');
	await expect(page.getByTestId('osm-laeuft')).toHaveCount(0);
});

test('Läuft schon ein anderer Auftrag, steht der Grund da', async ({ page }) => {
	await admin(page);
	await page.route('**/api/admin/rastplaetze/osm/vorschau', (route) => route.fulfill({
		status: 409, json: { detail: 'Es läuft schon die Übernahme für Österreich. Bitte warten, bis sie fertig ist.' },
	}));
	const box = page.getByTestId('rastplaetze-osm');
	await box.getByRole('button', { name: '🔍 Vorschau' }).click();
	await expect(box.getByRole('alert')).toContainText('Es läuft schon die Übernahme für Österreich');
});
