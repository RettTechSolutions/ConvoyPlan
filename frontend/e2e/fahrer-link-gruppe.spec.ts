import { test, expect, type Page, type WebSocketRoute } from '@playwright/test';
import { blockExternal, fahrzeug, position, toene, tonZaehler, trackPayload } from './fixtures';

// Der Konvoi wird unterwegs geteilt, der Fahrer-Link bleibt: Wer in die neue Gruppe
// zieht, bekommt deren Route und Namen, ohne etwas zu drücken. Die andere Gruppe steht
// nur noch zur Auswahl da.

const SLUG = 'gRuPpE';
const STAMM = { id: 'c1', name: 'Verlegung Nord' };
const OST = { id: 'g1', name: 'Verlegung Ost' };
const LINIE = { stamm: [[8.5, 50.0], [8.9, 50.0]], ost: [[8.5, 50.0], [8.7, 50.0], [8.7, 50.4]] };
const ALARM_TS = '2026-12-28T09:12:44.123456+00:00';

const mit = (gruppe: object | null, teil: object) => ({ ...fahrzeug(teil), gruppe });
type Art = 'ungeteilt' | 'stamm' | 'ost';

/** Was der Server antwortet: `v2` und `v3` sind in die Gruppe Ost gezogen, `v1` und `v4` blieben. */
function nutzlast(art: Art, scope: 'driver' | 'track' = 'driver') {
	const geteilt = art !== 'ungeteilt';
	const stamm = [
		mit(geteilt ? STAMM : null, { id: 'v1', name: 'ELW 1', callsign: 'Florian 1/11', position: 1, sonderfunktion: null }),
		mit(geteilt ? STAMM : null, { id: 'v4', name: 'KdoW', callsign: 'Florian 1/10', position: 4, sonderfunktion: null }),
	];
	const ost = [
		mit(geteilt ? OST : null, { id: 'v2', name: 'LF 10', callsign: 'Florian 1/44', position: 2, sonderfunktion: null }),
		mit(geteilt ? OST : null, { id: 'v3', name: 'MTW', callsign: 'Florian 1/19', position: 3, sonderfunktion: null }),
	];
	const ich = art === 'ost' ? OST : STAMM;
	return {
		...trackPayload(scope, art === 'ost' ? [...ost, ...stamm] : [...stamm, ...ost]),
		name: ich.name, gruppe: geteilt ? ich : null,
		geojson: { type: 'LineString', coordinates: art === 'ost' ? LINIE.ost : LINIE.stamm },
		positions: art === 'ungeteilt' ? [position('v1'), position('v3')] : [position(art === 'ost' ? 'v3' : 'v1')],
	};
}

async function oeffnen(page: Page, { geteilt = false, pfad = '' } = {}) {
	/** `halten`: der nächste volle Abruf antwortet erst danach, mit dem Stand von jetzt. */
	const lage = { geteilt, halten: null as Promise<void> | null, ostName: OST.name };
	const gruppenAbrufe: (string | null)[] = [];
	const abrufe: (string | null)[] = [];
	const gesendet: Record<string, unknown>[] = [];
	let kanal: WebSocketRoute | null = null;
	let kanaele = 0;
	await tonZaehler(page);
	await page.context().grantPermissions(['geolocation']);
	await page.context().setGeolocation({ latitude: 50.0, longitude: 8.6 });
	await blockExternal(page);
	await page.routeWebSocket(/\/api\/ws\/track\//, (ws) => {
		kanal = ws;
		kanaele++;
		ws.onMessage((roh) => gesendet.push(JSON.parse(String(roh))));
		ws.send(JSON.stringify({ type: 'belegungen', vehicle_ids: [] }));
	});
	const inOst = (wer: string | null) => wer === 'v2' || wer === 'v3';
	await page.route(/\/api\/track\/[^/?]+(\?.*)?$/, async (route) => {
		const wer = new URL(route.request().url()).searchParams.get('fahrzeug');
		abrufe.push(wer);
		const antwort = nutzlast(!lage.geteilt ? 'ungeteilt' : inOst(wer) ? 'ost' : 'stamm');
		if (antwort.gruppe?.id === OST.id) antwort.name = lage.ostName;
		const halten = lage.halten;
		lage.halten = null;
		if (halten) await halten;
		return route.fulfill({ json: antwort });
	});
	// Die kleine Nachfrage: zählt nicht als Zugriff, Positionen nur aus einer anderen Gruppe.
	// Ohne oder mit unbekanntem Fahrzeug `null`, auch wenn geteilt ist (`track_gruppe`).
	await page.route(/\/api\/track\/[^/?]+\/gruppe(\?.*)?$/, (route) => {
		const wer = new URL(route.request().url()).searchParams.get('fahrzeug');
		gruppenAbrufe.push(wer);
		return route.fulfill({ json: !lage.geteilt || !['v1', 'v2', 'v3', 'v4'].includes(wer ?? '') ? { gruppe: null, positions: [] }
			: inOst(wer) ? { gruppe: OST, positions: [position('v3', { recorded_at: new Date().toISOString() })] } : { gruppe: STAMM, positions: [] } });
	});
	await page.goto(`/track/${SLUG}${pfad}`, { waitUntil: 'domcontentloaded' });
	await expect.poll(() => kanal !== null).toBe(true);
	return {
		lage, abrufe, gruppenAbrufe, gesendet, kanaele: () => kanaele,
		trennen: () => kanal!.close(),
		senden: (n: unknown) => kanal!.send(JSON.stringify(n)),
		teilen(fahrzeug?: string) {
			lage.geteilt = true;
			// Beides kommt: der Umzug der eigenen Verbindung und „die Gruppen haben sich geändert".
			if (fahrzeug) kanal!.send(JSON.stringify({ type: 'gruppe', vehicle_id: fahrzeug, gruppe: OST }));
			kanal!.send(JSON.stringify({ type: 'gruppen_geaendert' }));
		},
	};
}

