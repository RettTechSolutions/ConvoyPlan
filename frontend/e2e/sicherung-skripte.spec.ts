import { test, expect, type Page } from '@playwright/test';
import { mockApi, GRUNDLAGE, BENUTZER, ORGS } from './kontextmenue-attrappe';
import { artenAusliefern } from './offsite-arten-attrappe';

/**
 * „Skripte aktualisieren“ (Admin → System → Sicherung): der Knopf steht nur, wenn der Status
 * ihn anbietet, nennt die fehlenden Ziele mit Namen, verlangt erneute Anmeldung und bleibt
 * gesperrt, bis der Status nichts mehr anbietet; ein gescheiterter Auftrag zeigt seine Meldung. Gelingt der
 * Auftrag und fehlen danach dieselben Ziele, hat das Release des Kanals sie nicht: das steht da, statt
 * nach zwei Minuten „dauert länger“ und denselben Knopf noch einmal anzubieten.
 */

const JETZT = '2026-12-10T12:00:00Z';

function stand(skripte: Record<string, unknown> | null) {
	return {
		zustand: 'ok', grund: null, laeuft: false,
		letzter_lauf: { ergebnis: 'ok', meldung: null, ausloeser: 'zeitplan', beginn: JETZT, ende: JETZT },
		sicherungen: [], ziel: '/srv/sich', aufbewahrung_tage: 14, letzte_erfolgreiche: JETZT,
		offsite: { zustand: 'nicht_eingerichtet', grund: null, laeuft: false, modus: null, aufbewahrung_tage: null,
			anbieter: null, letzte_erfolgreiche: null, letzter_lauf: null, ziele: [] },
		einbinden: null,
		zeitplan: { art: 'updater', uhrzeit: '02:30', aufbewahrung_tage: 14, tz: 'Europe/Berlin' },
		mailversand: true, onedrive_verfuegbar: false,
		...(skripte ? { skripte } : {}),
	};
}

const ANGEBOTEN = { angeboten: true, fehlende_typen: ['drive', 'unbekannt_x'], veraltet: false };

async function karteOeffnen(
	page: Page,
	antworten: Record<string, unknown> = {},
	nachher: (page: Page) => Promise<void> = () => artenAusliefern(page),
) {
	await page.clock.setFixedTime(JETZT);
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/admin/sicherung': stand(ANGEBOTEN),
		'POST /api/admin/sicherung/skripte': { auftrag: 's-1' },
		'GET /api/admin/sicherung/auftraege/s-1': { status: 'offen' },
		'POST /api/admin/sicherung/bestaetigen': { bestaetigung: 'tok-9', gueltig_bis: '2026-12-10T12:05:00Z' },
		...antworten,
	} as never);
	// Routen gelten in umgekehrter Reihenfolge: Eigenes kommt nach `mockApi`.
	await nachher(page);
	const kopfzeilen: Record<string, Record<string, string>[]> = {};
	await page.route('**/api/admin/sicherung/**', (route) => {
		const r = route.request();
		(kopfzeilen[`${r.method()} ${new URL(r.url()).pathname}`] ??= []).push(r.headers());
		return route.fallback();
	});
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await page.locator('.tab', { hasText: /^System(?!übersicht)/ }).click();
	const karte = page.locator('.section', { has: page.locator('strong', { hasText: /^Sicherung$/ }) });
	await expect(karte).toBeVisible();
	return { aufrufe, kopfzeilen, karte };
}

const gesendet = (aufrufe: { pfad: string }[], ende: string) => aufrufe.filter((a) => a.pfad.endsWith(ende));

async function anmelden(karte: ReturnType<Page['locator']>) {
	await karte.getByTestId('skripte-aktualisieren').click();
	await karte.getByTestId('erneut-passwort').fill('geheim');
	await karte.getByRole('button', { name: 'Bestätigen' }).click();
}

