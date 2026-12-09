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
		offsite: offsite(),
		einbinden: null, zeitplan: { art: 'updater', uhrzeit: '03:15', aufbewahrung_tage: 14, tz: 'Europe/Berlin' },
		mailversand: true, onedrive_verfuegbar: false,
		...extra,
	};
}

function offsite(extra: Record<string, unknown> = {}) {
	return {
		zustand: 'nicht_eingerichtet', grund: null, laeuft: false, modus: null,
		aufbewahrung_tage: null, anbieter: null, letzte_erfolgreiche: null, letzter_lauf: null, ziele: [],
		...extra,
	};
}

function offsiteOk(extra: Record<string, unknown> = {}) {
	const flach = {
		zustand: 'ok', modus: 'anbieter', aufbewahrung_tage: 30, anbieter: 's3',
		letzte_erfolgreiche: '2026-12-07T02:41:00Z',
		letzter_lauf: {
			ergebnis: 'ok', beginn: '2026-12-07T02:35:00Z', ende: '2026-12-07T02:41:00Z',
			ordner_neu: 2, bytes_neu: 1.2 * GB, modus: 'anbieter', aufbewahrung_tage: 30,
			anbieter: 's3', meldung: null, ausloeser: 'timer', letzte_erfolgreiche: '2026-12-07T02:41:00Z',
		},
		...extra,
	};
	// Die Karte liest je Ziel aus `ziele[]`; die flachen Felder nur noch für den Gesamtzustand.
	const ziel = {
		id: 'z-1', name: 'Hauptziel', art: flach.anbieter, modus: flach.modus,
		aufbewahrung_tage: flach.aufbewahrung_tage, pausiert: false, aktiv_ab: null, aenderung_ab: null,
		hostkey: null, angelegt_von: null, zustand: flach.zustand, grund: (flach as { grund?: string }).grund ?? null,
		letzter_lauf: flach.letzter_lauf, letzte_erfolgreiche: flach.letzte_erfolgreiche, anbieter: flach.anbieter,
	};
	return offsite({ ...flach, ziele: [ziel] });
}

const SCHUTZ_ANBIETER = 'Löschen nur durch den Anbieter nach Ablauf der Sperrfrist — schützt auch, wenn der Server übernommen wird.';
const SCHUTZ_SERVER = 'Der Server räumt selbst auf. Schützt gegen Ausfall und Hoster, nicht gegen einen übernommenen Server.';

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

test('nicht eingebunden nennt den Grund des Updaters', async ({ page }) => {
	const grund = 'SICHERUNG_INSTALLATION und SICHERUNG_ZIEL fehlen in der .env — Installer erneut ausführen.';
	const { karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': stand({
			zustand: 'nicht_eingebunden', grund,
			letzter_lauf: null, sicherungen: [], ziel: null, aufbewahrung_tage: null, letzte_erfolgreiche: null,
		}),
	});
	await expect(karte.getByTestId('sicherung-erklaerung')).toContainText(grund);
	await expect(karte).not.toContainText('CONVOYPLAN_DIR');
	await expect(karte).not.toContainText(/Compose-Datei/);
});

test('ohne Spiegel neutral: der Updater meldet gerade keinen Stand', async ({ page }) => {
	const grund = 'Der Updater meldet gerade keinen Sicherungsstand (seit über 10 Minuten keine Aktualisierung).';
	const { karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': stand({
			zustand: 'updater_alt', grund,
			letzter_lauf: null, sicherungen: [], ziel: null, aufbewahrung_tage: null, letzte_erfolgreiche: null,
		}),
	});
	await expect(karte.getByTestId('sicherung-erklaerung')).toContainText(grund);
	await expect(karte).not.toContainText(/zu alte Version/);
	await expect(karte.getByRole('button', { name: 'Jetzt sichern' })).toBeDisabled();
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