const karte = (page: Page) => page.locator('.map');
const hinweis = (page: Page) => page.getByTestId('gruppen-hinweis');
const zeile = (page: Page, name: string) => page.locator('.vehicle-row', { hasText: name });
const positionen = (g: Record<string, unknown>[]) => g.filter((n) => typeof n.lat === 'number');

test('GPS läuft über das Teilen hinweg', async ({ page }) => {
	const s = await oeffnen(page);
	await page.getByLabel('Fahrzeug').selectOption('v2');
	await page.getByRole('button', { name: /GPS senden/ }).click();
	await expect.poll(() => positionen(s.gesendet).length).toBeGreaterThan(0);
	const abrufeVorher = s.abrufe.length;

	s.teilen('v2');
	await expect(hinweis(page)).toContainText('Du fährst jetzt in „Verlegung Ost“');
	await expect(page.locator('.sidebar .convoy-name')).toHaveText('Verlegung Ost');
	await expect(karte(page)).toHaveAttribute('data-route-ende', '8.7000,50.4000');
	await expect(page.getByText('GPS aktiv')).toBeVisible();

	// Beide Frames zusammen laden einmal für dieses Fahrzeug, dazu einmal den Konvoi des
	// Links: Nur so ist beim ersten Teilen sicher, dass die Gruppe nicht der Stamm ist.
	expect(s.abrufe.slice(abrufeVorher)).toEqual(['v2', null]);
	expect(s.kanaele()).toBe(1);
	expect(s.gesendet.some((n) => n.type === 'freigeben')).toBe(false);

	const vorher = positionen(s.gesendet).length;
	await page.context().setGeolocation({ latitude: 50.01, longitude: 8.7 });
	await expect.poll(() => positionen(s.gesendet).length).toBeGreaterThan(vorher);
	expect(positionen(s.gesendet).at(-1)).toMatchObject({ vehicle_id: 'v2', lat: 50.01 });

	await hinweis(page).getByRole('button', { name: 'Schließen' }).click();
	await expect(hinweis(page)).toHaveCount(0);
});

test('die Auswahl ist nach Gruppen gegliedert, die Liste zeigt nur die eigene', async ({ page }) => {
	const s = await oeffnen(page);
	await expect(page.getByLabel('Fahrzeug').locator('optgroup')).toHaveCount(0);
	await page.getByLabel('Fahrzeug').selectOption('v2');
	s.teilen('v2');
	await expect(hinweis(page)).toBeVisible();
	const gruppen = page.getByLabel('Fahrzeug').locator('optgroup');
	await expect(gruppen).toHaveCount(2);
	expect(await gruppen.evaluateAll((l) => l.map((g) => (g as HTMLOptGroupElement).label))).toEqual(['Verlegung Ost', 'Verlegung Nord']);
	await expect(page.locator('.vehicle-row')).toHaveCount(2);
	await expect(zeile(page, 'ELW 1')).toHaveCount(0);
});

