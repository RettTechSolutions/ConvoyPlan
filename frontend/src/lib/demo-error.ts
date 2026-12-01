import { ApiError } from '$lib/api/client';
import { emailBefund, istFeldpruefung, UNVOLLSTAENDIG } from '$lib/email-pruefung/befund';

/**
 * Angezeigt, wenn das Backend geantwortet hat, aber ohne verwertbare
 * Begründung. Früher stand hier für *jeden* Fehler „bitte später nochmal
 * versuchen" — auch bei einer Adresse ohne Endung, bei der „später" nichts
 * ändert.
 */
const GENERIC = 'Die Demo konnte nicht gestartet werden.';
const SERVERFEHLER =
	'Beim Anlegen der Demo-Umgebung ist auf dem Server ein Fehler aufgetreten. ' +
	'Bitte in ein paar Minuten erneut versuchen.';
const KEINE_VERBINDUNG =
	'Der Server ist gerade nicht erreichbar. Bitte die Internetverbindung prüfen und erneut versuchen.';

export interface DemoFailure {
	/** Begründung im Klartext — direkt anzeigbar. */
	message: string;
	/** Zeitpunkt, ab dem wieder eine Demo möglich ist (nur bei der IP-Karenzzeit). */
	retryAt: Date | null;
	/**
	 * Die Adresse wurde abgewiesen (unvollständig, Platzhalter, Wegwerfadresse,
	 * kein Mailserver, vermuteter Tippfehler). Das ist korrigierbar — die Seite
	 * bleibt deshalb im Formular, statt auf die Absage zu wechseln.
	 */
	email: boolean;
	/** Vollständige Adresse mit korrigierter Domain, nur beim Tippfehler. */
	vorschlag: string | null;
	/**
	 * Ob „Erneut versuchen" etwas bringen kann. Nicht bei der Karenzzeit (der
	 * Zeitpunkt steht daneben) und nicht bei abgeschalteter Demo (503 mit Text).
	 */
	retry: boolean;
}

/**
 * Warum der Demo-Start fehlgeschlagen ist — in der Sprache des Besuchers.
 *
 * Eine Begründung des Backends wird unverändert gezeigt (Demo abgeschaltet,
 * IP-Karenzzeit, zu viele Versuche, abgewiesene Adresse). Ohne Begründung
 * wird wenigstens unterschieden, *wo* es klemmt: an der Eingabe (422 aus der
 * Feldprüfung), am Server (5xx) oder an der Verbindung (gar keine Antwort).
 */
export function demoFailureReason(err: unknown): string {
	if (!(err instanceof ApiError)) return KEINE_VERBINDUNG;
	if (err.detail) return err.detail;
	if (istFeldpruefung(err)) return UNVOLLSTAENDIG;
	if (err.status >= 500) return SERVERFEHLER;
	return `${GENERIC} (HTTP ${err.status})`;
}

/**
 * Dasselbe, zusätzlich mit dem Zeitpunkt der Wiederfreigabe: Das Backend
 * schickt bei der IP-Karenzzeit ein ISO-Datum mit, damit der Browser es in der
 * Zeitzone des Besuchers anzeigen kann — „in 24 Stunden" lässt offen, wann
 * genau das ist.
 */
export function demoFailure(err: unknown): DemoFailure {
	const raw = err instanceof ApiError ? err.data?.retry_at : null;
	const parsed = typeof raw === 'string' ? new Date(raw) : null;
	const retryAt = parsed && !Number.isNaN(parsed.getTime()) ? parsed : null;
	const befund = emailBefund(err);
	const abgeschaltet = err instanceof ApiError && err.status === 503 && !!err.detail;
	return {
		message: demoFailureReason(err),
		retryAt,
		email: befund !== null || istFeldpruefung(err),
		vorschlag: befund?.vorschlag ?? null,
		retry: retryAt === null && !abgeschaltet,
	};
}

/** „Donnerstag, 14.08.2026 um 09:35 Uhr" — in der Zeitzone des Besuchers. */
export function formatRetryAt(moment: Date): string {
	const day = moment.toLocaleDateString('de-DE', {
		weekday: 'long',
		day: '2-digit',
		month: '2-digit',
		year: 'numeric',
	});
	const time = moment.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
	return `${day} um ${time} Uhr`;
}
