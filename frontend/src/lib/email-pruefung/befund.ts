import { ApiError } from '$lib/api/client';

/**
 * Eine Adresse, die das Backend abgewiesen hat (`services/email_plausibel.py`):
 * Beispiel- oder Wegwerfdomain, kein Mailserver, vermuteter Tippfehler. Das
 * ist am Feld korrigierbar und gehört deshalb nicht in die allgemeine
 * Fehlerleiste.
 */
export interface EmailBefund {
	message: string;
	/** Nur beim vermuteten Tippfehler — dann hilft auch „trotzdem" mit `email_bestaetigt`. */
	vorschlag: string | null;
}

/** Der Befund aus einer Fehlerantwort, sonst `null`. */
export function emailBefund(err: unknown): EmailBefund | null {
	if (!(err instanceof ApiError) || err.data?.reason !== 'email' || !err.detail) return null;
	const vorschlag = err.data.vorschlag;
	return { message: err.detail, vorschlag: typeof vorschlag === 'string' ? vorschlag : null };
}

/**
 * Eine 422 ohne Begründung ist FastAPIs Feldprüfung — im Demo- und in den
 * Anlegeformularen in der Praxis die Adresse selbst (`max@gmx` ohne Endung lässt
 * der Browser durch, das Backend nicht). Die Feldliste ist nichts, was jemand
 * lesen will; dieser Text schon.
 */
export const UNVOLLSTAENDIG =
	'Das ist keine vollständige E-Mail-Adresse — bitte prüfen (Beispiel: name@organisation.de).';

export function istFeldpruefung(err: unknown): boolean {
	return err instanceof ApiError && err.status === 422 && !err.detail;
}
