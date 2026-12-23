<script lang="ts">
	/**
	 * Halt festlegen: Minuten oder feste Abfahrtszeit. Eine Maske für Anlegen und
	 * Bearbeiten in der Planung. `abfahrt === null` heißt Haltezeit, ein leerer
	 * Text: Abfahrtszeit gewählt, aber noch nicht eingetragen.
	 */
	import { abfahrtAus, dauerText, haltMinuten, zeitpunkt } from '$lib/route/haltzeit';

	let { minuten = $bindable(), abfahrt = $bindable(), ankunft = null, gesperrt = null }: {
		minuten: number;
		abfahrt: string | null;
		/** Geplante Ankunft an diesem Wegpunkt, soweit berechnet. */
		ankunft?: string | null;
		/** Warum eine Abfahrtszeit gerade nicht geht; `null` = geht. */
		gesperrt?: string | null;
	} = $props();

	const uid = $props.id();
	const halt = $derived(haltMinuten(ankunft, abfahrt));
</script>

<div class="halt" role="group" aria-label="Halt festlegen über">
	<div class="wahl">
		<label><input type="radio" name="{uid}-art" checked={abfahrt === null} onchange={() => (abfahrt = null)} /> Haltezeit</label>
		<label class:aus={gesperrt && abfahrt === null}>
			<input type="radio" name="{uid}-art" checked={abfahrt !== null} disabled={!!gesperrt && abfahrt === null}
				onchange={() => (abfahrt = abfahrtAus(ankunft, minuten))} /> Abfahrtszeit
		</label>
	</div>
	{#if abfahrt === null}
		<label class="feld">Haltezeit in Minuten
			<span class="einheit"><input type="number" bind:value={minuten} min="0" placeholder="z.B. 15" /><span>Min.</span></span>
		</label>
		{#if gesperrt}<p class="info">{gesperrt}</p>{/if}
	{:else}
		<label class="feld">Abfahrt
			<input type="datetime-local" bind:value={abfahrt} />
		</label>
		{#if halt !== null && halt < 0}
			<p class="info warnung" role="status">Ankunft erst {zeitpunkt(ankunft!)}: Der Verband fährt ohne Halt weiter.</p>
		{:else if halt !== null}
			<p class="info">Ankunft {zeitpunkt(ankunft!)} → {dauerText(halt)} Haltezeit</p>
		{:else}
			<p class="info">Die Haltezeit ergibt sich mit der Routenberechnung.</p>
		{/if}
	{/if}
</div>

<style>
	.halt { display: flex; flex-direction: column; gap: .3rem; }
	.wahl { display: flex; flex-wrap: wrap; gap: .25rem 1rem; font-size: var(--text-sm); color: var(--text-1); }
	.wahl label { display: inline-flex; align-items: center; gap: .35rem; cursor: pointer; }
	.wahl label.aus { color: var(--text-muted); cursor: not-allowed; }
	.feld { display: block; font-size: var(--text-xs); color: var(--text-muted); }
	.feld input { box-sizing: border-box; width: 100%; min-width: 0; margin-top: .15rem; padding: .3rem .4rem; border: 1px solid var(--border); border-radius: 3px; background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); }
	.einheit { display: flex; align-items: center; gap: .35rem; }
	.einheit input { flex: 1; }
	.info { margin: 0; font-size: var(--text-xs); color: var(--text-muted); }
	.info.warnung { color: var(--hinweis-gelb); }
</style>
