/**
 * Nach dem Anstoßen eines Auftrags (202) greift der Updater ihn erst in seiner nächsten
 * Runde auf (bis 10 s). Bis der Lauf sichtbar wird, fragt die Karte alle `NACHFRAGEN_MS`
 * nach — höchstens `WARTEN_MS` lang. Gemeinsam für „Jetzt sichern“ und „Jetzt hochladen“.
 */
export const WARTEN_MS = 60_000;
export const NACHFRAGEN_MS = 3_000;

export function nachfrager(neuLaden: () => Promise<void> | void, beiEnde: () => void) {
	let timer: ReturnType<typeof setInterval> | null = null;
	let ende: ReturnType<typeof setTimeout> | null = null;
	function stop() {
		if (timer) { clearInterval(timer); timer = null; }
		if (ende) { clearTimeout(ende); ende = null; }
	}
	return {
		start() {
			stop();
			timer = setInterval(() => { neuLaden(); }, NACHFRAGEN_MS);
			ende = setTimeout(() => { stop(); beiEnde(); }, WARTEN_MS);
		},
		stop,
	};
}
