import { test, expect, type Page } from '@playwright/test';
import { mockApi, GRUNDLAGE, BENUTZER, ORGS } from './kontextmenue-attrappe';

/**
 * Die Zusagen der Karte „Sicherung“ im Admin-Portal:
 * - sie zeigt die letzte Sicherung und den Bestand;
 * - ohne eingebundenes Verzeichnis erklärt sie das, statt „kein Backup“ zu behaupten;
 * - „Jetzt sichern“ schickt POST und zeigt „läuft“;
 * - ein gescheitertes Backup steht am Reiter „System“;
 * - nichts davon führt zu einem Download.
 */

const GB = 1024 ** 3;

function stand(extra: Record<string, unknown> = {}) {
	return {
		zustand: 'ok', grund: null, laeuft: false,
		letzter_lauf: {
			ergebnis: 'ok', meldung: null, ausloeser: 'timer',
			beginn: '2026-12-07T02:15:00Z', ende: '2026-12-07T02:30:00Z',
		},
		sicherungen: [
			{ ordner: '20261207-031500', beginn: '2026-12-07T02:15:00Z', ende: '2026-12-07T02:30:00Z',
				groesse_bytes: 2.4 * GB, vollstaendig: true, pruefsummen_ok: true },
			{ ordner: '20261205-031502', beginn: '2026-12-05T02:15:00Z', ende: null,
				groesse_bytes: null, vollstaendig: false, pruefsummen_ok: null },
			{ ordner: '20261101-030000', beginn: null, ende: null,
				groesse_bytes: null, vollstaendig: false, pruefsummen_ok: null },
		],
		ziel: '/opt/convoyplan/backups', aufbewahrung_tage: 14,
		letzte_erfolgreiche: '2026-12-07T02:30:00Z',
		...extra,
	};
}

async function systemReiter(page: Page, antworten: Record<string, unknown> = {}) {
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/admin/sicherung': stand(),
		...antworten,
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await page.locator('.tab', { hasText: /^System(?!übersicht)/ }).click();
	const karte = page.locator('.section', { has: page.locator('strong', { hasText: /^Sicherung$/ }) });
	await expect(karte).toBeVisible();
	return { aufrufe, karte };
}

test('zeigt letzte Sicherung und Liste', async ({ page }) => {
	const { karte } = await systemReiter(page);
	await expect(karte).toContainText('Letzte');
	await expect(karte).toContainText('Prüfsummen');
	await expect(karte).toContainText('14 Tage');
	await expect(karte).toContainText('/opt/convoyplan/backups');
	const zeile = karte.getByRole('row', { name: /20261207-031500/ });
	await expect(zeile).toContainText('2,4 GB');
	await expect(karte.getByRole('row', { name: /20261205-031502/ })).toContainText('unvollständig');
	// Alter Stand ohne Statusangaben: neutral, nicht als kaputt.
	const alt = karte.getByRole('row', { name: /20261101-030000/ });
	await expect(alt).toContainText('älterer Stand');
	await expect(alt).not.toContainText('unvollständig');
	await expect(karte).toContainText('.env');
	await expect(page.getByTestId('system-hinweis')).toHaveCount(0);
});

test('nicht eingebunden zeigt die Erklärung statt „kein Backup“', async ({ page }) => {
	const { karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': stand({
			zustand: 'nicht_eingebunden', grund: 'Sicherungsverzeichnis nicht eingebunden',
			letzter_lauf: null, sicherungen: [], ziel: null, aufbewahrung_tage: null, letzte_erfolgreiche: null,
		}),
	});
	await expect(karte).toContainText('nicht eingebunden');
	await expect(karte).not.toContainText(/kein Backup/i);
	await expect(karte.getByRole('link', { name: /Backup und Wiederherstellung/ })).toHaveAttribute('href', /Installation-und-Setup#backup-und-wiederherstellung/);
	await expect(karte.getByRole('button', { name: 'Jetzt sichern' })).toBeDisabled();
	await expect(karte).toContainText('.env');
	await expect(page.getByTestId('system-hinweis')).toHaveCount(0);
});

test('Jetzt sichern schickt POST und zeigt „läuft“', async ({ page }) => {
	let laeuft = false;
	const { aufrufe, karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': () => stand({ laeuft }),
		'POST /api/admin/sicherung/jetzt': () => { laeuft = true; return {}; },
	});
	await karte.getByRole('button', { name: 'Jetzt sichern' }).click();
	await expect.poll(() => aufrufe.filter((a) => a.methode === 'POST')).toEqual([
		{ methode: 'POST', pfad: '/api/admin/sicherung/jetzt', koerper: null },
	]);
	await expect(karte).toContainText('läuft');
	await expect(karte.getByRole('button', { name: /Sicherung läuft/ })).toBeDisabled();
});

test('eine Ablehnung (409) zeigt den Grund', async ({ page }) => {
	const { karte } = await systemReiter(page);
	await page.route('**/api/admin/sicherung/jetzt', (r) =>
		r.fulfill({ status: 409, json: { detail: 'Es läuft bereits eine Sicherung.' } }));
	await karte.getByRole('button', { name: 'Jetzt sichern' }).click();
	await expect(karte).toContainText('Es läuft bereits eine Sicherung.');
});

test('gescheitertes Backup setzt den Hinweis am Reiter System', async ({ page }) => {
	const { karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': stand({
			zustand: 'fehler', grund: 'Das letzte Backup ist gescheitert.',
			letzter_lauf: { ergebnis: 'fehler', meldung: 'pg_dump abgebrochen', ausloeser: 'timer',
				beginn: '2026-12-07T02:15:00Z', ende: '2026-12-07T02:16:00Z' },
		}),
	});
	await expect(page.getByTestId('system-hinweis')).toBeVisible();
	await expect(karte.getByTestId('sicherung-kopf-status')).toContainText('gescheitert');
	await expect(karte).toContainText('pg_dump abgebrochen');
});

test('veraltete Sicherung (Warnung) setzt ebenfalls den Hinweis', async ({ page }) => {
	await systemReiter(page, {
		'GET /api/admin/sicherung': stand({ zustand: 'warnung', grund: 'Die letzte erfolgreiche Sicherung ist älter als 48 Stunden.' }),
	});
	await expect(page.getByTestId('system-hinweis')).toBeVisible();
});

test('kein Element verlinkt eine Sicherung zum Herunterladen', async ({ page }) => {
	const { karte } = await systemReiter(page);
	await expect(karte.locator('a[download]')).toHaveCount(0);
	const hrefs = await karte.locator('a').evaluateAll((as) => as.map((a) => a.getAttribute('href') ?? ''));
	for (const h of hrefs) expect(h).not.toMatch(/20261207|\.tar|\.gz|\.sql|backups?\//i);
	await expect(karte.getByRole('button', { name: /herunterladen|download/i })).toHaveCount(0);
});
