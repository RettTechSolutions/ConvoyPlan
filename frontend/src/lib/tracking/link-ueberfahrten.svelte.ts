/**
 * Wer an Bord ist, für Fahrer-Link, Lese-Link und die Karte der Begleit-App.
 *
 * Nur gelesen, alle 30 s und nur, wenn die Route über Fähre oder Autozug führt.
 * Scheitert eine Abfrage — an Bord der Normalfall —, rechnet der letzte Stand mit
 * der Uhr weiter (`mitSchaetzung`).
 */
import { trackApi, type UeberfahrtLinkAntwort } from '$lib/api';

const ABFRAGE_MS = 30_000;
const FRIST_MS = 10_000;

/** `fahrzeug`: das eigene — nach dem Teilen des Konvois wählt es die Gruppe, deren Überfahrten gelten. */
export function linkUeberfahrten(slug: () => string, token: () => string | undefined, fahrzeug: () => string | null = () => null) {
	let stand = $state.raw<UeberfahrtLinkAntwort>({ ueberfahrten: [], fahrzeuge: [] });
	let timer: ReturnType<typeof setInterval> | null = null;
	let lauf = 0;

	async function laden() {
		if (document.visibilityState === 'hidden') return;
		const dieser = ++lauf;
		try {
			const a = await trackApi.ueberfahrten(slug(), token(), AbortSignal.timeout(FRIST_MS), fahrzeug());
			if (dieser === lauf && Array.isArray(a?.ueberfahrten)) stand = a;
		} catch { /* der letzte Stand rechnet weiter */ }
	}

	function stoppen() {
		lauf++;
		if (timer) clearInterval(timer);
		timer = null;
		document.removeEventListener('visibilitychange', laden);
	}

	return {
		get stand() { return stand; },
		/** Nach jedem Laden des Konvois; ohne Überfahrt auf der Route fragt niemand. `neu`: ein anderer Konvoi. */
		starten(hatUeberfahrt: boolean | undefined, neu = false) {
			stoppen();
			if (neu || !hatUeberfahrt) stand = { ueberfahrten: [], fahrzeuge: [] };
			if (!hatUeberfahrt) return;
			void laden();
			timer = setInterval(laden, ABFRAGE_MS);
			document.addEventListener('visibilitychange', laden);
		},
		stoppen,
	};
}