test('Alarm der anderen Gruppe erscheint nicht', async ({ page }) => {
	const s = await oeffnen(page, { geteilt: true });
	await page.getByLabel('Fahrzeug').selectOption('v2');
	s.senden({ type: 'gruppe', vehicle_id: 'v2', gruppe: OST });
	await expect(page.locator('.sidebar .convoy-name')).toHaveText('Verlegung Ost');
	const alarm = (id: string, label: string) => ({
		type: 'alert', alert_type: 'breakdown', vehicle_id: id, vehicle_label: label, level: null, note: null, ts: ALARM_TS,
	});
	s.senden(alarm('v1', 'Florian 1/11'));
	s.senden({ type: 'position', vehicle_id: 'v1', lat: 50.0, lon: 8.88, speed_kmh: 60, heading: 90 });
	// Der eigene Alarm danach beweist, dass der erste schon verarbeitet ist.
	s.senden(alarm('v3', 'Florian 1/19'));
	await expect(page.getByTestId('alarm-banner')).toContainText('Florian 1/19');
	await expect(page.getByTestId('alarm-protokoll').locator('.alert-row')).toHaveCount(1);
	expect(await toene(page)).toBeGreaterThan(0);
	await expect(page.locator('.maplibregl-marker', { hasText: 'Florian 1/11' })).toHaveCount(0);
});

test('das Protokoll bleibt beim Umzug, und bekannte Alarme tönen nicht noch einmal', async ({ page }) => {
	const s = await oeffnen(page);
	await page.getByLabel('Fahrzeug').selectOption('v2');
	s.senden({ type: 'alert', alert_type: 'breakdown', vehicle_id: 'v3', vehicle_label: 'Florian 1/19', level: null, note: null, ts: ALARM_TS });
	await expect(page.getByTestId('alarm-protokoll').locator('.alert-row')).toHaveCount(1);
	const vorher = await toene(page);
	s.teilen('v2');
	await expect(hinweis(page)).toBeVisible();
	await expect(page.getByTestId('alarm-protokoll').locator('.alert-row')).toHaveCount(1);
	expect(await toene(page)).toBe(vorher);
});

test('wer im Stamm bleibt, behält Namen und Route und bekommt keinen Hinweis', async ({ page }) => {
	const s = await oeffnen(page);
	await page.getByLabel('Fahrzeug').selectOption('v1');
	s.teilen();
	await expect(page.locator('.vehicle-row')).toHaveCount(2);
	await expect(page.locator('.sidebar .convoy-name')).toHaveText('Verlegung Nord');
	await expect(hinweis(page)).toHaveCount(0);
	// Wer in die andere Gruppe wechselt, wählt sein neues Fahrzeug weiter hier.
	await expect(page.getByLabel('Fahrzeug').locator('option', { hasText: 'LF 10' })).toBeAttached();
});

test('App-Karte sendet nichts', async ({ page }) => {
	const s = await oeffnen(page, { geteilt: true, pfad: '/karte?fahrzeug=v2' });
	// Die Karte lädt für ihr Fahrzeug und zeigt dessen Gruppe.
	expect(s.abrufe[0]).toBe('v2');
	await expect(karte(page)).toHaveAttribute('data-route-ende', '8.7000,50.4000');
	s.senden({ type: 'gruppen_geaendert' });
	s.senden({ type: 'position', vehicle_id: 'v1', lat: 50.0, lon: 8.88, speed_kmh: 60, heading: 90 });
	s.senden({ type: 'position', vehicle_id: 'v2', lat: 50.0, lon: 8.65, speed_kmh: 60, heading: 90 });
	await expect(page.locator('.maplibregl-marker', { hasText: 'Florian 1/44' })).toHaveCount(1);
	await expect(page.locator('.maplibregl-marker', { hasText: 'Florian 1/11' })).toHaveCount(0);
	await expect.poll(() => s.gruppenAbrufe.length).toBeGreaterThan(0);
	expect(s.gesendet).toEqual([]);
});

test('App-Karte erfährt vom Teilen, auch ohne Nachricht am Kanal', async ({ page }) => {
	await page.clock.install();
	const s = await oeffnen(page, { pfad: '/karte?fahrzeug=v2' });
	await expect(karte(page)).toHaveAttribute('data-route-ende', '8.9000,50.0000');
	s.lage.geteilt = true;
	await page.clock.runFor(31_000);
	await expect(karte(page)).toHaveAttribute('data-route-ende', '8.7000,50.4000');
	const geladen = s.abrufe.length;
	// In der Gruppe kommen die Positionen mit der kleinen Nachfrage, ohne weiteren vollen Abruf.
	const gefragt = s.gruppenAbrufe.length;
	await expect.poll(async () => { await page.clock.runFor(11_000); return s.gruppenAbrufe.length; }, { timeout: 20_000 }).toBeGreaterThan(gefragt);
	await expect(page.locator('.maplibregl-marker', { hasText: 'Florian 1/19' })).toHaveCount(1);
	expect(s.abrufe).toHaveLength(geladen);
	expect(s.gesendet).toEqual([]);
});

