/**
 * Texte zu den Autobahnbaustellen (`Baustellen.svelte`). `grenzeText` und
 * `zeitraumText` stehen gleich im Backend (`services/baustellen.py`, Marschbefehl,
 * Word-Vorlage, Roadbook) — wer einen ändert, zieht den anderen mit.
 */
import type { BaustelleEntry, BaustellenPruefung } from '$lib/api';

const de = (x: number, stellen: number) => x.toFixed(stellen).replace('.', ',');

const ART_TEXT: Partial<Record<NonNullable<BaustelleEntry['art']>, string>> = {
	sperrung: 'Autobahn gesperrt',
	auffahrt: 'Auffahrt gesperrt',
	abfahrt: 'Abfahrt gesperrt',
	rampe: 'Rampe gesperrt',
};
export const istSperrung = (e: Pick<BaustelleEntry, 'art'>) => !!e.art && e.art !== 'baustelle';

const STUFE: Record<BaustelleEntry['stufe'], string> = {
	gesperrt: 'passt nicht durch',
	zeit: 'Zeitraum prüfen',
	pruefen: 'prüfen – Fahrtrichtung unklar',
	knapp: 'knapp',
	unbekannt: 'Fahrzeugmaß fehlt',
	frei: '',
};
export function stufeText(e: Pick<BaustelleEntry, 'art' | 'stufe'>): string {
	if (istSperrung(e) && e.stufe === 'gesperrt') return 'gesperrt zur Durchfahrt';
	if (istSperrung(e) && e.stufe === 'pruefen') return 'prüfen – Meldung unklar';
	return STUFE[e.stufe];
}

/** „max. 3,00 m breit, 3,5 t" bzw. „Abfahrt gesperrt" */
export function grenzeText(e: Pick<BaustelleEntry, 'art' | 'breite_m' | 'gewicht_t'>): string {
	if (istSperrung(e)) return ART_TEXT[e.art!] ?? 'gesperrt';
	const teile = [
		e.breite_m != null ? `${de(e.breite_m, 2)} m breit` : '',
		e.gewicht_t != null ? `${de(e.gewicht_t, 1)} t` : '',
	].filter(Boolean);
	return teile.length ? `max. ${teile.join(', ')}` : '';
}

// Ortszeit ohne Zone: am Text gerechnet, nicht über die Zone des Browsers.
const tag = (iso: string) => `${iso.slice(8, 10)}.${iso.slice(5, 7)}.${iso.slice(2, 4)}`;
const uhr = (iso: string) => iso.slice(11, 16);
function vortag(iso: string): string {
	const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
	d.setUTCDate(d.getUTCDate() - 1);
	return d.toISOString();
}

/** „22.12.26 11:00 – 14:30", „bis 31.12.26"; nicht lesbar: „Zeitraum unklar". */
export function zeitraumText(e: Pick<BaustelleEntry, 'zeit_unklar' | 'gilt_von' | 'gilt_bis'>): string {
	if (e.zeit_unklar) return 'Zeitraum unklar';
	const { gilt_von: von, gilt_bis: bis } = e;
	if (!von && !bis) return '';
	// Mitternacht als Ende heißt im Alltag: bis zum Tag davor.
	if (bis && uhr(bis) === '00:00' && (!von || uhr(von) === '00:00')) {
		return `${von ? `${tag(von)} – ` : 'bis '}${tag(vortag(bis))}`;
	}
	if (!von) return `bis ${tag(bis!)} ${uhr(bis!)}`;
	if (!bis) return `ab ${tag(von)} ${uhr(von)}`;
	return `${tag(von)} ${uhr(von)} – ${bis.slice(0, 10) === von.slice(0, 10) ? '' : `${tag(bis)} `}${uhr(bis)}`;
}

/** Breitestes und schwerstes Fahrzeug, wie das Backend vergleicht. */
export function verbandsmasse(fahrzeuge: { width_cm?: number | null; weight_kg: number | null }[]) {
	const breiten = fahrzeuge.map((v) => v.width_cm ?? 0).filter((b) => b > 0);
	const gewichte = fahrzeuge.map((v) => v.weight_kg ?? 0).filter((g) => g > 0);
	return {
		breite_m: breiten.length ? Math.max(...breiten) / 100 : null,
		gewicht_t: gewichte.length ? Math.round(Math.max(...gewichte) / 10) / 100 : null,
		ohne_breite: fahrzeuge.length - breiten.length,
	};
}

/** Haben sich Fahrzeuge oder Startzeit seit der Prüfung geändert? */
export function istVeraltet(
	p: BaustellenPruefung,
	jetzt: ReturnType<typeof verbandsmasse>,
	startzeit: string | null | undefined,
): boolean {
	return (
		(p.breite_m ?? null) !== jetzt.breite_m ||
		(p.gewicht_t ?? null) !== jetzt.gewicht_t ||
		(p.ohne_breite ?? 0) !== jetzt.ohne_breite ||
		(p.abmarsch ?? '').slice(0, 16) !== (startzeit ?? '').slice(0, 16)
	);
}

/** Beim Öffnen von selbst neu prüfen: Baustellen wechseln, auch wenn die Route bleibt. */
export const ALT_NACH_MS = 12 * 60 * 60 * 1000;
