import { test, expect, type Page } from '@playwright/test';
import { GRUNDLAGE, BENUTZER, ORGS, mockApi, tab, type Aufruf } from './kontextmenue-attrappe';

// Rastplätze aus dem Stellplatz-Informationsdienst (SID) von Toll Collect übernehmen
// (`RastplaetzeSidImport.svelte`, Hosting-Server; Regeln in services/rastplatz_sid.py).
// Die Zusagen:
//  - ohne Abonnement steht da, was fehlt (`SID_STATISCH_URL`), statt eines toten Knopfs;
//  - erst die Vorschau, sie schreibt nichts; „Übernehmen" schickt nichts als den Auftrag —
//    den Stand holt und plant der Server selbst;
//  - hinaus geht nichts ohne Freigabe, und die Freigabe fragt mit dem Grund nach
//    (Empfänger vertraglich gebunden, Ziffer 4.3); Zurückhalten fragt nicht;
//  - Einträge aus dem SID tragen in der Liste ihr Zeichen: „SID" (eigen), „+SID" (ergänzt).

const G = (anzahl: number, namen: string[] = []) => ({ anzahl, namen });
const VORSCHAU = {
	neu: G(2, ['Autohof Bremgarten', 'Jühnsdorfer Heide']),
	angehaengt: G(1, ['Dorngrund Süd → Rastplatz Dorngrund']),
	aktualisiert: G(0), unveraendert: 0, von_hand: G(0), entfernt: G(0), entfernen_ausgesetzt: false,
};
const STAND = {
	eingerichtet: true, freigegeben: false, eigene: 0, angehaengt: 0,
	quelle: 'Toll Collect GmbH, Stellplatz-Informationsdienst (SID)', hinweis: '…',
};
const RP = (id: string, name: string, mehr: Record<string, unknown>) => ({
	id, name, lat: 53.26, lon: 12.14, art: 'parkplatz', stellplaetze_lkw: 15, max_laenge_m: null,
	fahrtrichtung_grad: null, richtung: null, versorgung: [], hinweis: null, aktualisiert_at: null,
	quelle: 'osm', osm_ref: null, sid_ref: null, sid_eigen: false, ...mehr,
});

async function admin(page: Page, stand: Record<string, unknown> = STAND): Promise<Aufruf[]> {
	let auftrag: Record<string, unknown> | null = null;
	let jetzt = { ...stand };
	const starten = (art: string) => () => {
		auftrag = { id: `s-${art}`, quelle: 'sid', art, land: 'DE', zustand: 'laeuft',
			gestartet: '2026-12-07T12:00:00Z', beendet: null, ergebnis: null, fehler: null };
		return auftrag;
	};
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/leitstellen/': [],
		'GET /api/leitstellen/geojson': { type: 'FeatureCollection', features: [] },
		'GET /api/leitstellen/abgleich': { aktiv: false, zentrale: null, ergebnis: null },
		'GET /api/admin/rastplaetze': { pflege: true, abgleich: null, abgleich_aktiv: false, eintraege: [
			RP('rp-osm', 'Rastplatz Dorngrund', { sid_ref: 'DE-BB-273804' }),
			RP('rp-sid', 'Autohof Bremgarten', { quelle: 'redaktion', sid_ref: 'DE-PR-700016', sid_eigen: true }),
		] },
		'GET /api/admin/rastplaetze/osm/laender': [{ code: 'DE', name: 'Deutschland' }],
		'GET /api/admin/rastplaetze/sid': () => jetzt,
		'POST /api/admin/rastplaetze/sid/vorschau': starten('vorschau'),
		'POST /api/admin/rastplaetze/sid/uebernehmen': starten('uebernehmen'),
		'PUT /api/admin/rastplaetze/sid/freigabe': (req) => {
			jetzt = { ...jetzt, freigegeben: (req.postDataJSON() as { freigegeben: boolean }).freigegeben };
			return jetzt;
		},
		'GET /api/admin/rastplaetze/osm/auftrag': () => {
			if (auftrag && auftrag.zustand === 'laeuft') {
				auftrag = { ...auftrag, zustand: 'fertig', beendet: '2026-12-07T12:00:05Z', ergebnis: VORSCHAU };
				if (auftrag.art === 'uebernehmen') jetzt = { ...jetzt, eigene: 2, angehaengt: 1 };
			}
			return auftrag;
		},
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await tab(page, 'Rastplätze').click();
	return aufrufe;
}

