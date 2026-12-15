import { test, expect, type Page, type WebSocketRoute } from '@playwright/test';
import { blockExternal, fahrzeug, mockTrack, toene, tonZaehler, type TrackFahrzeug } from './fixtures';

// Alarme (Technischer Halt, Ausfall) im Fahrer-Link: Banner, Ton, Protokoll,
// Quittieren. Bis 2026-12 wertete die Seite `alert` gar nicht aus — der Server
// schickte ihn, und niemand im Browser bekam ihn mit.
// Der Ton wird gezählt statt gehört: ein Init-Skript ersetzt `AudioContext`.

const ALARM_TS = '2026-09-23T09:12:44.123456+00:00';
const ALARM_TS_ANDERS = '2026-09-23T11:12:44.123456+02:00';

const LF = fahrzeug({ id: 'v1', name: 'LF 10', callsign: 'Florian 1/44', sonderfunktion: null });
const ELW = fahrzeug({ id: 'v2', name: 'ELW 1', callsign: 'Florian 1/11', sonderfunktion: null, position: 2 });

interface Gegenstelle {
	gesendet: () => Record<string, unknown>[];
	senden: (nachricht: unknown) => void;
}

async function kanal(page: Page): Promise<() => Gegenstelle> {
	const gesendet: Record<string, unknown>[] = [];
	let verbindung: WebSocketRoute | null = null;
	await page.routeWebSocket(/\/api\/ws\/track\//, (ws) => {
		verbindung = ws;
		ws.onMessage((roh) => gesendet.push(JSON.parse(String(roh))));
		ws.send(JSON.stringify({ type: 'belegungen', vehicle_ids: [] }));
	});
	return () => {
		if (!verbindung) throw new Error('Kein Kanal');
		return { gesendet: () => gesendet, senden: (n) => verbindung!.send(JSON.stringify(n)) };
	};
}

async function oeffnen(
	page: Page,
	opts: { scope?: 'driver' | 'track'; fahrzeuge?: TrackFahrzeug[]; ohneNotification?: boolean; eigenes?: string } = {},
) {
	await tonZaehler(page, opts.ohneNotification);
	const gegen = await kanal(page);
	await blockExternal(page);
	await mockTrack(page, { scope: opts.scope ?? 'driver', fahrzeuge: opts.fahrzeuge ?? [LF, ELW] });
	await page.goto('/track/aLaRmE', { waitUntil: 'domcontentloaded' });
	await expect.poll(() => { try { gegen(); return true; } catch { return false; } }).toBe(true);
	if (opts.eigenes) {
		await page.getByLabel('Fahrzeug').selectOption(opts.eigenes);
		await expect.poll(() => gegen().gesendet()).toContainEqual({ type: 'belegen', vehicle_id: opts.eigenes });
	}
	return gegen();
}

const ausfallVon = (vehicle_id: string, label: string, ts = ALARM_TS) => ({
	type: 'alert', alert_type: 'breakdown', vehicle_id, vehicle_label: label, level: null, note: 'Kupplung', ts,
});

const protokoll = (page: Page) => page.getByTestId('alarm-protokoll').locator('.alert-row');

test('ein Alarm erscheint als Banner und im Protokoll', async ({ page }) => {
	const gegen = await oeffnen(page);
	gegen.senden(ausfallVon('v2', 'Florian 1/11'));
	await expect(page.getByTestId('alarm-banner')).toContainText('Florian 1/11');
	await expect(protokoll(page)).toHaveCount(1);
	await expect(protokoll(page)).toContainText('Kupplung');
});

test('quittieren geht mit Fahrzeug und Zeitpunkt an den Server', async ({ page }) => {
	const gegen = await oeffnen(page);
	gegen.senden(ausfallVon('v2', 'Florian 1/11'));
	await protokoll(page).getByRole('button', { name: 'Quittieren', exact: true }).click();
	await expect
		.poll(() => gegen.gesendet())
		.toContainEqual({ type: 'alarm_quittieren', vehicle_id: 'v2', alarm_ts: ALARM_TS });
	await expect(page.getByTestId('alarm-banner')).toHaveCount(0);
});

test('ein Lese-Link quittiert nicht', async ({ page }) => {
	const gegen = await oeffnen(page, { scope: 'track' });
	gegen.senden(ausfallVon('v2', 'Florian 1/11'));
	await expect(protokoll(page)).toHaveCount(1);
	await expect(page.getByRole('button', { name: 'Quittieren', exact: true })).toHaveCount(0);
});

test('ein laufender Alarm von vor dem Öffnen steht im Protokoll und tönt nicht', async ({ page }) => {
	await oeffnen(page, {
		fahrzeuge: [LF, { ...ELW, vehicle_status: 'breakdown', alarm_ts: ALARM_TS }],
	});
	await page.getByTestId('alarme-einschalten').click();
	await expect(protokoll(page)).toHaveCount(1);
	await expect(page.getByTestId('alarm-banner')).toContainText('Florian 1/11');
	expect(await toene(page)).toBe(0);
});

