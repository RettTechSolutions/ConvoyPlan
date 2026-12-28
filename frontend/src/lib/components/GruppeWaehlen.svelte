<script lang="ts">
	// Wohin ein Fahrzeug eines geteilten Konvois soll. Gewählt wird mit einem Tipp; der
	// Server lehnt ab, was nicht geht (abgeschlossene Gruppe), und sein Grund steht hier.
	import { convoysApi, type Convoy } from '$lib/api';
	import { istGruppe } from '$lib/konvoi/gruppen';

	let {
		konvoiId,
		fahrzeug,
		ziele,
		letztes = false,
		onVerschoben,
		onZusammenfuehren,
		onClose,
	}: {
		konvoiId: string;
		/** Danach stünde die Gruppe leer: Zurück in den Stamm heißt dann meist zusammenführen. */
		letztes?: boolean;
		onZusammenfuehren: () => void;
		fahrzeug: { id: string; name: string };
		ziele: Convoy[];
		onVerschoben: (hinweise: string[]) => void;
		onClose: () => void;
	} = $props();

	let fehler = $state('');
	let laeuft = $state(false);

	async function verschieben(ziel: Convoy) {
		if (laeuft) return;
		if (letztes && !istGruppe(ziel)) return onZusammenfuehren();
		laeuft = true;
		fehler = '';
		try {
			onVerschoben((await convoysApi.fahrzeugVerschieben(konvoiId, fahrzeug.id, ziel.id)).hinweise);
		} catch (e) {
			fehler = e instanceof Error && e.message ? e.message : 'Verschieben fehlgeschlagen';
			laeuft = false;
		}
	}
</script>

<svelte:window onkeydown={(e) => { if (e.key === 'Escape' && !laeuft) onClose(); }} />

<div class="gw-hintergrund">
	<div class="gw-dialog" role="dialog" aria-modal="true" aria-label="In andere Gruppe verschieben">
		<h2>In andere Gruppe verschieben</h2>
		<p>Wohin soll <strong>{fahrzeug.name}</strong>?</p>
		{#each ziele as z (z.id)}
			<button type="button" class="gw-ziel" onclick={() => verschieben(z)} disabled={laeuft}>{z.name}</button>
		{/each}
		{#if fehler}<p class="gw-fehler" role="alert">{fehler}</p>{/if}
		<button type="button" onclick={onClose} disabled={laeuft}>Abbrechen</button>
	</div>
</div>

<style>
	.gw-hintergrund {
		position: fixed; inset: 0; z-index: 9100; box-sizing: border-box; height: 100vh; height: 100dvh;
		display: flex; align-items: center; justify-content: center; padding: 1rem; background: rgba(0, 0, 0, .5);
	}
	.gw-dialog {
		width: 100%; max-width: 380px; max-height: 100%; overflow-y: auto; box-sizing: border-box; padding: 1.25rem;
		display: flex; flex-direction: column; gap: .6rem;
		background: white; color: #333; border-radius: 8px; box-shadow: 0 12px 48px rgba(0, 0, 0, .45);
	}
	h2 { margin: 0; font-size: 1.1rem; }
	p { margin: 0; font-size: .9rem; }
	button { min-height: 44px; padding: .5rem 1rem; border: 1px solid #ccc; border-radius: 4px; background: white; color: #333; font-size: .9rem; cursor: pointer; }
	button:disabled { opacity: .55; cursor: wait; }
	.gw-ziel { background: #0F1B24; border-color: #0F1B24; color: white; font-weight: 600; overflow-wrap: anywhere; }
	.gw-fehler { color: #b91c1c; font-weight: 600; }
</style>
