<script lang="ts">
    import { onDestroy, onMount } from 'svelte';
    import {
        rastplaetzeApi,
        type RastplatzOsmGruppe,
        type RastplatzSidAuftrag,
        type RastplatzSidPlan,
        type RastplatzSidStand,
    } from '$lib/api';
    import { klappbar } from '$lib/klappbar/klappbar';

    /**
     * Rastplätze aus dem Stellplatz-Informationsdienst (SID) von Toll Collect übernehmen
     * (nur Hosting-Server). Wie beim OSM-Import erst Vorschau, dann Übernehmen, beides als
     * Hintergrundauftrag. Regeln: backend/app/services/rastplatz_sid.py.
     *
     * Die Freigabe entscheidet, ob SID-Daten hinausgehen (Datenstand, Empfehlung). Sie gehört
     * erst eingeschaltet, wenn die Empfänger an die Nutzungsbedingungen von Toll Collect
     * gebunden sind; deshalb steht der Hinweis direkt am Schalter.
     */
    interface Props {
        onuebernommen: () => void;
    }
    let { onuebernommen }: Props = $props();
    const ABFRAGE_MS = 2000;
    const BEDINGUNGEN = 'https://company.toll-collect.de/go/sid-agb-lb';

    let stand = $state<RastplatzSidStand | null>(null);
    let vorschau = $state<RastplatzSidPlan | null>(null);
    let ergebnis = $state<RastplatzSidPlan | null>(null);
    let laeuft = $state<'' | 'vorschau' | 'uebernehmen' | 'freigabe' | 'entfernen'>('');
    let fehler = $state('');
    let meldung = $state('');
    let zeitgeber: ReturnType<typeof setTimeout> | null = null;
    let aus = false;

    async function standLaden() {
        try { stand = await rastplaetzeApi.sidStand(); }
        catch (e: unknown) { fehler = e instanceof Error ? e.message : 'Stand nicht abrufbar'; }
    }

    onMount(async () => {
        await standLaden();
        try {
            const a = await rastplaetzeApi.sidAuftrag();
            if (a?.zustand === 'laeuft' && a.quelle === 'sid') verfolgen(a);
        } catch { /* ohne Stand bleibt die Karte leer */ }
    });
    onDestroy(() => { aus = true; if (zeitgeber) clearTimeout(zeitgeber); });

    const aenderungen = (p: RastplatzSidPlan) => p.neu.anzahl + p.angehaengt.anzahl + p.aktualisiert.anzahl + p.entfernt.anzahl;

    function verfolgen(a: RastplatzSidAuftrag, fehlversuche = 0) {
        laeuft = a.art;
        if (a.zustand === 'laeuft') {
            zeitgeber = setTimeout(async () => {
                if (aus) return;
                try {
                    const neu = await rastplaetzeApi.sidAuftrag();
                    if (!neu || neu.id !== a.id) { laeuft = ''; fehler = 'Der Import-Auftrag ist verschwunden — bitte erneut starten.'; return; }
                    verfolgen(neu);
                } catch (e: unknown) {
                    if (fehlversuche >= 2) { laeuft = ''; fehler = e instanceof Error ? e.message : 'Stand nicht abrufbar'; return; }
                    verfolgen(a, fehlversuche + 1);
                }
            }, ABFRAGE_MS);
            return;
        }
        laeuft = '';
        if (a.zustand === 'fehler') { fehler = a.fehler ?? 'Import fehlgeschlagen'; return; }
        const plan = a.ergebnis as RastplatzSidPlan | null;
        if (a.art === 'vorschau') { vorschau = plan; return; }
        ergebnis = plan;
        vorschau = null;
        void standLaden();
        onuebernommen();
    }

    function zuruecksetzen() { fehler = ''; meldung = ''; vorschau = null; ergebnis = null; }

    async function vorschauHolen() {
        zuruecksetzen();
        laeuft = 'vorschau';
        try { verfolgen(await rastplaetzeApi.sidVorschau()); }
        catch (e: unknown) { fehler = e instanceof Error ? e.message : 'Vorschau fehlgeschlagen'; laeuft = ''; }
    }

    async function uebernehmen() {
        if (!vorschau) return;
        if (!confirm(`${aenderungen(vorschau)} Änderungen aus dem Stellplatz-Informationsdienst übernehmen? `
            + 'Hinaus gehen sie erst mit Freigabe und dem nächsten veröffentlichten Stand.')) return;
        laeuft = 'uebernehmen';
        fehler = '';
        try { verfolgen(await rastplaetzeApi.sidUebernehmen()); }
        catch (e: unknown) { fehler = e instanceof Error ? e.message : 'Übernehmen fehlgeschlagen'; laeuft = ''; }
    }

    async function freigabe(wert: boolean) {
        if (wert && !confirm('SID-Daten freigeben? Sie gehen dann mit dem nächsten veröffentlichten Stand an alle '
            + 'Instanzen und in die Empfehlung dieses Servers. Voraussetzung: Die Empfänger sind vertraglich an die '
            + 'Nutzungsbedingungen von Toll Collect gebunden (Ziffer 4.3).')) return;
        laeuft = 'freigabe';
        fehler = '';
        meldung = '';
        try {
            stand = await rastplaetzeApi.sidFreigabe(wert);
            meldung = wert ? 'Freigegeben. Hinaus geht es mit „Stand veröffentlichen".'
                : 'Zurückgehalten. Instanzen verlieren die SID-Daten mit dem nächsten veröffentlichten Stand.';
            onuebernommen();
        } catch (e: unknown) { fehler = e instanceof Error ? e.message : 'Fehlgeschlagen'; }
        finally { laeuft = ''; }
    }

    async function entfernen() {
        if (!confirm('Alle Daten aus dem Stellplatz-Informationsdienst entfernen? Eigene SID-Einträge werden gelöscht '
            + '(auch von Hand geänderte), angehängte Teile gelöst, die Freigabe ausgeschaltet. Redaktion und OSM bleiben.')) return;
        zuruecksetzen();
        laeuft = 'entfernen';
        try {
            stand = await rastplaetzeApi.sidEntfernen();
            meldung = 'Entfernt. Instanzen verlieren die SID-Daten mit dem nächsten veröffentlichten Stand.';
            onuebernommen();
        } catch (e: unknown) { fehler = e instanceof Error ? e.message : 'Fehlgeschlagen'; }
        finally { laeuft = ''; }
    }
