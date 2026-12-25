<script lang="ts">
	/**
	 * Fahrzeug anlegen und bearbeiten. Früher ein Formular in der Seitenleiste:
	 * zwanzig Felder untereinander, beschriftet nur durch Platzhalter, die beim
	 * Tippen verschwinden. Aufbau wie `ConvoyFormModal.svelte` — Kopf, scrollender
	 * Rumpf, fester Fuß. Was für die Route zählt, steht offen; Verbrauch und
	 * Regelbesatzung sind eingeklappt, solange nichts darin steht.
	 */
	import { onMount, tick } from 'svelte';
	import type { Vehicle } from '$lib/api';
	import { VORLAGEN, type Fahrzeugvorlage } from '$lib/fahrzeug/vorlagen';
	import { formular, nutzlast, pruefen, zahl } from '$lib/fahrzeug/formular';
	import { MAX_JE_ROLLE, gesamt, sollAus } from '$lib/tracking/staerke';

	let {
		fahrzeug = null,
		konvoiName = null,
		onSpeichern,
		onClose,
	}: {
		/** `null`: neu anlegen. */
		fahrzeug?: Vehicle | null;
		/** Gewählter Konvoi — nur dann gibt es „direkt zur Marschfolge". */
		konvoiName?: string | null;
		/** Wirft bei einem Fehler; der Dialog bleibt dann mit der Eingabe offen. */
		onSpeichern: (daten: ReturnType<typeof nutzlast>, inMarschfolge: boolean) => Promise<void>;
		onClose: () => void;
	} = $props();

	// svelte-ignore state_referenced_locally
	const neu = !fahrzeug;
	const titel = neu ? 'Neues Fahrzeug' : 'Fahrzeug bearbeiten';
	// svelte-ignore state_referenced_locally
	let form = $state(formular(fahrzeug));
	const anfang = JSON.stringify(form);
	let vorlage = $state<string | null>(null);
	let inMarschfolge = $state(true);
	let fehler = $state('');
	let speichert = $state(false);
	let kasten: HTMLDivElement | undefined;

	const hatWert = (...felder: (keyof typeof form)[]) => felder.some((f) => zahl(form[f] as string) != null);
	let antriebOffen = $state(
		form.propulsion === 'electric' ||
			hatWert('tank_capacity_l', 'fuel_consumption_l100km', 'current_fuel_l'),
	);
	let besatzungOffen = $state(hatWert('staerke_soll_fuehrer', 'staerke_soll_unterfuehrer', 'staerke_soll_mannschaften'));

	const besatzung = $derived(sollAus({
		staerke_soll_fuehrer: zahl(form.staerke_soll_fuehrer),
		staerke_soll_unterfuehrer: zahl(form.staerke_soll_unterfuehrer),
		staerke_soll_mannschaften: zahl(form.staerke_soll_mannschaften),
	}));

	const feld = (name: string) => kasten?.querySelector<HTMLInputElement>(`[name="${name}"]`);
	onMount(() => { if (neu) feld('name')?.focus(); });

	function vorlageWaehlen(v: Fahrzeugvorlage) {
		vorlage = v.id;
		for (const k of ['height_cm', 'width_cm', 'length_cm', 'weight_kg', 'axle_load_kg'] as const) form[k] = v[k];
	}

	function schliessen() {
		if (speichert) return;
		if (JSON.stringify(form) !== anfang && !confirm('Änderungen verwerfen?')) return;
		onClose();
	}

	async function speichern() {
		if (speichert) return;
		const problem = pruefen(form);
		fehler = problem?.text ?? '';
		if (problem) {
			// Ein Feld in einem zugeklappten Abschnitt wäre nicht zu finden.
			if (problem.feld.startsWith('staerke_')) besatzungOffen = true;
			else if (feld(problem.feld)?.closest('details')) antriebOffen = true;
			await tick();
			feld(problem.feld)?.focus();
			return;
		}
		speichert = true;
		try {
			await onSpeichern(nutzlast(form), neu && !!konvoiName && inMarschfolge);
		} catch (e) {
			fehler = e instanceof Error && e.message ? e.message : 'Fahrzeug konnte nicht gespeichert werden';
		} finally {
			speichert = false;
		}
	}
