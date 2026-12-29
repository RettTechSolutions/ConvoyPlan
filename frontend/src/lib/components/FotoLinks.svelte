<script lang="ts">
	/**
	 * Foto-Links einer Aktionsseite, je Konvoi (Entwurf 2026-12-25): Wer den
	 * QR-Code scannt, lädt Fotos hoch — ohne App und ohne Konto. Der Link steht
	 * nur nach dem Anlegen da und liegt nur im Speicher dieser Komponente; mit
	 * „Fertig", beim Zuklappen und beim Reiterwechsel ist er weg. Verloren heißt:
	 * ersetzen.
	 *
	 * Der Ausdruck hängt im Fahrzeug. Er nennt deshalb nur, was ohnehin öffentlich
	 * ist, und auch nicht den Namen des Links: Den tippt der Admin für sich.
	 */
	import { onMount } from 'svelte';
	import QrShare from '$lib/components/QrShare.svelte';
	import { aktionsseitenApi, type FotoLink, type FotoLinkNeu } from '$lib/api';

	let {
		seiteId,
		seitenTitel,
		konvois,
		beiErsetzt
	}: {
		seiteId: string;
		seitenTitel: string;
		konvois: { id: string; display_name: string }[];
		/** Dabei können wartende Beiträge abgelehnt worden sein. */
		beiErsetzt?: () => void;
	} = $props();

	let links = $state<FotoLink[]>([]);
	let geladen = $state(false);
	let fehler = $state('');
	/** Getrennt von `fehler`: Ein gelungenes Laden erledigt nur den Ladefehler, nicht eine Absage. */
	let ladeFehler = $state('');
	let sendet = $state(false);
	let namen = $state<Record<string, string>>({});
	/** Die einzige Stelle mit Klartext-Links, je Link bis „Fertig". */
	let neue = $state<FotoLinkNeu[]>([]);
	let kopiert = $state<string | null>(null);
	let ersetzenFuer = $state<string | null>(null);
	let wartendeAblehnen = $state(false);

	/** Nur die jüngste Abfrage zählt; eine überholte kennt den neuen Link noch nicht. */
	let ladung = 0;

	/** Zahlen und Zustand neu holen, etwa nachdem unten ein Beitrag entschieden wurde. */
	export async function neu() {
		const nr = ++ladung;
		try {
			const liste = await aktionsseitenApi.fotoLinks(seiteId);
			if (nr !== ladung) return;
			links = liste;
			// Sonst ließe sich der QR-Code eines anderswo gesperrten Links noch drucken.
			neue = neue.filter((n) => liste.some((l) => l.id === n.id && l.gueltig));
			ladeFehler = '';
			geladen = true;
		} catch (e) {
			if (nr === ladung) ladeFehler = e instanceof Error ? e.message : 'Laden fehlgeschlagen';
		}
	}

	onMount(neu);

	const fertig = (id: string) => (neue = neue.filter((n) => n.id !== id));

	/** Neu geladen wird auch nach einer Absage: Meist hat jemand anders den Link inzwischen gesperrt. */
	async function ausfuehren(aktion: () => Promise<void>, fehlt: string) {
		fehler = '';
		sendet = true;
		let meldung = '';
		try {
			await aktion();
		} catch (e) {
			meldung = e instanceof Error ? e.message : fehlt;
		}
		await neu();
		if (meldung) fehler = meldung;
		sendet = false;
	}

	function anlegen(e: Event, konvoiId: string) {
		e.preventDefault();
		return ausfuehren(async () => {
			const name = namen[konvoiId]?.trim() || null;
			const neuer = await aktionsseitenApi.fotoLinkAnlegen(seiteId, { convoy_id: konvoiId, name });
			neue = [...neue, neuer];
			namen[konvoiId] = '';
		}, 'Anlegen fehlgeschlagen');
	}

	function sperren(l: FotoLink) {
		if (
			!confirm(
				`Foto-Link „${l.name}" sperren?\n\nWirkt sofort: Wer den QR-Code hat, kann keine Fotos mehr schicken. Schon geschickte Beiträge bleiben.`
			)
		)
			return;
		return ausfuehren(async () => {
			await aktionsseitenApi.fotoLinkSperren(seiteId, l.id);
			fertig(l.id);
		}, 'Sperren fehlgeschlagen');
	}

	function ersetzenFragen(l: FotoLink) {
		wartendeAblehnen = false;
		ersetzenFuer = l.id;
	}

	function ersetzen(e: Event, l: FotoLink) {
		e.preventDefault();
		return ausfuehren(async () => {
			ersetzenFuer = null;
			const neuer = await aktionsseitenApi.fotoLinkErsetzen(seiteId, l.id, wartendeAblehnen);
			neue = [...neue.filter((n) => n.id !== l.id), neuer];
			if (wartendeAblehnen) beiErsetzt?.();
		}, 'Ersetzen fehlgeschlagen');
	}

	async function kopieren(l: FotoLinkNeu) {
		try {
			await navigator.clipboard.writeText(l.link);
			kopiert = l.id;
		} catch {
			/* Markieren geht auch von Hand (user-select: all). */
		}
	}

	function tag(iso: string): string {
		return new Date(iso).toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric' });
	}

	function zustand(l: FotoLink): string {
		if (l.revoked_at) return `gesperrt am ${tag(l.revoked_at)}`;
		if (!l.gueltig) return `abgelaufen am ${tag(l.expires_at)}`;
		return `gültig bis ${tag(l.expires_at)}`;
	}
