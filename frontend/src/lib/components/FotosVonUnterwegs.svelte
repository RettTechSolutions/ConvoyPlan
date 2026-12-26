<script lang="ts">
	/**
	 * Abschnitt „Fotos von unterwegs" in einer Aktionsseiten-Karte (Plan
	 * 2026-10-13, § 8.4): der Foto-Link je Konvoi, welche Telegram-Gruppe zu
	 * welchem Konvoi gehört und wer freigeben darf.
	 *
	 * Foto-Link, Presse-Link und Beiträge hängen nicht an `daten` (dem Stand der
	 * Telegram-Gruppen): Sie müssen ohne Bot gehen und auch, wenn dessen Abruf
	 * scheitert.
	 *
	 * Codes stehen nur bis zu ihrem Ablauf da und verschwinden dann von selbst
	 * — ein abgelaufener Code auf dem Bildschirm schickte jemanden mit einem
	 * Befehl in die Gruppe, auf den der Bot nur noch „unbekannt" antwortet.
	 *
	 * Die Beiträge stehen hier als Übersicht und Notnagel: dieselben Aktionen
	 * wie die Knöpfe in Telegram, und die Karte in der Gruppe zieht mit. Der
	 * Zähler steht auch zugeklappt da — wartende Beiträge dürfen nicht hinter
	 * einem geschlossenen Abschnitt verschwinden.
	 */
	import { onDestroy, onMount } from 'svelte';
	import FotoLinks from '$lib/components/FotoLinks.svelte';
	import PresseFreigabe from '$lib/components/PresseFreigabe.svelte';
	import PresseLinks from '$lib/components/PresseLinks.svelte';
	import QrShare from '$lib/components/QrShare.svelte';
	import {
		aktionsseitenTelegramApi,
		aktionsseitenWhatsAppApi,
		type Aktionsseite,
		type AktionsseiteBeitrag,
		type AktionsseiteTelegram,
		type AktionsseiteWhatsApp,
		type WhatsAppCode,
		type TelegramCode
	} from '$lib/api';

	let { seite, botBereit, waBereit = false }: { seite: Aktionsseite; botBereit: boolean; waBereit?: boolean } =
		$props();

	let offen = $state(false);
	let daten = $state<AktionsseiteTelegram | null>(null);
	let fehler = $state('');
	let codes = $state<Record<string, TelegramCode>>({});
	let presseCode = $state<TelegramCode | null>(null);
	let waDaten = $state<AktionsseiteWhatsApp | null>(null);
	let waCodes = $state<Record<string, WhatsAppCode>>({});
	let jetzt = $state(Date.now());
	let beitraege = $state<AktionsseiteBeitrag[]>([]);
	let beitraegeDa = $state(false);
	let freigabe = $state<PresseFreigabe>();
	let fotoLinks = $state<FotoLinks>();

	const konvois = $derived(seite.convoys.map((k) => ({ id: k.convoy_id, display_name: k.display_name })));

	/** Jede Entscheidung über einen Beitrag kann einen vollen Foto-Link wieder öffnen. */
	async function mitLinks<T>(aufruf: Promise<T>): Promise<T> {
		const ergebnis = await aufruf;
		void fotoLinks?.neu();
		return ergebnis;
	}

	const uhr = setInterval(() => (jetzt = Date.now()), 1000);
	onDestroy(() => clearInterval(uhr));

	function gueltig(c: TelegramCode | null | undefined): c is TelegramCode {
		return !!c && new Date(c.expires_at).getTime() > jetzt;
	}

	function waGueltig(c: WhatsAppCode | null | undefined): c is WhatsAppCode {
		return !!c && new Date(c.gueltig_bis).getTime() > jetzt;
	}

	function rest(c: TelegramCode | WhatsAppCode): string {
		const bis = 'expires_at' in c ? c.expires_at : c.gueltig_bis;
		const s = Math.max(0, Math.round((new Date(bis).getTime() - jetzt) / 1000));
		return s >= 3600 ? `${Math.round(s / 3600)} Std.` : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')} min`;
	}

	/** Die Liste der Beiträge lädt sich beim Einhängen selbst; `mitBeitraegen` ist das erneute Laden. */
	async function laden(mitBeitraegen = true) {
		fehler = '';
		try {
			daten = await aktionsseitenTelegramApi.seite(seite.id);
			waDaten = await aktionsseitenWhatsAppApi.seite(seite.id);
			if (mitBeitraegen) await freigabe?.neu();
		} catch (e) {
			fehler = e instanceof Error ? e.message : 'Laden fehlgeschlagen';
		}
	}

	onMount(() => laden(false));

	function umschalten(e: Event) {
		offen = (e.currentTarget as HTMLDetailsElement).open;
	}

	const zaehler = $derived({
		wartet: beitraege.filter((b) => b.status === 'wartet').length,
		schlange: beitraege.filter((b) => b.status === 'freigegeben' && !b.public_since).length,
		oeffentlich: beitraege.filter((b) => b.status === 'freigegeben' && b.public_since).length
	});

	async function codeFuer(convoyId: string) {
		try {
			codes = { ...codes, [convoyId]: await aktionsseitenTelegramApi.verbindenCode(seite.id, convoyId) };
		} catch (e) {
			fehler = e instanceof Error ? e.message : 'Code fehlgeschlagen';
		}
	}

	function waVerbunden(convoyId: string): number {
		return waDaten?.konvois.find((k) => k.convoy_id === convoyId)?.verbunden ?? 0;
	}

	async function waCodeFuer(convoyId: string) {
		try {
			waCodes = { ...waCodes, [convoyId]: await aktionsseitenWhatsAppApi.code(seite.id, convoyId) };
		} catch (e) {
			fehler = e instanceof Error ? e.message : 'Link fehlgeschlagen';
		}
	}

	async function waTrennen(convoyId: string, name: string) {
		if (!confirm(`Alle WhatsApp-Nummern von „${name}" trennen?\n\nSie kommen nicht mehr an; vorhandene Beiträge bleiben. Wer wieder schreiben will, verbindet sich neu.`))
			return;
		try {
			await aktionsseitenWhatsAppApi.trennen(seite.id, convoyId);
			await laden();
		} catch (e) {
			fehler = e instanceof Error ? e.message : 'Trennen fehlgeschlagen';
		}
	}

	async function trennen(convoyId: string, name: string) {
		if (!confirm(`Gruppe von „${name}" trennen?\n\nEs kommen keine neuen Fotos mehr an. Vorhandene Beiträge bleiben, freigegebene auch öffentlich.`))
			return;
		try {
			await aktionsseitenTelegramApi.trennen(seite.id, convoyId);
			await laden();
		} catch (e) {
			fehler = e instanceof Error ? e.message : 'Trennen fehlgeschlagen';
		}
	}

	async function neuerPresseCode() {
		try {
			presseCode = await aktionsseitenTelegramApi.presseCode(seite.id);
		} catch (e) {
			fehler = e instanceof Error ? e.message : 'Code fehlgeschlagen';
		}
	}

	async function presseEntfernen(id: number, name: string) {
		if (!confirm(`${name} aus der Presse entfernen?\n\nWirkt sofort: Die Knöpfe in Telegram gelten dann nicht mehr.`))
			return;
		try {
			await aktionsseitenTelegramApi.presseEntfernen(seite.id, id);
			await laden();
		} catch (e) {
			fehler = e instanceof Error ? e.message : 'Entfernen fehlgeschlagen';
		}
	}

	const KARTEN = {
		an: 'bekommt Karten',
		aus: 'Karten abgeschaltet',
		nicht_gestartet: 'Bot noch nicht gestartet'
	};

	async function kopieren(text: string) {
		try {
			await navigator.clipboard.writeText(text);
		} catch {
			/* Markieren geht auch von Hand (user-select: all). */
		}
	}

	const zusammenfassung = $derived(
		daten
			? `${daten.gruppen.length} von ${seite.convoys.length} ${seite.convoys.length === 1 ? 'Konvoi' : 'Konvois'} verbunden · ${daten.presse.length} Presse`
			: ''
	);
