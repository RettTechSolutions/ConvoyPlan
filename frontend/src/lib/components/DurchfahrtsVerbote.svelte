<script lang="ts">
	/**
	 * Lkw-Verbote und Zufahrtsbeschränkungen, durch die die berechnete Route
	 * trotzdem führt (Backend: `services/durchfahrtsverbote.py`). Gemieden hat das
	 * Routing sie schon; was hier steht, ließ sich nicht umfahren — meist die
	 * Zufahrt zu einem Wegpunkt.
	 *
	 * `eintraege === null` heißt: nicht ermittelt (alte Route, Import, oder der
	 * Graph kennt `hgv` noch nicht). Dann steht hier nichts. Ein Lkw-Verbot, das
	 * für den Verband nicht gilt (alle Fahrzeuge bis 3,5 t), steht nicht da.
	 *
	 * Eingeklappt wie `GewichtsGrenzen.svelte`: aufgeklappt von selbst, sobald eine
	 * Stelle zu zeigen ist oder kein Fahrzeuggewicht erfasst ist.
	 */
	import { abschnittLinie, abschnittText } from '$lib/route/abschnitt';
	import { verbotText } from '$lib/route/verbote';
	import type { DurchfahrtsverbotEntry } from '$lib/api';

	let {
		eintraege,
		fahrzeuggewichtT = null,
		onZeigen,
	}: {
		eintraege: DurchfahrtsverbotEntry[] | null | undefined;
		/** Schwerstes Fahrzeug (`routing_params.max_weight_t`) — über 3,5 t gilt ein Lkw-Verbot. */
		fahrzeuggewichtT?: number | null;
		/** Stelle auf der Karte zeigen; fehlt er, bleibt der Kilometer reiner Text. */
		onZeigen?: (lat: number, lon: number, linie?: number[][]) => void;
	} = $props();

	const liste = $derived((eintraege ?? []).filter((e) => e.stufe !== 'frei'));
	const lkw = $derived(fahrzeuggewichtT != null && fahrzeuggewichtT > 3.5);
	const betroffen = $derived(liste.some((e) => e.stufe === 'betroffen'));

	const befund = $derived.by(() => {
		const b: { text: string; art: 'rot' | 'gelb' | 'gruen' }[] = [];
		if (fahrzeuggewichtT == null) b.push({ text: 'kein Fahrzeuggewicht', art: 'gelb' });
		const n = liste.filter((e) => e.stufe === 'betroffen').length;
		const u = liste.filter((e) => e.stufe === 'unbekannt').length;
		if (n) b.push({ text: n === 1 ? '1 Stelle' : `${n} Stellen`, art: 'rot' });
		if (u) b.push({ text: `${u} Lkw-Verbot${u === 1 ? '' : 'e'}, Gewicht fehlt`, art: 'gelb' });
		if (!b.length) b.push({ text: '✓ frei', art: 'gruen' });
		return b;
	});

	// Bei jeder neuen Route neu entschieden; danach gehört der Zustand dem Menschen.
	let offen = $state(false);
	$effect.pre(() => {
		offen = liste.length > 0 || fahrzeuggewichtT == null;
	});
</script>