test('eine Ablehnung (409) zeigt den Grund und lädt den Stand neu', async ({ page }) => {
	let gets = 0;
	let abgelehnt = false;
	const { karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': () => { gets++; return stand({ laeuft: abgelehnt }); },
	});
	await page.route('**/api/admin/sicherung/jetzt', (r) => {
		abgelehnt = true;
		return r.fulfill({ status: 409, json: { detail: 'Es läuft bereits eine Sicherung.' } });
	});
	await expect.poll(() => gets).toBeGreaterThan(0);
	const vorher = gets;
	await karte.getByRole('button', { name: 'Jetzt sichern' }).click();
	await expect(karte).toContainText('Es läuft bereits eine Sicherung.');
	await expect.poll(() => gets).toBeGreaterThan(vorher);
	await expect(karte.getByTestId('sicherung-kopf-status')).toContainText('läuft');
});

test('nach dem Anstoßen fragt die Karte nach, bis der Lauf beginnt — der Knopf bleibt gesperrt', async ({ page }) => {
	// Der Updater greift den Auftrag erst in seiner nächsten Runde auf (bis 10 s);
	// die erste Antwort nach dem 202 sagt deshalb noch nicht „läuft“.
	await page.clock.install();
	let gets = 0;
	let laeuftAb = Infinity;
	let fertig = false;
	const { karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': () => { gets++; return stand({ laeuft: !fertig && gets >= laeuftAb }); },
		'POST /api/admin/sicherung/jetzt': () => { laeuftAb = gets + 3; return {}; },
	});
	const knopf = karte.locator('.section-header button');
	await karte.getByRole('button', { name: 'Jetzt sichern' }).click();
	await expect.poll(() => gets).toBeGreaterThanOrEqual(laeuftAb - 2);
	await expect(knopf).toBeDisabled();
	await expect(karte.getByTestId('sicherung-kopf-status')).toHaveCount(0);
	for (let i = 0; i < 3 && gets < laeuftAb; i++) {
		await page.clock.runFor(3_000);
		await expect(knopf).toBeDisabled();
	}
	await expect(karte.getByTestId('sicherung-kopf-status')).toContainText('läuft');
	await expect(knopf).toBeDisabled();

	// Solange er läuft, alle 10 s; danach ist der Knopf wieder frei.
	fertig = true;
	const bisher = gets;
	await page.clock.runFor(10_000);
	await expect.poll(() => gets).toBeGreaterThan(bisher);
	await expect(karte.getByRole('button', { name: 'Jetzt sichern' })).toBeEnabled();
	await expect(karte.getByTestId('sicherung-kopf-status')).toHaveCount(0);
});

test('beginnt nach dem Anstoßen nichts, gibt die Karte den Knopf nach einer Minute wieder frei', async ({ page }) => {
	await page.clock.install();
	let gets = 0;
	const { karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': () => { gets++; return stand(); },
		'POST /api/admin/sicherung/jetzt': {},
	});
	const knopf = karte.locator('.section-header button');
	await knopf.click();
	await page.clock.runFor(30_000);
	await expect(knopf).toBeDisabled();
	const nachHalberMinute = gets;
	await page.clock.runFor(31_000);
	await expect(knopf).toBeEnabled();
	await expect(knopf).toHaveText('Jetzt sichern');
	expect(nachHalberMinute).toBeGreaterThan(3);
	// Danach kein Nachfragen mehr.
	const danach = gets;
	await page.clock.runFor(20_000);
	expect(gets).toBe(danach);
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

// ── Kopie außer Haus ─────────────────────────────────────────────────────────

function offsiteAbschnitt(karte: ReturnType<Page['locator']>) {
	return karte.getByTestId('offsite');
}

test('kopie außer Haus zeigt Schutzstufe anbieter', async ({ page }) => {
	const { karte } = await systemReiter(page, { 'GET /api/admin/sicherung': stand({ offsite: offsiteOk() }) });
	const o = offsiteAbschnitt(karte);
	await expect(o).toContainText('Kopie außer Haus');
	await expect(o.getByTestId('offsite-schutz')).toContainText(SCHUTZ_ANBIETER);
	await expect(o.getByTestId('ziel-art')).toHaveText('S3');
	await expect(o).toContainText('2 Ordner');
	await expect(o).toContainText('1,2 GB');
	await expect(o.getByTestId('offsite-status')).toContainText('ok');
});

test('kopie außer Haus zeigt Schutzstufe server', async ({ page }) => {
	const { karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': stand({ offsite: offsiteOk({ modus: 'server' }) }),
	});
	await expect(offsiteAbschnitt(karte).getByTestId('offsite-schutz')).toContainText(SCHUTZ_SERVER);
	await expect(offsiteAbschnitt(karte).getByTestId('offsite-schutz')).not.toContainText('Anbieter nach Ablauf');
});

