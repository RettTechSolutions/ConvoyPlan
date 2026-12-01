// Gebiete (Landkreise, Bezirke, Kantone) nach Namen finden — für die Suche im
// Leitstellen-Gebietspicker. Ohne DOM und Karte, damit die Reihenfolge der
// Treffer prüfbar bleibt.

import type { DistrictProps } from './districts';

/** Klein, ohne Akzente, ß → ss, Bindestriche/Punkte als Leerzeichen. */
export function normalisieren(s: string): string {
	return s
		.toLowerCase()
		.replace(/ß/g, 'ss')
		.normalize('NFD')
		.replace(/[̀-ͯ]/g, '')
		.replace(/[-./,()]/g, ' ')
		.replace(/\s+/g, ' ')
		.trim();
}

/**
 * Treffer für eine Eingabe, bestes zuerst: Name beginnt mit der Eingabe, dann
 * ein Wort im Namen beginnt damit, dann irgendwo enthalten. Innerhalb einer
 * Stufe kürzere Namen zuerst („Weilheim-Schongau" vor „Landkreis Weilheim…").
 * Gesucht wird auch im Bundesland, damit „Tirol Innsbruck" findet, was man meint.
 */
export function suchen<T extends DistrictProps>(gebiete: T[], eingabe: string, max = 8): T[] {
	const q = normalisieren(eingabe);
	if (q.length < 2) return [];
	const teile = q.split(' ');
	const bewertet: { g: T; stufe: number }[] = [];
	for (const g of gebiete) {
		const name = normalisieren(g.name);
		const alles = `${name} ${normalisieren(g.region ?? '')}`;
		if (!teile.every((t) => alles.includes(t))) continue;
		const stufe = name.startsWith(q) ? 0 : name.split(' ').some((w) => w.startsWith(teile[0])) ? 1 : 2;
		bewertet.push({ g, stufe });
	}
	bewertet.sort((a, b) => a.stufe - b.stufe || a.g.name.length - b.g.name.length || a.g.name.localeCompare(b.g.name, 'de'));
	return bewertet.slice(0, max).map((b) => b.g);
}
