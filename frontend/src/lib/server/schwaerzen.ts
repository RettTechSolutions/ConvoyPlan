/**
 * Pfade fürs Log ohne Geheimnis darin.
 *
 * Der Presse-Link trägt sein Token in der Adresse (`/presse/<token>`, die API
 * dahinter unter `/api/presse/<token>/…`). Das Backend schwärzt es in seinem
 * Zugriffslog (`_TokenSchwaerzen` in
 * `app/api/routes/aktionsseite_presse.py`); hier passiert dasselbe für
 * die Zeilen, die `hooks.server.ts` je Anfrage schreibt. Ohne das stünde jedes
 * Öffnen des Links mit Token in `docker logs frontend`.
 */
const PRESSE = /^(\/(?:api\/)?presse\/)[^/?#]+/;

export function ohneGeheimnis(pfad: string): string {
	return pfad.replace(PRESSE, '$1…');
}
