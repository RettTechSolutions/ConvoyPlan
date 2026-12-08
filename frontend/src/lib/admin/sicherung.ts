import type { SicherungStand } from '$lib/api';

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