</script>

<details class="fotos" data-testid="fotos-von-unterwegs" ontoggle={umschalten}>
	<summary>
		<strong>Fotos von unterwegs</strong>
		{#if beitraegeDa}
			<span class="zaehler" data-testid="beitrag-zaehler">
				· <span class:auffaellig={zaehler.wartet > 0}>{zaehler.wartet} warten</span>
				· {zaehler.schlange} in der Warteschlange · {zaehler.oeffentlich} öffentlich
			</span>
		{/if}
	</summary>
	{#if zusammenfassung && offen}<p class="hint">{zusammenfassung}</p>{/if}

	{#if fehler}
		<p class="fehler" role="alert">{fehler}</p>
	{/if}

	{#if offen}
		<h4>Foto-Links</h4>
		<FotoLinks bind:this={fotoLinks} seiteId={seite.id} seitenTitel={seite.title} {konvois} beiErsetzt={() => freigabe?.neu()} />
	{/if}

	{#if offen && daten}
		<h4>Telegram-Gruppen</h4>
		{#if !botBereit}
			<p class="hint gesperrt">Erst oben einen Telegram-Bot eintragen — ohne ihn kommen über Telegram keine Fotos an.</p>
		{/if}
		<ul class="liste">
			{#each seite.convoys as k (k.convoy_id)}
				{@const gruppe = daten.gruppen.find((g) => g.convoy_id === k.convoy_id)}
				{@const code = codes[k.convoy_id]}
				<li data-testid="gruppe-{k.convoy_id}">
					<span><strong>{k.display_name}</strong></span>
					{#if gruppe}
						<span>→ {gruppe.thema ? 'Thema in' : 'Gruppe'} „{gruppe.chat_title ?? 'ohne Namen'}"</span>
						<button class="btn-small" onclick={() => trennen(k.convoy_id, k.display_name)}>trennen</button>
					{:else if gueltig(code)}
						<span class="code-zeile">
							In die Gruppe oder das Thema des Konvois schreiben:
							<code class="code" data-testid="verbinden-code">/verbinden {code.code}</code>
							<button class="btn-small" onclick={() => kopieren(`/verbinden ${code.code}`)}>Kopieren</button>
							<span class="hint">noch {rest(code)}</span>
							<button class="btn-small" onclick={() => laden()}>Verbunden? Neu laden</button>
						</span>
					{:else}
						<span class="hint">nicht verbunden</span>
						<button class="btn-small" disabled={!botBereit} onclick={() => codeFuer(k.convoy_id)}>Code erzeugen</button>
					{/if}
				</li>
			{:else}
				<li class="hint">Der Seite sind noch keine Konvois zugeordnet.</li>
			{/each}
		</ul>

		<h4>WhatsApp</h4>
		{#if !waBereit}
			<p class="hint gesperrt">Erst oben WhatsApp einrichten — ohne es lässt sich kein Link erzeugen.</p>
		{/if}
		<ul class="liste">
			{#each seite.convoys as k (k.convoy_id)}
				{@const wc = waCodes[k.convoy_id]}
				{@const n = waVerbunden(k.convoy_id)}
				<li data-testid="wa-{k.convoy_id}">
					<span><strong>{k.display_name}</strong></span>
					<span class="hint" data-testid="wa-zahl">{n} {n === 1 ? 'Nummer' : 'Nummern'} verbunden</span>
					{#if n > 0}
						<button class="btn-small" onclick={() => waTrennen(k.convoy_id, k.display_name)}>alle trennen</button>
					{/if}
					{#if waGueltig(wc)}
						<div class="wa-link">
							<QrShare
								url={wc.link}
								filename="whatsapp-{k.display_name}"
								printTitle="WhatsApp — {k.display_name}"
								printNote="Scannen oder antippen, dann Senden: verbindet dein WhatsApp mit dem Konvoi."
								size={140}
							/>
							<span class="code-zeile">
								<a class="code" href={wc.link} target="_blank" rel="noopener noreferrer" data-testid="wa-link">{wc.link}</a>
								<button class="btn-small" onclick={() => kopieren(wc.link)}>Link kopieren</button>
								<span class="hint">gilt noch {rest(wc)}, für mehrere Fahrer</span>
							</span>
						</div>
					{:else}
						<button class="btn-small" disabled={!waBereit} onclick={() => waCodeFuer(k.convoy_id)}>WhatsApp-Link</button>
					{/if}
				</li>
			{/each}
		</ul>

		<h4>Presse in Telegram</h4>
		<p class="hint">Wer hier steht, gibt in Telegram frei, ändert Texte und zieht zurück.</p>
		<ul class="liste">
			{#each daten.presse as p (p.telegram_user_id)}
				<li>
					<span><strong>{p.display_name}</strong>{#if p.username} <span class="hint">@{p.username}</span>{/if}</span>
					{#if seite.presse_karten_privat && p.karten}
						<span class="hint">{KARTEN[p.karten]}</span>
					{/if}
					<button class="btn-small" onclick={() => presseEntfernen(p.telegram_user_id, p.display_name)}>entfernen</button>
				</li>
			{:else}
				<li class="hint">Noch niemand.</li>
			{/each}
		</ul>
		{#if gueltig(presseCode)}
			{#if presseCode.link}
				<p class="code-zeile">
					Diesen Link an die Pressestelle geben — öffnen, <strong>Starten</strong> drücken, eingetragen:
					<a class="code" href={presseCode.link} target="_blank" rel="noopener noreferrer" data-testid="presse-link">{presseCode.link}</a>
					<button class="btn-small" onclick={() => kopieren(presseCode!.link!)}>Link kopieren</button>
				</p>
			{/if}
			<p class="code-zeile">
				{presseCode.link ? 'Oder dem Bot' : 'Dem Bot'} <strong>privat</strong> schicken:
				<code class="code" data-testid="presse-code">/presse {presseCode.code}</code>
				<button class="btn-small" onclick={() => kopieren(`/presse ${presseCode!.code}`)}>Kopieren</button>
				<span class="hint">gilt noch {rest(presseCode)}, für mehrere Personen</span>
			</p>
		{:else}
			<button class="btn-small" disabled={!botBereit} onclick={neuerPresseCode}>Presse-Code erzeugen</button>
		{/if}
	{:else if offen && !fehler}
		<p class="hint">Lade…</p>
	{/if}

	{#if offen}
		<h4>Presse-Links</h4>
		<PresseLinks seiteId={seite.id} />
	{/if}

	<!-- Immer eingehängt, auch zugeklappt: der Zähler oben braucht den Stand. -->
	<div hidden={!offen}>
		<h4>Beiträge</h4>
		<PresseFreigabe
			bind:this={freigabe}
			bind:beitraege
			laden={async () => {
				const liste = await aktionsseitenTelegramApi.beitraege(seite.id);
				beitraegeDa = true;
				return liste;
			}}
			aendern={(id, a) => mitLinks(aktionsseitenTelegramApi.beitragAendern(seite.id, id, a))}
			streckeLaden={(id) => aktionsseitenTelegramApi.strecke(seite.id, id)}
			ortSetzen={(id, ort) => aktionsseitenTelegramApi.ortSetzen(seite.id, id, ort)}
			bildLoeschen={(id, photoId) => aktionsseitenTelegramApi.bildLoeschen(seite.id, id, photoId)}
			geraetSperren={(id) => mitLinks(aktionsseitenTelegramApi.geraetSperren(seite.id, id))}
			geraetEntsperren={(id) => mitLinks(aktionsseitenTelegramApi.geraetEntsperren(seite.id, id))}
			bildUrl={(photoId, groesse) => aktionsseitenTelegramApi.bild(seite.id, photoId, groesse)}
			videoUrl={(videoId) => aktionsseitenTelegramApi.video(seite.id, videoId)}
			{konvois}
		/>
	</div>
</details>

<style>
	.fotos { margin-top: .75rem; border-top: 1px solid var(--border); padding-top: .5rem; font-size: var(--text-sm); color: var(--text-1); }
	summary { cursor: pointer; padding: .2rem 0; }
	h4 { margin: .75rem 0 .25rem; font-size: var(--text-sm); color: var(--text-2); }
	.liste { list-style: none; margin: .25rem 0; padding: 0; }
	.liste li { display: flex; align-items: center; gap: .5rem; padding: .25rem 0; flex-wrap: wrap; border-top: 1px solid var(--border); }
	.liste li:first-child { border-top: none; }
	.hint { color: var(--text-muted); font-size: var(--text-sm); margin: .25rem 0; }
	.gesperrt { font-style: italic; }
	.fehler { color: var(--hinweis-rot); font-size: var(--text-sm); }
	.wa-link { display: flex; gap: .75rem; align-items: flex-start; flex-wrap: wrap; width: 100%; }
	.code-zeile { display: flex; align-items: center; gap: .4rem; flex-wrap: wrap; }
	.code { font-size: var(--text-sm); padding: .1rem .4rem; background: var(--surface-2); border: 1px solid var(--border); border-radius: 4px; user-select: all; }
	a.code { color: var(--text-1); word-break: break-all; }
	.btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-2); cursor: pointer; }
	.btn-small:disabled { opacity: .5; cursor: not-allowed; }
	.zaehler { color: var(--text-muted); font-size: var(--text-sm); }
	.auffaellig { color: var(--hinweis-gelb); font-weight: 700; }
</style>