test('nicht eingerichtet ist ein Hinweis, kein Reiter-Hinweis', async ({ page }) => {
	const { karte } = await systemReiter(page);
	const o = offsiteAbschnitt(karte);
	await expect(o).toContainText('Keine Kopie außer Haus eingerichtet');
	await expect(o.getByRole('link')).toHaveAttribute('href', /github\.com\/RettTechSolutions\/ConvoyPlan\/wiki\//);
	await expect(o.getByRole('button', { name: 'Jetzt hochladen' })).toBeDisabled();
	await expect(page.getByTestId('system-hinweis')).toHaveCount(0);
});

test('nicht eingerichtet nennt den Grund des Updaters', async ({ page }) => {
	const grund = 'scripts/offsite.sh fehlt — Installer erneut ausführen';
	const { karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': stand({ offsite: offsite({ grund }) }),
	});
	await expect(offsiteAbschnitt(karte).getByTestId('offsite-grund')).toContainText(grund);
	// der Standardtext wiederholt nur, was die Karte ohnehin sagt
	const { karte: k2 } = await systemReiter(page, {
		'GET /api/admin/sicherung': stand({ offsite: offsite({ grund: 'Nicht eingerichtet.' }) }),
	});
	await expect(offsiteAbschnitt(k2).getByTestId('offsite-grund')).toHaveCount(0);
});

test('schlüsselhinweis immer sichtbar, auch ohne Einrichtung', async ({ page }) => {
	for (const o of [offsite(), offsiteOk()]) {
		const { karte } = await systemReiter(page, { 'GET /api/admin/sicherung': stand({ offsite: o }) });
		const h = offsiteAbschnitt(karte).getByTestId('offsite-schluessel');
		await expect(h).toContainText('rclone.conf');
		await expect(h).toContainText('nur auf dem Server');
		await expect(h).toContainText('getrennt');
		await page.goto('about:blank');
	}
});

test('Jetzt hochladen schickt POST und zeigt läuft (mit Nachfragen)', async ({ page }) => {
	await page.clock.install();
	let gets = 0;
	let laeuftAb = Infinity;
	const { aufrufe, karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': () => {
			gets++;
			return stand({ offsite: offsiteOk({ laeuft: gets >= laeuftAb }) });
		},
		'POST /api/admin/sicherung/hochladen': () => { laeuftAb = gets + 3; return {}; },
	});
	const knopf = karte.getByRole('button', { name: 'Jetzt hochladen' });
	await knopf.click();
	await expect.poll(() => aufrufe.filter((a) => a.methode === 'POST')).toEqual([
		{ methode: 'POST', pfad: '/api/admin/sicherung/hochladen', koerper: null },
	]);
	await expect(karte.getByRole('button', { name: /Upload startet/ })).toBeDisabled();
	for (let i = 0; i < 4 && gets < laeuftAb; i++) await page.clock.runFor(3_000);
	await expect(offsiteAbschnitt(karte).getByTestId('offsite-status')).toContainText('läuft');
	await expect(karte.getByRole('button', { name: /Upload läuft/ })).toBeDisabled();
});

test('409 beim Hochladen zeigt den Grund', async ({ page }) => {
	const { karte } = await systemReiter(page, { 'GET /api/admin/sicherung': stand({ offsite: offsiteOk() }) });
	await page.route('**/api/admin/sicherung/hochladen', (r) =>
		r.fulfill({ status: 409, json: { detail: 'Es läuft bereits ein Upload.' } }));
	await karte.getByRole('button', { name: 'Jetzt hochladen' }).click();
	await expect(offsiteAbschnitt(karte)).toContainText('Es läuft bereits ein Upload.');
});

