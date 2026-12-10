<!--
	OneDrive-Schritt des Assistenten „Ziel hinzufügen“: Anmeldung per Gerätecode.
	`onedriveStart()` liefert Code und Adresse; danach wird alle `interval` Sekunden gefragt, bis Microsoft
	antwortet. Bei `wartet` kann ein neues `paket` samt größerem `interval` kommen (slow_down): ab dann gilt es.
	Das Paket verlässt diese Komponente nur über `onFertig` und gehört dort zum Geheimen — es steht nie im
	DOM, in Storage, Adresse oder Konsole. Gefragt wird nur, solange die Komponente lebt und `expires_in` nicht
	abgelaufen ist.
-->
<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { sicherungApi, type OnedriveStart } from '$lib/api';
	import { fehlerText } from './sicherung';

	let { onFertig }: {
		onFertig: (e: { paket: string; konto: string | null; driveType: string | null }) => void;
	} = $props();

	type Zustand = 'startet' | 'wartet' | 'abgelaufen' | 'abgelehnt' | 'zustimmung' | 'fehler';
	let zustand = $state<Zustand>('startet');
	let code = $state('');
	let adresse = $state('');
	let ablaufMin = $state(0);
	let meldung = $state('');

	/** Nicht reaktiv: Paket, Takt und Frist stehen nie im DOM. */
	let paket = '';
	let intervalS = 5;
	let ablaufAm = 0;
	let timer: ReturnType<typeof setTimeout> | undefined;
	/** Jeder Neustart und das Zerstören erhöhen den Zähler; eine späte Antwort einer alten Runde verfällt. */
	let lauf = 0;
	onDestroy(() => stoppen());

	function stoppen() {
		lauf++;
		if (timer) clearTimeout(timer);
		timer = undefined;
		paket = '';
	}

	function planen(meinLauf: number) {
		const bisAblauf = ablaufAm - Date.now();
		if (bisAblauf <= 0) return ende('abgelaufen', '');
		timer = setTimeout(() => fragen(meinLauf), Math.min(intervalS * 1000, bisAblauf));
	}

	function ende(z: Zustand, text: string) {
		stoppen();
		zustand = z;
		meldung = text;
	}

	async function starten() {
		stoppen();
		const meinLauf = lauf;
		zustand = 'startet';
		meldung = '';
		let s: OnedriveStart;
		try {
			s = await sicherungApi.onedriveStart();
		} catch (e: unknown) {
			if (meinLauf !== lauf) return;
			return ende('fehler', fehlerText(e, 'Die Anmeldung bei Microsoft konnte nicht gestartet werden.'));
		}
		if (meinLauf !== lauf) return;
		paket = s.paket;
		code = s.user_code;
		adresse = s.verification_uri;
		intervalS = Math.max(1, s.interval);
		ablaufAm = Date.now() + s.expires_in * 1000;
		ablaufMin = Math.max(1, Math.round(s.expires_in / 60));
		zustand = 'wartet';
		planen(meinLauf);
	}

	async function fragen(meinLauf: number) {
		if (meinLauf !== lauf) return;
		if (Date.now() >= ablaufAm) return ende('abgelaufen', '');
		try {
			const p = await sicherungApi.onedrivePruefen(paket);
			if (meinLauf !== lauf) return;
			switch (p.status) {
				case 'wartet':
					if (p.paket) paket = p.paket;
					if (p.interval) intervalS = Math.max(1, p.interval);
					return planen(meinLauf);
				case 'fertig': {
					const fertig = p.paket;
					stoppen();
					zustand = 'startet';
					if (!fertig) return ende('fehler', 'Microsoft hat kein Zugangspaket geliefert. Bitte neu starten.');
					return onFertig({ paket: fertig, konto: p.konto ?? null, driveType: p.drive_type ?? null });
				}
				case 'abgelaufen': return ende('abgelaufen', '');
				case 'abgelehnt': return ende('abgelehnt', p.meldung ?? '');
				case 'zustimmung': return ende('zustimmung', p.meldung ?? '');
				default: return ende('fehler', p.meldung ?? '');
			}
		} catch (e: unknown) {
			if (meinLauf !== lauf) return;
			// Ein ungültiges Paket (422) ist endgültig; Netz und 5xx sind ein Aussetzer: im selben Takt weiterfragen.
			if ((e as { status?: number } | null)?.status === 422) {
				return ende('fehler', fehlerText(e, 'Die Anmeldung bei Microsoft konnte nicht geprüft werden.'));
			}
			planen(meinLauf);
		}
	}

	onMount(() => { starten(); });
</script>

<div class="onedrive" data-testid="onedrive-anmeldung">
	{#if zustand === 'startet'}
		<p class="hint" role="status">Anmeldung bei Microsoft wird vorbereitet …</p>
	{:else if zustand === 'wartet'}
		<p class="hint">Öffne die Adresse und gib dort diesen Code ein. Danach melde dich mit dem Microsoft-Konto an, auf das gesichert werden soll.</p>
		<p><code class="code" data-testid="onedrive-code">{code}</code></p>
		<p><a href={adresse} target="_blank" rel="noopener noreferrer" data-testid="onedrive-link">{adresse}</a></p>
		<p class="hint" data-testid="onedrive-ablauf">Der Code gilt etwa {ablaufMin} {ablaufMin === 1 ? 'Minute' : 'Minuten'}.</p>
		<p class="hint" role="status" data-testid="onedrive-status">Warte auf die Anmeldung bei Microsoft …</p>
	{:else}
		<p class="fehler" role="alert" data-testid="onedrive-status">
			{#if zustand === 'abgelaufen'}Der Code ist abgelaufen.
			{:else if zustand === 'abgelehnt'}{meldung || 'Die Anmeldung wurde bei Microsoft abgelehnt.'}
			{:else if zustand === 'zustimmung'}{meldung || 'Die Anwendung braucht die Zustimmung eines Administrators.'}
				Bitte den Administrator des Microsoft-Kontos bzw. Mandanten um die Freigabe bitten.
			{:else}{meldung || 'Die Anmeldung bei Microsoft ist gescheitert.'}{/if}
		</p>
	{/if}
	{#if zustand !== 'startet' && zustand !== 'wartet'}
		<div class="knoepfe">
			<button type="button" class="btn-small" onclick={starten} data-testid="onedrive-neu">Neu starten</button>
		</div>
	{/if}
</div>

<style>
	.onedrive { display: flex; flex-direction: column; gap: .35rem; }
	.code { font-size: var(--text-lg, 1.25rem); letter-spacing: .15em; padding: .3rem .6rem; }
	.knoepfe { display: flex; gap: .5rem; }
	.btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-1); color: var(--text-2); cursor: pointer; }
	.hint { color: var(--text-muted); margin: .15rem 0; }
	.fehler { color: var(--color-primary); margin: .15rem 0; }
	p { margin: .15rem 0; }
	code { background: var(--surface-1); border-radius: 3px; font-family: monospace; color: var(--text-1); }
</style>
