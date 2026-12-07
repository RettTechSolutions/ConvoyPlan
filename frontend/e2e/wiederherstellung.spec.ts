import { test, expect, type Page } from '@playwright/test';
import { mockApi, GRUNDLAGE, MITGLIEDER, ORG, SLUG, tab, type Antwort } from './kontextmenue-attrappe';

// Org-Admin → Wiederherstellung: gelöschte Konvois und Fahrzeuge aus einem
// Wiederherstellungspunkt zurückholen (backend/app/api/routes/org_wiederherstellung.py).
//
// Zusagen, die man einem Bildschirmfoto nicht ansieht:
// - Zurückgeschickt wird **genau** die Auswahl, nicht alles, was fehlt.
// - Ein Fahrzeug, dessen früherer Konvoi läuft, steht als „nicht wieder
//   eingeplant" da — samt Grund vom Server, bevor jemand klickt.
// - Hat ein anderer Admin schon zurückgeholt (409), sagt die Seite das und
//   lädt die Liste neu, statt mit der alten weiterzumachen.

test.use({ timezoneId: 'Europe/Berlin' });

const BASIS = '/api/org/wiederherstellung/punkte';

const PUNKTE = [
	{
		id: 'p-neu', erstellt_at: '2026-12-07T01:30:00Z', geprueft_at: '2026-12-07T09:00:00Z',
		anlass: 'zeitplan', erstellt_von_name: null, anzahl_konvois: 3, anzahl_fahrzeuge: 5, groesse_bytes: 12345,
	},
	{
		id: 'p-alt', erstellt_at: '2026-12-06T10:15:00Z', geprueft_at: '2026-12-06T10:15:00Z',
		anlass: 'manuell', erstellt_von_name: 'Anna Lutz', anzahl_konvois: 4, anzahl_fahrzeuge: 6, groesse_bytes: 15000,
	},
];

const FEHLEND = {
	konvois: [
		{ id: 'k-nord', name: 'Verlegung Nord', wegpunkte: 3, fahrzeuge: 2, unterkonvois_heute: ['Nord – Teil 2'] },
		{ id: 'k-west', name: 'Übung West', wegpunkte: 1, fahrzeuge: 0, unterkonvois_heute: [] },
	],
	fahrzeuge: [
		{
			id: 'v-hlf', name: 'HLF 20', war_in: [
				{ id: 'k-sued', name: 'Übung Süd', wird_eingeplant: false, grund: 'Konvoi läuft' },
				{ id: 'k-ost', name: 'Bereitstellung Ost', wird_eingeplant: true, grund: null },
			],
		},
		{ id: 'v-mtw', name: 'MTW', war_in: [] },
	],
};

const LEER = { konvois: [], fahrzeuge: [] };

async function oeffnen(page: Page, extra: Record<string, Antwort> = {}) {
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		[`GET /api/organizations/${ORG}/members`]: MITGLIEDER,
		[`GET ${BASIS}`]: PUNKTE,
		[`GET ${BASIS}/p-neu/fehlend`]: FEHLEND,
		[`GET ${BASIS}/p-alt/fehlend`]: LEER,
		...extra,
	});
	await page.goto(`/o/${SLUG}/admin`, { waitUntil: 'domcontentloaded' });
	await expect(page.getByRole('cell', { name: 'anna@example.org' })).toBeVisible();
	await tab(page, 'Wiederherstellung').click();
	return aufrufe;
}

test('zeigt fehlende Konvois und Fahrzeuge des gewählten Punkts', async ({ page }) => {
	await oeffnen(page);

	// Der neueste Punkt ist gewählt; „unverändert seit" nur, wo geprüft ≠ erstellt.
	const punkte = page.getByRole('radiogroup', { name: 'Wiederherstellungspunkte' });
	const neu = punkte.getByRole('radio').first();
	await expect(neu).toBeChecked();
	await expect(punkte.getByTestId('punkt').first()).toContainText('unverändert seit');
	await expect(punkte.getByTestId('punkt').nth(1)).not.toContainText('unverändert seit');
	await expect(punkte.getByTestId('punkt').nth(1)).toContainText('Anna Lutz');

	const liste = page.getByTestId('fehlend');
	await expect(liste).toContainText('heute nicht mehr vorhanden');
	await expect(liste.getByRole('checkbox', { name: /Verlegung Nord/ })).not.toBeChecked();
	await expect(liste.getByRole('checkbox', { name: /Übung West/ })).toBeVisible();
	await expect(liste.getByRole('checkbox', { name: /HLF 20/ })).toBeVisible();
	await expect(liste.getByRole('checkbox', { name: /MTW/ })).toBeVisible();
	await expect(liste).toContainText('Nord – Teil 2');

	// Ohne Auswahl kein Zurückholen.
	await expect(page.getByRole('button', { name: 'Ausgewählte wiederherstellen' })).toBeDisabled();

	// Älterer Punkt: nichts fehlt.
	await punkte.getByRole('radio').nth(1).check();
	await expect(page.getByText('Nichts fehlt gegenüber diesem Stand.')).toBeVisible();
});

