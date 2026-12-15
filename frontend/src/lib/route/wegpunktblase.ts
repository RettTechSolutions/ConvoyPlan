/**
 * Was die Blase an einem Wegpunkt auf der Karte zeigt.
 *
 * Vorher stand dort nur der Name und der rohe Typschlüssel („waypoint"). Jetzt
 * die Angaben, die man beim Blick auf die Karte sucht: Art auf Deutsch, Platz in
 * der Reihenfolge, geplante Ankunft/Abfahrt, Haltedauer, Halte-Vermerk,
 * Bemerkung, Koordinaten.
 *
 * Reine Funktion: `MapView` setzt die Zeilen per `textContent` — Namen und
 * Bemerkungen kommen vom Anwender, und Share- und Fahrer-Link sind öffentlich.
 */
import type { HaltVermerk, Waypoint } from '$lib/api';
import { haltegrundText } from './haltegrund';
import { vermerkText } from './halte';

export interface WegpunktZeile {
	text: string;
	/** Gedämpft gesetzt (Koordinaten, Hinweise). */
	leise?: boolean;
	/** Hervorgehoben: ein Halt der Empfehlung geht hier auf („zugleich Technischer Halt"). */
	hinweis?: boolean;
}

/** Dieselben Wörter wie die Auswahl im Wegpunkt-Formular der Planung. */
export const WEGPUNKT_ART: Record<string, string> = {
	waypoint: 'Wegpunkt',
	stop: 'Halt',
	checkpoint: 'Kontrollpunkt',
	technical_stop: 'Technischer Halt',
};

export const wegpunktArt = (typ: string): string => WEGPUNKT_ART[typ] ?? typ;

function zeit(iso: string | null): string | null {
	if (!iso) return null;
	const d = new Date(iso);
	if (Number.isNaN(d.getTime())) return null;
	const datum = d.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit' });
	const uhr = d.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
	return `${datum} ${uhr}`;
}

function dauer(min: number): string {
	if (min < 60) return `${min} min`;
	const h = Math.floor(min / 60);
	const m = min % 60;
	return m ? `${h} h ${m} min` : `${h} h`;
}

/**
 * Zeilen der Blase, ohne den Namen (der steht als Überschrift).
 * `nr`/`von`: Platz in der Reihenfolge der Wegpunkte (1-basiert), ohne Angabe entfällt er.
 * `vermerk`: Halte, die in diesem Wegpunkt aufgehen (`halte.ts`) — derselbe Text wie in der Liste;
 * ohne Angabe die vom Wegpunkt selbst (Fahrer-Link, `TrackWaypoint.zusammengelegt`).
 */
export function wegpunktZeilen(
	w: Waypoint, nr?: number, von?: number, vermerk?: HaltVermerk[],
): WegpunktZeile[] {
	const zeilen: WegpunktZeile[] = [];

	let art = wegpunktArt(w.type);
	if (w.halt_purpose) art += ` – ${haltegrundText(w.halt_purpose)}`;
	if (nr != null && von != null) art += ` · ${nr} von ${von}`;
	zeilen.push({ text: art });

	const an = zeit(w.planned_arrival);
	const ab = zeit(w.planned_departure);
	if (an && ab && an !== ab) zeilen.push({ text: `Ankunft ${an} · Abfahrt ${ab}` });
	else if (an) zeilen.push({ text: `Ankunft ${an}` });
	else if (ab) zeilen.push({ text: `Abfahrt ${ab}` });

	if (w.hold_duration_min > 0) zeilen.push({ text: `Haltedauer ${dauer(w.hold_duration_min)}` });

	const zugleich = vermerkText(vermerk ?? w.zusammengelegt ?? [], w.hold_duration_min ?? 0);
	if (zugleich) zeilen.push({ text: zugleich, hinweis: true });

	const notiz = w.notes?.trim();
	if (notiz) zeilen.push({ text: notiz });

	if (w.zufahrt_ausnahme) zeilen.push({ text: 'Zufahrt mit Ausnahmegenehmigung' });
	if (w.pending_placement) {
		zeilen.push({ text: 'Vorschlag – wird bei der nächsten Routenberechnung eingeordnet', leise: true });
	}

	if (w.lat != null && w.lon != null) {
		zeilen.push({ text: `${w.lat.toFixed(5)}, ${w.lon.toFixed(5)}`, leise: true });
	}
	return zeilen;
}
