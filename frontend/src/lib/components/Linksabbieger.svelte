<script lang="ts">
	/**
	 * Linksabbiegen über Gegenverkehr auf eine Bundes- oder Kraftfahrstraße
	 * (Backend: `services/linksabbieger.py`). Kein Fehler der Route, sondern eine
	 * Stelle, an der ein langer Verband eine Lücke im Gegenverkehr braucht. Wer will,
	 * meidet sie: dann sucht die nächste Berechnung einen anderen Weg, typisch den
	 * Anschluss mit Abbiegespur ein Stück weiter.
	 *
	 * `eintraege === null` heißt: nicht ermittelt (alte Route, Import). Dann steht
	 * hier nichts — „keine Stelle“ wäre eine Behauptung. Aufbau wie
	 * `DurchfahrtsVerbote.svelte`.
	 */
	import { linksabbiegerText } from '$lib/route/linksabbieger';
	import type { KreuzungPunkt, LinksabbiegerEntry } from '$lib/api';

	let {
		eintraege,
		gemieden = [],
		unterschied = '',
		beschaeftigt = false,
		onZeigen,
		onMeiden,
		onZulassen,
	}: {
		eintraege: LinksabbiegerEntry[] | null | undefined;
		gemieden?: KreuzungPunkt[];
		/** Einmal nach dem Meiden oder Zulassen: „Neue Route: +1,5 km, +1 min“. */
		unterschied?: string;
		/** Speichern oder Berechnen läuft: Knöpfe gesperrt. */
		beschaeftigt?: boolean;
		onZeigen?: (lat: number, lon: number) => void;
		onMeiden?: (e: LinksabbiegerEntry) => void;
		onZulassen?: (p: KreuzungPunkt) => void;
	} = $props();

	const liste = $derived(eintraege ?? []);
	const gesperrt = $derived(liste.filter((e) => e.stufe === 'nicht_umfahrbar').length);
	const offenAnzahl = $derived(liste.length - gesperrt);

	const befund = $derived.by(() => {
		const b: { text: string; art: 'rot' | 'gelb' | 'gruen' }[] = [];
		if (offenAnzahl) b.push({ text: offenAnzahl === 1 ? '1 Stelle' : `${offenAnzahl} Stellen`, art: 'gelb' });
		if (gesperrt) b.push({ text: `${gesperrt} nicht umfahrbar`, art: 'rot' });
		if (!b.length) b.push({ text: '✓ keine', art: 'gruen' });
		return b;
	});

	// Bei jeder neuen Route neu entschieden; danach gehört der Zustand dem Menschen.
	let offen = $state(false);
	$effect.pre(() => {
		offen = liste.length > 0 || gemieden.length > 0 || !!unterschied;
	});
</script>

