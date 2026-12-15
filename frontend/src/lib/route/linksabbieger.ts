/**
 * Texte zum Linksabbiegen über Gegenverkehr (`Linksabbieger.svelte`). Derselbe
 * steht im Backend in `services/linksabbieger.py`, `text()` (Marschbefehl,
 * Word-Vorlage, Roadbook) — wer einen ändert, zieht den anderen mit;
 * `e2e/linksabbieger.spec.ts` vergleicht beide.
 */
import type { LinksabbiegerEntry } from '$lib/api';

export function linksabbiegerText(e: Pick<LinksabbiegerEntry, 'strasse'>): string {
	const strasse = (e.strasse ?? '').trim();
	return strasse ? `Linksabbiegen über Gegenverkehr auf ${strasse}` : 'Linksabbiegen über Gegenverkehr';
}

/** „+1,5 km, +1 min" — was die neue Route gegenüber der alten kostet. */
export function unterschiedText(vorher: { m: number; s: number }, nachher: { m: number; s: number }): string {
	const km = (nachher.m - vorher.m) / 1000;
	const min = Math.round((nachher.s - vorher.s) / 60);
	const zeichen = (x: number) => (x > 0 ? '+' : x < 0 ? '−' : '±');
	const kmText = `${zeichen(km)}${Math.abs(km).toFixed(1).replace('.', ',')} km`;
	return `Neue Route: ${kmText}, ${zeichen(min)}${Math.abs(min)} min`;
}
