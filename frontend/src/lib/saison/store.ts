import { writable } from 'svelte/store';
import { aktuelleSaison, vorschauSaison, type Saison } from './kalender';

/**
 * Saison-Designs: im Fenster einer Saison von selbst an, abschaltbar.
 *
 * Der Store sagt, *ob* gerade eine Saison ist und ob sie an ist; *wo* sie sich
 * zeigt, entscheidet `erlaubt()` — nicht jede Seite verträgt Fledermäuse.
 *
 * Gemerkt je Saison und Jahr (`convoyplan-saison:<schluessel>`): `aus` schaltet
 * ab, `an` ein, nichts heißt „automatisch". Wer „Nie automatisch" wählt
 * (`convoyplan-saison:automatisch` = `aus`), bekommt das alte Verhalten: an nur
 * auf Klick. Beim ersten automatischen Einschalten einer Saison sagt eine
 * Blase, wo es wieder ausgeht (`hinweisOffen`, gemerkt unter
 * `convoyplan-saison-hinweis:<schluessel>`).
 */

interface Zustand {
	saison: Saison | null;
	aktiv: boolean;
	/** Zeitpunkt des letzten Einschaltens, damit der Rahmen genau dann grüßt. */
	eingeschaltet: number;
	/** Von selbst an und die Blase dazu noch nicht gesehen. */
	hinweisOffen: boolean;
}

const SPEICHER = 'convoyplan-saison:';
const VORSCHAU = 'convoyplan-saison-vorschau';
const AUTOMATISCH = SPEICHER + 'automatisch';
const HINWEIS = 'convoyplan-saison-hinweis:';

/**
 * Nur Planung, Org-Admin und Admin. Fahrer-Link, Tracking-Ansicht,
 * Share-Link und Statusseite bleiben neutral: dort schaut jemand während der
 * Fahrt oder in einer Störung drauf, und eine Fledermaus über dem Alarm ist
 * nicht witzig.
 */
export function erlaubt(pfad: string): boolean {
	return /^\/o\/[^/]+\/(plan|admin)(\/|$)/.test(pfad) || /^\/admin(\/|$)/.test(pfad);
}

/**
 * Die eine Ausnahme von `erlaubt()`: die Kartenansicht (`/track/<slug>/karte`)
 * als Bildschirm für Zuschauer. Nur, wenn **die Adresse selbst** es verlangt —
 * `?saison=<id>` für ein bestimmtes Design, `?saison=auto` für das der
 * laufenden Saison —, nie von selbst, nie aus `localStorage` oder
 * `sessionStorage`. Und nie mit `?fahrzeug=`: so öffnet die Begleit-App die
 * Karte im Fahrzeug.
 */
export function zuschauerSaison(url: { pathname: string; searchParams: { get(n: string): string | null; has(n: string): boolean } }, jetzt: Date): Saison | null {
	if (!/^\/track\/[^/]+\/karte\/?$/.test(url.pathname)) return null;
	if (url.searchParams.has('fahrzeug')) return null;
	const angefragt = url.searchParams.get('saison');
	if (!angefragt) return null;
	if (angefragt === 'auto') return aktuelleSaison(jetzt);
	return vorschauSaison(angefragt, jetzt);
}

type Wahl = 'an' | 'aus' | null;

function wahl(schluessel: string): Wahl {
	try {
		const wert = localStorage.getItem(SPEICHER + schluessel);
		return wert === 'an' || wert === 'aus' ? wert : null;
	} catch {
		return null;
	}
}

function automatisch(): boolean {
	try {
		return localStorage.getItem(AUTOMATISCH) !== 'aus';
	} catch {
		return false;
	}
}

function hinweisGesehen(schluessel: string): boolean {
	try {
		return localStorage.getItem(HINWEIS + schluessel) === '1';
	} catch {
		// Ohne Speicher käme die Blase auf jeder Seite wieder.
		return true;
	}
}

function merken(schluessel: string, wert: string | null) {
	try {
		if (wert === null) localStorage.removeItem(schluessel);
		else localStorage.setItem(schluessel, wert);
	} catch {
		// Ohne Speicher gilt die Wahl bis zum Neuladen.
	}
}

/** `?saison=<id>` bleibt für den Tab bestehen, auch wenn die Adresse wechselt. */
function vorschau(jetzt: Date): Saison | null {
	try {
		const angefragt = new URLSearchParams(location.search).get('saison');
		if (angefragt !== null) {
			if (vorschauSaison(angefragt, jetzt)) sessionStorage.setItem(VORSCHAU, angefragt);
			else sessionStorage.removeItem(VORSCHAU);
		}
		const id = sessionStorage.getItem(VORSCHAU);
		return id ? vorschauSaison(id, jetzt) : null;
	} catch {
		return null;
	}
}

function createSaisonStore() {
	let zustand: Zustand = { saison: null, aktiv: false, eingeschaltet: 0, hinweisOffen: false };

	const { subscribe, set } = writable<Zustand>(zustand, () => {
		if (typeof window === 'undefined') return;
		aktualisieren();
		// Die Saison kann während einer offenen Sitzung beginnen oder enden —
		// und Silvester um 23 Uhr wechselt Schnee zu Feuerwerk.
		const takt = setInterval(aktualisieren, 60_000);
		return () => clearInterval(takt);
	});

	function setzen(neu: Zustand) {
		zustand = neu;
		set(neu);
	}

	function aktualisieren() {
		const jetzt = new Date();
		const saison = vorschau(jetzt) ?? aktuelleSaison(jetzt);
		const gewaehlt = saison ? wahl(saison.schluessel) : null;
		const vonSelbst = saison !== null && gewaehlt === null && automatisch();
		const aktiv = gewaehlt === 'an' || vonSelbst;
		const hinweisOffen = vonSelbst && !hinweisGesehen(saison.schluessel);
		const alt = zustand.saison;
		if (
			alt?.schluessel === saison?.schluessel &&
			alt?.partikel === saison?.partikel &&
			zustand.aktiv === aktiv &&
			zustand.hinweisOffen === hinweisOffen
		)
			return;
		setzen({ ...zustand, saison, aktiv, hinweisOffen });
	}

	function hinweisErledigt() {
		const { saison } = zustand;
		if (saison) merken(HINWEIS + saison.schluessel, '1');
	}

	function umschalten() {
		const { saison, aktiv } = zustand;
		if (!saison) return;
		// Ausdrücklich gewählt, auch das Einschalten: sonst ginge es nach
		// „Nie automatisch" beim nächsten Laden wieder aus.
		merken(SPEICHER + saison.schluessel, aktiv ? 'aus' : 'an');
		hinweisErledigt();
		setzen({ saison, aktiv: !aktiv, eingeschaltet: aktiv ? zustand.eingeschaltet : Date.now(), hinweisOffen: false });
	}

	/** Die Blase ist gelesen; das Design bleibt, wie es ist. */
	function hinweisSchliessen() {
		hinweisErledigt();
		setzen({ ...zustand, hinweisOffen: false });
	}

	/**
	 * Keine Saison mehr von selbst — auch die laufende geht aus, wenn sie
	 * nur automatisch an war. Ausdrücklich eingeschaltete bleiben.
	 */
	function nieAutomatisch() {
		merken(AUTOMATISCH, 'aus');
		hinweisErledigt();
		const { saison } = zustand;
		const aktiv = saison ? wahl(saison.schluessel) === 'an' : false;
		setzen({ ...zustand, aktiv, hinweisOffen: false });
	}

	return { subscribe, umschalten, hinweisSchliessen, nieAutomatisch };
}

export const saisonStore = createSaisonStore();
