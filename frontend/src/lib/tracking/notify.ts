// Shared in-app attention signal (vibration + short tone sequence) for the
// tracking views — used for TH/Ausfall alerts and route-point announcements.

import { writable } from 'svelte/store';
import {
	einstellungLesen, einstellungSchreiben, type AlarmEinstellung, type SignalModus,
} from './alarme';

let audioCtx: AudioContext | null = null;

function beep(urgent: boolean) {
	const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
	if (!Ctx) return;
	audioCtx ??= new Ctx();
	const ctx = audioCtx;
	// iOS hält einen Kontext an, der außerhalb einer Geste entstand oder im
	// Hintergrund war — ohne `resume()` bliebe jeder weitere Alarm stumm.
	if (ctx.state !== 'running') void ctx.resume().catch(() => { /* braucht eine Geste */ });
	const tones = urgent ? [880, 660, 880] : [660, 880];
	tones.forEach((freq, i) => {
		const osc = ctx.createOscillator();
		const gain = ctx.createGain();
		osc.type = 'sine';
		osc.frequency.value = freq;
		gain.gain.value = 0.001;
		osc.connect(gain).connect(ctx.destination);
		const t = ctx.currentTime + i * 0.22;
		gain.gain.setValueAtTime(0.0001, t);
		gain.gain.exponentialRampToValueAtTime(0.25, t + 0.02);
		gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.2);
		osc.start(t);
		osc.stop(t + 0.22);
	});
}

export function notifySignal(urgent = false) {
	try { navigator.vibrate?.(urgent ? [200, 100, 200, 100, 200] : [200, 100, 200]); } catch { /* unsupported */ }
	try { beep(urgent); } catch { /* audio blocked */ }
}

// --- Alarme (Technischer Halt, Ausfall) ------------------------------------
//
// Browser spielen Ton erst nach einer Nutzergeste ab. „Alarme einschalten"
// (`AlarmEinstellungen.svelte`) ist diese Geste: der AudioContext entsteht
// dabei, und die Erlaubnis für Systembenachrichtigungen wird erfragt. Ein
// Neuladen hebt die Entsperrung auf — `alarmeAn` lebt deshalb nur im Speicher,
// und nach dem Neuladen steht der Knopf wieder da. Behauptete „Alarme an",
// wäre iOS stumm.


const EINSTELLUNG_KEY = 'convoyplan-alarmsignal';

/**
 * Gemerkte Einstellung — nie beim Server-Render (`/track/<slug>` rendert dort,
 * und Node kennt je nach Fassung ein `localStorage`, das wirft).
 */
function einstellungLaden(): string | null {
	if (typeof window === 'undefined') return null;
	try { return localStorage.getItem(EINSTELLUNG_KEY); } catch { return null; }
}

/** Wie laut ein Alarm auf diesem Gerät ist, je Art. Gemerkt im Browser. */
export const alarmEinstellung = writable<AlarmEinstellung>(einstellungLesen(einstellungLaden()));
alarmEinstellung.subscribe((e) => {
	if (typeof window === 'undefined') return;
	try { localStorage.setItem(EINSTELLUNG_KEY, einstellungSchreiben(e)); } catch { /* voll oder gesperrt */ }
});

/** Ob „Alarme einschalten" seit dem Laden der Seite gedrückt wurde. */
export const alarmeAn = writable<boolean>(false);

/** Ob dieser Browser Systembenachrichtigungen kann und darf. */
export function benachrichtigungZustand(): NotificationPermission | 'nicht_verfuegbar' {
	if (typeof window === 'undefined' || !('Notification' in window)) return 'nicht_verfuegbar';
	return Notification.permission;
}

/** Die Geste: Ton entsperren, Benachrichtigungen erfragen. Wirft nie. */
export async function alarmeEntsperren(): Promise<void> {
	try {
		const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
		if (Ctx) {
			audioCtx ??= new Ctx();
			if (audioCtx.state === 'suspended') await audioCtx.resume();
		}
	} catch { /* kein Ton möglich */ }
	alarmeAn.set(true);
	try {
		if (benachrichtigungZustand() === 'default') await Notification.requestPermission();
	} catch { /* ältere Browser ohne Promise-Form, oder verboten */ }
}

/** Ton und/oder Vibration für einen Alarm, je nach Einstellung. */
export function alarmSignal(modus: SignalModus, urgent: boolean): void {
	if (modus === 'aus') return;
	try { navigator.vibrate?.(urgent ? [200, 100, 200, 100, 200] : [200, 100, 200]); } catch { /* unsupported */ }
	if (modus === 'ton') {
		try { beep(urgent); } catch { /* audio blocked */ }
	}
}

/**
 * Systembenachrichtigung — nur, wenn die Seite gerade nicht zu sehen ist (sonst
 * reicht das Banner) und der Browser darf. Über den Service Worker, weil
 * Android-Chrome `new Notification()` ablehnt; ohne ihn der Konstruktor.
 */
export async function alarmBenachrichtigen(titel: string, text: string, tag: string): Promise<void> {
	try {
		if (document.visibilityState === 'visible') return;
		if (benachrichtigungZustand() !== 'granted') return;
		const reg = await navigator.serviceWorker?.getRegistration?.();
		if (reg) {
			await reg.showNotification(titel, { body: text, tag, renotify: true } as NotificationOptions);
			return;
		}
		new Notification(titel, { body: text, tag });
	} catch { /* nicht möglich — Banner und Ton bleiben */ }
}
