<script lang="ts">
	/**
	 * Die Presse-Seite (Entwurf 2026-12-10, Teil 1): Beiträge einer Aktionsseite
	 * freigeben, ablehnen, Text ändern — mit nichts als dem Link. Kein Konto,
	 * keine Anmeldung: Eine 404 heißt „Link gilt nicht mehr" und führt nie zur
	 * Anmeldemaske. Das Token steht im Pfad, deshalb `noindex` und keine
	 * Herkunft in ausgehenden Aufrufen.
	 */
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import PresseFreigabe from '$lib/components/PresseFreigabe.svelte';
	import { ApiError } from '$lib/api/client';
	import { presseApi, type AktionsseiteBeitrag, type PresseSeite } from '$lib/api';

	const token = $derived(page.params.token!);
	const GESEHEN = 'presse-hinweise-gesehen';

	let seite = $state<PresseSeite | null>(null);
	let beitraege = $state<AktionsseiteBeitrag[]>([]);
	let ungueltig = $state(false);
	let fehler = $state('');
	let hinweiseOffen = $state(true);

	/** Bis die Liste da ist, gilt der Zähler der Seite. */
	let listeDa = $state(false);
	const wartend = $derived(
		listeDa ? beitraege.filter((b) => b.status === 'wartet').length : (seite?.wartend ?? 0)
	);

	async function seiteLaden() {
		fehler = '';
		try {
			seite = await presseApi.seite(token);
		} catch (e) {
			if (e instanceof ApiError && e.status === 404) ungueltig = true;
			else fehler = 'Die Seite konnte nicht geladen werden. Bitte später noch einmal versuchen.';
		}
	}

	/** Ein voller Konvoi kann nach jeder Entscheidung wieder Platz haben; das weiß nur der Server. */
	async function mitStand<T>(aufruf: Promise<T>): Promise<T> {
		const ergebnis = await aufruf;
		if (seite?.konvois.some((k) => k.voll)) {
			// Beiwerk: Scheitert es, bleibt der Hinweis stehen, die Entscheidung gilt.
			presseApi.seite(token).then((s) => (seite = s)).catch(() => {});
		}
		return ergebnis;
	}

	onMount(() => {
		// Beim ersten Besuch offen, danach zugeklappt — gemerkt wird schon das Öffnen.
		try {
			hinweiseOffen = localStorage.getItem(GESEHEN) !== '1';
			localStorage.setItem(GESEHEN, '1');
		} catch {
			/* Privater Modus: dann bleiben sie eben immer offen. */
		}
		seiteLaden();
	});

	/** Ein Fehler, den die Seite selbst zeigt: der Link wurde gesperrt, solange sie offen war. */
	function beiFehler(e: unknown): boolean {
		if (e instanceof ApiError && e.status === 404) {
			ungueltig = true;
			return true;
		}
		return false;
	}
</script>

<svelte:head>
	<title>{seite ? `${seite.title} · Presse` : 'Presse'}</title>
	<meta name="robots" content="noindex" />
	<meta name="referrer" content="no-referrer" />
</svelte:head>