test('Ohne Abonnement steht da, was fehlt', async ({ page }) => {
	await admin(page, { ...STAND, eingerichtet: false });
	const box = page.getByTestId('rastplaetze-sid');
	await expect(page.getByTestId('sid-nicht-eingerichtet')).toContainText('SID_STATISCH_URL');
	await expect(box.getByRole('button', { name: '🔍 Vorschau' })).toHaveCount(0);
});

test('Vorschau, Übernehmen ohne Plan vom Client, Freigabe mit Nachfrage', async ({ page }) => {
	const aufrufe = await admin(page);
	const box = page.getByTestId('rastplaetze-sid');
	await expect(page.getByTestId('sid-freigabe-abzeichen')).toHaveText('zurückgehalten');
	await box.getByRole('button', { name: '🔍 Vorschau' }).click();

	const v = page.getByTestId('sid-vorschau');
	await expect(v.locator('[data-gruppe="neu"]')).toContainText('2 neu: Autohof Bremgarten, Jühnsdorfer Heide');
	await expect(v.locator('[data-gruppe="angehaengt"]')).toContainText('Dorngrund Süd → Rastplatz Dorngrund');
	expect(aufrufe.filter((a) => a.pfad.endsWith('/sid/uebernehmen'))).toHaveLength(0);

	page.once('dialog', (d) => void d.accept());
	await v.getByRole('button', { name: 'Übernehmen' }).click();
	await expect(page.getByTestId('sid-ergebnis')).toContainText('2 neu, 1 ergänzt, 0 aktualisiert, 0 entfernt');
	await expect(page.getByTestId('sid-ergebnis')).toContainText('erst nach der Freigabe');
	expect(aufrufe.filter((a) => a.pfad === '/api/admin/rastplaetze/sid/uebernehmen').map((a) => a.koerper)).toEqual([{}]);

	// Freigeben fragt nach, mit dem Grund.
	let frage = '';
	page.once('dialog', (d) => { frage = d.message(); void d.dismiss(); });
	await box.getByRole('button', { name: 'Freigeben …' }).click();
	expect(frage).toContain('Ziffer 4.3');
	expect(aufrufe.filter((a) => a.pfad.endsWith('/sid/freigabe'))).toHaveLength(0);

	page.once('dialog', (d) => void d.accept());
	await box.getByRole('button', { name: 'Freigeben …' }).click();
	await expect(page.getByTestId('sid-freigabe-abzeichen')).toHaveText('freigegeben');
	// Zurückhalten fragt nicht — es nimmt nur etwas weg.
	await box.getByRole('button', { name: 'Zurückhalten' }).click();
	await expect(page.getByTestId('sid-freigabe-abzeichen')).toHaveText('zurückgehalten');
	expect(aufrufe.filter((a) => a.pfad.endsWith('/sid/freigabe')).map((a) => a.koerper))
		.toEqual([{ freigegeben: true }, { freigegeben: false }]);
	await expect(box.getByRole('link', { name: 'Version 1.0' })).toHaveAttribute('href', 'https://company.toll-collect.de/go/sid-agb-lb');
});

test('Einträge aus dem SID tragen ihr Zeichen', async ({ page }) => {
	await admin(page);
	await expect(page.locator('[data-rastplatz="rp-sid"] .sid')).toHaveText('SID');
	await expect(page.locator('[data-rastplatz="rp-osm"] .sid')).toHaveText('+SID');
	await expect(page.locator('[data-rastplatz="rp-osm"] .osm')).toHaveText('OSM');
});