</script>

<svelte:window onkeydown={(e) => { if (e.key === 'Escape') { e.preventDefault(); schliessen(); } }} />

<!-- Kein Schließen per Klick daneben: ein verirrter Klick verwarf sonst die ganze Eingabe. -->
<div class="fz-hintergrund">
	<div class="fz-dialog" role="dialog" aria-modal="true" aria-label={titel} bind:this={kasten}>
		<header class="fz-kopf">
			<h2>{titel}</h2>
			<button type="button" class="fz-zu" aria-label="Schließen" onclick={schliessen}>✕</button>
		</header>

		<!-- `novalidate`: die Prüfung des Browsers scheiterte still an Feldern in einem zugeklappten Abschnitt. -->
		<form novalidate onsubmit={(e) => { e.preventDefault(); void speichern(); }}>
			<div class="fz-rumpf">
				{#if neu}
					<fieldset class="fz-vorlagen">
						<legend>Vorlage – füllt Maße und Gewicht</legend>
						{#each VORLAGEN as v (v.id)}
							<button type="button" class="fz-vorlage" aria-pressed={vorlage === v.id} onclick={() => vorlageWaehlen(v)}>
								<strong>{v.name}</strong><small>{v.hinweis}</small>
							</button>
						{/each}
					</fieldset>
				{/if}

				<div class="fz-raster">
					<label class="fz-breit">Name *<input name="name" bind:value={form.name} placeholder="z. B. GW-L 1" /></label>
					<label>Funkrufname<input name="callsign" bind:value={form.callsign} placeholder="z. B. Florian 1/46" /></label>
					<label>Kennzeichen<input name="license_plate" bind:value={form.license_plate} /></label>
				</div>

				<h3>Maße und Gewicht</h3>
				<div class="fz-raster">
					<label>Höhe (cm)<input name="height_cm" type="number" inputmode="numeric" bind:value={form.height_cm} /></label>
					<label>Breite mit Spiegeln (cm)<input name="width_cm" type="number" inputmode="numeric" bind:value={form.width_cm} /></label>
					<label>Länge (cm)<input name="length_cm" type="number" inputmode="numeric" bind:value={form.length_cm} /></label>
					<label>Gewicht (kg)<input name="weight_kg" type="number" inputmode="numeric" bind:value={form.weight_kg} /></label>
					<label>Größte Achslast (kg)<input name="axle_load_kg" type="number" inputmode="numeric" bind:value={form.axle_load_kg} /></label>
				</div>
				<p class="fz-hinweis">
					{#if vorlage}<strong>Richtwerte aus der Vorlage – Höhe und Breite bitte nachmessen.</strong>{/if}
					Danach meidet die Route niedrige Brücken und Gewichtsgrenzen und warnt vor engen Autobahnbaustellen.
					Die Breite im Fahrzeugschein gilt ohne Spiegel; an Baustellen zählt sie mit.
				</p>

				<details bind:open={antriebOffen}>
					<summary>Antrieb und Verbrauch <small>für die Tankplanung</small></summary>
					<div class="fz-raster">
						<label class="fz-breit">Antriebsart
							<select bind:value={form.propulsion}>
								<option value="combustion">⛽ Verbrenner</option>
								<option value="electric">🔋 Elektro</option>
							</select>
						</label>
						{#if form.propulsion === 'electric'}
							<label>Akkukapazität (kWh)<input name="battery_capacity_kwh" type="number" step="0.1" bind:value={form.battery_capacity_kwh} /></label>
							<label>Verbrauch (kWh/100 km)<input name="consumption_kwh_100km" type="number" step="0.1" bind:value={form.consumption_kwh_100km} /></label>
							<label>Aktueller Ladestand (kWh)<input name="current_charge_kwh" type="number" step="0.1" bind:value={form.current_charge_kwh} /></label>
						{:else}
							<label>Tankvolumen (Liter)<input name="tank_capacity_l" type="number" step="0.1" bind:value={form.tank_capacity_l} /></label>
							<label>Verbrauch (l/100 km)<input name="fuel_consumption_l100km" type="number" step="0.1" bind:value={form.fuel_consumption_l100km} /></label>
							<label>Aktueller Füllstand (Liter)<input name="current_fuel_l" type="number" step="0.1" bind:value={form.current_fuel_l} /></label>
						{/if}
					</div>
				</details>

				<details bind:open={besatzungOffen}>
					<summary>Funktion und Regelbesatzung <small>Führer/Unterführer/Mannschaften</small></summary>
					<div class="fz-raster">
						<label class="fz-breit">Funktion im Konvoi<input name="convoy_role" bind:value={form.convoy_role} /></label>
					</div>
					<div class="fz-besatzung" data-testid="regelbesatzung">
						<label>F<input name="staerke_soll_fuehrer" type="number" min="0" max={MAX_JE_ROLLE} aria-label="Führer der Regelbesatzung" bind:value={form.staerke_soll_fuehrer} /></label>
						<label>U<input name="staerke_soll_unterfuehrer" type="number" min="0" max={MAX_JE_ROLLE} aria-label="Unterführer der Regelbesatzung" bind:value={form.staerke_soll_unterfuehrer} /></label>
						<label>M<input name="staerke_soll_mannschaften" type="number" min="0" max={MAX_JE_ROLLE} aria-label="Mannschaften der Regelbesatzung" bind:value={form.staerke_soll_mannschaften} /></label>
						<span aria-label="Gesamtstärke">{besatzung ? gesamt(besatzung) : '–'}</span>
					</div>
					<p class="fz-hinweis">
						Wird beim Hinzufügen zu einem Konvoi als Sollstärke übernommen und ist dort je Marsch änderbar.
						Leer heißt „nicht angegeben“, „0/0/0“ heißt: das Fahrzeug fährt unbesetzt.
					</p>
				</details>

				{#if neu && konvoiName}
					<label class="fz-haken">
						<input type="checkbox" bind:checked={inMarschfolge} />
						Direkt zur Marschfolge von „{konvoiName}“ hinzufügen
					</label>
				{/if}
			</div>

			<div class="fz-fuss">
				{#if fehler}<p class="fz-fehler" role="alert">{fehler}</p>{/if}
				<button type="button" onclick={schliessen}>Abbrechen</button>
				<button type="submit" class="fz-haupt" disabled={speichert}>{speichert ? 'Speichert…' : 'Speichern'}</button>
			</div>
		</form>
	</div>
</div>

<style>
	/* Über Schublade (301) und Installationsbanner (9001), die am Telefon sonst die Knöpfe
	   verdecken; unter Tutorial und Kontextmenü (ab 9998).
	   `100dvh` statt `vh`, damit der Fuß auf iOS nicht hinter der Adressleiste liegt. */
	.fz-hintergrund {
		position: fixed; inset: 0; z-index: 9100; box-sizing: border-box;
		height: 100vh; height: 100dvh;
		display: flex; align-items: center; justify-content: center;
		padding: 1rem; padding-bottom: calc(1rem + env(safe-area-inset-bottom));
		background: rgba(0, 0, 0, .5);
	}
	.fz-dialog {
		width: 100%; max-width: 640px; max-height: 100%;
		display: flex; flex-direction: column; overflow: hidden;
		background: white; color: #333; border-radius: 8px; box-shadow: 0 12px 48px rgba(0, 0, 0, .45);
	}
	.fz-kopf { display: flex; align-items: center; gap: .75rem; padding: .75rem 1.5rem; border-bottom: 1px solid #e5e5e5; flex-shrink: 0; }
	.fz-kopf h2 { margin: 0; flex: 1; font-size: 1.15rem; }
	.fz-zu { min-width: 44px; min-height: 44px; padding: .25rem; border: none; background: none; color: #666; font-size: 1.1rem; cursor: pointer; }
	form { display: flex; flex-direction: column; min-height: 0; flex: 1; }
	.fz-rumpf { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 1rem 1.5rem; display: flex; flex-direction: column; gap: .85rem; }
	h3 { margin: .25rem 0 -.35rem; font-size: .95rem; }
	.fz-raster { display: grid; grid-template-columns: 1fr 1fr; gap: .7rem .9rem; }
	.fz-breit { grid-column: 1 / -1; }
	label { display: flex; flex-direction: column; gap: .25rem; font-size: .85rem; font-weight: 600; min-width: 0; }
	input, select {
		width: 100%; box-sizing: border-box; padding: .5rem; border: 1px solid #ccc; border-radius: 4px;
		font: inherit; font-size: 1rem; font-weight: 400; background: white; color: #111; --platzhalter: var(--platzhalter-auf-weiss);
	}
	input:focus, select:focus { outline: none; border-color: var(--color-primary); box-shadow: 0 0 0 3px rgba(226, 61, 40, .12); }
	.fz-vorlagen { display: grid; grid-template-columns: repeat(5, 1fr); gap: .5rem; margin: 0; padding: 0; border: none; min-width: 0; }
	.fz-vorlagen legend { padding: 0; margin-bottom: .35rem; font-size: .85rem; font-weight: 600; }
	.fz-vorlage {
		display: flex; flex-direction: column; align-items: center; justify-content: center; gap: .1rem; min-height: 56px;
		padding: .4rem .3rem; border: 1.5px solid #ccc; border-radius: 6px; background: #f8f9fa; color: #333; font: inherit; cursor: pointer;
	}
	.fz-vorlage small { font-size: .7rem; line-height: 1.2; color: #666; text-align: center; }
	.fz-vorlage:hover { border-color: #888; }
	.fz-vorlage[aria-pressed='true'] { border-color: var(--color-primary); background: #fff3f1; }
	.fz-hinweis { margin: 0; font-size: .8rem; color: #666; }
	.fz-hinweis strong { color: #8a5a00; }
	details { border: 1px solid #e5e5e5; border-radius: 6px; padding: .6rem .8rem; }
	summary { font-size: .9rem; font-weight: 600; cursor: pointer; }
	summary small { font-weight: 400; color: #666; }
	details[open] > summary { margin-bottom: .6rem; }
	.fz-besatzung { display: flex; align-items: center; gap: .6rem; margin: .7rem 0; }
	.fz-besatzung label { flex-direction: row; align-items: center; }
	.fz-besatzung input { width: 4rem; text-align: center; }
	.fz-besatzung span { margin-left: auto; font-weight: 700; font-variant-numeric: tabular-nums; }
	.fz-haken { flex-direction: row; align-items: center; gap: .5rem; font-weight: 400; min-height: 32px; }
	.fz-haken input { width: auto; flex: 0 0 auto; }
	.fz-fuss { display: flex; justify-content: flex-end; align-items: center; flex-wrap: wrap; gap: .5rem; flex-shrink: 0; padding: .85rem 1.5rem; border-top: 1px solid #e5e5e5; background: #f8f9fa; }
	.fz-fuss button { min-height: 44px; padding: .5rem 1rem; border: 1px solid #ccc; border-radius: 4px; background: white; color: #333; font-size: .88rem; cursor: pointer; }
	.fz-fuss .fz-haupt { background: #0F1B24; border-color: #0F1B24; color: white; font-weight: 600; }
	.fz-fuss .fz-haupt:disabled { opacity: .6; cursor: wait; }
	.fz-fehler { flex: 1 1 100%; margin: 0; color: #b91c1c; font-size: .85rem; font-weight: 600; }
	@media (max-width: 560px) {
		.fz-hintergrund { padding: .5rem; padding-bottom: calc(.5rem + env(safe-area-inset-bottom)); }
		.fz-kopf { padding: .5rem 1rem; }
		.fz-rumpf { padding: .85rem 1rem; }
		.fz-fuss { padding: .75rem 1rem; }
		.fz-fuss button { flex: 1; }
		.fz-vorlagen { grid-template-columns: repeat(3, 1fr); }
	}
</style>