</script>

<div class="foto-links" data-testid="foto-links">
	<p class="hint">
		Fahrer scannen den QR-Code und schicken Fotos im Browser, ohne App und ohne Konto. Ein Link reicht für alle Fahrer
		eines Konvois. Öffentlich wird nichts ohne Freigabe.
	</p>
	<p class="hint">
		<strong>Wer den QR-Code hat, sieht, wo der Konvoi gerade ist:</strong> Beim Wählen des Orts zeigt die Karte die
		gefahrene Strecke bis jetzt, auch die der anderen Konvois dieser Seite. Den Ausdruck also nicht offen aushängen und bei Verlust <strong>ersetzen</strong>.
	</p>
	{#if fehler || ladeFehler}
		<p class="fehler" role="alert">{fehler || ladeFehler}</p>
	{/if}

	{#each konvois as k (k.id)}
		<div class="konvoi" data-testid="foto-links-{k.id}">
			<strong>{k.display_name}</strong>

			{#each neue.filter((n) => n.convoy_id === k.id) as n (n.id)}
				<div class="neu" data-testid="foto-link-neu">
					<p><strong>Link „{n.name}"</strong>: nur jetzt sichtbar. Jetzt drucken oder kopieren, danach hilft nur Ersetzen.</p>
					<div class="neu-raster">
						<QrShare
							url={n.link}
							filename="foto-link-{k.display_name}"
							printTitle="Fotos für {k.display_name}"
							printSubtitle={seitenTitel}
							printNote="Scannen, Fotos auswählen, abschicken."
							size={160}
						/>
						<div class="neu-info">
							<code class="code" data-testid="foto-link-url">{n.link}</code>
							<span class="knoepfe">
								<button class="btn-small" type="button" onclick={() => kopieren(n)}>Link kopieren</button>
								{#if kopiert === n.id}<span class="hint">Kopiert.</span>{/if}
								<button class="btn-small" type="button" onclick={() => fertig(n.id)}>Fertig</button>
							</span>
						</div>
					</div>
				</div>
			{/each}

			<ul class="liste">
				{#each links.filter((l) => l.convoy_id === k.id) as l (l.id)}
					<li data-testid="foto-link-zeile" class:ungueltig={!l.gueltig}>
						<span class="name">{l.name}</span>
						<span class="hint">{zustand(l)} · {l.beitraege} {l.beitraege === 1 ? 'Beitrag' : 'Beiträge'}</span>
						{#if !l.revoked_at}
							<span class="knoepfe">
								{#if l.gueltig}
									<button class="btn-small" type="button" disabled={sendet} onclick={() => sperren(l)}>Sperren</button>
								{/if}
								<button class="btn-small" type="button" disabled={sendet} onclick={() => ersetzenFragen(l)}>Ersetzen …</button>
							</span>
						{/if}
						{#if l.voll}
							<p class="voll">Viele Beiträge neuer Geräte warten. Aufräumen oder den Link ersetzen.</p>
						{/if}
						{#if ersetzenFuer === l.id && !l.revoked_at}
							<form class="ersetzen" onsubmit={(e) => ersetzen(e, l)}>
								<p>{l.gueltig ? 'Der alte QR-Code gilt dann sofort nicht mehr.' : 'Der alte QR-Code bleibt ungültig.'} Die Fahrer brauchen den neuen.</p>
								<label>
									<input type="checkbox" bind:checked={wartendeAblehnen} />
									<span>Wartende Beiträge neuer Geräte dabei ablehnen. Einzelne lassen sich später doch noch freigeben.</span>
								</label>
								<span class="knoepfe">
									<button class="btn-small" type="submit" disabled={sendet}>Link ersetzen</button>
									<button class="btn-small" type="button" onclick={() => (ersetzenFuer = null)}>Abbrechen</button>
								</span>
							</form>
						{/if}
					</li>
				{:else}
					{#if geladen}<li class="hint">Noch kein Link.</li>{/if}
				{/each}
			</ul>

			<form class="anlegen" onsubmit={(e) => anlegen(e, k.id)}>
				<label>
					Name <span class="hint">optional, nur hier zu sehen</span>
					<input bind:value={namen[k.id]} maxlength="80" placeholder="z. B. Fahrzeug 3" />
				</label>
				<button class="btn-small" type="submit" disabled={sendet}>Foto-Link anlegen</button>
			</form>
		</div>
	{:else}
		<p class="hint">Der Seite sind noch keine Konvois zugeordnet.</p>
	{/each}
</div>

<style>
	.hint { color: var(--text-muted); font-size: var(--text-sm); margin: .25rem 0; }
	.fehler { color: var(--hinweis-rot); font-size: var(--text-sm); }
	.konvoi { padding: .5rem 0; border-top: 1px solid var(--border); }
	.liste { list-style: none; margin: .25rem 0; padding: 0; }
	.liste li { display: flex; align-items: center; gap: .15rem .5rem; padding: .25rem 0; flex-wrap: wrap; }
	.name { overflow-wrap: anywhere; }
	.ungueltig .name { text-decoration: line-through; color: var(--text-muted); }
	.voll { flex-basis: 100%; margin: .15rem 0; color: var(--hinweis-gelb); font-weight: 600; }
	.code { font-size: var(--text-sm); padding: .1rem .4rem; background: var(--surface-2); border: 1px solid var(--border); border-radius: 4px; user-select: all; word-break: break-all; }
	.btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-2); cursor: pointer; }
	.btn-small:disabled { opacity: .5; cursor: not-allowed; }
	.neu { margin: .5rem 0; padding: .6rem; border: 1px solid var(--hinweis-gelb); border-radius: 6px; }
	.neu p { margin: 0 0 .5rem; }
	.neu-raster { display: flex; gap: 1rem; flex-wrap: wrap; align-items: flex-start; }
	.neu-info { display: flex; flex-direction: column; gap: .4rem; min-width: 0; flex: 1 1 14rem; }
	.knoepfe { display: flex; gap: .3rem; flex-wrap: wrap; align-items: center; }
	.ersetzen { flex-basis: 100%; display: flex; flex-direction: column; gap: .4rem; margin: .3rem 0; padding: .5rem .6rem; border: 1px solid var(--border); border-radius: 6px; max-width: 32rem; }
	.ersetzen p { margin: 0; }
	.ersetzen label { display: flex; gap: .4rem; align-items: flex-start; }
	.anlegen { display: flex; gap: .5rem; align-items: flex-end; flex-wrap: wrap; }
	.anlegen label { font-size: var(--text-sm); color: var(--text-2); }
	.anlegen input { display: block; width: 14rem; max-width: 100%; box-sizing: border-box; padding: .3rem .5rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font: inherit; }
</style>
