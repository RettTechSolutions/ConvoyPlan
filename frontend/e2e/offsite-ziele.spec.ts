import { test, expect, type Page } from '@playwright/test';
import { mockApi, GRUNDLAGE, BENUTZER, ORGS } from './kontextmenue-attrappe';

/**
 * Die Zusagen der Liste „Kopie außer Haus“ (Admin → System → Sicherung):
 * - jedes Ziel mit Zustand, Schutzstufe und Datum, an dem es oder seine Änderung wirksam wird;
 * - Pausieren, Fortsetzen, Abbrechen, Entfernen schicken je den richtigen Aufruf;
 * - Abbrechen braucht keine erneute Anmeldung, eine Änderung, die das Backend verzögert, schon;
 * - ohne Mailversand steht der Hinweis;
 * - nichts davon führt zu einem Download.
 */

const GB = 1024 ** 3;
const SCHUTZ_ANBIETER = 'Löschen nur durch den Anbieter nach Ablauf der Sperrfrist — schützt auch, wenn der Server übernommen wird.';
const SCHUTZ_SERVER = 'Der Server räumt selbst auf. Schützt gegen Ausfall und Hoster, nicht gegen einen übernommenen Server.';
const SZ = '/api/admin/sicherung';

function ziel(extra: Record<string, unknown> = {}) {
	return {
		id: 'z-1', name: 'Bucket Frankfurt', art: 's3', modus: 'anbieter', aufbewahrung_tage: 30,
		pausiert: false, aktiv_ab: null, aenderung_ab: null, hostkey: null, angelegt_von: 'super@example.org',
		zustand: 'ok', grund: null,
		letzter_lauf: { ergebnis: 'ok', beginn: '2026-12-07T02:35:00Z', ende: '2026-12-07T02:41:00Z',
			ordner_neu: 2, bytes_neu: 1.2 * GB, modus: 'anbieter', aufbewahrung_tage: 30, anbieter: 's3',
			meldung: null, ausloeser: 'timer', letzte_erfolgreiche: '2026-12-07T02:41:00Z' },
		letzte_erfolgreiche: '2026-12-07T02:41:00Z', anbieter: 's3',
		...extra,
	};
}

function stand(ziele: unknown[], extra: Record<string, unknown> = {}, offsiteExtra: Record<string, unknown> = {}) {
	return {
		zustand: 'ok', grund: null, laeuft: false,
		letzter_lauf: { ergebnis: 'ok', meldung: null, ausloeser: 'timer', beginn: '2026-12-07T02:15:00Z', ende: '2026-12-07T02:30:00Z' },
		sicherungen: [], ziel: '/opt/convoyplan/backups', aufbewahrung_tage: 14, letzte_erfolgreiche: '2026-12-07T02:30:00Z',
		offsite: { zustand: ziele.length ? 'ok' : 'nicht_eingerichtet', grund: null, laeuft: false, modus: null,
			aufbewahrung_tage: null, anbieter: null, letzte_erfolgreiche: null, letzter_lauf: null, ziele, ...offsiteExtra },
		einbinden: null, zeitplan: { art: 'updater', uhrzeit: '03:15', aufbewahrung_tage: 14, tz: 'Europe/Berlin' },
		mailversand: true, onedrive_verfuegbar: false,
		...extra,
	};
}

async function system(page: Page, antworten: Record<string, unknown> = {}) {
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		[`GET ${SZ}/auftraege/a-1`]: { status: 'fertig', ok: true },
		...antworten,
	} as never);
	await page.goto('/admin', { waitUntil: 'domcontentloaded' });
	await page.locator('.tab', { hasText: /^System(?!übersicht)/ }).click();
	const karte = page.locator('.section', { has: page.locator('strong', { hasText: /^Sicherung$/ }) });
	await expect(karte).toBeVisible();
	return { aufrufe, liste: karte.getByTestId('offsite-ziele'), karte };
}

const schreibend = (aufrufe: { methode: string }[]) => aufrufe.filter((a) => a.methode !== 'GET');

