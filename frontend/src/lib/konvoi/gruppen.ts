import type { Convoy } from '$lib/api';

/**
 * Geteilte Konvois: Eine Gruppe entsteht durch Teilen (`geteilt_at`) und hängt an ihrem
 * Stamm (`parent_convoy_id`). Andere Unterkonvois sind Teilverbände und gehören nicht dazu —
 * dieselbe Regel wie im Backend (`services/gruppen.py`). Rein.
 */
type Glied = Pick<Convoy, 'id' | 'parent_convoy_id' | 'geteilt_at'>;

export const istGruppe = (k: Glied) => !!k.parent_convoy_id && !!k.geteilt_at;

/** Stamm und alle seine Gruppen, der Stamm zuerst; ohne Teilung nur der Konvoi selbst. */
export function familie<T extends Glied>(liste: readonly T[], konvoiId: string): T[] {
	const konvoi = liste.find((k) => k.id === konvoiId);
	if (!konvoi) return [];
	const stamm = istGruppe(konvoi) ? konvoi.parent_convoy_id : konvoi.id;
	return [...liste.filter((k) => k.id === stamm), ...liste.filter((k) => istGruppe(k) && k.parent_convoy_id === stamm)];
}

const RUECKGAENGIG_MS = 60 * 60_000;

/** Wie lange der Server ein Zusammenführen noch zurücknimmt (`RUECKGAENGIG_BIS`). */
export const ruecknehmbar = (k: Pick<Convoy, 'zusammengefuehrt_at'>, jetzt: number) =>
	!!k.zusammengefuehrt_at && jetzt - Date.parse(k.zusammengefuehrt_at) < RUECKGAENGIG_MS;

/** Die Konvoiliste, jeder Unterkonvoi direkt unter seinem Stamm; sonst bleibt die Reihenfolge. */
export function eingerueckt<T extends Glied>(liste: readonly T[]): { konvoi: T; tiefe: number }[] {
	const ids = new Set(liste.map((k) => k.id));
	const aus: { konvoi: T; tiefe: number }[] = [];
	const gesehen = new Set<string>();
	function dazu(konvoi: T, tiefe: number) {
		if (gesehen.has(konvoi.id)) return;
		gesehen.add(konvoi.id);
		aus.push({ konvoi, tiefe });
		for (const k of liste) if (k.parent_convoy_id === konvoi.id) dazu(k, tiefe + 1);
	}
	for (const k of liste) if (!k.parent_convoy_id || !ids.has(k.parent_convoy_id)) dazu(k, 0);
	return aus;
}
