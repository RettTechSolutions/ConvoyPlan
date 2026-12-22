<!--
	Karte „Sicherung“ im Reiter System (backend/app/services/sicherung.py).
	Nur Anzeige und Anstoßen — nie ein Download (das Backup enthält den TLS-Schlüssel
	der internen CA). Den Stand lädt die Seite, weil auch der Hinweis am Reiter ihn braucht.
-->
<script lang="ts">
	import { onDestroy } from 'svelte';
	import { sicherungApi, type SicherungEintrag, type SicherungStand } from '$lib/api';
	import { klappbar } from '$lib/klappbar/klappbar';
	import { groesse, sicherungKopfStatus, ausloeserName, auftragAbwarten, fehlerText, schlafen, skripteFehler, skripteText, type Vorlage } from './sicherung';
	import ErneutAnmelden from './ErneutAnmelden.svelte';
	import SicherungEinbindenAssistent from './SicherungEinbinden.svelte';
	import SicherungVerzeichnis from './SicherungVerzeichnis.svelte';
	import OffsiteZiele from './OffsiteZiele.svelte';
	import { nachfrager } from './nachfragen';

	let { stand, neuLaden }: { stand: SicherungStand | null; neuLaden: () => Promise<void> } = $props();

	const WIKI = 'https://github.com/RettTechSolutions/ConvoyPlan/wiki/Installation-und-Setup#backup-und-wiederherstellung';
	const WIKI_OFFSITE = 'https://github.com/RettTechSolutions/ConvoyPlan/wiki/Installation-und-Setup#kopie-außer-haus';
	const INSTALLER_BEFEHL = 'curl -sSL https://convoyplan.de/install.sh | bash';
	let fehler = $state('');
	let sendet = $state(false);
	// Nach dem 202 greift der Updater den Auftrag erst in seiner nächsten Runde auf
	// (bis 10 s); bis „läuft“ oder ein neuerer letzter Lauf erscheint, bleibt der
	// Knopf gesperrt und die Karte fragt nach (`nachfragen.ts`).
	let wartet = $state(false);
	let vorherBeginn: string | null = null;
	const sicherungNachfrager = nachfrager(() => neuLaden(), () => { wartet = false; });

	let offsiteSendet = $state(false);
	let offsiteWartet = $state(false);
	let offsiteFehler = $state('');
	let offsiteVorherBeginn: string | null = null;
	const offsiteNachfrager = nachfrager(() => neuLaden(), () => { offsiteWartet = false; });

	// „Skripte aktualisieren“: erneut anmelden, Auftrag, dann fragen, bis der Status nichts mehr anbietet.
	const SKRIPTE_NACHFRAGEN_MS = 3_000;
	const SKRIPTE_HOECHSTENS_MS = 120_000;
	const skripte = $derived(stand?.skripte ?? null);
	let skripteAnmeldung = $state(false);
	let skripteLaeuft = $state(false);
	let skripteFehlerText = $state('');
	/** Auftrag gelungen, das Release kennt die fehlenden Ziele aber auch nicht: Hinweis statt neuem Versuch. */
	let skripteKanal = $state(false);
	/** Nach dem Ergebnis `ok` meldet der Updater den neuen Stand in seiner nächsten Runde (≤ 10 s). */
	const SKRIPTE_NACHLAUF_MS = 15_000;
	let vorlagen = $state<Vorlage[] | null>(null);
	/** Einmal gefragt: scheitert die Abfrage, nicht bei jedem Neuladen des Stands (alle 3 s beim Warten) erneut. */
	let vorlagenAngefragt = false;
	let weg = false;
	onDestroy(() => { weg = true; });
	// Namen der fehlenden Ziele aus dem Register — nur holen, wenn sie gebraucht werden.
	$effect(() => {
		if (skripte?.angeboten && skripte.fehlende_typen.length && !vorlagen && !vorlagenAngefragt) {
			vorlagenAngefragt = true;
			sicherungApi.offsiteArten().then((a) => { if (!weg) vorlagen = a.vorlagen; }).catch(() => { /* Schlüssel selbst zeigen */ });
		}
	});

	async function skripteAktualisieren(token: string) {
		skripteAnmeldung = false;
		skripteFehlerText = '';
		skripteKanal = false;
		skripteLaeuft = true;
		const vorher = [...(stand?.skripte?.fehlende_typen ?? [])].sort().join(',');
		// Noch derselbe Stand wie vor dem Auftrag: angeboten, dieselben fehlenden Ziele.
		const unveraendert = () => !!stand?.skripte?.angeboten
			&& [...stand.skripte.fehlende_typen].sort().join(',') === vorher;
		try {
			const { auftrag } = await sicherungApi.skripte(token);
			const e = await auftragAbwarten(auftrag, {
				intervallMs: SKRIPTE_NACHFRAGEN_MS,
				hoechstensMs: SKRIPTE_HOECHSTENS_MS,
				okGenuegt: true,
				fertig: () => {
					if (weg) return true;
					neuLaden().catch(() => {});
					return !stand?.skripte?.angeboten;
				},
			});
			if (weg) return;
			if (e === 'zeitueberschreitung') skripteFehlerText = 'Das dauert länger als erwartet. Lade den Stand später neu.';
			else if (e.status === 'verfallen') skripteFehlerText = skripteFehler('verfallen');
			else if (e.ok === false) skripteFehlerText = skripteFehler(e.code, e.meldung);
			else if (e.status === 'fertig' && e.ok === true) {
				// Geladen ist, was das Release hat. Fehlt danach noch dasselbe, hat das Release dieses
				// Kanals die Ziele nicht (etwa ein älterer Beta-Tag): sagen, nicht im Kreis anbieten.
				// Nur ein gelungenes Neuladen sagt etwas über den neuen Stand: scheitert jedes, wäre der
				// Hinweis auf den Kanal eine Behauptung über einen Stand, den die Karte nie gesehen hat.
				// Gelungen heißt: ein neues Stand-Objekt kam an — `neuLaden` der Admin-Seite schluckt
				// Fehler selbst und lässt den alten Stand stehen.
				let geladen = false;
				for (let t = 0; t <= SKRIPTE_NACHLAUF_MS && !weg; t += SKRIPTE_NACHFRAGEN_MS) {
					const alt = stand;
					try { await neuLaden(); } catch { /* nächste Runde */ }
					if (stand !== alt) geladen = true;
					if (geladen && !unveraendert()) break;
					await schlafen(SKRIPTE_NACHFRAGEN_MS);
				}
				if (weg) return;
				if (!geladen) {
					skripteFehlerText = 'Die Skripte wurden aktualisiert, der neue Stand ließ sich aber nicht laden. Lade den Stand später neu.';
					return;
				}
				skripteKanal = unveraendert();
				return;
			}
			try { await neuLaden(); } catch { /* Stand bleibt */ }
		} catch (err: unknown) {
			skripteFehlerText = fehlerText(err, 'Die Skripte konnten nicht aktualisiert werden.');
			// 409 (Updater zu alt, beschäftigt, nicht möglich): der angezeigte Stand ist überholt.
			try { await neuLaden(); } catch { /* Stand bleibt, die Meldung steht */ }
		} finally {
			skripteLaeuft = false;
		}
	}

	let assistentOffen = $state(false);
	let kopiert = $state(false);
	const einbinden = $derived(stand?.einbinden ?? null);
	const nichtEingebunden = $derived(stand?.zustand === 'nicht_eingebunden');
	// Der systemd-Timer des Hosts ist noch der alte, ohne Auslöser: nur der Installer erneuert die Unit.
	const unitVeraltet = $derived(!nichtEingebunden && !!einbinden?.timer_gefunden && !!einbinden?.unit_ohne_ausloeser);

	async function befehlKopieren(befehl: string) {
		try { await navigator.clipboard.writeText(befehl); kopiert = true; setTimeout(() => (kopiert = false), 2000); } catch { /* Markieren geht trotzdem */ }
	}

	const kopf = $derived(sicherungKopfStatus(stand));
	const nichtDa = $derived(stand?.zustand === 'nicht_eingebunden' || stand?.zustand === 'updater_alt');
	const offsite = $derived(stand?.offsite ?? null);
	const offsiteZiele = $derived(offsite?.ziele ?? []);
	const offsiteDa = $derived(!!offsite && offsite.zustand !== 'nicht_eingerichtet');
	// Beginn des jüngsten Laufs über alle Ziele (statt des flachen offsite.letzter_lauf).
	const offsiteLetzterBeginn = $derived(
		offsiteZiele.map((z) => z.letzter_lauf?.beginn ?? null).filter((b): b is string => !!b).sort().at(-1) ?? null,
	);
	const offsiteStatus = $derived.by((): { text: string; klasse: string } | null => {
		if (!offsite) return null;
		if (offsite.laeuft) return { text: 'läuft', klasse: 'badge-update' };
		if (offsite.zustand === 'ok') return { text: '● ok', klasse: 'badge-ok' };
		if (offsite.zustand === 'fehler') return { text: 'gescheitert', klasse: 'badge-warn' };
		if (offsite.zustand === 'warnung') return { text: 'veraltet', klasse: 'badge-warn' };
		return null;
	});
	const offsiteGesperrt = $derived(offsiteSendet || offsiteWartet || !offsiteDa || !!offsite?.laeuft || nichtDa);
	const gesperrt = $derived(sendet || wartet || !stand || stand.laeuft || nichtDa);

	function zeit(iso: string | null | undefined): string {
		if (!iso) return '—';
		const d = new Date(iso);
		return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' });
	}

	function eintragStatus(e: SicherungEintrag): string {
		if (e.beginn == null && e.ende == null) return 'älterer Stand, ohne Statusangaben';
		if (!e.vollstaendig) return 'unvollständig';
		return e.pruefsummen_ok === false ? 'Prüfsummen weichen ab' : 'ok';
	}

	function wartenBeenden() {
		wartet = false;
		sicherungNachfrager.stop();
	}

	function aufStartWarten() {
		wartenBeenden();
		vorherBeginn = stand?.letzter_lauf?.beginn ?? null;
		wartet = true;
		sicherungNachfrager.start();
	}

	function offsiteWartenBeenden() {
		offsiteWartet = false;
		offsiteNachfrager.stop();
	}

	$effect(() => {
		if (!offsiteWartet) return;
		const beginn = offsiteLetzterBeginn;
		if (stand?.offsite?.laeuft || (beginn && beginn !== offsiteVorherBeginn)) offsiteWartenBeenden();
	});

	async function hochladen() {
		offsiteFehler = '';
		offsiteSendet = true;
		try {
			await sicherungApi.hochladen();
			offsiteWartenBeenden();
			offsiteVorherBeginn = offsiteLetzterBeginn;
			offsiteWartet = true;
			offsiteNachfrager.start();
			await neuLaden();
		} catch (e: unknown) {
			offsiteFehler = e instanceof Error ? e.message : 'Upload konnte nicht gestartet werden';
			try { await neuLaden(); } catch { /* Stand bleibt, die Meldung steht */ }
		} finally {
			offsiteSendet = false;
		}
	}

	$effect(() => {
		if (!wartet) return;
		const beginn = stand?.letzter_lauf?.beginn ?? null;
		if (stand?.laeuft || (beginn && beginn !== vorherBeginn)) wartenBeenden();
	});

	async function jetzt() {
		fehler = '';
		sendet = true;
		try {
			await sicherungApi.jetzt();
			aufStartWarten();
			await neuLaden();
		} catch (e: unknown) {
			fehler = e instanceof Error ? e.message : 'Sicherung konnte nicht gestartet werden';
			// 409 (läuft schon, nicht eingebunden): der angezeigte Stand ist überholt.
			try { await neuLaden(); } catch { /* Stand bleibt, die Meldung steht */ }
		} finally {
			sendet = false;
		}
	}

	// Solange ein Lauf läuft, alle 10 s fragen; sonst nur beim Öffnen (Seite).
	let timer: ReturnType<typeof setInterval> | null = null;
	$effect(() => {
		if (stand?.laeuft && !timer) timer = setInterval(() => { neuLaden(); }, 10_000);
		else if (!stand?.laeuft && timer) { clearInterval(timer); timer = null; }
	});
	onDestroy(() => { if (timer) clearInterval(timer); wartenBeenden(); offsiteWartenBeenden(); });