test('zeigt mehrere Ziele mit Zustand', async ({ page }) => {
	const { liste } = await system(page, {
		[`GET ${SZ}`]: stand([
			ziel(),
			ziel({ id: 'z-2', name: 'Nextcloud', art: 'webdav', modus: 'server', zustand: 'fehler', grund: 'Ziel nicht erreichbar' }),
			ziel({ id: 'z-3', name: 'Büro-NAS', art: 'sftp', modus: 'server', pausiert: true, zustand: 'pausiert',
				grund: 'Das Ziel ist pausiert.', hostkey: 'SHA256:abcdef', letzter_lauf: null, letzte_erfolgreiche: null }),
		]),
	});
	const z = liste.getByTestId('offsite-ziel');
	await expect(z).toHaveCount(3);
	await expect(z.nth(0)).toContainText('Bucket Frankfurt');
	await expect(z.nth(0).getByTestId('ziel-art')).toHaveText('S3');
	await expect(z.nth(0).getByTestId('ziel-zustand')).toContainText('ok');
	await expect(z.nth(0).getByTestId('ziel-erfolgreiche')).toContainText('07.12.2026');
	await expect(z.nth(1).getByTestId('ziel-zustand')).toContainText('gescheitert');
	await expect(z.nth(1)).toContainText('Ziel nicht erreichbar');
	await expect(z.nth(2).getByTestId('ziel-zustand')).toContainText('pausiert');
	await expect(z.nth(2).getByTestId('ziel-hostkey')).toHaveText('SHA256:abcdef');
	await expect(z.nth(0).getByTestId('ziel-hostkey')).toHaveCount(0);
});

test('Schutzstufe je Ziel wörtlich', async ({ page }) => {
	const { liste } = await system(page, {
		[`GET ${SZ}`]: stand([ziel(), ziel({ id: 'z-2', name: 'Zwei', modus: 'server' })]),
	});
	const s = liste.getByTestId('offsite-schutz');
	await expect(s.nth(0)).toContainText(SCHUTZ_ANBIETER);
	await expect(s.nth(1)).toContainText(SCHUTZ_SERVER);
});

test('wartend zeigt Datum und Abbrechen', async ({ page }) => {
	const { aufrufe, liste } = await system(page, {
		[`GET ${SZ}`]: stand([
			ziel({ id: 'z-9', name: 'Neu', zustand: 'wartend', aktiv_ab: '2026-12-10T10:00:00Z', letzter_lauf: null, letzte_erfolgreiche: null }),
			ziel({ id: 'z-1', aenderung_ab: '2026-12-10T12:00:00Z' }),
		]),
		[`POST ${SZ}/offsite/ziele/z-9/abbrechen`]: { auftrag: 'a-1' },
	});
	const neu = liste.getByTestId('offsite-ziel').nth(0);
	await expect(neu.getByTestId('ziel-wartet')).toContainText('10.12.2026');
	await expect(liste.getByTestId('offsite-ziel').nth(1).getByTestId('ziel-aenderung-wartet')).toContainText('10.12.2026');
	await neu.getByRole('button', { name: 'Abbrechen' }).click();
	await expect.poll(() => schreibend(aufrufe).length).toBe(1);
	expect(schreibend(aufrufe)[0]).toMatchObject({ methode: 'POST', pfad: `${SZ}/offsite/ziele/z-9/abbrechen` });
	// keine erneute Anmeldung
	await expect(page.getByTestId('erneut-passwort')).toHaveCount(0);
	expect(aufrufe.some((a) => a.pfad.endsWith('/bestaetigen'))).toBe(false);
});

test('Abbrechen schickt keinen Bestätigungs-Header', async ({ page }) => {
	let header: string | undefined = 'nicht gesehen';
	await system(page, {
		[`GET ${SZ}`]: stand([ziel({ aenderung_ab: '2026-12-10T12:00:00Z' })]),
		[`POST ${SZ}/offsite/ziele/z-1/abbrechen`]: (req: { headers: () => Record<string, string> }) => {
			header = Object.keys(req.headers()).find((k) => k.toLowerCase().includes('bestaetig'));
			return { auftrag: 'a-1' };
		},
	});
	await page.getByRole('button', { name: 'Abbrechen' }).click();
	await expect.poll(() => header).toBeUndefined();
});

