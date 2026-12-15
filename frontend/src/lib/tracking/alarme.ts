// Alarme im Einsatz (Technischer Halt, Ausfall): was einer ist, wann zwei
// derselbe sind und ob er tönt. Ohne DOM, damit Fahrer-Link und
// Tracking-Ansicht dieselben Regeln haben und Playwright sie direkt prüft
// (`e2e/alarme-logik.spec.ts`). Ton, Vibration und Systembenachrichtigung
// stehen in `notify.ts`.
//
// Ein Alarm ist erkannt an Fahrzeug **und** Zeitpunkt (`ts` = `status_changed_at`
// am Server, im Fahrer-Link `alarm_ts`), verglichen als Zeitpunkt, nicht als
// Text — so wie der Server die Quittung zuordnet.

export type AlarmArt = 'technical_halt' | 'breakdown';
export const ALARM_ARTEN: readonly AlarmArt[] = ['technical_halt', 'breakdown'];

export interface Alarm {
	id: string;
	alert_type: AlarmArt;
	vehicle_id: string;
	vehicle_label: string | null;
	level: string | null;
	note: string | null;
	ts: string;
	acknowledged: boolean;
	/** Wer den Alarm am Server quittiert hat — `null`, solange es niemand tat. */
	quittiert_von: string | null;
}

/** Wie laut ein Alarm auf diesem Gerät ist. */
export type SignalModus = 'ton' | 'vibration' | 'aus';
export type AlarmEinstellung = Record<AlarmArt, SignalModus>;
export const EINSTELLUNG_VORGABE: Readonly<AlarmEinstellung> = { breakdown: 'ton', technical_halt: 'ton' };
const MODI: readonly SignalModus[] = ['ton', 'vibration', 'aus'];

/** Ein Fahrzeug, wie es beim Laden ankommt — daraus entstehen laufende Alarme. */
export interface AlarmQuelle {
	vehicle_id: string;
	label: string | null;
	status: string | null | undefined;
	ts: string | null | undefined;
	level?: string | null;
	note?: string | null;
	quittiert_von: string | null | undefined;
}

/** Höchstens so viele Einträge hält das Protokoll. */
export const PROTOKOLL_MAX = 50;

const istArt = (x: unknown): x is AlarmArt => ALARM_ARTEN.includes(x as AlarmArt);
const textOderNull = (x: unknown) => (typeof x === 'string' ? x : null);

/** Derselbe Zeitpunkt, gleich wie geschrieben. */
export function gleicherZeitpunkt(a: string, b: string): boolean {
	return Date.parse(a) === Date.parse(b);
}

const derselbe = (a: Alarm, b: Alarm) => a.vehicle_id === b.vehicle_id && gleicherZeitpunkt(a.ts, b.ts);

/** Ein `alert`-Frame aus dem Kanal — oder `null`, wenn es keiner ist. */
export function alarmAusFrame(raw: unknown, id: string): Alarm | null {
	if (!raw || typeof raw !== 'object') return null;
	const m = raw as Record<string, unknown>;
	if (m.type !== 'alert' || !istArt(m.alert_type) || typeof m.vehicle_id !== 'string') return null;
	return {
		id,
		alert_type: m.alert_type,
		vehicle_id: m.vehicle_id,
		vehicle_label: textOderNull(m.vehicle_label),
		level: textOderNull(m.level),
		note: textOderNull(m.note),
		ts: typeof m.ts === 'string' ? m.ts : new Date().toISOString(),
		acknowledged: false,
		quittiert_von: null,
	};
}

/** Die Alarme, die beim Laden schon liefen — Fahrzeuge mit Alarmstatus und Zeitpunkt. */
export function offeneAlarme(quellen: AlarmQuelle[], neueId: () => string): Alarm[] {
	const liste: Alarm[] = [];
	for (const q of quellen) {
		if (!istArt(q.status) || !q.ts) continue;
		liste.push({
			id: neueId(),
			alert_type: q.status,
			vehicle_id: q.vehicle_id,
			vehicle_label: q.label,
			level: q.level ?? null,
			note: q.note ?? null,
			ts: q.ts,
			acknowledged: !!q.quittiert_von,
			quittiert_von: q.quittiert_von ?? null,
		});
	}
	return liste;
}

/**
 * Neue Alarme ins Protokoll. Ein schon bekannter bleibt, wie er ist (samt
 * Quittung und Kennung); `hinzu` sind die wirklich neuen — nur sie dürfen tönen.
 */
export function zusammenfuehren(liste: Alarm[], neu: Alarm[]): { liste: Alarm[]; hinzu: Alarm[] } {
	const hinzu: Alarm[] = [];
	for (const a of neu) {
		const bekannt = liste.find((b) => derselbe(a, b));
		if (bekannt) {
			// Eine Quittung, die inzwischen am Server steht (Funkloch), gilt auch hier.
			if (a.quittiert_von && !bekannt.quittiert_von) {
				liste = liste.map((b) => (b === bekannt ? { ...b, acknowledged: true, quittiert_von: a.quittiert_von } : b));
			}
			continue;
		}
		if (hinzu.some((b) => derselbe(a, b))) continue;
		hinzu.push(a);
	}
	if (!hinzu.length) return { liste, hinzu };
	const alle = [...hinzu, ...liste].sort((a, b) => Date.parse(b.ts) - Date.parse(a.ts));
	return { liste: alle.slice(0, PROTOKOLL_MAX), hinzu };
}

/** Eine Quittung (`alarm_quittiert`) am passenden Eintrag vermerken. */
export function quittiertAnwenden(liste: Alarm[], vehicle_id: string, alarm_ts: string, von: string): Alarm[] {
	return liste.map((a) =>
		a.vehicle_id === vehicle_id && gleicherZeitpunkt(a.ts, alarm_ts)
			? { ...a, acknowledged: true, quittiert_von: von }
			: a
	);
}

/** Wie laut dieser Alarm hier ist. Der eigene schweigt — die Besatzung weiß es. */
export function signalFuer(a: Alarm, e: AlarmEinstellung, eigenesFahrzeug: string | null): SignalModus {
	if (eigenesFahrzeug && a.vehicle_id === eigenesFahrzeug) return 'aus';
	return e[a.alert_type];
}

/** Gespeicherte Einstellung lesen; Unlesbares fällt je Art auf die Vorgabe. */
export function einstellungLesen(roh: string | null): AlarmEinstellung {
	const e: AlarmEinstellung = { ...EINSTELLUNG_VORGABE };
	if (!roh) return e;
	try {
		const obj = JSON.parse(roh) as Record<string, unknown>;
		if (obj && typeof obj === 'object') {
			for (const art of ALARM_ARTEN) {
				if (MODI.includes(obj[art] as SignalModus)) e[art] = obj[art] as SignalModus;
			}
		}
	} catch { /* Vorgabe */ }
	return e;
}

export function einstellungSchreiben(e: AlarmEinstellung): string {
	return JSON.stringify({ breakdown: e.breakdown, technical_halt: e.technical_halt });
}

/** Text der Art, wie ihn Banner und Benachrichtigung zeigen. */
export function artText(art: AlarmArt): string {
	return art === 'breakdown' ? 'Ausfall/Störung' : 'Technischer Halt';
}