{#if eintraege}
	<section class="dv" class:betroffen aria-label="Lkw-Verbote und Zufahrtsbeschränkungen">
		<details bind:open={offen}>
			<summary class="dv-kopf">
				<span class="dv-titel">⊘ Lkw-Verbote und Zufahrt</span>
				<span class="dv-befund">
					{#each befund as b}<span class="dv-chip" data-art={b.art}>{b.text}</span>{/each}
				</span>
			</summary>
			<div class="dv-inhalt">
				{#if fahrzeuggewichtT == null}
					<p class="dv-text dv-blass">
						Kein Fahrzeuggewicht erfasst – die Route meidet Lkw-Verbote deshalb nicht. Gewicht beim schwersten Fahrzeug
						eintragen und die Route neu berechnen.
					</p>
				{:else if !lkw}
					<p class="dv-text dv-blass">Alle Fahrzeuge bis 3,5 t – Lkw-Verbote gelten nicht.</p>
				{/if}

				{#if liste.length === 0}
					<p class="dv-text dv-ok">
						{lkw ? 'Kein Lkw-Verbot und keine Zufahrtsbeschränkung auf der Strecke.' : 'Keine Zufahrtsbeschränkung auf der Strecke.'}
					</p>
				{:else}
					<ul class="dv-liste" aria-label="Lkw-Verbote und Zufahrtsbeschränkungen an der Route">
						{#each liste as e}
							{@const km = `km ${e.km.toFixed(1).replace('.', ',')}`}
							<li class="dv-eintrag" data-stufe={e.stufe}>
								{#if onZeigen}
									<button type="button" class="dv-km dv-zeigen" title="Auf der Karte zeigen" aria-label="{km} auf der Karte zeigen" onclick={() => onZeigen?.(e.lat, e.lon, abschnittLinie(e))}>📍 {km}</button>
								{:else}
									<span class="dv-km">{km}</span>
								{/if}
								<span class="dv-art">{verbotText(e)}</span>
								{#if abschnittText(e.laenge_m)}<span class="dv-blass">{abschnittText(e.laenge_m)}</span>{/if}
								{#if e.stufe === 'unbekannt'}<span class="dv-stufe">Gewicht fehlt</span>{/if}
							</li>
						{/each}
					</ul>
				{/if}

				<p class="dv-hinweis">
					Aus OpenStreetMap. Lkw-Verbote (über 3,5 t) und Bereiche „Anlieger frei“ meidet die Route, wo es einen anderen
					Weg gibt; was hier steht, ließ sich nicht umfahren – meist die Zufahrt zu einem Wegpunkt. Maßgeblich ist die
					Beschilderung vor Ort.
				</p>
			</div>
		</details>
	</section>
{/if}

<style>
	/* Wie GewichtsGrenzen.svelte darüber. */
	.dv { background: rgba(127,140,160,.12); border: 1px solid rgba(127,140,160,.4); border-radius: 6px; padding: .45rem .65rem; margin-top: .5rem; }
	.dv.betroffen { background: rgba(226,61,40,.15); border-color: rgba(226,61,40,.5); }
	.dv-kopf { display: flex; flex-wrap: wrap; align-items: center; gap: .25rem .45rem; cursor: pointer; list-style: none; }
	.dv-kopf::-webkit-details-marker { display: none; }
	.dv-titel::before { content: '▸'; flex: none; font-size: .7rem; opacity: .8; transition: transform .15s; }
	details[open] .dv-titel::before { transform: rotate(90deg); }
	.dv-befund { display: flex; flex-wrap: wrap; gap: .25rem; margin-left: auto; }
	.dv-chip { padding: .05rem .4rem; border-radius: 3px; font-size: .72rem; white-space: nowrap; background: rgba(127,127,127,.2); }
	.dv-chip[data-art='rot'] { background: rgba(226,61,40,.3); color: var(--hinweis-rot); font-weight: 700; }
	.dv-chip[data-art='gelb'] { background: rgba(241,196,15,.22); color: var(--hinweis-gelb); }
	.dv-chip[data-art='gruen'] { background: rgba(111,191,142,.18); color: var(--hinweis-gruen); }
	.dv-inhalt { display: flex; flex-direction: column; gap: .3rem; margin-top: .4rem; }
	.dv p { margin: 0; }
	.dv-titel { display: flex; align-items: baseline; gap: .25rem; font-weight: 700; font-size: .88rem; }
	.dv-text { font-size: .83rem; }
	.dv-blass { color: var(--hinweis-blass); }
	.dv-ok { color: var(--hinweis-gruen); }
	.dv-liste { list-style: none; padding: 0; margin: .1rem 0 0; display: flex; flex-direction: column; gap: .25rem; }
	.dv-eintrag { display: flex; flex-wrap: wrap; align-items: baseline; gap: .2rem .5rem; padding: .3rem .4rem; background: rgba(127,127,127,.1); border-radius: 4px; font-size: .82rem; }
	.dv-km { min-width: 4.2rem; color: var(--hinweis-blass); }
	.dv-art { font-weight: 700; }
	.dv-stufe { margin-left: auto; padding: .05rem .35rem; border-radius: 3px; font-size: .75rem; background: rgba(241,196,15,.22); color: var(--hinweis-gelb); }
	.dv-hinweis { font-size: .75rem; font-style: italic; color: var(--hinweis-blass); }
	.dv-zeigen { background: none; border: none; padding: 0; font: inherit; color: inherit; text-align: left; cursor: pointer; text-decoration: underline dotted; text-underline-offset: 2px; }
	.dv-zeigen:hover, .dv-zeigen:focus-visible { text-decoration-style: solid; }
</style>