test('pausieren schickt POST, fortsetzen ebenso', async ({ page }) => {
	const { aufrufe, liste } = await system(page, {
		[`GET ${SZ}`]: stand([ziel(), ziel({ id: 'z-2', name: 'Zwei', pausiert: true, zustand: 'pausiert' })]),
		[`POST ${SZ}/offsite/ziele/z-1/pausieren`]: { auftrag: 'a-1' },
		[`POST ${SZ}/offsite/ziele/z-2/fortsetzen`]: { auftrag: 'a-1' },
	});
	const z = liste.getByTestId('offsite-ziel');
	await expect(z.nth(0).getByRole('button', { name: 'Fortsetzen' })).toHaveCount(0);
	await z.nth(0).getByRole('button', { name: 'Pausieren' }).click();
	await expect.poll(() => schreibend(aufrufe).length).toBe(1);
	await expect(liste.getByRole('button', { name: 'Pausieren' }).first()).toBeEnabled();
	await z.nth(1).getByRole('button', { name: 'Fortsetzen' }).click();
	await expect.poll(() => schreibend(aufrufe).length).toBe(2);
	expect(schreibend(aufrufe).map((a) => `${a.methode} ${a.pfad}`)).toEqual([
		`POST ${SZ}/offsite/ziele/z-1/pausieren`, `POST ${SZ}/offsite/ziele/z-2/fortsetzen`,
	]);
});

test('entfernen fragt nach und sagt, dass am Ziel nichts gelöscht wird', async ({ page }) => {
	const { aufrufe, liste } = await system(page, {
		[`GET ${SZ}`]: stand([ziel()]),
		[`DELETE ${SZ}/offsite/ziele/z-1`]: { auftrag: 'a-1' },
	});
	await liste.getByRole('button', { name: 'Entfernen' }).click();
	await expect(liste.getByTestId('ziel-entfernen-frage')).toContainText('Am Ziel wird nichts gelöscht.');
	expect(schreibend(aufrufe)).toHaveLength(0);
	await liste.getByRole('button', { name: 'Nein' }).click();
	expect(schreibend(aufrufe)).toHaveLength(0);
	await liste.getByRole('button', { name: 'Entfernen' }).click();
	await liste.getByRole('button', { name: 'Ja, entfernen' }).click();
	await expect.poll(() => schreibend(aufrufe).length).toBe(1);
	expect(schreibend(aufrufe)[0]).toMatchObject({ methode: 'DELETE', pfad: `${SZ}/offsite/ziele/z-1` });
});

test('Aufbewahrung senken verlangt erneute Anmeldung und nennt 24 h', async ({ page }) => {
	const kopfe: (string | undefined)[] = [];
	const { aufrufe, liste } = await system(page, {
		[`GET ${SZ}`]: stand([ziel()]),
		[`POST ${SZ}/bestaetigen`]: { bestaetigung: 'tok-1', gueltig_bis: '2026-12-09T12:00:00Z' },
	});
	// Der Mock antwortet ohne Header mit 403, wie das Backend bei einer verzögerten Änderung.
	await page.route(`**${SZ}/offsite/ziele/z-1`, async (route) => {
		const req = route.request();
		if (req.method() !== 'PATCH') return route.fallback();
		const h = Object.entries(req.headers()).find(([k]) => k.includes('bestaetig'))?.[1];
		kopfe.push(h);
		aufrufe.push({ methode: 'PATCH', pfad: new URL(req.url()).pathname, koerper: req.postDataJSON() });
		if (!h) return route.fulfill({ status: 403, json: { detail: { grund: 'bestaetigung_noetig', meldung: 'Bitte erneut anmelden.' } } });
		return route.fulfill({ status: 202, json: { auftrag: 'a-1', wartend: true, aktiv_ab: '2026-12-10T10:00:00Z' } });
	});
	await liste.getByRole('button', { name: 'Ändern' }).click();
	await liste.getByTestId('ziel-tage').fill('7');
	await liste.getByRole('button', { name: 'Speichern' }).click();
	await expect(liste.getByTestId('ziel-24h-hinweis')).toContainText('24 Stunden');
	await expect(liste.getByTestId('ziel-24h-hinweis')).toContainText('alle Superadmins bekommen eine Mail');
	await liste.getByTestId('erneut-passwort').fill('geheim123');
	await liste.getByRole('button', { name: 'Bestätigen' }).click();
	await expect(liste.getByTestId('offsite-hinweis')).toContainText('wartet bis');
	const patches = aufrufe.filter((a) => a.methode === 'PATCH');
	expect(patches).toHaveLength(2);
	expect(patches[0].koerper).toEqual({ aufbewahrung_tage: 7 });
	expect(patches[1].koerper).toEqual({ aufbewahrung_tage: 7 });
	expect(kopfe[0]).toBeUndefined();
	expect(kopfe[1]).toBe('tok-1');
});

