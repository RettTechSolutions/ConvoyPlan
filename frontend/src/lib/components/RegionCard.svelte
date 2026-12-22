<script lang="ts">
    /**
     * Admin → System → Kartenregion.
     *
     * Ruhezustand: aktuelle Region, Extract-Größe, Plattenbelegung (beide aus
     * `regionApi.preview(current.url)` — es gibt keinen eigenen Endpunkt dafür,
     * `preview` ist aber ausdrücklich nebenwirkungsfrei, siehe app/api/routes/region.py).
     * Auswahl: Schnellauswahl (die vier Installer-Regionen, URL deterministisch
     * gebaut — kein Warten auf den 555-Einträge-Index) plus Suche über den
     * vollen Geofabrik-Index (lazy geladen, erst bei Bedarf).
     * Wechsel: Phase kommt ausschließlich aus GET /region/status — ein Reload
     * mitten im Wechsel zeigt denselben Zustand, weil hier nichts aus
     * Komponentenzustand rekonstruiert wird. Das Terminal darunter speist sich
     * aus GET /region/log (SSE, `region.log` des Updaters): das ist die
     * vollständige Ausgabe inklusive Import-Container. Aus den Phasenmeldungen
     * allein bestünde es bei einem zweistündigen Import aus einer Zeile.
     */
    import { onDestroy, onMount } from 'svelte';
    import {
        regionApi,
        type RegionCurrent,
        type RegionEntry,
        type RegionPhase,
        type RegionPreview,
        type RegionStatus,
    } from '$lib/api';
    import { ApiError } from '$lib/api/client';
    import { klappbar } from '$lib/klappbar/klappbar';
    import { folgtDemEnde, zeilenSammler } from '$lib/terminal';

    // ── Ruhezustand ──────────────────────────────────────────────────────────
    let current = $state<RegionCurrent | null>(null);
    let currentPreview = $state<RegionPreview | null>(null);
    let loadingCurrent = $state(true);
    let currentError = $state('');
    // Getrennt von `currentError`: Die Vorab-Rechnung haengt an Geofabrik und
    // faellt mit dem fremden Server aus, ohne dass der geladenen Karte etwas
    // fehlt. Siehe `loadCurrent()`.
    let currentPreviewError = $state('');

    // ── Auswahl ──────────────────────────────────────────────────────────────
    let showPicker = $state(false);
    let regions = $state<RegionEntry[] | null>(null);
    let regionsLoading = $state(false);
    let regionsError = $state('');
    let search = $state('');

    // Deterministisch gebaut (Schema + Host + Pfad, siehe geofabrik.validate_region_url),
    // damit die Schnellauswahl nicht erst auf den vollen 555-Einträge-Index warten muss.
    const QUICK_PICKS: { id: string; label: string }[] = [
        { id: 'europe/dach', label: 'DACH (Deutschland, Österreich, Schweiz)' },
        { id: 'europe/germany', label: 'Deutschland' },
        { id: 'europe/germany/bayern', label: 'Bayern' },
        { id: 'europe/germany/berlin', label: 'Berlin' },
    ];

    const filteredRegions = $derived.by(() => {
        if (!regions) return [];
        const q = search.trim().toLowerCase();
        if (q.length < 2) return [];
        return regions
            .filter((r) => r.path.toLowerCase().includes(q) || r.name.toLowerCase().includes(q))
            .slice(0, 100);
    });

    // ── Auswahl-Liste ────────────────────────────────────────────────────────
    // Mehrere Regionen kombinierbar (Deutschland + Polen statt ganz Europa),
    // die der Updater zu einer Karte verschmilzt. Schnellauswahl ERSETZT diese
    // Liste ("einfach DACH"), Suchtreffer FÜGEN HINZU.
    let selectedList = $state<RegionEntry[]>([]);
    // „Region erweitern": Die Auswahl startet mit den Bestandteilen der
    // geladenen Karte, und auch die Schnellauswahl fügt dann hinzu. Sonst
    // musste, wer zu acht Ländern ein neuntes wollte, die acht aus der
    // Bestandteil-Liste abschreiben und einzeln wieder heraussuchen.
    let erweitern = $state(false);

    // ── Wartungsmodus und Terminierung ───────────────────────────────────────
    // Ohne pausiertes Routing hält der laufende GraphHopper seinen Heap
    // während des Imports fest. Bei einer großen kombinierten Karte fehlt dem
    // Import dann bis zur Hälfte des veranschlagten Speichers, und er stirbt
    // nach Stunden an OutOfMemoryError. Der Schalter macht diesen Speicher
    // frei — zum Preis einer Pause in der Routenplanung.
    let pauseRouting = $state(false);
    // Wert eines <input type="datetime-local">: lokale Zeit ohne Zone. Leer
    // bedeutet "sofort". Vor allem für den Wartungsmodus gedacht — einen
    // Routing-Ausfall legt man in die Nacht.
    let scheduledLocal = $state('');
    let scheduleError = $state('');

    // ── Vorab-Rechnung ───────────────────────────────────────────────────────
    let preview = $state<RegionPreview | null>(null);
    let previewLoading = $state(false);
    let previewError = $state('');

    // ── Wechsel / Status ─────────────────────────────────────────────────────
    let status = $state<RegionStatus>({ phase: 'idle' });
    let switching = $state(false);
    let switchError = $state('');
    let cancelling = $state(false);
    let cancelError = $state('');
    let logLines = $state<string[]>([]);
    let logError = $state('');
    // $state, weil das Terminal am offenen Strom erkennt, ob es noch etwas
    // erwarten darf (Cursor) — die Zuweisung muss also ein Rendern auslösen.
    let logSource = $state<EventSource | null>(null);
    // true nach "Schließen" auf einem abgeschlossenen/fehlgeschlagenen Wechsel,
    // sofort und ohne auf den Server zu warten. Dauerhaft gilt es über
    // `status.seen`: Der Server merkt sich die Quittung, sonst klappte jeder
    // Seitenaufruf denselben Endstatus samt Log wieder auf. Lokal bleibt es,
    // für diesen Seitenaufruf, falls die Quittung nicht ankommt.
    let dismissed = $state(false);
    let timer: ReturnType<typeof setInterval> | null = null;

    // 'merging' MUSS hier stehen: fehlt es, wird `busy` waehrend des
    // Zusammenfuehrens false, Phasenkarte und Live-Log verschwinden — und bei
    // 'importing' tauchen sie wieder auf. Fuer den Operator sieht das aus, als
    // sei der Wechsel abgestuerzt. Bei grossen Kombinationen dauert die Phase
    // Minuten.
    // 'queued' MUSS hier stehen: Zwischen dem Klick und dem Moment, in dem der
    // Updater die Anforderung aufgreift, liegt sein Poll-Intervall. Fehlt die
    // Phase, ist `busy` in dieser Zeit false — und weil `showSwitchPanel` daran
    // haengt, verschwinden Phasenkarte UND Terminal direkt nach dem Klick.
    // Genau das war der Befund: Der Operator loest den Wechsel aus und sieht
    // nicht, dass einer laeuft.
    // 'scheduled' MUSS hier stehen: Ein auf die Nacht gelegter Wechsel wartet
    // womöglich stundenlang. Fehlte die Phase, zeigte das Panel in dieser Zeit
    // gar nichts an — der Operator hätte keinen Beleg, dass sein Wechsel
    // vorgemerkt ist, und keinen Knopf, ihn wieder abzubestellen.
    const ACTIVE_PHASES: RegionPhase[] = [
        'queued', 'scheduled', 'checking', 'downloading', 'merging', 'importing',
        'switching', 'cleaning',
    ];
    // 'merging' bewusst NICHT abbrechbar: switch-region.sh prueft region.cancel
    // erst nach dem Merge wieder, ein Knopf waere hier ohne Wirkung.
    // 'queued' ist abbrechbar, und zwar gefahrlos: Der Abbruch legt nur
    // region.cancel ab. Greift der Updater die Anforderung danach auf, nimmt er
    // das Lock, sieht die Marke und bricht ab, bevor irgendetwas geladen wird —
    // sein Aufraeumen entfernt Anforderung, Lock und Marke gemeinsam. Das
    // Backend loescht die Anforderung bewusst NICHT selbst: Es koennte sie
    // genau dann wegziehen, wenn der Updater sie schon gelesen hat.
    // 'scheduled' ist abbrechbar wie 'queued' — und muss es sein: Ein Wechsel,
    // der erst in Stunden losläuft, ist genau der, den man noch abbestellen
    // will. Der Abbruch legt region.cancel ab; region-hook.sh startet
    // switch-region.sh daraufhin sofort (statt bis zum Termin zu warten),
    // damit dort dieselbe Aufräum- und Meldemaschinerie läuft wie sonst.
    const CANCELLABLE_PHASES: RegionPhase[] = [
        'queued', 'scheduled', 'checking', 'downloading', 'importing',
    ];
    const PHASE_LABELS: Record<RegionPhase, string> = {
        idle: 'Bereit',
        queued: 'Angefordert — wartet auf den Updater',
        scheduled: 'Geplant — wartet auf den gewählten Zeitpunkt',
        checking: 'Phase 1/5 — Prüfe Verfügbarkeit und Plattenplatz',
        downloading: 'Phase 2/5 — Lade Extract herunter',
        // Nur bei kombinierten Regionen (mehr als ein Bestandteil) — daher
        // ohne eigene Ordinalzahl, um keine falsche Gesamtschrittzahl zu
        // suggerieren (Einzelauswahl durchläuft diese Phase nie).
        merging: 'Führe Extracts zu einer Karte zusammen',
        importing: 'Phase 3/5 — Baue Routing-Graph',
        switching: 'Phase 4/5 — Schwenke auf die neue Region',
        cleaning: 'Phase 5/5 — Räume alte Daten auf',
        done: 'Abgeschlossen',
        failed: 'Fehlgeschlagen',
        // Kein Fehler, sondern eine erfüllte Absicht — deshalb eigene Phase
        // und ein neutrales Abzeichen statt des roten Warn-Abzeichens.
        cancelled: 'Abgebrochen',
    };

    const busy = $derived(!dismissed && ACTIVE_PHASES.includes(status.phase));
    // 'cancelled' MUSS hier stehen: Sonst verschwinden Phasenkarte und Terminal
    // in dem Moment, in dem der Abbruch greift — der Bediener bekäme nie zu
    // sehen, dass sein Abbruch tatsächlich durchgelaufen ist, und hätte keinen
    // „Schließen"-Knopf.
    const ENDED: RegionPhase[] = ['done', 'failed', 'cancelled'];
    const finished = $derived(!dismissed && !status.seen && ENDED.includes(status.phase));
    const showSwitchPanel = $derived(busy || finished);
    const canCancel = $derived(busy && CANCELLABLE_PHASES.includes(status.phase));
    const blocked = $derived(preview?.verdict === 'reicht nicht');
    // Baut GraphHopper gerade selbst, lehnt der Server einen SOFORTIGEN
    // Wechsel ab (409): zwei Importe um denselben Speicher. Geplant werden darf
    // — der Updater startet ihn erst nach Termin UND Bau. Ein hängender Import
    // sperrt nicht: dann kann ein Wechsel auf eine kleinere Region der Ausweg sein.
    const graphBaut = $derived(
        status.graph_build?.phase === 'import' || status.graph_build?.phase === 'download',
    );
    // Kurzfassung für die Kopfzeile: Am Telefon ist die Karte zugeklappt
    // ($lib/klappbar), und ein laufender Wechsel oder Graph-Aufbau soll trotzdem
    // auffallen. Im Ruhezustand steht nichts da — dort gibt es nichts zu melden.
    const kopfStatus = $derived.by((): { text: string; klasse: string } | null => {
        if (busy && status.phase === 'scheduled') return { text: 'Wechsel geplant', klasse: 'badge-neutral' };
        if (busy) return { text: 'Wechsel läuft', klasse: 'badge-update' };
        if (finished && status.phase === 'failed') return { text: 'Wechsel fehlgeschlagen', klasse: 'badge-warn' };
        if (status.graph_build?.phase === 'haengt') return { text: 'Graph-Aufbau hängt', klasse: 'badge-warn' };
        if (graphBaut) return { text: 'Graph wird gebaut', klasse: 'badge-update' };
        return null;
    });

    onMount(async () => {
        await loadCurrent();
        await refreshStatus();
        // Läuft (oder endete gerade) ein Wechsel, den jemand anders oder ein
        // früherer Seitenaufruf angestoßen hat: das Log gehört trotzdem hierher.
        if (showSwitchPanel) await startLogStream();
        timer = setInterval(refreshStatus, 3000);
    });
    onDestroy(() => {
        if (timer) clearInterval(timer);
        stopLogStream();
    });

    // Laufende Nummer des aktuellen Log-Stroms. Ohne sie konnten mehrere
    // gleichzeitig leben: `startLogStream` wartet auf das Stream-Ticket, und in
    // genau diesem Fenster ist `logSource` noch null — der 3-Sekunden-Poll in
    // refreshStatus sieht "kein Strom da" und startet einen zweiten. Beide
    // lesen ab Byte 0 und haengen an dieselbe Liste an, weshalb derselbe
    // Log-Block mehrfach im Terminal stand (im Betrieb vierzehnmal, teils
    // ineinander verschachtelt). Ein Zaehler statt eines Flags, damit auch der
    // umgekehrte Fall sauber ist: Ein schwebender Start, den ein neuerer
    // ueberholt hat, verwirft sein Ergebnis, statt den neuen zu ueberschreiben.
    let logStreamSeq = 0;

    // Zeilen je Bildaufbau statt einzeln — siehe `$lib/terminal`.
    const logSammler = zeilenSammler((zeilen) => {
        logLines = [...logLines, ...zeilen];
    });

    function stopLogStream() {
        // Entwertet auch alle noch schwebenden Starts.
        logStreamSeq += 1;
        logSammler.verwerfen();
        if (logSource) {
            logSource.close();
            logSource = null;
        }
    }

    async function startLogStream() {
        stopLogStream();
        const seq = logStreamSeq;
        logLines = [];
        logError = '';
        const es = await regionApi.logStream();
        if (seq !== logStreamSeq) {
            // Ein neuerer Start hat inzwischen uebernommen (oder es wurde
            // gestoppt) — diesen hier wieder abbauen, statt ihn danebenlaufen
            // zu lassen.
            es?.close();
            return;
        }
        if (!es) {
            logError = 'Log-Verbindung nicht möglich — bitte neu anmelden.';
            return;
        }
        logSource = es;
        es.onmessage = (e) => {
            if (seq !== logStreamSeq) return;
            logSammler.push(e.data);
        };
        es.addEventListener('done', (e) => {
            if (seq !== logStreamSeq) return;
            logSammler.leeren();
            stopLogStream();
            // "timeout": der Strom hat sein Zeitlimit erreicht, der Wechsel
            // läuft aber noch. Neu aufbauen — der Strom liest wieder ab Byte 0,
            // deshalb entstehen dabei keine doppelten Zeilen.
            if ((e as MessageEvent).data === 'timeout' && busy) void startLogStream();
        });
        es.onerror = () => {
            if (seq !== logStreamSeq) return;
            logSammler.leeren();
            // Verbindung weg (Backend startet neu, Proxy-Timeout). Nicht selbst
            // weiterverbinden lassen: EventSource würde von Byte 0 neu lesen und
            // alles doppelt anhängen. Stattdessen ein Knopf zum Neuladen.
            stopLogStream();
            logError = 'Log-Verbindung getrennt.';
        };
    }

    /**
     * Aktive Region laden — und getrennt davon ihre Kennzahlen.
     *
     * Die beiden Abfragen sind grundverschieden und dürfen deshalb nicht am
     * selben `catch` hängen:
     *
     * - `current()` liest `.region` aus dem lokalen Volume. Schlägt das fehl,
     *   ist wirklich etwas kaputt — roter Balken ist angemessen.
     * - `preview()` fragt Geofabrik nach der Größe des Extracts. Das ist ein
     *   fremder Server, und wenn der hakt, fehlen Extract-Größe und
     *   Platzbedarf — mehr nicht. Die geladene Karte ist davon völlig
     *   unberührt, das Routing läuft weiter.
     *
     * Vorher hing beides an einem `catch`: Eine Störung bei Geofabrik ergab
     * "Extract nicht abrufbar (HTTP 502)" als roten Alarm über einer Karte,
     * der nichts fehlte. Im Betrieb genau so gesehen, während der Graph aus
     * sechs Extracts einwandfrei routete.
     */
    async function loadCurrent() {
        loadingCurrent = true;
        currentError = '';
        currentPreviewError = '';
        try {
            current = await regionApi.current();
        } catch (e: unknown) {
            currentError = e instanceof Error ? e.message : 'Aktuelle Region konnte nicht geladen werden';
            loadingCurrent = false;
            return;
        }
        try {
            // ALLE Bestandteile, nicht nur `current.url`. Bei einer
            // zusammengesetzten Karte ist `OSM_DOWNLOAD_URL` in `.region` nur
            // der erste Bestandteil (region.py schreibt `urls[0]`) — die Karte
            // wies deshalb für eine Kombination aus sechs Extracts die Größe
            // eines einzigen aus: im Betrieb „5,8 GB" (DACH) über einer Karte,
            // die DACH, Italien, Kroatien, Slowenien, Montenegro und Albanien
            // enthielt. `sources` ist die vollständige Auskunft und bei einer
            // Einzelregion genau ein Eintrag, also derselbe Aufruf wie bisher.
            const urls = current.sources?.length
                ? current.sources.map(quickPickUrl)
                : [current.url];
            currentPreview = await regionApi.preview(urls);
        } catch (e: unknown) {
            currentPreview = null;
            currentPreviewError = e instanceof Error ? e.message : 'nicht abrufbar';
        } finally {
            loadingCurrent = false;
        }
    }

    async function refreshStatus() {
        try {
            const wasIdle = !ACTIVE_PHASES.includes(status.phase);
            status = await regionApi.status();
            // Ein Wechsel, der nicht in diesem Tab ausgelöst wurde (zweites
            // Fenster, anderer Superadmin): Log nachträglich anhängen.
            if (wasIdle && ACTIVE_PHASES.includes(status.phase) && !logSource) {
                dismissed = false;
                await startLogStream();
            }
        } catch {
            // Kurzfristig nicht lesbar (z. B. Backend startet gerade neu) —
            // kein Fehlerzustand, der naechste Poll versucht es erneut.
        }
    }

    function openPicker() {
        erweitern = false;
        showPicker = true;
    }

    async function openErweitern() {
        if (!current?.sources?.length) return;
        erweitern = true;
        showPicker = true;
        selectedList = current.sources.map((id) => ({ id, name: id, path: id, url: quickPickUrl(id) }));
        await refreshPreview();
    }

    function closePicker() {
        showPicker = false;
        erweitern = false;
        selectedList = [];
        preview = null;
        previewError = '';
        search = '';
    }

    async function loadRegions() {
        if (regions || regionsLoading) return;
        regionsLoading = true;
        regionsError = '';
        try {
            regions = await regionApi.list();
        } catch (e: unknown) {
            regionsError = e instanceof Error ? e.message : 'Regionsliste konnte nicht geladen werden';
        } finally {
            regionsLoading = false;
        }
    }

    // Geofabrik legt seit November 2026 jede Region in ein eigenes Verzeichnis:
    // `europe/dach` liegt unter `europe/dach/dach-latest.osm.pbf` (die alte
    // Adresse `europe/dach-latest.osm.pbf` gibt 404). Dieselbe Regel wie
    // `geofabrik.pbf_url` im Backend, das ältere Adressen ohnehin hebt.
    function quickPickUrl(id: string): string {
        const name = id.split('/').pop();
        return `https://download.geofabrik.de/${id}/${name}-latest.osm.pbf`;
    }

    // Schnellauswahl ERSETZT die Auswahl — gedacht als "einfach DACH", nicht
    // als weiterer Bestandteil einer Kombination. Beim Erweitern fügt sie
    // hinzu: dort ist die bestehende Karte der Ausgangspunkt, und ein Klick
    // auf „Bayern" soll sie nicht stillschweigend verwerfen.
    async function chooseQuick(qp: { id: string; label: string }) {
        const entry = { id: qp.id, name: qp.label, path: qp.label, url: quickPickUrl(qp.id) };
        if (erweitern) {
            await addRegion(entry);
            return;
        }
        selectedList = [{ id: qp.id, name: qp.label, path: qp.label, url: quickPickUrl(qp.id) }];
        await refreshPreview();
    }

    // Ein Suchtreffer FÜGT HINZU statt zu ersetzen — das ist der Kern der
    // Mehrfachauswahl (Deutschland + Polen statt ganz Europa).
    async function addRegion(entry: RegionEntry) {
        if (selectedList.some((e) => e.id === entry.id)) return;
        selectedList = [...selectedList, entry];
        await refreshPreview();
    }

    // Entfernt eine Region aus der Auswahl — per Marken-Kreuz oder per
    // Überlappungshinweis (dort mit dem Pfad der Unterregion als `id`, der
    // Geofabrik-Pfad und `entry.id` sind dasselbe Format).
    async function removeRegion(id: string) {
        selectedList = selectedList.filter((e) => e.id !== id);
        await refreshPreview();
    }

    // Bei jeder Änderung der Auswahl neu abgerufen — das ist der Schutz gegen
    // die freie Mehrfachauswahl: Summe und Urteil laufen live mit, bevor der
    // Wechsel überhaupt gestartet wird.
    async function refreshPreview() {
        if (selectedList.length === 0) {
            preview = null;
            previewError = '';
            previewLoading = false;
            return;
        }
        preview = null;
        previewError = '';
        previewLoading = true;
        try {
            preview = await regionApi.preview(selectedList.map((e) => e.url), {
                pauseRouting,
            });
        } catch (e: unknown) {
            previewError = e instanceof Error ? e.message : 'Vorab-Rechnung fehlgeschlagen';
        } finally {
            previewLoading = false;
        }
    }

    async function startSwitch() {
        if (selectedList.length === 0 || blocked || switching) return;
        switchError = '';
        scheduleError = '';
        let scheduledFor: string | undefined;
        if (scheduledLocal) {
            // `datetime-local` liefert lokale Zeit ohne Zone; `new Date(...)`
            // liest sie als solche und `toISOString()` macht daraus UTC. Damit
            // meint der Server genau den Zeitpunkt, den der Operator vor sich
            // sieht — auch wenn der Server in einer anderen Zone steht.
            const when = new Date(scheduledLocal);
            if (Number.isNaN(when.getTime())) {
                scheduleError = 'Der gewählte Zeitpunkt ist ungültig.';
                return;
            }
            scheduledFor = when.toISOString();
        }
        switching = true;
        try {
            await regionApi.switch(selectedList.map((e) => e.url), {
                pauseRouting,
                scheduledFor,
            });
            showPicker = false;
            erweitern = false;
            selectedList = [];
            preview = null;
            scheduledLocal = '';
            dismissed = false;
            await startLogStream();
            await refreshStatus();
        } catch (e: unknown) {
            if (e instanceof ApiError && e.status === 409) {
                switchError = 'Es läuft bereits ein Update oder Regionswechsel.';
            } else if (e instanceof ApiError && e.status === 400) {
                // Der Server prüft den Termin (Vergangenheit, zu weit voraus)
                // und begründet die Ablehnung — die Begründung gehört an das
                // Feld, auf das sie sich bezieht, nicht in die allgemeine
                // Fehlerzeile.
                scheduleError = e.message;
            } else {
                switchError = e instanceof Error ? e.message : 'Regionswechsel konnte nicht gestartet werden';
            }
        } finally {
            switching = false;
        }
    }

    async function cancelSwitch() {
        cancelError = '';
        cancelling = true;
        try {
            await regionApi.cancel();
            await refreshStatus();
        } catch (e: unknown) {
            cancelError = e instanceof Error ? e.message : 'Abbrechen fehlgeschlagen';
        } finally {
            cancelling = false;
        }
    }

    async function closeFinished() {
        dismissed = true;
        stopLogStream();
        logLines = [];
        logError = '';
        // Quittung für alle Superadmins und jeden weiteren Seitenaufruf. Schlägt
        // sie fehl (409: inzwischen endete ein anderer Wechsel), bleibt es beim
        // lokalen Ausblenden — der nächste Endstatus soll ja erscheinen.
        if (status.at) {
            regionApi.seen(status.phase, status.at).catch(() => {});
        }
        await loadCurrent();
    }

    function bytes(value: number | null | undefined): string {
        if (value == null) return '–';
        const units = ['B', 'KB', 'MB', 'GB', 'TB'];
        let size = value;
        let unit = 0;
        while (Math.abs(size) >= 1024 && unit < units.length - 1) {
            size /= 1024;
            unit++;
        }
        return `${size.toFixed(size >= 100 || unit === 0 ? 0 : 1).replace('.', ',')} ${units[unit]}`;
    }

    /** „seit 12 Min." / „seit 4,2 Std." — aus dem Beginn, den der Server liefert. */
    function seit(iso: string | null): string {
        if (!iso) return '';
        const min = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60_000));
        return min >= 60 ? `seit ${(min / 60).toFixed(1).replace('.', ',')} Std.` : `seit ${min} Min.`;
    }

    function formatDuration([low, high]: [number, number]): string {
        const fmt = (m: number) => (m >= 60 ? `${(m / 60).toFixed(1).replace('.', ',')} Std.` : `${m} Min.`);
        return `${fmt(low)} – ${fmt(high)}`;
    }
