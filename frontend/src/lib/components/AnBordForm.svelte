<script lang="ts">
	/**
	 * „An Bord" von Hand, für ein Fahrzeug: wenn die Automatik nicht greift oder das
	 * Fahrzeug nicht mitkam (`services/ueberfahrt.py`). Zeile im ✎-Feld der Führung.
	 */
	import { untrack } from 'svelte';
	import type { FahrzeugAnBord, UeberfahrtZeile } from '$lib/api';
	import { ortszeitWert, ueberfahrtName } from '$lib/tracking/ueberfahrt';

	let { titel, ueberfahrten, stand, vonHand, testid, onSetzen }: {
		titel: string;
		ueberfahrten: UeberfahrtZeile[];
		stand: FahrzeugAnBord | null;
		/** Eingetragen: an Bord, nicht an Bord; `undefined` = automatisch. */
		vonHand: boolean | undefined;
		testid: string;
		/** Wirft bei Misserfolg. */
		onSetzen: (daten: { nr?: number; an_bord: boolean | null; ab?: string | null }) => Promise<void>;
	} = $props();

	let nr = $state(untrack(() => stand?.nr ?? ueberfahrten[0]?.nr ?? 0));
	const gewaehlt = $derived(ueberfahrten.find((u) => u.nr === nr));
	const vorgabe = (n: number) => {
		const ab = stand?.nr === n ? stand.ab : ueberfahrten.find((u) => u.nr === n)?.ab;
		return ab ? ortszeitWert(ab) : '';
	};
	let ab = $state(untrack(() => vorgabe(nr)));
	let laeuft = $state(false);
	let fehler = $state('');

	async function setzen(an_bord: boolean | null) {
		laeuft = true;
		fehler = '';
		try {
			await onSetzen(an_bord === null ? { an_bord } : { nr, an_bord, ab: an_bord ? ab || null : null });
		} catch (err) {
			fehler = err instanceof Error && err.message ? err.message : 'Konnte nicht gespeichert werden.';
		} finally {
			laeuft = false;
		}
	}
</script>

<div class="ab" data-testid={testid}>
	<div class="titel">{titel}</div>
	<p>
		{#if vonHand === true}Von Hand: an Bord{:else if vonHand === false}Von Hand: nicht an Bord{:else if stand}Automatisch erkannt: an Bord{:else}Automatisch: nicht an Bord{/if}
	</p>
	{#if ueberfahrten.length > 1}
		<label>Überfahrt
			<select bind:value={nr} onchange={() => (ab = vorgabe(nr))}>
				{#each ueberfahrten as u (u.nr)}<option value={u.nr}>{ueberfahrtName(u)}</option>{/each}
			</select>
		</label>
	{:else if gewaehlt}
		<p>{ueberfahrtName(gewaehlt)}</p>
	{/if}
	<label>Tatsächliche Abfahrt (deutsche Zeit) <input type="datetime-local" bind:value={ab} /></label>
	<div class="knoepfe">
		<button type="button" disabled={laeuft} onclick={() => setzen(true)}>An Bord</button>
		<button type="button" disabled={laeuft} onclick={() => setzen(false)}>Nicht an Bord</button>
		{#if vonHand !== undefined}<button type="button" disabled={laeuft} onclick={() => setzen(null)}>Automatisch</button>{/if}
	</div>
	{#if fehler}<p class="fehler" role="alert">{fehler}</p>{/if}
</div>

<style>
	.ab { margin-top: .6rem; padding-top: .6rem; border-top: 1px solid var(--border); display: flex; flex-direction: column; gap: .35rem; }
	.titel { font-size: var(--text-xs); color: var(--text-muted); }
	p { margin: 0; font-size: .8rem; color: var(--text-1); }
	p.fehler { color: var(--hinweis-rot); }
	label { display: flex; flex-direction: column; gap: .15rem; font-size: var(--text-xs); color: var(--text-2); }
	input, select { padding: .35rem; font-size: .8rem; background: var(--surface-2); color: var(--text-1); border: 1px solid var(--border); border-radius: 6px; }
	.knoepfe { display: flex; flex-wrap: wrap; gap: .35rem; }
	button { flex: 1; padding: .4rem .5rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font-size: .8rem; cursor: pointer; }
	button:disabled { opacity: .5; cursor: default; }
</style>
