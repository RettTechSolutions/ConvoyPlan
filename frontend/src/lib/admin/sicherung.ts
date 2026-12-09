import { sicherungApi, type AuftragStand, type SicherungEintrag, type SicherungStand } from '$lib/api';

/** Nur was jetzt ansteht: gescheitert oder veraltet. Nicht eingebunden ist kein Fehler. */
export function sicherungOffen(stand: SicherungStand | null): boolean {
	return stand?.zustand === 'fehler' || stand?.zustand === 'warnung' || offsiteOffen(stand);
}

/** „Nicht eingerichtet“ ist ein Hinweis in der Karte, nie am Reiter. */
export function offsiteOffen(stand: SicherungStand | null): boolean {
	return stand?.offsite?.zustand === 'fehler' || stand?.offsite?.zustand === 'warnung';
}

export function sicherungHinweis(stand: SicherungStand | null): { zeichen: string; text: string; klasse: string } | null {
	if (stand?.zustand === 'fehler') return { zeichen: '!', text: 'Backup gescheitert', klasse: 'warn' };
	if (stand?.zustand === 'warnung') return { zeichen: '!', text: 'Backup veraltet', klasse: 'warn' };
	if (stand?.offsite?.zustand === 'fehler') return { zeichen: '!', text: 'Kopie außer Haus gescheitert', klasse: 'warn' };
	if (stand?.offsite?.zustand === 'warnung') return { zeichen: '!', text: 'Kopie außer Haus veraltet', klasse: 'warn' };
	return null;
}

export const SCHUTZ_TEXT = {
	anbieter: 'Löschen nur durch den Anbieter nach Ablauf der Sperrfrist — schützt auch, wenn der Server übernommen wird.',
	server: 'Der Server räumt selbst auf. Schützt gegen Ausfall und Hoster, nicht gegen einen übernommenen Server.',
} as const;

export function sicherungKopfStatus(stand: SicherungStand | null): { text: string; klasse: string } | null {
	if (!stand) return null;
	if (stand.laeuft) return { text: 'läuft', klasse: 'badge-update' };
	if (stand.zustand === 'fehler') return { text: 'Backup gescheitert', klasse: 'badge-warn' };
	if (stand.zustand === 'warnung') return { text: 'Backup veraltet', klasse: 'badge-warn' };
	return null;
}

export function groesse(bytes: number | null | undefined): string {
	if (bytes == null) return '—';
	const einheiten = ['B', 'KB', 'MB', 'GB', 'TB'];
	let w = bytes, i = 0;
	while (w >= 1024 && i < einheiten.length - 1) { w /= 1024; i++; }
	return `${w.toLocaleString('de-DE', { maximumFractionDigits: i === 0 ? 0 : 1 })} ${einheiten[i]}`;
}

const ANBIETER_NAMEN: Record<string, string> = {
	s3: 'S3', onedrive: 'OneDrive', drive: 'Google Drive', b2: 'Backblaze B2', sftp: 'SFTP',
	webdav: 'WebDAV', dropbox: 'Dropbox', azureblob: 'Azure Blob', swift: 'Swift', ftp: 'FTP',
};

/** Anzeigename des Anbietertyps; Unbekanntes bleibt, wie es gemeldet wurde. */
export function anbieterName(typ: string | null | undefined): string {
	if (!typ) return '—';
	return ANBIETER_NAMEN[typ.toLowerCase()] ?? typ;
}

const AUSLOESER_NAMEN: Record<string, string> = {
	timer: 'Host-Timer', zeitplan: 'Zeitplan', portal: 'Portal',
};

/** Wer eine Sicherung oder Übertragung angestoßen hat; Unbekanntes bleibt, wie es gemeldet wurde. */
export function ausloeserName(wert: string | null | undefined): string | null {
	if (!wert) return null;
	return AUSLOESER_NAMEN[wert.toLowerCase()] ?? wert;
}

/**
 * Text eines Fehlers der Sicherungs-API. `detail` ist dort teils ein String, teils
 * ein Objekt `{grund, meldung, fehler?}`; der Client legt beides in `message`. Mit `fehler`
 * (422 der Ziel-Routen) werden die Feldmeldungen angehängt.
 */