<main class="presse-seite">
	{#if ungueltig}
		<p class="ungueltig" role="alert">Dieser Link gilt nicht mehr. Bitte bei der Organisation einen neuen holen.</p>
	{:else if fehler}
		<p class="ungueltig" role="alert">{fehler}</p>
		<button class="knopf" onclick={seiteLaden}>Noch einmal versuchen</button>
	{:else if seite}
		<header>
			<h1>{seite.title} · Presse</h1>
			<span class="wartend" class:auffaellig={wartend > 0} data-testid="presse-wartend">{wartend} warten</span>
		</header>

		<details class="hinweise" data-testid="pruefhinweise" bind:open={hinweiseOffen}>
			<summary>Vor dem Freigeben: kurze Prüfung</summary>
			<p>Ihr seid die letzte Stelle vor der Öffentlichkeit, und ihr wart nicht dabei.</p>
			<ul>
				<li><strong>Menschen im Bild</strong>: Dürften alle Erkennbaren einverstanden sein? Besonders Kinder bei der Übergabe, Grenzbeamte, Empfänger, Patienten.</li>
				<li><strong>Der Text verrät keinen Ort.</strong> Die Karte zeigt den Konvoi absichtlich verzögert und ungenau, parkende Fahrzeuge sogar versetzt. „Übernachtung am Autohof XY" oder „Wir stehen gerade in …" hebelt das aus. Lieber umformulieren.</li>
				<li><strong>Das Bild verrät keinen Ort, wo es nicht soll</strong>: Ortsschilder sind meist unkritisch, weil Fotos von einer Rast erst nach der Weiterfahrt erscheinen. Kritisch sind Adressen von Empfängern, Lagern, Unterkünften.</li>
				<li><strong>Papiere und Bildschirme</strong>: Ladelisten, Ausweise, Kennzeichen privater Fahrzeuge, Tablets mit Einsatzdaten.</li>
				<li><strong>Videos anhören</strong> („🔊 mit Ton"): Funk, Telefonate und Durchsagen verraten, was das Bild nicht zeigt.</li>
				<li><strong>„neues Gerät"</strong>: Von diesem Telefon wurde noch nichts freigegeben. Seine Bilder sind verdeckt, bis ihr sie antippt. Kommt von dort Unsinn, sperrt das Gerät.</li>
				<li><strong>Links</strong>: Kurz öffnen, ob der verlinkte Beitrag passt — er gehört nicht euch und kann sich ändern.</li>
			</ul>
		</details>

		{#each seite.konvois.filter((k) => k.voll) as k (k.id)}
			<p class="voll" data-testid="konvoi-voll">
				<strong>{k.display_name}</strong>: Viele Beiträge neuer Geräte warten. Bitte aufräumen.
			</p>
		{/each}

		<PresseFreigabe
			bind:beitraege
			ansicht="presse"
			laden={async () => {
				const liste = await presseApi.beitraege(token);
				listeDa = true;
				return liste;
			}}
			aendern={(id, a) => mitStand(presseApi.aendern(token, id, a))}
			streckeLaden={(id) => presseApi.strecke(token, id)}
			ortSetzen={(id, ort) => presseApi.ortSetzen(token, id, ort)}
			bildLoeschen={(id, photoId) => presseApi.bildLoeschen(token, id, photoId)}
			geraetSperren={(id) => mitStand(presseApi.geraetSperren(token, id))}
			bildUrl={(photoId, groesse) => presseApi.bildUrl(token, photoId, groesse)}
			videoUrl={(videoId) => presseApi.videoUrl(token, videoId)}
			konvois={seite.konvois}
			{beiFehler}
		/>
	{:else}
		<p class="hint">Lade…</p>
	{/if}
</main>

<style>
	.presse-seite { max-width: 44rem; margin: 0 auto; padding: 1rem; color: var(--text-1); }
	header { display: flex; align-items: baseline; justify-content: space-between; gap: .75rem; flex-wrap: wrap; border-bottom: 1px solid var(--border); padding-bottom: .5rem; }
	h1 { margin: 0; font-size: 1.25rem; overflow-wrap: anywhere; }
	.wartend { color: var(--text-muted); white-space: nowrap; }
	.auffaellig { color: var(--hinweis-gelb); font-weight: 700; }
	.voll { color: var(--hinweis-gelb); }
	.hinweise { margin: .75rem 0; padding: .5rem .75rem; border: 1px solid var(--border); border-radius: 8px; background: var(--surface-2); font-size: var(--text-sm); }
	.hinweise summary { cursor: pointer; font-weight: 600; min-height: 44px; display: flex; align-items: center; }
	.hinweise ul { margin: .25rem 0; padding-left: 1.2rem; }
	.hinweise li { margin: .3rem 0; }
	.ungueltig { margin: 2rem 0 1rem; padding: 1rem; border: 1px solid var(--border); border-radius: 8px; background: var(--surface-2); }
	.hint { color: var(--text-muted); }
	.knopf { min-height: 44px; padding: .5rem 1rem; border-radius: 8px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); font: inherit; cursor: pointer; }
</style>
