<script lang="ts">
	/**
	 * Breite und Gewicht an Autobahnbaustellen, dazu gesperrte Fahrbahnen und Rampen (Backend: `services/baustellen.py`).
	 * Geprüft wird nach der Berechnung und auf Knopfdruck, gegen das breiteste und
	 * schwerste Fahrzeug und die geplante Durchfahrtszeit. Nur eine Warnung — die
	 * Route bleibt, wie sie ist. Aufbau wie `GewichtsGrenzen.svelte`.
	 */
	import { abschnittLinie, abschnittText } from '$lib/route/abschnitt';
	import { grenzeText, istSperrung, stufeText, zeitraumText } from '$lib/route/baustellen';
	import type { BaustellenPruefung } from '$lib/api';

	let {
		pruefung,
		suche = 'idle',
		veraltet = false,
		onPruefen,
		onZeigen,
	}: {
		/** `null`: noch nicht geprüft. */
		pruefung: BaustellenPruefung | null | undefined;
		suche?: 'idle' | 'laeuft' | 'fehler';
		/** Fahrzeuge oder Startzeit haben sich seit der Prüfung geändert. */
		veraltet?: boolean;
		onPruefen?: () => void;
		onZeigen?: (lat: number, lon: number, linie?: number[][]) => void;
	} = $props();

	let alleZeigen = $state(false);
	const liste = $derived(pruefung?.eintraege ?? []);
	const auffaellig = $derived(liste.filter((e) => e.stufe !== 'frei'));
	const frei = $derived(liste.length - auffaellig.length);
	const sichtbar = $derived(alleZeigen ? liste : auffaellig);
	const gesperrt = $derived(liste.filter((e) => e.stufe === 'gesperrt').length);
	/** Davon gesperrte Fahrbahnen und Rampen; der Rest ist zu eng oder zu schwer. */
	const dicht = $derived(liste.filter((e) => e.stufe === 'gesperrt' && istSperrung(e)).length);

	const befund = $derived.by(() => {
		const b: { text: string; art: 'rot' | 'gelb' | 'gruen' | 'grau' }[] = [];
		if (suche === 'laeuft') b.push({ text: 'wird geprüft …', art: 'grau' });
		if (!pruefung) {
			if (suche !== 'laeuft') b.push({ text: 'nicht geprüft', art: 'gelb' });
			return b;
		}
		const zu = auffaellig.length - gesperrt;
		if (dicht) b.push({ text: `${dicht} gesperrt`, art: 'rot' });
		if (gesperrt - dicht) b.push({ text: `${gesperrt - dicht} zu eng`, art: 'rot' });
		if (zu) b.push({ text: `${zu} prüfen`, art: 'gelb' });
		if (veraltet) b.push({ text: 'veraltet', art: 'gelb' });
		if (pruefung.ausgefallen.length) b.push({ text: 'unvollständig', art: 'gelb' });
		if (!b.length) b.push({ text: '✓ frei', art: 'gruen' });
		return b;
	});

	// Bei jedem neuen Ergebnis neu entschieden; danach gehört der Zustand dem Menschen.
	let offen = $state(false);
	$effect.pre(() => { offen = auffaellig.length > 0 || veraltet || suche === 'fehler'; });

	const m = (x: number) => x.toFixed(2).replace('.', ',');
	const cm = (x: number) => `${x >= 0 ? '+' : '−'}${Math.abs(Math.round(x * 100))} cm`;
	const stand = $derived(pruefung ? new Date(pruefung.geprueft_at).toLocaleString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : '');
</script>

