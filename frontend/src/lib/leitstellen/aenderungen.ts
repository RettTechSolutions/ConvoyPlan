/**
 * Änderungsvorschläge zu globalen Leitstellen lesbar machen.
 *
 * Das Backend liefert je geändertem Feld `vorher`/`nachher`, bei Rufgruppen und
 * Gebieten zusätzlich `hinzu`/`entfernt` (`services/leitstellen_anpassung.py`).
 * Hier wird daraus eine Zeile Text je Feld für die Prüfung im Adminportal.
 */
import type { LeitstelleAenderung, ZusatzKanal } from '$lib/api';

const FELD: Record<string, string> = {
    name: 'Name',
    anrufgruppe: 'Anrufgruppe',
    zusatz_kanaele: 'Zusatzkanäle',
    district_codes: 'Gebiete',
    geometry: 'Fläche',
};

const kanal = (k: unknown) => {
    const z = k as ZusatzKanal;
    return z.name ? `${z.name} (${z.kanal})` : String(z.kanal ?? '');
};

export function aenderungText(a: LeitstelleAenderung): string {
    const feld = FELD[a.feld] ?? a.feld;
    switch (a.feld) {
        case 'name':
        case 'anrufgruppe':
            return `${feld}: ${String(a.vorher ?? '–')} → ${String(a.nachher ?? '–')}`;
        case 'zusatz_kanaele':
        case 'district_codes': {
            const fmt = a.feld === 'zusatz_kanaele' ? kanal : String;
            const teile = [
                ...(a.hinzu ?? []).map((x) => `+ ${fmt(x)}`),
                ...(a.entfernt ?? []).map((x) => `− ${fmt(x)}`),
            ];
            // Nur umsortiert oder umbenannt bei gleichem Kanal: dann gibt es weder hinzu noch entfernt.
            return `${feld}: ${teile.length ? teile.join(', ') : 'geändert'}`;
        }
        case 'geometry':
            return a.nachher === 'entfernt' ? 'Fläche entfernt — keine Kanalwechsel mehr' : 'Fläche geändert';
        default:
            return `${feld} geändert`;
    }
}
