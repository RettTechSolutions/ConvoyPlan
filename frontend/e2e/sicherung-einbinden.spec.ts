import { test, expect, type Page } from '@playwright/test';
import { mockApi, GRUNDLAGE, BENUTZER, ORGS } from './kontextmenue-attrappe';

/**
 * Die Zusagen des Assistenten „Sicherung einbinden“ (Admin → System → Sicherung):
 * - nicht eingebunden: immer der Installer-Befehl, der Assistent nur, wenn es möglich ist;
 * - ein unverändertes Ziel geht nicht mit, ein geändertes schon;
 * - die Karte fragt alle 3 s nach, höchstens 120 s, und zeigt Fehler aus dem Ergebnis.
 */

const BEFEHL = 'curl -sSL https://convoyplan.de/install.sh | bash -s -- --update --yes --dir /opt/convoyplan';

function einbinden(extra: Record<string, unknown> = {}) {
	return {
		moeglich: true, grund: null, installation: '/opt/convoyplan', ziel: '/opt/convoyplan/backups',
		ziel_quelle: 'der systemd-Unit des Timers', skripte_veraltet: false,
		timer_gefunden: true, unit_ohne_ausloeser: false, befehl: BEFEHL,
		...extra,
	};
}

function nichtEingebunden(extra: Record<string, unknown> = {}) {
	return {
		zustand: 'nicht_eingebunden', grund: 'Sicherungsverzeichnis nicht eingebunden', laeuft: false,
		letzter_lauf: null, sicherungen: [], ziel: null, aufbewahrung_tage: null, letzte_erfolgreiche: null,
		offsite: { zustand: 'nicht_eingerichtet', grund: null, laeuft: false, modus: null, aufbewahrung_tage: null,
			anbieter: null, letzte_erfolgreiche: null, letzter_lauf: null, ziele: [] },
		einbinden: einbinden(), zeitplan: null, mailversand: true, onedrive_verfuegbar: false,
		...extra,
	};
}

function eingebunden() {
	return {
		...nichtEingebunden({ zustand: 'ok', grund: null, ziel: '/srv/sich', aufbewahrung_tage: 14 }),
		letzter_lauf: { ergebnis: 'ok', meldung: null, ausloeser: 'portal',
			beginn: '2026-12-09T02:15:00Z', ende: '2026-12-09T02:30:00Z' },
		sicherungen: [{ ordner: '20261209-031500', beginn: '2026-12-09T02:15:00Z', ende: '2026-12-09T02:30:00Z',
			groesse_bytes: 1024 ** 3, vollstaendig: true, pruefsummen_ok: true }],
		letzte_erfolgreiche: '2026-12-09T02:30:00Z',
	};
}

async function systemReiter(page: Page, antworten: Record<string, unknown> = {}, uhr = false) {
	if (uhr) await page.clock.install();
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/admin/sicherung': nichtEingebunden(),
		'POST /api/admin/sicherung/einbinden': { auftrag: 'a-1' },
		'GET /api/admin/sicherung/auftraege/a-1': { status: 'offen' },
		...antworten,
	} as never);
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await page.locator('.tab', { hasText: /^System(?!übersicht)/ }).click();
	const karte = page.locator('.section', { has: page.locator('strong', { hasText: /^Sicherung$/ }) });
	await expect(karte).toBeVisible();
	return { aufrufe, karte };
}

async function assistentBis2(karte: ReturnType<Page['locator']>, ziel?: string) {
	await karte.getByRole('button', { name: 'Sicherung einbinden' }).click();
	if (ziel) await karte.getByTestId('einbinden-ziel').fill(ziel);
	await karte.getByRole('button', { name: 'Weiter' }).click();
}

test('zeigt Installer-Befehl bei nicht eingebunden', async ({ page }) => {
	const { karte } = await systemReiter(page);
	await expect(karte.getByTestId('einbinden-befehl')).toContainText(BEFEHL);
	await expect(karte).toContainText('Nur der Installer erneuert die systemd-Unit.');
	await expect(karte.getByRole('button', { name: 'Kopieren' })).toBeVisible();
	await expect(karte.getByRole('button', { name: 'Sicherung einbinden' })).toBeVisible();
});

test('Assistent schickt das geänderte Ziel', async ({ page }) => {
	const { aufrufe, karte } = await systemReiter(page);
	await karte.getByRole('button', { name: 'Sicherung einbinden' }).click();
	await expect(karte.getByTestId('einbinden-ziel')).toHaveValue('/opt/convoyplan/backups');
	await expect(karte.getByTestId('einbinden-quelle')).toContainText('der systemd-Unit des Timers');
	await karte.getByTestId('einbinden-ziel').fill('/srv/sich');
	await karte.getByRole('button', { name: 'Weiter' }).click();
	await karte.getByRole('button', { name: 'Jetzt einbinden' }).click();
	await expect.poll(() => aufrufe.filter((a) => a.pfad.endsWith('/einbinden')).length).toBe(1);
	expect(aufrufe.find((a) => a.pfad.endsWith('/einbinden'))?.koerper).toEqual({ ziel: '/srv/sich' });
});

