<script lang="ts">
	// Eine Gruppe zurück in ihren Stamm. Umgezogen wird am Server in einem Zug
	// (`services/konvoi_zusammenfuehren.py`); lehnt er ab, bleibt der Dialog mit Eingabe offen.
	import '$lib/konvoi/dialog.css';
	import LocationSearch from '$lib/components/LocationSearch.svelte';
	import { convoysApi, type Convoy } from '$lib/api';

	let {
		stamm,
		gruppen,
		fahrzeug,
		geplant = false,
		onZusammengefuehrt,
		onVerschoben,
		onClose,
	}: {
		stamm: Convoy;
		/** Gruppen mit Fahrzeugen, mindestens eine. */
		gruppen: Convoy[];
		/** Dieses Fahrzeug sollte verschoben werden; nur es ist vorausgewählt. */
		fahrzeug?: { id: string; name: string };
		/** Am geplanten Treffpunkt: Die Strecke danach steht schon im Konvoi. */
		geplant?: boolean;
		onZusammengefuehrt: (stamm: Convoy, hinweise: string[]) => void;
		onVerschoben: (hinweise: string[]) => void;
		onClose: () => void;
	} = $props();

	type Ort = { lat: number; lon: number; label: string };

	// Der Dialog gilt für den Stand, mit dem er aufging: Während der Fahrt lädt die Liste nach.
	// svelte-ignore state_referenced_locally
	const [konvoi, wahl] = [stamm, gruppen];
	let gruppeId = $state(wahl[0].id);
	const gruppe = $derived(wahl.find((g) => g.id === gruppeId)!);
	const fahrzeuge = $derived([...gruppe.convoy_vehicles].sort((a, b) => a.position - b.position).map((cv) => cv.vehicle));
	// svelte-ignore state_referenced_locally
	let zurueck = $state(fahrzeug ? [fahrzeug.id] : wahl[0].convoy_vehicles.map((cv) => cv.vehicle.id));
	let treffpunkt = $state<Ort | null>(null);
	let ziel = $state<'start' | 'bleibt' | 'anderes'>(konvoi.start_point && !geplant ? 'start' : 'bleibt');
	let anderes = $state<Ort | null>(null);
	let marschfolge = $state<'hinten' | 'vorher'>('hinten');
	let fehler = $state('');
	let laeuft = $state(false);

	const bereit = $derived(zurueck.length > 0 && (ziel !== 'anderes' || !!anderes));

	function gruppeGewechselt() {
		zurueck = fahrzeuge.map((f) => f.id);
		if (!gruppe.marschfolge_bekannt) marschfolge = 'hinten';
	}

	const kurz = (label: string) => label.split(',')[0].trim().slice(0, 100) || 'Treffpunkt';

	async function senden(aufruf: () => Promise<void>) {
		if (laeuft) return;
		laeuft = true;
		fehler = '';
		try {
			await aufruf();
		} catch (e) {
			fehler = e instanceof Error && e.message ? e.message : 'Zusammenführen fehlgeschlagen';
			laeuft = false;
		}
	}

	const zusammenfuehren = () => senden(async () => {
		if (!bereit) { laeuft = false; return; }
		const antwort = await convoysApi.zusammenfuehren(gruppe.id, {
			vehicle_ids: fahrzeuge.filter((f) => zurueck.includes(f.id)).map((f) => f.id),
			treffpunkt: treffpunkt && { name: kurz(treffpunkt.label), lat: treffpunkt.lat, lon: treffpunkt.lon },
			ziel: ziel === 'start' ? 'start' : ziel === 'anderes' && anderes ? { lat: anderes.lat, lon: anderes.lon } : null,
			marschfolge,
		});
		onZusammengefuehrt(antwort.konvoi, antwort.hinweise);
	});

	const nurVerschieben = () => senden(async () => {
		onVerschoben((await convoysApi.fahrzeugVerschieben(gruppe.id, fahrzeug!.id, konvoi.id)).hinweise);
	});
</script>

<svelte:window onkeydown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented && !laeuft) onClose(); }} />

