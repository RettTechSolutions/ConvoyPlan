<script lang="ts">
	/**
	 * Presse-Links einer Aktionsseite (Entwurf 2026-12-10, Teil 1): Wer den Link
	 * hat, gibt Beiträge frei — ohne Konto, nur mit diesem Token im Pfad. Darum
	 * steht der Link genau einmal da, direkt nach dem Anlegen (wie das
	 * Abruf-Token), mit QR-Code zum Abfotografieren; danach kennt ihn nur noch
	 * der, dem er gegeben wurde. Gesperrt wird sofort.
	 *
	 * Die Adressen für den E-Mail-Hinweis brauchen den SMTP-Versand der Instanz.
	 * Ob er eingerichtet ist, erfährt ein Org-Admin hier nirgends — also steht
	 * das Feld immer da, und die Absage des Servers wird angezeigt.
	 */
	import { onMount } from 'svelte';
	import QrShare from '$lib/components/QrShare.svelte';
	import { aktionsseitenApi, type PresseLink, type PresseLinkNeu } from '$lib/api';

	let { seiteId }: { seiteId: string } = $props();

	let links = $state<PresseLink[]>([]);
	let geladen = $state(false);
	let fehler = $state('');
	let formOffen = $state(false);
	let name = $state('');
	let tage = $state('');
	let adressen = $state('');
	let sendet = $state(false);
	/** Nur hier, nur bis „Fertig": der Klartext-Link. */
	let neu = $state<PresseLinkNeu | null>(null);
	let kopiert = $state(false);

	async function ladeLinks() {
		try {
			links = await aktionsseitenApi.presseLinks(seiteId);
		} catch (e) {
			fehler = e instanceof Error ? e.message : 'Laden fehlgeschlagen';
		} finally {
			geladen = true;
		}
	}

	onMount(ladeLinks);

	function formOeffnen() {
		name = '';
		tage = '';
		adressen = '';
		fehler = '';
		formOffen = true;
	}

	async function anlegen(e: Event) {
		e.preventDefault();
		fehler = '';
		sendet = true;
		try {
			const emails = adressen.split(/[\s,;]+/).filter(Boolean);
			const expires_at = tage ? new Date(Date.now() + Number(tage) * 86_400_000).toISOString() : null;
			neu = await aktionsseitenApi.presseLinkAnlegen(seiteId, { name: name.trim(), expires_at, emails });
			kopiert = false;
			formOffen = false;
			await ladeLinks();
		} catch (err) {
			fehler = err instanceof Error ? err.message : 'Anlegen fehlgeschlagen';
		} finally {
			sendet = false;
		}
	}

	async function sperren(l: PresseLink) {
		if (!confirm(`Link „${l.name}" sperren?\n\nWirkt sofort: Wer ihn hat, kommt nicht mehr hinein.`)) return;
		fehler = '';
		try {
			await aktionsseitenApi.presseLinkSperren(seiteId, l.id);
			await ladeLinks();
		} catch (err) {
			fehler = err instanceof Error ? err.message : 'Sperren fehlgeschlagen';
		}
	}

	async function kopieren(text: string) {
		try {
			await navigator.clipboard.writeText(text);
			kopiert = true;
		} catch {
			/* Markieren geht auch von Hand (user-select: all). */
		}
	}

	function tag(iso: string): string {
		return new Date(iso).toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric' });
	}

	function zustand(l: PresseLink): string {
		if (l.revoked_at) return `gesperrt am ${tag(l.revoked_at)}`;
		if (!l.gueltig) return `abgelaufen am ${tag(l.expires_at)}`;
		return `gültig bis ${tag(l.expires_at)}`;
	}
</script>

