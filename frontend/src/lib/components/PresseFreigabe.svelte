<script lang="ts">
	/**
	 * Die Beitragsliste zum Freigeben — eine Komponente für zwei Orte: den
	 * Abschnitt „Fotos von unterwegs" im Org-Admin (mit Konto) und die
	 * Presse-Seite hinter dem Link (ohne Konto). Was sich unterscheidet, reichen
	 * die Aufrufer als Funktionen hinein: wie geladen und geändert wird und
	 * woher Bilder und Videos kommen. Die Regeln selbst — Verzögerung, Platz,
	 * „nie früher" — gelten im Backend, nicht hier.
	 *
	 * `ansicht="presse"`: für Telefone — alle Bilder eines Beitrags nebeneinander,
	 * große Knöpfe, ein Filter nach Konvoi, anfangs nur das, was wartet.
	 */
	import { geschuetztesBild } from '$lib/geschuetztesBild';
	import { onMount, untrack } from 'svelte';
	import OrtWaehlen from '$lib/foto/OrtWaehlen.svelte';
	import type { AktionsseiteBeitrag, BeitragAenderung, BeitragStrecke } from '$lib/api';

	const DIENSTNAME: Record<string, string> = {
		instagram: 'Instagram',
		youtube: 'YouTube',
		facebook: 'Facebook',
		tiktok: 'TikTok'
	};

	const QUELLE = { telegram: 'Telegram', whatsapp: 'WhatsApp', foto_link: 'Foto-Link' };

	const ORT_QUELLE = {
		gps: 'Ort aus GPS',
		aufnahme: 'Ort aus Aufnahmezeit',
		eingang: 'Ort aus Sendezeit, bitte prüfen',
		hand: 'Ort von Hand gesetzt',
		presse: 'Ort von der Presse gesetzt'
	};

	const STATUS_TEXT: Record<AktionsseiteBeitrag['status'], string> = {
		wartet: 'wartet auf Presse',
		freigegeben: 'in der Warteschlange',
		abgelehnt: 'abgelehnt',
		zurueckgezogen: 'zurückgezogen'
	};

	/** Eine Adresse sofort oder erst nach einem Abruf mit Anmeldung (`blob:`). */
	type Adresse = string | Promise<string>;

	let {
		laden,
		aendern,
		streckeLaden,
		ortSetzen,
		bildLoeschen,
		geraetSperren,
		geraetEntsperren,
		bildUrl,
		videoUrl,
		konvois,
		beitraege = $bindable([]),
		ansicht = 'admin',
		beiFehler
	}: {
		laden: () => Promise<AktionsseiteBeitrag[]>;
		aendern: (id: string, aenderung: BeitragAenderung) => Promise<AktionsseiteBeitrag>;
		streckeLaden: (id: string) => Promise<BeitragStrecke>;
		ortSetzen: (id: string, ort: { lat: number; lon: number }) => Promise<AktionsseiteBeitrag>;
		bildLoeschen: (id: string, photoId: string) => Promise<AktionsseiteBeitrag>;
		geraetSperren: (id: string) => Promise<void>;
		/** Fehlt bei der Presse: Entsperren kann nur der Org-Admin. */
		geraetEntsperren?: (id: string) => Promise<void>;
		bildUrl: (photoId: string, groesse: 'gross' | 'klein') => Adresse;
		videoUrl: (videoId: string) => Adresse;
		konvois: { id: string; display_name: string }[];
		/** Der Stand der Liste — der Aufrufer zählt daraus (auch zugeklappt). */
		beitraege?: AktionsseiteBeitrag[];
		ansicht?: 'admin' | 'presse';
		/** Gibt `true` zurück, wenn der Aufrufer den Fehler selbst zeigt (z. B. Link gesperrt). */
		beiFehler?: (e: unknown) => boolean;
	} = $props();

	const presse = $derived(ansicht === 'presse');

	let geladen = $state(false);
	let fehler = $state('');
	// Nur der Anfangswert: Die Ansicht wechselt nicht, solange die Liste steht.
	let filter = $state<'alle' | AktionsseiteBeitrag['status']>(untrack(() => (ansicht === 'presse' ? 'wartet' : 'alle')));
	let konvoiFilter = $state('alle');
	/** Eben bearbeitet: bleibt stehen, bis der Filter wechselt — sonst verschwänden Beitrag und Rückmeldung zugleich. */
	let behalten = $state<Record<string, true>>({});
	/** Bilder neuer Geräte, die jemand sehen wollte. */
	let aufgedeckt = $state<Record<string, true>>({});
	let textFuer = $state<string | null>(null);
	let textEntwurf = $state('');
	let terminFuer = $state<string | null>(null);
	let terminEntwurf = $state('');
	/** Beitrag, an dessen Bildern gerade ein ✕ steht. */
	let loeschenFuer = $state<string | null>(null);
	let karteFuer = $state.raw<{ id: string; strecke: BeitragStrecke } | null>(null);
	/** Beitrag, für den gerade etwas unterwegs ist: kein zweiter Tipp auf denselben Knopf. */
	let laeuft = $state<string | null>(null);

	/** Wird der Aufrufer neu laden lassen wollen (z. B. nach dem Trennen einer Gruppe). */
	export async function neu() {
		await ladeListe();
	}

	async function ladeListe() {
		try {
			beitraege = await laden();
			fehler = '';
		} catch (e) {
			if (!beiFehler?.(e)) fehler = e instanceof Error ? e.message : 'Laden fehlgeschlagen';
		} finally {
			geladen = true;
		}
	}

	onMount(ladeListe);

	async function merken(id: string, aufruf: () => Promise<AktionsseiteBeitrag>) {
		fehler = '';
		laeuft = id;
		try {
			const neuer = await aufruf();
			beitraege = beitraege.map((x) => (x.id === id ? neuer : x));
			behalten[id] = true;
			textFuer = null;
			terminFuer = null;
		} catch (e) {
			if (!beiFehler?.(e)) fehler = e instanceof Error ? e.message : 'Ändern fehlgeschlagen';
		} finally {
			laeuft = null;
		}
	}

	const aendernUndMerken = (b: AktionsseiteBeitrag, aenderung: BeitragAenderung) =>
		merken(b.id, () => aendern(b.id, aenderung));

	async function ortAendern(b: AktionsseiteBeitrag) {
		fehler = '';
		laeuft = b.id;
		try {
			const strecke = await streckeLaden(b.id);
			if (strecke.stellen.length || strecke.andere?.length) karteFuer = { id: b.id, strecke };
			else fehler = 'Vom Konvoi gibt es noch keine Strecke. Der Ort lässt sich erst danach ändern.';
		} catch (e) {
			if (!beiFehler?.(e)) fehler = e instanceof Error ? e.message : 'Strecke nicht geladen';
		} finally {
			laeuft = null;
		}
	}

	async function ortFertig(ort: { lat: number; lon: number } | null) {
		const id = karteFuer!.id;
		karteFuer = null;
		if (ort) await merken(id, () => ortSetzen(id, { lat: ort.lat, lon: ort.lon }));
	}

	async function bildWeg(b: AktionsseiteBeitrag, photoId: string, nr: number) {
		if (!confirm(`Foto ${nr} von ${b.photos.length} endgültig löschen?\n\nDie übrigen Fotos des Beitrags bleiben.`)) return;
		await merken(b.id, () => bildLoeschen(b.id, photoId));
		if ((beitraege.find((x) => x.id === b.id)?.photos.length ?? 0) < 2) loeschenFuer = null;
	}

	/**
	 * Niemand soll unvorbereitet ein Schockbild sehen. Verdeckt bleibt es auch
	 * nach dem Ablehnen — gerade dann —, bis das Gerät als bekannt gilt.
	 */
	const verdeckt = (b: AktionsseiteBeitrag, photoId: string) => !!b.neues_geraet && !aufgedeckt[photoId];

	/** Hinaus geht der ganze Beitrag, also auch das Bild, das keiner aufgedeckt hat. */
	async function freigeben(b: AktionsseiteBeitrag) {
		const n = b.photos.filter((f) => verdeckt(b, f.id)).length;
		if (n && !confirm(`${b.video ? 'Das Video ist' : n === 1 ? '1 Foto ist' : `${n} Fotos sind`} noch verdeckt.\n\nTrotzdem den ganzen Beitrag freigeben?`)) return;
		await aendernUndMerken(b, { aktion: 'frei' });
		// Damit ist das Gerät bekannt; das gilt auch für seine anderen Beiträge.
		if (b.neues_geraet && !fehler) await ladeListe();
	}

	async function geraetAendern(b: AktionsseiteBeitrag, aktion: (id: string) => Promise<void>, frage: string) {
		if (!confirm(frage)) return;
		fehler = '';
		try {
			await aktion(b.id);
			behalten[b.id] = true;
			await ladeListe();
		} catch (e) {
			if (beiFehler?.(e)) return;
			// Die Absage heißt meist, dass die Liste veraltet ist. Erst danach melden: Laden leert `fehler`.
			await ladeListe();
			fehler = e instanceof Error ? e.message : 'Ändern fehlgeschlagen';
		}
	}

	const sperren = (b: AktionsseiteBeitrag) =>
		geraetAendern(
			b,
			geraetSperren,
			'Dieses Gerät sperren?\n\nSeine wartenden Beiträge werden abgelehnt, neue kommen nicht mehr an. Andere Fahrer merken davon nichts.' +
				(geraetEntsperren ? '' : ' Aufheben kann das nur eure Organisation.')
		);

	const entsperren = (b: AktionsseiteBeitrag) =>
		geraetAendern(b, geraetEntsperren!, 'Dieses Gerät entsperren?\n\nEs kann wieder Fotos schicken. Abgelehntes bleibt abgelehnt.');

	function textBearbeiten(b: AktionsseiteBeitrag) {
		textFuer = b.id;
		textEntwurf = b.text_public ?? '';
	}

	/** `datetime-local` kennt keine Zeitzone — der Browser rechnet in seiner. */
	function terminSpeichern(b: AktionsseiteBeitrag) {
		const t = new Date(terminEntwurf);
		if (Number.isNaN(t.getTime())) return;
		aendernUndMerken(b, { not_before: t.toISOString() });
	}

	/**
	 * Vorschaubilder: Mit Konto holt der API-Client sie (ein `<img src>` schickte
	 * nur das Cookie, nicht `X-Org-Slug`, und das Backend wiese ab); hinter dem
	 * Presse-Link steht das Token im Pfad, die Adresse gilt unmittelbar.
	 */
	const geschuetzt = geschuetztesBild((id) => bildUrl(id, 'klein'));

	function dauer(sekunden: number): string {
		const s = Math.round(sekunden);
		return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
	}

	/** Das Fenster gleich öffnen — nach dem Laden ließe ein Popup-Blocker es nicht mehr zu. */
	async function oeffnen(holen: () => Adresse, fehlt: string) {
		const fenster = window.open('', '_blank');
		try {
			const url = await holen();
			if (fenster) fenster.location.href = url;
			else window.location.href = url;
		} catch (e) {
			fenster?.close();
			if (!beiFehler?.(e)) fehler = e instanceof Error ? e.message : fehlt;
		}
	}

	const videoOeffnen = (videoId: string) => oeffnen(() => videoUrl(videoId), 'Video nicht geladen');
	const grossOeffnen = (photoId: string) => oeffnen(() => bildUrl(photoId, 'gross'), 'Bild nicht geladen');

	const stehtBei = (b: AktionsseiteBeitrag) => b.gezeigt_bei ?? b.convoy_id;
	function konvoiName(b: AktionsseiteBeitrag): string {
		return konvois.find((k) => k.id === stehtBei(b))?.display_name ?? '?';
	}

	function zeit(iso: string): string {
		return new Date(iso).toLocaleString('de-DE', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
	}

	const gezeigt = $derived(
		beitraege.filter(
			(b) =>
				(konvoiFilter === 'alle' || stehtBei(b) === konvoiFilter) &&
				(filter === 'alle' || b.status === filter || behalten[b.id])
		)
	);

	function filterGewechselt() {
		behalten = {};
	}
</script>

<div class="freigabe" class:presse>
	<div class="filter-zeile">
		<label class="filter">
			{presse ? 'Status' : 'Zeigen'}
			<select bind:value={filter} onchange={filterGewechselt}>
				<option value="alle">alle</option>
				<option value="wartet">wartend</option>
				<option value="freigegeben">freigegeben</option>
				<option value="abgelehnt">abgelehnt</option>
				<option value="zurueckgezogen">zurückgezogen</option>
			</select>
		</label>
		{#if presse}
			<label class="filter">
				Konvoi
				<select bind:value={konvoiFilter} onchange={filterGewechselt}>
					<option value="alle">alle Konvois</option>
					{#each konvois as k (k.id)}
						<option value={k.id}>{k.display_name}</option>
					{/each}
				</select>
			</label>
		{/if}
	</div>
	{#if fehler}
		<p class="fehler" role="alert">{fehler}</p>
	{/if}
	<ul class="beitraege">
		{#each gezeigt as b (b.id)}
			<li data-testid="beitrag" data-status={b.status}>
				{#if b.link_url}
					<!-- Am Link ist das Bild die Vorschau des Dienstes, die mit hinausgeht. -->
					<a
						class="vorschau link"
						class:mit-bild={b.photos[0]}
						href={b.link_url}
						target="_blank"
						rel="noopener noreferrer nofollow"
						data-testid="beitrag-link"
						title={b.link_url}
					>
						{#if b.photos[0]}
							<img loading="lazy" use:geschuetzt={b.photos[0].id} alt="Vorschaubild von {DIENSTNAME[b.link_dienst ?? ''] ?? 'Link'}" />
						{:else}
							🔗
						{/if}
						<span>{DIENSTNAME[b.link_dienst ?? ''] ?? 'Link'}</span>
					</a>
				{:else if b.video && b.photos[0]}
					{@const zu = verdeckt(b, b.photos[0].id)}
					<!-- Das Video öffnet zum Anhören: der Ton geht mit hinaus. -->
					<button
						type="button"
						class="vorschau"
						title={zu ? 'Ansehen' : b.video.sound ? 'Video ansehen — mit Ton, vor dem Freigeben anhören' : 'Video ansehen'}
						data-testid="beitrag-video"
						aria-label={zu ? 'Verdeckt: Video von einem neuen Gerät. Zum Ansehen antippen.' : undefined}
						onclick={() => (zu ? (aufgedeckt[b.photos[0].id] = true) : videoOeffnen(b.video!.id))}
					>
						{#if zu}
							<span class="decke">Verdeckt<br />Ansehen</span>
						{:else}
							<img loading="lazy" use:geschuetzt={b.photos[0].id} alt={b.text_public ?? `Video von ${konvoiName(b)}`} />
							<span class="spielen" aria-hidden="true">▶</span>
						{/if}
						<span class="dauer">{dauer(b.video.seconds)}{b.video.sound ? ' · 🔊' : ''}</span>
					</button>
				{:else if (presse || b.quelle === 'foto_link' || loeschenFuer === b.id) && b.photos.length > 0}
					<!-- Aus dem Foto-Link auch im Org-Admin alle: Eine Karte in Telegram, die sie zeigte, gibt es dort nicht. -->
					<div class="bilder">
						{#each b.photos as f, i (f.id)}
							{@const wievielt = `Foto ${i + 1} von ${b.photos.length}`}
							{@const zu = verdeckt(b, f.id)}
							<!-- Ein Knopf für beides, damit der Fokus beim Aufdecken bleibt. -->
							<span class="platz">
							<button
								type="button"
								class="vorschau"
								title={zu ? 'Ansehen' : 'Groß ansehen'}
								aria-label={zu ? `Verdeckt: ${wievielt} von einem neuen Gerät. Zum Ansehen antippen.` : `${wievielt} groß ansehen${b.text_public ? `: ${b.text_public}` : ''}`}
								onclick={() => (zu ? (aufgedeckt[f.id] = true) : grossOeffnen(f.id))}
							>
								{#if zu}
									<span class="decke">Verdeckt<br />Ansehen</span>
								{:else}
									<img loading="lazy" use:geschuetzt={f.id} alt={b.text_public ?? `Foto von ${konvoiName(b)}`} />
								{/if}
							</button>
							{#if loeschenFuer === b.id}
								<button type="button" class="weg" aria-label={`${wievielt} löschen`} disabled={laeuft === b.id} onclick={() => bildWeg(b, f.id, i + 1)}>✕</button>
							{/if}
							</span>
						{/each}
					</div>
				{:else if b.photos[0]}
					<button
						type="button"
						class="vorschau"
						title="Groß ansehen"
						onclick={() => grossOeffnen(b.photos[0].id)}
					>
						<img
							loading="lazy"
							use:geschuetzt={b.photos[0].id}
							alt={b.text_public ?? `Foto von ${konvoiName(b)}`}
						/>
						{#if b.photos.length > 1}<span class="anzahl">{b.photos.length}</span>{/if}
					</button>
				{/if}
				<div class="inhalt">
					<p class="kopf">
						<strong>{konvoiName(b)}</strong> · {zeit(b.taken_at)}
						<span class="quelle {b.quelle ?? 'telegram'}" data-testid="quelle">{QUELLE[b.quelle ?? 'telegram']}</span>
						{#if b.geraet_gesperrt}
							<span class="quelle warnt">Gerät gesperrt</span>
						{:else if b.neues_geraet}
							<span class="quelle warnt">neues Gerät</span>
						{/if}
						{#if b.sender_name}<span class="hint">· von {b.sender_name}</span>{/if}
						<span class="status {b.status}">
							{b.status === 'freigegeben' && b.public_since ? `öffentlich seit ${zeit(b.public_since)}` : STATUS_TEXT[b.status]}
						</span>
						{#if b.geprueft_von && b.status !== 'wartet'}
							<span class="hint" data-testid="geprueft-von">geprüft von {b.geprueft_von}</span>
						{/if}
					</p>
					{#if b.ort_quelle}
						<p class="hint" class:pruefen={b.ort_quelle === 'eingang'} data-testid="ort-quelle">{ORT_QUELLE[b.ort_quelle]}</p>
					{/if}
					{#if textFuer === b.id}
						<form class="text-form" onsubmit={(e) => { e.preventDefault(); aendernUndMerken(b, { text_public: textEntwurf.trim() || null }); }}>
							<textarea bind:value={textEntwurf} maxlength="500" rows="2" aria-label="Öffentlicher Text"></textarea>
							<span class="knoepfe">
								<button class="btn-small" type="submit">Text speichern</button>
								<button class="btn-small" type="button" onclick={() => (textFuer = null)}>Abbrechen</button>
							</span>
						</form>
					{:else}
						<p class="text">{b.text_public ? `„${b.text_public}"` : '(ohne Text)'}</p>
						{#if b.text_raw && b.text_raw !== b.text_public}
							<p class="hint">{b.quelle === 'foto_link' ? 'geschickt' : `in ${QUELLE[b.quelle ?? 'telegram']}`}: „{b.text_raw}"</p>
						{/if}
					{/if}
					{#if b.not_before && !b.public_since}
						<p class="hint" data-testid="termin">⏰ frühestens {zeit(b.not_before)} (Termin der Presse)</p>
					{/if}
					{#if terminFuer === b.id}
						<form class="text-form" onsubmit={(e) => { e.preventDefault(); terminSpeichern(b); }}>
							<input type="datetime-local" bind:value={terminEntwurf} aria-label="Erst ab" required />
							<span class="knoepfe">
								<button class="btn-small" type="submit">Termin speichern</button>
								{#if b.not_before}
									<button class="btn-small" type="button" onclick={() => aendernUndMerken(b, { not_before: null })}>Termin entfernen</button>
								{/if}
								<button class="btn-small" type="button" onclick={() => (terminFuer = null)}>Abbrechen</button>
							</span>
							<span class="hint">Später, nie früher: eine Zeit vor der Verzögerung gilt nicht.</span>
						</form>
					{/if}
					<span class="knoepfe">
						{#if b.status === 'wartet'}
							<button class="btn-small" onclick={() => freigeben(b)}>Freigeben</button>
							<button class="btn-small" onclick={() => textBearbeiten(b)}>Text ändern</button>
							<button class="btn-small" onclick={() => { terminFuer = b.id; terminEntwurf = ''; }}>Erst ab …</button>
							<button class="btn-small" onclick={() => aendernUndMerken(b, { aktion: 'ablehnen' })}>Ablehnen</button>
						{:else if b.status === 'freigegeben'}
							<button class="btn-small" onclick={() => textBearbeiten(b)}>Text ändern</button>
							{#if !b.public_since}
								<button class="btn-small" onclick={() => { terminFuer = b.id; terminEntwurf = ''; }}>Erst ab …</button>
							{/if}
							<button class="btn-small" onclick={() => aendernUndMerken(b, { aktion: 'zurueck' })}>Zurückziehen</button>
						{:else}
							<button class="btn-small" onclick={() => freigeben(b)}>Doch freigeben</button>
						{/if}
						{#if b.status === 'wartet' || b.status === 'freigegeben'}
							<button class="btn-small" disabled={laeuft === b.id} onclick={() => ortAendern(b)}>Ort ändern</button>
						{/if}
						{#if b.photos.length > 1 && !b.video && !b.link_url}
							<button class="btn-small" aria-pressed={loeschenFuer === b.id} onclick={() => (loeschenFuer = loeschenFuer === b.id ? null : b.id)}>
								{loeschenFuer === b.id ? 'Fertig' : 'Bilder löschen …'}
							</button>
						{/if}
						{#if b.quelle === 'foto_link' && !b.geraet_gesperrt}
							<button class="btn-small" onclick={() => sperren(b)}>Gerät sperren</button>
						{:else if b.geraet_gesperrt && geraetEntsperren}
							<button class="btn-small" onclick={() => entsperren(b)}>Gerät entsperren</button>
						{/if}
					</span>
				</div>
			</li>
		{:else}
			{#if geladen}
				<li class="hint">Keine Beiträge{filter !== 'alle' || konvoiFilter !== 'alle' ? ' mit diesem Status' : ''}.</li>
			{:else}
				<li class="hint">Lade…</li>
			{/if}
		{/each}
	</ul>
</div>
{#if karteFuer}
	{@const { strecke } = karteFuer}
	<OrtWaehlen
		start={strecke.aktuell && { lat: strecke.aktuell[1], lon: strecke.aktuell[0] }}
		{strecke}
		fertig={ortFertig}
	/>
{/if}

<style>
	.hint { color: var(--text-muted); font-size: var(--text-sm); margin: .25rem 0; }
	.fehler { color: var(--hinweis-rot); font-size: var(--text-sm); }
	.btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-2); cursor: pointer; }
	.filter-zeile { display: flex; flex-wrap: wrap; gap: .5rem; }
	.filter { display: inline-flex; align-items: center; gap: .4rem; font-size: var(--text-sm); color: var(--text-2); }
	.filter select { padding: .2rem .4rem; border: 1px solid var(--border); border-radius: 4px; background: var(--surface-2); color: var(--text-1); }
	.beitraege { list-style: none; margin: .5rem 0; padding: 0; }
	.beitraege li { display: flex; gap: .75rem; padding: .5rem 0; border-top: 1px solid var(--border); }
	.beitraege li:first-child { border-top: none; }
	.platz { position: relative; flex: 0 0 auto; display: inline-flex; }
	.weg { position: absolute; top: 2px; right: 2px; width: 2rem; height: 2rem; padding: 0; border: 2px solid #fff; border-radius: 50%; background: #b71c1c; color: #fff; font-weight: 700; line-height: 1; cursor: pointer; }
	.vorschau { position: relative; flex: 0 0 auto; padding: 0; border: 0; background: none; cursor: pointer; }
	.vorschau img:not([src]), .vorschau :global(img.fehlt) { visibility: hidden; }
	.vorschau.link { width: 4.5rem; height: 4.5rem; box-sizing: border-box; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: .1rem; border-radius: 4px; border: 1px solid var(--border); background: var(--surface-2); font-size: 1.3rem; text-decoration: none; color: var(--text-1); }
	.vorschau.link span { font-size: var(--text-xs); }
	.vorschau.link.mit-bild { padding: 0; overflow: hidden; border: 0; }
	.vorschau.link.mit-bild span { position: absolute; left: 0; right: 0; bottom: 0; padding: .05rem 0; text-align: center; background: rgba(0, 0, 0, .6); color: #fff; border-radius: 0 0 4px 4px; }
	.vorschau img { width: 4.5rem; height: 4.5rem; object-fit: cover; border-radius: 4px; border: 1px solid var(--border); background: var(--surface-2); display: block; }
	.bilder { display: flex; flex-wrap: wrap; gap: .3rem; flex: 0 1 auto; max-width: 14.5rem; }
	.decke { width: 4.5rem; height: 4.5rem; box-sizing: border-box; display: flex; align-items: center; justify-content: center; text-align: center; border-radius: 4px; border: 1px dashed var(--text-muted); background: var(--surface-2); color: var(--text-2); font-size: var(--text-xs); line-height: 1.5; }
	.spielen { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; color: #fff; font-size: 1.4rem; text-shadow: 0 1px 3px rgba(0, 0, 0, .7); }
	.dauer { position: absolute; left: 0; right: 0; bottom: 0; text-align: center; font-size: var(--text-xs); color: #fff; background: rgba(0, 0, 0, .6); border-radius: 0 0 4px 4px; }
	.anzahl { position: absolute; top: -.35rem; right: -.35rem; background: var(--color-primary); color: #fff; font-size: var(--text-xs); font-weight: 700; border-radius: 999px; padding: 0 .35rem; }
	.inhalt { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; gap: .2rem; }
	.quelle, .status { display: inline-block; }
	.kopf, .text { margin: 0; overflow-wrap: anywhere; }
	.quelle { margin-left: .25rem; font-size: var(--text-xs); padding: .05rem .4rem; border-radius: 4px; border: 1px solid var(--border); color: var(--text-muted, inherit); }
	.quelle.warnt { border-color: var(--hinweis-gelb); color: var(--hinweis-gelb); }
	.hint.pruefen { color: var(--hinweis-gelb); }
	.status { margin-left: .25rem; font-size: var(--text-xs); padding: .05rem .4rem; border-radius: 999px; border: 1px solid var(--border); }
	.status.wartet { border-color: #d4a017; color: var(--hinweis-gelb); }
	.status.freigegeben { border-color: #2e7d32; color: var(--hinweis-gruen); }
	.text-form { display: flex; flex-direction: column; gap: .3rem; }
	.text-form input { padding: .3rem .5rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font: inherit; width: fit-content; }
	.text-form textarea { padding: .4rem .5rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font: inherit; }
	.knoepfe { display: flex; gap: .3rem; flex-wrap: wrap; }

	/* Org-Admin am Telefon: Da bleibt neben zwei Bildern kein Platz für den Text. */
	@media (max-width: 560px) {
		.freigabe:not(.presse) li:has(.bilder > :nth-child(2)) { flex-wrap: wrap; }
		.freigabe:not(.presse) .bilder:has(> :nth-child(2)) { flex-basis: 100%; max-width: none; }
	}

	/* Presse am Telefon: eine Spalte, Bilder groß genug zum Beurteilen, Knöpfe zum Treffen mit dem Daumen. */
	.presse .beitraege li { flex-direction: column; gap: .6rem; padding: .9rem 0; }
	.presse .bilder { flex-wrap: nowrap; max-width: none; gap: .4rem; overflow-x: auto; }
	.presse .decke { font-size: var(--text-sm); }
	.presse .vorschau img, .presse .decke, .presse .vorschau.link { width: 7rem; height: 7rem; }
	.presse .filter, .presse .hint, .presse .text, .presse .kopf { font-size: var(--text-base, 1rem); }
	.presse .filter select { min-height: 44px; font-size: 1rem; }
	.presse .weg { width: 44px; height: 44px; font-size: 1.1rem; }
	.presse .btn-small { min-height: 44px; padding: .5rem 1rem; font-size: 1rem; border-radius: 8px; }
	.presse .knoepfe { gap: .5rem; }
	.presse .text-form textarea { font-size: 1rem; }
	.presse .text-form input { min-height: 44px; font-size: 1rem; }
</style>
