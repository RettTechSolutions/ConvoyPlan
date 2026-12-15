<script lang="ts">
	/**
	 * Hängt die eingeschaltete Saison an die Seite: `data-saison` auf `<html>`
	 * (Farben und Deko in `saisons.css`), ein Band am oberen Rand, die
	 * Partikel, den Gruß beim Einschalten und — ging sie von selbst an — einmal
	 * die Blase, die sagt, wo sie wieder ausgeht. Eingehängt einmal im
	 * Wurzel-Layout; wo die Saison sich zeigen darf, sagt `erlaubt()`.
	 *
	 * Ausnahme: die Kartenansicht für Zuschauer (`zuschauerSaison`). Dort nur
	 * Tönung, Band und Partikel — keine Blase, kein Gruß, keine Suchspiele,
	 * kein Konami: am Bildschirm bedient niemand etwas.
	 *
	 * Zweiter Auslöser neben dem Knopf: der Konami-Code.
	 */
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { erlaubt, saisonStore, zuschauerSaison } from './store';
	import './saisons.css';

	// Für `?saison=auto`: ein Bildschirm läuft auch über Mitternacht und Saisongrenzen.
	let jetzt = $state(new Date());
	onMount(() => {
		const takt = setInterval(() => (jetzt = new Date()), 60_000);
		return () => clearInterval(takt);
	});
	const zuschauer = $derived(zuschauerSaison(page.url, jetzt));

	const sichtbar = $derived(
		$saisonStore.aktiv && $saisonStore.saison !== null && erlaubt(page.url.pathname),
	);
	const saison = $derived(sichtbar ? $saisonStore.saison : zuschauer);
	const spiele = $derived(sichtbar);
	const hinweis = $derived(sichtbar && $saisonStore.hinweisOffen);
	// Der Knopf steht in der Planung in der Seitenleiste, in beiden Admin-Bereichen oben.
	const wo = $derived(/\/plan(\/|$)/.test(page.url.pathname) ? 'unten in der Seitenleiste' : 'oben rechts in der Kopfzeile');

	let ruhig = $state(false);
	onMount(() => {
		const anfrage = window.matchMedia('(prefers-reduced-motion: reduce)');
		ruhig = anfrage.matches;
		const wechsel = (e: MediaQueryListEvent) => (ruhig = e.matches);
		anfrage.addEventListener('change', wechsel);
		return () => anfrage.removeEventListener('change', wechsel);
	});

	$effect(() => {
		const html = document.documentElement;
		if (saison) html.dataset.saison = saison.id;
		else delete html.dataset.saison;
	});

	// Gruß: nur nach einem Einschalten, nicht bei jedem Laden einer Seite.
	let gruss = $state<string | null>(null);
	let gegruesst = 0;
	$effect(() => {
		const wann = $saisonStore.eingeschaltet;
		const zeilen = (spiele && saison?.gruss) || [];
		if (!wann || wann === gegruesst || !zeilen.length) return;
		gegruesst = wann;
		let i = 0;
		gruss = zeilen[0];
		const takt = setInterval(() => {
			i += 1;
			gruss = i < zeilen.length ? zeilen[i] : null;
			if (i >= zeilen.length) clearInterval(takt);
		}, 3500);
		return () => {
			clearInterval(takt);
			gruss = null;
		};
	});

	const KONAMI = ['ArrowUp', 'ArrowUp', 'ArrowDown', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'ArrowLeft', 'ArrowRight', 'b', 'a'];
	let stand = 0;
	function taste(e: KeyboardEvent) {
		const ziel = e.target as HTMLElement | null;
		if (ziel?.closest('input, textarea, select, [contenteditable="true"]')) return;
		const erwartet = KONAMI[stand];
		// Ein drittes „hoch" fängt nicht von vorn an: es sind dann wieder zwei.
		if (e.key.toLowerCase() === erwartet.toLowerCase()) stand += 1;
		else stand = e.key === 'ArrowUp' ? (stand === 2 ? 2 : 1) : 0;
		if (stand === KONAMI.length) {
			stand = 0;
			if ($saisonStore.saison && erlaubt(page.url.pathname)) saisonStore.umschalten();
		}
	}
