/**
 * Texte zu Lkw-Verboten und Zufahrtsbeschränkungen (`DurchfahrtsVerbote.svelte`).
 * Dieselben stehen im Backend in `durchfahrtsverbote.TEXTE` (Marschbefehl,
 * Roadbook) — wer einen ändert, zieht den anderen mit.
 */
import type { DurchfahrtsverbotEntry } from '$lib/api';

const TEXTE: Record<DurchfahrtsverbotEntry['art'], Record<string, string>> = {
	lkw: {
		no: 'Lkw-Verbot',
		destination: 'Lkw-Verbot, Anlieger frei',
		delivery: 'Lkw-Verbot, Lieferverkehr frei',
		agricultural: 'Lkw-Verbot, Landwirtschaft frei',
		discouraged: 'Für Lkw nicht empfohlen',
	},
	zufahrt: {
		no: 'Durchfahrt verboten',
		destination: 'Nur Anlieger',
		customers: 'Nur Kunden',
		delivery: 'Nur Lieferverkehr',
		forestry: 'Nur Forstverkehr',
		agricultural: 'Nur Landwirtschaft',
		private: 'Privatweg',
	},
};

export function verbotText(e: Pick<DurchfahrtsverbotEntry, 'art' | 'wert'>): string {
	return TEXTE[e.art]?.[e.wert] ?? e.wert;
}