test('derselbe Alarm noch einmal über den Kanal: kein zweiter Eintrag, kein Ton', async ({ page }) => {
	const gegen = await oeffnen(page, {
		fahrzeuge: [LF, { ...ELW, vehicle_status: 'breakdown', alarm_ts: ALARM_TS }],
	});
	await page.getByTestId('alarme-einschalten').click();
	gegen.senden(ausfallVon('v2', 'Florian 1/11', ALARM_TS_ANDERS));
	// Ein anderer Frame danach zeigt, dass der erste verarbeitet ist.
	gegen.senden({ type: 'status_update', vehicle_id: 'v1', vehicle_status: 'en_route' });
	await expect(protokoll(page)).toHaveCount(1);
	expect(await toene(page)).toBe(0);
});

test('Signal aus unterdrückt den Ton, Ton tönt', async ({ page }) => {
	const gegen = await oeffnen(page);
	await page.getByTestId('alarme-einschalten').click();
	await page.getByLabel('Signal bei Ausfall').selectOption('aus');
	gegen.senden(ausfallVon('v2', 'Florian 1/11'));
	await expect(protokoll(page)).toHaveCount(1);
	expect(await toene(page)).toBe(0);

	gegen.senden({
		type: 'alert', alert_type: 'technical_halt', vehicle_id: 'v1', vehicle_label: 'Florian 1/44',
		level: null, note: null, ts: '2026-09-23T09:20:00Z',
	});
	await expect(protokoll(page)).toHaveCount(2);
	await expect.poll(() => toene(page)).toBeGreaterThan(0);
});

test('die Einstellung bleibt nach dem Neuladen', async ({ page }) => {
	await oeffnen(page);
	await page.getByLabel('Signal bei Technischem Halt').selectOption('vibration');
	await page.reload({ waitUntil: 'domcontentloaded' });
	await expect(page.getByLabel('Signal bei Technischem Halt')).toHaveValue('vibration');
});

test('der eigene Alarm tönt nicht und hat kein Banner', async ({ page }) => {
	const gegen = await oeffnen(page, { eigenes: 'v1' });
	await page.getByTestId('alarme-einschalten').click();
	gegen.senden(ausfallVon('v1', 'Florian 1/44'));
	await expect(protokoll(page)).toHaveCount(1);
	await expect(page.getByTestId('alarm-banner')).toHaveCount(0);
	expect(await toene(page)).toBe(0);
});

test('ohne Notification-API lassen sich Alarme einschalten', async ({ page }) => {
	await oeffnen(page, { ohneNotification: true });
	await page.getByTestId('alarme-einschalten').click();
	await expect(page.getByTestId('alarme-an')).toBeVisible();
	await expect(page.getByTestId('benachrichtigung-hinweis')).toBeVisible();
});

test('endet der Alarm, verschwindet das Banner, der Eintrag bleibt', async ({ page }) => {
	const gegen = await oeffnen(page);
	gegen.senden(ausfallVon('v2', 'Florian 1/11'));
	await expect(page.getByTestId('alarm-banner')).toBeVisible();
	gegen.senden({ type: 'status_update', vehicle_id: 'v2', vehicle_status: 'en_route' });
	await expect(page.getByTestId('alarm-banner')).toHaveCount(0);
	await expect(protokoll(page)).toHaveCount(1);
});

test('ein Alarm aus dem Funkloch steht nach dem Neuverbinden im Protokoll, ohne Ton', async ({ page }) => {
	const verbindungen: WebSocketRoute[] = [];
	await tonZaehler(page);
	await page.routeWebSocket(/\/api\/ws\/track\//, (ws) => {
		verbindungen.push(ws);
		ws.send(JSON.stringify({ type: 'belegungen', vehicle_ids: [] }));
	});
	await blockExternal(page);
	await mockTrack(page, { scope: 'driver', fahrzeuge: [LF, ELW] });
	await page.goto('/track/aLaRmE', { waitUntil: 'domcontentloaded' });
	await expect.poll(() => verbindungen.length).toBe(1);
	await page.getByTestId('alarme-einschalten').click();
	await expect(protokoll(page)).toHaveCount(0);

	// Während der Kanal weg ist, fällt ELW aus — der Alarm-Frame kommt nie an.
	await mockTrack(page, {
		scope: 'driver', fahrzeuge: [LF, { ...ELW, vehicle_status: 'breakdown', alarm_ts: ALARM_TS }],
	});
	await verbindungen[0].close();

	await expect.poll(() => verbindungen.length, { timeout: 15_000 }).toBeGreaterThan(1);
	await expect(protokoll(page)).toHaveCount(1);
	await expect(protokoll(page)).toContainText('Florian 1/11');
	// Der Alarm läuft: das Banner gehört dazu, nicht nur der Eintrag.
	await expect(page.getByTestId('alarm-banner')).toContainText('Florian 1/11');
	expect(await toene(page)).toBe(0);
});

