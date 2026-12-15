import { test, expect } from '@playwright/test';
import {
	EINSTELLUNG_VORGABE, alarmAusFrame, einstellungLesen, einstellungSchreiben, offeneAlarme,
	quittiertAnwenden, signalFuer, zusammenfuehren, type Alarm,
} from '../src/lib/tracking/alarme';

/**
 * Die Alarmregeln ohne Browser: Was ist ein Alarm, wann ist er derselbe, wann
 * tönt er. Fahrer-Link und Tracking-Ansicht nutzen dieselben Funktionen.
 */

const TS = '2026-09-23T09:12:44.123456+00:00';
const TS_ANDERS = '2026-09-23T11:12:44.123456+02:00'; // derselbe Zeitpunkt

let n = 0;
const neueId = () => `t${++n}`;

function alarm(teil: Partial<Alarm> = {}): Alarm {
	return {
		id: neueId(), alert_type: 'breakdown', vehicle_id: 'v1', vehicle_label: 'Florian 1/44',
		level: null, note: null, ts: TS, acknowledged: false, quittiert_von: null, ...teil,
	};
}

test('alarmAusFrame liest nur echte Alarme', () => {
	expect(alarmAusFrame({ type: 'status_update', vehicle_id: 'v1' }, 'x')).toBeNull();
	expect(alarmAusFrame({ type: 'alert', alert_type: 'quatsch', vehicle_id: 'v1', ts: TS }, 'x')).toBeNull();
	expect(alarmAusFrame({ type: 'alert', alert_type: 'breakdown', ts: TS }, 'x')).toBeNull();
	expect(alarmAusFrame(null, 'x')).toBeNull();
	const a = alarmAusFrame({
		type: 'alert', alert_type: 'technical_halt', vehicle_id: 'v2', vehicle_label: 'ELW',
		level: 'kurz', note: 'Reifen', ts: TS,
	}, 'x');
	expect(a).toEqual({
		id: 'x', alert_type: 'technical_halt', vehicle_id: 'v2', vehicle_label: 'ELW', level: 'kurz',
		note: 'Reifen', ts: TS, acknowledged: false, quittiert_von: null,
	});
});

test('offeneAlarme nimmt nur Fahrzeuge mit Alarmstatus und Zeitpunkt', () => {
	const liste = offeneAlarme([
		{ vehicle_id: 'v1', label: 'A', status: 'breakdown', ts: TS, quittiert_von: null },
		{ vehicle_id: 'v2', label: 'B', status: 'technical_halt', ts: TS, quittiert_von: 'ELW' },
		{ vehicle_id: 'v3', label: 'C', status: 'en_route', ts: TS, quittiert_von: null },
		{ vehicle_id: 'v4', label: 'D', status: 'breakdown', ts: null, quittiert_von: null },
	], neueId);
	expect(liste.map((a) => a.vehicle_id)).toEqual(['v1', 'v2']);
	expect(liste[0].acknowledged).toBe(false);
	expect(liste[1]).toMatchObject({ acknowledged: true, quittiert_von: 'ELW', alert_type: 'technical_halt' });
});

test('zusammenfuehren: derselbe Alarm anders geschrieben ist kein neuer', () => {
	const vorhanden = [alarm({ ts: TS_ANDERS })];
	const { liste, hinzu } = zusammenfuehren(vorhanden, [alarm({ ts: TS })]);
	expect(hinzu).toEqual([]);
	expect(liste).toHaveLength(1);
	expect(liste[0]).toBe(vorhanden[0]);
});

test('zusammenfuehren: Neues vorne, nach Zeit, höchstens 50', () => {
	const alt = alarm({ vehicle_id: 'v1', ts: '2026-09-23T09:00:00Z' });
	const neu = alarm({ vehicle_id: 'v2', ts: '2026-09-23T10:00:00Z' });
	const { liste, hinzu } = zusammenfuehren([alt], [neu]);
	expect(hinzu).toEqual([neu]);
	expect(liste.map((a) => a.vehicle_id)).toEqual(['v2', 'v1']);

	const viele = Array.from({ length: 60 }, (_, i) =>
		alarm({ vehicle_id: `v${i}`, ts: new Date(Date.UTC(2026, 8, 23, 9, i)).toISOString() }));
	const r = zusammenfuehren([], viele);
	expect(r.liste).toHaveLength(50);
	expect(r.liste[0].vehicle_id).toBe('v59');
});

test('quittiertAnwenden trifft nur Fahrzeug und Zeitpunkt', () => {
	const liste = [alarm({ vehicle_id: 'v1' }), alarm({ vehicle_id: 'v2' }), alarm({ vehicle_id: 'v1', ts: '2026-09-23T08:00:00Z' })];
	const r = quittiertAnwenden(liste, 'v1', TS_ANDERS, 'ELW 1');
	expect(r.map((a) => a.quittiert_von)).toEqual(['ELW 1', null, null]);
	expect(r.map((a) => a.acknowledged)).toEqual([true, false, false]);
});

test('signalFuer: eigenes Fahrzeug schweigt, sonst je Art', () => {
	const e = { breakdown: 'ton', technical_halt: 'vibration' } as const;
	expect(signalFuer(alarm({ vehicle_id: 'v1' }), e, 'v1')).toBe('aus');
	expect(signalFuer(alarm({ vehicle_id: 'v1' }), e, null)).toBe('ton');
	expect(signalFuer(alarm({ alert_type: 'technical_halt' }), e, 'v9')).toBe('vibration');
});

test('einstellungLesen: Unsinn ergibt die Vorgabe, Gültiges bleibt', () => {
	expect(EINSTELLUNG_VORGABE).toEqual({ breakdown: 'ton', technical_halt: 'ton' });
	expect(einstellungLesen(null)).toEqual(EINSTELLUNG_VORGABE);
	expect(einstellungLesen('kaputt')).toEqual(EINSTELLUNG_VORGABE);
	expect(einstellungLesen('{"breakdown":"laut"}')).toEqual(EINSTELLUNG_VORGABE);
	expect(einstellungLesen('{"breakdown":"aus","technical_halt":"laut"}'))
		.toEqual({ breakdown: 'aus', technical_halt: 'ton' });
	const e = { breakdown: 'vibration', technical_halt: 'aus' } as const;
	expect(einstellungLesen(einstellungSchreiben(e))).toEqual(e);
});

test('zusammenfuehren übernimmt eine Quittung, die inzwischen am Server steht', () => {
	const vorhanden = [alarm({ vehicle_id: 'v1' })];
	const { liste, hinzu } = zusammenfuehren(vorhanden, [alarm({ vehicle_id: 'v1', acknowledged: true, quittiert_von: 'ELW 1' })]);
	expect(hinzu).toEqual([]);
	expect(liste[0]).toMatchObject({ id: vorhanden[0].id, acknowledged: true, quittiert_von: 'ELW 1' });
});

test('notify.ts lässt sich importieren, wenn der Storage wirft (Server-Render)', async () => {
	const g = globalThis as Record<string, unknown>;
	const kaputt = { getItem() { throw new Error('kein Storage'); }, setItem() { throw new Error('kein Storage'); } };
	g.localStorage = kaputt;
	g.sessionStorage = kaputt;
	try {
		const m = await import('../src/lib/tracking/notify');
		let wert: unknown;
		m.alarmEinstellung.subscribe((e) => { wert = e; })();
		expect(wert).toEqual(EINSTELLUNG_VORGABE);
	} finally {
		delete g.localStorage;
		delete g.sessionStorage;
	}
});
