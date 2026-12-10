import { sicherungApi, type AuftragStand, type SicherungEintrag, type SicherungStand, type ZielZugang } from '$lib/api';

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

export const schlafen = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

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
	opts: { intervallMs: number; hoechstensMs: number; fertig?: () => boolean; okGenuegt?: boolean },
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
			// Ohne `fertig` gibt es keine andere Wirkung zu beobachten: das Ergebnis genügt
			// (mit `okGenuegt` auch neben `fertig`, der Aufrufer prüft die Wirkung danach selbst).
			if ((!opts.fertig || opts.okGenuegt) && a.status === 'fertig' && a.ok === true) return a;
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

/** Feld einer Vorlage aus dem Register (`GET …/offsite/arten`, ohne Prüfmuster — die Wahrheit prüft das Backend). */
export interface VorlageFeld {
	schluessel: string;
	label: string;
	typ: 'text' | 'passwort' | 'zahl' | 'schalter' | 'auswahl' | 'textfeld' | 'token' | 'pem';
	/** Ohne Wert wird das Feld nicht mitgeschickt. */
	pflicht: boolean;
	/** Gehört zum Zugang und wird nach dem Absenden geleert. */
	geheim: boolean;
	vorgabe: string;
	hilfe: string;
	optionen: string[];
}

export type VorlageWeg = 's3' | 'webdav' | 'sftp' | 'onedrive' | 'rclone_typ';
export type VorlageGruppe = 'objekt' | 'laufwerk' | 'eigen' | 'protokoll';

/** Eintrag des Registers der Ziele (`offsite_register.fuer_api`). */
export interface Vorlage {
	schluessel: string;
	name: string;
	gruppe: VorlageGruppe;
	beliebt: boolean;
	/** Ausgeführte Art: die alten Zugänge oder `rclone_typ`. */
	weg: VorlageWeg;
	felder: VorlageFeld[];
	/** Nur bei `rclone_typ`: Ordner (Bucket, Freigabe …) am Ziel. */
	basis: VorlageFeld | null;
	/** Befehl für das Token (`rclone authorize "drive"`), sonst `null`. */
	befehl: string | null;
	beschreibung: string;
	hilfe: string;
	/** `false`: ausgegraut, `grund` sagt warum. */
	angeboten: boolean;
	grund: string | null;
}

export interface ArtenAntwort {
	gruppen: { schluessel: VorlageGruppe; name: string }[];
	vorlagen: Vorlage[];
}

/** Steht ein ausgegrauter Eintrag ohne Grund da, gilt dieser. */
export const GRUND_NICHT_ANGEBOTEN = 'Kommt mit dem nächsten Update — „Skripte aktualisieren“ in der Karte.';
export const RCLONE_DOWNLOAD = 'https://rclone.org/downloads/';

const AUSWAHL_NAMEN: Record<string, string> = { nextcloud: 'Nextcloud', owncloud: 'ownCloud', other: 'Anderer' };

/** Anzeigetext einer Auswahl; Unbekanntes bleibt der Wert selbst. */
export function auswahlName(wert: string): string {
	return AUSWAHL_NAMEN[wert] ?? wert;
}

/** Anzeigename eines Ziels: der Registereintrag, ein unbekannter Schlüssel als er selbst, ohne Vorlage die Art. */
export function zielName(
	ziel: { vorlage?: string | null; art?: string | null; anbieter?: string | null },
	vorlagen: Vorlage[] | null,
): string {
	if (ziel.vorlage) return vorlagen?.find((v) => v.schluessel === ziel.vorlage)?.name ?? ziel.vorlage;
	return anbieterName(ziel.art ?? ziel.anbieter);
}

/** Startwerte des Formulars: die Vorgaben der Vorlage. */
export function startWerte(v: Vorlage): Record<string, string> {
	const werte = Object.fromEntries(v.felder.map((f) => [f.schluessel, f.vorgabe ?? '']));
	if (v.basis) werte[v.basis.schluessel] = v.basis.vorgabe ?? '';
	return werte;
}

/** Wert eines Feldes, wie er hinausgeht: Geheimes, Schlüssel und JSON unverändert, sonst ohne Leerraum am Rand. */
function feldWert(f: VorlageFeld, roh: string): string {
	return ['passwort', 'pem', 'token', 'textfeld'].includes(f.typ) ? roh : roh.trim();
}

/**
 * Zugang eines Ziels aus den Werten des Formulars: `{art, vorlage, <weg>: {…}}`, genau die
 * Felder der Vorlage, leere weggelassen (beim Ändern heißt leer „bleibt“). Die alten Wege
 * schicken ihre Felder wie bisher (Port als Zahl), `rclone_typ` alles als Text in `felder`
 * und den Ordner in `basis`. OneDrive per Gerätecode hat keine Felder — das Paket setzt der Assistent.
 */