test('schickt genau die angekreuzten IDs', async ({ page }) => {
	let geladen = 0;
	const aufrufe = await oeffnen(page, {
		[`GET ${BASIS}/p-neu/fehlend`]: () => (geladen++ === 0 ? FEHLEND : LEER),
		[`POST ${BASIS}/p-neu/wiederherstellen`]: {
			konvois: 1, fahrzeuge: 1,
			hinweise: ['Fahrzeug „HLF 20“ wird in „Übung Süd“ nicht wieder eingeplant: Konvoi läuft.'],
		},
	});
	const liste = page.getByTestId('fehlend');
	await liste.getByRole('checkbox', { name: /Verlegung Nord/ }).check();
	await liste.getByRole('checkbox', { name: /HLF 20/ }).check();
	await page.getByRole('button', { name: 'Ausgewählte wiederherstellen' }).click();

	await expect(page.getByTestId('ergebnis')).toContainText('1 Konvoi und 1 Fahrzeug wiederhergestellt');
	await expect(page.getByTestId('ergebnis')).toContainText('nicht wieder eingeplant: Konvoi läuft');
	const post = aufrufe.filter((a) => a.pfad.endsWith('/wiederherstellen'));
	expect(post).toEqual([
		{ methode: 'POST', pfad: `${BASIS}/p-neu/wiederherstellen`, koerper: { konvois: ['k-nord'], fahrzeuge: ['v-hlf'] } },
	]);
	// Danach neu geladen.
	await expect(page.getByText('Nichts fehlt gegenüber diesem Stand.')).toBeVisible();
});

test('ein Fahrzeug in einem laufenden Konvoi wird als nicht wieder eingeplant genannt', async ({ page }) => {
	await oeffnen(page);
	const hlf = page.getByTestId('fehlend').getByTestId('fahrzeug').filter({ hasText: 'HLF 20' });
	await expect(hlf).toContainText('war in:');
	await expect(hlf).toContainText('Übung Süd — nicht wieder eingeplant: Konvoi läuft');
	await expect(hlf).toContainText('Bereitstellung Ost — wird wieder eingeplant');
});

test('409 zeigt „wurde inzwischen schon wiederhergestellt“ und lädt neu', async ({ page }) => {
	let geladen = 0;
	await oeffnen(page, {
		[`GET ${BASIS}/p-neu/fehlend`]: () => (geladen++ === 0 ? FEHLEND : { ...FEHLEND, konvois: [FEHLEND.konvois[1]] }),
	});
	await page.route(`**${BASIS}/p-neu/wiederherstellen`, (route) =>
		route.fulfill({
			status: 409,
			json: { detail: { meldung: 'Ein Teil der Auswahl ist nicht mehr gelöscht — bitte neu laden.', ids: ['k-nord'] } },
		}),
	);
	const liste = page.getByTestId('fehlend');
	await liste.getByRole('checkbox', { name: /Verlegung Nord/ }).check();
	await page.getByRole('button', { name: 'Ausgewählte wiederherstellen' }).click();

	await expect(page.getByRole('alert')).toContainText('„Verlegung Nord“ wurde inzwischen schon wiederhergestellt');
	await expect(liste.getByRole('checkbox', { name: /Verlegung Nord/ })).toHaveCount(0);
	await expect(liste.getByRole('checkbox', { name: /Übung West/ })).toBeVisible();
	expect(geladen).toBe(2);
});

test('„Jetzt Punkt anlegen" zeigt die Grenze des Servers', async ({ page }) => {
	await oeffnen(page);
	await page.route(`**${BASIS}`, (route) =>
		route.request().method() === 'POST'
			? route.fulfill({ status: 429, json: { detail: 'Heute wurden schon 5 Punkte von Hand angelegt. Der nächste entsteht automatisch heute Nacht.' } })
			: route.fallback(),
	);
	await page.getByRole('button', { name: 'Jetzt Punkt anlegen' }).click();
	await expect(page.getByRole('alert')).toContainText('Heute wurden schon 5 Punkte von Hand angelegt');
});
