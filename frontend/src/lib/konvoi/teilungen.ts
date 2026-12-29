import type { Convoy, Teilung } from '$lib/api';

/** Geplante Teilungen in der Oberfläche (Backend: `services/geplante_teilung.py`). Rein. */

export const dauer = (min: number) =>
	min >= 60 ? `${Math.floor(min / 60)} h ${String(min % 60).padStart(2, '0')}` : `${min} min`;

/** Steht dieser Konvoi in einer geplanten oder schon gefahrenen Teilung? Sonst fragt niemand danach. */
export const hatTeilung = (liste: readonly Convoy[], id: string) => {
	const stamm = liste.find((k) => k.id === id)?.parent_convoy_id ?? id;
	return liste.some((k) => k.parent_convoy_id === stamm && (k.teilung_geplant || !!k.geteilt_at));
};

/** Wer am Treffpunkt auf wen wartet, etwa „Hilfskonvoi wartet 1 h 20“. */
export const wartetText = (t: Pick<Teilung, 'warten'>) =>
	t.warten.map((w) => `„${w.name}“ wartet ${dauer(w.minuten)}`).join(', ');

export const SPAETER_MS = 15 * 60_000;

/** Farben der übrigen Strecken auf der Karte; die eigene bleibt rot wie die Linie der Route. */
export const GRUPPEN_FARBEN = ['#2563eb', '#9333ea', '#0891b2', '#d97706'] as const;