test('Assistent ohne Änderung schickt kein Ziel', async ({ page }) => {
	const { aufrufe, karte } = await systemReiter(page);
	await assistentBis2(karte);
	await karte.getByRole('button', { name: 'Jetzt einbinden' }).click();
	await expect.poll(() => aufrufe.filter((a) => a.pfad.endsWith('/einbinden')).length).toBe(1);
	expect(aufrufe.find((a) => a.pfad.endsWith('/einbinden'))?.koerper).toEqual({});
});

test('fragt nach, bis eingebunden', async ({ page }) => {
	// Der Stand wird beim Öffnen der Seite mehrfach geladen; gezählt wird ab dem Klick.
	let auftraege = 0;
	let gestartet = false;
	let danach = 0;
	const { karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': () => (gestartet && ++danach >= 2 ? eingebunden() : nichtEingebunden()),
		'POST /api/admin/sicherung/einbinden': () => { gestartet = true; return { auftrag: 'a-1' }; },
		'GET /api/admin/sicherung/auftraege/a-1': () => { auftraege++; return { status: 'offen' }; },
	}, true);
	await assistentBis2(karte);
	await karte.getByRole('button', { name: 'Jetzt einbinden' }).click();
	await expect(karte.getByTestId('einbinden-laeuft')).toBeVisible();
	// Vor Ablauf der 3 s fragt der Assistent den Auftrag nicht ab.
	await page.clock.runFor(2_000);
	await page.waitForTimeout(100);
	expect(auftraege).toBe(0);
	await page.clock.runFor(1_500);
	await expect.poll(() => auftraege).toBe(1);
	for (let i = 0; i < 6; i++) {
		await page.clock.runFor(3_000);
		await page.waitForTimeout(100);
	}
	await expect(karte).toContainText('20261209-031500');
	await expect(karte).toContainText('/srv/sich');
	await expect(karte.getByTestId('einbinden-assistent')).toHaveCount(0);
});

test('zeigt Fehler aus dem Ergebnis', async ({ page }) => {
	const { karte } = await systemReiter(page, {
		'GET /api/admin/sicherung/auftraege/a-1': {
			status: 'fertig', ok: false, code: 'ziel_nicht_beschreibbar', meldung: 'Das Zielverzeichnis ist nicht beschreibbar.',
		},
	}, true);
	await assistentBis2(karte);
	await karte.getByRole('button', { name: 'Jetzt einbinden' }).click();
	for (let i = 0; i < 4; i++) {
		await page.clock.runFor(3_000);
		await page.waitForTimeout(100);
	}
	await expect(karte.getByRole('alert')).toContainText('Das Zielverzeichnis ist nicht beschreibbar.');
});

test('nach 120 s Hinweis statt endlosem Warten', async ({ page }) => {
	const { karte } = await systemReiter(page, {}, true);
	await assistentBis2(karte);
	await karte.getByRole('button', { name: 'Jetzt einbinden' }).click();
	await expect(karte.getByTestId('einbinden-laeuft')).toBeVisible();
	for (let i = 0; i < 60 && (await karte.getByTestId('einbinden-zeit').count()) === 0; i++) {
		await page.clock.runFor(3_000);
		await page.waitForTimeout(60);
	}
	await expect(karte.getByTestId('einbinden-zeit')).toContainText('länger als erwartet');
	await expect(karte.getByTestId('einbinden-laeuft')).toHaveCount(0);
});

test('kein Assistent ohne moeglich, aber Grund', async ({ page }) => {
	const grund = 'Der Updater sieht das Installationsverzeichnis nicht.';
	const { karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': nichtEingebunden({ einbinden: einbinden({ moeglich: false, grund }) }),
	});
	await expect(karte.getByTestId('einbinden-grund')).toContainText(grund);
	await expect(karte.getByRole('button', { name: 'Sicherung einbinden' })).toHaveCount(0);
	await expect(karte.getByTestId('einbinden-befehl')).toContainText(BEFEHL);
});

test('eingebunden: alte Unit ohne Auslöser verweist auf den Installer', async ({ page }) => {
	const { karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': {
			...eingebunden(), einbinden: einbinden({ unit_ohne_ausloeser: true, timer_gefunden: true }),
		},
	});
	await expect(karte.getByTestId('einbinden-unit-hinweis')).toContainText(BEFEHL);
	await expect(karte).toContainText('Portal');
});

test('älterer Updater ohne einbinden: Installer-Hinweis mit Ersatzbefehl und Wiki', async ({ page }) => {
	const { karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': nichtEingebunden({ einbinden: null }),
	});
	const hinweis = karte.getByTestId('einbinden-befehl');
	await expect(hinweis).toContainText('curl -sSL https://convoyplan.de/install.sh | bash');
	await expect(hinweis).toContainText('Nur der Installer erneuert die systemd-Unit.');
	await expect(karte.getByTestId('sicherung-erklaerung').getByRole('link', { name: /Backup und Wiederherstellung/ })).toHaveAttribute('href', /Installation-und-Setup#backup-und-wiederherstellung/);
	await expect(karte.getByRole('button', { name: 'Sicherung einbinden' })).toHaveCount(0);
});