test('ohne angeboten kein Knopf (auch ohne das Feld)', async ({ page }) => {
	const { karte } = await karteOeffnen(page, {
		'GET /api/admin/sicherung': stand({ angeboten: false, fehlende_typen: ['drive'], veraltet: true }),
	});
	await expect(karte.getByTestId('skripte-aktualisieren')).toHaveCount(0);
});

test('ältere Server ohne skripte: kein Knopf', async ({ page }) => {
	const { karte } = await karteOeffnen(page, { 'GET /api/admin/sicherung': stand(null) });
	await expect(karte.getByTestId('skripte-aktualisieren')).toHaveCount(0);
});

test('fehlende Typen werden mit Namen genannt, Unbekanntes mit Schlüssel', async ({ page }) => {
	const { karte } = await karteOeffnen(page, {
		'GET /api/admin/sicherung': stand({ angeboten: true, fehlende_typen: ['gdrive', 'unbekannt_x'], veraltet: false }),
	});
	await expect(karte.getByTestId('skripte-text')).toContainText('Google Drive');
	await expect(karte.getByTestId('skripte-text')).toContainText('unbekannt_x');
});

test('veraltete Skripte ohne fehlende Typen: eigener Text', async ({ page }) => {
	const { karte } = await karteOeffnen(page, {
		'GET /api/admin/sicherung': stand({ angeboten: true, fehlende_typen: [], veraltet: true }),
	});
	await expect(karte.getByTestId('skripte-text')).toHaveText('Die Sicherungsskripte auf dem Server sind veraltet.');
});

test('Klick verlangt erneute Anmeldung, danach geht der Aufruf mit Token hinaus und der Knopf bleibt gesperrt', async ({ page }) => {
	const { aufrufe, kopfzeilen, karte } = await karteOeffnen(page);
	await karte.getByTestId('skripte-aktualisieren').click();
	expect(gesendet(aufrufe, '/skripte')).toHaveLength(0);
	await karte.getByTestId('erneut-passwort').fill('geheim');
	await karte.getByRole('button', { name: 'Bestätigen' }).click();
	await expect.poll(() => gesendet(aufrufe, '/skripte').length).toBe(1);
	expect(kopfzeilen['POST /api/admin/sicherung/skripte'][0]['x-sicherung-bestaetigung']).toBe('tok-9');
	await expect(karte.getByTestId('skripte-aktualisieren')).toBeDisabled();
	await expect(karte.getByTestId('skripte-aktualisieren')).toContainText('werden aktualisiert');
});

test('Knopf bleibt gesperrt, bis der Status nichts mehr anbietet', async ({ page }) => {
	let fertig = false;
	const { karte } = await karteOeffnen(page, {}, async (p) => {
		await artenAusliefern(p);
		await p.route('**/api/admin/sicherung', (route) =>
			route.request().method() === 'GET'
				? route.fulfill({ json: stand(fertig ? { angeboten: false, fehlende_typen: [], veraltet: false } : ANGEBOTEN) })
				: route.fallback());
	});
	await anmelden(karte);
	const knopf = karte.getByTestId('skripte-aktualisieren');
	await expect(knopf).toBeDisabled();
	await expect(knopf).toBeDisabled();
	fertig = true;
	await expect(karte.getByTestId('skripte')).toHaveCount(0, { timeout: 10_000 });
});

test('Auftrag gelungen, Release kennt die Ziele auch nicht: Hinweis auf den Kanal statt Zeitüberschreitung', async ({ page }) => {
	const { aufrufe, karte } = await karteOeffnen(page, {
		'GET /api/admin/sicherung/auftraege/s-1': { status: 'fertig', ok: true },
	});
	await anmelden(karte);
	await expect(karte.getByTestId('skripte-kanal')).toContainText('enthält die genannten Ziele noch nicht', { timeout: 30_000 });
	await expect(karte.getByTestId('skripte-fehler')).toHaveCount(0);
	// nicht im Kreis: kein neuer Versuch angeboten
	await expect(karte.getByTestId('skripte-aktualisieren')).toBeDisabled();
	expect(gesendet(aufrufe, '/skripte')).toHaveLength(1);
});

