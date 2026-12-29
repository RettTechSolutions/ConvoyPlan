/**
 * Aufrufe der Seite `/foto`. Ein eigenes `fetch` statt des Sitzungs-Clients:
 * Hier gibt es kein Konto, ein Cookie hat an der Anfrage nichts verloren, und
 * eine 401 oder 404 darf nie zur Anmeldung führen.
 *
 * Das Token steht nur im Kopf, nie in einer Adresse und nie in einer
 * Fehlermeldung.
 */

import type { Angaben } from './angaben';

/** Antwort von `GET /api/foto`. */
export interface FotoSeite {
	title: string;
	konvoi: string;
	verzoegerung_min: number;
	name_erfragen: boolean;
	annahme: boolean;
	/** Warum gerade nichts angenommen wird. */
	meldung: string | null;
	/** Ungeprüfte Fotos gehen über Telegram an die Presse. Fehlt bei einem älteren Server. */
	pruefung_telegram?: boolean;
	/** Nimmt die Instanz Videos an? Fehlt bei einem älteren Server. */
	videos?: boolean;
}

/** Antwort von `GET /api/foto/strecke`, Koordinaten als Länge, Breite. */
export interface FotoStrecke {
	/** Die echte Strecke bis jetzt, unverzögert. */
	weg: [number, number][];
	/** Wo der Konvoi zur angefragten Zeit war. */
	hier: [number, number] | null;
	/** Die übrigen Konvois der Seite, etwa Gruppen. Fehlt bei einem älteren Server. */
	andere?: { name: string; color: string | null; weg: [number, number][] }[];
}

export interface FotoBeitrag {
	geraet: string;
	/** Bleibt bei jeder Wiederholung gleich, daran erkennt der Server sie. */
	uploadId: string;
	bilder: Blob[];
	angaben: Angaben;
	text: string;
	name: string;
	/** Beim Absenden stand der Hinweis auf Telegram da. */
	pruefungTelegram: boolean;
}

export class FotoFehler extends Error {
	constructor(
		/** null: keine brauchbare Antwort, also meist kein Netz */
		readonly status: number | null,
		readonly grund?: string,
		readonly meldung?: string,
	) {
		super(`Foto-Link: ${status ?? 'keine Antwort'}`);
	}
}

/**
 * `signal` gehört der Seite: Nur sie weiß, ob ein Versuch bloß langsam ist
 * oder ob sich ein neuer lohnt.
 */
async function abrufen(token: string, pfad: string, signal: AbortSignal, init: RequestInit = {}): Promise<unknown> {
	try {
		const antwort = await fetch(pfad, {
			...init,
			headers: { ...init.headers, Authorization: `Bearer ${token}` },
			credentials: 'omit',
			cache: 'no-store',
			referrerPolicy: 'no-referrer',
			signal,
		});
		const koerper = await antwort.json().catch(() => null);
		// Mitten in der Antwort abgebrochen: Der Status allein sagt nicht, warum.
		if (signal.aborted) throw new FotoFehler(null);
		if (antwort.ok) return koerper;
		const detail = koerper?.detail;
		throw new FotoFehler(antwort.status, detail?.grund, detail?.meldung);
	} catch (e) {
		throw e instanceof FotoFehler ? e : new FotoFehler(null);
	}
}

/** Was neben den Bildern mitgeht. */
function felder(b: Omit<FotoBeitrag, 'bilder'>): Record<string, string> {
	const daten: Record<string, string> = {};
	if (b.text) daten.text = b.text;
	if (b.name) daten.name = b.name;
	// Ohne das Feld schickt der Server das Foto nie an Telegram.
	if (b.pruefungTelegram) daten.pruefung_telegram = '1';
	// Das Alter statt der Uhrzeit, und bei jedem Versuch neu: So zählt weder
	// eine falsch gestellte Uhr noch die Wartezeit im Funkloch.
	if (b.angaben.aufnahme !== null) {
		const alter = Math.round((Date.now() - b.angaben.aufnahme) / 1000);
		// Holt das Telefon seine Uhr dazwischen nach, läge ein eben gemachtes
		// Foto in der Zukunft, und der Server lehnte es ab. Ebenso eine Zeit,
		// die beim Setzen noch vergangen war.
		daten.alter_s = String(b.angaben.zeitQuelle === 'foto' ? alter : Math.max(0, alter));
	}
	if (b.angaben.gps) {
		daten.lat = String(b.angaben.gps.lat);
		daten.lon = String(b.angaben.gps.lon);
	}
	// Für die Presse: Von Hand Gesetztes soll sie sich genauer ansehen.
	if (b.angaben.zeitQuelle === 'hand') daten.zeit_hand = '1';
	if (b.angaben.ortQuelle === 'hand') daten.ort_hand = '1';
	return daten;
}

const kennungen = (b: { geraet: string; uploadId: string }) => ({ 'X-Foto-Geraet': b.geraet, 'X-Foto-Upload': b.uploadId });