</script>

<svelte:window onkeydown={taste} />

{#if saison}
	<div class="saison-band" aria-hidden="true"></div>
	{#if spiele && saison.id === 'halloween'}
		<div class="saison-spinne" aria-hidden="true"><span>🕷️</span></div>
		{#await import('./Geisterjagd.svelte') then { default: Geisterjagd }}
			<Geisterjagd schluessel={saison.schluessel} {ruhig} />
		{/await}
	{/if}
	{#if spiele && saison.id === 'ostern'}
		{#if !ruhig}<div class="saison-hase" aria-hidden="true">🐇</div>{/if}
		{#await import('./Ostereier.svelte') then { default: Ostereier }}
			<Ostereier schluessel={saison.schluessel} {ruhig} />
		{/await}
	{/if}
	{#if spiele && saison.id === 'advent'}
		{#await import('./Adventskalender.svelte') then { default: Adventskalender }}
			<Adventskalender schluessel={saison.schluessel} {ruhig} />
		{/await}
	{/if}
	{#if saison.partikel && !ruhig}
		{#await import('./Partikel.svelte') then { default: Partikel }}
			<Partikel art={saison.partikel} />
		{/await}
	{/if}
{/if}

{#if hinweis && saison}
	<div class="saison-hinweis" role="dialog" aria-label="Saison-Design {saison.name}">
		<p>
			<span aria-hidden="true">{saison.symbol}</span>
			Zur Saison ist das Design <strong>{saison.name}</strong> eingeschaltet. Abschalten geht jederzeit
			über den Knopf {saison.symbol} {wo}.
		</p>
		<div class="saison-hinweis-knoepfe">
			<button type="button" class="nebensache" onclick={() => saisonStore.nieAutomatisch()}>Nie automatisch</button>
			<button type="button" onclick={() => saisonStore.umschalten()}>Ausschalten</button>
			<button type="button" class="haupt" onclick={() => saisonStore.hinweisSchliessen()}>Passt so</button>
		</div>
	</div>
{/if}

{#if gruss}
	<div class="saison-gruss" role="status">{gruss}</div>
{/if}

<style>
	.saison-hinweis {
		position: fixed;
		left: 50%;
		bottom: calc(2.75rem + env(safe-area-inset-bottom, 0px));
		transform: translateX(-50%);
		width: min(28rem, calc(100vw - 2rem));
		padding: .75rem 1rem;
		border-radius: 12px;
		background: var(--surface-2);
		color: var(--text-1);
		border: 1px solid var(--border);
		box-shadow: 0 6px 24px rgba(0, 0, 0, .25);
		font-size: var(--text-sm);
		z-index: 2002;
	}
	.saison-hinweis p {
		margin: 0 0 .6rem;
		line-height: 1.4;
	}
	.saison-hinweis-knoepfe {
		display: flex;
		flex-wrap: wrap;
		justify-content: flex-end;
		gap: .5rem;
	}
	.saison-hinweis-knoepfe button {
		padding: .35rem .8rem;
		border-radius: 8px;
		border: 1px solid var(--border);
		background: transparent;
		color: var(--text-1);
		font: inherit;
		cursor: pointer;
	}
	.saison-hinweis-knoepfe .nebensache {
		margin-right: auto;
		border-color: transparent;
		color: var(--text-2);
		text-decoration: underline;
		padding-inline: 0;
	}
	.saison-hinweis-knoepfe .haupt {
		background: var(--color-primary);
		border-color: var(--color-primary);
		color: #fff;
	}

	.saison-gruss {
		position: fixed;
		left: 50%;
		bottom: calc(2rem + env(safe-area-inset-bottom, 0px));
		transform: translateX(-50%);
		max-width: min(32rem, calc(100vw - 2rem));
		padding: .6rem 1rem;
		border-radius: 10px;
		background: var(--surface-2);
		color: var(--text-1);
		border: 1px solid var(--border);
		box-shadow: 0 6px 24px rgba(0, 0, 0, .25);
		font-size: var(--text-sm);
		text-align: center;
		z-index: 2001;
		pointer-events: none;
	}
</style>
