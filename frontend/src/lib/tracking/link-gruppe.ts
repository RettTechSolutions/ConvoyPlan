import type { TrackGate, TrackGruppe, TrackPayload } from '$lib/api';

type Stand = { name: string; gruppe?: TrackGruppe | null };

/**
 * Zeigt der neue Stand eines Links einen anderen Konvoi als der alte? Beim ersten Teilen
 * kommt die Gruppe neu dazu, auch für den Stamm; der Name entscheidet das nicht verlässlich.
 * Deshalb die Kennung des Konvois, zu dem der Link gehört: ein Abruf ohne Fahrzeug, nur in
 * diesem Fall und nur einmal, denn er zählt als Zugriff.
 */
export class LinkGruppe {
	private stamm: string | null = null;

	/** Ein Stand, der ohne Fahrzeug geholt wurde: Er zeigt immer den Konvoi des Links. */
	merken(stand: Stand) {
		this.stamm = stand.gruppe?.id ?? this.stamm;
	}

	async gewechselt(alt: Stand, neu: Stand, stammHolen: () => Promise<TrackPayload | TrackGate>): Promise<boolean> {
		if (alt.gruppe && neu.gruppe) return alt.gruppe.id !== neu.gruppe.id;
		const gruppe = alt.gruppe ?? neu.gruppe;
		if (!gruppe) return false;
		if (!this.stamm) {
			try {
				const stand = await stammHolen();
				if ('gruppe' in stand) this.stamm = stand.gruppe?.id ?? null;
			} catch { /* dann der Name */ }
		}
		// Die andere Seite ist ungeteilt, also der Konvoi des Links.
		return this.stamm ? gruppe.id !== this.stamm : alt.name !== neu.name;
	}
}
