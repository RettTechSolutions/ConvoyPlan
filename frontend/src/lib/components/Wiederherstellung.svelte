<script lang="ts">
	/**
	 * Org-Admin → Wiederherstellung: versehentlich gelöschte Konvois und Fahrzeuge
	 * aus einem Wiederherstellungspunkt zurückholen.
	 *
	 * Die Regeln stehen im Backend (`services/wiederherstellung.py`): zurück kommt nur,
	 * was heute fehlt, Bestehendes wird nicht angefasst. Was dabei nicht klappt (ein
	 * Fahrzeug, dessen früherer Konvoi gerade läuft), sagt der Server schon in der
	 * Vorschau (`war_in[].grund`) und noch einmal im Ergebnis (`hinweise`) — die Seite
	 * zeigt beides unverändert, statt selbst zu urteilen.
	 *
	 * Ein 409 heißt: jemand anderes war schneller, oder der Stand hat sich geändert.
	 * Dann wird die Liste neu geladen — mit der alten weiterzumachen hieße, dieselbe
	 * Absage noch einmal abzuholen.
	 */
	import { onMount } from 'svelte';
	import { klappbar } from '$lib/klappbar/klappbar';
	import { ApiError } from '$lib/api/client';
	import {
		wiederherstellungApi,
		type Fehlend,
		type Wiederherstellungspunkt,
		type WiederherstellungErgebnis,
	} from '$lib/api';

	let punkte = $state<Wiederherstellungspunkt[] | null>(null);
	let gewaehlt = $state<string | null>(null);
	let fehlend = $state<Fehlend | null>(null);
	let konvoiAuswahl = $state<string[]>([]);
	let fahrzeugAuswahl = $state<string[]>([]);
	let fehler = $state('');
	let hinweis = $state('');
	let ergebnis = $state<WiederherstellungErgebnis | null>(null);
	let nichtVerfuegbar = $state(false);
	let legtAn = $state(false);
	let stelltHer = $state(false);

	const zeit = (iso: string) =>
		new Date(iso).toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' });
	const anzahl = (n: number, eins: string, mehr: string) => `${n} ${n === 1 ? eins : mehr}`;
	const punkt = $derived(punkte?.find((p) => p.id === gewaehlt) ?? null);
	const auswahlLeer = $derived(konvoiAuswahl.length === 0 && fahrzeugAuswahl.length === 0);

	function meldung(e: unknown, ersatz: string): string {
		if (e instanceof ApiError) {
			if (typeof e.data?.meldung === 'string') return e.data.meldung;
			if (e.detail) return e.detail;
		}
		return e instanceof Error && e.message ? e.message : ersatz;
	}

	async function punkteLaden(neuWaehlen = false) {
		try {
			punkte = await wiederherstellungApi.punkte();
		} catch (e) {
			// Demo-Organisationen haben keine Punkte; der Server antwortet überall 404.
			if (e instanceof ApiError && e.status === 404) nichtVerfuegbar = true;
			else fehler = meldung(e, 'Wiederherstellungspunkte konnten nicht geladen werden.');
			return;
		}
		if (neuWaehlen || !punkte.some((p) => p.id === gewaehlt)) {
			await waehlen(punkte[0]?.id ?? null);
		}
	}

	async function fehlendLaden() {
		const id = gewaehlt;
		fehlend = null;
		konvoiAuswahl = [];
		fahrzeugAuswahl = [];
		if (!id) return;
		try {
			const stand = await wiederherstellungApi.fehlend(id);
			if (gewaehlt === id) fehlend = stand;
		} catch (e) {
			fehler = meldung(e, 'Der Stand konnte nicht gelesen werden.');
		}
	}

	async function waehlen(id: string | null) {
		gewaehlt = id;
		ergebnis = null;
		await fehlendLaden();
	}

	async function anlegen() {
		fehler = '';
		hinweis = '';
		legtAn = true;
		try {
			const neu = await wiederherstellungApi.anlegen();
			hinweis = neu.unveraendert
				? 'Seit dem letzten Punkt hat sich nichts geändert — er gilt weiter.'
				: 'Wiederherstellungspunkt angelegt.';
			await punkteLaden(true);
		} catch (e) {
			fehler = meldung(e, 'Der Punkt konnte nicht angelegt werden.');
		} finally {
			legtAn = false;
		}
	}

	async function wiederherstellen() {
		if (!gewaehlt || auswahlLeer) return;
		fehler = '';
		hinweis = '';
		ergebnis = null;
		stelltHer = true;
		try {
			ergebnis = await wiederherstellungApi.wiederherstellen(gewaehlt, {
				konvois: [...konvoiAuswahl],
				fahrzeuge: [...fahrzeugAuswahl],
			});
		} catch (e) {
			fehler = konfliktText(e) ?? meldung(e, 'Wiederherstellen fehlgeschlagen.');
		} finally {
			stelltHer = false;
		}
		await fehlendLaden();
	}

	/** 409 mit `ids`: die genannten gibt es schon wieder — beim Namen nennen. */
	function konfliktText(e: unknown): string | null {
		if (!(e instanceof ApiError) || e.status !== 409 || !Array.isArray(e.data?.ids)) return null;
		const ids = e.data.ids as string[];
		const namen = [...(fehlend?.konvois ?? []), ...(fehlend?.fahrzeuge ?? [])]
			.filter((x) => ids.includes(x.id))
			.map((x) => `„${x.name}“`);
		if (namen.length === 0) return null;
		return `${namen.join(', ')} ${namen.length === 1 ? 'wurde' : 'wurden'} inzwischen schon wiederhergestellt — die Liste ist neu geladen.`;
	}

	function ergebnisText(r: WiederherstellungErgebnis): string {
		const teile = [];
		if (r.konvois) teile.push(anzahl(r.konvois, 'Konvoi', 'Konvois'));
		if (r.fahrzeuge) teile.push(anzahl(r.fahrzeuge, 'Fahrzeug', 'Fahrzeuge'));
		return `${teile.join(' und ') || 'Nichts'} wiederhergestellt.`;
	}

	onMount(() => punkteLaden());