export function fotoApi(token: string) {
	return {
		async seite(signal: AbortSignal): Promise<FotoSeite> {
			const seite = (await abrufen(token, '/api/foto', signal)) as FotoSeite | null;
			if (typeof seite?.annahme !== 'boolean') throw new FotoFehler(null);
			return seite;
		},

		/** Ohne `aufnahme` gilt jetzt, wie beim Abschicken. */
		async strecke(geraet: string, aufnahme: number | null, signal: AbortSignal): Promise<FotoStrecke> {
			const alter = aufnahme === null ? 0 : Math.max(0, Math.round((Date.now() - aufnahme) / 1000));
			const da = (await abrufen(token, `/api/foto/strecke?alter_s=${alter}`, signal, {
				headers: { 'X-Foto-Geraet': geraet },
			})) as FotoStrecke | null;
			if (!Array.isArray(da?.weg)) throw new FotoFehler(null);
			return da;
		},

		/** Zahl der angekommenen Bilder. */
		async senden(b: FotoBeitrag, signal: AbortSignal): Promise<number> {
			const daten = new FormData();
			for (const [name, wert] of Object.entries(felder(b))) daten.set(name, wert);
			// Der eigene Dateiname bleibt hier, er kann Namen oder Daten verraten.
			b.bilder.forEach((bild, i) => daten.append('bilder', bild, `foto-${i + 1}.jpg`));
			const antwort = (await abrufen(token, '/api/foto/beitraege', signal, {
				method: 'POST',
				// Im Kopf, damit der Server eine Wiederholung erkennt, bevor er den
				// Körper liest oder die Annahme verweigert.
				headers: kennungen(b),
				body: daten,
			})) as { bilder?: unknown } | null;
			// Nur diese Bestätigung zählt: Was sonst mit 200 antwortet (etwa eine
			// Anmeldeseite im WLAN), hat die Fotos nicht.
			if (typeof antwort?.bilder !== 'number') throw new FotoFehler(null);
			return antwort.bilder;
		},

		/**
		 * Schickt die Bytes ab `stelle` und gibt zurück, wie viele der Server jetzt
		 * hat. Ohne `stueck` fragt der Aufruf nur danach.
		 */
		async stueck(b: FotoBeitrag, groesse: number, stelle: number, stueck: Blob | null, signal: AbortSignal): Promise<number> {
			const antwort = (await abrufen(token, '/api/foto/videos/stueck', signal, {
				method: 'PUT',
				headers: {
					...kennungen(b),
					'Content-Type': 'application/octet-stream',
					'X-Foto-Stelle': String(stelle),
					'X-Foto-Groesse': String(groesse),
				},
				body: stueck,
			})) as { stand?: unknown } | null;
			if (typeof antwort?.stand !== 'number' || antwort.stand > groesse) throw new FotoFehler(null);
			return antwort.stand;
		},

		/** Fertig hochgeladen: `true`, wenn der Beitrag steht, sonst der Stand am Server. */
		async videoFertig(b: FotoBeitrag, groesse: number, signal: AbortSignal): Promise<true | number> {
			const antwort = (await abrufen(token, '/api/foto/videos/fertig', signal, {
				method: 'POST',
				headers: { ...kennungen(b), 'Content-Type': 'application/json', 'X-Foto-Groesse': String(groesse) },
				body: JSON.stringify(felder(b)),
			})) as { bilder?: unknown; stand?: unknown } | null;
			if (typeof antwort?.bilder === 'number') return true;
			if (typeof antwort?.stand !== 'number') throw new FotoFehler(null);
			return antwort.stand;
		},
	};
}

/** UUID v4. `crypto.randomUUID` fehlt ohne HTTPS und in älteren Safaris. */
export function neueUploadId(): string {
	const b = crypto.getRandomValues(new Uint8Array(16));
	b[6] = (b[6] & 0x0f) | 0x40;
	b[8] = (b[8] & 0x3f) | 0x80;
	const hex = Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('');
	return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-');
}

const GERAET = 'convoyplan-foto-geraet';
let ohneSpeicher: string | null = null;

/**
 * Zufällige Kennung dieses Geräts, damit die Presse ein störendes sperren kann,
 * ohne die übrigen zu treffen. Sagt nichts über Person oder Telefon.
 */
export function geraeteKennung(): string {
	try {
		const da = localStorage.getItem(GERAET);
		if (da && /^[A-Za-z0-9_-]{43}$/.test(da)) return da;
	} catch {
		/* Gesperrt: siehe unten. */
	}
	const bytes = crypto.getRandomValues(new Uint8Array(32));
	const neu = (ohneSpeicher ??= btoa(String.fromCharCode(...bytes)).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, ''));
	try {
		localStorage.setItem(GERAET, neu);
	} catch {
		// Privater Modus: Die Kennung gilt bis zum Neuladen, danach zählt das
		// Gerät wieder als neu. Hochladen geht trotzdem.
	}
	return neu;
}
