import { test, expect, type Page, type Route } from '@playwright/test';
import { generateKeyPairSync, randomBytes } from 'node:crypto';
import { mockApi, GRUNDLAGE, BENUTZER, ORGS } from './kontextmenue-attrappe';

/**
 * Die Zusagen von „Verzeichnis, Uhrzeit und Aufbewahrung“ (Admin → System → Sicherung):
 * - der Zeitplan geht mit Uhrzeit und Tagen hinaus, nur beim Updater-Zeitplan;
 * - die Vorschau „fallen etwa N Sicherungen weg“ rechnet wie `find -mtime +N` im Backup-Skript;
 * - das Verzeichnis geht erst nach erneuter Anmeldung hinaus, mit dem Token im Header
 *   `x-sicherung-bestaetigung` — und das Token steht in keinem Storage.
 */

const JETZT = '2026-12-09T12:00:00Z';
const vor = (tage: number, extra = 0) => new Date(Date.parse(JETZT) - tage * 86_400_000 - extra).toISOString();

function eintrag(ordner: string, ende: string, vollstaendig = true) {
	return { ordner, beginn: ende, ende, groesse_bytes: 1024 ** 2, vollstaendig, pruefsummen_ok: true };
}

function stand(extra: Record<string, unknown> = {}) {
	return {
		zustand: 'ok', grund: null, laeuft: false,
		letzter_lauf: { ergebnis: 'ok', meldung: null, ausloeser: 'zeitplan', beginn: vor(0, 1000), ende: vor(0, 500) },
		sicherungen: [eintrag('20261209-020000', vor(0, 500))],
		ziel: '/srv/sich', aufbewahrung_tage: 14, letzte_erfolgreiche: vor(0, 500),
		offsite: { zustand: 'nicht_eingerichtet', grund: null, laeuft: false, modus: null, aufbewahrung_tage: null,
			anbieter: null, letzte_erfolgreiche: null, letzter_lauf: null, ziele: [] },
		einbinden: null,
		zeitplan: { art: 'updater', uhrzeit: '02:30', aufbewahrung_tage: 14, tz: 'Europe/Berlin' },
		mailversand: true, onedrive_verfuegbar: false,
		...extra,
	};
}

