/**
 * Verbindungsprotokoll: aus den Ereignissen lesbare Zeilen (backend/app/services/verbindungsprotokoll.py).
 * Ohne DOM. Eine unbekannte Art eines neueren Servers fällt weg.
 */
import type { VerbindungsEreignis } from '$lib/api';

export type Ton = 'schlecht' | 'gut' | 'neutral';

export function dauerText(s: number): string {
	if (s < 60) return `${s} s`;
	const min = Math.round(s / 60);
	return min < 60 ? `${min} min` : `${Math.floor(min / 60)} h ${min % 60} min`;
}

const HINDERNIS: Record<string, string> = {
	'services-disabled': 'Ortungsdienste am Telefon ausgeschaltet',
	'foreground-denied': 'Standortfreigabe entzogen',
	ungenau: 'Nur ungefährer Standort erlaubt',
};

export function zeile(e: VerbindungsEreignis): { text: string; ton: Ton } | null {
	const lang = e.dauer_s != null ? ` ${dauerText(e.dauer_s)}` : '';
	switch (e.art) {
		case 'luecke':
			switch (e.grund) {
				case 'verbunden':
					return { text: `Keine Position für${lang}, obwohl die Verbindung stand. Das Telefon hat nicht geortet, oder die Übertragung war aus.`, ton: 'schlecht' };
				case 'tracker':
					return { text: `Keine Position für${lang}: Der Tracker schwieg, ein Telefon hat übernommen.`, ton: 'schlecht' };
				default:
					return { text: `Keine Position für${lang}, die Verbindung war weg: Funkloch, App angehalten oder beendet.`, ton: 'schlecht' };
			}
		case 'verbunden':
			return { text: 'Verbunden', ton: 'gut' };
		case 'getrennt': {
			const nach = e.dauer_s != null ? ` nach${lang}` : '';
			if (e.grund === 'geschlossen') return { text: `Verbindung geschlossen${nach}`, ton: 'neutral' };
			if (e.grund === 'neustart') return { text: `Verbindung getrennt${nach}: Server neu gestartet`, ton: 'neutral' };
			return { text: `Verbindung abgerissen${nach}`, ton: 'schlecht' };
		}
		case 'start':
			return e.grund === 'foreground'
				? { text: 'Übertragung gestartet, aber nur bei offener App', ton: 'schlecht' }
				: { text: 'Übertragung gestartet', ton: 'gut' };
		case 'ende':
			return { text: 'Übertragung in der App beendet', ton: 'neutral' };
		case 'app_beendet':
			return { text: `App während der Übertragung beendet, erst${e.dauer_s != null ? ` nach etwa${lang}` : ' später'} wieder geöffnet`, ton: 'schlecht' };
		case 'vorn':
			return { text: 'App im Vordergrund', ton: 'neutral' };
		case 'hinten':
			return { text: 'App im Hintergrund oder Display aus', ton: 'neutral' };
		case 'ortung_stumm':
			return { text: `Telefon lieferte${lang} keinen Standort`, ton: 'schlecht' };
		case 'hindernis':
			return { text: HINDERNIS[e.grund ?? ''] ?? 'Ortung am Telefon gestört', ton: 'schlecht' };
		case 'hindernis_weg':
			return { text: 'Ortung am Telefon wieder möglich', ton: 'gut' };
		default:
			return null;
	}
}

const TAG_MS = 86_400_000;

/** Kurzfassung der letzten 24 Stunden. */
export function zusammenfassung(ereignisse: readonly VerbindungsEreignis[], jetzt: number): string {
	const luecken = ereignisse.filter((e) => e.art === 'luecke' && jetzt - Date.parse(e.zeit) <= TAG_MS);
	if (!luecken.length) return 'keine Lücke in 24 h';
	const laengste = Math.max(...luecken.map((e) => e.dauer_s ?? 0));
	return `${luecken.length} ${luecken.length === 1 ? 'Lücke' : 'Lücken'} in 24 h, längste ${dauerText(laengste)}`;
}