test('ein Frame für ein anderes Fahrzeug oder dieselbe Gruppe ändert nichts', async ({ page }) => {
	const s = await oeffnen(page, { geteilt: true });
	await page.getByLabel('Fahrzeug').selectOption('v2');
	await expect(page.locator('.sidebar .convoy-name')).toHaveText('Verlegung Ost');
	await hinweis(page).getByRole('button', { name: 'Schließen' }).click();
	const vorher = s.abrufe.length;

	// Eine Meldung für das vorige Fahrzeug zieht die Verbindung hin und wieder her.
	s.senden({ type: 'gruppe', vehicle_id: 'v1', gruppe: STAMM });
	s.senden({ type: 'gruppe', vehicle_id: 'v2', gruppe: OST });
	// Fahrzeugwechsel innerhalb der Gruppe: freigeben und belegen, also wieder ein Frame.
	await page.getByLabel('Fahrzeug').selectOption('v3');
	s.senden({ type: 'gruppe', vehicle_id: 'v3', gruppe: OST });
	await page.waitForTimeout(800);
	expect(s.abrufe.length).toBe(vorher);
	await expect(hinweis(page)).toHaveCount(0);
	await expect(page.locator('.sidebar .convoy-name')).toHaveText('Verlegung Ost');
});

test('Fahrzeug abgegeben: die Ansicht zeigt wieder den Konvoi des Links', async ({ page }) => {
	const s = await oeffnen(page, { geteilt: true });
	await page.getByLabel('Fahrzeug').selectOption('v2');
	await expect(hinweis(page)).toBeVisible();
	await page.getByLabel('Fahrzeug').selectOption('');
	// Dazu kommt kein `gruppe`, nur der Stand wie beim Aufbau.
	s.senden({ type: 'belegungen', vehicle_ids: [] });
	s.senden({ type: 'fahrt_aufzeichnung', an: false });
	await expect(page.locator('.sidebar .convoy-name')).toHaveText('Verlegung Nord');
	await expect(karte(page)).toHaveAttribute('data-route-ende', '8.9000,50.0000');
	expect(s.abrufe.at(-1)).toBeNull();
	await expect(hinweis(page)).toHaveCount(0);
});

test('Gruppe gelöscht: das Fahrzeug steht nirgends mehr, das Senden endet', async ({ page }) => {
	const s = await oeffnen(page, { geteilt: true });
	await page.getByLabel('Fahrzeug').selectOption('v2');
	await expect(page.locator('.sidebar .convoy-name')).toHaveText('Verlegung Ost');
	await page.getByRole('button', { name: /GPS senden/ }).click();
	await expect(page.getByText('GPS aktiv')).toBeVisible();

	// Der Server behandelt das unbekannte Fahrzeug, als fehlte die Angabe.
	const stamm = nutzlast('stamm');
	await page.route(/\/api\/track\/[^/?]+(\?.*)?$/, (r) => r.fulfill({
		json: { ...stamm, gruppe: null, vehicles: stamm.vehicles.filter((v) => v.id === 'v1' || v.id === 'v4').map((v) => ({ ...v, gruppe: null })) },
	}));
	s.senden({ type: 'gruppen_geaendert' });
	await expect(page.locator('.sidebar .convoy-name')).toHaveText('Verlegung Nord');
	await expect(page.getByText('Dein Fahrzeug steht nicht mehr in diesem Konvoi.')).toBeVisible();
	await expect(page.getByText('GPS aktiv')).toHaveCount(0);
	await expect(page.getByLabel('Fahrzeug')).toHaveValue('');
	await expect(hinweis(page)).toHaveCount(0);
});

test('App-Karte: ohne Teilung kein weiterer voller Abruf, ein Fehler lässt die Karte stehen', async ({ page }) => {
	await page.clock.install();
	const s = await oeffnen(page, { pfad: '/karte?fahrzeug=v2' });
	await expect(karte(page)).toHaveAttribute('data-route-ende', '8.9000,50.0000');
	await page.clock.runFor(31_000);
	await expect.poll(() => s.gruppenAbrufe).toEqual(['v2']);
	await page.route(/\/api\/track\/[^/?]+\/gruppe(\?.*)?$/, (r) => r.fulfill({ status: 404, json: { detail: 'weg' } }));
	await page.clock.runFor(31_000);
	await expect(karte(page)).toHaveAttribute('data-route-ende', '8.9000,50.0000');
	expect(s.abrufe).toHaveLength(1);
});