test('Auftrag gelungen und Stand bewegt sich: kein Hinweis auf den Kanal', async ({ page }) => {
	let ergebnisGeholt = false;
	const { karte } = await karteOeffnen(page, {}, async (p) => {
		await artenAusliefern(p);
		await p.route('**/api/admin/sicherung/auftraege/s-1', (route) => {
			ergebnisGeholt = true;
			return route.fulfill({ json: { status: 'fertig', ok: true } });
		});
		await p.route('**/api/admin/sicherung', (route) =>
			route.request().method() === 'GET'
				? route.fulfill({ json: stand(ergebnisGeholt ? { angeboten: true, fehlende_typen: ['unbekannt_x'], veraltet: false } : ANGEBOTEN) })
				: route.fallback());
	});
	await anmelden(karte);
	await expect(karte.getByTestId('skripte-text')).toHaveText(/: unbekannt_x\.$/, { timeout: 15_000 });
	await expect(karte.getByTestId('skripte-aktualisieren')).toBeEnabled({ timeout: 15_000 });
	await expect(karte.getByTestId('skripte-kanal')).toHaveCount(0);
	await expect(karte.getByTestId('skripte-fehler')).toHaveCount(0);
});

test('Auftrag gelungen, aber kein Neuladen gelingt: kein Hinweis auf den Kanal, sondern auf das Neuladen', async ({ page }) => {
	let ergebnisGeholt = false;
	const { karte } = await karteOeffnen(page, {}, async (p) => {
		await artenAusliefern(p);
		await p.route('**/api/admin/sicherung/auftraege/s-1', (route) => {
			ergebnisGeholt = true;
			return route.fulfill({ json: { status: 'fertig', ok: true } });
		});
		await p.route('**/api/admin/sicherung', (route) =>
			route.request().method() !== 'GET' ? route.fallback()
				: ergebnisGeholt ? route.fulfill({ status: 503, json: { detail: 'Dienst nicht erreichbar' } })
					: route.fulfill({ json: stand(ANGEBOTEN) }));
	});
	await anmelden(karte);
	await expect(karte.getByTestId('skripte-fehler')).toContainText('ließ sich aber nicht laden', { timeout: 30_000 });
	await expect(karte.getByTestId('skripte-kanal')).toHaveCount(0);
});

test('Ergebnis download zeigt eine Meldung', async ({ page }) => {
	const { karte } = await karteOeffnen(page, {
		'GET /api/admin/sicherung/auftraege/s-1': { status: 'fertig', ok: false, code: 'download' },
	});
	await anmelden(karte);
	await expect(karte.getByTestId('skripte-fehler')).toContainText('nicht vom Release geladen', { timeout: 10_000 });
	await expect(karte.getByTestId('skripte-aktualisieren')).toBeEnabled();
});

test('409 zeigt die Meldung und lädt den Stand neu', async ({ page }) => {
	let statusAbrufe = 0;
	const { karte } = await karteOeffnen(page, {}, async (p) => {
		await artenAusliefern(p);
		await p.route('**/api/admin/sicherung', (route) => {
			if (route.request().method() === 'GET') statusAbrufe++;
			return route.fallback();
		});
		await p.route('**/api/admin/sicherung/skripte', (route) =>
			route.fulfill({ status: 409, json: { detail: { grund: 'beschaeftigt', meldung: 'Gerade läuft ein Update.' } } }));
	});
	const vorher = statusAbrufe;
	await anmelden(karte);
	await expect(karte.getByTestId('skripte-fehler')).toContainText('Gerade läuft ein Update.');
	await expect.poll(() => statusAbrufe).toBeGreaterThan(vorher);
});
