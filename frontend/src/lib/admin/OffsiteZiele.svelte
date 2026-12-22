<!--
	Liste der Ziele der Kopie außer Haus (Admin → System → Sicherung, `offsite.ziele`).
	Pausieren, Fortsetzen, Entfernen, Abbrechen und Aufbewahrung/Modus ändern gehen als Auftrag
	an den Updater. Ob eine Änderung die Wartezeit von 24 Stunden braucht, entscheidet allein das
	Backend: die Anfrage geht zuerst ohne Bestätigung, bei 403 `bestaetigung_noetig` meldet sich der
	Superadmin erneut an und dieselbe Anfrage wird wiederholt. Entfernen löscht nur die
	Konfiguration auf dem Server; am Ziel wird nichts gelöscht. Nie ein Download.
	„Ziel hinzufügen“ öffnet den Assistenten (`OffsiteZielAssistent`); der Knopf steht auch bei
	leerer Liste da und ist ohne Mailversand oder ohne erreichbaren Updater gesperrt, mit Begründung.
	Der Name der Art kommt aus dem Register (`vorlage`, `GET …/offsite/arten`); ein Schlüssel, den
	das Register nicht kennt, steht als er selbst da. „Zugang ändern“ gibt es für `rclone_typ` mit den
	Feldern der Vorlage: leer heißt „bleibt“, Passwort und Salt der Verschlüsselung bleiben ohnehin.