</script>

{#snippet gruppe(titel: string, g: RastplatzOsmGruppe, id: string)}
    {#if g.anzahl > 0}
        <li data-gruppe={id}><strong>{g.anzahl} {titel}</strong>: {g.namen.join(', ')}{#if g.anzahl > g.namen.length} …{/if}</li>
    {/if}
{/snippet}

<div class="section" use:klappbar={'rastplaetze-sid'} data-testid="rastplaetze-sid">
    <div class="section-header">
        <strong>Aus dem Stellplatz-Informationsdienst (SID) übernehmen</strong>
        {#if stand}
            <span class="abzeichen" class:an={stand.freigegeben} data-testid="sid-freigabe-abzeichen">
                {stand.freigegeben ? 'freigegeben' : 'zurückgehalten'}
            </span>
        {/if}
    </div>
    <p class="hint">
        Rastanlagen und Autohöfe an deutschen Autobahnen mit offizieller Zahl der Lkw-Stellplätze und Straße mit Fernziel
        je Zufahrt — beides kennt OpenStreetMap meist nicht. Liegt eine Anlage neben einem vorhandenen Eintrag, ergänzt sie
        ihn nur, wo etwas fehlt; überschrieben wird nichts. Sonst wird sie ein eigener Eintrag.
    </p>

    {#if stand && !stand.eingerichtet}
        <p class="hint" data-testid="sid-nicht-eingerichtet">
            Kein Abonnement eingetragen: <code>SID_STATISCH_URL</code> (HTTPS-Abruf-URL aus der Mobilithek) in die
            <code>.env</code>; authentifiziert wird mit <code>OPENDATA_TRAFFIC_CLIENT_CERT</code>.
        </p>
    {:else if stand}
        <p class="stand" data-testid="sid-stand">
            {stand.eigene} eigene Einträge, {stand.angehaengt} ergänzte · Quelle: {stand.quelle}
        </p>
        <div class="zeile">
            <button class="btn-small" onclick={vorschauHolen} disabled={laeuft !== ''}>
                {laeuft === 'vorschau' ? '⏳ Holt den Stand …' : '🔍 Vorschau'}
            </button>
        </div>
    {/if}

    {#if fehler}<div class="meldung fehler" role="alert">{fehler}</div>{/if}
    {#if meldung}<div class="meldung info" role="status">{meldung}</div>{/if}
    {#if laeuft === 'uebernehmen' && !vorschau}
        <div class="meldung info" role="status" data-testid="sid-laeuft">⏳ Übernimmt …</div>
    {/if}

    {#if vorschau}
        <div data-testid="sid-vorschau">
            <ul class="plan">
                {@render gruppe('neu', vorschau.neu, 'neu')}
                {@render gruppe('ergänzen einen vorhandenen Eintrag', vorschau.angehaengt, 'angehaengt')}
                {@render gruppe('aktualisiert', vorschau.aktualisiert, 'aktualisiert')}
                {@render gruppe('entfernt (im SID nicht mehr vorhanden)', vorschau.entfernt, 'entfernt')}
                {@render gruppe('von Hand geändert — bleiben, wie sie sind', vorschau.von_hand, 'von_hand')}
                <li class="leise">{vorschau.unveraendert} unverändert</li>
            </ul>
            {#if vorschau.entfernen_ausgesetzt}
                <div class="meldung warnung" data-testid="sid-entfernen-ausgesetzt">
                    Der Stand ist deutlich kleiner als der Bestand — entfernt wird diesmal nichts.
                </div>
            {/if}
            <button class="btn-small primaer" onclick={uebernehmen} disabled={laeuft !== '' || aenderungen(vorschau) === 0}>
                {laeuft === 'uebernehmen' ? '⏳ Übernimmt …' : 'Übernehmen'}
            </button>
            {#if aenderungen(vorschau) === 0}<span class="leise">Nichts zu übernehmen.</span>{/if}
        </div>
    {/if}

    {#if ergebnis}
        <div class="meldung info" role="status" data-testid="sid-ergebnis">
            Übernommen: {ergebnis.neu.anzahl} neu, {ergebnis.angehaengt.anzahl} ergänzt, {ergebnis.aktualisiert.anzahl}
            aktualisiert, {ergebnis.entfernt.anzahl} entfernt.
            {stand?.freigegeben ? 'Hinaus geht das mit „Stand veröffentlichen".' : 'Hinaus geht es erst nach der Freigabe.'}
        </div>
    {/if}

    {#if stand && (stand.eigene > 0 || stand.angehaengt > 0 || stand.freigegeben)}
        <div class="freigabe" data-testid="sid-freigabe">
            <p class="hint">
                <strong>Nutzungsbedingungen von Toll Collect</strong>
                (<a href={BEDINGUNGEN} target="_blank" rel="noopener noreferrer">Version 1.0</a>): kostenlos, auch
                kommerziell, mit Quellenangabe. Wer die Daten an Dritte weitergibt — hier an Kundeninstanzen und an
                die Nutzer dieses Servers —, muss sie über Bedingungen und Qualität informieren und vertraglich zur
                Einhaltung verpflichten. Freigeben erst, wenn das in Lizenz- bzw. Kundenbedingungen steht. Die
                Oberfläche nennt die Quelle von selbst.
            </p>
            <div class="zeile">
                {#if stand.freigegeben}
                    <button class="btn-small" onclick={() => freigabe(false)} disabled={laeuft !== ''}>Zurückhalten</button>
                {:else}
                    <button class="btn-small" onclick={() => freigabe(true)} disabled={laeuft !== ''}>Freigeben …</button>
                {/if}
                <button class="btn-small gefahr" onclick={entfernen} disabled={laeuft !== ''} data-testid="sid-entfernen">
                    Alles aus dem SID entfernen …
                </button>
            </div>
        </div>
    {/if}
</div>

<style>
    .section { background: var(--surface-1); border: 1px solid var(--border); border-radius: 8px; padding: 1rem; margin-bottom: 1rem; }
    .section-header { display: flex; justify-content: space-between; align-items: center; gap: .5rem; margin-bottom: .5rem; flex-wrap: wrap; }
    .abzeichen { font-size: .7rem; padding: .05rem .4rem; border-radius: 3px; background: var(--surface-2); color: var(--text-2); }
    .abzeichen.an { background: rgba(34, 197, 94, .18); }
    .hint { color: var(--text-muted); font-size: var(--text-sm); margin: .3rem 0; }
    .hint a { color: inherit; }
    .stand { font-size: var(--text-sm); color: var(--text-2); margin: .4rem 0; }
    .leise { color: var(--text-muted); font-size: var(--text-sm); }
    code { background: var(--surface-2); padding: .05rem .3rem; border-radius: 3px; font-size: var(--text-xs); }
    .zeile { display: flex; gap: .6rem; align-items: flex-end; flex-wrap: wrap; margin: .5rem 0; }
    .freigabe { border-top: 1px solid var(--border); margin-top: .6rem; padding-top: .4rem; }
    .plan { margin: .4rem 0; padding-left: 1.1rem; font-size: var(--text-sm); color: var(--text-2); }
    .meldung { padding: .45rem .7rem; border-radius: 6px; font-size: var(--text-sm); margin: .4rem 0; color: var(--text-1); }
    .meldung.fehler { background: rgba(239, 68, 68, .14); border: 1px solid rgba(239, 68, 68, .5); }
    .meldung.warnung { background: rgba(245, 158, 11, .14); border: 1px solid rgba(245, 158, 11, .5); }
    .meldung.info { background: rgba(59, 130, 246, .12); border: 1px solid rgba(59, 130, 246, .45); }
    .btn-small { padding: .3rem .6rem; font-size: .8rem; border-radius: 6px; cursor: pointer; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); }
    .btn-small:disabled { opacity: .5; cursor: default; }
    .btn-small.primaer { background: var(--color-primary, #2563eb); color: #fff; border-color: transparent; }
    .btn-small.gefahr { border-color: rgba(239, 68, 68, .5); }
</style>