async function karteOeffnen(page: Page, antworten: Record<string, unknown> = {}) {
	await page.clock.setFixedTime(JETZT);
	const aufrufe = await mockApi(page, {
		...GRUNDLAGE,
		'GET /api/admin/users': BENUTZER,
		'GET /api/admin/organizations': ORGS,
		'GET /api/admin/sicherung': stand(),
		'PUT /api/admin/sicherung/zeitplan': { auftrag: 'z-1' },
		'GET /api/admin/sicherung/auftraege/z-1': { status: 'fertig', ok: true },
		'PUT /api/admin/sicherung/verzeichnis': { auftrag: 'v-1' },
		'GET /api/admin/sicherung/auftraege/v-1': { status: 'fertig', ok: true },
		'POST /api/admin/sicherung/bestaetigen': { bestaetigung: 'tok-123', gueltig_bis: '2026-12-09T12:05:00Z' },
		...antworten,
	} as never);
	// Kopfzeilen der schreibenden Aufrufe festhalten (mockApi liefert nur den Körper).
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

/** Antwortet auf einen Pfad mit festem Status und Körper (vor dem Mock der Seite). */
async function antwortMit(page: Page, schluessel: string, status: number, json: unknown) {
	await page.route('**/api/admin/sicherung/**', (route: Route) => {
		const r = route.request();
		if (`${r.method()} ${new URL(r.url()).pathname}` === schluessel) return route.fulfill({ status, json });
		return route.fallback();
	});
}

const gesendet = (aufrufe: { pfad: string }[], ende: string) => aufrufe.filter((a) => a.pfad.endsWith(ende));

test('Zeitplan schickt Uhrzeit und Tage', async ({ page }) => {
	const { aufrufe, karte } = await karteOeffnen(page);
	const uhr = karte.getByTestId('zeitplan-uhrzeit');
	await expect(uhr).toHaveValue('02:30');
	await expect(karte.getByTestId('zeitplan-tage')).toHaveValue('14');
	await expect(karte.getByTestId('sicherung-zeitplan')).toContainText('Europe/Berlin');
	await uhr.fill('03:45');
	await karte.getByTestId('zeitplan-tage').fill('21');
	await karte.getByRole('button', { name: 'Zeitplan speichern' }).click();
	await expect.poll(() => gesendet(aufrufe, '/zeitplan').length).toBe(1);
	expect(gesendet(aufrufe, '/zeitplan')[0]).toMatchObject({ koerper: { uhrzeit: '03:45', aufbewahrung_tage: 21 } });
});

test('Host-Timer: kein Zeitplan-Formular, nur ein Hinweis', async ({ page }) => {
	const { karte } = await karteOeffnen(page, {
		'GET /api/admin/sicherung': stand({ zeitplan: { art: 'host', uhrzeit: '02:30', aufbewahrung_tage: 14, tz: 'UTC' } }),
	});
	await expect(karte.getByTestId('zeitplan-host')).toContainText('systemd-Timer des Hosts');
	await expect(karte.getByTestId('zeitplan-uhrzeit')).toHaveCount(0);
});

test('Timer mit neuem backup.sh: Zeitplan übernehmen, Verzeichnis bis dahin gesperrt', async ({ page }) => {
	const { aufrufe, karte } = await karteOeffnen(page, {
		'GET /api/admin/sicherung': stand({
			zeitplan: { art: 'timer', uhrzeit: '02:30', aufbewahrung_tage: 14, tz: 'UTC', uebernehmbar: true },
		}),
	});
	await expect(karte.getByTestId('zeitplan-uebernehmen-hinweis')).toContainText('systemd-Timer');
	// Das Verzeichnis zuerst: der Timer sicherte weiter ins alte, deshalb gesperrt mit Grund.
	await expect(karte.getByTestId('verzeichnis-gesperrt')).toContainText('zuerst den Zeitplan übernehmen');
	await expect(karte.getByTestId('verzeichnis-ziel')).toBeDisabled();
	await expect(karte.getByRole('button', { name: 'Verzeichnis ändern' })).toBeDisabled();
	// Übernehmen geht ohne Änderung und schickt die geltenden Werte.
	const knopf = karte.getByRole('button', { name: 'Zeitplan übernehmen' });
	await expect(knopf).toBeEnabled();
	await knopf.click();
	await expect.poll(() => gesendet(aufrufe, '/zeitplan').length).toBe(1);
	expect(gesendet(aufrufe, '/zeitplan')[0]).toMatchObject({ koerper: { uhrzeit: '02:30', aufbewahrung_tage: 14 } });
	expect(gesendet(aufrufe, '/verzeichnis')).toHaveLength(0);
});

test('Timer mit altem backup.sh: Hinweis auf den Installer, nichts änderbar', async ({ page }) => {
	const { karte } = await karteOeffnen(page, {
		'GET /api/admin/sicherung': stand({
			zeitplan: { art: 'timer', uhrzeit: '02:30', aufbewahrung_tage: 14, tz: 'UTC', uebernehmbar: false },
		}),
	});
	await expect(karte.getByTestId('zeitplan-host')).toContainText('Installer erneut ausführen');
	await expect(karte.getByTestId('zeitplan-uhrzeit')).toHaveCount(0);
	await expect(karte.getByTestId('verzeichnis-gesperrt')).toContainText('systemd-Timer');
	await expect(karte.getByRole('button', { name: 'Verzeichnis ändern' })).toBeDisabled();
});

test('Senken zeigt die Zahl wegfallender Sicherungen', async ({ page }) => {
	const { karte } = await karteOeffnen(page, {
		'GET /api/admin/sicherung': stand({
			sicherungen: [eintrag('a', vor(1)), eintrag('b', vor(10)), eintrag('c', vor(20))],
		}),
	});
	await expect(karte.getByTestId('zeitplan-vorschau')).toHaveCount(0);
	await karte.getByTestId('zeitplan-tage').fill('7');
	await expect(karte.getByTestId('zeitplan-vorschau')).toHaveText('Beim nächsten Lauf fallen etwa 2 Sicherungen weg.');
});

test('Vorschau folgt find -mtime +N: genau N Tage alt bleibt, volle N+1 Tage fallen weg', async ({ page }) => {
	const { karte } = await karteOeffnen(page, {
		'GET /api/admin/sicherung': stand({
			sicherungen: [
				eintrag('genau7', vor(7)),               // floor = 7, nicht > 7: bleibt
				eintrag('knapp8', vor(8, -60_000)),      // 7 d 23 h 59 min: bleibt
				eintrag('genau8', vor(8)),               // floor = 8 > 7: fällt weg
				eintrag('alt', vor(30)),                 // fällt weg
				eintrag('halb', vor(30), false),         // unvollständig: nicht gezählt
			],
		}),
	});
	await karte.getByTestId('zeitplan-tage').fill('7');
	await expect(karte.getByTestId('zeitplan-vorschau')).toContainText('etwa 2 Sicherungen');
	await karte.getByTestId('zeitplan-tage').fill('8');
	await expect(karte.getByTestId('zeitplan-vorschau')).toHaveText('Beim nächsten Lauf fällt etwa 1 Sicherung weg.');
});

test('Verzeichnis verlangt erneute Anmeldung', async ({ page }) => {
	const { aufrufe, kopfzeilen, karte } = await karteOeffnen(page);
	await karte.getByTestId('verzeichnis-ziel').fill('/mnt/neu');
	await karte.getByRole('button', { name: 'Verzeichnis ändern' }).click();
	expect(gesendet(aufrufe, '/verzeichnis')).toHaveLength(0);
	await karte.getByTestId('erneut-passwort').fill('geheim');
	await karte.getByRole('button', { name: 'Bestätigen' }).click();
	await expect.poll(() => gesendet(aufrufe, '/verzeichnis').length).toBe(1);
	expect(gesendet(aufrufe, '/bestaetigen')[0]).toMatchObject({ koerper: { passwort: 'geheim' } });
	expect(gesendet(aufrufe, '/verzeichnis')[0]).toMatchObject({ koerper: { ziel: '/mnt/neu', mitnehmen: true } });
	expect(kopfzeilen['PUT /api/admin/sicherung/verzeichnis'][0]['x-sicherung-bestaetigung']).toBe('tok-123');
});

test('Code wird nachgefragt, wenn MFA aktiv', async ({ page }) => {
	const { aufrufe, karte } = await karteOeffnen(page);
	let versuche = 0;
	await page.route('**/api/admin/sicherung/bestaetigen', (route) => {
		const k = route.request().postDataJSON() as { code?: string };
		if (!k.code && ++versuche) {
			return route.fulfill({ status: 401, json: { detail: { grund: 'code_noetig', meldung: 'Bitte den Code eingeben.' } } });
		}
		return route.fallback();
	});
	await karte.getByTestId('verzeichnis-ziel').fill('/mnt/neu');
	await karte.getByRole('button', { name: 'Verzeichnis ändern' }).click();
	await karte.getByTestId('erneut-passwort').fill('geheim');
	await karte.getByRole('button', { name: 'Bestätigen' }).click();
	await expect(karte.getByTestId('erneut-code')).toBeVisible();
	await expect(karte.getByRole('alert')).toHaveCount(0);
	await karte.getByTestId('erneut-code').fill('123456');
	await karte.getByRole('button', { name: 'Bestätigen' }).click();
	await expect.poll(() => gesendet(aufrufe, '/verzeichnis').length).toBe(1);
	expect(versuche).toBe(1);
	expect(gesendet(aufrufe, '/bestaetigen').at(-1)).toMatchObject({ koerper: { passwort: 'geheim', code: '123456' } });
});

test('Passkey-Weg schickt challenge_id und eine echte Signatur', async ({ page }) => {
	const cdp = await page.context().newCDPSession(page);
	await cdp.send('WebAuthn.enable');
	const { authenticatorId } = await cdp.send('WebAuthn.addVirtualAuthenticator', {
		options: { protocol: 'ctap2', transport: 'internal', hasResidentKey: true, hasUserVerification: true,
			isUserVerified: true, automaticPresenceSimulation: true },
	});
	const { privateKey } = generateKeyPairSync('ec', { namedCurve: 'P-256' });
	const credentialId = randomBytes(16);
	await cdp.send('WebAuthn.addCredential', {
		authenticatorId,
		credential: {
			credentialId: credentialId.toString('base64'), isResidentCredential: true,
			rpId: 'localhost', userHandle: Buffer.from('u-super').toString('base64'),
			privateKey: privateKey.export({ type: 'pkcs8', format: 'der' }).toString('base64'), signCount: 0,
		},
	});
	const challenge = randomBytes(32).toString('base64url');
	const { aufrufe, karte } = await karteOeffnen(page, {
		'POST /api/admin/sicherung/bestaetigen/passkey': {
			challenge_id: 'ch-1',
			options: { challenge, rpId: 'localhost', timeout: 60000, userVerification: 'required',
				allowCredentials: [{ id: credentialId.toString('base64url'), type: 'public-key' }] },
		},
	});
	await karte.getByTestId('verzeichnis-ziel').fill('/mnt/neu');
	await karte.getByRole('button', { name: 'Verzeichnis ändern' }).click();
	await karte.getByRole('button', { name: 'Mit Passkey' }).click();
	await expect.poll(() => gesendet(aufrufe, '/verzeichnis').length).toBe(1);
	const k = gesendet(aufrufe, '/bestaetigen')[0].koerper as { challenge_id: string; credential: { id: string; response: { signature: string; clientDataJSON: string } } };
	expect(k.challenge_id).toBe('ch-1');
	expect(k.credential.id).toBe(credentialId.toString('base64url'));
	expect(k.credential.response.signature.length).toBeGreaterThan(20);
	const daten = JSON.parse(Buffer.from(k.credential.response.clientDataJSON, 'base64url').toString());
	expect(daten.challenge).toBe(challenge);
});

test('mitnehmen ist vorausgewählt und abwählbar', async ({ page }) => {
	const { aufrufe, karte } = await karteOeffnen(page);
	const haken = karte.getByTestId('verzeichnis-mitnehmen');
	await expect(haken).toBeChecked();
	await haken.uncheck();
	await karte.getByTestId('verzeichnis-ziel').fill('/mnt/neu');
	await karte.getByRole('button', { name: 'Verzeichnis ändern' }).click();
	await karte.getByTestId('erneut-passwort').fill('geheim');
	await karte.getByRole('button', { name: 'Bestätigen' }).click();
	await expect.poll(() => gesendet(aufrufe, '/verzeichnis').length).toBe(1);
	expect(gesendet(aufrufe, '/verzeichnis')[0]).toMatchObject({ koerper: { ziel: '/mnt/neu', mitnehmen: false } });
});

test('Ablehnung 422 zeigt die Begründung', async ({ page }) => {
	const { karte } = await karteOeffnen(page);
	await antwortMit(page, 'PUT /api/admin/sicherung/verzeichnis', 422,
		{ detail: { grund: 'ziel_ungueltig', meldung: 'Das Ziel liegt innerhalb der Installation.' } });
	await karte.getByTestId('verzeichnis-ziel').fill('/opt/convoyplan');
	await karte.getByRole('button', { name: 'Verzeichnis ändern' }).click();
	await karte.getByTestId('erneut-passwort').fill('geheim');
	await karte.getByRole('button', { name: 'Bestätigen' }).click();
	await expect(karte.getByRole('alert')).toContainText('Das Ziel liegt innerhalb der Installation.');
});

test('Fehler aus dem Auftragsergebnis werden gezeigt', async ({ page }) => {
	const { karte } = await karteOeffnen(page, {
		'GET /api/admin/sicherung/auftraege/v-1': { status: 'fertig', ok: false, meldung: 'Ziel nicht beschreibbar.' },
	});
	await page.clock.install({ time: Date.parse(JETZT) });
	await karte.getByTestId('verzeichnis-ziel').fill('/mnt/neu');
	await karte.getByRole('button', { name: 'Verzeichnis ändern' }).click();
	await karte.getByTestId('erneut-passwort').fill('geheim');
	await karte.getByRole('button', { name: 'Bestätigen' }).click();
	await page.clock.runFor(3_500);
	await expect(karte.getByRole('alert')).toContainText('Ziel nicht beschreibbar.');
});

test('Token steht nicht in localStorage oder sessionStorage', async ({ page }) => {
	const { aufrufe, karte } = await karteOeffnen(page);
	await karte.getByTestId('verzeichnis-ziel').fill('/mnt/neu');
	await karte.getByRole('button', { name: 'Verzeichnis ändern' }).click();
	await karte.getByTestId('erneut-passwort').fill('geheim');
	await karte.getByRole('button', { name: 'Bestätigen' }).click();
	await expect.poll(() => gesendet(aufrufe, '/verzeichnis').length).toBe(1);
	const speicher = await page.evaluate(() => JSON.stringify({ ...localStorage }) + JSON.stringify({ ...sessionStorage }));
	expect(speicher).not.toContain('tok-123');
	expect(speicher).not.toContain('geheim');
});

test('Zeitplan: Erfolg beendet das Warten, Karte lädt neu, kein Zeitüberschreitungstext', async ({ page }) => {
	let plan = { art: 'updater', uhrzeit: '02:30', aufbewahrung_tage: 14, tz: 'Europe/Berlin' };
	const { aufrufe, karte } = await karteOeffnen(page, {
		'GET /api/admin/sicherung': () => stand({ zeitplan: plan }),
		'PUT /api/admin/sicherung/zeitplan': (r: { postDataJSON: () => { uhrzeit: string; aufbewahrung_tage: number } }) => {
			const k = r.postDataJSON();
			plan = { ...plan, uhrzeit: k.uhrzeit, aufbewahrung_tage: k.aufbewahrung_tage };
			return { auftrag: 'z-1' };
		},
	});
	await page.clock.install({ time: Date.parse(JETZT) });
	await karte.getByTestId('zeitplan-uhrzeit').fill('03:45');
	await karte.getByRole('button', { name: 'Zeitplan speichern' }).click();
	await expect.poll(() => gesendet(aufrufe, '/zeitplan').length).toBe(1);
	await page.clock.runFor(3_500);
	await expect(karte.getByText('Zeitplan gesetzt.')).toBeVisible();
	await expect(karte.getByRole('button', { name: 'Wird gesetzt …' })).toHaveCount(0);
	await expect(karte.getByTestId('zeitplan-uhrzeit')).toHaveValue('03:45');
	await expect(karte.getByRole('alert')).toHaveCount(0);
	await expect(karte).not.toContainText('länger als erwartet');
});
