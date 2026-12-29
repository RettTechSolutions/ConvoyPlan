<script lang="ts">
	// Ein Teil der Fahrzeuge fährt zu einem anderen Ziel. Die Teilung selbst macht der
	// Server in einem Zug (`services/konvoi_teilen.py`); lehnt er ab, bleibt der Dialog
	// samt Eingabe offen und nennt seinen Grund.
	import { onDestroy, onMount } from 'svelte';
	import '$lib/konvoi/dialog.css';
	import LocationSearch from '$lib/components/LocationSearch.svelte';
	import { convoysApi, type Convoy, type Teilung, type TeilenSeite } from '$lib/api';

	let {
		konvoi,
		plan,
		istAdmin,
		onGeteilt,
		onClose,
	}: {
		konvoi: Convoy;
		/** Eine geplante Teilung ausführen: Name, Ziel und Wegpunkte stehen schon fest. */
		plan?: Teilung;
		/** Nur ein Org-Admin veröffentlicht; alle anderen sehen dazu einen Hinweis. */
		istAdmin: boolean;
		onGeteilt: (gruppe: Convoy, hinweise: string[]) => void;
		onClose: () => void;
	} = $props();

	// Der Dialog gilt für den Konvoi, mit dem er aufging.
	// svelte-ignore state_referenced_locally
	const [stamm, geplant] = [konvoi, plan];
	const fahrzeuge = [...stamm.convoy_vehicles].sort((a, b) => a.position - b.position).map((cv) => cv.vehicle);
	const wegpunkte = [...stamm.waypoints].sort((a, b) => a.order_index - b.order_index);

	let name = $state(geplant?.name ?? '');
	let ziel = $state<{ lat: number; lon: number; label: string } | null>(null);
	let gehen = $state<string[]>(fahrzeuge.filter((f) => geplant?.fahrzeuge.includes(f.id)).map((f) => f.id));
	let gemeinsam = $state<string[]>([]);
	/** Von Hand gewählt: Ein Vorschlag überschreibt das nicht mehr. */
	let vonHand = false;
	let fehler = $state('');
	let laeuft = $state(false);
	let namensfeld: HTMLInputElement | undefined;
	onMount(() => {
		namensfeld?.focus();
		if (istAdmin) void seitenLaden();
	});

	// ── Aktionsseiten, auf denen der Konvoi steht ──
	type Eintrag = TeilenSeite & { gewaehlt: boolean; zielname: string; farbe: string };
	let seiten = $state<Eintrag[]>([]);
	// svelte-ignore state_referenced_locally
	let seitenStand = $state<'laedt' | 'da' | 'fehler'>(istAdmin ? 'laedt' : 'da');

	async function seitenLaden() {
		try {
			// Mit Frist: Während einer Fahrt darf eine hängende Abfrage das Teilen nicht aufhalten.
			const liste = await Promise.race([
				convoysApi.teilenSeiten(stamm.id, geplant?.gruppe_id),
				new Promise<never>((_, nein) => setTimeout(() => nein(new Error('Frist')), 8_000)),
			]);
			seiten = liste.map((s) => ({
				...s, gewaehlt: s.aktiv && !s.gesperrt, zielname: zielname ?? s.destination_label ?? '', farbe: s.color ?? '#f4c542',
			}));
			seitenStand = 'da';
		} catch {
			seitenStand = 'fehler';
		}
	}

	/** Kurzname des neuen Ziels. Der des Stamms wäre falsch, sobald die Gruppe woandershin fährt. */
	let zielname: string | null = geplant?.ziel?.name ?? null;
	const angefasst = new Set<string>();
	function zielSetzen(lat: number, lon: number, label: string) {
		ziel = { lat, lon, label };
		zielname = label.split(',')[0].trim().slice(0, 100);
		for (const s of seiten) if (!angefasst.has(s.tracker_id)) s.zielname = zielname;
	}
	const gewaehlteSeiten = $derived(seiten.filter((s) => s.gewaehlt && !s.gesperrt));

	const alleGehen = $derived(gehen.length === fahrzeuge.length);
	const bereit = $derived((!!geplant || (!!name.trim() && !!ziel)) && gehen.length > 0 && !alleGehen
		&& seitenStand !== 'laedt' && gewaehlteSeiten.every((s) => s.display_name.trim()));

	let lauf = 0;
	let timer: ReturnType<typeof setTimeout> | undefined;
	onDestroy(() => { lauf++; clearTimeout(timer); });

	/** Vorauswahl: was die gewählten Fahrzeuge auf der Route schon hinter sich haben. */
	function vorschlagen() {
		clearTimeout(timer);
		const dieser = ++lauf;
		if (vonHand || geplant) return;
		if (!gehen.length || alleGehen) { gemeinsam = []; return; }
		timer = setTimeout(async () => {
			try {
				const { wegpunkte: ids } = await convoysApi.teilenVorschlag(stamm.id, [...gehen]);
				if (dieser === lauf && !vonHand) gemeinsam = ids;
			} catch { /* nur eine Vorauswahl; gewählt werden kann trotzdem */ }
		}, 200);
	}

	async function teilen() {
		if (!bereit || laeuft) return;
		laeuft = true;
		fehler = '';
		try {
			const wer = {
				vehicle_ids: fahrzeuge.filter((f) => gehen.includes(f.id)).map((f) => f.id),
				...(gewaehlteSeiten.length ? {
					aktionsseiten: gewaehlteSeiten.map((s) => ({
						tracker_id: s.tracker_id, display_name: s.display_name.trim(),
						destination_label: s.zielname.trim() || null, color: s.farbe,
					})),
				} : {}),
			};
			const antwort = geplant
				? await convoysApi.teilungAusfuehren(stamm.id, geplant.id, wer)
				: await convoysApi.teilen(stamm.id, {
					...wer, name: name.trim(), ziel: { lat: ziel!.lat, lon: ziel!.lon },
					wegpunkt_ids: wegpunkte.filter((w) => gemeinsam.includes(w.id)).map((w) => w.id),
				});
			onGeteilt(antwort.konvoi, antwort.hinweise);
		} catch (e) {
			fehler = e instanceof Error && e.message ? e.message : 'Teilen fehlgeschlagen';
			laeuft = false;
		}
	}
