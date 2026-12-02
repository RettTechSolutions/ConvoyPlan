<script lang="ts">
    import { datenstandApi, type DatenstandAenderungen, type DatenstandUebersicht } from '$lib/api';
    import { klappbar } from '$lib/klappbar/klappbar';

    /**
     * Datenstand eines gepflegten Datensatzes veröffentlichen (Hosting-Server). Selbst
     * gehostete Instanzen bekommen nur, was hier veröffentlicht ist — nie die laufende
     * Bearbeitung. Regeln: backend/app/services/datenstand.py, Register: datensaetze.py.
     */
    interface Props {
        daten: DatenstandUebersicht;
        onaktualisiert: (d: DatenstandUebersicht) => void;
    }
    let { daten, onaktualisiert }: Props = $props();

    let laeuft = $state(false);
    let fehler = $state('');

    const zeit = (iso: string) =>
        new Date(iso).toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' });
    const summe = (a: DatenstandAenderungen) => a.neu.anzahl + a.geaendert.anzahl + a.entfernt.anzahl;
    const aktuell = $derived(daten.verlauf[0] ?? null);
    const offen = $derived(summe(daten.entwurf));
    const sig = $derived(daten.signatur);

    async function veroeffentlichen() {
        const frage = `${offen} Änderung${offen === 1 ? '' : 'en'} als Stand ${(aktuell?.version ?? 0) + 1} veröffentlichen? `
            + 'Alle lizenzierten Instanzen übernehmen ihn beim nächsten Abgleich.';
        if (!confirm(frage)) return;
        laeuft = true;
        fehler = '';
        try {
            onaktualisiert(await datenstandApi.veroeffentlichen(daten.datensatz));
        } catch (e: unknown) {
            fehler = e instanceof Error ? e.message : 'Veröffentlichen fehlgeschlagen';
        } finally {
            laeuft = false;
        }
    }
</script>

{#snippet liste(a: DatenstandAenderungen)}
    {#each [{ art: 'neu', teil: a.neu }, { art: 'geändert', teil: a.geaendert }, { art: 'entfernt', teil: a.entfernt }] as { art, teil }}
        {#if teil.anzahl > 0}
            <li><strong>{teil.anzahl} {art}</strong>: {teil.namen.join(', ')}{#if teil.anzahl > teil.namen.length} …{/if}</li>
        {/if}
    {/each}
{/snippet}

<div class="section" use:klappbar={`datenstand-${daten.datensatz}`} data-testid="datenstand" data-datensatz={daten.datensatz}>
    <div class="section-header">
        <strong>Datenstand · {daten.label}</strong>
        <button class="btn-small" onclick={veroeffentlichen} disabled={laeuft || offen === 0} data-klapp-oeffnen>
            {laeuft ? '⏳ Veröffentlicht …' : '⬆ Stand veröffentlichen'}
        </button>
    </div>
    <p class="hint">
        Selbst gehostete Instanzen bekommen nur den veröffentlichten Stand, signiert für jede Instanz einzeln —
        nicht die laufende Bearbeitung hier.
    </p>

    {#if fehler}<div class="meldung fehler" role="alert">{fehler}</div>{/if}

    {#if !sig.privat_gesetzt}
        <div class="meldung warnung" data-testid="datenstand-signatur">
            Kein Signaturschlüssel auf diesem Server (<code>DATENSTAND_SIGNATURSCHLUESSEL</code>). Instanzen mit
            Schlüssel im Code bekommen keinen Stand; ältere holen den unsignierten Katalog.
        </div>
    {:else if !sig.oeffentlich_im_code}
        <div class="meldung info" data-testid="datenstand-signatur">
            Der öffentliche Schlüssel steht noch nicht im Code — Instanzen prüfen die Signatur erst ab dem Release,
            das ihn trägt.
        </div>
    {:else if !sig.passen}
        <div class="meldung fehler" data-testid="datenstand-signatur">
            Der Signaturschlüssel dieses Servers passt nicht zum öffentlichen im Code. Jede Instanz lehnt den Stand ab.
        </div>
    {/if}

    {#if aktuell}
        <p class="stand" data-testid="datenstand-aktuell">
            Stand <strong>{aktuell.version}</strong> vom {zeit(aktuell.erstellt_at)}{#if aktuell.erstellt_von} · {aktuell.erstellt_von}{/if}
            · {aktuell.anzahl} Einträge
        </p>
    {:else}
        <p class="hint">Noch kein Stand veröffentlicht — Instanzen bekommen bis dahin den Katalog wie bisher.</p>
    {/if}

    <h4>Seit dem letzten Stand ({offen})</h4>
    {#if offen === 0}
        <p class="hint">Keine Änderung.</p>
    {:else}
        <ul class="aenderungen" data-testid="datenstand-entwurf">{@render liste(daten.entwurf)}</ul>
    {/if}

    {#if daten.verlauf.length > 1}
        <h4>Frühere Stände</h4>
        <ul class="verlauf">
            {#each daten.verlauf.slice(1) as v (v.version)}
                <li>Stand {v.version} · {zeit(v.erstellt_at)} · {v.anzahl} Einträge · {summe(v.aenderungen)} Änderungen</li>
            {/each}
        </ul>
    {/if}
</div>

<style>
    .section { background: var(--surface-1); border: 1px solid var(--border); border-radius: 8px; padding: 1rem; margin-bottom: 1rem; }
    .section-header { display: flex; justify-content: space-between; align-items: center; gap: .5rem; margin-bottom: .5rem; }
    .hint { color: var(--text-muted); font-size: var(--text-sm); margin: .3rem 0; }
    .stand { font-size: var(--text-sm); color: var(--text-2); margin: .4rem 0; }
    code { background: var(--surface-2); padding: .05rem .3rem; border-radius: 3px; font-size: var(--text-xs); }
    h4 { margin: .8rem 0 .35rem; font-size: var(--text-sm); color: var(--text-1); }
    .aenderungen, .verlauf { margin: 0; padding-left: 1.1rem; font-size: var(--text-sm); color: var(--text-2); }
    .meldung { padding: .45rem .7rem; border-radius: 6px; font-size: var(--text-sm); margin: .4rem 0; color: var(--text-1); }
    .meldung.fehler { background: rgba(239, 68, 68, .14); border: 1px solid rgba(239, 68, 68, .5); }
    .meldung.warnung { background: rgba(245, 158, 11, .14); border: 1px solid rgba(245, 158, 11, .5); }
    .meldung.info { background: rgba(59, 130, 246, .12); border: 1px solid rgba(59, 130, 246, .45); }
    .btn-small { padding: .3rem .6rem; font-size: .8rem; border-radius: 6px; cursor: pointer; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); }
    .btn-small:disabled { opacity: .5; cursor: default; }
</style>