{#if pruefung || onPruefen}
	<section class="bs" class:gesperrt={gesperrt > 0} aria-label="Autobahn: Baustellen und Sperrungen">
		<details bind:open={offen}>
			<summary class="bs-kopf">
				<span class="bs-titel">🚧 Autobahn: Baustellen und Sperrungen</span>
				<span class="bs-befund">{#each befund as b}<span class="bs-chip" data-art={b.art}>{b.text}</span>{/each}</span>
			</summary>
			<div class="bs-inhalt">
				{#if suche === 'fehler'}
					<p class="bs-text bs-warn" role="alert">Baustellendaten der Autobahn GmbH sind gerade nicht abrufbar.{pruefung ? ` Angezeigt wird der Stand vom ${stand}.` : ''}</p>
				{/if}
				{#if veraltet && pruefung}
					<p class="bs-text bs-warn">Fahrzeuge oder Startzeit haben sich seit der Prüfung geändert.</p>
				{/if}
				{#if pruefung}
					<p class="bs-text">
						{#if pruefung.breite_m != null}
							Breitestes Fahrzeug: <strong>{m(pruefung.breite_m)} m</strong>{#if pruefung.ohne_breite}{' '}<span class="bs-blass">({pruefung.ohne_breite} ohne Breitenangabe)</span>{/if}
						{:else}
							<strong>Keine Fahrzeugbreite erfasst</strong> – im Reiter Fahrzeuge die Breite mit Spiegeln eintragen.
						{/if}
					</p>
					{#if liste.length === 0}
						<p class="bs-text bs-ok">Keine Sperrung und keine Baustelle mit Breiten- oder Gewichtsangabe auf den Autobahnen der Strecke bekannt.</p>
					{:else}
						{#if sichtbar.length}
							<ul class="bs-liste" aria-label="Baustellen und Sperrungen an der Route">
								{#each sichtbar as e}
									{@const km = `km ${e.km.toFixed(1).replace('.', ',')}`}
									<li class="bs-eintrag" data-stufe={e.stufe}>
										{#if onZeigen}
											<button type="button" class="bs-km bs-zeigen" title="Auf der Karte zeigen" aria-label="{km} auf der Karte zeigen" onclick={() => onZeigen?.(e.lat, e.lon, abschnittLinie(e))}>📍 {km}</button>
										{:else}<span class="bs-km">{km}</span>{/if}
										<span class="bs-grenze">{grenzeText(e)}</span>
										{#if abschnittText(e.laenge_m)}<span class="bs-blass">{abschnittText(e.laenge_m)}</span>{/if}
										{#if e.spielraum_m != null}<span class="bs-mass">{cm(e.spielraum_m)}</span>{/if}
										{#if stufeText(e)}<span class="bs-stufe">{stufeText(e)}</span>{/if}
										<span class="bs-zeile bs-blass">{e.titel}{zeitraumText(e) ? ` · ${zeitraumText(e)}` : ''}</span>
									</li>
								{/each}
							</ul>
						{/if}
						{#if frei}
							<button type="button" class="bs-mehr" onclick={() => (alleZeigen = !alleZeigen)}>
								{alleZeigen ? 'Breite Stellen ausblenden' : `${frei} ${auffaellig.length ? 'weitere ' : ''}mit genug Platz zeigen`}
							</button>
						{/if}
					{/if}
					{#if gesperrt}
						<p class="bs-text">Die Route weicht nicht von selbst aus: auf der Karte auf eine andere Straße ziehen oder die Startzeit ändern.</p>
					{/if}
					{#if pruefung.folgephasen}
						<p class="bs-text bs-warn">{pruefung.folgephasen === 1 ? '1 Baustelle wechselt' : `${pruefung.folgephasen} Baustellen wechseln`} bis zur Durchfahrt in eine spätere Bauphase, deren Einschränkungen noch nicht bekannt sind.</p>
					{/if}
					{#if pruefung.ausgefallen.length}
						<p class="bs-text bs-warn">Nicht abrufbar und deshalb ungeprüft: {pruefung.ausgefallen.join(', ')}.</p>
					{/if}
					{#if !pruefung.abmarsch}
						<p class="bs-text bs-blass">Ohne Startzeit steht hier jede laufende oder angekündigte Baustelle und Sperrung.</p>
					{/if}
				{/if}
				{#if onPruefen}
					<button type="button" class="bs-knopf" disabled={suche === 'laeuft'} onclick={onPruefen}>{suche === 'laeuft' ? 'Wird geprüft …' : pruefung ? 'Neu prüfen' : 'Jetzt prüfen'}</button>
				{/if}
				<p class="bs-hinweis">
					{#if pruefung}Autobahn GmbH, Stand {stand}.{' '}{/if}Nur Bundesautobahnen. Kurzfristige Baustellen und Sperrungen werden oft erst
					wenige Tage vorher gemeldet – vor dem Abmarsch neu prüfen. Maßgeblich ist die Beschilderung vor Ort.
				</p>
			</div>
		</details>
	</section>
{/if}

<style>
	/* Aufbau wie GewichtsGrenzen.svelte daneben. Die Schriftfarben sind mit der Textfarbe
	   des Designs gemischt: --text-muted und feste Pastelltöne waren auf dem roten Grund
	   bzw. im hellen Design kaum lesbar (Kontrast in e2e/autobahnbaustellen.spec.ts). */
	.bs {
		--bs-blass: color-mix(in srgb, var(--text-1) 80%, transparent);
		--bs-rot: color-mix(in srgb, #e23d28 40%, var(--text-1));
		--bs-gelb: color-mix(in srgb, #d9a900 36%, var(--text-1));
		--bs-gruen: color-mix(in srgb, #3fa56a 45%, var(--text-1));
	}
	.bs { background: rgba(127,140,160,.12); border: 1px solid rgba(127,140,160,.4); border-radius: 6px; padding: .45rem .65rem; margin-top: .5rem; }
	.bs.gesperrt { background: rgba(226,61,40,.15); border-color: rgba(226,61,40,.5); }
	.bs-kopf { display: flex; flex-wrap: wrap; align-items: center; gap: .25rem .45rem; cursor: pointer; list-style: none; }
	.bs-kopf::-webkit-details-marker { display: none; }
	/* Im Titel statt daneben: als eigenes Flex-Element stand der Pfeil allein in einer Zeile. */
	.bs-titel::before { content: '▸'; flex: none; font-size: .7rem; opacity: .8; transition: transform .15s; }
	details[open] .bs-titel::before { transform: rotate(90deg); }
	.bs-befund { display: flex; flex-wrap: wrap; gap: .25rem; margin-left: auto; }
	.bs-chip { padding: .05rem .4rem; border-radius: 3px; font-size: .72rem; white-space: nowrap; background: rgba(127,127,127,.2); }
	.bs-chip[data-art='rot'] { background: rgba(226,61,40,.3); color: var(--bs-rot); font-weight: 700; }
	.bs-chip[data-art='gelb'] { background: rgba(241,196,15,.22); color: var(--bs-gelb); }
	.bs-chip[data-art='gruen'] { background: rgba(111,191,142,.18); color: var(--bs-gruen); }
	.bs-inhalt { display: flex; flex-direction: column; gap: .35rem; margin-top: .4rem; }
	.bs p { margin: 0; }
	.bs-titel { display: flex; align-items: baseline; gap: .25rem; font-weight: 700; font-size: .84rem; }
	.bs-text { font-size: .83rem; }
	.bs-blass { color: var(--bs-blass); }
	.bs-ok { color: var(--bs-gruen); }
	.bs-warn { color: var(--bs-gelb); }
	.bs-liste { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: .25rem; }
	.bs-eintrag { display: flex; flex-wrap: wrap; align-items: baseline; gap: .1rem .5rem; padding: .3rem .4rem; background: rgba(127,127,127,.1); border-radius: 4px; font-size: .82rem; }
	.bs-km { min-width: 4.2rem; color: var(--bs-blass); }
	.bs-grenze { font-weight: 700; }
	.bs-mass { font-weight: 700; }
	[data-stufe='gesperrt'] .bs-mass { color: var(--bs-rot); }
	.bs-zeile { flex-basis: 100%; font-size: .76rem; }
	.bs-stufe { margin-left: auto; padding: .05rem .35rem; border-radius: 3px; font-size: .75rem; background: rgba(241,196,15,.22); color: var(--bs-gelb); }
	[data-stufe='gesperrt'] .bs-stufe { background: rgba(226,61,40,.3); color: var(--bs-rot); font-weight: 700; }
	.bs-knopf { align-self: flex-start; padding: .3rem .7rem; border: 1px solid var(--border); border-radius: 4px; background: var(--surface-2); color: var(--text-1); font: inherit; font-size: .8rem; cursor: pointer; }
	.bs-knopf:disabled { opacity: .6; cursor: wait; }
	.bs-mehr { align-self: flex-start; background: none; border: none; padding: 0; font-size: .78rem; color: var(--bs-blass); text-decoration: underline; cursor: pointer; }
	.bs-hinweis { font-size: .75rem; font-style: italic; color: var(--bs-blass); }
	.bs-zeigen { background: none; border: none; padding: 0; font: inherit; color: inherit; text-align: left; cursor: pointer; text-decoration: underline dotted; text-underline-offset: 2px; }
	.bs-zeigen:hover, .bs-zeigen:focus-visible { text-decoration-style: solid; }
</style>