export function fehlerText(e: unknown, vorgabe: string): string {
	if (!(e instanceof Error)) return vorgabe;
	const liste = fehlerFelder(e);
	const basis = e.message || vorgabe;
	return liste.length ? `${basis} ${liste.map((f) => (f.feld ? `${f.feld}: ${f.meldung}` : f.meldung)).join(' · ')}` : basis;
}

/** `grund` aus einem Objekt-`detail` (z. B. `bestaetigung_noetig`, `kein_mailversand`); sonst `null`. */
export function fehlerGrund(e: unknown): string | null {
	const data = (e as { data?: Record<string, unknown> | null } | null)?.data;
	return typeof data?.grund === 'string' ? data.grund : null;
}

/** Die Feldfehler einer 422 der Ziel-Routen (`fehler: [{feld, meldung}]`). */
export function fehlerFelder(e: unknown): { feld: string; meldung: string }[] {
	const data = (e as { data?: Record<string, unknown> | null } | null)?.data;
	const roh = data?.fehler;
	if (!Array.isArray(roh)) return [];
	return roh
		.filter((f): f is { feld?: unknown; meldung: string } => !!f && typeof (f as { meldung?: unknown }).meldung === 'string')
		.map((f) => ({ feld: typeof f.feld === 'string' ? f.feld : '', meldung: f.meldung }));
}

const schlafen = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/**
 * Wartet auf das Ergebnis eines Auftrags, indem sie alle `intervallMs` fragt, höchstens
 * `hoechstensMs` lang. Endet mit
 * - dem Stand, sobald der Auftrag `ok: false` meldet oder verfallen ist;
 * - einem `fertig`-Stand, sobald `fertig()` wahr ist (die Wirkung ist sichtbar, etwa weil
 *   die Karte nicht mehr „nicht eingebunden“ zeigt) — ein bloßes `ok: true` genügt nicht,
 *   solange der Updater noch neu startet und der Status nachzieht;
 * - ohne `fertig`-Callback auch dem Stand, sobald der Auftrag `ok: true` meldet;
 * - `'zeitueberschreitung'`.
 * `fertig` wird je Runde vor dem Fragen aufgerufen; ein kurzer Netzfehler (der Updater
 * startet neu) beendet das Warten nicht.
 */
export async function auftragAbwarten(
	id: string,
	opts: { intervallMs: number; hoechstensMs: number; fertig?: () => boolean },
): Promise<AuftragStand | 'zeitueberschreitung'> {
	let vergangen = 0;
	let letzter: AuftragStand | null = null;
	while (vergangen < opts.hoechstensMs) {
		await schlafen(opts.intervallMs);
		vergangen += opts.intervallMs;
		if (opts.fertig?.()) return letzter ?? { status: 'fertig', ok: true };
		try {
			const a = await sicherungApi.auftrag(id);
			letzter = a;
			if (a.status === 'verfallen' || (a.status === 'fertig' && a.ok === false)) return a;
			// Ohne `fertig` gibt es keine andere Wirkung zu beobachten: das Ergebnis genügt.
			if (!opts.fertig && a.status === 'fertig' && a.ok === true) return a;
		} catch {
			/* Backend oder Updater startet gerade neu: nächste Runde */
		}
	}
	return 'zeitueberschreitung';
}

const TAG_MS = 24 * 60 * 60 * 1000;

/**
 * Wie viele vollständige Sicherungen der nächste Lauf wegräumt. Dieselbe Regel wie
 * `find -mtime +N` in scripts/backup.sh: der Ordner ändert sich zuletzt mit `status.json`
 * (also bei `ende`, ersatzweise `beginn`), und `-mtime +N` zählt volle Tage — erst ab
 * N+1 Tagen, genau N Tage alt bleibt stehen. Ein Näherungswert (Ortszeit, Lauf, der
 * zwischendurch dazukommt), deshalb sagt die Oberfläche „etwa“.
 */
