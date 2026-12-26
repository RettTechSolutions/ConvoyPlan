/**
 * Was für eine Gruppe von Fotos gilt: gelesen, gerade aufgenommen oder von Hand
 * gesetzt. Rein, damit Seite und Anfrage nie Verschiedenes behaupten.
 *
 * Ob ein Ort an der Strecke liegt, steht hier absichtlich nirgends: Mit dieser
 * Auskunft ließe sich über den Link abfragen, wo der Konvoi ist.
 */

import type { Metadaten } from './exif';
import { gruppenOrt, type FotoInfo } from './gruppen';

export type Gps = NonNullable<Metadaten['gps']>;

export interface AngabenFoto extends FotoInfo {
	/** Eben mit dieser Seite aufgenommen. */
	ausKamera: boolean;
}

export interface Angaben {
	aufnahme: number | null;
	zeitQuelle: 'foto' | 'kamera' | 'hand' | 'fehlt';
	gps: Gps | null;
	ortQuelle: 'foto' | 'hand' | 'fehlt';
}

/** Älteres nimmt der Server nicht an. */
export const HOECHSTENS_TAGE = 14;
const HOECHSTENS_MS = HOECHSTENS_TAGE * 24 * 60 * 60_000;

export function angabenVon(gruppe: AngabenFoto[], zeitHand?: number, ortHand?: Gps): Angaben {
	const gelesen = gruppenOrt(gruppe);
	const ausKamera = gruppe.some((f) => f.ausKamera && f.aufnahme === gelesen.aufnahme);
	return {
		aufnahme: zeitHand ?? gelesen.aufnahme,
		zeitQuelle: zeitHand !== undefined ? 'hand' : gelesen.aufnahme === null ? 'fehlt' : ausKamera ? 'kamera' : 'foto',
		gps: ortHand ?? gelesen.gps,
		ortQuelle: ortHand ? 'hand' : gelesen.gps ? 'foto' : 'fehlt',
	};
}

export const uhrzeit = (ms: number) =>
	`${new Date(ms).toLocaleString('de-DE', { day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' })} Uhr`;

export function zeitText(a: Angaben, video = false): string {
	if (a.aufnahme === null) return 'Uhrzeit fehlt. Es gilt der Moment des Abschickens.';
	const woher = { foto: video ? 'aus dem Video' : 'aus dem Foto', kamera: 'gerade aufgenommen', hand: 'von dir gesetzt', fehlt: '' };
	return `${uhrzeit(a.aufnahme)} · ${woher[a.zeitQuelle]}`;
}

export function ortText(a: Angaben, video = false): string {
	const worin = video ? 'Video' : 'Foto';
	return {
		foto: `Ort im ${worin} gefunden`,
		hand: 'Ort von dir gesetzt',
		fehlt: `Kein Ort im ${worin}. Wir nehmen die Stelle, an der der Konvoi zu dieser Zeit war.`,
	}[a.ortQuelle];
}

/** Wert für `datetime-local`: Ortszeit des Telefons, auf die Minute. */
export function alsFeld(ms: number): string {
	const d = new Date(ms);
	const z = (n: number) => String(n).padStart(2, '0');
	return `${d.getFullYear()}-${z(d.getMonth() + 1)}-${z(d.getDate())}T${z(d.getHours())}:${z(d.getMinutes())}`;
}

/** Auf die volle Minute danach, damit die früheste wählbare auch gilt. */
export const fruehestens = (jetzt: number) => Math.ceil((jetzt - HOECHSTENS_MS) / 60_000) * 60_000;

/** Der gewählte Moment, oder was daran nicht geht. */
export function zeitLesen(wert: string, jetzt: number): number | string {
	const ms = new Date(wert).getTime();
	if (!wert || Number.isNaN(ms)) return 'Bitte Datum und Uhrzeit angeben.';
	if (ms > jetzt) return 'Das liegt in der Zukunft.';
	if (ms < fruehestens(jetzt)) return `Das ist länger als ${HOECHSTENS_TAGE} Tage her.`;
	return ms;
}