test('fehlgeschlagener Upload setzt system-hinweis', async ({ page }) => {
	const { karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': stand({
			offsite: offsiteOk({
				zustand: 'fehler', grund: 'Der letzte Upload ist gescheitert.',
				letzter_lauf: {
					ergebnis: 'fehler', beginn: '2026-12-07T02:35:00Z', ende: '2026-12-07T02:36:00Z',
					ordner_neu: 0, bytes_neu: 0, modus: 'anbieter', aufbewahrung_tage: 30, anbieter: 's3',
					meldung: 'Ziel nicht erreichbar', ausloeser: 'timer', letzte_erfolgreiche: '2026-12-06T02:41:00Z',
				},
			}),
		}),
	});
	await expect(page.getByTestId('system-hinweis')).toBeVisible();
	await expect(offsiteAbschnitt(karte).getByTestId('offsite-status')).toContainText('gescheitert');
	await expect(offsiteAbschnitt(karte)).toContainText('Ziel nicht erreichbar');
});

test('veraltete Kopie außer Haus (Warnung) setzt den Hinweis', async ({ page }) => {
	await systemReiter(page, {
		'GET /api/admin/sicherung': stand({ offsite: offsiteOk({ zustand: 'warnung', grund: 'Seit über 48 Stunden kein erfolgreicher Upload.' }) }),
	});
	await expect(page.getByTestId('system-hinweis')).toBeVisible();
});

test('Anbietertyp hübsch, Unbekanntes unverändert', async ({ page }) => {
	const { karte } = await systemReiter(page, {
		'GET /api/admin/sicherung': stand({ offsite: offsiteOk({ anbieter: 'onedrive' }) }),
	});
	await expect(offsiteAbschnitt(karte).getByTestId('ziel-art')).toHaveText('OneDrive');
	const { karte: k2 } = await systemReiter(page, {
		'GET /api/admin/sicherung': stand({ offsite: offsiteOk({ anbieter: 'exotisch' }) }),
	});
	await expect(offsiteAbschnitt(k2).getByTestId('ziel-art')).toHaveText('exotisch');
});

test('Kopie außer Haus zeigt keine Zielangaben', async ({ page }) => {
	const geheim = 'convoyplan-offsite:geheim-bucket/pfad';
	const lauf = {
		ergebnis: 'ok', beginn: '2026-12-07T02:35:00Z', ende: '2026-12-07T02:41:00Z',
		ordner_neu: 2, bytes_neu: GB, modus: 'anbieter', aufbewahrung_tage: 30, anbieter: 's3',
		meldung: 'Hochgeladen', ausloeser: 'timer', letzte_erfolgreiche: '2026-12-07T02:41:00Z',
		remote: geheim, bucket: 'geheim-bucket',
	};
	const wiki = /^https:\/\/github\.com\/RettTechSolutions\/ConvoyPlan\/wiki\//;
	for (const o of [
		offsiteOk({ remote: geheim, bucket: 'geheim-bucket', pfad: 'geheim-bucket/pfad', letzter_lauf: lauf }),
		offsite({ remote: geheim, bucket: 'geheim-bucket' }),
	]) {
		const { karte } = await systemReiter(page, { 'GET /api/admin/sicherung': stand({ offsite: o }) });
		const abschnitt = offsiteAbschnitt(karte);
		await expect(abschnitt).toBeVisible();
		expect(await page.content()).not.toContain('geheim-bucket');
		const text = (await abschnitt.innerText()).toLowerCase();
		expect(text).not.toMatch(/convoyplan-offsite|convoyplan-ziel|bucket|s3:\/\//);
		const hrefs = await abschnitt.locator('a').evaluateAll((as) => as.map((a) => a.getAttribute('href') ?? ''));
		for (const h of hrefs) expect(h).toMatch(wiki);
		await expect(abschnitt.locator('a[download]')).toHaveCount(0);
		await page.goto('about:blank');
	}
});