<div class="kt-hintergrund">
	<div class="kt-dialog" role="dialog" aria-modal="true" aria-label="Gruppen zusammenführen">
		<header class="kt-kopf">
			<h2>Gruppen zusammenführen</h2>
			<button type="button" class="kt-zu" aria-label="Schließen" onclick={onClose} disabled={laeuft}>✕</button>
		</header>
		<form novalidate onsubmit={(e) => { e.preventDefault(); void zusammenfuehren(); }}>
			<div class="kt-rumpf">
				{#if fahrzeug}
					<p class="kt-fehlt">Kommt „{fahrzeug.name}“ von der Fahrt der Gruppe zurück? Dann zusammenführen, so bleibt ihre
						Strecke stehen. War die Zuordnung ein Versehen, reicht <em>Nur verschieben</em>.</p>
				{/if}
				{#if wahl.length > 1}
					<label class="kt-feld">Gruppe
						<select bind:value={gruppeId} onchange={gruppeGewechselt}>
							{#each wahl as g (g.id)}<option value={g.id}>{g.name}</option>{/each}
						</select>
					</label>
				{:else}
					<p class="kt-text">Gruppe <strong>{gruppe.name}</strong></p>
				{/if}
				<p class="kt-text">Zurück in <strong>{konvoi.name}</strong></p>

				<fieldset>
					<legend>Fahrzeuge <small>die wieder dabei sind</small></legend>
					<div class="kt-liste">
						{#each fahrzeuge as f (f.id)}
							<label class="kt-haken">
								<input type="checkbox" value={f.id} bind:group={zurueck} />
								<span>{f.name}{f.callsign ? ` (${f.callsign})` : ''}</span>
							</label>
						{/each}
					</div>
					{#if zurueck.length && zurueck.length < fahrzeuge.length}
						<p class="kt-hinweis">Die Gruppe bleibt mit den übrigen Fahrzeugen bestehen.</p>
					{/if}
				</fieldset>

				<div class="kt-feld" role="group" aria-label="Treffpunkt">
					<span>Treffpunkt <small>optional, wird Wegpunkt</small></span>
					<LocationSearch placeholder="Treffpunkt suchen…" onSelect={(lat, lon, label) => (treffpunkt = { lat, lon, label })} />
					{#if treffpunkt}
						<small class="kt-ziel">✓ {treffpunkt.label}
							<button type="button" class="kt-weg" aria-label="Treffpunkt entfernen" onclick={() => (treffpunkt = null)}>✕</button></small>
					{/if}
				</div>

				<fieldset>
					<legend>Ziel des Konvois</legend>
					<label class="kt-haken"><input type="radio" bind:group={ziel} value="start" disabled={!konvoi.start_point} /><span>zurück zum Start</span></label>
					<label class="kt-haken"><input type="radio" bind:group={ziel} value="bleibt" /><span>unverändert</span></label>
					<label class="kt-haken"><input type="radio" bind:group={ziel} value="anderes" /><span>anderes Ziel</span></label>
					{#if ziel === 'anderes'}
						<div class="kt-feld">
							<LocationSearch placeholder="Zieladresse suchen…" onSelect={(lat, lon, label) => (anderes = { lat, lon, label })} />
							{#if anderes}<small class="kt-ziel">✓ {anderes.label}</small>{/if}
						</div>
					{/if}
					{#if ziel !== 'bleibt'}
						<p class="kt-hinweis">Das bisherige Ziel wird zum letzten Wegpunkt davor.</p>
					{/if}
				</fieldset>

				<fieldset>
					<legend>Marschfolge</legend>
					<label class="kt-haken"><input type="radio" bind:group={marschfolge} value="hinten" /><span>hinten anhängen</span></label>
					<label class="kt-haken"><input type="radio" bind:group={marschfolge} value="vorher" disabled={!gruppe.marschfolge_bekannt} /><span>wie vor der Teilung</span></label>
				</fieldset>

				<p class="kt-hinweis">Der Fahrer-Link von „{konvoi.name}“ gilt für alle weiter. Eigene Fahrer-Links der Gruppe werden
					gesperrt, sobald alle zurück sind. Rückgängig geht eine Stunde lang im Reiter „Plan“.</p>
			</div>
			<footer class="kt-fuss">
				{#if fehler}<p class="kt-fehler" role="alert">{fehler}</p>{/if}
				<button type="button" onclick={onClose} disabled={laeuft}>Abbrechen</button>
				{#if fahrzeug}<button type="button" onclick={nurVerschieben} disabled={laeuft}>Nur verschieben</button>{/if}
				<button type="submit" class="kt-haupt" disabled={!bereit || laeuft} aria-busy={laeuft}>Zusammenführen</button>
			</footer>
		</form>
	</div>
</div>
