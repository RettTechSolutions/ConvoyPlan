/**
 * Halt über Dauer oder feste Abfahrt (Backend: `services/zeitplan.py`).
 *
 * Alle Zeiten sind Ortszeit ohne Zone. Gerechnet wird deshalb in UTC — mit der
 * Zone des Browsers fehlte über die Zeitumstellung eine Stunde gegenüber dem Server.
 */
import type { Waypoint } from '$lib/api';

const ms = (iso: string): number => Date.parse(`${iso.slice(0, 19)}Z`);

/** Haltezeit in Minuten; `null` ohne Ankunft oder Abfahrt, negativ bei Ankunft nach der Abfahrt. */
export function haltMinuten(ankunft: string | null | undefined, abfahrt: string | null | undefined): number | null {
	if (!ankunft || !abfahrt) return null;
	const min = Math.round((ms(abfahrt) - ms(ankunft)) / 60_000);
	return Number.isNaN(min) ? null : min;
}

/** Ankunft plus Haltezeit als Wert für `datetime-local`, auf die volle Minute aufgerundet. */
export function abfahrtAus(ankunft: string | null | undefined, minuten: number): string {
	if (!ankunft) return '';
	const t = Math.ceil(ms(ankunft) / 60_000 + (minuten || 0)) * 60_000;
	return Number.isNaN(t) ? '' : new Date(t).toISOString().slice(0, 16);
}

/** Kommt der Verband erst nach der festen Abfahrt an? Dann fährt er ohne Halt weiter. */
export function zuSpaet(wp: Pick<Waypoint, 'abfahrt_fest' | 'planned_arrival'>): boolean {
	return (!!wp.abfahrt_fest && !!wp.planned_arrival) && ms(wp.planned_arrival) > ms(wp.abfahrt_fest);
}

/** „24.12. 07:00“ */
export function zeitpunkt(iso: string): string {
	return `${iso.slice(8, 10)}.${iso.slice(5, 7)}. ${iso.slice(11, 16)}`;
}

export function dauerText(min: number): string {
	const h = Math.floor(min / 60), m = min % 60;
	if (!h) return `${m} min`;
	return m ? `${h} h ${m} min` : `${h} h`;
}