</script>

<div class="section" use:klappbar={'system-sicherung'}>
	<div class="section-header">
		<strong>Sicherung</strong>
		{#if kopf}
			<span class="badge kopf-status {kopf.klasse}" data-testid="sicherung-kopf-status">{kopf.text}</span>
		{:else}
			<span class="kopf-status"></span>
		{/if}
		<button class="btn-small" onclick={jetzt} disabled={gesperrt}>
			{stand?.laeuft ? 'Sicherung läuft …' : sendet || wartet ? 'Sicherung startet …' : 'Jetzt sichern'}
		</button>
	</div>

	{#if fehler}<p class="fehler" role="alert">{fehler}</p>{/if}

	{#if !stand}
		<p class="hint">Lade…</p>
	{:else if nichtDa}
		<p class="hint" data-testid="sicherung-erklaerung">
			{#if stand.zustand === 'updater_alt'}
				{stand.grund ?? 'Der Updater meldet gerade keinen Sicherungsstand.'}
			{:else}
				Sicherung für das Portal nicht eingebunden{stand.grund ? `: ${stand.grund}` : '.'}
			{/if}
			Ob ein Backup läuft, kann das Portal hier deshalb nicht sehen — das heißt nicht, dass es keines gibt.
			Einrichtung: <a href={WIKI} target="_blank" rel="noopener">Backup und Wiederherstellung</a>.
		</p>
		{#if nichtEingebunden}
			<div data-testid="einbinden-befehl">
				{#if einbinden?.befehl}
					<p class="hint">Auf dem Host mit dem Installer einrichten:</p>
				{:else}
					<p class="hint">Installer auf dem Host erneut ausführen (Wiki-Verweis oben):</p>
				{/if}
				<p><code>{einbinden?.befehl ?? INSTALLER_BEFEHL}</code>
					<button class="btn-small" onclick={() => befehlKopieren(einbinden?.befehl ?? INSTALLER_BEFEHL)}>{kopiert ? 'Kopiert' : 'Kopieren'}</button></p>
				<p class="hint">Nur der Installer erneuert die systemd-Unit.</p>
			</div>
			{#if einbinden?.moeglich}
				{#if assistentOffen}
					<SicherungEinbindenAssistent {stand} {neuLaden} schliessen={() => (assistentOffen = false)} />
				{:else}
					<button class="btn-small" onclick={() => (assistentOffen = true)}>Sicherung einbinden</button>
				{/if}
			{:else if einbinden?.grund}
				<p class="hint warn" data-testid="einbinden-grund">{einbinden.grund}</p>
			{/if}
		{/if}
	{:else}
		{#if stand.grund && stand.zustand !== 'ok'}<p class="hint warn">{stand.grund}</p>{/if}
		{#if unitVeraltet && einbinden?.befehl}
			<div class="hint warn" data-testid="einbinden-unit-hinweis">
				<p>Der Timer des Hosts nutzt noch die alte systemd-Unit; der Zeitplan lässt sich so nicht aus dem Portal ändern.
					Nur der Installer erneuert sie:</p>
				<p><code>{einbinden.befehl}</code>
					<button class="btn-small" onclick={() => befehlKopieren(einbinden!.befehl!)}>{kopiert ? 'Kopiert' : 'Kopieren'}</button></p>
			</div>
		{/if}
		{#if stand.letzter_lauf}
			<p>
				Letzte: {zeit(stand.letzter_lauf.ende ?? stand.letzter_lauf.beginn)} ·
				{stand.letzter_lauf.ergebnis === 'ok' ? 'ok' : 'gescheitert'}
				{#if ausloeserName(stand.letzter_lauf.ausloeser)} · {ausloeserName(stand.letzter_lauf.ausloeser)}{/if}
				{#if stand.sicherungen[0]?.pruefsummen_ok} · Prüfsummen ✓{/if}
			</p>
			{#if stand.letzter_lauf.ergebnis !== 'ok' && stand.letzter_lauf.meldung}
				<p class="hint warn">{stand.letzter_lauf.meldung}</p>
			{/if}
		{:else}
			<p class="hint">Noch kein Lauf aufgezeichnet.</p>
		{/if}
		<p class="hint">
			Aufbewahrung: {stand.aufbewahrung_tage != null ? `${stand.aufbewahrung_tage} Tage` : '—'}
			· Ziel: {stand.ziel ?? '—'}
		</p>
		{#if skripte?.angeboten || skripteLaeuft || skripteFehlerText}
			<div class="hint warn" data-testid="skripte">
				{#if skripte?.angeboten}<p data-testid="skripte-text">{skripteText(skripte, vorlagen)}</p>{/if}
				{#if skripteAnmeldung}
					<ErneutAnmelden onBestaetigt={(token) => skripteAktualisieren(token)} onAbbrechen={() => (skripteAnmeldung = false)} />
				{:else}
					<button class="btn-small" data-testid="skripte-aktualisieren" onclick={() => (skripteAnmeldung = true)}
						disabled={skripteLaeuft || !skripte?.angeboten || skripteKanal}>
						{skripteLaeuft ? 'Skripte werden aktualisiert …' : 'Skripte aktualisieren'}
					</button>
				{/if}
				{#if skripteFehlerText}<p class="fehler" role="alert" data-testid="skripte-fehler">{skripteFehlerText}</p>{/if}
				{#if skripteKanal}
					<p data-testid="skripte-kanal">
						Die Skripte sind auf dem Stand des aktuellen Releases Ihres Update-Kanals — dieses Release enthält
						die genannten Ziele noch nicht. Sie kommen mit einem späteren Update.
					</p>
				{/if}
			</div>
		{/if}
		<SicherungVerzeichnis {stand} {neuLaden} />
		{#if stand.sicherungen.length}
			<table>
				<tbody>
					{#each stand.sicherungen as e (e.ordner)}
						<tr>
							<td><code>{e.ordner}</code></td>
							<td>{groesse(e.groesse_bytes)}</td>
							<td class:neutral={e.beginn == null && e.ende == null}>{eintragStatus(e)}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		{/if}
	{/if}

	{#if stand}
		<div class="offsite" data-testid="offsite">
			<div class="offsite-kopf">
				<strong>Kopie außer Haus</strong>
				{#if offsiteStatus}
					<span class="badge {offsiteStatus.klasse}" data-testid="offsite-status">{offsiteStatus.text}</span>
				{/if}
				<button class="btn-small" onclick={hochladen} disabled={offsiteGesperrt}>
					{offsite?.laeuft ? 'Upload läuft …' : offsiteSendet || offsiteWartet ? 'Upload startet …' : 'Jetzt hochladen'}
				</button>
			</div>
			{#if offsiteFehler}<p class="fehler" role="alert">{offsiteFehler}</p>{/if}
			{#if !offsiteDa}
				<p class="hint">
					Keine Kopie außer Haus eingerichtet.
					<a href={WIKI_OFFSITE} target="_blank" rel="noopener">Einrichtung im Wiki</a>.
				</p>
				{#if offsite?.grund && !/^nicht eingerichtet\.?$/i.test(offsite.grund)}
					<p class="hint warn" data-testid="offsite-grund">{offsite.grund}</p>
				{/if}
			{:else if offsite}
				{#if offsite.grund && offsite.zustand !== 'ok' && !offsiteZiele.length}<p class="hint warn">{offsite.grund}</p>{/if}
			{/if}
			<!-- Eine feste Stelle: mit dem ersten Ziel darf die Instanz (und der Assistent darin) nicht neu entstehen. -->
			<OffsiteZiele ziele={offsiteDa ? offsiteZiele : []} mailversand={stand.mailversand !== false} updaterDa={!nichtDa} onedriveVerfuegbar={stand.onedrive_verfuegbar === true} {neuLaden} />
			<p class="hint" data-testid="offsite-schluessel">
				Schlüssel (crypt-Passwort und Salt) und <code>rclone.conf</code> liegen nur auf dem Server —
				getrennt aufbewahren, ohne sie ist die Kopie wertlos.
			</p>
		</div>
	{/if}

	<p class="hint env-hinweis">
		⚠ Das Backup enthält die <code>.env</code> nicht — sichere sie getrennt.
	</p>
</div>

<style>
	.section { background: var(--surface-1); border: 1px solid var(--border); border-radius: 8px; padding: 1rem; margin-bottom: 1rem; box-shadow: var(--shadow); overflow-x: auto; }
	.section-header { display: flex; flex-wrap: wrap; gap: .5rem; justify-content: space-between; align-items: center; margin-bottom: .75rem; font-size: var(--text-sm); font-weight: 500; color: var(--text-1); }
	.btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-2); cursor: pointer; }
	.btn-small:disabled { opacity: .5; cursor: default; }
	.badge-update { background: rgba(210,120,30,.2); color: var(--hinweis-gelb); border: 1px solid rgba(210,120,30,.4); }
	.badge-warn { background: rgba(180,60,40,.15); color: var(--hinweis-rot); border: 1px solid rgba(180,60,40,.3); }
	code { background: var(--surface-2); padding: .1rem .3rem; border-radius: 3px; font-size: var(--text-xs); font-family: monospace; color: var(--text-1); }
	.hint { color: var(--text-muted); font-size: var(--text-sm); }
	.warn { color: var(--hinweis-rot); }
	.fehler { color: var(--hinweis-rot); font-size: var(--text-sm); }
	table { width: 100%; border-collapse: collapse; font-size: var(--text-sm); margin: .5rem 0; }
	td { padding: .2rem .5rem .2rem 0; }
	.neutral { color: var(--text-muted); }
	.offsite { border-top: 1px solid var(--border); margin-top: .75rem; padding-top: .75rem; }
	.offsite-kopf { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; justify-content: space-between; font-size: var(--text-sm); font-weight: 500; color: var(--text-1); }
	.badge-ok { background: rgba(60,160,80,.15); color: var(--hinweis-gruen); border: 1px solid rgba(60,160,80,.3); }
	.env-hinweis { margin-top: .75rem; }
	.badge { display: inline-block; padding: .15rem .5rem; border-radius: 3px; font-size: var(--text-xs); font-weight: 600; }
	.kopf-status { margin-right: auto; }
</style>
