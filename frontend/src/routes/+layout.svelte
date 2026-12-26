<script lang="ts">
	import { onMount } from 'svelte';
	import { serviceWorkerAnmelden } from '$lib/pwa/serviceWorker';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { auth } from '$lib/stores/auth';
	import { purgeLegacyTokens } from '$lib/api/client';
	import { brandingStore, setGlobalBranding } from '$lib/stores/branding';
	import { themeStore } from '$lib/stores/theme';
	import { versionStore } from '$lib/stores/version.svelte';
	import { formatVersion } from '$lib/version';
	import { printConsoleBanner } from '$lib/console-banner';
	import InstallPrompt from '$lib/components/InstallPrompt.svelte';
	import ChangelogModal from '$lib/components/ChangelogModal.svelte';
	import LizenzAblaufHinweis from '$lib/components/LizenzAblaufHinweis.svelte';
	import Kontextmenue from '$lib/kontextmenue/Kontextmenue.svelte';
	import SaisonRahmen from '$lib/saison/SaisonRahmen.svelte';

	let { children } = $props();

	// Build version split into base + short commit so the footer stays readable
	// even for nightly `git describe` builds (e.g. "1.0.2-6-g258ce81").
	const buildVersion = formatVersion(__APP_VERSION__);

	// /o/ hat eigenes Guard-Layout; /share/ und /track/ sind öffentlich (Token-/Slug-basiert)
	// Wurzelpfad '/' ist die Org-Code-Eingabe — ebenfalls öffentlich
	// /admin ist self-gated (zeigt selbst die Anmeldung) — daher öffentlich erreichbar.
	// /status ist die öffentliche Statusseite — sie muss gerade dann erreichbar
	// sein, wenn eine Anmeldung nicht klappt.
	// /about … /privacy beschreiben das Produkt, nicht die Organisation. Sie
	// stehen hinter keiner Anmeldung, weil sie genau denen etwas sagen sollen,
	// die noch keine haben — Interessenten, Suchmaschinen und KI-Agenten.
	// /demo ist genau das: der Einstieg für Leute *ohne* Zugang. Stünde er
	// nicht hier, schickte dieser Wächter jeden Interessenten auf /admin —
	// die Anmeldemaske, an der er sich gerade nicht anmelden kann. Dasselbe
	// gilt für /demo/abmelden: der Link steht in einer E-Mail, wer ihn
	// anklickt, hat keine Sitzung mehr.
	//
	// /oauth/app (Anmeldung der Begleit-App) und /oauth/consent (Zustimmung für
	// MCP-Clients) prüfen selbst, und zwar die Sitzung *einer Organisation* —
	// eine globale hat dort kaum jemand. Stünden sie nicht hier, landete jedes
	// Mitglied auf der Superadmin-Anmeldung; beim Zustimmungsschirm ist genau
	// das passiert (e2e/mcp-zustimmung-org-mitglied.spec.ts). Einzeln
	// aufgeführt statt als `/oauth/`: eine weitere Seite darunter soll nicht
	// still öffentlich werden.
	const PUBLIC_ROUTES = [
		'/share', '/track', '/presse', '/foto', '/setup', '/o/', '/admin', '/status', '/demo', '/handbuecher',
		'/about', '/contact', '/privacy', '/terms', '/pricing', '/developers', '/docs',
		'/oauth/app', '/oauth/consent'
	];
	const isPublicPath = (path: string) =>
		path === '/' || PUBLIC_ROUTES.some((r) => path.startsWith(r));
	// Der Foto-Link: Fahrer ohne Konto, die einmal Fotos schicken. Was sich an
	// Nutzer der Anwendung richtet (Installieren, Neuigkeiten, Fassung), hat dort
	// nichts verloren, und der Vorrat des Service Workers kostete nur ihr
	// Datenvolumen, denn offline kann die Seite nichts.
	const istFotoLink = $derived(/^\/foto\/?$/.test(page.url.pathname));
	let setupChecked = $state(false);
	let demoMode = $state(false);

	// Das Theme bleibt synchron — es kommt weiterhin aus dem localStorage und
	// muss vor dem ersten Rendern stehen, sonst blitzt der helle Modus auf.
	try {
		themeStore.init();
		// Reste der alten Token-Ablage entfernen. Seit die Sitzung im
		// HttpOnly-Cookie liegt, werden sie nicht mehr gelesen — liegenbleiben
		// sollen sie trotzdem nicht, sonst wäre das Token weiter in Reichweite
		// jedes Skripts, genau das, was die Umstellung beseitigt hat.
		purgeLegacyTokens();
	} catch {
		// Mit gesperrten Websitedaten wirft schon der Zugriff auf `localStorage`.
		// Ungefangen bliebe jede Seite leer, statt nur ohne gemerktes Design zu starten.
	}

	onMount(async () => {
		// Die Sitzung lässt sich nur noch beim Server erfragen, das geht nicht
		// synchron. Die Kind-Komponenten warten deshalb auf `ready` im Store,
		// statt sich auf einen sofort vorhandenen Token zu verlassen.
		auth.init();

		printConsoleBanner();

		// Offline-Kacheln im Funkloch (siehe $lib/pwa/serviceWorker.ts).
		if (!istFotoLink) void serviceWorkerAnmelden();

		// Load build version info (public, non-blocking)
		versionStore.load();

		// Raw fetch (not brandingApi) — GET /api/branding is public and needs no auth token
		try {
			const resp = await fetch('/api/branding');
			if (resp.ok) {
				// Überschreibt nie ein bereits aktives Org-Branding (das Org-Layout
				// mountet vor dem Root-Layout und kann schneller geladen haben).
				// Was die Antwort enthält, prüft `setGlobalBranding` selbst.
				setGlobalBranding(await resp.json());
			}
		} catch {
			// Keep defaults
		}

		try {
			const resp = await fetch('/api/setup/status');
			if (resp.ok) {
				const data = await resp.json();
				if (data.setup_required && !page.url.pathname.startsWith('/setup')) {
					goto('/setup');
					return;
				}
			}
		} catch {
			// Backend not reachable yet — don't block the UI
		}

		setupChecked = true;
	});

	$effect(() => {
		if (!setupChecked) return;
		// Erst entscheiden, wenn der Server geantwortet hat: solange `ready`
		// aus ist, ist „nicht angemeldet" nur der Anfangszustand und kein
		// Befund — wer hier schon umleitet, wirft jeden Angemeldeten beim
		// Laden auf die Anmeldemaske.
		if (!$auth.ready) return;
		// Eine Fehlerseite (unbekannte Adresse, Fehler beim Laden) ist keine
		// geschützte Seite: Hinter ihr liegt nichts, was eine Anmeldung schützen
		// müsste. Ohne diese Ausnahme schickte der Wächter jeden Tippfehler ohne
		// Sitzung auf die Superadmin-Anmeldung — je nachdem, wie schnell
		// `auth.init()` antwortete, mal sofort, mal nach einem Blick auf die 404.
		// Wer gar keinen Superadmin-Zugang hat, stand dann vor der falschen Maske
		// statt vor „Seite nicht gefunden" mit dem Weg zur Startseite.
		const isFehlerseite = page.error !== null;
		const isPublic = isPublicPath(page.url.pathname);
		if (!isPublic && !isFehlerseite && !$auth.is_authenticated) {
			goto('/admin');
			return;
		}
		if ($auth.is_authenticated && !isPublic) {
			fetch('/api/license/mode')
				.then(r => r.ok ? r.json() : null)
				.then(data => { if (data) demoMode = data.demo_mode === true; })
				.catch(() => {});
		} else {
			demoMode = false;
		}
	});
