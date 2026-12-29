// Abmarschzeit eines Konvois in Planung: Erinnerung und automatisches Aktivieren.
// `start_time` ist Ortszeit ohne Zone (Backend: services/auto_aktivierung.py).
import type { Convoy } from '$lib/api';

type Felder = Pick<Convoy, 'status' | 'start_time' | 'auto_aktivieren' | 'teilung_geplant'>;

/** Danach erinnert nichts mehr: Nicht jeder geplante Konvoi wird je aktiviert. */
export const ERINNERN_BIS_MS = 24 * 3600_000;
/** So lange hat der Server Zeit, selbst zu aktivieren, bevor die Erinnerung kommt. */
export const AUTO_FRIST_MS = 60_000;

/** Startzeit erreicht, aber noch in Planung? */
export function faellig(k: Felder, jetzt: number): boolean {
	// Eine geplante Gruppe fährt mit der Teilung los, nicht von selbst.
	if (k.status !== 'planning' || !k.start_time || k.teilung_geplant) return false;
	const seit = jetzt - Date.parse(k.start_time);
	return seit >= 0 && seit < ERINNERN_BIS_MS;
}

/** Wie `faellig`, aber mit Schalter erst, wenn der Server es nicht selbst getan hat. */
export function erinnern(k: Felder, jetzt: number): boolean {
	return faellig(k, k.auto_aktivieren ? jetzt - AUTO_FRIST_MS : jetzt);
}

/** Lässt sich der Schalter einschalten? Das Backend lehnt sonst mit 422 ab. */
export function autoMoeglich(startTime: string | null | undefined, jetzt: number): boolean {
	return !!startTime && Date.parse(startTime) > jetzt;
}

export function abmarschText(startTime: string): string {
	return new Date(startTime).toLocaleString('de-DE', {
		day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit',
	}) + ' Uhr';
}