export function wegfallendeSicherungen(sicherungen: SicherungEintrag[], tage: number, jetzt: Date): number {
	if (!Number.isFinite(tage) || tage <= 0) return 0;
	return sicherungen.filter((e) => {
		if (!e.vollstaendig) return false;
		const zeit = Date.parse(e.ende ?? e.beginn ?? '');
		if (Number.isNaN(zeit)) return false;
		return Math.floor((jetzt.getTime() - zeit) / TAG_MS) > tage;
	}).length;
}

/** Eingabefeld eines Zugangs im Assistenten „Ziel hinzufügen“ (die Wahrheit prüft das Backend). */
export interface ZielFeld {
	schluessel: string;
	label: string;
	typ: 'text' | 'passwort' | 'zahl' | 'auswahl' | 'pem';
	/** Ohne Wert wird das Feld nicht mitgeschickt. */
	optional?: boolean;
	/** Gehört zum Zugang und wird nach dem Absenden geleert. */
	geheim?: boolean;
	vorgabe?: string;
	hilfe?: string;
	optionen?: { wert: string; label: string }[];
}

export type AssistentArt = 's3' | 'webdav' | 'sftp' | 'onedrive';

export const ZIEL_ARTEN: Record<AssistentArt, { label: string; hilfe: string; felder: ZielFeld[] }> = {
	s3: {
		label: 'S3',
		hilfe: 'Amazon S3 oder ein kompatibler Anbieter (Hetzner, IONOS, MinIO …). Nur hier kann der Anbieter das Löschen übernehmen.',
		felder: [
			{ schluessel: 'endpoint', label: 'Endpunkt (leer = Amazon)', typ: 'text', optional: true },
			{ schluessel: 'bucket', label: 'Bucket', typ: 'text' },
			{ schluessel: 'region', label: 'Region', typ: 'text', optional: true },
			{ schluessel: 'access_key', label: 'Access Key', typ: 'text', geheim: true },
			{ schluessel: 'secret_key', label: 'Secret Key', typ: 'passwort', geheim: true },
		],
	},
	webdav: {
		label: 'WebDAV',
		hilfe: 'Nextcloud, ownCloud oder anderer WebDAV-Server, nur über https.',
		felder: [
			{ schluessel: 'url', label: 'Adresse (https://…)', typ: 'text' },
			{
				schluessel: 'vendor', label: 'Anbieter', typ: 'auswahl', vorgabe: 'nextcloud',
				optionen: [
					{ wert: 'nextcloud', label: 'Nextcloud' },
					{ wert: 'owncloud', label: 'ownCloud' },
					{ wert: 'other', label: 'Anderer' },
				],
			},
			{ schluessel: 'benutzer', label: 'Benutzer', typ: 'text' },
			{ schluessel: 'passwort', label: 'Passwort', typ: 'passwort', geheim: true },
		],
	},
	sftp: {
		label: 'SFTP',
		hilfe: 'Ein Server mit SSH-Zugang. Entweder Passwort oder unverschlüsselter privater Schlüssel (PEM).',
		felder: [
			{ schluessel: 'host', label: 'Host', typ: 'text' },
			{ schluessel: 'port', label: 'Port', typ: 'zahl', vorgabe: '22' },
			{ schluessel: 'benutzer', label: 'Benutzer', typ: 'text' },
			{ schluessel: 'passwort', label: 'Passwort', typ: 'passwort', optional: true, geheim: true },
			{ schluessel: 'schluessel', label: 'Privater Schlüssel (PEM)', typ: 'pem', optional: true, geheim: true },
			{ schluessel: 'pfad', label: 'Verzeichnis am Ziel', typ: 'text', vorgabe: 'convoyplan' },
		],
	},
	onedrive: {
		label: 'OneDrive',
		hilfe: 'Microsoft OneDrive, angemeldet per Gerätecode. Das Löschen übernimmt der Server.',
		felder: [],
	},
};

/** Bestätigung des neuen Passworts: die letzten vier Zeichen müssen stimmen. */
export function letzteVierPassen(passwort: string, eingabe: string): boolean {
	const e = eingabe.trim();
	return passwort.length >= 4 && e.length === 4 && e === passwort.slice(-4);
}