-->
<script lang="ts">
	import { onDestroy } from 'svelte';
	import { sicherungApi, type OffsiteZiel, type ZielAendernBody } from '$lib/api';
	import ErneutAnmelden from './ErneutAnmelden.svelte';
	import OffsiteZielAssistent from './OffsiteZielAssistent.svelte';
	import OffsiteZielFelder from './OffsiteZielFelder.svelte';
	import {
		auftragAbwarten, fehlerGrund, fehlerText, geheimeLeeren, GRUND_NICHT_ANGEBOTEN, groesse, paarFehler, SCHUTZ_TEXT,
		TOKEN_GRUENDE, zielBody, zielName, type Vorlage,
	} from './sicherung';

	let { ziele, mailversand = true, updaterDa = true, onedriveVerfuegbar = false, neuLaden }: {
		ziele: OffsiteZiel[];
		mailversand?: boolean;
		/** Ohne eingebundenen Updater lässt sich nichts anlegen (das Backend antwortet 503). */
		updaterDa?: boolean;
		/** `onedrive_verfuegbar` des Status: nur dann bietet der Assistent OneDrive an. */
		onedriveVerfuegbar?: boolean;
		neuLaden: () => Promise<void>;
	} = $props();

	const NACHFRAGEN_MS = 1_500;
	const HOECHSTENS_MS = 60_000;

	let beschaeftigt = $state<string | null>(null); // Ziel-ID mit laufender Aktion
	let fehler = $state('');
	let kein_mailversand = $state(false);
	let hinweis = $state('');
	let entfernenId = $state<string | null>(null);
	let aendernId = $state<string | null>(null);
	let tage = $state('');
	let modus = $state<'anbieter' | 'server'>('server');
	let anmeldung = $state<{ id: string; body: ZielAendernBody } | null>(null);
	let assistentOffen = $state(false);
	/** Register der Ziele (Namen, Felder für „Zugang ändern“); `null`, solange nicht geladen. */
	let vorlagen = $state<Vorlage[] | null>(null);
	let vorlagenAngefragt = false;
	/** Zugang ändern (nur `rclone_typ`): Werte sind Zugangsdaten, sie leben nur hier und werden geleert. */
	let zugangOffen = $state(false);
	let zugangWerte = $state<Record<string, string>>({});
	let zugangTokenFehler = $state('');
	let weg = false;
	onDestroy(() => { weg = true; zugangLeeren(); });

	$effect(() => {
		if (vorlagenAngefragt || !ziele.some((z) => z.vorlage || z.art === 'rclone_typ')) return;
		vorlagenAngefragt = true;
		sicherungApi.offsiteArten()
			.then((a) => { if (!weg) vorlagen = a.vorlagen; })
			.catch(() => { /* ohne Register stehen die Schlüssel da */ });
	});

	/** Die Vorlage eines `rclone_typ`-Ziels, deren Felder „Zugang ändern“ zeigt. */
	function zugangVorlage(z: OffsiteZiel): Vorlage | null {
		if (z.art !== 'rclone_typ' || !z.vorlage) return null;
		return vorlagen?.find((v) => v.schluessel === z.vorlage && v.weg === 'rclone_typ') ?? null;
	}

	function zugangOeffnen(v: Vorlage) {
		zugangWerte = Object.fromEntries([...v.felder, ...(v.basis ? [v.basis] : [])].map((f) => [f.schluessel, '']));
		zugangTokenFehler = '';
		zugangOffen = true;
	}

	function zugangLeeren() {
		zugangOffen = false;
		zugangWerte = {};
		zugangTokenFehler = '';
		if (anmeldung?.body.rclone_typ) anmeldung = null;
	}

	/** Zugang ändern: genau die Felder der Vorlage, leere weggelassen, immer mit `vorlage`. */
	function zugangAenderung(v: Vorlage): ZielAendernBody {
		const { art: _art, ...zugang } = zielBody(v, zugangWerte, v.basis ? zugangWerte[v.basis.schluessel] : undefined);
		return zugang;
	}

	const zugangLeer = (v: Vorlage) => Object.keys(zugangAenderung(v).rclone_typ?.felder ?? {}).length === 0
		&& !zugangAenderung(v).rclone_typ?.basis;

	const mailHinweis = $derived(!mailversand || kein_mailversand);

	function zeit(iso: string | null | undefined): string {
		if (!iso) return '—';
		const d = new Date(iso);
		return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' });
	}

	function zustandBadge(z: OffsiteZiel): { text: string; klasse: string } {
		switch (z.zustand) {
			case 'ok': return { text: '● ok', klasse: 'badge-ok' };
			case 'fehler': return { text: 'gescheitert', klasse: 'badge-warn' };
			case 'warnung': return { text: 'veraltet', klasse: 'badge-warn' };
			case 'pausiert': return { text: 'pausiert', klasse: 'badge-update' };
			case 'wartend': return { text: 'wartet', klasse: 'badge-update' };
			default: return { text: z.zustand, klasse: '' };
		}
	}

	const wartend = (z: OffsiteZiel) => z.zustand === 'wartend' || z.aenderung_ab != null;

	/** Führt eine Aktion aus, wartet auf den Auftrag und lädt neu. */
	async function ausfuehren(id: string, aktion: () => Promise<{ auftrag: string }>, fallback: string): Promise<boolean> {
		fehler = '';
		hinweis = '';
		kein_mailversand = false;
		beschaeftigt = id;
		try {
			const { auftrag } = await aktion();
			await neuLaden();
			const ergebnis = await auftragAbwarten(auftrag, { intervallMs: NACHFRAGEN_MS, hoechstensMs: HOECHSTENS_MS });
			if (weg) return false;
			if (ergebnis === 'zeitueberschreitung') {
				fehler = 'Der Updater hat noch nicht geantwortet — der Auftrag kann später noch greifen.';
			} else if (ergebnis.status === 'verfallen' || ergebnis.ok === false) {
				fehler = ergebnis.meldung || 'Der Updater hat den Auftrag abgelehnt.';
			}
			await neuLaden();
			return !fehler;
		} catch (e: unknown) {
			if (fehlerGrund(e) === 'kein_mailversand') kein_mailversand = true;
			else fehler = fehlerText(e, fallback);
			try { await neuLaden(); } catch { /* Stand bleibt, die Meldung steht */ }
			return false;
		} finally {
			if (!weg) beschaeftigt = null;
		}
	}

	const pausieren = (z: OffsiteZiel) => ausfuehren(z.id, () => sicherungApi.zielPausieren(z.id), 'Pausieren ist fehlgeschlagen.');
	const fortsetzen = (z: OffsiteZiel) => ausfuehren(z.id, () => sicherungApi.zielFortsetzen(z.id), 'Fortsetzen ist fehlgeschlagen.');
	const abbrechen = (z: OffsiteZiel) => ausfuehren(z.id, () => sicherungApi.zielAbbrechen(z.id), 'Abbrechen ist fehlgeschlagen.');

	async function entfernen(z: OffsiteZiel) {
		entfernenId = null;
		await ausfuehren(z.id, () => sicherungApi.zielEntfernen(z.id), 'Entfernen ist fehlgeschlagen.');
	}

	function aendernOeffnen(z: OffsiteZiel) {
		zugangLeeren();
		aendernId = z.id;
		tage = z.aufbewahrung_tage != null ? String(z.aufbewahrung_tage) : '';
		modus = z.modus ?? 'server';
		anmeldung = null;
		fehler = '';
	}

	function aenderung(z: OffsiteZiel): ZielAendernBody {
		const body: ZielAendernBody = {};
		const n = Number(tage);
		if (tage.trim() !== '' && Number.isInteger(n) && n !== z.aufbewahrung_tage) body.aufbewahrung_tage = n;
		if (modus !== z.modus) body.loeschen = modus;
		return body;
	}

	const tageGueltig = (n: string) => n.trim() !== '' && Number.isInteger(Number(n)) && Number(n) > 0;

	async function speichern(z: OffsiteZiel, bestaetigung?: string, neu?: ZielAendernBody) {
		const body = anmeldung?.id === z.id && bestaetigung ? anmeldung.body : (neu ?? aenderung(z));
		if (Object.keys(body).length === 0) return;
		const mitZugang = !!body.rclone_typ;
		fehler = '';
		zugangTokenFehler = '';
		hinweis = '';
		kein_mailversand = false;
		beschaeftigt = z.id;
		try {
			const antwort = await sicherungApi.zielAendern(z.id, body, bestaetigung);
			anmeldung = null;
			aendernId = null;
			if (mitZugang) zugangLeeren();
			if (antwort.wartend) {
				hinweis = `Die Änderung wartet bis ${zeit(antwort.aktiv_ab)}.`;
			}
			await neuLaden();
			const ergebnis = await auftragAbwarten(antwort.auftrag, { intervallMs: NACHFRAGEN_MS, hoechstensMs: HOECHSTENS_MS });
			if (weg) return;
			if (ergebnis !== 'zeitueberschreitung' && (ergebnis.status === 'verfallen' || ergebnis.ok === false)) {
				fehler = ergebnis.meldung || 'Der Updater hat den Auftrag abgelehnt.';
			}
			await neuLaden();
		} catch (e: unknown) {
			const grund = fehlerGrund(e);
			// Zugangsdaten nie im Formular stehen lassen, auch nicht nach 5xx oder Netzabbruch:
			// eine verlangte Bestätigung wiederholt den gemerkten Körper (`anmeldung`), nicht das Formular.
			if (mitZugang) {
				const zv = zugangVorlage(z);
				if (zv) geheimeLeeren(zv, zugangWerte);
			}
			if (grund === 'bestaetigung_noetig') {
				anmeldung = { id: z.id, body };
			} else if (grund === 'kein_mailversand') {
				kein_mailversand = true;
			} else if (mitZugang && grund && TOKEN_GRUENDE.includes(grund)) {
				anmeldung = null;
				zugangTokenFehler = fehlerText(e, 'Das Token wurde nicht angenommen.');
			} else {
				fehler = fehlerText(e, 'Die Änderung ist fehlgeschlagen.');
				try { await neuLaden(); } catch { /* Stand bleibt */ }
			}
		} finally {
			if (!weg) beschaeftigt = null;
		}
	}