<div class="presse-links" data-testid="presse-links">
	<p class="hint">
		Die Presse gibt Beiträge im Browser frei, ohne Konto. Je Empfänger ein eigener Link, damit sich einzelne sperren lassen.
	</p>
	<p class="hint">
		<strong>Wer den Link hat, sieht, wo die Konvois gerade sind:</strong> „Ort ändern“ zeigt die gefahrenen Strecken bis jetzt.
	</p>

	{#if neu}
		<div class="neu" data-testid="presse-link-neu">
			<p><strong>Link für „{neu.name}"</strong> — nur jetzt sichtbar. Danach kennt ihn nur, wer ihn bekommen hat.</p>
			<div class="neu-raster">
				<QrShare
					url={neu.link}
					filename="presse-link"
					printTitle="Presse-Link — {neu.name}"
					printNote="Wer diesen Code hat, kann Beiträge freigeben. Nicht weitergeben."
					size={160}
				/>
				<div class="neu-info">
					<code class="code" data-testid="presse-link-url">{neu.link}</code>
					<span class="knoepfe">
						<button class="btn-small" type="button" onclick={() => kopieren(neu!.link)}>Link kopieren</button>
						{#if kopiert}<span class="hint">Kopiert.</span>{/if}
					</span>
					<button class="btn-small" type="button" onclick={() => (neu = null)}>Fertig</button>
				</div>
			</div>
		</div>
	{/if}

	<ul class="liste">
		{#each links as l (l.id)}
			<li data-testid="presse-link-zeile" class:ungueltig={!l.gueltig}>
				<span><strong>{l.name}</strong></span>
				<span class="hint">{zustand(l)}</span>
				{#if l.emails.length}<span class="hint">Hinweis an {l.emails.join(', ')}</span>{/if}
				{#if l.gueltig}
					<button class="btn-small" onclick={() => sperren(l)}>Sperren</button>
				{/if}
			</li>
		{:else}
			{#if geladen}<li class="hint">Noch kein Link.</li>{/if}
		{/each}
	</ul>

	{#if fehler}
		<p class="fehler" role="alert">{fehler}</p>
	{/if}

	{#if formOffen}
		<form class="form" onsubmit={anlegen}>
			<label>
				Name
				<input bind:value={name} maxlength="80" required placeholder="z. B. Pressestelle Kreisverband" />
			</label>
			<label>
				Gültig
				<select bind:value={tage}>
					<option value="">so lange wie erlaubt</option>
					<option value="1">1 Tag</option>
					<option value="7">7 Tage</option>
					<option value="30">30 Tage</option>
				</select>
			</label>
			<label>
				Adressen für den Hinweis
				<textarea bind:value={adressen} rows="2" placeholder="optional, bis zu 5, durch Komma getrennt"></textarea>
				<span class="hint">Eine Mail, wenn Beiträge warten — ohne den Link. Braucht den eingerichteten E-Mail-Versand (SMTP) der Instanz.</span>
			</label>
			<span class="knoepfe">
				<button class="btn-small" type="submit" disabled={sendet || !name.trim()}>Link anlegen</button>
				<button class="btn-small" type="button" onclick={() => (formOffen = false)}>Abbrechen</button>
			</span>
		</form>
	{:else}
		<button class="btn-small" type="button" onclick={formOeffnen}>Neuer Link</button>
	{/if}
</div>

<style>
	.hint { color: var(--text-muted); font-size: var(--text-sm); margin: .25rem 0; }
	.fehler { color: var(--hinweis-rot); font-size: var(--text-sm); }
	.liste { list-style: none; margin: .25rem 0; padding: 0; }
	.liste li { display: flex; align-items: center; gap: .5rem; padding: .25rem 0; flex-wrap: wrap; border-top: 1px solid var(--border); }
	.liste li:first-child { border-top: none; }
	.ungueltig strong { text-decoration: line-through; color: var(--text-muted); }
	.code { font-size: var(--text-sm); padding: .1rem .4rem; background: var(--surface-2); border: 1px solid var(--border); border-radius: 4px; user-select: all; word-break: break-all; }
	.btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-2); cursor: pointer; }
	.btn-small:disabled { opacity: .5; cursor: not-allowed; }
	.neu { margin: .5rem 0; padding: .6rem; border: 1px solid #d4a017; border-radius: 6px; }
	.neu p { margin: 0 0 .5rem; }
	.neu-raster { display: flex; gap: 1rem; flex-wrap: wrap; align-items: flex-start; }
	.neu-info { display: flex; flex-direction: column; gap: .4rem; min-width: 0; flex: 1 1 14rem; }
	.knoepfe { display: flex; gap: .3rem; flex-wrap: wrap; align-items: center; }
	.form { display: flex; flex-direction: column; gap: .5rem; margin-top: .5rem; max-width: 28rem; }
	.form label { display: flex; flex-direction: column; gap: .2rem; font-size: var(--text-sm); color: var(--text-2); }
	.form input, .form select, .form textarea { padding: .3rem .5rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font: inherit; }
</style>