test('endet oder wird der Alarm im Funkloch quittiert, stimmt es nach dem Neuverbinden', async ({ page }) => {
	const verbindungen: WebSocketRoute[] = [];
	await tonZaehler(page);
	await page.routeWebSocket(/\/api\/ws\/track\//, (ws) => {
		verbindungen.push(ws);
		ws.send(JSON.stringify({ type: 'belegungen', vehicle_ids: [] }));
	});
	await blockExternal(page);
	await mockTrack(page, { scope: 'driver', fahrzeuge: [LF, ELW] });
	await page.goto('/track/aLaRmE', { waitUntil: 'domcontentloaded' });
	await expect.poll(() => verbindungen.length).toBe(1);
	verbindungen[0].send(JSON.stringify({ type: 'status_update', vehicle_id: 'v2', vehicle_status: 'breakdown' }));
	verbindungen[0].send(JSON.stringify(ausfallVon('v2', 'Florian 1/11')));
	verbindungen[0].send(JSON.stringify({ type: 'status_update', vehicle_id: 'v1', vehicle_status: 'technical_halt' }));
	verbindungen[0].send(JSON.stringify({
		type: 'alert', alert_type: 'technical_halt', vehicle_id: 'v1', vehicle_label: 'Florian 1/44',
		level: null, note: null, ts: '2026-09-23T09:20:00Z',
	}));
	await expect(protokoll(page)).toHaveCount(2);
	await expect(page.getByTestId('alarm-banner')).toBeVisible();

	// Im Funkloch: ELW fährt wieder, der Halt von LF wird quittiert.
	await mockTrack(page, {
		scope: 'driver',
		fahrzeuge: [
			{ ...LF, vehicle_status: 'technical_halt', alarm_ts: '2026-09-23T09:20:00Z',
				alarm_quittiert_at: '2026-09-23T09:21:00Z', alarm_quittiert_von: 'Florian 1/11' },
			{ ...ELW, vehicle_status: 'en_route' },
		],
	});
	await verbindungen[0].close();

	await expect.poll(() => verbindungen.length, { timeout: 15_000 }).toBeGreaterThan(1);
	await expect(protokoll(page).filter({ hasText: 'Florian 1/44' })).toContainText('Quittiert von Florian 1/11');
	await expect(page.getByTestId('alarm-banner')).toHaveCount(0);
	await expect(protokoll(page)).toHaveCount(2);
});

test('ohne Verbindung quittiert der Fahrer-Link nicht zum Schein', async ({ page }) => {
	const verbindungen: WebSocketRoute[] = [];
	await tonZaehler(page);
	await page.routeWebSocket(/\/api\/ws\/track\//, (ws) => {
		verbindungen.push(ws);
		// Nur die erste Verbindung hält; jeder neue Versuch scheitert sofort.
		if (verbindungen.length > 1) { void ws.close(); return; }
		ws.send(JSON.stringify({ type: 'belegungen', vehicle_ids: [] }));
	});
	await blockExternal(page);
	await mockTrack(page, { scope: 'driver', fahrzeuge: [LF, ELW] });
	await page.goto('/track/aLaRmE', { waitUntil: 'domcontentloaded' });
	await expect.poll(() => verbindungen.length).toBe(1);
	verbindungen[0].send(JSON.stringify(ausfallVon('v2', 'Florian 1/11')));
	await expect(protokoll(page)).toHaveCount(1);
	await verbindungen[0].close();
	await expect.poll(() => verbindungen.length, { timeout: 15_000 }).toBeGreaterThan(1);

	await protokoll(page).getByRole('button', { name: 'Quittieren', exact: true }).click();
	await expect(page.getByText('Keine Verbindung – Alarm nicht quittiert')).toBeVisible();
	await expect(protokoll(page).getByRole('button', { name: 'Quittieren', exact: true })).toBeVisible();
});

test('nach dem Neuladen wird „Alarme einschalten“ wieder angeboten', async ({ page }) => {
	await oeffnen(page);
	await page.getByTestId('alarme-einschalten').click();
	await expect(page.getByTestId('alarme-an')).toBeVisible();
	await page.reload({ waitUntil: 'domcontentloaded' });
	await expect(page.getByTestId('alarme-einschalten')).toBeVisible();
});

test('ein angehaltener Tonkontext wird beim Alarm wieder aufgenommen', async ({ page }) => {
	await tonZaehler(page, false, true);
	const gegen = await kanal(page);
	await blockExternal(page);
	await mockTrack(page, { scope: 'driver', fahrzeuge: [LF, ELW] });
	await page.goto('/track/aLaRmE', { waitUntil: 'domcontentloaded' });
	await expect.poll(() => { try { gegen(); return true; } catch { return false; } }).toBe(true);
	// Kein Klick auf „Alarme einschalten" — der Kontext entsteht beim Alarm, angehalten.
	gegen().senden(ausfallVon('v2', 'Florian 1/11'));
	await expect(protokoll(page)).toHaveCount(1);
	await expect.poll(() => page.evaluate(() => (window as unknown as { __resumes: number }).__resumes)).toBeGreaterThan(0);
});
