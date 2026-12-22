<script lang="ts">
    import { onMount } from 'svelte';
    import { goto } from '$app/navigation';
    import { page } from '$app/state';
    import { saisonStore } from '$lib/saison/store';
    import type { AreaSelection } from '$lib/components/LeitstelleAreaPicker.svelte';
    import LeitstelleDialog, { bereinigt, type LeitstelleForm } from '$lib/components/LeitstelleDialog.svelte';
    import LeitstellenOverviewMap from '$lib/components/LeitstellenOverviewMap.svelte';
    import LeitstellenTable from '$lib/components/LeitstellenTable.svelte';
    import AktionsseitenVerwaltung from '$lib/components/AktionsseitenVerwaltung.svelte';
    import TrackerVerwaltung from '$lib/components/TrackerVerwaltung.svelte';
    import MarschbefehlVorlage from '$lib/components/MarschbefehlVorlage.svelte';
    import Wiederherstellung from '$lib/components/Wiederherstellung.svelte';
    import TabLeiste from '$lib/components/TabLeiste.svelte';
    import { klappbar } from '$lib/klappbar/klappbar';
    import { orgStore } from '$lib/stores/org';
    import { kontextmenue, kopieren, TRENNER, type Eintraege } from '$lib/kontextmenue/menue';
    import { feedbackStore } from '$lib/stores/feedback';
    import { orgLeistellenApi, orgsApi, convoysApi, trackingApi, fahrtApi, type Leitstelle, type LeistelleDetail, type OrgMember } from '$lib/api';
    import { brandingStore, applyBranding, setOrgBranding, BRANDING_DEFAULTS } from '$lib/stores/branding';
    import { orgBrandingApi, orgMcpApi, type BrandingUpdate, type OrgMcpPolicy, type OrgMcpConnection } from '$lib/api';
    import { orgModuleApi, kartengebietApi, funktionenApi, type OrgKartengebiet, type OrgModul, type OrgModule } from '$lib/api';
    import { reiterMerken } from '$lib/reiter-merken.svelte';
    import EmailHinweis from '$lib/email-pruefung/EmailHinweis.svelte';
    import { emailBefund, istFeldpruefung, UNVOLLSTAENDIG, type EmailBefund } from '$lib/email-pruefung/befund';

    // ── Slug ─────────────────────────────────────────────────────────────────
    const slug = $derived((page.params as Record<string, string>).slug);

    // ── Tab ──────────────────────────────────────────────────────────────────
    let activeTab = $state<'mitglieder' | 'leitstellen' | 'gps' | 'tracker' | 'aktion' | 'marschbefehl' | 'branding' | 'ki' | 'kartengebiet' | 'daten' | 'wiederherstellung'>('mitglieder');
    reiterMerken(['mitglieder', 'leitstellen', 'gps', 'tracker', 'aktion', 'marschbefehl', 'branding', 'ki', 'kartengebiet', 'daten', 'wiederherstellung'], () => activeTab, (r) => (activeTab = r));

    // ── Module ───────────────────────────────────────────────────────────────
    // Was der Betreiber freigeschaltet hat (backend/app/services/org_module.py).
    // Ein gesperrtes Modul bleibt als Reiter sichtbar, ausgegraut — wer es sucht,
    // erfährt, warum es fehlt, statt an seinem Gedächtnis zu zweifeln. Sein Inhalt
    // lädt nicht: das Backend antwortete ohnehin 403.
    let module = $state<OrgModule | null>(null);
    const frei = (m: OrgModul) => module?.[m] === true;
    const gesperrt = (m: OrgModul) => module !== null && !module[m];
    const MODUL_GESPERRT = 'Nicht freigeschaltet — freischalten kann es der Betreiber dieser Instanz.';

    // Datenexport
    let exportLaeuft = $state(false);
    let exportFehler = $state('');

    async function exportieren() {
        if (!$orgStore?.org_id || exportLaeuft) return;
        exportLaeuft = true;
        exportFehler = '';
        try {
            await orgsApi.exportData($orgStore.org_id, slug);
        } catch (e: unknown) {
            exportFehler = e instanceof Error ? e.message : 'Export fehlgeschlagen';
        } finally {
            exportLaeuft = false;
        }
    }

    // ── Auth guard ───────────────────────────────────────────────────────────
    onMount(async () => {
        const s = (page.params as Record<string, string>).slug;
        if ($orgStore?.user_role !== 'admin') {
            goto(`/o/${s}/plan`);
            return;
        }
        try {
            module = await orgModuleApi.get();
        } catch {
            // Ohne Auskunft lieber alles zeigen als alles sperren: durchgesetzt
            // wird im Backend, der Reiter ist nur die Ansicht davon.
            module = { tracker: true, aktionsseiten: true, branding: true, ki: true };
        }
        try {
            // Selbst gehostet mit einer Organisation gibt es kein Kartengebiet je
            // Organisation (backend/app/services/saas_funktionen.py) — nur die ganze Region.
            zeigeKartengebiet = (await funktionenApi.org()).kartengebiet;
        } catch {
            zeigeKartengebiet = true;
        }
        if (activeTab === 'kartengebiet' && !zeigeKartengebiet) activeTab = 'mitglieder';
        // Was sonst der Klick auf den Reiter lädt — nach einem Neuladen steht er schon offen.
        await Promise.all([
            loadMembers(), loadLeitstellen(), frei('branding') ? loadBranding() : undefined,
            activeTab === 'gps' ? loadGpsShares() : undefined,
            activeTab === 'gps' ? loadFahrtFrist() : undefined,
            activeTab === 'ki' && frei('ki') ? loadKi() : undefined,
            activeTab === 'kartengebiet' ? loadKartengebiet() : undefined,
        ]);
    });

    // ── Kartengebiet (nur Anzeige) ──
    // Welche Länder die Organisation planen darf, entscheidet der Betreiber
    // (backend/app/services/kartengebiet.py). Hier steht nur, was gilt.
    let kartengebiet = $state<OrgKartengebiet | null>(null);
    let kartengebietFehler = $state('');
    let zeigeKartengebiet = $state(true);

    async function loadKartengebiet() {
        kartengebietFehler = '';
        try {
            kartengebiet = await kartengebietApi.get();
        } catch (e: unknown) {
            kartengebietFehler = e instanceof Error ? e.message : 'Kartengebiet konnte nicht geladen werden.';
        }
    }

    // ── Mitglieder ───────────────────────────────────────────────────────────
    let members = $state<OrgMember[]>([]);
    let membersLoading = $state(false);
    let membersError = $state('');
    let addMemberForm = $state({ email: '', role: 'beobachter' });
    let addMemberWorking = $state(false);
    let inviteForm = $state({ email: '', first_name: '', last_name: '', password: '', role: 'beobachter' });
    let inviteWorking = $state(false);
    let showInviteForm = $state(false);
    let inviteEmailHinweis = $state<EmailBefund | null>(null);

    async function loadMembers() {
        if (!$orgStore?.org_id) return;
        membersLoading = true;
        try { members = await orgsApi.listMembers($orgStore.org_id); }
        catch { membersError = 'Mitglieder konnten nicht geladen werden'; }
        finally { membersLoading = false; }
    }

    async function addMember() {
        if (!$orgStore?.org_id || !addMemberForm.email) return;
        addMemberWorking = true;
        membersError = '';
        try {
            await orgsApi.addMember($orgStore.org_id, addMemberForm.email, addMemberForm.role);
            addMemberForm = { email: '', role: 'beobachter' };
            await loadMembers();
        } catch (e: unknown) {
            membersError = e instanceof Error ? e.message : 'Fehler beim Hinzufügen';
        } finally { addMemberWorking = false; }
    }

    async function inviteMember(bestaetigt = false) {
        if (!$orgStore?.org_id || !inviteForm.email || !inviteForm.password) return;
        inviteWorking = true;
        membersError = '';
        inviteEmailHinweis = null;
        try {
            await orgsApi.inviteMember(
                $orgStore.org_id, inviteForm.email, inviteForm.password,
                inviteForm.first_name, inviteForm.last_name, bestaetigt,
            );
            // After invite, also set the role if not default
            if (inviteForm.role !== 'beobachter') {
                const fresh = await orgsApi.listMembers($orgStore.org_id);
                const invited = fresh.find(m => m.email === inviteForm.email);
                if (invited) await orgsApi.updateMemberRole($orgStore.org_id, invited.user_id, inviteForm.role);
            }
            inviteForm = { email: '', first_name: '', last_name: '', password: '', role: 'beobachter' };
            showInviteForm = false;
            await loadMembers();
        } catch (e: unknown) {
            // Abgewiesene Adresse: Hinweis am Feld, nicht in der Fehlerleiste.
            const befund = emailBefund(e);
            if (befund) inviteEmailHinweis = befund;
            else if (istFeldpruefung(e)) inviteEmailHinweis = { message: UNVOLLSTAENDIG, vorschlag: null };
            else membersError = e instanceof Error ? e.message : 'Fehler beim Einladen';
        } finally { inviteWorking = false; }
    }

    // ── Kontextmenüs: dieselben Aktionen wie die Knöpfe in der Zeile ──
    const ROLLEN: [string, string][] = [['beobachter', 'Beobachter'], ['fahrer', 'Fahrer'], ['planer', 'Planer'], ['admin', 'Admin']];

    function mitgliedEintraege(m: OrgMember): Eintraege {
        const name = [m.first_name, m.last_name].filter(Boolean).join(' ');
        return [
            { titel: name || m.email },
            ...ROLLEN.map(([wert, label]) => ({
                label: `Rolle: ${label}`, art: 'auswahl' as const, an: m.role === wert,
                aktion: () => { if (m.role !== wert) updateRole(m.user_id, wert); },
            })),
            TRENNER,
            kopieren('E-Mail kopieren', m.email),
            TRENNER,
            { label: 'Aus der Organisation entfernen', icon: '✕', gefahr: true, aktion: () => removeMember(m.user_id, m.email) },
        ];
    }

    function leitstelleEintraege(ls: Leitstelle): Eintraege {
        if (!isOwn(ls)) return [
            { titel: `${ls.name} (global)` },
            { label: 'Für uns anpassen…', icon: '✎', aktion: () => openAnpassenLs(ls) },
            kopieren('Anrufgruppe kopieren', ls.anrufgruppe),
        ];
        return [
            { titel: ls.name },
            { label: 'Bearbeiten…', icon: '✎', aktion: () => openEditLs(ls) },
            (ls.status === 'local' || ls.status === 'rejected') && {
                label: ls.basis_id ? 'Als Änderung vorschlagen' : 'Zur Freigabe senden', icon: '📤', aktion: () => submitLs(ls),
            },
            kopieren('Anrufgruppe kopieren', ls.anrufgruppe),
            TRENNER,
            ls.basis_id
                ? { label: 'Zurück zum zentralen Stand', icon: '↺', gefahr: true, aktion: () => deleteLs(ls) }
                : { label: 'Löschen', icon: '✕', gefahr: true, aktion: () => deleteLs(ls) },
        ];
    }

    function gpsEintraege(s: GpsShare): Eintraege {
        return [
            { titel: `${s.vehicleName} · ${s.convoyName}` },
            s.trackerUebersteuert && { label: 'Tracker wieder nutzen', icon: '📡', aktion: () => trackerUebersteuern(s, false) },
            !s.trackerUebersteuert && s.quelle === 'tracker' && { label: 'Tracker übersteuern', icon: '📱', aktion: () => trackerUebersteuern(s, true) },
            TRENNER,
            { label: 'GPS zurücksetzen', icon: '⟲', gefahr: true, aktion: () => resetGps(s) },
        ];
    }

    async function updateRole(userId: string, role: string) {
        if (!$orgStore?.org_id) return;
        try { await orgsApi.updateMemberRole($orgStore.org_id, userId, role); await loadMembers(); }
        catch { membersError = 'Rolle konnte nicht geändert werden'; }
    }

    async function removeMember(userId: string, email: string) {
        if (!confirm(`${email} aus der Organisation entfernen?`)) return;
        if (!$orgStore?.org_id) return;
        try { await orgsApi.removeMember($orgStore.org_id, userId); await loadMembers(); }
        catch { membersError = 'Mitglied konnte nicht entfernt werden'; }
    }

    // ── Leitstellen ──────────────────────────────────────────────────────────
    let leitstellen = $state<Leitstelle[]>([]);
    let lsError = $state('');
    let showLsModal = $state(false);
    let editingLs = $state<LeistelleDetail | null>(null);
    let lsForm = $state<LeitstelleForm>({ name: '', anrufgruppe: '', zusatz_kanaele: [] });
    let lsDialogFehler = $state('');
    // Globale Leitstelle, die gerade für die eigene Organisation angepasst wird.
    // Dann ist `editingLs` die globale (nur Vorlage) und Speichern legt die Anpassung an.
    let anpassenVon = $state<Leitstelle | null>(null);
    let lsSpeichert = $state(false);

    // ── Leitstellen: Gebiets-Picker & Übersicht ─────────────────────────────────
    let areaSel = $state<AreaSelection | null>(null);
    let areaPickerKey = $state(0);
    let editingGeo = $state<GeoJSON.Geometry | null>(null);
    let lsGeojson = $state<GeoJSON.FeatureCollection | null>(null);

    let ownOrgId = $derived($orgStore?.org_id ?? null);
    function isOwn(ls: Leitstelle): boolean { return !!ownOrgId && ls.org_id === ownOrgId; }

    let takenCodes = $derived(
        leitstellen.filter((l) => l.id !== editingLs?.id).flatMap((l) => l.district_codes ?? [])
    );
    let takenOwnerByCode = $derived.by(() => {
        const m: Record<string, string> = {};
        for (const l of leitstellen) {
            if (l.id === editingLs?.id) continue;
            for (const c of l.district_codes ?? []) m[c] = l.name;
        }
        return m;
    });

    async function loadLeitstellen() {
        try {
            leitstellen = await orgLeistellenApi.list();
            lsGeojson = await orgLeistellenApi.geojson();
        } catch { lsError = 'Leitstellen konnten nicht geladen werden'; }
    }

    function openCreateLs() {
        editingLs = null;
        anpassenVon = null;
        lsForm = { name: '', anrufgruppe: '', zusatz_kanaele: [] };
        areaSel = null;
        editingGeo = null;
        areaPickerKey++;
        showLsModal = true;
    }

    async function openAnpassenLs(ls: Leitstelle) {
        await openEditLs(ls);
        if (showLsModal) anpassenVon = ls;
    }

    async function openEditLs(ls: Leitstelle) {
        anpassenVon = null;
        try {
            editingLs = await orgLeistellenApi.get(ls.id);
            lsForm = {
                name: editingLs.name,
                anrufgruppe: editingLs.anrufgruppe,
                zusatz_kanaele: editingLs.zusatz_kanaele.map((k) => ({ ...k })),
            };
            areaSel = null;
            editingGeo = (editingLs.geometry_geojson as GeoJSON.Geometry) ?? null;
            areaPickerKey++;
            showLsModal = true;
        } catch { lsError = 'Leitstelle konnte nicht geladen werden'; }
    }

    function lsSchliessen() {
        showLsModal = false;
        anpassenVon = null;
        lsDialogFehler = '';
    }

    async function importiereGrenze(file: File) {
        if (!editingLs) return;
        await orgLeistellenApi.importBoundary(editingLs.id, file);
        editingLs = await orgLeistellenApi.get(editingLs.id);
        editingGeo = (editingLs.geometry_geojson as GeoJSON.Geometry) ?? null;
        areaSel = null;
        areaPickerKey++;
        await loadLeitstellen();
    }

    /** Darf das Formular gleich einreichen? Nicht, was schon eingereicht ist. */
    let lsKannEinreichen = $derived(
        !!anpassenVon || !editingLs || editingLs.status === 'local' || editingLs.status === 'rejected'
    );

    async function saveLs(einreichen = false) {
        if (!lsForm.name.trim() || !lsForm.anrufgruppe.trim() || lsSpeichert) return;
        lsSpeichert = true;
        lsDialogFehler = '';
        try {
            const payload = { ...bereinigt(lsForm), district_codes: areaSel && !areaSel.entfernen ? areaSel.districtCodes : undefined };
            let saved: Leitstelle;
            if (anpassenVon) {
                saved = await orgLeistellenApi.anpassen(anpassenVon.id, { ...payload, einreichen });
            } else {
                saved = editingLs
                    ? await orgLeistellenApi.update(editingLs.id, payload)
                    : await orgLeistellenApi.create(payload);
            }
            if (areaSel?.boundaryFile) {
                await orgLeistellenApi.importBoundary(saved.id, areaSel.boundaryFile);
            }
            if (areaSel?.entfernen) {
                await orgLeistellenApi.removeBoundary(saved.id);
            }
            if (einreichen && !anpassenVon && (saved.status === 'local' || saved.status === 'rejected')) {
                await orgLeistellenApi.submit(saved.id);
            }
            lsSchliessen();
            await loadLeitstellen();
        } catch (e: unknown) {
            lsDialogFehler = e instanceof Error ? e.message : 'Fehler beim Speichern';
        } finally {
            lsSpeichert = false;
        }
    }

    async function submitLs(ls: Leitstelle) {
        const frage = ls.basis_id
            ? `Eure Fassung von „${ls.basis_name ?? ls.name}" als Änderung vorschlagen? Nach Freigabe gilt sie für alle Organisationen dieser Instanz.`
            : `„${ls.name}" als Vorschlag an den Superadmin senden? Nach Freigabe ist die Leitstelle für alle Organisationen sichtbar.`;
        if (!confirm(frage)) return;
        try {
            await orgLeistellenApi.submit(ls.id);
            await loadLeitstellen();
        } catch (e: unknown) {
            lsError = e instanceof Error ? e.message : 'Fehler beim Senden';
        }
    }

    async function deleteLs(ls: Leitstelle) {
        const frage = ls.basis_id
            ? `Eure Anpassung von „${ls.basis_name ?? ls.name}" verwerfen? Danach gilt wieder der zentrale Stand.`
            : `${ls.name} wirklich löschen?`;
        if (!confirm(frage)) return;
        try {
            await orgLeistellenApi.delete(ls.id);
            await loadLeitstellen();
        } catch { lsError = 'Leitstelle konnte nicht gelöscht werden'; }
    }

    // ── GPS-Freigaben ────────────────────────────────────────────────────────
    interface GpsShare {
        convoyId: string; convoyName: string; vehicleId: string; vehicleName: string; recordedAt: string;
        // Woher die Position kommt und ob die Führung den Tracker übersteuert hat
        // (`$lib/tracking/positionsquelle`).
        quelle: 'tracker' | null; trackerUebersteuert: boolean;
    }
    let gpsShares = $state<GpsShare[]>([]);
    let gpsLoading = $state(false);
    let gpsError = $state('');

    // ── Fahrtaufzeichnung: Löschfrist ──
    // Gezählt ab dem letzten Punkt eines Konvois (backend/app/api/routes/fahrt.py).
    const FAHRT_FRIST_MIN = 7;
    const FAHRT_FRIST_MAX = 730;
    let fahrtFrist = $state<number | null>(null);
    let fahrtFristGespeichert = $state<number | null>(null);
    let fahrtFristFehler = $state('');
    let fahrtFristLaeuft = $state(false);

    async function loadFahrtFrist() {
        fahrtFristFehler = '';
        try {
            fahrtFrist = fahrtFristGespeichert = (await fahrtApi.fahrtEinstellung()).aufbewahrung_tage;
        } catch (e) {
            fahrtFristFehler = e instanceof Error ? e.message : 'Löschfrist konnte nicht geladen werden';
        }
    }

    async function fahrtFristSpeichern() {
        const tage = Number(fahrtFrist);
        if (!Number.isInteger(tage) || tage < FAHRT_FRIST_MIN || tage > FAHRT_FRIST_MAX) {
            fahrtFristFehler = `Bitte ${FAHRT_FRIST_MIN} bis ${FAHRT_FRIST_MAX} Tage angeben.`;
            return;
        }
        fahrtFristFehler = '';
        fahrtFristLaeuft = true;
        try {
            fahrtFristGespeichert = (await fahrtApi.fahrtEinstellungSetzen(tage))?.aufbewahrung_tage ?? tage;
            fahrtFrist = fahrtFristGespeichert;
        } catch (e) {
            fahrtFristFehler = e instanceof Error ? e.message : 'Löschfrist konnte nicht gespeichert werden';
        } finally {
            fahrtFristLaeuft = false;
        }
    }

    async function loadGpsShares() {
        gpsLoading = true;
        gpsError = '';
        try {
            const convoys = await convoysApi.list();
            const lists = await Promise.all(
                convoys.map(async (c) => {
                    const positions = await trackingApi.getPositions(c.id);
                    if (positions.length === 0) return [] as GpsShare[];
                    const nameById = new Map(
                        c.convoy_vehicles.map((cv) => [
                            cv.vehicle.id,
                            cv.vehicle.callsign ? `${cv.vehicle.name} (${cv.vehicle.callsign})` : cv.vehicle.name,
                        ])
                    );
                    const uebersteuert = new Set(
                        c.convoy_vehicles.filter((cv) => cv.tracker_uebersteuert_at).map((cv) => cv.vehicle.id)
                    );
                    return positions.map((p) => ({
                        convoyId: c.id,
                        convoyName: c.name,
                        vehicleId: p.vehicle_id,
                        vehicleName: nameById.get(p.vehicle_id) ?? p.vehicle_id.slice(0, 8),
                        recordedAt: p.recorded_at,
                        quelle: p.quelle === 'tracker' ? ('tracker' as const) : null,
                        trackerUebersteuert: uebersteuert.has(p.vehicle_id),
                    }));
                })
            );
            gpsShares = lists.flat().sort(
                (a, b) => a.convoyName.localeCompare(b.convoyName) || a.vehicleName.localeCompare(b.vehicleName)
            );
        } catch {
            gpsError = 'GPS-Freigaben konnten nicht geladen werden';
        } finally {
            gpsLoading = false;
        }
    }

    // Tracker übersteuern: Dann gilt für dieses Fahrzeug im Verband das Telefon,
    // was der Tracker schickt, wird verworfen. Kein automatischer Rückfall — wer
    // übersteuert hat, nimmt es hier auch zurück.
    async function trackerUebersteuern(share: GpsShare, an: boolean) {
        const frage = an
            ? `Tracker von „${share.vehicleName}" im Verband „${share.convoyName}" übersteuern?\n\nDanach gilt die Position vom Telefon der Besatzung; was der Tracker sendet, wird verworfen, bis die Übersteuerung zurückgenommen ist.`
            : `Tracker von „${share.vehicleName}" wieder gelten lassen?`;
        if (!confirm(frage)) return;
        try {
            await trackingApi.setPositionsquelle(share.convoyId, share.vehicleId, an);
            await loadGpsShares();
        } catch {
            gpsError = 'Die Positionsquelle konnte nicht umgestellt werden';
        }
    }

    async function resetGps(share: GpsShare) {
        if (!confirm(`GPS-Freigabe von „${share.vehicleName}" im Verband „${share.convoyName}" zurücksetzen?`)) return;
        try {
            await trackingApi.clearVehiclePosition(share.convoyId, share.vehicleId);
            gpsShares = gpsShares.filter((s) => !(s.convoyId === share.convoyId && s.vehicleId === share.vehicleId));
        } catch {
            gpsError = 'GPS-Freigabe konnte nicht zurückgesetzt werden';
        }
    }

    function formatTimestamp(iso: string): string {
        const d = new Date(iso);
        return d.toLocaleString('de-DE', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
    }

    // ── KI-Zugriff (MCP) ──────────────────────────────────────────────────────
    //
    // Zwei Schalter übereinander: der Betreiber der Instanz gibt die
    // Schnittstelle frei (`instanz_aktiv`), diese Organisation entscheidet, ob
    // sie sie benutzt. Standard ist aus — deshalb wird hier nichts
    // vorausgewählt, was nicht vom Server kommt.
    let kiPolicy = $state<OrgMcpPolicy | null>(null);
    let kiForm = $state({ enabled: false, scopes: [] as string[], bereiche: [] as string[] });
    let kiConnections = $state<OrgMcpConnection[]>([]);
    let kiLoading = $state(false);
    let kiSaving = $state(false);
    let kiError = $state('');
    let kiSuccess = $state('');

    // Der Basis-Scope steht nicht zur Wahl: ohne ihn käme keine Verbindung
    // zustande. Er wird angezeigt, aber nicht als Kästchen.
    const kiWaehlbareScopes = $derived(
        kiPolicy?.verfuegbare_scopes.filter((s) => s.wert !== kiPolicy?.basis_scope) ?? []
    );
    const kiGeaendert = $derived(
        !!kiPolicy &&
            (kiForm.enabled !== kiPolicy.enabled ||
                [...kiForm.scopes].sort().join(' ') !== [...kiPolicy.scopes].sort().join(' ') ||
                [...kiForm.bereiche].sort().join(' ') !== [...kiPolicy.bereiche].sort().join(' '))
    );

    function kiUebernehmen(policy: OrgMcpPolicy) {
        kiPolicy = policy;
        kiForm = {
            enabled: policy.enabled,
            scopes: [...policy.scopes],
            bereiche: [...policy.bereiche],
        };
    }

    async function loadKi() {
        kiLoading = true;
        kiError = '';
        try {
            const [policy, connections] = await Promise.all([
                orgMcpApi.read(),
                orgMcpApi.listConnections(),
            ]);
            kiUebernehmen(policy);
            kiConnections = connections;
        } catch (e: unknown) {
            kiError = e instanceof Error ? e.message : 'KI-Einstellungen konnten nicht geladen werden';
        } finally {
            kiLoading = false;
        }
    }

    function kiToggle(liste: 'scopes' | 'bereiche', wert: string, an: boolean) {
        const vorhanden = kiForm[liste];
        kiForm = {
            ...kiForm,
            [liste]: an ? [...new Set([...vorhanden, wert])] : vorhanden.filter((e) => e !== wert),
        };
    }

    async function saveKi() {
        kiSaving = true;
        kiError = '';
        kiSuccess = '';
        try {
            kiUebernehmen(await orgMcpApi.save(kiForm));
            kiSuccess = kiForm.enabled
                ? 'Gespeichert. Die Freigabe wirkt sofort — auch auf bestehende Verbindungen.'
                : 'Gespeichert. Bestehende Verbindungen laufen ab sofort ins Leere.';
            setTimeout(() => { kiSuccess = ''; }, 6000);
        } catch (e: unknown) {
            kiError = e instanceof Error ? e.message : 'Speichern fehlgeschlagen';
        } finally {
            kiSaving = false;
        }
    }

    async function kiTrennen(verbindung: OrgMcpConnection) {
        if (!confirm(`Verbindung von „${verbindung.client_name}" trennen?`)) return;
        kiError = '';
        try {
            await orgMcpApi.disconnect(verbindung.family_id);
            kiConnections = kiConnections.filter((c) => c.family_id !== verbindung.family_id);
        } catch (e: unknown) {
            kiError = e instanceof Error ? e.message : 'Trennen fehlgeschlagen';
        }
    }

    // ── Branding ──────────────────────────────────────────────────────────────
    let brandingForm = $state<BrandingUpdate>({
        app_name: BRANDING_DEFAULTS.app_name,
        color_primary: BRANDING_DEFAULTS.color_primary,
        color_primary_hover: BRANDING_DEFAULTS.color_primary_hover,
        color_accent: BRANDING_DEFAULTS.color_accent,
        color_bg: BRANDING_DEFAULTS.color_bg,
        color_surface: BRANDING_DEFAULTS.color_surface,
        color_nav_bg: BRANDING_DEFAULTS.color_nav_bg,
        color_nav_text: BRANDING_DEFAULTS.color_nav_text,
        color_text: BRANDING_DEFAULTS.color_text,
        color_text_muted: BRANDING_DEFAULTS.color_text_muted,
    });
    let logoMainPreview = $state<string | null>(null);
    let logoHorizPreview = $state<string | null>(null);
    let brandingSaving = $state(false);
    let brandingError = $state('');
    let brandingSuccess = $state(false);

    $effect(() => {
        if (activeTab !== 'branding' || !frei('branding')) {
            applyBranding($brandingStore);
            return;
        }
        const root = document.documentElement;
        root.style.setProperty('--color-primary', brandingForm.color_primary);
        root.style.setProperty('--color-primary-hover', brandingForm.color_primary_hover);
        root.style.setProperty('--color-accent', brandingForm.color_accent);
        root.style.setProperty('--color-bg', brandingForm.color_bg);
        root.style.setProperty('--color-surface', brandingForm.color_surface);
        root.style.setProperty('--color-nav-bg', brandingForm.color_nav_bg);
        root.style.setProperty('--color-nav-text', brandingForm.color_nav_text);
        root.style.setProperty('--color-text', brandingForm.color_text);
        root.style.setProperty('--color-text-muted', brandingForm.color_text_muted);
    });

    async function loadBranding() {
        try {
            const data = await orgBrandingApi.get();
            brandingForm = {
                app_name: data.app_name,
                color_primary: data.color_primary,
                color_primary_hover: data.color_primary_hover,
                color_accent: data.color_accent,
                color_bg: data.color_bg,
                color_surface: data.color_surface,
                color_nav_bg: data.color_nav_bg,
                color_nav_text: data.color_nav_text,
                color_text: data.color_text,
                color_text_muted: data.color_text_muted,
            };
            logoMainPreview = data.logo_main_url;
            logoHorizPreview = data.logo_horizontal_url;
        } catch { /* keep defaults */ }
    }

    async function saveBranding() {
        brandingError = '';
        brandingSuccess = false;
        brandingSaving = true;
        try {
            const result = await orgBrandingApi.update(brandingForm);
            setOrgBranding({ ...result });
            brandingForm = {
                app_name: result.app_name,
                color_primary: result.color_primary,
                color_primary_hover: result.color_primary_hover,
                color_accent: result.color_accent,
                color_bg: result.color_bg,
                color_surface: result.color_surface,
                color_nav_bg: result.color_nav_bg,
                color_nav_text: result.color_nav_text,
                color_text: result.color_text,
                color_text_muted: result.color_text_muted,
            };
            logoMainPreview = result.logo_main_url;
            logoHorizPreview = result.logo_horizontal_url;
            brandingSuccess = true;
            setTimeout(() => { brandingSuccess = false; }, 3000);
        } catch (e: unknown) {
            brandingError = e instanceof Error ? e.message : 'Fehler beim Speichern';
        } finally {
            brandingSaving = false;
        }
    }

    async function resetBrandingDefaults() {
        if (!confirm('Alle Branding-Anpassungen dieser Organisation entfernen und zum Plattform-Branding zurückkehren?')) return;
        brandingError = '';
        try {
            const result = await orgBrandingApi.reset();
            setOrgBranding({ ...result });
            brandingForm = {
                app_name: result.app_name,
                color_primary: result.color_primary,
                color_primary_hover: result.color_primary_hover,
                color_accent: result.color_accent,
                color_bg: result.color_bg,
                color_surface: result.color_surface,
                color_nav_bg: result.color_nav_bg,
                color_nav_text: result.color_nav_text,
                color_text: result.color_text,
                color_text_muted: result.color_text_muted,
            };
            logoMainPreview = result.logo_main_url;
            logoHorizPreview = result.logo_horizontal_url;
        } catch (e: unknown) {
            brandingError = e instanceof Error ? e.message : 'Fehler beim Zurücksetzen';
        }
    }

    function onAdminLogoMainChange(e: Event) {
        const file = (e.target as HTMLInputElement).files?.[0];
        if (!file) return;
        logoMainPreview = URL.createObjectURL(file);
        orgBrandingApi.uploadLogo('main', file)
            .then(result => setOrgBranding({ ...result }))
            .catch(() => { brandingError = 'Logo-Upload fehlgeschlagen'; });
    }

    function onAdminLogoHorizChange(e: Event) {
        const file = (e.target as HTMLInputElement).files?.[0];
        if (!file) return;
        logoHorizPreview = URL.createObjectURL(file);
        orgBrandingApi.uploadLogo('horizontal', file)
            .then(result => setOrgBranding({ ...result }))
            .catch(() => { brandingError = 'Logo-Upload fehlgeschlagen'; });
    }

</script>

<div class="admin-page">
    <div class="admin-header">
        <h1 class="saison-deko" data-versteck="gold">Org-Admin — {$orgStore?.org_name ?? ''}</h1>
        <div class="kopf-aktionen">
            {#if $saisonStore.saison}
                <button
                    class="melden-link"
                    onclick={() => saisonStore.umschalten()}
                    aria-pressed={$saisonStore.aktiv}
                    aria-label="Saison-Design {$saisonStore.saison.name} {$saisonStore.aktiv ? 'ausschalten' : 'einschalten'}"
                >{$saisonStore.saison.symbol}</button>
            {/if}
            <a class="melden-link handbuch-link" href="/handbuecher" target="_blank" rel="noopener" title="Handbücher als PDF">📖 Handbuch</a>
            <button class="melden-link" onclick={() => feedbackStore.open('bug')}>🐞 Melden</button>
            <a href="/o/{slug}/plan" class="back-link">← Plan</a>
        </div>
    </div>

    <TabLeiste aktiv={activeTab}>
        <button class="tab" class:active={activeTab === 'mitglieder'} onclick={() => { activeTab = 'mitglieder'; loadMembers(); }}>Mitglieder</button>
        <button class="tab" class:active={activeTab === 'leitstellen'} onclick={() => (activeTab = 'leitstellen')}>Leitstellen</button>
        <button class="tab" class:active={activeTab === 'gps'} onclick={() => { activeTab = 'gps'; loadGpsShares(); loadFahrtFrist(); }}>GPS-Freigaben</button>
        <button class="tab" class:active={activeTab === 'tracker'} class:inaktiv={gesperrt('tracker')} title={gesperrt('tracker') ? MODUL_GESPERRT : undefined} onclick={() => (activeTab = 'tracker')}>{#if gesperrt('tracker')}🔒 {/if}Tracker</button>
        <button class="tab" class:active={activeTab === 'aktion'} class:inaktiv={gesperrt('aktionsseiten')} title={gesperrt('aktionsseiten') ? MODUL_GESPERRT : undefined} onclick={() => (activeTab = 'aktion')}>{#if gesperrt('aktionsseiten')}🔒 {/if}Aktionsseiten</button>
        <button class="tab" class:active={activeTab === 'marschbefehl'} onclick={() => (activeTab = 'marschbefehl')}>Marschbefehl</button>
        <button class="tab" class:active={activeTab === 'branding'} class:inaktiv={gesperrt('branding')} title={gesperrt('branding') ? MODUL_GESPERRT : undefined} onclick={() => activeTab = 'branding'}>{#if gesperrt('branding')}🔒 {/if}Branding</button>
        <button class="tab" class:active={activeTab === 'ki'} class:inaktiv={gesperrt('ki')} title={gesperrt('ki') ? MODUL_GESPERRT : undefined} onclick={() => { activeTab = 'ki'; if (frei('ki')) loadKi(); }}>{#if gesperrt('ki')}🔒 {/if}KI-Zugriff</button>
        {#if zeigeKartengebiet}
            <button class="tab" class:active={activeTab === 'kartengebiet'} onclick={() => { activeTab = 'kartengebiet'; loadKartengebiet(); }}>Kartengebiet</button>
        {/if}
        <button class="tab" class:active={activeTab === 'daten'} onclick={() => (activeTab = 'daten')}>Datenexport</button>
        <!-- Demo-Organisationen haben keine Wiederherstellungspunkte (das Backend antwortet 404). -->
        {#if !$orgStore?.is_demo}
            <button class="tab" class:active={activeTab === 'wiederherstellung'} onclick={() => (activeTab = 'wiederherstellung')}>Wiederherstellung</button>
        {/if}
    </TabLeiste>

    <!-- ── Wiederherstellung ── -->
    {#if activeTab === 'wiederherstellung' && !$orgStore?.is_demo}
        <Wiederherstellung />
    {/if}

    <!-- ── Marschbefehl-Vorlage ── -->
    {#if activeTab === 'marschbefehl'}
        <MarschbefehlVorlage />
    {/if}

    <!-- ── Kartengebiet ── -->
    {#if activeTab === 'kartengebiet'}
        {#if kartengebietFehler}
            <div class="error-bar">{kartengebietFehler} <button onclick={() => (kartengebietFehler = '')}>✕</button></div>
        {/if}

        <div class="section" use:klappbar={{ id: 'org-kartengebiet', offen: true }}>
            <div class="section-header">
                <strong>Freigeschaltete Länder</strong>
            </div>
            {#if !kartengebiet}
                {#if !kartengebietFehler}<p class="hint">Lade…</p>{/if}
            {:else if kartengebiet.laender === null}
                <p data-testid="kartengebiet-stand">
                    <span class="land-chip">🗺 Ganze Kartenregion dieser Instanz</span>
                </p>
                <p class="hint" style="margin:.5rem 0 0">
                    Geplant werden kann überall, wo die Instanz Kartendaten geladen hat.
                </p>
            {:else}
                <p class="land-liste" data-testid="kartengebiet-stand">
                    {#each kartengebiet.laender as land (land.pfad)}
                        <span class="land-chip">{land.name}</span>
                    {/each}
                </p>
                <p class="hint" style="margin:.5rem 0 0">
                    Start, Ziel und Wegpunkte müssen in diesen Ländern liegen, und die Route verlässt sie
                    nicht — auch nicht für eine Abkürzung durchs Nachbarland. Die Adresssuche zeigt nur
                    Treffer darin, auf der Planungskarte ist alles andere abgedunkelt, und unter Leitstellen
                    stehen nur die aus diesen Ländern (eigene immer). Live-Tracking ist davon nicht
                    betroffen.
                </p>
            {/if}
            {#if kartengebiet}
                <p class="hint" style="margin:.5rem 0 0">
                    {kartengebiet.entschieden
                        ? 'Festgelegt vom Betreiber dieser Instanz.'
                        : 'Standard dieser Instanz — der Betreiber hat für Ihre Organisation nichts anderes festgelegt.'}
                    Weitere Länder schaltet der Betreiber frei.
                </p>
            {/if}
        </div>
    {/if}

    <!-- ── Datenexport ── -->
    {#if activeTab === 'daten'}
        {#if exportFehler}
            <div class="error-bar">{exportFehler} <button onclick={() => (exportFehler = '')}>✕</button></div>
        {/if}

        <div class="section" use:klappbar={{ id: 'org-datenexport', offen: true }}>
            <div class="section-header">
                <strong>Alle Daten der Organisation herunterladen</strong>
            </div>
            <p class="hint" style="margin:0 0 .75rem">
                Ein ZIP mit allen Daten dieser Organisation: Mitglieder, Fahrzeuge, Konvois mit
                Wegpunkten und Routen, Leitstellen, API-Schlüssel, KI-Freigabe, Aktivität,
                Protokoll und die hochgeladenen Logos. Passwörter, Schlüssel und die Adressen der
                Tracking-Links sind nicht enthalten. Jeder Export wird im Protokoll vermerkt.
            </p>
            <p class="hint" style="margin:0 0 .75rem">
                Die Datei enthält E-Mail-Adressen und IP-Adressen der Mitglieder — bitte entsprechend
                sicher aufbewahren.
            </p>
            <button class="btn-small" disabled={exportLaeuft} onclick={exportieren}>
                {exportLaeuft ? 'Export läuft…' : '⬇ Export herunterladen'}
            </button>
        </div>
    {/if}

    <!-- ── Mitglieder ── -->
    {#if activeTab === 'mitglieder'}
        {#if membersError}
            <div class="error-bar">{membersError} <button onclick={() => (membersError = '')}>✕</button></div>
        {/if}

        <div class="section" use:klappbar={{ id: 'org-mitglieder', offen: true }}>
            <div class="section-header">
                <strong>Mitglieder ({members.length})</strong>
                <div style="display:flex;gap:.4rem">
                    <button class="btn-small" onclick={() => (showInviteForm = !showInviteForm)}>+ Einladen</button>
                    <button class="btn-small" onclick={loadMembers}>↺</button>
                </div>
            </div>

            <!-- Neuen einladen (Konto anlegen + hinzufügen) -->
            {#if showInviteForm}
                <div class="invite-section">
                    <p class="invite-label">Neuen Benutzer einladen (Konto wird angelegt)</p>
                    <div class="invite-row">
                        <input type="text" placeholder="Vorname" bind:value={inviteForm.first_name} />
                        <input type="text" placeholder="Nachname" bind:value={inviteForm.last_name} />
                        <input
                            id="einladen-email"
                            type="email"
                            placeholder="E-Mail *"
                            bind:value={inviteForm.email}
                            aria-invalid={inviteEmailHinweis ? 'true' : undefined}
                            aria-describedby={inviteEmailHinweis ? 'einladen-email-hinweis' : undefined}
                            oninput={() => (inviteEmailHinweis = null)}
                        />
                        <input type="password" placeholder="Passwort *" bind:value={inviteForm.password} autocomplete="new-password" />
                        <select bind:value={inviteForm.role}>
                            <option value="beobachter">Beobachter</option>
                            <option value="fahrer">Fahrer</option>
                            <option value="planer">Planer</option>
                            <option value="admin">Admin</option>
                        </select>
                        <button class="btn-small" onclick={() => inviteMember()} disabled={inviteWorking || !inviteForm.email || !inviteForm.password}>
                            {inviteWorking ? '…' : 'Einladen'}
                        </button>
                        <button class="btn-small" onclick={() => (showInviteForm = false)}>✕</button>
                    </div>
                    {#if inviteEmailHinweis}
                        <div class="einladen-hinweis">
                            <EmailHinweis
                                id="einladen-email-hinweis"
                                meldung={inviteEmailHinweis.message}
                                vorschlag={inviteEmailHinweis.vorschlag}
                                neinLabel="Nein, trotzdem einladen"
                                onja={() => { inviteForm.email = inviteEmailHinweis?.vorschlag ?? inviteForm.email; void inviteMember(); }}
                                onnein={() => inviteMember(true)}
                            />
                        </div>
                    {/if}
                </div>
            {/if}

            <!-- Bestehenden User hinzufügen -->
            <div class="add-member-row">
                <input type="email" placeholder="E-Mail (bestehendes Konto)" bind:value={addMemberForm.email} class="add-email" />
                <select bind:value={addMemberForm.role} class="add-role">
                    <option value="beobachter">Beobachter</option>
                    <option value="fahrer">Fahrer</option>
                    <option value="planer">Planer</option>
                    <option value="admin">Admin</option>
                </select>
                <button class="btn-small" onclick={addMember} disabled={addMemberWorking || !addMemberForm.email}>
                    {addMemberWorking ? '…' : '+ Hinzufügen'}
                </button>
            </div>

            {#if membersLoading}
                <p class="hint">Lade…</p>
            {:else}
                <table class="user-table">
                    <thead>
                        <tr>
                            <th>Name</th>
                            <th>E-Mail</th>
                            <th>Rolle</th>
                            <th></th>
                        </tr>
                    </thead>
                    <tbody>
                        {#each members as m}
                            <tr use:kontextmenue={() => mitgliedEintraege(m)}>
                                <td>
                                    {#if m.first_name || m.last_name}
                                        {[m.first_name, m.last_name].filter(Boolean).join(' ')}
                                    {:else}
                                        <span class="hint">—</span>
                                    {/if}
                                </td>
                                <td>{m.email}</td>
                                <td>
                                    <select class="role-select-inline" value={m.role}
                                        onchange={(e) => updateRole(m.user_id, (e.target as HTMLSelectElement).value)}>
                                        <option value="beobachter">Beobachter</option>
                                        <option value="fahrer">Fahrer</option>
                                        <option value="planer">Planer</option>
                                        <option value="admin">Admin</option>
                                    </select>
                                </td>
                                <td class="actions-cell">
                                    <button class="btn-small danger" onclick={() => removeMember(m.user_id, m.email)}>✕</button>
                                </td>
                            </tr>
                        {/each}
                        {#if members.length === 0}
                            <tr><td colspan="4" class="hint" style="text-align:center">Noch keine Mitglieder.</td></tr>
                        {/if}
                    </tbody>
                </table>
            {/if}
        </div>
    {/if}

    <!-- ── Leitstellen ── -->
    {#if activeTab === 'leitstellen'}
        {#if lsError}
            <div class="error-bar">{lsError} <button onclick={() => (lsError = '')}>✕</button></div>
        {/if}

        {#if lsGeojson && lsGeojson.features.length > 0}
            <div class="section" use:klappbar={'org-leitstellen-karte'}>
                <div class="section-header"><strong>Übersicht</strong></div>
                <LeitstellenOverviewMap geojson={lsGeojson} />
                <p class="hint" style="margin:.4rem 0 0">Blau = global · Rot = org-eigen bzw. eure Anpassung</p>
            </div>
        {/if}

        <div class="section" use:klappbar={{ id: 'org-leitstellen', offen: true }}>
            <div class="section-header">
                <strong>Leitstellen ({leitstellen.length})</strong>
                <button class="btn-small" onclick={openCreateLs}>+ Neu</button>
            </div>

            <LeitstellenTable items={leitstellen} statusLabels={{ pending: 'Eingereicht' }} kontext={leitstelleEintraege}>
                {#snippet actions(ls)}
                    {#if isOwn(ls)}
                        <div>
                            {#if ls.status === 'local' || ls.status === 'rejected'}
                                <button class="btn-small primary" onclick={() => submitLs(ls)}
                                    title={ls.basis_id ? 'Als Änderung an der globalen Leitstelle vorschlagen' : 'Zur Freigabe senden'}>📤 {ls.basis_id ? 'Vorschlagen' : 'Senden'}</button>
                            {:else if ls.status === 'pending'}
                                <span class="hint">wartet auf Freigabe</span>
                            {/if}
                            <button class="btn-small" onclick={() => openEditLs(ls)} title="Bearbeiten">✎</button>
                            {#if ls.basis_id}
                                <button class="btn-small danger" onclick={() => deleteLs(ls)} title="Zurück zum zentralen Stand">↺</button>
                            {:else}
                                <button class="btn-small danger" onclick={() => deleteLs(ls)} title="Löschen">✕</button>
                            {/if}
                        </div>
                    {:else}
                        <div>
                            <button class="btn-small" onclick={() => openAnpassenLs(ls)}
                                title="Eigene Fassung anlegen — Rufgruppen ergänzen, Gebiet ändern, optional als Änderung vorschlagen">✎ Anpassen</button>
                        </div>
                    {/if}
                {/snippet}
            </LeitstellenTable>
        </div>
    {/if}

    <!-- ── GPS-Freigaben ── -->
    {#if activeTab === 'gps'}
        {#if gpsError}
            <div class="error-bar">{gpsError} <button onclick={() => (gpsError = '')}>✕</button></div>
        {/if}

        <div class="section" use:klappbar={{ id: 'org-gps', offen: true }}>
            <div class="section-header">
                <strong>Aktive GPS-Freigaben ({gpsShares.length})</strong>
                <button class="btn-small" onclick={loadGpsShares}>↺</button>
            </div>

            <p class="hint" style="margin:0 0 .75rem">
                Fahrzeuge, die aktuell ihre Position senden. „Zurücksetzen" löscht die Position und
                beendet die GPS-Freigabe – die sendende App stoppt automatisch. Sendet ein Tracker,
                gehört ihm die Position; „Tracker übersteuern" lässt stattdessen das Telefon der
                Besatzung gelten, bis die Übersteuerung zurückgenommen wird.
            </p>

            {#if gpsLoading}
                <p class="hint">Lade…</p>
            {:else}
                <table class="user-table">
                    <thead>
                        <tr>
                            <th>Verband</th>
                            <th>Fahrzeug</th>
                            <th>Letztes Update</th>
                            <th>Quelle</th>
                            <th></th>
                        </tr>
                    </thead>
                    <tbody>
                        {#each gpsShares as s (s.convoyId + s.vehicleId)}
                            <tr use:kontextmenue={() => gpsEintraege(s)}>
                                <td>{s.convoyName}</td>
                                <td>{s.vehicleName}</td>
                                <td>{formatTimestamp(s.recordedAt)}</td>
                                <td>
                                    {s.quelle === 'tracker' ? 'Tracker' : 'App / Fahrer-Link'}
                                    {#if s.trackerUebersteuert}<span class="hint"> · Tracker übersteuert</span>{/if}
                                </td>
                                <td class="actions-cell">
                                    {#if s.trackerUebersteuert}
                                        <button class="btn-small" onclick={() => trackerUebersteuern(s, false)}>Tracker wieder nutzen</button>
                                    {:else if s.quelle === 'tracker'}
                                        <button class="btn-small" onclick={() => trackerUebersteuern(s, true)}>Tracker übersteuern</button>
                                    {/if}
                                    <button class="btn-small danger" onclick={() => resetGps(s)}>GPS zurücksetzen</button>
                                </td>
                            </tr>
                        {/each}
                        {#if gpsShares.length === 0}
                            <tr><td colspan="5" class="hint" style="text-align:center">Keine aktiven GPS-Freigaben.</td></tr>
                        {/if}
                    </tbody>
                </table>
            {/if}
        </div>
    {/if}

    {#if activeTab === 'gps'}
        <div class="section" use:klappbar={'org-fahrtaufzeichnung'}>
            <div class="section-header">
                <strong>Fahrtaufzeichnung</strong>
            </div>
            <p class="hint" style="margin:0 0 .75rem">
                Zeichnet ein Konvoi seine Fahrt auf (Schalter in der Planung), werden die gefahrenen
                Strecken so lange aufbewahrt und danach gelöscht — gezählt ab dem letzten Punkt der
                Fahrt. Erlaubt sind {FAHRT_FRIST_MIN} bis {FAHRT_FRIST_MAX} Tage.
            </p>
            {#if fahrtFristFehler}
                <div class="error-bar" role="alert">{fahrtFristFehler} <button onclick={() => (fahrtFristFehler = '')}>✕</button></div>
            {/if}
            <div class="fahrt-frist">
                <label>
                    Aufbewahrung in Tagen
                    <input type="number" min={FAHRT_FRIST_MIN} max={FAHRT_FRIST_MAX} step="1" bind:value={fahrtFrist} disabled={fahrtFrist === null && !fahrtFristFehler} />
                </label>
                <button class="btn-small" onclick={fahrtFristSpeichern} disabled={fahrtFristLaeuft || fahrtFrist === null || fahrtFrist === fahrtFristGespeichert}>
                    Löschfrist speichern
                </button>
            </div>
        </div>
    {/if}

    <!-- ── KI-Zugriff (MCP) ── -->
    {#snippet modulGesperrt(name: string)}
        <div class="section modul-gesperrt" data-testid="modul-gesperrt">
            <div class="section-header"><strong>🔒 {name}</strong></div>
            <p class="hint">
                Dieses Modul ist für Ihre Organisation nicht freigeschaltet. Freischalten kann es der
                Betreiber dieser Instanz. Bereits gespeicherte Einstellungen bleiben erhalten und gelten
                wieder, sobald es freigeschaltet ist.
            </p>
        </div>
    {/snippet}

    {#if activeTab === 'tracker'}
        {#if gesperrt('tracker')}
            {@render modulGesperrt('Tracker')}
        {:else if frei('tracker')}
            <TrackerVerwaltung />
        {/if}
    {/if}

    {#if activeTab === 'aktion'}
        {#if gesperrt('aktionsseiten')}
            {@render modulGesperrt('Aktionsseiten')}
        {:else if frei('aktionsseiten')}
            <AktionsseitenVerwaltung />
        {/if}
    {/if}

    {#if activeTab === 'ki' && gesperrt('ki')}
        {@render modulGesperrt('KI-Zugriff')}
    {:else if activeTab === 'ki'}
        {#if kiError}
            <div class="error-bar">{kiError} <button onclick={() => (kiError = '')}>✕</button></div>
        {/if}
        {#if kiSuccess}
            <div class="success-bar">{kiSuccess}</div>
        {/if}

        {#if kiLoading || !kiPolicy}
            <div class="section"><p class="hint">Lade…</p></div>
        {:else}
            <div class="section" use:klappbar={{ id: 'org-ki-richtlinie', offen: true }}>
                <div class="section-header">
                    <strong>KI-Zugriff auf diese Organisation</strong>
                    <button class="btn-small" onclick={loadKi}>↺</button>
                </div>

                <p class="hint" style="margin:-.25rem 0 1rem">
                    Ein KI-Assistent (ChatGPT, Claude und andere) kann auf Konvois, Fahrzeuge und
                    Routen dieser Organisation zugreifen — aber nur, wenn ein Mitglied die
                    Verbindung ausdrücklich erteilt hat, und nur im Umfang, den Sie hier freigeben.
                    <strong>Standardmäßig ist der Zugriff aus.</strong>
                </p>

                {#if !kiPolicy.instanz_aktiv}
                    <p class="ki-warnung">
                        Der Betreiber dieser Instanz hat die KI-Schnittstelle abgeschaltet. Was Sie
                        hier einstellen, wird gespeichert und greift, sobald er sie einschaltet —
                        bis dahin kommt keine Verbindung zustande.
                    </p>
                {/if}

                <label class="ki-schalter">
                    <input
                        type="checkbox"
                        checked={kiForm.enabled}
                        onchange={(e) => (kiForm = { ...kiForm, enabled: e.currentTarget.checked })}
                    />
                    <span>KI-Zugriff für diese Organisation erlauben</span>
                </label>

                <fieldset class="ki-gruppe" disabled={!kiForm.enabled}>
                    <legend>Worauf — die freigegebenen Bereiche</legend>
                    <p class="hint" style="margin:0 0 .5rem">
                        Was nicht angekreuzt ist, ist über die Schnittstelle nicht zu bekommen:
                        weder lesend noch schreibend, und auch nicht über einen Umweg.
                    </p>
                    {#each kiPolicy.verfuegbare_bereiche as bereich (bereich.wert)}
                        <label class="ki-option">
                            <input
                                type="checkbox"
                                checked={kiForm.bereiche.includes(bereich.wert)}
                                onchange={(e) => kiToggle('bereiche', bereich.wert, e.currentTarget.checked)}
                            />
                            <span>{bereich.label}</span>
                        </label>
                    {/each}
                </fieldset>

                <fieldset class="ki-gruppe" disabled={!kiForm.enabled}>
                    <legend>Wie weit — lesen oder schreiben</legend>
                    <p class="hint" style="margin:0 0 .5rem">
                        Lesen ist die Grundlage und lässt sich nicht abwählen — ohne sie käme keine
                        Verbindung zustande. Alles Weitere kommt nur dazu, wenn Sie es freigeben.
                        Löschen kann die Schnittstelle in keinem Fall.
                    </p>
                    <label class="ki-option ki-option-fest">
                        <input type="checkbox" checked disabled />
                        <span>
                            {kiPolicy.verfuegbare_scopes.find((s) => s.wert === kiPolicy?.basis_scope)?.label ?? kiPolicy.basis_scope}
                            <em>— immer</em>
                        </span>
                    </label>
                    {#each kiWaehlbareScopes as scope (scope.wert)}
                        <label class="ki-option">
                            <input
                                type="checkbox"
                                checked={kiForm.scopes.includes(scope.wert)}
                                onchange={(e) => kiToggle('scopes', scope.wert, e.currentTarget.checked)}
                            />
                            <span>{scope.label}</span>
                        </label>
                    {/each}
                </fieldset>

                <p class="hint" style="margin:.75rem 0">
                    Die Rolle des Mitglieds bleibt die zweite Grenze: ein Beobachter kann auch bei
                    voller Freigabe nichts Schreibendes erteilen.
                    {#if kiPolicy.updated_at}
                        Zuletzt geändert: {formatTimestamp(kiPolicy.updated_at)}.
                    {/if}
                </p>

                <button class="btn-primary" disabled={kiSaving || !kiGeaendert} onclick={saveKi}>
                    {kiSaving ? 'Speichere…' : 'Speichern'}
                </button>
            </div>

            <div class="section" use:klappbar={'org-ki-verbindungen'}>
                <div class="section-header">
                    <strong>Bestehende Verbindungen ({kiConnections.length})</strong>
                </div>
                <p class="hint" style="margin:-.25rem 0 .75rem">
                    Eine Zeile je erteilter Zustimmung. Den Zugriff abzuschalten trennt sie nicht —
                    sie laufen dann nur ins Leere. „Trennen" nimmt die Zustimmung endgültig zurück;
                    ein gerade ausgegebenes Zugriffstoken gilt noch bis zu 15 Minuten.
                </p>
                <table class="user-table">
                    <thead>
                        <tr>
                            <th>Programm</th>
                            <th>Erteilt von</th>
                            <th>Berechtigungen</th>
                            <th>Zuletzt benutzt</th>
                            <th></th>
                        </tr>
                    </thead>
                    <tbody>
                        {#each kiConnections as verbindung (verbindung.family_id)}
                            <tr use:kontextmenue={() => [{ titel: verbindung.client_name }, { label: 'Verbindung trennen', icon: '✕', gefahr: true, aktion: () => kiTrennen(verbindung) }]}>
                                <td>{verbindung.client_name}</td>
                                <td>{verbindung.user_email ?? '—'}</td>
                                <td class="hint">{verbindung.scopes.join(', ')}</td>
                                <td>{verbindung.last_used_at ? formatTimestamp(verbindung.last_used_at) : 'nie'}</td>
                                <td class="actions-cell">
                                    <button class="btn-small danger" onclick={() => kiTrennen(verbindung)}>Trennen</button>
                                </td>
                            </tr>
                        {/each}
                        {#if kiConnections.length === 0}
                            <tr><td colspan="5" class="hint" style="text-align:center">Keine Verbindungen.</td></tr>
                        {/if}
                    </tbody>
                </table>
            </div>
        {/if}
    {/if}

    <!-- ── Branding ── -->
    {#if activeTab === 'branding' && gesperrt('branding')}
        {@render modulGesperrt('Branding')}
    {:else if activeTab === 'branding'}
    <div class="section branding-panel" use:klappbar={{ id: 'org-branding', offen: true }}>
        <div class="section-header"><strong>Branding</strong></div>
        <p class="hint" style="margin:-.25rem 0 1rem">
            Anpassungen gelten nur für diese Organisation — die restliche Plattform bleibt unverändert.
        </p>

        {#if brandingError}
            <div class="error-bar">{brandingError} <button onclick={() => brandingError = ''}>✕</button></div>
        {/if}
        {#if brandingSuccess}
            <div class="success-bar">Gespeichert.</div>
        {/if}

        <div class="bf-section">
            <label class="bf-label">App-Name
                <input type="text" bind:value={brandingForm.app_name} placeholder="z.B. Feuerwehr München" />
            </label>
        </div>

        <div class="bf-section">
            <h3>Logos</h3>
            <div class="logo-row">
                <div class="logo-slot">
                    <span class="bf-sublabel">Hauptlogo</span>
                    {#if logoMainPreview}
                        <img src={logoMainPreview} alt="Hauptlogo" class="logo-thumb" />
                    {/if}
                    <input type="file" accept=".png,.jpg,.jpeg,.svg" onchange={onAdminLogoMainChange} />
                </div>
                <div class="logo-slot">
                    <span class="bf-sublabel">Horizontales Logo</span>
                    {#if logoHorizPreview}
                        <img src={logoHorizPreview} alt="Horizontales Logo" class="logo-thumb" />
                    {/if}
                    <input type="file" accept=".png,.jpg,.jpeg,.svg" onchange={onAdminLogoHorizChange} />
                </div>
            </div>
        </div>

        <div class="bf-section">
            <h3>Farben</h3>
            <div class="colors-grid">
                <label class="color-label">Primärfarbe
                    <div class="color-row">
                        <input type="color" bind:value={brandingForm.color_primary} class="color-swatch" />
                        <span class="color-hex">{brandingForm.color_primary}</span>
                    </div>
                </label>
                <label class="color-label">Hover
                    <div class="color-row">
                        <input type="color" bind:value={brandingForm.color_primary_hover} class="color-swatch" />
                        <span class="color-hex">{brandingForm.color_primary_hover}</span>
                    </div>
                </label>
                <label class="color-label">Akzent
                    <div class="color-row">
                        <input type="color" bind:value={brandingForm.color_accent} class="color-swatch" />
                        <span class="color-hex">{brandingForm.color_accent}</span>
                    </div>
                </label>
                <label class="color-label">Hintergrund
                    <div class="color-row">
                        <input type="color" bind:value={brandingForm.color_bg} class="color-swatch" />
                        <span class="color-hex">{brandingForm.color_bg}</span>
                    </div>
                </label>
                <label class="color-label">Oberfläche
                    <div class="color-row">
                        <input type="color" bind:value={brandingForm.color_surface} class="color-swatch" />
                        <span class="color-hex">{brandingForm.color_surface}</span>
                    </div>
                </label>
                <label class="color-label">Nav-Hintergrund
                    <div class="color-row">
                        <input type="color" bind:value={brandingForm.color_nav_bg} class="color-swatch" />
                        <span class="color-hex">{brandingForm.color_nav_bg}</span>
                    </div>
                </label>
                <label class="color-label">Nav-Text
                    <div class="color-row">
                        <input type="color" bind:value={brandingForm.color_nav_text} class="color-swatch" />
                        <span class="color-hex">{brandingForm.color_nav_text}</span>
                    </div>
                </label>
                <label class="color-label">Text
                    <div class="color-row">
                        <input type="color" bind:value={brandingForm.color_text} class="color-swatch" />
                        <span class="color-hex">{brandingForm.color_text}</span>
                    </div>
                </label>
                <label class="color-label">Gedämpfter Text
                    <div class="color-row">
                        <input type="color" bind:value={brandingForm.color_text_muted} class="color-swatch" />
                        <span class="color-hex">{brandingForm.color_text_muted}</span>
                    </div>
                </label>
            </div>
        </div>

        <div class="bf-actions">
            <button class="btn-secondary" onclick={resetBrandingDefaults}>Plattform-Branding wiederherstellen</button>
            <button class="btn-primary" onclick={saveBranding} disabled={brandingSaving}>
                {brandingSaving ? 'Wird gespeichert…' : 'Speichern'}
            </button>
        </div>
    </div>
    {/if}

</div>

<!-- ── Leitstelle Modal ── -->
{#if showLsModal}
    <LeitstelleDialog
        titel={anpassenVon ? `„${anpassenVon.name}" anpassen` : editingLs ? 'Leitstelle bearbeiten' : 'Neue Leitstelle'}
        bind:form={lsForm}
        bind:areaSel
        fehler={lsDialogFehler}
        onschliessen={lsSchliessen}
        initialGeo={editingGeo}
        initialCodes={editingLs?.district_codes ?? []}
        {takenCodes}
        {takenOwnerByCode}
        bestand={lsGeojson}
        ausgenommen={[editingLs?.id, editingLs?.basis_id].filter((x): x is string => !!x)}
        importieren={editingLs && !anpassenVon ? importiereGrenze : undefined}
        pickerKey={areaPickerKey}
    >
        {#snippet hinweis()}
            {#if anpassenVon}
                <p class="hint ls-anpassen-hinweis">
                    Ihr legt eine eigene Fassung dieser globalen Leitstelle an. Sie gilt nur für eure
                    Organisation — in der Liste, auf der Karte und beim Kanalwechsel — und lässt sich
                    jederzeit verwerfen. Eingereicht prüft der Betreiber eure Änderung für alle.
                </p>
            {:else if editingLs?.basis_id && editingLs.basis_geaendert}
                <p class="hint ls-anpassen-hinweis">
                    ⚠ Die globale Leitstelle wurde geändert, seit ihr diese Fassung angelegt habt.
                    Wer den neuen Stand will, verwirft die Anpassung (↺) und passt neu an.
                </p>
            {/if}
        {/snippet}
        {#snippet aktionen({ gueltig })}
            {#if lsKannEinreichen}
                <button type="button" onclick={() => saveLs(true)} disabled={!gueltig || lsSpeichert}
                    title={anpassenVon || editingLs?.basis_id ? 'Für euch speichern und dem Betreiber als Änderung vorschlagen' : 'Speichern und dem Betreiber zur globalen Freigabe vorschlagen'}>
                    Speichern &amp; vorschlagen
                </button>
            {/if}
            <button type="button" class="btn-primary" onclick={() => saveLs()} disabled={!gueltig || lsSpeichert}>
                {lsSpeichert ? 'Speichert …' : anpassenVon ? 'Für uns speichern' : 'Speichern'}
            </button>
        {/snippet}
    </LeitstelleDialog>
{/if}

<style>
    :global(body) { margin: 0; font-family: system-ui, sans-serif; background: var(--bg); color: var(--text-1); }
    /* Gleiche Inhaltsbreite wie im Superadmin-Portal — beide Portale teilen sich
       Kopfzeile, Reiterleiste und Kartenraster. */
    .admin-page { max-width: var(--admin-width, 1120px); margin: 0 auto; padding: 2rem 1rem; }
    .admin-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 1rem; }
    .kopf-aktionen { display: flex; align-items: center; gap: .75rem; }
    .melden-link { background: none; border: 1px solid var(--border); border-radius: 6px; padding: .3rem .6rem; cursor: pointer; color: var(--text-2); font-size: var(--text-sm); }
    .melden-link:hover { color: var(--text-1); }
    .handbuch-link { text-decoration: none; }
    .melden-link[aria-pressed='true'] { border-color: var(--color-primary); }
    h1 { margin: 0; font-size: var(--text-lg); }
    .back-link { color: var(--text-2); font-size: var(--text-sm); text-decoration: none; }
    .back-link:hover { color: var(--text-1); }

    /* Die Leiste selbst (Scrollen, Überlauf) steht in TabLeiste.svelte. */
    .land-liste { display: flex; flex-wrap: wrap; gap: .4rem; margin: 0; }
    .land-chip { display: inline-block; padding: .2rem .6rem; border-radius: 999px; border: 1px solid var(--color-primary); background: var(--surface-2); font-size: var(--text-sm); }
    .tab { flex: 0 0 auto; white-space: nowrap; padding: .5rem 1rem; background: none; border: none; cursor: pointer; font-size: var(--text-sm); color: var(--text-2); border-radius: 4px 4px 0 0; margin-bottom: -1px; }
    .tab.active { color: var(--marke-schrift); background: var(--surface-2); font-weight: 600; border-bottom: 2px solid var(--color-primary); }
    /* Modul nicht freigeschaltet: sichtbar, aber erkennbar nicht bedienbar. */
    .tab.inaktiv { color: var(--text-muted); }
    .tab.inaktiv.active { color: var(--text-muted); border-bottom-color: var(--text-muted); }

    .error-bar { background: var(--color-primary-hover); color: white; padding: .4rem .75rem; border-radius: 4px; margin-bottom: 1rem; display: flex; justify-content: space-between; }
    .error-bar button { background: none; border: none; color: white; cursor: pointer; }
    .section { background: var(--surface-1); border: 1px solid var(--border); border-radius: 8px; padding: 1rem; margin-bottom: 1rem; box-shadow: var(--shadow); }
    .section-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: .75rem; font-size: var(--text-sm); font-weight: 500; color: var(--text-1); }

    .user-table { width: 100%; border-collapse: collapse; font-size: var(--text-sm); }
    .user-table th { text-align: left; padding: .5rem; color: var(--text-muted); font-size: var(--text-xs); text-transform: uppercase; letter-spacing: .04em; border-bottom: 1px solid var(--border); }
    .user-table td { padding: .5rem; border-bottom: 1px solid var(--border); vertical-align: middle; color: var(--text-2); }
    .actions-cell { display: flex; gap: .3rem; }
    .hint { color: var(--text-muted); font-size: var(--text-sm); }
    code { background: var(--surface-2); padding: .1rem .3rem; border-radius: 3px; font-size: var(--text-xs); font-family: monospace; color: var(--text-1); }

    .fahrt-frist { display: flex; align-items: flex-end; flex-wrap: wrap; gap: .5rem; }
    .fahrt-frist label { display: flex; flex-direction: column; gap: .25rem; font-size: var(--text-sm); }
    .fahrt-frist input { width: 7rem; padding: .35rem .5rem; border: 1px solid var(--border); border-radius: 4px; background: var(--surface-2); color: var(--text-1); }
    .btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-2); cursor: pointer; }
    .btn-small:hover { background: var(--surface-1); }
    .btn-small.danger { border-color: var(--color-primary); color: var(--hinweis-rot); }
    .btn-small.active { background: #e74c3c; color: white; border-color: #e74c3c; }
    .btn-small.primary { background: #2563eb; color: #fff; border-color: #2563eb; }
    .btn-primary { padding: .5rem 1rem; background: var(--color-primary); color: white; border: none; border-radius: 6px; font-weight: 600; cursor: pointer; font-size: var(--text-sm); }
    .btn-primary:disabled { opacity: .5; cursor: not-allowed; }
    .btn-primary:hover:not(:disabled) { background: var(--color-primary-hover); }

    /* Modal */
    /* `100dvh` statt `vh`: iOS Safari rechnet `vh` gegen die Anzeigefläche mit
       eingefahrener Adressleiste — ein Dialog über die volle `vh`-Höhe endet
       hinter der Leiste. `vh` bleibt als Rückfall für Browser ohne `dvh`. */
    .ls-anpassen-hinweis { margin: 0 0 .75rem; line-height: 1.4; }

    /* Branding liegt in derselben Karte wie die übrigen Reiter — nur die
       Eingabefelder bleiben auf Lesebreite begrenzt. */
    .branding-panel h3 { margin: 0 0 .5rem; font-size: var(--text-sm); color: var(--text-2); font-weight: 600; }
    .bf-section { margin-bottom: 1.5rem; }
    .bf-label { display: flex; flex-direction: column; gap: .25rem; font-size: var(--text-sm); color: var(--text-2); }
    .bf-label input[type="text"] { padding: .5rem .75rem; border: 1px solid var(--border); border-radius: 6px; font-size: var(--text-base); width: 100%; max-width: var(--admin-field, 34rem); box-sizing: border-box; background: var(--surface-2); color: var(--text-1); }
    .bf-label input[type="text"]:focus { outline: none; border-color: var(--color-primary); }
    .bf-sublabel { font-size: var(--text-xs); color: var(--text-muted); margin-bottom: .25rem; display: block; }
    .success-bar { background: rgba(107,127,77,.15); border: 1px solid rgba(107,127,77,.4); color: var(--hinweis-gruen); padding: .4rem .75rem; border-radius: 4px; margin-bottom: 1rem; font-size: var(--text-sm); }
    .logo-row { display: flex; gap: 1.5rem; flex-wrap: wrap; }
    .logo-slot { display: flex; flex-direction: column; gap: .3rem; }
    .logo-thumb { max-height: 52px; max-width: 160px; border: 1px solid var(--border); border-radius: 4px; }
    .colors-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: .75rem 1rem; max-width: var(--admin-field, 34rem); }
    .color-label { display: flex; flex-direction: column; gap: .25rem; font-size: var(--text-xs); color: var(--text-2); }
    .color-row { display: flex; align-items: center; gap: .4rem; }
    .color-swatch { width: 32px; height: 32px; padding: 0; border: 1px solid var(--border); border-radius: 4px; cursor: pointer; }
    .color-hex { font-size: var(--text-xs); font-family: monospace; color: var(--text-muted); }
    .bf-actions { display: flex; gap: .75rem; justify-content: flex-end; padding-top: .5rem; border-top: 1px solid var(--border); margin-top: 1rem; }
    .btn-secondary { padding: .5rem 1rem; background: transparent; color: var(--text-2); border: 1px solid var(--border); border-radius: 6px; font-weight: 600; cursor: pointer; font-size: var(--text-sm); }
    .btn-secondary:hover { background: var(--surface-2); }

    /* Mitglieder tab */
    /* Der Hinweis zieht sich sonst mit -0.5rem an die Zeile darüber. */
    .einladen-hinweis { margin-top: 1rem; }
    .invite-section { background: var(--surface-2); border: 1px solid var(--border); border-radius: 6px; padding: .75rem; margin-bottom: .75rem; max-width: var(--admin-field, 34rem); }
    .invite-label { margin: 0 0 .5rem; font-size: var(--text-xs); color: var(--text-muted); }
    .invite-row { display: flex; gap: .4rem; align-items: center; flex-wrap: wrap; }
    .invite-row input, .invite-row select { flex: 1; min-width: 120px; padding: .3rem .5rem; border: 1px solid var(--border); border-radius: 4px; background: var(--surface-1); color: var(--text-1); font-size: var(--text-sm); }
    .invite-row input:focus, .invite-row select:focus { outline: none; border-color: var(--color-primary); }
    .add-member-row { display: flex; gap: .4rem; align-items: center; margin-bottom: .75rem; flex-wrap: wrap; max-width: var(--admin-field, 34rem); }
    .add-email { flex: 1; min-width: 160px; padding: .3rem .5rem; border: 1px solid var(--border); border-radius: 4px; background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); }
    .add-email:focus { outline: none; border-color: var(--color-primary); }
    .add-role { padding: .3rem .5rem; border: 1px solid var(--border); border-radius: 4px; background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); }
    .add-role:focus { outline: none; border-color: var(--color-primary); }
    .role-select-inline { padding: .2rem .4rem; border: 1px solid var(--border); border-radius: 4px; background: var(--surface-2); color: var(--text-1); font-size: var(--text-xs); }
    .role-select-inline:focus { outline: none; border-color: var(--color-primary); }

    /* Konto / MFA tab */
    .update-row { display: flex; align-items: center; gap: .75rem; }
    .update-label { font-size: var(--text-xs); color: var(--text-muted); text-transform: uppercase; letter-spacing: .04em; }
    .ki-schalter { display: flex; align-items: center; gap: .5rem; font-weight: 600; color: var(--text-1); margin-bottom: 1rem; cursor: pointer; }
    .ki-gruppe { border: 1px solid var(--border); border-radius: 6px; padding: .75rem 1rem 1rem; margin-bottom: 1rem; }
    .ki-gruppe:disabled { opacity: .5; }
    .ki-gruppe legend { font-size: var(--text-sm); font-weight: 600; color: var(--text-1); padding: 0 .35rem; }
    .ki-option { display: flex; align-items: center; gap: .5rem; padding: .2rem 0; font-size: var(--text-sm); color: var(--text-2); cursor: pointer; }
    .ki-option-fest { cursor: default; }
    .ki-option em { color: var(--text-muted); font-style: normal; font-size: var(--text-xs); }
    .ki-warnung { background: rgba(243,156,18,.12); border: 1px solid rgba(243,156,18,.35); border-radius: 4px; padding: .5rem .75rem; font-size: var(--text-sm); color: var(--text-2); margin-bottom: 1rem; }
    .badge { display: inline-block; padding: .15rem .55rem; border-radius: 10px; font-size: var(--text-xs); font-weight: 600; }
    .badge-ok { background: rgba(39,174,96,.15); color: var(--hinweis-gruen); }
    .badge-warn { background: rgba(243,156,18,.15); color: var(--hinweis-gelb); }
    .mfa-code-row { display: flex; gap: .5rem; align-items: center; }
    .mfa-input { width: 90px; padding: .35rem .5rem; border: 1px solid var(--border); border-radius: 4px; background: var(--surface-2); color: var(--text-1); font-size: var(--text-base); letter-spacing: .15em; text-align: center; font-family: monospace; }
    .mfa-input:focus { outline: none; border-color: var(--color-primary); }
    .mfa-setup-qr { display: flex; gap: 1.5rem; align-items: flex-start; margin-bottom: .5rem; flex-wrap: wrap; }
    .qr-img { border: 1px solid var(--border); border-radius: 6px; background: white; padding: 4px; }
    .mfa-secret-box { display: flex; flex-direction: column; gap: .35rem; }
    .mfa-secret { display: block; font-family: monospace; font-size: var(--text-sm); letter-spacing: .08em; background: var(--surface-2); border: 1px solid var(--border); border-radius: 4px; padding: .35rem .6rem; word-break: break-all; }

    /* ── Mobile (≤ 768px) ───────────────────────────────────────── */
    @media (max-width: 768px) {
        .admin-page {
            padding: 1rem .75rem calc(1rem + env(safe-area-inset-bottom));
            padding-left: max(.75rem, env(safe-area-inset-left));
            padding-right: max(.75rem, env(safe-area-inset-right));
        }
        .admin-header { margin-bottom: .75rem; }

        .tab { flex-shrink: 0; padding: .55rem .85rem; font-size: var(--text-sm); }

        .section {
            padding: .75rem;
            /* Wide tables scroll within the section instead of pushing the
               whole page sideways. Keeping the <table> as native table
               preserves column alignment; the section becomes the scroller. */
            overflow-x: auto;
            -webkit-overflow-scrolling: touch;
        }
        .section :global(table) { white-space: nowrap; }

        .colors-grid { grid-template-columns: 1fr; }
        .logo-row { gap: 1rem; }
        .bf-actions {
            flex-direction: column-reverse;
            align-items: stretch;
            gap: .5rem;
        }
        .bf-actions > * { width: 100%; }

        /* Konto / MFA */
        .update-row { flex-wrap: wrap; gap: .35rem .75rem; }
        .mfa-code-row { flex-wrap: wrap; }
        .mfa-setup-qr { gap: 1rem; }
    }
</style>