</script>

<div class="section region-card" use:klappbar={'system-region'}>
    <div class="section-header">
        <strong>Kartenregion</strong>
        {#if kopfStatus}
            <span class="badge kopf-status {kopfStatus.klasse}" data-testid="kopf-status">{kopfStatus.text}</span>
        {/if}
        {#if !showSwitchPanel && !loadingCurrent}
            <button class="btn-small" onclick={loadCurrent} title="Aktualisieren" aria-label="Aktualisieren">↺</button>
        {/if}
    </div>

    {#if currentError}
        <div class="error-bar">{currentError} <button onclick={() => (currentError = '')}>✕</button></div>
    {/if}

    {#if showSwitchPanel}
        <!-- ── Wechsel läuft oder ist gerade beendet ── -->
        <div class="phase-row">
            <span
                class="badge"
                class:badge-update={busy}
                class:badge-ok={status.phase === 'done'}
                class:badge-warn={status.phase === 'failed'}
                class:badge-neutral={status.phase === 'cancelled'}
            >
                {#if busy}<span class="spinner"></span>{/if}
                {PHASE_LABELS[status.phase]}
            </span>
            {#if status.at}<span class="hint">{new Date(status.at).toLocaleString('de-DE')}</span>{/if}
            {#if status.phase === 'scheduled' && status.scheduled_for}
                <span class="hint">
                    ab {new Date(status.scheduled_for).toLocaleString('de-DE')}
                    {#if status.pause_routing}— Routing pausiert dann während des Imports{/if}
                </span>
            {/if}
        </div>

        {#if status.waiting_for_graph}
            <p class="reassurance">
                Fällig, aber GraphHopper baut gerade seinen Routing-Graphen. Der Wechsel startet
                von selbst, sobald dieser Aufbau abgeschlossen ist.
            </p>
        {:else if status.phase === 'scheduled'}
            <p class="reassurance">
                Bis zum gewählten Zeitpunkt läuft die bisherige Region unverändert weiter.
                Der Wechsel lässt sich bis dahin jederzeit abbrechen.
            </p>
        {/if}

        {#if status.phase === 'failed'}
            <p class="reassurance">
                Die bisherige Region läuft unverändert weiter. Verloren sind nur Zeit und Plattenplatz.
            </p>
        {:else if status.phase === 'cancelled'}
            <p class="reassurance">
                Der Wechsel wurde abgebrochen — die bisherige Region läuft unverändert weiter.
            </p>
        {/if}

        <div class="update-terminal" use:folgtDemEnde>
            {#each logLines as line}
                <div class="log-line">{line}</div>
            {/each}
            {#if logLines.length === 0 && !logError}
                <div class="log-line">Warte auf Ausgabe des Updaters…</div>
            {/if}
            {#if busy && logSource}
                <div class="log-cursor">▌</div>
            {:else if !busy}
                <div class="log-line log-done">─── {PHASE_LABELS[status.phase] ?? 'Fertig'} ───</div>
            {/if}
        </div>
        {#if logError}
            <div class="error-bar">{logError} <button onclick={startLogStream}>↺</button></div>
        {/if}

        <div class="switch-actions">
            {#if canCancel}
                <button class="btn-secondary" onclick={cancelSwitch} disabled={cancelling}>
                    {cancelling ? '…' : 'Abbrechen'}
                </button>
            {/if}
            {#if finished}
                <button class="btn-small" onclick={closeFinished}>Schließen</button>
            {/if}
        </div>
        {#if cancelError}
            <div class="error-bar">{cancelError} <button onclick={() => (cancelError = '')}>✕</button></div>
        {/if}
    {:else}
        <!-- ── Ruhezustand ── -->
        <!--
            Ein Graph-Bau ohne Regionswechsel: nach einem Update oder einem
            Neustart ohne fertigen Graphen. Abgelesen an den Volumes
            (services/graph_aufbau.py) — es gibt keinen Lebensbeweis, deshalb
            nennt die Karte die Frist, nach der ein Import als hängend gilt.
        -->
        {#if status.graph_build}
            {@const gb = status.graph_build}
            <div class="graph-build" class:stuck={gb.phase === 'haengt'}>
                <div class="phase-row">
                    <span class="badge" class:badge-update={gb.phase !== 'haengt'} class:badge-warn={gb.phase === 'haengt'}>
                        {#if gb.phase !== 'haengt'}<span class="spinner"></span>{/if}
                        {#if gb.phase === 'download'}
                            Kartendaten werden heruntergeladen
                        {:else if gb.phase === 'import'}
                            Routing-Graph wird neu aufgebaut
                        {:else}
                            Import ohne Abschluss
                        {/if}
                    </span>
                    {#if gb.since}<span class="hint">{seit(gb.since)}</span>{/if}
                </div>
                {#if gb.phase === 'haengt'}
                    <p class="graph-build-text">
                        GraphHopper hat seit über {gb.grace_hours} Std. keinen fertigen Graphen.
                        Routing ist so lange nicht verfügbar. Ursache steht im Container-Log
                        (<code>docker compose logs graphhopper</code>); ein Neustart des
                        Containers verwirft den Rest und baut neu.
                    </p>
                {:else if gb.phase === 'download'}
                    <p class="graph-build-text">
                        GraphHopper lädt das Extract, weil keines vorliegt, und baut danach den
                        Graphen. Routing ist bis zum Abschluss nicht verfügbar.
                    </p>
                {:else}
                    <p class="graph-build-text">
                        Typisch nach einem Update oder einem Neustart ohne fertigen Graphen.
                        Routing ist bis zum Abschluss nicht verfügbar; die Statusseite nennt
                        diesen Grund. Ohne Abschluss nach {gb.grace_hours} Std. gilt der
                        Import als hängend.
                    </p>
                {/if}
            </div>
        {/if}
        {#if loadingCurrent}
            <p class="hint">Lade…</p>
        {:else if current}
            <div class="update-grid">
                <div class="update-row">
                    <span class="update-label">Aktuelle Region</span>
                    <code>{current.filename}</code>
                </div>
                <!--
                    Bei einer zusammengesetzten Region sagt der Dateiname nichts:
                    `merged-<hash>.osm.pbf` identifiziert die Zusammensetzung,
                    nennt sie aber nicht. Wer nach einem Wechsel wissen will,
                    welche Länder tatsächlich geladen sind, stand vor einer
                    Prüfsumme. Bei einer einzelnen Region trägt der Dateiname die
                    Auskunft schon (`dach-latest.osm.pbf`) — dann wäre die Zeile
                    nur Wiederholung.
                -->
                {#if current.sources && current.sources.length > 1}
                    <div class="update-row">
                        <span class="update-label">Bestandteile ({current.sources.length})</span>
                        <span class="sources-list">
                            {#each current.sources as source (source)}
                                <code>{source}</code>
                            {/each}
                        </span>
                    </div>
                {/if}
                <div class="update-row">
                    <span class="update-label">
                        Extract-Größe{#if current.sources && current.sources.length > 1} (Summe){/if}
                    </span>
                    <span>{currentPreview ? bytes(currentPreview.extract_bytes) : '–'}</span>
                </div>
                <div class="update-row">
                    <span class="update-label">Frei auf Platte</span>
                    <span>{currentPreview ? bytes(currentPreview.disk_free_bytes) : '–'}</span>
                </div>
            </div>

            <!--
                Beide Kennzahlen stammen aus der Vorab-Rechnung, und die hängt
                an Geofabrik. Faellt der fremde Server aus, fehlen genau diese
                zwei Zahlen — der Karte selbst fehlt nichts. Deshalb ein
                Hinweis in Fliesstext statt des roten Balkens, den ein echter
                Fehler bekommt.
            -->
            {#if currentPreviewError}
                <p class="hint" style="margin-top:.5rem">
                    Größe und Plattenbelegung gerade nicht abrufbar ({currentPreviewError})
                    — die geladene Karte ist davon nicht betroffen, das Routing läuft weiter.
                    <button class="btn-small" onclick={loadCurrent}>↺ Erneut versuchen</button>
                </p>
            {/if}

            {#if !showPicker}
                <div style="margin-top:1rem; display:flex; gap:.5rem; flex-wrap:wrap">
                    <button class="btn-primary" onclick={openPicker}>Region wechseln</button>
                    {#if current.sources?.length}
                        <button class="btn-secondary" onclick={openErweitern}>Region erweitern</button>
                    {/if}
                </div>
            {/if}
        {/if}

        {#if showPicker}
            <div class="region-picker">
                <div class="quick-picks">
                    {#each QUICK_PICKS as qp}
                        <button
                            class="btn-small"
                            class:active={selectedList.some((e) => e.id === qp.id)}
                            onclick={() => chooseQuick(qp)}
                        >{qp.label}</button>
                    {/each}
                </div>

                {#if erweitern}
                    <p class="hint">
                        Die geladene Karte ist übernommen — weitere Regionen über die Suche oder
                        die Schnellauswahl hinzufügen. Gebaut wird danach eine neue Karte aus allen
                        Bestandteilen; die bisherige läuft bis dahin weiter.
                    </p>
                {/if}

                {#if selectedList.length > 1 || erweitern}
                    <!-- Sonst nur bei kombinierter Auswahl — bei genau einer Region soll
                         die Karte wie bisher aussehen (keine Marken-Leiste). Beim
                         Erweitern immer: man soll sehen, was übernommen ist. -->
                    <div class="chip-row">
                        {#each selectedList as entry (entry.id)}
                            <span class="chip">
                                {entry.path}
                                <button
                                    type="button"
                                    class="chip-remove"
                                    onclick={() => removeRegion(entry.id)}
                                    aria-label={`${entry.path} entfernen`}
                                >✕</button>
                            </span>
                        {/each}
                    </div>
                {/if}

                <input
                    type="text"
                    class="region-search"
                    placeholder="Region suchen (z. B. „Bayern“ oder „France“)…"
                    bind:value={search}
                    onfocus={loadRegions}
                />

                {#if regionsLoading}
                    <p class="hint">Lade Regionsliste…</p>
                {:else if regionsError}
                    <div class="error-bar">{regionsError} <button onclick={loadRegions}>↺</button></div>
                {:else if search.trim().length < 2}
                    <p class="hint">Mindestens 2 Zeichen eingeben, um in über 500 Regionen zu suchen — oder eine Schnellauswahl oben verwenden.</p>
                {:else}
                    <div class="region-list">
                        {#each filteredRegions as r (r.id)}
                            <button
                                class="region-item"
                                class:active={selectedList.some((e) => e.id === r.id)}
                                onclick={() => addRegion(r)}
                            >{r.path}</button>
                        {/each}
                        {#if filteredRegions.length === 0}
                            <p class="hint">Keine Treffer.</p>
                        {/if}
                    </div>
                {/if}

                {#if selectedList.length > 0}
                    <div class="preview-box">
                        {#if selectedList.length === 1}
                            <div class="preview-title">{selectedList[0].path}</div>
                        {:else}
                            <div class="preview-title">Kombinierte Region — {selectedList.length} Bestandteile</div>
                        {/if}
                        {#if previewLoading}
                            <p class="hint">Berechne Ressourcenbedarf…</p>
                        {:else if previewError}
                            <div class="error-bar">{previewError} <button onclick={refreshPreview}>↺</button></div>
                        {:else if preview}
                            {#if preview.overlapping.length > 0}
                                <div class="overlap-hint">
                                    <p>
                                        Manche Regionen überlappen — das ist nicht falsch (der Merge dedupliziert
                                        automatisch), verschwendet aber Download und Zeit:
                                    </p>
                                    {#each preview.overlapping as [parentPath, childPath]}
                                        <div class="overlap-row">
                                            <code>{parentPath}</code> enthält bereits <code>{childPath}</code>
                                            <button class="btn-small" onclick={() => removeRegion(childPath)}>
                                                Unterregion entfernen
                                            </button>
                                        </div>
                                    {/each}
                                </div>
                            {/if}
                            <div class="update-grid">
                                {#if preview.composed}
                                    <div class="update-row">
                                        <span class="update-label">Bestandteile</span>
                                        <span>{preview.sources.join(', ')}</span>
                                    </div>
                                {/if}
                                <div class="update-row">
                                    <span class="update-label">RAM benötigt</span>
                                    <span>{bytes(preview.ram_needed_bytes)}</span>
                                </div>
                                <div class="update-row">
                                    <span class="update-label">RAM verfügbar</span>
                                    <span>
                                        {bytes(preview.ram_available_bytes)}
                                        {#if preview.ram_reclaimable_bytes > 0}
                                            <span class="hint">
                                                + {bytes(preview.ram_reclaimable_bytes)} aus dem angehaltenen
                                                GraphHopper (effektiv {bytes(preview.ram_effective_available_bytes)})
                                            </span>
                                        {:else}
                                            <span class="hint">
                                                Der laufende GraphHopper hält seinen Speicher während des Imports.
                                                Mit pausiertem Routing stünde mehr zur Verfügung.
                                            </span>
                                        {/if}
                                    </span>
                                </div>
                                <div class="update-row">
                                    <span class="update-label">Platte benötigt</span>
                                    <span>{bytes(preview.disk_needed_bytes)}</span>
                                </div>
                                <div class="update-row">
                                    <span class="update-label">Platte frei</span>
                                    <span>{bytes(preview.disk_free_bytes)}</span>
                                </div>
                                <div class="update-row">
                                    <span class="update-label">Geschätzte Dauer</span>
                                    <span>{formatDuration(preview.duration_minutes)}</span>
                                </div>
                                <div class="update-row">
                                    <span class="update-label">Einschätzung</span>
                                    <span
                                        class="badge"
                                        class:badge-ok={preview.verdict === 'ok'}
                                        class:badge-update={preview.verdict === 'knapp'}
                                        class:badge-warn={preview.verdict === 'reicht nicht'}
                                    >{preview.verdict}</span>
                                </div>
                            </div>
                            <p class="hint" style="margin-top:.5rem">{preview.reason}</p>

                            <div class="switch-options">
                                <label class="switch-option">
                                    <input
                                        type="checkbox"
                                        bind:checked={pauseRouting}
                                        onchange={refreshPreview}
                                    />
                                    <span>
                                        <strong>Routing während des Imports pausieren</strong>
                                        <span class="hint">
                                            GraphHopper wird angehalten, bevor der Graph gebaut wird —
                                            sein Speicher steht dann dem Import zur Verfügung. Ohne das
                                            sind große kombinierte Karten auf dieser Maschine unter
                                            Umständen nicht baubar. Keine Routenplanung, bis der
                                            Wechsel durch ist.
                                        </span>
                                    </span>
                                </label>
                                <label class="switch-option">
                                    <span class="update-label">Startzeitpunkt</span>
                                    <span>
                                        <input type="datetime-local" bind:value={scheduledLocal} />
                                        <span class="hint">
                                            {#if scheduledLocal}
                                                Der Updater startet den Wechsel automatisch. Bis dahin
                                                läuft die bisherige Region unverändert weiter.
                                            {:else}
                                                Leer lassen, um sofort zu starten. Ein pausiertes Routing
                                                legt man besser in die Nacht.
                                            {/if}
                                        </span>
                                    </span>
                                </label>
                            </div>
                            {#if scheduleError}
                                <div class="error-bar">{scheduleError} <button onclick={() => (scheduleError = '')}>✕</button></div>
                            {/if}

                            <div class="switch-actions">
                                <button class="btn-primary" disabled={blocked || switching || (graphBaut && !scheduledLocal)} onclick={startSwitch}>
                                    {switching ? '…' : scheduledLocal ? 'Wechsel einplanen' : 'Wechsel starten'}
                                </button>
                                <button class="btn-secondary" onclick={closePicker}>Abbrechen</button>
                            </div>
                            {#if graphBaut && !scheduledLocal}
                                <p class="hint graph-sperre">
                                    Sofort geht es erst nach dem laufenden Graph-Aufbau — ein Wechsel
                                    liefe parallel dazu und konkurrierte um den Speicher. Einplanen geht:
                                    Der Wechsel startet dann, sobald Termin erreicht und Aufbau fertig ist.
                                </p>
                            {/if}
                            {#if switchError}
                                <div class="error-bar">{switchError} <button onclick={() => (switchError = '')}>✕</button></div>
                            {/if}
                        {/if}
                    </div>
                {/if}
            </div>
        {/if}
    {/if}
</div>

<style>
    .section {
        background: var(--surface-1);
        border: 1px solid var(--border);
        border-radius: 8px;
        padding: 1rem;
        margin-bottom: 1rem;
        box-shadow: var(--shadow);
        overflow-x: auto;
    }
    .section-header {
        display: flex;
        flex-wrap: wrap;
        gap: .5rem;
        justify-content: space-between;
        align-items: center;
        margin-bottom: .75rem;
        font-size: var(--text-sm);
        font-weight: 500;
        color: var(--text-1);
    }
    .hint { color: var(--text-muted); font-size: var(--text-sm); }
    .error-bar { background: var(--color-primary-hover); color: white; padding: .4rem .75rem; border-radius: 4px; margin-bottom: 1rem; display: flex; justify-content: space-between; gap: .5rem; }
    .error-bar button { background: none; border: none; color: white; cursor: pointer; }
    code { background: var(--surface-2); padding: .1rem .3rem; border-radius: 3px; font-size: var(--text-xs); font-family: monospace; color: var(--text-1); }

    .btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-2); cursor: pointer; }
    .btn-small:hover { background: var(--surface-1); }
    .btn-small.active { background: var(--color-primary); color: white; border-color: var(--color-primary); }
    .btn-primary { padding: .5rem 1rem; background: var(--color-primary); color: white; border: none; border-radius: 6px; font-weight: 600; cursor: pointer; font-size: var(--text-sm); }
    .btn-primary:disabled { opacity: .5; cursor: not-allowed; }
    .btn-primary:hover:not(:disabled) { background: var(--color-primary-hover); }
    .btn-secondary { padding: .5rem 1rem; background: transparent; color: var(--text-2); border: 1px solid var(--border); border-radius: 6px; font-weight: 600; cursor: pointer; font-size: var(--text-sm); }
    .btn-secondary:hover:not(:disabled) { background: var(--surface-2); }
    .btn-secondary:disabled { opacity: .5; cursor: not-allowed; }

    .update-grid { display: flex; flex-direction: column; gap: .6rem; }
    .update-row { display: flex; align-items: center; gap: .75rem; font-size: var(--text-sm); flex-wrap: wrap; }
    /* Bei sechs Bestandteilen (real vorgekommen) reicht eine Zeile nicht —
       die Liste bricht um und richtet sich am Label aus statt es zu
       verschieben. */
    .sources-list { display: flex; flex-wrap: wrap; gap: .35rem; min-width: 0; }
    .update-label { width: 130px; color: var(--text-muted); font-size: var(--text-xs); text-transform: uppercase; letter-spacing: .04em; flex-shrink: 0; }

    .kopf-status { margin-right: auto; }
    .badge { display: inline-block; padding: .15rem .5rem; border-radius: 3px; font-size: var(--text-xs); font-weight: 600; }
    .badge-ok { background: rgba(107,127,77,.2); color: var(--hinweis-gruen); border: 1px solid rgba(107,127,77,.4); }
    .badge-update { background: rgba(210,120,30,.2); color: var(--hinweis-gelb); border: 1px solid rgba(210,120,30,.4); }
    .badge-warn { background: rgba(180,60,40,.15); color: var(--hinweis-rot); border: 1px solid rgba(180,60,40,.3); }
    /* Abgebrochen ist weder gut noch schlecht — grau, damit es nicht wie ein
       Fehlschlag aussieht und nicht wie ein Erfolg. */
    .graph-build { margin-bottom: 1rem; padding: .6rem .75rem; border: 1px solid rgba(210,120,30,.35); border-radius: 6px; background: rgba(210,120,30,.06); }
    .graph-build.stuck { border-color: rgba(180,60,40,.4); background: rgba(180,60,40,.06); }
    .graph-sperre { margin: .5rem 0 0; }
    .graph-build-text { margin: .45rem 0 0; font-size: var(--text-sm); line-height: 1.45; color: var(--text-2); }
    .badge-neutral { background: rgba(140,140,140,.15); color: var(--text-2); border: 1px solid rgba(140,140,140,.35); }
    .spinner { display: inline-block; width: 12px; height: 12px; border: 2px solid rgba(255,255,255,.3); border-top-color: currentColor; border-radius: 50%; animation: spin .7s linear infinite; vertical-align: middle; margin-right: .3rem; }
    @keyframes spin { to { transform: rotate(360deg); } }

    .update-terminal {
        margin-top: .75rem;
        background: #0d1117;
        border: 1px solid #30363d;
        border-radius: 6px;
        padding: .75rem 1rem;
        font-family: 'Menlo', 'Consolas', 'Monaco', monospace;
        font-size: 12px;
        line-height: 1.6;
        color: #c9d1d9;
        max-height: 260px;
        overflow-y: auto;
    }
    .log-line { white-space: pre-wrap; word-break: break-all; }
    .log-done { color: #58a6ff; margin-top: .25rem; }
    .log-cursor { display: inline-block; color: #58a6ff; animation: blink 1s step-start infinite; }
    @keyframes blink { 0%, 100% { opacity: 1; } 50% { opacity: 0; } }

    .phase-row { display: flex; align-items: center; gap: .75rem; flex-wrap: wrap; margin-bottom: .5rem; }
    .reassurance {
        margin: 0 0 .5rem;
        padding: .5rem .75rem;
        background: rgba(107,127,77,.12);
        border: 1px solid rgba(107,127,77,.35);
        border-radius: 6px;
        color: var(--text-1);
        font-size: var(--text-sm);
        font-weight: 500;
    }
    .switch-actions { display: flex; gap: .5rem; margin-top: .75rem; flex-wrap: wrap; }

    .switch-options {
        display: flex;
        flex-direction: column;
        gap: .6rem;
        margin-top: .75rem;
        padding-top: .75rem;
        border-top: 1px solid var(--border);
    }
    /* Kontrollkästchen bzw. Beschriftung oben, Text daneben — bei mehrzeiligen
       Erklärungen bleibt die Bedienung sonst in der Mitte des Absatzes hängen. */
    .switch-option { display: flex; gap: .5rem; align-items: flex-start; cursor: pointer; }
    .switch-option > span { display: flex; flex-direction: column; gap: .15rem; }
    .switch-option input[type="checkbox"] { margin-top: .2rem; flex: none; }
    .switch-option input[type="datetime-local"] {
        padding: .3rem .4rem;
        border: 1px solid var(--border);
        border-radius: 4px;
        background: var(--bg);
        color: inherit;
        font: inherit;
        width: fit-content;
    }
    .switch-option > .update-label { flex: none; min-width: 8.5rem; padding-top: .35rem; }

    .region-picker { margin-top: 1rem; padding-top: .75rem; border-top: 1px solid var(--border); display: flex; flex-direction: column; gap: .6rem; }
    .quick-picks { display: flex; gap: .4rem; flex-wrap: wrap; }
    .chip-row { display: flex; gap: .4rem; flex-wrap: wrap; }
    .chip {
        display: inline-flex;
        align-items: center;
        gap: .35rem;
        padding: .25rem .5rem;
        background: var(--color-primary);
        color: white;
        border-radius: 4px;
        font-size: var(--text-xs);
    }
    .chip-remove { background: none; border: none; color: white; cursor: pointer; padding: 0; font-size: var(--text-xs); line-height: 1; opacity: .85; }
    .chip-remove:hover { opacity: 1; }
    .overlap-hint {
        margin-bottom: .75rem;
        padding: .5rem .75rem;
        background: rgba(210,120,30,.12);
        border: 1px solid rgba(210,120,30,.35);
        border-radius: 6px;
        font-size: var(--text-sm);
        color: var(--text-1);
    }
    .overlap-hint p { margin: 0 0 .4rem; }
    .overlap-row { display: flex; align-items: center; gap: .5rem; flex-wrap: wrap; margin: .25rem 0; }
    .region-search {
        padding: .5rem .75rem;
        border: 1px solid var(--border);
        border-radius: 6px;
        background: var(--surface-2);
        color: var(--text-1);
        font-size: var(--text-sm);
        max-width: var(--admin-field, 34rem);
    }
    .region-search:focus { outline: none; border-color: var(--color-primary); }
    .region-list {
        display: flex;
        flex-direction: column;
        gap: .2rem;
        max-height: 220px;
        overflow-y: auto;
        border: 1px solid var(--border);
        border-radius: 6px;
        padding: .3rem;
    }
    .region-item {
        text-align: left;
        padding: .35rem .5rem;
        border: none;
        border-radius: 4px;
        background: transparent;
        color: var(--text-2);
        font-size: var(--text-sm);
        cursor: pointer;
    }
    .region-item:hover { background: var(--surface-2); }
    .region-item.active { background: var(--color-primary); color: white; }
    .preview-box { padding: .75rem; background: var(--surface-2); border: 1px solid var(--border); border-radius: 6px; }
    .preview-title { font-weight: 600; margin-bottom: .5rem; color: var(--text-1); }
</style>