{#if eintraege}
	<section class="la" class:gesperrt={gesperrt > 0} aria-label="Linksabbiegen">
		<details bind:open={offen}>
			<summary class="la-kopf">
				<span class="la-titel">↰ Linksabbiegen</span>
				<span class="la-befund">
					{#each befund as b}<span class="la-chip" data-art={b.art}>{b.text}</span>{/each}
				</span>
			</summary>
			<div class="la-inhalt">
				{#if unterschied}<p class="la-text la-unterschied" role="status">{unterschied}</p>{/if}

				{#if liste.length === 0}
					<p class="la-text la-ok">Kein Linksabbiegen über Gegenverkehr auf eine Bundes- oder Kraftfahrstraße.</p>
				{:else}
					<ul class="la-liste" aria-label="Linksabbiegen über Gegenverkehr an der Route">
						{#each liste as e}
							{@const km = `km ${e.km.toFixed(1).replace('.', ',')}`}
							<li class="la-eintrag" data-stufe={e.stufe}>
								{#if onZeigen}
									<button type="button" class="la-km la-zeigen" title="Auf der Karte zeigen" aria-label="{km} auf der Karte zeigen" onclick={() => onZeigen?.(e.lat, e.lon)}>📍 {km}</button>
								{:else}
									<span class="la-km">{km}</span>
								{/if}
								<span class="la-art">{linksabbiegerText(e)}</span>
								{#if e.von_strasse}<span class="la-blass">von {e.von_strasse}</span>{/if}
								{#if e.stufe === 'nicht_umfahrbar'}
									<span class="la-stufe">ließ sich nicht umfahren</span>
								{:else if onMeiden}
									<button type="button" class="btn-small la-knopf" disabled={beschaeftigt} onclick={() => onMeiden?.(e)}>Meiden</button>
								{/if}
							</li>
						{/each}
					</ul>
				{/if}

				{#if gemieden.length}
					<p class="la-text la-blass">Gemieden</p>
					<ul class="la-liste" aria-label="Gemiedene Kreuzungen">
						{#each gemieden as p}
							<li class="la-eintrag">
								{#if onZeigen}
									<button type="button" class="la-zeigen" title="Auf der Karte zeigen" onclick={() => onZeigen?.(p.lat, p.lon)}>📍 {p.name || `${p.lat.toFixed(4)}, ${p.lon.toFixed(4)}`}</button>
								{:else}
									<span>{p.name || `${p.lat.toFixed(4)}, ${p.lon.toFixed(4)}`}</span>
								{/if}
								{#if onZulassen}
									<button type="button" class="btn-small la-knopf" disabled={beschaeftigt} onclick={() => onZulassen?.(p)}>Wieder zulassen</button>
								{/if}
							</li>
						{/each}
					</ul>
				{/if}

				<p class="la-hinweis">
					Gemieden werden die Nebenstraßen an dieser Kreuzung (60 m um den Punkt), in beide Richtungen: die Zufahrt
					auch geradeaus und nach rechts, und ebenso das Abbiegen von der Hauptstraße hinein. Liegt ein Ziel dahinter,
					fährt die Route trotzdem dorthin. Ampeln kennt das Routing nicht – eine Kreuzung mit Ampel steht ebenfalls hier.
				</p>
			</div>
		</details>
	</section>
{/if}

<style>
	/* Wie DurchfahrtsVerbote.svelte darüber; gelb statt rot, es ist ein Hinweis. */
	.la { background: rgba(127,140,160,.12); border: 1px solid rgba(127,140,160,.4); border-radius: 6px; padding: .45rem .65rem; margin-top: .5rem; }
	.la.gesperrt { background: rgba(226,61,40,.15); border-color: rgba(226,61,40,.5); }
	.la-kopf { display: flex; flex-wrap: wrap; align-items: center; gap: .25rem .45rem; cursor: pointer; list-style: none; }
	.la-kopf::-webkit-details-marker { display: none; }
	.la-titel::before { content: '▸'; flex: none; font-size: .7rem; opacity: .8; transition: transform .15s; }
	details[open] .la-titel::before { transform: rotate(90deg); }
	.la-befund { display: flex; flex-wrap: wrap; gap: .25rem; margin-left: auto; }
	.la-chip { padding: .05rem .4rem; border-radius: 3px; font-size: .72rem; white-space: nowrap; background: rgba(127,127,127,.2); }
	.la-chip[data-art='rot'] { background: rgba(226,61,40,.3); color: var(--hinweis-rot); font-weight: 700; }
	.la-chip[data-art='gelb'] { background: rgba(241,196,15,.22); color: var(--hinweis-gelb); }
	.la-chip[data-art='gruen'] { background: rgba(111,191,142,.18); color: var(--hinweis-gruen); }
	.la-inhalt { display: flex; flex-direction: column; gap: .3rem; margin-top: .4rem; }
	.la p { margin: 0; }
	.la-titel { display: flex; align-items: baseline; gap: .25rem; font-weight: 700; font-size: .88rem; }
	.la-text { font-size: .83rem; }
	.la-blass { color: var(--hinweis-blass); }
	.la-ok { color: var(--hinweis-gruen); }
	.la-unterschied { font-weight: 700; }
	.la-liste { list-style: none; padding: 0; margin: .1rem 0 0; display: flex; flex-direction: column; gap: .25rem; }
	.la-eintrag { display: flex; flex-wrap: wrap; align-items: baseline; gap: .2rem .5rem; padding: .3rem .4rem; background: rgba(127,127,127,.1); border-radius: 4px; font-size: .82rem; }
	.la-km { min-width: 4.2rem; color: var(--hinweis-blass); }
	.la-art { font-weight: 700; }
	.la-knopf { margin-left: auto; }
	.la-stufe { margin-left: auto; padding: .05rem .35rem; border-radius: 3px; font-size: .75rem; background: rgba(226,61,40,.3); color: var(--hinweis-rot); }
	.la-hinweis { font-size: .75rem; font-style: italic; color: var(--hinweis-blass); }
	.la-zeigen { background: none; border: none; padding: 0; font: inherit; color: inherit; text-align: left; cursor: pointer; text-decoration: underline dotted; text-underline-offset: 2px; }
	.la-zeigen:hover, .la-zeigen:focus-visible { text-decoration-style: solid; }
</style>
