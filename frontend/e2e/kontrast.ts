import type { Page } from '@playwright/test';

/** Übergänge (Knöpfe) auslaufen lassen, bevor Farben gelesen werden. */
export const uebergaengeAbwarten = (page: Page) =>
	page.evaluate(() => Promise.all(document.getAnimations().filter((a) => a instanceof CSSTransition).map((a) => a.finished.catch(() => {}))));

/**
 * Sichtbare Texte (und Platzhalter) unter 4,5:1. Farben über eine Leinwand gelesen (`color-mix`),
 * Hintergründe bis zum deckenden übereinander, `opacity` der Vorfahren eingerechnet. Gesperrte
 * Bedienelemente zählen nicht. `ohneKnoepfe`: weiße oder graue Schrift auf farbigem Grund (gefüllte
 * Knöpfe, deren Fläche die Markenfarbe ist) zählt nicht; auf Grün zählt sie, das ist nie die Markenfarbe.
 */
export function zuSchwach(page: Page, auswahl: string, ohneKnoepfe = false) {
	return page.evaluate(({ auswahl, ohneKnoepfe }) => {
		const ctx = document.createElement('canvas').getContext('2d', { willReadFrequently: true })!;
		const pixel = (grund: string[], schrift?: string, deckung = 1) => {
			ctx.clearRect(0, 0, 1, 1);
			for (const f of grund) { ctx.fillStyle = f; ctx.fillRect(0, 0, 1, 1); }
			if (schrift) { ctx.globalAlpha = deckung; ctx.fillStyle = schrift; ctx.fillRect(0, 0, 1, 1); ctx.globalAlpha = 1; }
			return [...ctx.getImageData(0, 0, 1, 1).data];
		};
		const hell = (p: number[]) => {
			const [r, g, b] = p.slice(0, 3).map((x) => (x / 255 <= 0.04045 ? x / 255 / 12.92 : ((x / 255 + 0.055) / 1.055) ** 2.4));
			return 0.2126 * r + 0.7152 * g + 0.0722 * b;
		};
		const bunt = (p: number[]) => Math.max(...p.slice(0, 3)) - Math.min(...p.slice(0, 3));
		const gruen = (p: number[]) => p[1] - Math.max(p[0], p[2]) > 40;
		const schwach: string[] = [];
		let geprueft = 0;
		for (const el of document.querySelectorAll<HTMLElement>(auswahl)) {
			const platz = el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement ? (el.value ? '' : el.placeholder) : '';
			const text = platz || [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent!.trim()).join('');
			// Reine Zeichen (Trennpunkte, Pfeile, Emoji) sind Schmuck; der Vorlese-Hinweis von SvelteKit ist unsichtbar.
			if (!/[\p{L}\p{N}]/u.test(text) || el.id === 'svelte-announcer' || el.matches('style, script, option') || !el.checkVisibility() || el.closest(':disabled')) continue;
			const farbe = getComputedStyle(el, platz ? '::placeholder' : null).color;
			const grund: string[] = [];
			let deckung = 1;
			for (let e: Element | null = el; e; e = e.parentElement) {
				const stil = getComputedStyle(e);
				deckung *= Number(stil.opacity);
				grund.unshift(stil.backgroundColor);
				if (pixel([stil.backgroundColor])[3] === 255) break;
			}
			const unten = pixel(grund);
			const oben = pixel(grund, farbe, deckung);
			if (ohneKnoepfe && bunt(pixel(['#000', farbe])) <= 40 && bunt(unten) > 70 && !gruen(unten)) continue;
			const [a, b] = [hell(unten), hell(oben)].sort((x, y) => y - x);
			const k = (a + 0.05) / (b + 0.05);
			geprueft++;
			if (k < 4.5) schwach.push(`${k.toFixed(1)} ${el.tagName.toLowerCase()}.${el.className}: ${text.slice(0, 40)}`);
		}
		return { geprueft, schwach: [...new Set(schwach)] };
	}, { auswahl, ohneKnoepfe });
}