/** Ein voller Abruf, der hängt, bis der Test ihn loslässt. */
function haken(s: Awaited<ReturnType<typeof oeffnen>>) {
	let los = () => {};
	s.lage.halten = new Promise<void>((r) => (los = r));
	return () => los();
}
const ausfall = (id: string, label: string) => ({
	type: 'alert', alert_type: 'breakdown', vehicle_id: id, vehicle_label: label, level: null, note: null, ts: ALARM_TS,
});

test('ein Alarm während des Nachladens nach einem Funkloch bleibt stehen', async ({ page }) => {
	const s = await oeffnen(page, { geteilt: true });
	await page.getByLabel('Fahrzeug').selectOption('v2');
	await expect(page.locator('.sidebar .convoy-name')).toHaveText('Verlegung Ost');
	const vorher = s.abrufe.length;
	const los = haken(s);
	await s.trennen();
	await expect.poll(() => s.kanaele(), { timeout: 15_000 }).toBe(2);
	await expect.poll(() => s.abrufe.length).toBe(vorher + 1);
	s.senden(ausfall('v3', 'Florian 1/19'));
	await expect(page.getByTestId('alarm-banner')).toContainText('Florian 1/19');
	// Die Antwort ist älter als der Alarm: Sie nimmt ihn nicht weg, sondern wird wiederholt.
	const banner = page.getByTestId('alarm-banner');
	const weg = banner.waitFor({ state: 'detached', timeout: 80 }).then(() => true, () => false);
	los();
	expect(await weg).toBe(false);
	await expect.poll(() => s.abrufe.length).toBe(vorher + 2);
});

test('eine Antwort von vor dem Teilen wirft die Ansicht nicht zurück', async ({ page }) => {
	const s = await oeffnen(page);
	await page.getByLabel('Fahrzeug').selectOption('v2');
	const los = haken(s);
	const vorher = s.abrufe.length;
	await s.trennen();
	await expect.poll(() => s.kanaele(), { timeout: 15_000 }).toBe(2);
	await expect.poll(() => s.abrufe.length).toBe(vorher + 1);
	s.teilen('v2');
	await expect(page.locator('.sidebar .convoy-name')).toHaveText('Verlegung Ost');
	los();
	await page.waitForTimeout(500);
	await expect(page.locator('.sidebar .convoy-name')).toHaveText('Verlegung Ost');
	await expect(karte(page)).toHaveAttribute('data-route-ende', '8.7000,50.4000');
});

test('nach dem Umzug zählt der Alarm der neuen Gruppe sofort, noch vor dem Nachladen', async ({ page }) => {
	const s = await oeffnen(page, { geteilt: true });
	await page.getByLabel('Fahrzeug').selectOption('v1');
	await expect(page.getByLabel('Fahrzeug').locator('optgroup')).toHaveCount(2);
	const los = haken(s);
	s.senden({ type: 'gruppe', vehicle_id: 'v1', gruppe: OST });
	s.senden(ausfall('v3', 'Florian 1/19'));
	await expect(page.getByTestId('alarm-banner')).toContainText('Florian 1/19');
	expect(await toene(page)).toBeGreaterThan(0);
	los();
});

test('heißt die Gruppe wie der Stamm, wird der Umzug trotzdem erkannt', async ({ page }) => {
	const s = await oeffnen(page);
	s.lage.ostName = STAMM.name;
	await page.getByLabel('Fahrzeug').selectOption('v2');
	s.teilen('v2');
	await expect(hinweis(page)).toBeVisible();
});

test('App-Karte mit unbekanntem Fahrzeug lädt im geteilten Konvoi nicht immer wieder voll', async ({ page }) => {
	await page.clock.install();
	const s = await oeffnen(page, { geteilt: true, pfad: '/karte?fahrzeug=weg' });
	await expect(karte(page)).toHaveAttribute('data-route-ende', '8.9000,50.0000');
	await expect.poll(async () => { await page.clock.runFor(11_000); return s.gruppenAbrufe.length; }, { timeout: 20_000 }).toBeGreaterThan(3);
	expect(s.abrufe.length).toBeLessThanOrEqual(2);
});
