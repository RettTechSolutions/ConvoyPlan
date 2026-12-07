<script lang="ts">
    import { onDestroy, onMount } from 'svelte';
    import { rastplaetzeApi, type RastplatzOsmAuftrag, type RastplatzOsmGruppe, type RastplatzOsmPlan } from '$lib/api';
    import { klappbar } from '$lib/klappbar/klappbar';

    /**
     * Rastplätze aus OpenStreetMap übernehmen (nur Hosting-Server). Erst die Vorschau,
     * dann „Übernehmen" — der Server rechnet den Plan dabei selbst neu, der Knopf schickt
     * nur das Land. Regeln: backend/app/services/rastplatz_osm.py.
     *
     * Beides läuft auf dem Server als Hintergrundauftrag (`rastplatz_osm_auftrag.py`): der
     * Start antwortet sofort, danach fragt die Karte alle `ABFRAGE_MS` den Stand ab. Als eine
     * lange Anfrage gab bei einem ganzen Land ein Proxy davor auf (502 ohne Text). Ein
     * laufender Auftrag wird nach dem Neuladen der Seite wieder aufgenommen.
     */
    interface Props {
        onuebernommen: () => void;
    }
    let { onuebernommen }: Props = $props();
    const ABFRAGE_MS = 2000;

    let laender = $state<{ code: string; name: string }[]>([]);
    let land = $state('DE');
    let vorschau = $state<RastplatzOsmPlan | null>(null);
    let ergebnis = $state<RastplatzOsmPlan | null>(null);
    let laeuft = $state<'' | 'vorschau' | 'uebernehmen'>('');
    let fehler = $state('');
    let zeitgeber: ReturnType<typeof setTimeout> | null = null;
    let aus = false;

    onMount(async () => {
        try { laender = await rastplaetzeApi.osmLaender(); } catch { laender = [{ code: 'DE', name: 'Deutschland' }]; }
        try {
            const a = await rastplaetzeApi.osmAuftrag();
            // Ein laufender SID-Import gehört der SID-Karte (RastplaetzeSidImport.svelte).
            if (a?.zustand === 'laeuft' && (a.quelle ?? 'osm') === 'osm') { land = a.land; verfolgen(a); }
        } catch { /* ohne Stand bleibt die Karte leer */ }
    });
    onDestroy(() => { aus = true; if (zeitgeber) clearTimeout(zeitgeber); });

    const aenderungen = (p: RastplatzOsmPlan) => p.neu.anzahl + p.aktualisiert.anzahl + p.entfernt.anzahl;

    /** Einen Auftrag bis zum Ende verfolgen; Netzfehler beim Abfragen werden dreimal hingenommen. */
    function verfolgen(a: RastplatzOsmAuftrag, fehlversuche = 0) {
        laeuft = a.art;
        if (a.zustand === 'laeuft') {
            zeitgeber = setTimeout(async () => {
                if (aus) return;
                try {
                    const neu = await rastplaetzeApi.osmAuftrag();
                    // Weg oder durch einen anderen ersetzt: nicht mehr unserer.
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
        if (a.art === 'vorschau') { vorschau = a.ergebnis; return; }
        ergebnis = a.ergebnis;
        vorschau = null;
        onuebernommen();
    }

    async function vorschauHolen() {
        laeuft = 'vorschau';
        fehler = '';
        vorschau = null;
        ergebnis = null;
        try { verfolgen(await rastplaetzeApi.osmVorschau(land)); }
        catch (e: unknown) { fehler = e instanceof Error ? e.message : 'Vorschau fehlgeschlagen'; laeuft = ''; }
    }

    async function uebernehmen() {
        if (!vorschau) return;
        const name = laender.find((l) => l.code === vorschau!.land)?.name ?? vorschau.land;
        if (!confirm(`${aenderungen(vorschau)} Änderungen aus OpenStreetMap (${name}) übernehmen? `
            + 'Instanzen bekommen sie erst mit dem nächsten veröffentlichten Stand.')) return;
        laeuft = 'uebernehmen';
        fehler = '';
        try { verfolgen(await rastplaetzeApi.osmUebernehmen(vorschau.land)); }
        catch (e: unknown) { fehler = e instanceof Error ? e.message : 'Übernehmen fehlgeschlagen'; laeuft = ''; }
    }
</script>

{#snippet gruppe(titel: string, g: RastplatzOsmGruppe, id: string)}
    {#if g.anzahl > 0}
        <li data-gruppe={id}><strong>{g.anzahl} {titel}</strong>: {g.namen.join(', ')}{#if g.anzahl > g.namen.length} …{/if}</li>
    {/if}
{/snippet}

{#snippet plan(p: RastplatzOsmPlan)}
    <ul class="plan">
        {@render gruppe('neu', p.neu, 'neu')}
        {@render gruppe('aktualisiert', p.aktualisiert, 'aktualisiert')}
        {@render gruppe('entfernt (in OSM nicht mehr vorhanden)', p.entfernt, 'entfernt')}
        {@render gruppe('von Hand geändert — bleiben, wie sie sind', p.von_hand, 'von_hand')}
        {@render gruppe('neben einem Eintrag der Redaktion — nicht angelegt', p.neben_redaktion, 'neben_redaktion')}
        <li class="leise">{p.unveraendert} unverändert</li>
    </ul>
    {#if p.entfernen_ausgesetzt}
        <div class="meldung warnung" data-testid="osm-entfernen-ausgesetzt">
            Die Antwort ist deutlich kleiner als der Bestand dieses Landes — entfernt wird diesmal nichts.
            Sieht OSM wirklich so aus, liegt es meist an einem Abbruch; später erneut versuchen.
        </div>
    {/if}
{/snippet}

<div class="section" use:klappbar={'rastplaetze-osm'} data-testid="rastplaetze-osm">
    <div class="section-header">
        <strong>Aus OpenStreetMap übernehmen</strong>
    </div>
    <p class="hint">
        Rastanlagen, Parkplätze an der Autobahn und Parkplätze für Lkw (<code>hgv</code>, <code>capacity:hgv</code>)
        eines Landes. Von Hand geänderte Einträge und Einträge der Redaktion fasst der Import nicht an. Fahrtrichtung
        kennt OSM nicht — bei Rastanlagen an der Autobahn von Hand nachtragen.
    </p>
    <p class="hint">
        Daten © OpenStreetMap-Mitwirkende, <a href="https://opendatacommons.org/licenses/odbl/" target="_blank" rel="noopener noreferrer">ODbL</a>.
        Sie gehen mit Quellenangabe hinaus und dürfen von den Empfängern unter derselben Lizenz weitergegeben werden.
    </p>

    <div class="zeile">
        <label>Land
            <select bind:value={land} disabled={laeuft !== ''}>
                {#each laender as l (l.code)}<option value={l.code}>{l.name}</option>{/each}
            </select>
        </label>
        <button class="btn-small" onclick={vorschauHolen} disabled={laeuft !== ''}>
            {laeuft === 'vorschau' ? '⏳ Fragt OSM … (bis zu einigen Minuten, die Seite darf zu)' : '🔍 Vorschau'}
        </button>
    </div>

    {#if fehler}<div class="meldung fehler" role="alert">{fehler}</div>{/if}
    {#if laeuft === 'uebernehmen' && !vorschau}
        <div class="meldung info" role="status" data-testid="osm-laeuft">⏳ Übernimmt …</div>
    {/if}

    {#if vorschau}
        <div data-testid="osm-vorschau">
            {@render plan(vorschau)}
            <button class="btn-small primaer" onclick={uebernehmen} disabled={laeuft !== '' || aenderungen(vorschau) === 0}>
                {laeuft === 'uebernehmen' ? '⏳ Übernimmt …' : 'Übernehmen'}
            </button>
            {#if aenderungen(vorschau) === 0}<span class="leise">Nichts zu übernehmen.</span>{/if}
        </div>
    {/if}

    {#if ergebnis}
        <div class="meldung info" role="status" data-testid="osm-ergebnis">
            Übernommen: {ergebnis.neu.anzahl} neu, {ergebnis.aktualisiert.anzahl} aktualisiert,
            {ergebnis.entfernt.anzahl} entfernt. Hinaus geht das erst mit „Stand veröffentlichen".
        </div>
    {/if}
</div>

<style>
    .section { background: var(--surface-1); border: 1px solid var(--border); border-radius: 8px; padding: 1rem; margin-bottom: 1rem; }
    .section-header { display: flex; justify-content: space-between; align-items: center; gap: .5rem; margin-bottom: .5rem; }
    .hint { color: var(--text-muted); font-size: var(--text-sm); margin: .3rem 0; }
    .leise { color: var(--text-muted); font-size: var(--text-sm); }
    code { background: var(--surface-2); padding: .05rem .3rem; border-radius: 3px; font-size: var(--text-xs); }
    .zeile { display: flex; gap: .6rem; align-items: flex-end; flex-wrap: wrap; margin: .5rem 0; }
    label { display: flex; flex-direction: column; gap: .2rem; font-size: var(--text-sm); color: var(--text-2); }
    select { padding: .3rem .4rem; border-radius: 4px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); }
    .plan { margin: .4rem 0; padding-left: 1.1rem; font-size: var(--text-sm); color: var(--text-2); }
    .meldung { padding: .45rem .7rem; border-radius: 6px; font-size: var(--text-sm); margin: .4rem 0; color: var(--text-1); }
    .meldung.fehler { background: rgba(239, 68, 68, .14); border: 1px solid rgba(239, 68, 68, .5); }
    .meldung.warnung { background: rgba(245, 158, 11, .14); border: 1px solid rgba(245, 158, 11, .5); }
    .meldung.info { background: rgba(59, 130, 246, .12); border: 1px solid rgba(59, 130, 246, .45); }
    .btn-small { padding: .3rem .6rem; font-size: .8rem; border-radius: 6px; cursor: pointer; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); }
    .btn-small:disabled { opacity: .5; cursor: default; }
    .btn-small.primaer { background: var(--color-primary, #2563eb); color: #fff; border-color: transparent; }
</style>