export function zielBody(
	v: Vorlage, werte: Record<string, string>, basis?: string,
): { art: VorlageWeg; vorlage: string } & ZielZugang {
	const felder: Record<string, string | number> = {};
	for (const f of v.felder) {
		const w = feldWert(f, werte[f.schluessel] ?? '');
		if (!w.trim()) continue;
		felder[f.schluessel] = v.weg !== 'rclone_typ' && f.typ === 'zahl' ? Number(w) : w;
	}
	if (v.weg === 'rclone_typ') {
		const b = (basis ?? '').trim();
		return { art: v.weg, vorlage: v.schluessel, rclone_typ: { felder: felder as Record<string, string>, ...(b ? { basis: b } : {}) } };
	}
	if (v.weg === 'onedrive') return { art: v.weg, vorlage: v.schluessel };
	return { art: v.weg, vorlage: v.schluessel, [v.weg]: felder } as { art: VorlageWeg; vorlage: string } & ZielZugang;
}

/** Gründe der Ablehnung, die zum eingefügten Token gehören: die Meldung steht am Feld. */
export const TOKEN_GRUENDE = ['token_abgelaufen', 'onedrive', 'onedrive_laufwerk'];

/** Leert die Zugangsdaten im Formular (geheime Felder und Token); Rechner, Benutzer, Ordner bleiben. */
export function geheimeLeeren(v: Vorlage, werte: Record<string, string>): void {
	for (const f of v.felder) if (f.geheim || f.typ === 'token' || f.typ === 'passwort') werte[f.schluessel] = '';
}

/**
 * Felder, die nur gemeinsam angegeben werden (wie `offsite_register.PAARE`): eine eigene OAuth-App.
 * Mit nur einer Hälfte bestünde die Probe (das Token käme aus der gemeinsamen App von rclone), und
 * die erste Erneuerung scheiterte nach der Wartezeit.
 */
const PAARE: [string, string][] = [['client_id', 'client_secret']];

/**
 * Halb ausgefüllte Paare: jedes Feld des Paars steht darin (ungültig), die Meldung am leeren;
 * leer = alles gut.
 */
export function paarFehler(v: Vorlage, werte: Record<string, string>): Record<string, string> {
	const fehler: Record<string, string> = {};
	const namen = new Set(v.felder.map((f) => f.schluessel));
	for (const paar of PAARE) {
		if (!paar.every((n) => namen.has(n))) continue;
		const da = paar.filter((n) => (werte[n] ?? '').trim() !== '');
		if (da.length === 0 || da.length === paar.length) continue;
		for (const n of paar) {
			fehler[n] = da.includes(n) ? '' : 'Client-ID und Client-Secret nur zusammen angeben – oder beide leer lassen.';
		}
	}
	return fehler;
}

/** Befehl für das Token; mit eigener App samt Client-ID und Secret, damit Token und App zusammenpassen. */
export function tokenBefehl(v: Vorlage, werte: Record<string, string>): string | null {
	if (!v.befehl) return null;
	const id = (werte.client_id ?? '').trim();
	const secret = (werte.client_secret ?? '').trim();
	return id && secret ? `${v.befehl} ${id} ${secret}` : v.befehl;
}

/** Bestätigung des neuen Passworts: die letzten vier Zeichen müssen stimmen. */
export function letzteVierPassen(passwort: string, eingabe: string): boolean {
	const e = eingabe.trim();
	return passwort.length >= 4 && e.length === 4 && e === passwort.slice(-4);
}

/** Meldung zum Ergebnis-Code des Auftrags „Skripte aktualisieren“ (`code` im Auftragsergebnis). */
const SKRIPTE_FEHLER: Record<string, string> = {
	nicht_moeglich: 'Das Aktualisieren ist mit dieser Installation nicht möglich.',
	download: 'Die Skripte konnten nicht vom Release geladen werden. Ist GitHub vom Server aus erreichbar?',
	schreiben: 'Die Skripte konnten nicht auf den Host geschrieben werden.',
	intern: 'Beim Aktualisieren der Skripte ist ein interner Fehler aufgetreten.',
	verfallen: 'Der Updater hat den Auftrag nicht rechtzeitig aufgenommen und verworfen. Läuft er?',
};

export function skripteFehler(code: string | undefined, meldung?: string): string {
	return (code && SKRIPTE_FEHLER[code]) || meldung || 'Die Skripte konnten nicht aktualisiert werden.';
}

/** Hinweistext zum Knopf: die fehlenden Ziele mit Namen (unbekannter Schlüssel: er selbst), sonst „veraltet“. */
export function skripteText(
	skripte: { fehlende_typen: string[]; veraltet: boolean },
	vorlagen: { schluessel: string; name: string }[] | null,
): string {
	if (skripte.fehlende_typen.length) {
		const namen = skripte.fehlende_typen.map((k) => vorlagen?.find((v) => v.schluessel === k)?.name ?? k);
		return `Die Sicherungsskripte auf dem Server kennen diese Ziele noch nicht: ${namen.join(', ')}.`;
	}
	return 'Die Sicherungsskripte auf dem Server sind veraltet.';
}