</script>

<svelte:head>
	<title>{$brandingStore.app_name}</title>
	<link rel="icon" type="image/png" href={$themeStore === 'light' ? '/logo/dark/Logo_Favicon.png' : '/logo/light/Logo_Favicon.png'} />
	<!--
		Haupt-App-Manifest (ConvoyPlan) — bindet eine eigenständige, installierbare PWA an,
		getrennt von der „Convoy Tracking"-App. Auf /track-Seiten wird stattdessen das
		Tracking-Manifest via TrackingPwaHead eingebunden, daher hier ausschließen, damit
		nicht zwei Manifeste gleichzeitig aktiv sind.
	-->
	{#if !page.url.pathname.startsWith('/track') && !istFotoLink}
		<link rel="manifest" href="/app.webmanifest" />
		<meta name="apple-mobile-web-app-capable" content="yes" />
		<meta name="mobile-web-app-capable" content="yes" />
		<meta name="apple-mobile-web-app-title" content="ConvoyPlan" />
		<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
		<!-- Muss zu --bg (app.html) passen, damit Safari Statusleiste/Toolbar
		     in der App-Hintergrundfarbe einfärbt statt schwarz/weiß. -->
		<meta name="theme-color" content={$themeStore === 'light' ? '#f0f2f5' : '#0f1419'} />
		<link rel="apple-touch-icon" href="/icons/icon-192.png" />
	{/if}
</svelte:head>

{#if demoMode}
	<div class="demo-banner" role="alert">
		<span><span aria-hidden="true">⚠</span> Demo-Modus — keine gültige Lizenz. Schreiboperationen sind gesperrt.</span>
		{#if $auth.is_superadmin}
			<a href="/admin">Lizenz aktivieren →</a>
		{/if}
	</div>
{:else if $auth.is_superadmin && !page.url.pathname.startsWith('/track') && !istFotoLink}
	<!-- Nahender Ablauf des Schlüssels: nur für Superadmins, die ihn erneuern
	     können. Auf den Fahrer-Seiten (/track) stört er nur. -->
	<LizenzAblaufHinweis />
{/if}

{@render children()}

<!-- Das eine Kontextmenü der Anwendung; geöffnet wird es aus den Seiten über
     `$lib/kontextmenue/menue.ts`. -->
<Kontextmenue />

<!-- Saison-Designs (Easter Egg, nur auf Klick): zeigt sich nur auf den
     Seiten, die `erlaubt()` in `$lib/saison/store.ts` nennt. -->
<SaisonRahmen />

<!-- Auf /track-Seiten greift die eigenständige Tracking-App-Installation
     (eigenes Manifest + eigene Install-CTA), daher hier kein generischer Banner. -->
{#if !page.url.pathname.startsWith('/track') && !istFotoLink}
	<InstallPrompt />
{/if}

<!-- One-time "what's new" dialog after a version upgrade (self-gates per route). -->
{#if !istFotoLink}
<ChangelogModal />

<footer class="powered-by">
	v{buildVersion.base}{#if buildVersion.commit} · {buildVersion.commit}{/if}
	{#if versionStore.data.update_available}
		· <a
			class="update-hint"
			href="https://github.com/RettTechSolutions/ConvoyPlan/releases/latest"
			target="_blank"
			rel="noopener noreferrer"
			title="Neue Version {versionStore.data.latest} verfügbar"
		>Update verfügbar</a>
	{/if}
</footer>
{/if}

<style>
	.powered-by {
		position: fixed;
		bottom: .25rem;
		right: .5rem;
		font-size: .65rem;
		/* Farbe der Marke, mit --text-1 gemischt: in beiden Designs lesbar. */
		color: color-mix(in srgb, var(--color-text-muted, #7f8c8d) 45%, var(--text-1));
		pointer-events: none;
		z-index: 1;
		user-select: none;
	}

	.powered-by .update-hint {
		pointer-events: auto;
		color: var(--hinweis-gelb);
		font-weight: 600;
		text-decoration: none;
	}
	.powered-by .update-hint:hover {
		text-decoration: underline;
	}

	.demo-banner {
		position: sticky;
		top: 0;
		z-index: 1000;
		background: #f59e0b;
		color: #1c1917;
		padding: 0.5rem 1.25rem;
		display: flex;
		justify-content: center;
		align-items: center;
		gap: 1.25rem;
		font-size: 0.875rem;
		font-weight: 500;
		text-align: center;
	}

	.demo-banner a {
		color: #1c1917;
		text-decoration: underline;
		font-weight: 700;
		white-space: nowrap;
	}
</style>
