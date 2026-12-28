<script lang="ts">
	/**
	 * Fahrplan einer Fähre oder eines Autozugs. Danach rechnet das Tracking, solange
	 * an Bord kein GPS ankommt (`services/ueberfahrt.py`). Benutzt in der Planung und
	 * von der Führung in der Tracking-Ansicht, wenn das Schiff anders fährt.
	 */
	import { untrack } from 'svelte';
	import type { UeberfahrtAngaben, UeberfahrtZeile } from '$lib/api';
	import { ortszeitWert } from '$lib/tracking/ueberfahrt';

	let { u, onSpeichern, onAbbrechen }: {
		u: UeberfahrtZeile;
		/** Wirft bei Misserfolg; die Meldung steht dann hier. */
		onSpeichern: (angaben: UeberfahrtAngaben) => Promise<void>;
		onAbbrechen: () => void;
	} = $props();

	// Der Anfangswert: Eine Abfrage im Hintergrund überschreibt keine halbe Eingabe.
	let e = $state(untrack(() => ({
		art: u.art, name: u.name ?? '', schiff: u.schiff ?? '', mmsi: u.mmsi ?? '',
		ab: u.ab_eingetragen?.slice(0, 16) ?? '', an: u.an_eingetragen?.slice(0, 16) ?? '',
	})));
	let laeuft = $state(false);
	let fehler = $state('');

	async function speichern(ev: SubmitEvent) {
		ev.preventDefault();
		fehler = '';
		if (e.mmsi.trim() && !/^\d{9}$/.test(e.mmsi.trim())) { fehler = 'Die MMSI hat neun Ziffern.'; return; }
		if (e.ab && e.an && e.an <= e.ab) { fehler = 'Die Ankunft muss nach der Abfahrt liegen.'; return; }
		laeuft = true;
		try {
			await onSpeichern({
				nr: u.nr, art: e.art, name: e.name.trim() || null,
				schiff: e.art === 'faehre' ? e.schiff.trim() || null : null,
				mmsi: e.art === 'faehre' ? e.mmsi.trim() || null : null,
				ab: e.ab || null, an: e.an || null,
			});
		} catch (err) {
			fehler = err instanceof Error && err.message ? err.message : 'Konnte nicht gespeichert werden.';
		} finally {
			laeuft = false;
		}
	}
</script>

<form class="uf" onsubmit={speichern} aria-label="Fahrplan der Überfahrt">
	<label>Art
		<select bind:value={e.art}><option value="faehre">Fähre</option><option value="autozug">Autozug</option></select>
	</label>
	<label>Name <input bind:value={e.name} maxlength="80" placeholder="z. B. Bari–Durrës" /></label>
	<label>Abfahrt <input type="datetime-local" bind:value={e.ab} /></label>
	<label>Ankunft <input type="datetime-local" bind:value={e.an} /></label>
	{#if e.art === 'faehre'}
		<label>Schiff <input bind:value={e.schiff} maxlength="80" /></label>
		<label>MMSI <input bind:value={e.mmsi} inputmode="numeric" maxlength="9" placeholder="9 Ziffern" /></label>
	{/if}
	<p class="hinweis">
		Uhrzeiten in deutscher Zeit.{#if !e.ab && u.ab} Ohne Eintrag gilt die Abfahrt laut Zeitplan, {ortszeitWert(u.ab).slice(11)} Uhr.{/if}
	</p>
	{#if fehler}<p class="fehler" role="alert">{fehler}</p>{/if}
	<div class="knoepfe">
		<button type="submit" class="speichern" disabled={laeuft}>{laeuft ? 'Speichert …' : 'Fahrplan speichern'}</button>
		<button type="button" onclick={onAbbrechen}>Abbrechen</button>
	</div>
</form>

<style>
	.uf { display: grid; grid-template-columns: repeat(auto-fit, minmax(8.5rem, 1fr)); gap: .4rem .5rem; margin: .4rem 0; }
	label { display: flex; flex-direction: column; gap: .15rem; font-size: var(--text-xs); color: var(--text-2); min-width: 0; }
	input, select { width: 100%; box-sizing: border-box; padding: .35rem; font-size: .8rem; background: var(--surface-2); color: var(--text-1); border: 1px solid var(--border); border-radius: 6px; }
	.hinweis, .fehler, .knoepfe { grid-column: 1 / -1; }
	.uf p { margin: 0; font-size: var(--text-xs); }
	.uf .hinweis { color: var(--text-2); }
	.uf .fehler { color: var(--hinweis-rot); }
	.knoepfe { display: flex; gap: .4rem; }
	button { padding: .35rem .7rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font-size: .8rem; cursor: pointer; }
	.speichern { background: var(--color-primary); border-color: var(--color-primary); color: #fff; font-weight: 600; }
	button:disabled { opacity: .5; cursor: default; }
</style>