test('Aufbewahrung erhöhen ohne Anmeldung', async ({ page }) => {
	const kopfe: (string | undefined)[] = [];
	const { aufrufe, liste } = await system(page, { [`GET ${SZ}`]: stand([ziel()]) });
	await page.route(`**${SZ}/offsite/ziele/z-1`, async (route) => {
		const req = route.request();
		if (req.method() !== 'PATCH') return route.fallback();
		kopfe.push(Object.entries(req.headers()).find(([k]) => k.includes('bestaetig'))?.[1]);
		aufrufe.push({ methode: 'PATCH', pfad: new URL(req.url()).pathname, koerper: req.postDataJSON() });
		return route.fulfill({ status: 202, json: { auftrag: 'a-1', wartend: false, aktiv_ab: null } });
	});
	await liste.getByRole('button', { name: 'Ändern' }).click();
	await liste.getByTestId('ziel-tage').fill('60');
	await liste.getByRole('button', { name: 'Speichern' }).click();
	await expect.poll(() => aufrufe.filter((a) => a.methode === 'PATCH').length).toBe(1);
	expect(aufrufe.find((a) => a.methode === 'PATCH')!.koerper).toEqual({ aufbewahrung_tage: 60 });
	expect(kopfe).toEqual([undefined]);
	await expect(liste.getByTestId('ziel-24h-hinweis')).toHaveCount(0);
	expect(aufrufe.some((a) => a.pfad.endsWith('/bestaetigen'))).toBe(false);
});

test('ohne Mailversand Hinweis und gesperrtes Anlegen', async ({ page }) => {
	const { liste } = await system(page, { [`GET ${SZ}`]: stand([ziel()], { mailversand: false }) });
	const h = liste.getByTestId('offsite-kein-mailversand');
	await expect(h).toContainText('Ohne E-Mail-Versand lassen sich keine Ziele anlegen oder Zugänge ändern');
	await expect(h).toContainText('Admin → System → E-Mail');
	await expect(h).toContainText('scripts/offsite-einrichten.sh');
	// „Ziel hinzufügen“ kommt mit dem Assistenten; bis dahin gibt es den Knopf nicht.
	await expect(liste.getByRole('button', { name: 'Ziel hinzufügen' })).toHaveCount(0);
});

test('409 kein_mailversand zeigt denselben Hinweis', async ({ page }) => {
	const { liste } = await system(page, { [`GET ${SZ}`]: stand([ziel()]) });
	await expect(liste.getByTestId('offsite-kein-mailversand')).toHaveCount(0);
	await page.route(`**${SZ}/offsite/ziele/z-1`, (r) =>
		r.request().method() === 'PATCH'
			? r.fulfill({ status: 409, json: { detail: { grund: 'kein_mailversand', meldung: 'Kein Mailversand.' } } })
			: r.fallback());
	await liste.getByRole('button', { name: 'Ändern' }).click();
	await liste.getByTestId('ziel-tage').fill('60');
	await liste.getByRole('button', { name: 'Speichern' }).click();
	await expect(liste.getByTestId('offsite-kein-mailversand')).toBeVisible();
});

test('Jetzt hochladen bleibt der eine Knopf der Karte', async ({ page }) => {
	const { aufrufe, karte } = await system(page, {
		[`GET ${SZ}`]: stand([ziel(), ziel({ id: 'z-2', name: 'Zwei' })]),
		[`POST ${SZ}/hochladen`]: {},
	});
	await expect(karte.getByRole('button', { name: 'Jetzt hochladen' })).toHaveCount(1);
	await karte.getByRole('button', { name: 'Jetzt hochladen' }).click();
	await expect.poll(() => schreibend(aufrufe).map((a) => a.pfad)).toEqual([`${SZ}/hochladen`]);
});

test('nichts davon führt zu einem Download', async ({ page }) => {
	const { liste } = await system(page, {
		[`GET ${SZ}`]: stand([ziel(), ziel({ id: 'z-2', art: 'sftp', modus: 'server', hostkey: 'SHA256:x' })]),
	});
	await expect(liste.locator('a[download]')).toHaveCount(0);
	await expect(liste.getByRole('link', { name: /herunterladen|download/i })).toHaveCount(0);
	await expect(liste.getByRole('button', { name: /herunterladen|download|exportieren/i })).toHaveCount(0);
});