</script>

{#if fehler}
	<div class="error-bar" role="alert">{fehler} <button onclick={() => (fehler = '')} aria-label="Meldung schließen">✕</button></div>
{/if}

<div class="section" use:klappbar={{ id: 'wiederherstellung', offen: true }}>
	<div class="section-header">
		<strong>Gelöschte Konvois und Fahrzeuge zurückholen</strong>
		{#if !nichtVerfuegbar}
			<button class="btn-small" disabled={legtAn || punkte === null} onclick={anlegen}>
				{legtAn ? 'Lege an…' : 'Jetzt Punkt anlegen'}
			</button>
		{/if}
	</div>

	{#if nichtVerfuegbar}
		<p class="hint">Für diese Organisation gibt es keine Wiederherstellungspunkte.</p>
	{:else}
		<p class="hint">
			Jede Nacht hält ConvoyPlan den Stand der Konvois und Fahrzeuge fest, solange sich etwas
			geändert hat. Zurückgeholt wird nur, was heute fehlt — Bestehendes bleibt, wie es ist.
		</p>
		{#if hinweis}<div class="success-bar">{hinweis}</div>{/if}

		{#if punkte === null}
			{#if !fehler}<p class="hint">Lade…</p>{/if}
		{:else if punkte.length === 0}
			<p class="hint">Noch kein Wiederherstellungspunkt — der erste entsteht heute Nacht oder mit „Jetzt Punkt anlegen“.</p>
		{:else}
			<div class="punkte" role="radiogroup" aria-label="Wiederherstellungspunkte">
				{#each punkte as p (p.id)}
					<label class="punkt" data-testid="punkt">
						<input type="radio" name="wiederherstellungspunkt" value={p.id} checked={gewaehlt === p.id} onchange={() => waehlen(p.id)} />
						<span>
							<strong>{zeit(p.erstellt_at)}</strong>
							<span class="leise">
								— {p.anlass === 'manuell' ? `von Hand${p.erstellt_von_name ? `, ${p.erstellt_von_name}` : ''}` : 'automatisch'},
								{anzahl(p.anzahl_konvois, 'Konvoi', 'Konvois')}, {anzahl(p.anzahl_fahrzeuge, 'Fahrzeug', 'Fahrzeuge')}
								{#if p.geprueft_at !== p.erstellt_at}· unverändert seit {zeit(p.geprueft_at)}{/if}
							</span>
						</span>
					</label>
				{/each}
			</div>
		{/if}

		{#if punkt}
			<div class="fehlend" data-testid="fehlend">
				<h4>Im Stand vom {zeit(punkt.erstellt_at)} — heute nicht mehr vorhanden</h4>
				{#if fehlend === null}
					<p class="hint">Lade…</p>
				{:else if fehlend.konvois.length === 0 && fehlend.fahrzeuge.length === 0}
					<p class="hint">Nichts fehlt gegenüber diesem Stand.</p>
				{:else}
					{#if fehlend.konvois.length}
						<h5>Konvois</h5>
						<ul>
							{#each fehlend.konvois as k (k.id)}
								<li data-testid="konvoi">
									<label>
										<input type="checkbox" value={k.id} bind:group={konvoiAuswahl} />
										{k.name}
									</label>
									<span class="leise">
										{anzahl(k.wegpunkte, 'Wegpunkt', 'Wegpunkte')}, {anzahl(k.fahrzeuge, 'Fahrzeug', 'Fahrzeuge')}
									</span>
									{#if k.unterkonvois_heute.length}
										<div class="leise">
											Unterkonvois, die es noch gibt, bleiben eigenständig: {k.unterkonvois_heute.join(', ')}
										</div>
									{/if}
								</li>
							{/each}
						</ul>
					{/if}
					{#if fehlend.fahrzeuge.length}
						<h5>Fahrzeuge</h5>
						<ul>
							{#each fehlend.fahrzeuge as f (f.id)}
								<li data-testid="fahrzeug">
									<label>
										<input type="checkbox" value={f.id} bind:group={fahrzeugAuswahl} />
										{f.name}
									</label>
									{#if f.war_in.length}
										<div class="leise">
											war in:
											{#each f.war_in as k, i (k.id)}{i > 0 ? '; ' : ''}{k.name} — {k.wird_eingeplant
													? 'wird wieder eingeplant'
													: `nicht wieder eingeplant: ${k.grund ?? 'unbekannt'}`}{/each}
										</div>
									{/if}
								</li>
							{/each}
						</ul>
					{/if}
					<button class="btn-small primary" disabled={auswahlLeer || stelltHer} onclick={wiederherstellen}>
						{stelltHer ? 'Stelle wieder her…' : 'Ausgewählte wiederherstellen'}
					</button>
				{/if}
			</div>
		{/if}

		{#if ergebnis}
			<div class="success-bar ergebnis" data-testid="ergebnis">
				{ergebnisText(ergebnis)}
				{#if ergebnis.hinweise.length}
					<ul>
						{#each ergebnis.hinweise as h, i (i)}<li>{h}</li>{/each}
					</ul>
				{/if}
			</div>
		{/if}
	{/if}
</div>

<style>
	.section { background: var(--surface-1); border: 1px solid var(--border); border-radius: 8px; padding: 1rem; margin-bottom: 1rem; box-shadow: var(--shadow); }
	.section-header { display: flex; justify-content: space-between; align-items: center; gap: .5rem; flex-wrap: wrap; margin-bottom: .75rem; font-size: var(--text-sm); font-weight: 500; color: var(--text-1); }
	.hint { color: var(--text-muted); font-size: var(--text-sm); margin: .25rem 0 .75rem; max-width: 48rem; }
	.leise { color: var(--text-muted); font-size: var(--text-xs); }
	.error-bar { background: var(--color-primary-hover); color: white; padding: .4rem .75rem; border-radius: 4px; margin-bottom: 1rem; display: flex; justify-content: space-between; gap: .5rem; }
	.error-bar button { background: none; border: none; color: white; cursor: pointer; }
	.success-bar { background: rgba(107,127,77,.15); border: 1px solid rgba(107,127,77,.4); color: var(--hinweis-gruen); padding: .4rem .75rem; border-radius: 4px; margin: .75rem 0; font-size: var(--text-sm); }
	.ergebnis ul { margin: .4rem 0 0; padding-left: 1.2rem; }
	.btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-2); cursor: pointer; }
	.btn-small:hover { background: var(--surface-1); }
	.btn-small:disabled { opacity: .5; cursor: not-allowed; }
	.btn-small.primary { background: #2563eb; color: #fff; border-color: #2563eb; }
	.punkte { display: flex; flex-direction: column; gap: .35rem; margin-bottom: 1rem; }
	.punkt { display: flex; gap: .5rem; align-items: flex-start; font-size: var(--text-sm); color: var(--text-1); cursor: pointer; }
	.fehlend h4 { font-size: var(--text-sm); color: var(--text-1); margin: .5rem 0; }
	.fehlend h5 { font-size: var(--text-xs); color: var(--text-2); margin: .75rem 0 .3rem; text-transform: uppercase; letter-spacing: .03em; }
	.fehlend ul { list-style: none; margin: 0 0 .75rem; padding: 0; }
	.fehlend li { padding: .35rem 0; border-bottom: 1px solid var(--border); font-size: var(--text-sm); color: var(--text-1); }
	.fehlend li label { display: inline-flex; gap: .4rem; align-items: center; cursor: pointer; margin-right: .5rem; }
</style>