</script>

<div data-testid="offsite-ziele">
	{#if mailHinweis}
		<p class="hint warn" data-testid="offsite-kein-mailversand">
			Ohne E-Mail-Versand lassen sich keine Ziele anlegen oder Zugänge ändern. Zuerst unter
			Admin → System → E-Mail einrichten — oder auf dem Host <code>scripts/offsite-einrichten.sh</code> ausführen.
		</p>
	{/if}
	{#if fehler}<p class="fehler" role="alert">{fehler}</p>{/if}
	{#if hinweis}<p class="hint" role="status" data-testid="offsite-hinweis">{hinweis}</p>{/if}

	<ul class="ziele">
		{#each ziele as z (z.id)}
			{@const badge = zustandBadge(z)}
			{@const zv = zugangVorlage(z)}
			<li class="ziel" data-testid="offsite-ziel" data-ziel-id={z.id}>
				<div class="ziel-kopf">
					<strong>{z.name}</strong>
					<span class="hint" data-testid="ziel-art">{zielName(z, vorlagen)}</span>
					<span class="badge {badge.klasse}" data-testid="ziel-zustand">{badge.text}</span>
				</div>
				{#if z.grund && z.zustand !== 'ok'}<p class="hint warn">{z.grund}</p>{/if}
				{#if z.aktiv_ab && z.zustand === 'wartend'}
					<p class="hint" data-testid="ziel-wartet">Wartet bis {zeit(z.aktiv_ab)}</p>
				{/if}
				{#if z.aenderung_ab}
					<p class="hint" data-testid="ziel-aenderung-wartet">Änderung wartet bis {zeit(z.aenderung_ab)}</p>
				{/if}
				{#if z.art === 'sftp' && z.hostkey}
					<p class="hint">Host-Key: <code data-testid="ziel-hostkey">{z.hostkey}</code></p>
				{/if}
				<p class="hint">verschlüsselt (rclone crypt){#if z.aufbewahrung_tage != null} · Aufbewahrung {z.aufbewahrung_tage} Tage{/if}</p>
				{#if z.modus}<p class="hint" data-testid="offsite-schutz">Schutz: {SCHUTZ_TEXT[z.modus]}</p>{/if}
				{#if z.letzter_lauf}
					<p>
						Letzte Übertragung: {zeit(z.letzter_lauf.ende ?? z.letzter_lauf.beginn)} ·
						{z.letzter_lauf.ergebnis === 'ok'
							? `${z.letzter_lauf.ordner_neu ?? 0} Ordner · ${groesse(z.letzter_lauf.bytes_neu)}`
							: 'gescheitert'}
					</p>
					{#if z.letzter_lauf.ergebnis !== 'ok' && z.letzter_lauf.meldung}
						<p class="hint warn">{z.letzter_lauf.meldung}</p>
					{/if}
				{/if}
				{#if z.letzte_erfolgreiche}
					<p class="hint" data-testid="ziel-erfolgreiche">Letzte erfolgreiche: {zeit(z.letzte_erfolgreiche)}</p>
				{/if}

				<div class="knoepfe">
					{#if z.pausiert}
						<button class="btn-small" onclick={() => fortsetzen(z)} disabled={beschaeftigt !== null}>Fortsetzen</button>
					{:else}
						<button class="btn-small" onclick={() => pausieren(z)} disabled={beschaeftigt !== null}>Pausieren</button>
					{/if}
					{#if wartend(z)}
						<button class="btn-small" onclick={() => abbrechen(z)} disabled={beschaeftigt !== null}>Abbrechen</button>
					{/if}
					<button class="btn-small" onclick={() => aendernOeffnen(z)} disabled={beschaeftigt !== null || z.aenderung_ab != null}>Ändern</button>
					<button class="btn-small" onclick={() => (entfernenId = z.id)} disabled={beschaeftigt !== null}>Entfernen</button>
					{#if beschaeftigt === z.id}<span class="hint">Auftrag läuft …</span>{/if}
				</div>

				{#if entfernenId === z.id}
					<div class="rueckfrage" role="alertdialog" aria-label="Ziel entfernen" data-testid="ziel-entfernen-frage">
						<p>„{z.name}“ entfernen? Am Ziel wird nichts gelöscht. Nur die Einrichtung auf dem Server entfällt.</p>
						<button class="btn-small" onclick={() => entfernen(z)}>Ja, entfernen</button>
						<button class="btn-small" onclick={() => (entfernenId = null)}>Nein</button>
					</div>
				{/if}

				{#if aendernId === z.id}
					<div class="aendern" data-testid="ziel-aendern">
						<label>Aufbewahrung (Tage)
							<input type="text" inputmode="numeric" bind:value={tage} data-testid="ziel-tage" />
						</label>
						<label>Löschen
							<select bind:value={modus} data-testid="ziel-modus">
								{#if z.art === 's3' || z.modus === 'anbieter'}
									<option value="anbieter">durch den Anbieter</option>
								{/if}
								<option value="server">durch den Server</option>
							</select>
						</label>
						{#if zv && !anmeldung}
							{#if !zugangOffen}
								<button class="btn-small" onclick={() => zugangOeffnen(zv)} disabled={beschaeftigt !== null}
									data-testid="zugang-aendern">Zugang ändern</button>
							{:else}
								<div class="zugang" data-testid="zugang-formular">
									<p class="hint">
										Zugang zu {zv.name}: leer gelassene Felder bleiben, wie sie sind. Passwort und Salt der
										Verschlüsselung bleiben ebenfalls.
									</p>
									{#if !zv.angeboten}<p class="hint warn" data-testid="zugang-grund">{zv.grund || GRUND_NICHT_ANGEBOTEN}</p>{/if}
									<OffsiteZielFelder vorlage={zv} bind:werte={zugangWerte} aendern tokenFehler={zugangTokenFehler} />
									<div class="knoepfe">
										<button class="btn-small" onclick={() => speichern(z, undefined, zugangAenderung(zv))}
											disabled={beschaeftigt !== null || !zv.angeboten || zugangLeer(zv) || Object.keys(paarFehler(zv, zugangWerte)).length > 0}
											data-testid="zugang-speichern">Zugang speichern</button>
										<button class="btn-small" onclick={zugangLeeren}>Verwerfen</button>
									</div>
								</div>
							{/if}
						{:else if z.art === 'rclone_typ' && vorlagen && !zv}
							<p class="hint" data-testid="zugang-am-host">Den Zugang dieses Ziels ändern Sie auf dem Server mit <code>scripts/offsite-einrichten.sh</code>.</p>
						{/if}
						{#if anmeldung?.id === z.id}
							<p class="hint warn" data-testid="ziel-24h-hinweis">
								Diese Änderung wird erst nach 24 Stunden wirksam; alle Superadmins bekommen eine Mail.
							</p>
							<ErneutAnmelden
								onBestaetigt={(token) => speichern(z, token)}
								onAbbrechen={() => (anmeldung = null)} />
						{:else}
							<button class="btn-small" onclick={() => speichern(z)}
								disabled={beschaeftigt !== null || !tageGueltig(tage) || Object.keys(aenderung(z)).length === 0}>Speichern</button>
							<button class="btn-small" onclick={() => { zugangLeeren(); aendernId = null; }}>Schließen</button>
						{/if}
					</div>
				{/if}
			</li>
		{/each}
	</ul>

	{#if assistentOffen}
		<OffsiteZielAssistent
			{neuLaden}
			{onedriveVerfuegbar}
			schliessen={() => (assistentOffen = false)}
			onKeinMailversand={() => (kein_mailversand = true)} />
	{:else}
		<button class="btn-small" onclick={() => { fehler = ''; hinweis = ''; assistentOffen = true; }}
			disabled={mailHinweis || !updaterDa || beschaeftigt !== null}
			title={mailHinweis ? 'Ohne E-Mail-Versand lassen sich keine Ziele anlegen.' : !updaterDa ? 'Der Updater meldet gerade keinen Sicherungsstand.' : undefined}
			data-testid="ziel-hinzufuegen">Ziel hinzufügen</button>
		{#if !updaterDa && !mailHinweis}
			<p class="hint">Ziele lassen sich anlegen, sobald der Updater einen Sicherungsstand meldet.</p>
		{/if}
	{/if}
</div>

<style>
	.ziele { list-style: none; margin: .5rem 0; padding: 0; display: flex; flex-direction: column; gap: .5rem; }
	.ziel { border: 1px solid var(--border); border-radius: 6px; padding: .5rem .75rem; font-size: var(--text-sm); }
	.ziel p { margin: .15rem 0; }
	.ziel-kopf { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; color: var(--text-1); }
	.knoepfe { display: flex; flex-wrap: wrap; gap: .4rem; align-items: center; margin-top: .4rem; }
	.rueckfrage, .aendern, .zugang { margin-top: .5rem; padding: .5rem; background: var(--surface-2); border-radius: 4px; display: flex; flex-direction: column; gap: .4rem; align-items: flex-start; }
	.zugang { padding: 0; width: 100%; }
	.aendern label { display: flex; flex-direction: column; font-size: var(--text-xs); color: var(--text-muted); gap: .15rem; }
	.btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-2); cursor: pointer; }
	.btn-small:disabled { opacity: .5; cursor: default; }
	.hint { color: var(--text-muted); font-size: var(--text-sm); }
	.warn { color: var(--hinweis-rot); }
	.fehler { color: var(--hinweis-rot); font-size: var(--text-sm); }
	code { background: var(--surface-2); padding: .1rem .3rem; border-radius: 3px; font-size: var(--text-xs); font-family: monospace; color: var(--text-1); }
	.badge { display: inline-block; padding: .15rem .5rem; border-radius: 3px; font-size: var(--text-xs); font-weight: 600; }
	.badge-ok { background: rgba(60,160,80,.15); color: var(--hinweis-gruen); border: 1px solid rgba(60,160,80,.3); }
	.badge-warn { background: rgba(180,60,40,.15); color: var(--hinweis-rot); border: 1px solid rgba(180,60,40,.3); }
	.badge-update { background: rgba(210,120,30,.2); color: var(--hinweis-gelb); border: 1px solid rgba(210,120,30,.4); }
</style>