</script>

<svelte:window onkeydown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented && !laeuft) onClose(); }} />

<!-- Kein Schließen per Klick daneben, wie beim Fahrzeug: die Eingabe wäre weg. -->
<div class="kt-hintergrund">
	<div class="kt-dialog" role="dialog" aria-modal="true" aria-label="Konvoi teilen">
		<header class="kt-kopf">
			<h2>Konvoi teilen</h2>
			<button type="button" class="kt-zu" aria-label="Schließen" onclick={onClose} disabled={laeuft}>✕</button>
		</header>
		<form novalidate onsubmit={(e) => { e.preventDefault(); void teilen(); }}>
			<div class="kt-rumpf">
				{#if geplant}
					<p class="kt-text">„{geplant.name}“ fährt ab jetzt eigenständig{geplant.ziel ? ` nach ${geplant.ziel.name}` : ''}.</p>
				{:else}
				<label class="kt-feld">Name der neuen Gruppe
					<input bind:value={name} bind:this={namensfeld} maxlength="100" placeholder="z. B. {stamm.name} – Ost" />
				</label>

				<div class="kt-feld" role="group" aria-label="Ziel">
					<span>Ziel</span>
					<LocationSearch placeholder="Zieladresse suchen…" onSelect={zielSetzen} />
					{#if ziel}<small class="kt-ziel">✓ {ziel.label}</small>{/if}
				</div>
				{/if}

				<fieldset>
					<legend>Fahrzeuge <small>die in die neue Gruppe gehen</small></legend>
					<div class="kt-liste">
						{#each fahrzeuge as f (f.id)}
							<label class="kt-haken">
								<input type="checkbox" value={f.id} bind:group={gehen} onchange={vorschlagen} />
								<span>{f.name}{f.callsign ? ` (${f.callsign})` : ''}</span>
							</label>
						{/each}
					</div>
					{#if alleGehen}<p class="kt-fehlt">Mindestens ein Fahrzeug muss bleiben.</p>{/if}
				</fieldset>

				{#if wegpunkte.length && !geplant}
					<fieldset>
						<legend>Gemeinsame Wegpunkte <small>die auch zur Route der neuen Gruppe gehören</small></legend>
						<div class="kt-liste">
							{#each wegpunkte as w (w.id)}
								<label class="kt-haken">
									<input type="checkbox" value={w.id} bind:group={gemeinsam} onchange={() => (vonHand = true)} />
									<span>{w.name}</span>
								</label>
							{/each}
						</div>
						<p class="kt-hinweis">Vorausgewählt ist, was die gewählten Fahrzeuge schon hinter sich haben.</p>
					</fieldset>
				{/if}

				{#if !istAdmin}
					<p class="kt-hinweis">Steht der Konvoi auf einer Aktionsseite, muss ein Admin die neue Gruppe dort ergänzen.</p>
				{:else if seitenStand === 'laedt'}
					<p class="kt-hinweis" role="status">Aktionsseiten werden geladen …</p>
				{:else if seitenStand === 'fehler'}
					<p class="kt-fehlt">Die Aktionsseiten ließen sich nicht laden. Die Gruppe lässt sich später im Org-Admin ergänzen.</p>
				{:else if seiten.length}
					<fieldset>
						<legend>Aktionsseite</legend>
						{#each seiten as s (s.tracker_id)}
							<label class="kt-haken">
								<input type="checkbox" bind:checked={s.gewaehlt} disabled={!!s.gesperrt} />
								<span>Auf „{s.title}“ zeigen</span>
							</label>
							{#if s.gesperrt}
								<p class="kt-hinweis">{s.gesperrt}</p>
							{:else if s.gewaehlt}
								<div class="kt-seite">
									<label class="kt-feld">Anzeigename
										<input bind:value={s.display_name} maxlength="100" />
									</label>
									<label class="kt-feld">Zielname
										<input bind:value={s.zielname} oninput={() => angefasst.add(s.tracker_id)} maxlength="100" />
									</label>
									<label class="kt-feld kt-farbe">Farbe
										<input type="color" bind:value={s.farbe} />
									</label>
								</div>
								<p class="kt-hinweis">Anzeigename und Zielname sind öffentlich.</p>
							{/if}
						{/each}
					</fieldset>
				{/if}

				<p class="kt-hinweis">Der Fahrer-Link gilt für alle weiter.</p>
			</div>
			<footer class="kt-fuss">
				{#if fehler}<p class="kt-fehler" role="alert">{fehler}</p>{/if}
				<button type="button" onclick={onClose} disabled={laeuft}>Abbrechen</button>
				<button type="submit" class="kt-haupt" disabled={!bereit || laeuft} aria-busy={laeuft}>Teilen</button>
			</footer>
		</form>
	</div>
</div>
