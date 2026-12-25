/**
 * Wann ein gescheitertes Hochladen wiederholt wird. Unterwegs ist schlechtes
 * Netz der Normalfall, eine Ablehnung dagegen ändert sich durch Warten nicht.
 */

const WARTEZEITEN = [5, 15, 30, 60];

/** Sekunden vor dem nächsten Versuch, `versuch` zählt ab 1. */
export function wartezeit(versuch: number): number {
	return WARTEZEITEN[Math.min(Math.max(versuch, 1), WARTEZEITEN.length) - 1];
}

/** `status` null heißt Netzfehler; `grund` steht in der Antwort des Servers. */
export function istEndgueltig(status: number | null, grund?: string): boolean {
	if (status === null) return false;
	// 408: Ein Proxy hat beim langsamen Hochladen im Mobilfunk aufgegeben.
	if (status === 408) return false;
	// Die Tagesgrenze kommt als 429, gilt aber bis morgen.
	if (status === 429) return grund === 'tagesgrenze';
	return status >= 400 && status < 500;
}
