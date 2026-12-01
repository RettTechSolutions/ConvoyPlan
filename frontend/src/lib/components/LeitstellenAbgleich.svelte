<script lang="ts">
    import { leistellenApi, type LeitstellenAbgleichStatus } from '$lib/api';
    import { klappbar } from '$lib/klappbar/klappbar';

    /**
     * Abgleich mit dem zentralen Katalog des Hosting-Servers (selbst gehostet).
     * Regeln: backend/app/services/leitstellen_abgleich.py. Die Karte zeigt den
     * letzten Lauf, startet einen neuen und löst Konflikte — immer mit einer
     * ausdrücklichen Wahl, nie still.
     */
    interface Props {
        status: LeitstellenAbgleichStatus;
        /** Nach jedem Lauf: neuer Stand für die Seite (Liste neu laden). */
        onaktualisiert: (s: LeitstellenAbgleichStatus) => void;
    }
    let { status, onaktualisiert }: Props = $props();

    let laeuft = $state(false);
    let fehler = $state('');
    let e = $derived(status.ergebnis);

    const zeit = (iso: string) =>
        new Date(iso).toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' });
    const GRUPPE: Record<string, string> = { gebiet: 'Gebiet', funk: 'Funkangaben' };

    async function ausfuehren(fn: () => Promise<LeitstellenAbgleichStatus>) {
        laeuft = true;
        fehler = '';
        try { onaktualisiert(await fn()); }
        catch (err: unknown) { fehler = err instanceof Error ? err.message : 'Abgleich fehlgeschlagen'; }
        finally { laeuft = false; }
    }
</script>

<div class="section abgleich" use:klappbar={'leitstellen-abgleich'} data-testid="leitstellen-abgleich">
    <div class="section-header">
        <strong>Zentraler Katalog</strong>
        <button class="btn-small" onclick={() => ausfuehren(leistellenApi.abgleichStarten)} disabled={laeuft} data-klapp-oeffnen>
            {laeuft ? '⏳ Gleicht ab …' : '↻ Jetzt abgleichen'}
        </button>
    </div>

    <p class="hint">
        Leitstellen aus dem gepflegten Bestand von <code>{status.zentrale}</code> — täglich und auf Knopfdruck.
        Eigene Änderungen werden nicht überschrieben; was sich mit einer eigenen Leitstelle überschneidet,
        wird nicht übernommen.
    </p>

    {#if fehler}<div class="meldung fehler" role="alert">{fehler}</div>{/if}

    {#if !e}
        <p class="hint">Noch kein Abgleich gelaufen.</p>
    {:else if e.fehler}
        <div class="meldung fehler" role="alert">Letzter Versuch {zeit(e.zeit)}: {e.fehler}</div>
    {:else}
        <p class="stand">
            Letzter Abgleich {zeit(e.zeit)} · {e.katalog} im Katalog ·
            <strong>{e.neu}</strong> neu · <strong>{e.aktualisiert}</strong> aktualisiert ·
            <strong>{e.entfernt}</strong> entfernt · {e.unveraendert} unverändert
        </p>
        {#if !e.lizenziert}
            <div class="meldung info">
                Ohne Lizenz liefert der Katalog nur Name und Gebiet. Anrufgruppen und Rufgruppen tragt ihr selbst ein —
                das hält spätere Gebietsänderungen der Zentrale nicht auf.
            </div>
        {/if}

        {#if e.konflikte?.length}
            <h4>Konflikte ({e.konflikte.length}) — zentral geändert, hier auch</h4>
            <ul class="liste">
                {#each e.konflikte as k (k.id)}
                    <li>
                        <span><strong>{k.name}</strong> · {k.gruppen.map((g) => GRUPPE[g] ?? g).join(' und ')} · zentral Stand {zeit(k.zentral_stand)}</span>
                        <span class="knoepfe">
                            <button class="btn-small" disabled={laeuft} onclick={() => ausfuehren(() => leistellenApi.zentralUebernehmen(k.id))}>Zentral übernehmen</button>
                            <button class="btn-small" disabled={laeuft} onclick={() => ausfuehren(() => leistellenApi.zentralBehalten(k.id))}>Eigenen behalten</button>
                        </span>
                    </li>
                {/each}
            </ul>
        {/if}

        {#if e.kollisionen?.length}
            <h4>Nicht übernommen ({e.kollisionen.length}) — Gebiet überschneidet sich mit einer eigenen Leitstelle</h4>
            <ul class="liste">
                {#each e.kollisionen as k (k.name)}
                    <li><span><strong>{k.name}</strong> · überschneidet {k.mit.join(', ')}</span></li>
                {/each}
            </ul>
            <p class="hint">Wer die zentrale Fassung will, löscht die eigene; der nächste Abgleich übernimmt sie dann.</p>
        {/if}

        {#if e.geloest?.length}
            <p class="hint">Zentral entfernt, hier geändert und deshalb als eigene behalten: {e.geloest.join(', ')}</p>
        {/if}
    {/if}
</div>

<style>
    .section { background: var(--surface-1); border: 1px solid var(--border); border-radius: 8px; padding: 1rem; margin-bottom: 1rem; }
    .section-header { display: flex; justify-content: space-between; align-items: center; gap: .5rem; margin-bottom: .5rem; }
    .hint { color: var(--text-muted); font-size: var(--text-sm); margin: .3rem 0; }
    .stand { font-size: var(--text-sm); color: var(--text-2); margin: .4rem 0; }
    code { background: var(--surface-2); padding: .05rem .3rem; border-radius: 3px; font-size: var(--text-xs); }
    h4 { margin: .8rem 0 .35rem; font-size: var(--text-sm); color: var(--text-1); }
    .liste { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: .35rem; }
    .liste li { display: flex; justify-content: space-between; align-items: center; gap: .5rem; flex-wrap: wrap;
        padding: .4rem .6rem; border: 1px solid var(--border); border-radius: 6px; font-size: var(--text-sm); color: var(--text-2); }
    .knoepfe { display: flex; gap: .3rem; flex-wrap: wrap; }
    .meldung { padding: .45rem .7rem; border-radius: 6px; font-size: var(--text-sm); margin: .4rem 0; color: var(--text-1); }
    .meldung.fehler { background: rgba(239, 68, 68, .14); border: 1px solid rgba(239, 68, 68, .5); }
    .meldung.info { background: rgba(59, 130, 246, .12); border: 1px solid rgba(59, 130, 246, .45); }
    .btn-small { padding: .3rem .6rem; font-size: .8rem; border-radius: 6px; cursor: pointer; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-1); }
    .btn-small:disabled { opacity: .5; cursor: default; }
</style>
