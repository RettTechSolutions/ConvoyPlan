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
	import { onMount, untrack } from 'svelte';
	import type { AktionsseiteBeitrag, BeitragAenderung } from '$lib/api';

	const DIENSTNAME: Record<string, string> = {
		instagram: 'Instagram',
		youtube: 'YouTube',
		facebook: 'Facebook',
		tiktok: 'TikTok'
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
		bildUrl,
		videoUrl,
		konvois,
		beitraege = $bindable([]),
		ansicht = 'admin',
		beiFehler
	}: {
		laden: () => Promise<AktionsseiteBeitrag[]>;
		aendern: (id: string, aenderung: BeitragAenderung) => Promise<AktionsseiteBeitrag>;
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
	let textFuer = $state<string | null>(null);
	let textEntwurf = $state('');
	let terminFuer = $state<string | null>(null);
	let terminEntwurf = $state('');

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

	async function aendernUndMerken(b: AktionsseiteBeitrag, aenderung: BeitragAenderung) {
		fehler = '';
		try {
			const neuer = await aendern(b.id, aenderung);
			beitraege = beitraege.map((x) => (x.id === b.id ? neuer : x));
			behalten[b.id] = true;
			textFuer = null;
			terminFuer = null;
		} catch (e) {
			if (!beiFehler?.(e)) fehler = e instanceof Error ? e.message : 'Ändern fehlgeschlagen';
		}
	}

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
	function geschuetzt(img: HTMLImageElement, photoId: string) {
		let url: string | null = null;
		let aktiv = true;
		const freigeben = (u: string | null) => {
			if (u?.startsWith('blob:')) URL.revokeObjectURL(u);
		};
		async function ladeBild(id: string) {
			try {
				const neuUrl = await bildUrl(id, 'klein');
				if (!aktiv) return freigeben(neuUrl);
				freigeben(url);
				url = neuUrl;
				img.classList.remove('fehlt');
				img.src = neuUrl;
			} catch {
				img.classList.add('fehlt');
			}
		}
		ladeBild(photoId);
		return {
			update: ladeBild,
			destroy() {
				aktiv = false;
				freigeben(url);
			}
		};
	}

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

	function konvoiName(id: string): string {
		return konvois.find((k) => k.id === id)?.display_name ?? '?';
	}

	function zeit(iso: string): string {
		return new Date(iso).toLocaleString('de-DE', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
	}

	const gezeigt = $derived(
		beitraege.filter(
			(b) =>
				(konvoiFilter === 'alle' || b.convoy_id === konvoiFilter) &&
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
					<!-- Das Video öffnet zum Anhören: der Ton geht mit hinaus. -->
					<button
						type="button"
						class="vorschau"
						title={b.video.sound ? 'Video ansehen — mit Ton, vor dem Freigeben anhören' : 'Video ansehen'}
						data-testid="beitrag-video"
						onclick={() => videoOeffnen(b.video!.id)}
					>
						<img loading="lazy" use:geschuetzt={b.photos[0].id} alt={b.text_public ?? `Video von ${konvoiName(b.convoy_id)}`} />
						<span class="spielen" aria-hidden="true">▶</span>
						<span class="dauer">{dauer(b.video.seconds)}{b.video.sound ? ' · 🔊' : ''}</span>
					</button>
				{:else if presse && b.photos.length > 0}
					<div class="bilder">
						{#each b.photos as f (f.id)}
							<button type="button" class="vorschau" title="Groß ansehen" onclick={() => grossOeffnen(f.id)}>
								<img loading="lazy" use:geschuetzt={f.id} alt={b.text_public ?? `Foto von ${konvoiName(b.convoy_id)}`} />
							</button>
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
							alt={b.text_public ?? `Foto von ${konvoiName(b.convoy_id)}`}
						/>
						{#if b.photos.length > 1}<span class="anzahl">{b.photos.length}</span>{/if}
					</button>
				{/if}
				<div class="inhalt">
					<p class="kopf">
						<strong>{konvoiName(b.convoy_id)}</strong> · {zeit(b.taken_at)}
						<span class="quelle {b.quelle ?? 'telegram'}" data-testid="quelle">{b.quelle === 'whatsapp' ? 'WhatsApp' : 'Telegram'}</span>
						{#if b.sender_name}<span class="hint">· von {b.sender_name}</span>{/if}
						<span class="status {b.status}">
							{b.status === 'freigegeben' && b.public_since ? `öffentlich seit ${zeit(b.public_since)}` : STATUS_TEXT[b.status]}
						</span>
						{#if b.geprueft_von && b.status !== 'wartet'}
							<span class="hint" data-testid="geprueft-von">geprüft von {b.geprueft_von}</span>
						{/if}
					</p>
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
							<p class="hint">in Telegram: „{b.text_raw}"</p>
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
							<button class="btn-small" onclick={() => aendernUndMerken(b, { aktion: 'frei' })}>Freigeben</button>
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
							<button class="btn-small" onclick={() => aendernUndMerken(b, { aktion: 'frei' })}>Doch freigeben</button>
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
	.vorschau { position: relative; flex: 0 0 auto; padding: 0; border: 0; background: none; cursor: pointer; }
	.vorschau img:not([src]), .vorschau :global(img.fehlt) { visibility: hidden; }
	.vorschau.link { width: 4.5rem; height: 4.5rem; box-sizing: border-box; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: .1rem; border-radius: 4px; border: 1px solid var(--border); background: var(--surface-2); font-size: 1.3rem; text-decoration: none; color: var(--text-1); }
	.vorschau.link span { font-size: var(--text-xs); }
	.vorschau.link.mit-bild { padding: 0; overflow: hidden; border: 0; }
	.vorschau.link.mit-bild span { position: absolute; left: 0; right: 0; bottom: 0; padding: .05rem 0; text-align: center; background: rgba(0, 0, 0, .6); color: #fff; border-radius: 0 0 4px 4px; }
	.vorschau img { width: 4.5rem; height: 4.5rem; object-fit: cover; border-radius: 4px; border: 1px solid var(--border); background: var(--surface-2); display: block; }
	.spielen { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; color: #fff; font-size: 1.4rem; text-shadow: 0 1px 3px rgba(0, 0, 0, .7); }
	.dauer { position: absolute; left: 0; right: 0; bottom: 0; text-align: center; font-size: var(--text-xs); color: #fff; background: rgba(0, 0, 0, .6); border-radius: 0 0 4px 4px; }
	.anzahl { position: absolute; top: -.35rem; right: -.35rem; background: var(--color-primary); color: #fff; font-size: var(--text-xs); font-weight: 700; border-radius: 999px; padding: 0 .35rem; }
	.inhalt { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; gap: .2rem; }
	.kopf, .text { margin: 0; overflow-wrap: anywhere; }
	.quelle { margin-left: .25rem; font-size: var(--text-xs); padding: .05rem .4rem; border-radius: 4px; border: 1px solid var(--border); color: var(--text-muted, inherit); }
	.status { margin-left: .25rem; font-size: var(--text-xs); padding: .05rem .4rem; border-radius: 999px; border: 1px solid var(--border); }
	.status.wartet { border-color: #d4a017; color: var(--hinweis-gelb); }
	.status.freigegeben { border-color: #2e7d32; color: var(--hinweis-gruen); }
	.text-form { display: flex; flex-direction: column; gap: .3rem; }
	.text-form input { padding: .3rem .5rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font: inherit; width: fit-content; }
	.text-form textarea { padding: .4rem .5rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font: inherit; }
	.knoepfe { display: flex; gap: .3rem; flex-wrap: wrap; }

	/* Presse am Telefon: eine Spalte, Bilder groß genug zum Beurteilen, Knöpfe zum Treffen mit dem Daumen. */
	.presse .beitraege li { flex-direction: column; gap: .6rem; padding: .9rem 0; }
	.presse .bilder { display: flex; gap: .4rem; overflow-x: auto; }
	.presse .vorschau img, .presse .vorschau.link { width: 7rem; height: 7rem; }
	.presse .filter, .presse .hint, .presse .text, .presse .kopf { font-size: var(--text-base, 1rem); }
	.presse .filter select { min-height: 44px; font-size: 1rem; }
	.presse .btn-small { min-height: 44px; padding: .5rem 1rem; font-size: 1rem; border-radius: 8px; }
	.presse .knoepfe { gap: .5rem; }
	.presse .text-form textarea { font-size: 1rem; }
	.presse .text-form input { min-height: 44px; font-size: 1rem; }
</style>
