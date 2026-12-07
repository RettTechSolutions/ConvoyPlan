<script lang="ts">
    import { onDestroy, onMount } from 'svelte';
    import { saisonStore } from '$lib/saison/store';
    import { LIZENZ_GEAENDERT } from '$lib/components/LizenzAblaufHinweis.svelte';
    import type { AreaSelection } from '$lib/components/LeitstelleAreaPicker.svelte';
    import LeitstelleDialog, { bereinigt, type LeitstelleForm } from '$lib/components/LeitstelleDialog.svelte';
    import LeitstellenOverviewMap from '$lib/components/LeitstellenOverviewMap.svelte';
    import LeitstellenTable from '$lib/components/LeitstellenTable.svelte';
    import { aenderungText } from '$lib/leitstellen/aenderungen';
    import LeitstellenAbgleich from '$lib/components/LeitstellenAbgleich.svelte';
    import DatenbezugUebersicht from '$lib/components/DatenbezugUebersicht.svelte';
    import DatenstandVeroeffentlichen from '$lib/components/DatenstandVeroeffentlichen.svelte';
    import RastplaetzeVerwaltung from '$lib/components/RastplaetzeVerwaltung.svelte';
    import PasskeyVerwaltung from '$lib/components/PasskeyVerwaltung.svelte';
    import { auth } from '$lib/stores/auth';
    import { versionStore } from '$lib/stores/version.svelte';
    import { kontextmenue, kopieren, TRENNER, type Eintraege } from '$lib/kontextmenue/menue';
    import EmailTemplateEditor from '$lib/components/EmailTemplateEditor.svelte';
    import TabLeiste from '$lib/components/TabLeiste.svelte';
    import { klappbar } from '$lib/klappbar/klappbar';
    import { getStreamTicket } from '$lib/api/client';
    import { adminApi, mfaApi, leistellenApi, datenbezugApi, funktionenApi, type Funktionen, datenstandApi, type DatenstandUebersicht, type DatenbezugUebersicht as DatenbezugDaten, licenseApi, mcpAdminApi, orgPlanAdminApi, type AdminOrgPlanRow, orgModuleAdminApi, kartengebietAdminApi, type AdminKartengebietZeile, type KartengebietAuswahl, type OrgModul, type OrgModule, type OrgModulKatalog, type OrgPlanCatalogEntry, regionApi, type AdminUser, type AdminUserCreate, type AdminOrg, type Leitstelle, type LeistelleDetail, type LeitstellenAbgleichStatus, type LicenseStatus, type SmtpConfig, type SmtpConfigResponse, type ImapConfig, type ImapConfigResponse, type EmailSperre, type AltbestandEintrag, type ApiKey, type ApiKeyCreated, type DemoSettings, type DemoStats, type DemoSessionInfo, type DemoLeadInfo, type DemoIpLock, type DemoIpAllowlistEntry, type RegionStatus, type RegionPhase, type McpStatus, type McpClient, type McpConnection, type McpOrgPolicy, feedbackAdminApi, type FeedbackReport, type FeedbackStats, type FeedbackStatus, type FeedbackSeverity, type FeedbackKind } from '$lib/api';
    import { brandingStore, applyBranding, normalizeBranding, BRANDING_DEFAULTS } from '$lib/stores/branding';
    import { brandingApi, type BrandingUpdate } from '$lib/api';
    import { proxyTlsApi, sicherungApi, type ProxyTlsStand, type SicherungStand } from '$lib/api';
    import SicherungKarte from '$lib/admin/SicherungKarte.svelte';
    import { sicherungHinweis } from '$lib/admin/sicherung';
    import SuperadminLogin from '$lib/components/SuperadminLogin.svelte';
    import SystemOverview from '$lib/components/SystemOverview.svelte';
    import RegionCard from '$lib/components/RegionCard.svelte';
    import { folgtDemEnde, zeilenSammler } from '$lib/terminal';
    import QRCode from 'qrcode';
    import { benutzerListe, orgsSortiert, umschalten, STANDARD_SORTIERUNG, type BenutzerSortierung, type BenutzerSpalte } from '$lib/admin/benutzerliste';
    import { reiterMerken } from '$lib/reiter-merken.svelte';
    import EmailHinweis from '$lib/email-pruefung/EmailHinweis.svelte';
    import { emailBefund, istFeldpruefung, UNVOLLSTAENDIG, type EmailBefund } from '$lib/email-pruefung/befund';
    import LizenzMeldung from '$lib/lizenz/LizenzMeldung.svelte';
    import ProxyTls from '$lib/proxy/ProxyTls.svelte';
    import LizenzAktivierung from '$lib/lizenz/LizenzAktivierung.svelte';

    // ── Auth gate ──────────────────────────────────────────────────────────────
    // /admin is self-gated: when not logged in as a superadmin we render the
    // login form inline and only load the portal once authenticated.
    let authed = $state(false);

    // ── Tab ──────────────────────────────────────────────────────────────────
    let activeTab = $state<'benutzer' | 'organisationen' | 'plaene' | 'api-keys' | 'mcp' | 'meldungen' | 'leitstellen' | 'rastplaetze' | 'branding' | 'demo' | 'uebersicht' | 'system'>('benutzer');
    reiterMerken(['benutzer', 'organisationen', 'plaene', 'api-keys', 'mcp', 'meldungen', 'leitstellen', 'rastplaetze', 'branding', 'demo', 'uebersicht', 'system'], () => activeTab, (r) => (activeTab = r));

    /** Was ein Reiter beim Öffnen nachlädt — beim Klick und nach einem Neuladen. */
    function reiterLaden(tab: typeof activeTab) {
        switch (tab) {
            case 'organisationen': loadOrgs(); break;
            case 'plaene': loadPlans(); break;
            case 'api-keys': loadApiKeyOrgs(); break;
            case 'mcp': loadMcp(); break;
            case 'meldungen': loadFeedback(); break;
            case 'demo': loadDemoSettings(); break;
            case 'system': loadSicherung(); loadProxyTls(); loadUpdateStatus(); loadUpdateChannel(); loadUpdateMode(); loadLicenseStatus(); loadGithubTokenStatus(); loadMcp(); break;
        }
    }

    function waehleReiter(tab: typeof activeTab) {
        activeTab = tab;
        reiterLaden(tab);
    }

    // ── Meldungen (Fehler und Wünsche aus der Anwendung) ─────────────────────
    // Zwei Abfragen statt einer: die Kennzahlen zählen über den *ganzen*
    // Bestand, die Liste zeigt den gefilterten Ausschnitt. Beides aus einer
    // Antwort zu rechnen hieße, die Kacheln beim Filtern mitwandern zu lassen
    // — und dann sagt „3 offen" nur noch etwas über den Filter aus.
    let feedbackItems = $state<FeedbackReport[]>([]);
    let feedbackStats = $state<FeedbackStats | null>(null);
    let feedbackLoading = $state(false);
    let feedbackError = $state('');
    let feedbackDetail = $state<FeedbackReport | null>(null);
    let feedbackNote = $state('');
    let feedbackAntwort = $state('');
    let feedbackBusy = $state(false);
    // Standard: nur, was noch auf dem Tisch liegt. Wer das Archiv sehen will,
    // klickt es an — umgekehrt hätte man beim Öffnen des Reiters erst einmal
    // erledigte Meldungen vor sich.
    let feedbackNurOffen = $state(true);
    let feedbackKind = $state<FeedbackKind | ''>('');
    let feedbackStatusFilter = $state<FeedbackStatus | ''>('');

    const FEEDBACK_STATUS_LABEL: Record<string, string> = {
        neu: 'Neu',
        gesichtet: 'Gesichtet',
        geplant: 'Geplant',
        in_arbeit: 'In Arbeit',
        erledigt: 'Erledigt',
        abgelehnt: 'Abgelehnt',
        duplikat: 'Duplikat',
    };
    const FEEDBACK_STUFE_LABEL: Record<string, string> = {
        niedrig: 'Niedrig',
        normal: 'Normal',
        hoch: 'Hoch',
        kritisch: 'Kritisch',
    };
    const FEEDBACK_STATUS: FeedbackStatus[] = ['neu', 'gesichtet', 'geplant', 'in_arbeit', 'erledigt', 'abgelehnt', 'duplikat'];
    const FEEDBACK_STUFEN: FeedbackSeverity[] = ['niedrig', 'normal', 'hoch', 'kritisch'];

    /** Nur die Kennzahlen — für den Zähler am Reiter, bevor jemand ihn anklickt.
     *  Eine offene Meldung, die man erst sieht, wenn man nachsieht, ist der
     *  Grund, warum Rückmeldekanäle einschlafen. */
    async function loadFeedbackStats() {
        try {
            feedbackStats = await feedbackAdminApi.stats();
        } catch {
            // Der Zähler ist Beiwerk; ein Fehler hier darf das Portal nicht aufhalten.
        }
    }

    async function loadFeedback() {
        feedbackLoading = true;
        feedbackError = '';
        try {
            const [liste, zahlen] = await Promise.all([
                feedbackAdminApi.list({
                    kind: feedbackKind || undefined,
                    status: feedbackStatusFilter || undefined,
                    offen: feedbackNurOffen && !feedbackStatusFilter,
                }),
                feedbackAdminApi.stats(),
            ]);
            feedbackItems = liste;
            feedbackStats = zahlen;
            // Die geöffnete Meldung auf den frischen Stand ziehen — oder
            // schließen, wenn sie aus dem Filter gefallen ist.
            if (feedbackDetail) {
                feedbackDetail = liste.find(m => m.id === feedbackDetail!.id) ?? null;
            }
        } catch (e) {
            feedbackError = (e as Error).message;
        } finally {
            feedbackLoading = false;
        }
    }

    /** Antwort an den Melder getippt, aber nicht gespeichert — das Backend trimmt, also hier auch. */
    const antwortUngespeichert = $derived(
        !!feedbackDetail &&
            feedbackDetail.benachrichtigung !== 'aus' &&
            feedbackAntwort.trim() !== (feedbackDetail.antwort ?? '')
    );

    /** Vor dem Wechsel oder Schließen: eine ungespeicherte Antwort nicht stillschweigend verwerfen. */
    function antwortVerwerfen(): boolean {
        return !antwortUngespeichert || confirm('Die Antwort an den Melder ist noch nicht gespeichert. Verwerfen?');
    }

    $effect(() => {
        if (!antwortUngespeichert) return;
        const warnen = (e: BeforeUnloadEvent) => e.preventDefault();
        window.addEventListener('beforeunload', warnen);
        return () => window.removeEventListener('beforeunload', warnen);
    });

    function openFeedback(item: FeedbackReport) {
        if (!antwortVerwerfen()) return;
        feedbackDetail = item;
        feedbackNote = item.admin_note ?? '';
        feedbackAntwort = item.antwort ?? '';
    }

    function feedbackUhrzeit(iso: string): string {
        return new Date(iso).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
    }

    /** Was mit der Mail an den Melder ist — für die Zeile unter dem Antwortfeld. */
    function benachrichtigungText(m: FeedbackReport): string {
        switch (m.benachrichtigung) {
            case 'vorgemerkt':
                return m.benachrichtigung_faellig_at
                    ? `Mail geht um ${feedbackUhrzeit(m.benachrichtigung_faellig_at)} hinaus (aktueller Stand).`
                    : 'Mail ist vorgemerkt.';
            case 'gesendet':
                return m.benachrichtigt_at ? `Zuletzt benachrichtigt am ${feedbackDatum(m.benachrichtigt_at)}.` : 'Benachrichtigt.';
            case 'abbestellt': return 'Der Melder möchte keine E-Mail.';
            case 'keine_adresse': return 'Keine Adresse des Melders bekannt.';
            case 'unzustellbar':
            case 'gesperrt': return 'Die Adresse des Melders ist nicht zustellbar.';
            // Nach FRIST (7 Tage) SMTP-Fehlern aufgegeben — die Adresse kann stimmen.
            case 'aufgegeben': return 'Nicht benachrichtigt: der Mailserver war eine Woche lang nicht erreichbar. Die nächste Änderung versucht es erneut.';
            default: return 'Gemailt wird bei geplant, in Arbeit, erledigt, abgelehnt, Duplikat oder einer Antwort.';
        }
    }

    async function patchFeedback(data: { status?: FeedbackStatus; priority?: FeedbackSeverity; admin_note?: string; antwort?: string }) {
        if (!feedbackDetail) return;
        feedbackBusy = true;
        feedbackError = '';
        try {
            const aktualisiert = await feedbackAdminApi.update(feedbackDetail.id, data);
            feedbackDetail = aktualisiert;
            feedbackItems = feedbackItems.map(m => (m.id === aktualisiert.id ? aktualisiert : m));
            // Die Kennzahlen hängen am Status — nach einem Wechsel stimmen sie
            // sonst bis zum nächsten Reiterwechsel nicht mehr.
            feedbackStats = await feedbackAdminApi.stats();
        } catch (e) {
            feedbackError = (e as Error).message;
        } finally {
            feedbackBusy = false;
        }
    }

    async function deleteFeedback(item: FeedbackReport) {
        if (!confirm(`Meldung „${item.title}" endgültig löschen? Das Bildschirmfoto wird mitgelöscht.`)) return;
        feedbackBusy = true;
        try {
            await feedbackAdminApi.remove(item.id);
            feedbackItems = feedbackItems.filter(m => m.id !== item.id);
            if (feedbackDetail?.id === item.id) feedbackDetail = null;
            feedbackStats = await feedbackAdminApi.stats();
        } catch (e) {
            feedbackError = (e as Error).message;
        } finally {
            feedbackBusy = false;
        }
    }

    function feedbackDatum(iso: string): string {
        return new Date(iso).toLocaleString('de-DE', {
            day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit',
        });
    }


    // ── Users ────────────────────────────────────────────────────────────────
    let users = $state<AdminUser[]>([]);
    // Sortierung, Suche und Org-Filter in $lib/admin/benutzerliste.ts;
    // Demo-Sitzungen bleiben dort als abgesetzte Gruppe am Ende.
    let userSort = $state<BenutzerSortierung>(STANDARD_SORTIERUNG);
    let userSuche = $state('');
    let userOrgFilter = $state('');
    const sortedUsers = $derived(benutzerListe(users, userSort, userSuche, userOrgFilter));
    const demoUserCount = $derived(users.filter(u => u.is_demo).length);
    const shownDemoCount = $derived(sortedUsers.filter(u => u.is_demo).length);
    const userFilterAktiv = $derived(!!userSuche.trim() || !!userOrgFilter);
    /** Organisationen, in denen reguläre Benutzer Mitglied sind — für den Filter. */
    const userFilterOrgs = $derived(orgsSortiert(
        [...new Map(users.filter(u => !u.is_demo).flatMap(u => u.orgs).map(o => [o.id, o])).values()],
    ));
    const USER_SPALTEN: { key: BenutzerSpalte; label: string }[] = [
        { key: 'name', label: 'Name' },
        { key: 'email', label: 'E-Mail' },
        { key: 'orgs', label: 'Organisationen' },
        { key: 'aktiv', label: 'Aktiv' },
        { key: 'superadmin', label: 'Superadmin' },
        { key: 'mfa', label: 'MFA' },
    ];
    let loading = $state(true);
    let error = $state('');
    let showCreateForm = $state(false);
    let newUser = $state({ email: '', first_name: '', last_name: '', is_superadmin: false, org_id: '', org_role: 'beobachter' });
    let createOrgs = $state<AdminOrg[]>([]);
    let createAndEmailWorking = $state(false);
    // Abgewiesene Adresse beim Anlegen (services/email_plausibel.py): Hinweis am
    // Feld statt in der Fehlerleiste, beim Tippfehler mit Vorschlag. Gemerkt
    // wird, welcher Knopf es war — „Trotzdem anlegen" wiederholt genau den.
    let emailHinweis = $state<EmailBefund | null>(null);
    let letzteAnlage: 'anlegen' | 'einladen' = 'anlegen';

    /** Load orgs for the create-user org dropdown (once). */
    async function loadCreateOrgs() {
        if (createOrgs.length) return;
        try {
            createOrgs = await adminApi.listOrgs();
        } catch { /* ignore — dropdown just stays empty */ }
    }

    function toggleCreateForm() {
        showCreateForm = !showCreateForm;
        if (showCreateForm) loadCreateOrgs();
    }

    onMount(async () => {
        // Die Sitzung steckt im HttpOnly-Cookie und lässt sich nur beim Server
        // erfragen. Früher stand der Token synchron im localStorage und war
        // hier schon da; jetzt muss gewartet werden — sonst zeigte diese Seite
        // jedem Angemeldeten erst einmal die Anmeldemaske.
        await auth.init();
        if ($auth.is_superadmin) {
            authed = true;
            await initPortal();
        }
    });

    // ── Betreiberfunktionen nach Betriebsart ──
    // backend/app/services/saas_funktionen.py: Pakete nur auf dem Hosting-Server,
    // Module und Kartengebiet je Organisation dort oder ab der zweiten
    // Organisation. Solange die Antwort fehlt (älteres Backend, Fehler), bleibt
    // alles sichtbar — lieber eine überzählige Spalte als eine fehlende Funktion.
    let funktionen = $state<Funktionen | null>(null);
    const zeigePlaene = $derived(funktionen?.plaene ?? true);
    const zeigeModule = $derived(funktionen?.module ?? true);
    const zeigeKartengebiet = $derived(funktionen?.kartengebiet ?? true);
    // Den Melder benachrichtigt nur der Hosting-Server (melder_benachrichtigung.py).
    const zeigeMelderVorlage = $derived((funktionen?.betriebsart ?? 'hosting') === 'hosting');
    async function loadFunktionen() {
        try { funktionen = await funktionenApi.portal(); } catch { funktionen = null; }
    }
    // Die Hosting-Erlaubnis hängt an der Lizenz: nach jeder Änderung neu fragen.
    $effect(() => {
        const neu = () => loadFunktionen();
        window.addEventListener(LIZENZ_GEAENDERT, neu);
        return () => window.removeEventListener(LIZENZ_GEAENDERT, neu);
    });
    $effect(() => {
        // Ein gemerkter Reiter, den es hier nicht gibt, fällt auf die Organisationen zurück.
        if (activeTab === 'plaene' && !zeigePlaene) waehleReiter('organisationen');
    });

    /** Load all portal data — called on mount (if already authed) and after login. */
    async function initPortal() {
        await loadFunktionen();
        reiterLaden(activeTab);
        await loadUsers();
        await loadLeitstellen();
        await loadBranding();
        await Promise.all([loadGithubTokenStatus(), loadTrafficKeys(), loadUpdateStatus(), loadUpdateChannel(), loadUpdateMode(), loadMfaStatus(), loadSmtpSettings(), loadImap(), loadDemoSettings(), loadFeedbackStats(), loadProxyTls(), loadSicherung()]);
        await loadRegionStatus();
        startRegionStatusPolling();
    }

    onDestroy(stopRegionStatusPolling);

    async function handleAuthenticated() {
        authed = true;
        await initPortal();
    }

    async function logout() {
        // Serverseitig: das HttpOnly-Cookie kann sich das Portal nicht selbst
        // wegnehmen.
        await auth.logout();
        authed = false;
    }

    // ── Edit User Modal ───────────────────────────────────────────────────────
    let showEditUserModal = $state(false);
    let editingUser = $state<AdminUser | null>(null);
    let editUserForm = $state({ email: '', first_name: '', last_name: '', password: '' });
    let editUserError = $state('');
    let editUserSaving = $state(false);
    let allOrgsForModal = $state<AdminOrg[]>([]);
    let addOrgForm = $state({ org_id: '', role: 'beobachter' });
    let addOrgWorking = $state(false);

    async function openEditUser(user: AdminUser) {
        editingUser = user;
        editUserForm = { email: user.email, first_name: user.first_name ?? '', last_name: user.last_name ?? '', password: '' };
        editUserError = '';
        addOrgForm = { org_id: '', role: 'beobachter' };
        showEditUserModal = true;
        // Load all orgs for the assignment dropdown
        try {
            allOrgsForModal = await adminApi.listOrgs();
        } catch { /* ignore */ }
    }

    async function saveEditUser() {
        if (!editingUser) return;
        editUserError = '';
        editUserSaving = true;
        try {
            const patch: { email?: string; password?: string; first_name?: string; last_name?: string } = {};
            if (editUserForm.email !== editingUser.email) patch.email = editUserForm.email;
            if (editUserForm.first_name.trim() !== (editingUser.first_name ?? '')) patch.first_name = editUserForm.first_name.trim();
            if (editUserForm.last_name.trim() !== (editingUser.last_name ?? '')) patch.last_name = editUserForm.last_name.trim();
            if (editUserForm.password) patch.password = editUserForm.password;
            if (Object.keys(patch).length > 0) {
                await adminApi.updateUser(editingUser.id, patch);
            }
            showEditUserModal = false;
            await loadUsers();
        } catch (e: unknown) {
            editUserError = e instanceof Error ? e.message : 'Fehler beim Speichern';
        } finally {
            editUserSaving = false;
        }
    }

    async function addUserToOrg() {
        if (!editingUser || !addOrgForm.org_id) return;
        addOrgWorking = true;
        editUserError = '';
        try {
            await adminApi.addUserToOrg(editingUser.id, addOrgForm.org_id, addOrgForm.role);
            // Refresh user list so modal reflects new membership
            await loadUsers();
            // Update editingUser reference from the refreshed list
            const updated = users.find(u => u.id === editingUser!.id);
            if (updated) editingUser = updated;
            addOrgForm = { org_id: '', role: 'beobachter' };
        } catch (e: unknown) {
            editUserError = e instanceof Error ? e.message : 'Fehler beim Zuordnen';
        } finally {
            addOrgWorking = false;
        }
    }

    async function removeUserFromOrg(orgId: string) {
        if (!editingUser) return;
        editUserError = '';
        try {
            await adminApi.removeUserFromOrg(editingUser.id, orgId);
            await loadUsers();
            const updated = users.find(u => u.id === editingUser!.id);
            if (updated) editingUser = updated;
        } catch (e: unknown) {
            editUserError = e instanceof Error ? e.message : 'Fehler beim Entfernen';
        }
    }

    // ── DSGVO Betroffenenrechte (Art. 15 / 17) ─────────────────────────────────
    let dsgvoWorking = $state(false);

    async function exportUserData(user: AdminUser) {
        dsgvoWorking = true;
        editUserError = '';
        try {
            const bundle = await adminApi.exportUserData(user.id);
            const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: 'application/json' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `convoyplan-export-${user.email}.json`;
            a.click();
            URL.revokeObjectURL(url);
        } catch (e: unknown) {
            editUserError = e instanceof Error ? e.message : 'Export fehlgeschlagen';
        } finally {
            dsgvoWorking = false;
        }
    }

    async function eraseUserData(user: AdminUser) {
        if (!confirm(`Wirklich ALLE Daten von ${user.email} unwiderruflich löschen?\n\nDer Audit-Trail wird aus Sicherheitsgründen pseudonymisiert beibehalten.`)) return;
        dsgvoWorking = true;
        editUserError = '';
        try {
            await adminApi.eraseUserData(user.id);
            showEditUserModal = false;
            await loadUsers();
        } catch (e: unknown) {
            editUserError = e instanceof Error ? e.message : 'Löschung fehlgeschlagen';
        } finally {
            dsgvoWorking = false;
        }
    }

    async function loadUsers() {
        try {
            loading = true;
            users = await adminApi.listUsers();
        } catch { error = 'Benutzer konnten nicht geladen werden'; }
        finally { loading = false; }
    }

    function resetCreateForm() {
        newUser = { email: '', first_name: '', last_name: '', is_superadmin: false, org_id: '', org_role: 'beobachter' };
        emailHinweis = null;
        showCreateForm = false;
    }

    /** Build the createUser payload, omitting the optional org fields when none picked. */
    function createUserPayload(bestaetigt = false): AdminUserCreate {
        const payload: AdminUserCreate = {
            email: newUser.email,
            first_name: newUser.first_name,
            last_name: newUser.last_name,
            is_superadmin: newUser.is_superadmin,
        };
        if (bestaetigt) payload.email_bestaetigt = true;
        if (newUser.org_id) {
            payload.org_id = newUser.org_id;
            payload.org_role = newUser.org_role;
        }
        return payload;
    }

    /** True, wenn der Fehler die Adresse betraf und am Feld steht. */
    function adresseAbgewiesen(e: unknown): boolean {
        const befund = emailBefund(e);
        if (befund) { emailHinweis = befund; return true; }
        if (istFeldpruefung(e)) { emailHinweis = { message: UNVOLLSTAENDIG, vorschlag: null }; return true; }
        return false;
    }

    async function createUser(bestaetigt = false) {
        letzteAnlage = 'anlegen';
        emailHinweis = null;
        try {
            await adminApi.createUser(createUserPayload(bestaetigt));
            resetCreateForm();
            await loadUsers();
        } catch (e: unknown) {
            if (adresseAbgewiesen(e)) return;
            error = e instanceof Error ? e.message : 'Fehler beim Erstellen';
        }
    }

    async function createAndEmailUser(bestaetigt = false) {
        letzteAnlage = 'einladen';
        emailHinweis = null;
        createAndEmailWorking = true;
        try {
            const created = await adminApi.createUser(createUserPayload(bestaetigt));
            await adminApi.sendUserPassword(created.id);
            resetCreateForm();
            await loadUsers();
        } catch (e: unknown) {
            if (adresseAbgewiesen(e)) return;
            error = e instanceof Error ? e.message : 'Fehler beim Erstellen oder E-Mail-Versand';
        } finally {
            createAndEmailWorking = false;
        }
    }

    function anlageWiederholen(bestaetigt: boolean) {
        void (letzteAnlage === 'einladen' ? createAndEmailUser(bestaetigt) : createUser(bestaetigt));
    }

    // ── Kontextmenüs: dieselben Aktionen wie die Knöpfe in der Zeile ──
    function benutzerEintraege(user: AdminUser): Eintraege {
        const name = [user.first_name, user.last_name].filter(Boolean).join(' ');
        return [
            { titel: name || user.email },
            { label: 'Bearbeiten…', icon: '✎', aktion: () => openEditUser(user) },
            { label: 'Aktiv', art: 'schalter', an: user.is_active, aktion: () => toggleActive(user) },
            { label: 'Superadmin', art: 'schalter', an: user.is_superadmin, aktion: () => toggleSuperadmin(user) },
            TRENNER,
            { label: 'Neues Passwort anzeigen', icon: '🔑', aus: resettingPasswordFor === user.id, aktion: () => resetUserPassword(user.id) },
            {
                label: 'Neues Passwort per E-Mail', icon: '✉',
                aus: !smtpConfig?.configured ? 'SMTP zuerst unter Einstellungen konfigurieren' : sendingPasswordFor === user.id,
                aktion: () => sendUserPassword(user.id),
            },
            user.mfa_enabled && { label: 'MFA zurücksetzen', icon: '🔓', aus: resettingMfaFor === user.id, aktion: () => resetUserMfa(user) },
            TRENNER,
            kopieren('E-Mail kopieren', user.email),
            TRENNER,
            { label: 'Löschen', icon: '🗑', gefahr: true, aktion: () => deleteUser(user) },
        ];
    }

    function orgEintraege(org: AdminOrg): Eintraege {
        return [
            { titel: org.name },
            { label: 'Inhaber ändern…', icon: '✎', aktion: () => openEditOrgModal(org) },
            { label: 'Alle Daten exportieren', icon: '⬇', aktion: () => exportOrg(org) },
            { label: 'Org-Portal öffnen', icon: '↗', aktion: () => window.open(`/o/${org.slug}/admin`, '_blank') },
            TRENNER,
            kopieren('Code kopieren', org.slug),
            kopieren('Anmeldelink kopieren', `${window.location.origin}/o/${org.slug}/login`, '🔗'),
            kopieren('Inhaber-E-Mail kopieren', org.owner_email),
            TRENNER,
            { label: 'Löschen', icon: '🗑', gefahr: true, aktion: () => deleteOrg(org) },
        ];
    }

    function leitstelleEintraege(ls: Leitstelle): Eintraege {
        return [
            { titel: ls.name },
            ls.status === 'pending' && { label: 'Freigeben', icon: '✓', aktion: () => approveLs(ls) },
            ls.status === 'pending' && { label: 'Ablehnen', icon: '✕', aktion: () => rejectLs(ls) },
            $auth.is_superadmin && { label: 'Bearbeiten…', icon: '✎', aktion: () => openEditLs(ls) },
            $auth.is_superadmin && kannEinreichen(ls) && { label: 'Beim Hersteller einreichen…', icon: '📤', aktion: () => zentralEinreichen(ls) },
            kopieren('Anrufgruppe kopieren', ls.anrufgruppe),
            TRENNER,
            $auth.is_superadmin && { label: 'Löschen', icon: '✕', gefahr: true, aktion: () => deleteLs(ls) },
        ];
    }

    async function toggleActive(user: AdminUser) {
        try {
            await adminApi.updateUser(user.id, { is_active: !user.is_active });
            await loadUsers();
        } catch { error = 'Konnte Status nicht ändern'; }
    }

    async function toggleSuperadmin(user: AdminUser) {
        try {
            await adminApi.updateUser(user.id, { is_superadmin: !user.is_superadmin });
            await loadUsers();
        } catch { error = 'Konnte Rolle nicht ändern'; }
    }

    async function deleteUser(user: AdminUser) {
        if (!confirm(`${user.email} wirklich löschen?`)) return;
        try {
            await adminApi.deleteUser(user.id);
            await loadUsers();
        } catch { error = 'Benutzer konnte nicht gelöscht werden'; }
    }

    let resettingMfaFor = $state<string | null>(null);

    async function resetUserMfa(user: AdminUser) {
        if (!confirm(`MFA für ${user.email} zurücksetzen?\n\nDer Benutzer kann sich danach wieder ohne MFA anmelden.`)) return;
        resettingMfaFor = user.id;
        try {
            await adminApi.resetUserMfa(user.id);
            await loadUsers();
        } catch (e: unknown) {
            error = e instanceof Error ? e.message : 'MFA konnte nicht zurückgesetzt werden';
        } finally {
            resettingMfaFor = null;
        }
    }

    // ── Organisationen ───────────────────────────────────────────────────────
    let orgs = $state<AdminOrg[]>([]);
    const sortedOrgs = $derived([...orgs.filter(o => !o.is_demo), ...orgs.filter(o => o.is_demo)]);
    const demoOrgCount = $derived(orgs.filter(o => o.is_demo).length);
    let orgsLoading = $state(false);
    let orgsError = $state('');

    async function loadOrgs() {
        orgsLoading = true;
        orgsError = '';
        try {
            [orgs, users] = await Promise.all([adminApi.listOrgs(), users.length ? Promise.resolve(users) : adminApi.listUsers()]);
        } catch { orgsError = 'Organisationen konnten nicht geladen werden'; }
        finally { orgsLoading = false; }
        // Die Zahl der Organisationen entscheidet mit — nach dem Anlegen der zweiten neu fragen.
        await loadFunktionen();
        await Promise.all([zeigeModule ? loadModule() : null, zeigeKartengebiet ? loadKartengebiete() : null]);
    }

    // ── Kartengebiet je Organisation ──
    // Regeln: backend/app/services/kartengebiet.py. Außerhalb der freigegebenen
    // Länder lehnt das Backend Wegpunkte ab, und die Route verlässt das Gebiet
    // nicht. Die Auswahl (Länder der geladenen Region) holt das Backend aus dem
    // Geofabrik-Index — erst beim Öffnen des Dialogs, nicht mit der Liste.
    let kartengebiete = $state<Record<string, AdminKartengebietZeile>>({});
    let gebietOrg = $state<AdminOrg | null>(null);
    let gebietAuswahl = $state<KartengebietAuswahl | null>(null);
    let gebietModus = $state<'standard' | 'alle' | 'laender'>('standard');
    let gebietLaender = $state<string[]>([]);
    let gebietLaedt = $state(false);
    let gebietSpeichert = $state(false);
    let gebietFehler = $state('');

    async function loadKartengebiete() {
        try {
            const zeilen = await kartengebietAdminApi.list();
            kartengebiete = Object.fromEntries(zeilen.map((z) => [z.organization_id, z]));
        } catch (e: unknown) {
            orgsError = e instanceof Error ? e.message : 'Kartengebiete konnten nicht geladen werden.';
        }
    }

    function gebietText(z: AdminKartengebietZeile | undefined): string {
        if (!z) return '–';
        if (z.laender === null) return 'ganze Region';
        const namen = z.laender.map((l) => l.name);
        return namen.length > 3 ? `${namen.slice(0, 3).join(', ')} +${namen.length - 3}` : namen.join(', ');
    }

    async function gebietOeffnen(org: AdminOrg) {
        gebietOrg = org;
        gebietFehler = '';
        const z = kartengebiete[org.id];
        gebietModus = !z?.entschieden ? 'standard' : z.laender === null ? 'alle' : 'laender';
        gebietLaender = z?.laender?.map((l) => l.pfad) ?? [];
        if (gebietAuswahl) return;
        gebietLaedt = true;
        try {
            gebietAuswahl = await kartengebietAdminApi.auswahl();
        } catch (e: unknown) {
            gebietFehler = e instanceof Error ? e.message : 'Länder der Region konnten nicht geladen werden.';
        } finally {
            gebietLaedt = false;
        }
    }

    async function gebietSpeichern() {
        if (!gebietOrg) return;
        gebietSpeichert = true;
        gebietFehler = '';
        try {
            const werte =
                gebietModus === 'standard' ? { standard: true }
                : gebietModus === 'alle' ? { laender: null }
                : { laender: gebietLaender };
            const zeile = await kartengebietAdminApi.set(gebietOrg.id, werte);
            kartengebiete = { ...kartengebiete, [zeile.organization_id]: zeile };
            gebietOrg = null;
        } catch (e: unknown) {
            gebietFehler = e instanceof Error ? e.message : 'Kartengebiet konnte nicht gespeichert werden.';
        } finally {
            gebietSpeichert = false;
        }
    }

    // ── Module je Organisation ──
    // Regeln und Begründung: backend/app/services/org_module.py. Ein Klick auf
    // ein Modul schaltet es für diese Organisation frei oder sperrt es; der
    // Org-Admin sieht den Reiter danach ausgegraut bzw. bedienbar.
    let modulKatalog = $state<OrgModulKatalog | null>(null);
    let orgModule = $state<Record<string, OrgModule>>({});
    let modulSpeichert = $state<string | null>(null);

    async function loadModule() {
        try {
            const [katalog, zeilen] = await Promise.all([orgModuleAdminApi.catalog(), orgModuleAdminApi.list()]);
            modulKatalog = katalog;
            orgModule = Object.fromEntries(zeilen.map((z) => [z.organization_id, z.module]));
        } catch (e: unknown) {
            orgsError = e instanceof Error ? e.message : 'Module konnten nicht geladen werden.';
        }
    }

    async function modulUmschalten(org: AdminOrg, modul: OrgModul) {
        const jetzt = orgModule[org.id]?.[modul] ?? false;
        modulSpeichert = `${org.id}:${modul}`;
        try {
            const zeile = await orgModuleAdminApi.set(org.id, { [modul]: !jetzt });
            orgModule = { ...orgModule, [org.id]: zeile.module };
        } catch (e: unknown) {
            orgsError = e instanceof Error ? e.message : 'Modul konnte nicht geändert werden.';
        } finally {
            modulSpeichert = null;
        }
    }

    async function exportOrg(org: AdminOrg) {
        try {
            await adminApi.exportOrg(org.id, org.slug);
        } catch (e: unknown) {
            orgsError = e instanceof Error ? e.message : 'Export fehlgeschlagen';
        }
    }

    async function deleteOrg(org: AdminOrg) {
        if (!confirm(`Organisation "${org.name}" (${org.slug}) wirklich löschen?\n\nAlle Mitglieder-Zuordnungen und Daten dieser Organisation werden entfernt — auch ihre Konvois. Wer die Daten zurückbekommen soll: vorher mit ⬇ exportieren.`)) return;
        try {
            await adminApi.deleteOrg(org.id);
            await loadOrgs();
        } catch { orgsError = 'Organisation konnte nicht gelöscht werden'; }
    }

    // Edit org owner
    let showEditOrgModal = $state(false);
    let editingOrg = $state<AdminOrg | null>(null);
    let editOrgOwnerId = $state('');
    let editOrgError = $state('');
    let editOrgSaving = $state(false);

    function openEditOrgModal(org: AdminOrg) {
        editingOrg = org;
        editOrgOwnerId = org.owner_id ?? '';
        editOrgError = '';
        showEditOrgModal = true;
    }

    async function saveOrgOwner() {
        if (!editingOrg || !editOrgOwnerId) return;
        editOrgSaving = true;
        editOrgError = '';
        try {
            await adminApi.updateOrg(editingOrg.id, { owner_id: editOrgOwnerId });
            showEditOrgModal = false;
            await loadOrgs();
        } catch { editOrgError = 'Inhaber konnte nicht gesetzt werden'; }
        finally { editOrgSaving = false; }
    }

    // Create org
    let showCreateOrgModal = $state(false);
    let createOrgForm = $state({ name: '', slug: '', slugManual: false });
    let createOrgError = $state('');
    let createOrgSaving = $state(false);

    function autoSlug(name: string): string {
        const norm = name
            .replace(/ä/g, 'ae').replace(/ö/g, 'oe').replace(/ü/g, 'ue').replace(/ß/g, 'ss');
        const words = norm.match(/[a-zA-Z0-9]+/g) ?? [];
        let code = words.map(w => w.slice(0, 2)).join('').toLowerCase().slice(0, 8);
        if (code.length < 2) code = norm.toLowerCase().replace(/[^a-z0-9]/g, '').slice(0, 4);
        return code;
    }

    function onOrgNameInput() {
        if (!createOrgForm.slugManual) {
            createOrgForm.slug = autoSlug(createOrgForm.name);
        }
    }

    async function createOrg() {
        createOrgError = '';
        createOrgSaving = true;
        try {
            await adminApi.createOrg({ name: createOrgForm.name.trim(), slug: createOrgForm.slug.trim() });
            showCreateOrgModal = false;
            createOrgForm = { name: '', slug: '', slugManual: false };
            await loadOrgs();
        } catch (e: unknown) {
            createOrgError = e instanceof Error ? e.message : 'Fehler beim Anlegen';
        } finally {
            createOrgSaving = false;
        }
    }

    // ── API-Keys ───────────────────────────────────────────────────────────────
    // Die Auswahl kennt neben den Organisationen den Sonderwert SYSTEM_SCOPE:
    // Keys ohne Organisationsbindung, die nur die Systemübersicht lesen dürfen.
    const SYSTEM_SCOPE = '__system__';

    let apiKeyOrgs = $state<AdminOrg[]>([]);
    let apiKeyOrgId = $state('');
    let apiKeys = $state<ApiKey[]>([]);
    let apiKeysLoading = $state(false);
    let apiKeysError = $state('');
    let newApiKeyForm = $state({ name: '', role: 'beobachter', expires_at: '' });
    let creatingApiKey = $state(false);
    let createdApiKey = $state<ApiKeyCreated | null>(null);

    let systemScope = $derived(apiKeyOrgId === SYSTEM_SCOPE);

    async function loadApiKeyOrgs() {
        apiKeysError = '';
        try {
            apiKeyOrgs = await adminApi.listOrgs();
            if (!apiKeyOrgId) {
                apiKeyOrgId = apiKeyOrgs.length > 0 ? apiKeyOrgs[0].id : SYSTEM_SCOPE;
            }
            await loadApiKeys();
        } catch { apiKeysError = 'Organisationen konnten nicht geladen werden'; }
    }

    async function loadApiKeys() {
        if (!apiKeyOrgId) { apiKeys = []; return; }
        apiKeysLoading = true;
        apiKeysError = '';
        try {
            apiKeys = systemScope
                ? await adminApi.listSystemApiKeys()
                : await adminApi.listApiKeys(apiKeyOrgId);
        } catch { apiKeysError = 'API-Keys konnten nicht geladen werden'; }
        finally { apiKeysLoading = false; }
    }

    function onApiKeyOrgChange() {
        createdApiKey = null;
        loadApiKeys();
    }

    async function createApiKey() {
        if (!apiKeyOrgId || !newApiKeyForm.name.trim()) return;
        creatingApiKey = true;
        apiKeysError = '';
        createdApiKey = null;
        try {
            const expires_at = newApiKeyForm.expires_at
                ? new Date(newApiKeyForm.expires_at).toISOString()
                : null;
            const name = newApiKeyForm.name.trim();
            createdApiKey = systemScope
                ? await adminApi.createSystemApiKey({ name, expires_at })
                : await adminApi.createApiKey(apiKeyOrgId, {
                    name,
                    role: newApiKeyForm.role,
                    expires_at,
                });
            newApiKeyForm = { name: '', role: 'beobachter', expires_at: '' };
            await loadApiKeys();
        } catch (e: unknown) {
            apiKeysError = e instanceof Error ? e.message : 'API-Key konnte nicht erstellt werden';
        } finally {
            creatingApiKey = false;
        }
    }

    async function revokeApiKey(key: ApiKey) {
        if (!confirm(`API-Key "${key.name}" (cvp_${key.prefix}…) widerrufen?\n\nSysteme, die diesen Key nutzen, verlieren sofort den Zugriff.`)) return;
        try {
            if (key.scope === 'system') await adminApi.revokeSystemApiKey(key.id);
            else await adminApi.revokeApiKey(apiKeyOrgId, key.id);
            await loadApiKeys();
        } catch { apiKeysError = 'API-Key konnte nicht widerrufen werden'; }
    }

    async function copyApiKey(value: string) {
        try { await navigator.clipboard.writeText(value); } catch { /* clipboard unavailable */ }
    }

    function fmtDate(d: string | null): string {
        if (!d) return '–';
        return new Date(d).toLocaleString('de-DE', { dateStyle: 'short', timeStyle: 'short' });
    }

    // ── Leitstellen ──────────────────────────────────────────────────────────
    let leitstellen = $state<Leitstelle[]>([]);
    let lsError = $state('');
    let showLsModal = $state(false);
    let editingLs = $state<LeistelleDetail | null>(null);
    let lsForm = $state<LeitstelleForm>({ name: '', anrufgruppe: '', zusatz_kanaele: [] });
    let lsDialogFehler = $state('');
    let lsSpeichert = $state(false);

    // ── Lizenz ───────────────────────────────────────────────────────────────────
    let licenseStatus = $state<LicenseStatus | null>(null);
    let licenseLoading = $state(false);
    let licenseError = $state('');
    let licenseSuccess = $state('');
    let licenseKeyInput = $state('');
    let licenseActivating = $state(false);
    let licenseRemoving = $state(false);
    let showLicenseKey = $state(false);

    async function removeLicense() {
        if (!confirm('Lizenz wirklich entfernen? Die Installation wechselt zurück in den Demo-Modus.')) return;
        licenseRemoving = true;
        licenseError = '';
        try {
            await licenseApi.remove();
            licenseStatus = await licenseApi.getStatus();
            window.dispatchEvent(new Event(LIZENZ_GEAENDERT));
            licenseSuccess = 'Lizenz entfernt. Demo-Modus aktiv.';
            setTimeout(() => { licenseSuccess = ''; }, 5000);
        } catch (e: unknown) {
            licenseError = e instanceof Error ? e.message : 'Lizenz konnte nicht entfernt werden';
        } finally {
            licenseRemoving = false;
        }
    }

    async function schluesselHinweisQuittieren() {
        try {
            await licenseApi.instanzschluesselHinweisQuittieren();
            if (licenseStatus) licenseStatus = { ...licenseStatus, instanzschluessel_neu: null };
        } catch (e: unknown) {
            licenseError = e instanceof Error ? e.message : 'Hinweis konnte nicht ausgeblendet werden';
        }
    }

    async function loadLicenseStatus() {
        licenseLoading = true;
        licenseError = '';
        try {
            licenseStatus = await licenseApi.getStatus();
        } catch {
            licenseError = 'Lizenzstatus konnte nicht geladen werden';
        } finally {
            licenseLoading = false;
        }
    }

    /** Lizenzdatei (Antwort auf eine Aktivierungsdatei) ins Feld laden — aktiviert wird erst per Knopf. */
    async function lizenzDateiLaden(e: Event) {
        const feld = e.currentTarget as HTMLInputElement;
        const datei = feld.files?.[0];
        feld.value = '';
        if (!datei) return;
        if (datei.size > 64 * 1024) {
            licenseError = 'Diese Datei ist zu groß für eine Lizenz.';
            return;
        }
        licenseKeyInput = (await datei.text()).trim();
        showLicenseKey = false;
    }

    async function activateLicense() {
        licenseError = '';
        licenseSuccess = '';
        if (!licenseKeyInput.trim()) return;
        licenseActivating = true;
        try {
            licenseStatus = await licenseApi.activate(licenseKeyInput.trim());
            licenseKeyInput = '';
            // Der Ablauf-Hinweis oben soll mit dem neuen Schlüssel verschwinden.
            window.dispatchEvent(new Event(LIZENZ_GEAENDERT));
            licenseSuccess = `Lizenz aktiviert für ${licenseStatus.customer ?? 'Unbekannt'}`;
            setTimeout(() => { licenseSuccess = ''; }, 5000);
        } catch (e: unknown) {
            licenseError = e instanceof Error ? e.message : 'Ungültiger Lizenzschlüssel';
        } finally {
            licenseActivating = false;
        }
    }

    // ── System / Update ──────────────────────────────────────────────────────────
    let updateStatus = $state<import('$lib/api').UpdateStatus | null>(null);
    let updateLoading = $state(false);
    let updateTriggering = $state(false);
    let updateError = $state('');
    let updateSuccess = $state('');

    // Regionswechsel (RegionCard.svelte) sperrt das Software-Update und
    // umgekehrt (siehe app/api/routes/region.py und admin.py) — hier nur
    // gepollt, um "Jetzt updaten" mit sichtbarer Begründung zu sperren.
    const REGION_ACTIVE_PHASES: RegionPhase[] = ['checking', 'downloading', 'merging', 'importing', 'switching', 'cleaning'];
    let regionStatus = $state<RegionStatus>({ phase: 'idle' });
    let regionStatusTimer: ReturnType<typeof setInterval> | null = null;
    const regionSwitchBusy = $derived(REGION_ACTIVE_PHASES.includes(regionStatus.phase));
    // Kurzfassung für die Kopfzeile der Update-Karte: Am Telefon ist sie
    // zugeklappt ($lib/klappbar), und ob ein Update ansteht, soll man trotzdem
    // sehen. Dieselben Fälle wie die Statuszeile in der Karte, knapper benannt.
    // Dasselbe eine Ebene höher, am Reiter „System": Wer am Telefon bei den
    // Benutzern steht, sieht den Reiter oft nicht einmal (Überlauf der Leiste).
    // Nur was ansteht — ein Hinweis, der immer da ist, wird übersehen. Bewusst
    // nicht dabei: ein früher fehlgeschlagener Wechsel (bleibt bis zum nächsten
    // gemeldet) und ein unerreichbares GitHub (Normalzustand ohne Internet).
    const systemHinweis = $derived.by((): { zeichen: string; text: string; klasse: string } | null => {
        const bau = regionStatus.graph_build?.phase;
        if (tlsDroht) return { zeichen: '!', text: 'HTTPS-Zertifikat prüfen', klasse: 'warn' };
        if (bau === 'haengt') return { zeichen: '!', text: 'Graph-Aufbau hängt', klasse: 'warn' };
        if (updateTriggering) return { zeichen: '…', text: 'Update läuft', klasse: 'laeuft' };
        if (regionSwitchBusy) return { zeichen: '…', text: 'Regionswechsel läuft', klasse: 'laeuft' };
        if (bau === 'import' || bau === 'download') return { zeichen: '…', text: 'Graph wird gebaut', klasse: 'laeuft' };
        if (updateStatus?.update_available) return { zeichen: '↑', text: 'Update verfügbar', klasse: 'update' };
        return sicherungHinweis(sicherungStand);
    });
    const updateKopfStatus = $derived.by((): { text: string; klasse: string } | null => {
        if (updateTriggering) return { text: 'Update läuft', klasse: 'badge-update' };
        if (!updateStatus) return null;
        if (!updateStatus.github_reachable) return { text: 'GitHub nicht erreichbar', klasse: 'badge-warn' };
        if (updateStatus.no_release || updateStatus.ahead_of_release) return { text: 'Aktuell', klasse: 'badge-ok' };
        if (updateStatus.update_available) {
            return updateStatus.held_back && updateMode?.mode !== 'notify'
                ? { text: 'Update zurückgehalten', klasse: 'badge-update' }
                : { text: 'Update verfügbar', klasse: 'badge-update' };
        }
        return { text: 'Aktuell', klasse: 'badge-ok' };
    });

    // TLS-Modus des Proxy (services/proxy_tls.py). Geladen mit der Seite, nicht
    // erst im Reiter: Eingestellt Let's Encrypt, ausgeliefert die interne CA ist
    // der Zustand, der beim nächsten Update das Portal unerreichbar macht — der
    // Reiter „System" trägt dann einen Hinweis.
    let tlsStand = $state<ProxyTlsStand | null>(null);
    const tlsDroht = $derived(tlsStand?.modus === 'letsencrypt' && tlsStand.ausgeliefert?.intern === true);
    // Instanz-Backup: nur gescheitert oder veraltet (`fehler`/`warnung`) steht am Reiter.
    let sicherungStand = $state<SicherungStand | null>(null);
    async function loadSicherung() {
        try {
            sicherungStand = await sicherungApi.status();
        } catch {
            // ohne Antwort keine Karte mit Inhalt; der nächste Reiterwechsel fragt neu
        }
    }

    async function loadProxyTls() {
        try {
            tlsStand = await proxyTlsApi.stand();
        } catch {
            // ohne Antwort keine Karte mit Inhalt; der nächste Reiterwechsel fragt neu
        }
    }

    async function loadRegionStatus() {
        try {
            regionStatus = await regionApi.status();
        } catch {
            // wird beim naechsten Poll erneut versucht
        }
    }

    function startRegionStatusPolling() {
        if (regionStatusTimer) return;
        regionStatusTimer = setInterval(loadRegionStatus, 5000);
    }

    function stopRegionStatusPolling() {
        if (regionStatusTimer) { clearInterval(regionStatusTimer); regionStatusTimer = null; }
    }

    // Release channel (stable / beta / nightly / lts)
    let updateChannel = $state<import('$lib/api').UpdateChannel | null>(null);
    let channelSaving = $state(false);

    // Update mode (auto / notify)
    let updateMode = $state<import('$lib/api').UpdateMode | null>(null);

    // Worauf ein zurückgehaltenes Update wartet; nur, was nicht null ist.
    function wartetAuf(h: { users: number; demo_users: number; drivers?: number; trackers?: number }): string {
        const teile = [
            h.users ? `${h.users} Nutzer` : '',
            h.demo_users ? `${h.demo_users} Demo-Nutzer` : '',
            h.drivers ? `${h.drivers} ${h.drivers === 1 ? 'Fahrer-Link' : 'Fahrer-Links'}` : '',
            h.trackers ? `${h.trackers} Tracker` : '',
        ].filter(Boolean);
        return teile.join(', ') || 'jemand';
    }
    let modeSaving = $state(false);

    // Live log terminal
    let updateLogLines = $state<string[]>([]);
    let showUpdateLog = $state(false);
    let updateLogDone = $state(false);
    let _updateLogSource: EventSource | null = null;
    // Zeilen je Bildaufbau statt einzeln — siehe `$lib/terminal`.
    const updateLogSammler = zeilenSammler((zeilen) => {
        updateLogLines = [...updateLogLines, ...zeilen];
    });

    async function loadUpdateChannel() {
        try {
            updateChannel = await adminApi.getUpdateChannel();
        } catch {
            updateChannel = null;
        }
    }

    async function setChannel(channel: import('$lib/api').UpdateChannelName) {
        if (channelSaving || updateChannel?.channel === channel) return;
        channelSaving = true;
        updateError = '';
        try {
            await adminApi.setUpdateChannel(channel);
            await loadUpdateChannel();
            // Re-evaluate update availability against the newly selected channel.
            await loadUpdateStatus();
        } catch (e: unknown) {
            updateError = e instanceof Error ? e.message : 'Kanal konnte nicht gespeichert werden';
        } finally {
            channelSaving = false;
        }
    }

    async function loadUpdateMode() {
        try {
            updateMode = await adminApi.getUpdateMode();
        } catch {
            updateMode = null;
        }
    }

    async function setMode(mode: 'auto' | 'notify') {
        if (modeSaving || updateMode?.mode === mode) return;
        modeSaving = true;
        updateError = '';
        try {
            await adminApi.setUpdateMode(mode);
            await loadUpdateMode();
        } catch (e: unknown) {
            updateError = e instanceof Error ? e.message : 'Update-Modus konnte nicht gespeichert werden';
        } finally {
            modeSaving = false;
        }
    }

    async function setNotifyOnAuto(enabled: boolean) {
        if (modeSaving || !updateMode) return;
        modeSaving = true;
        updateError = '';
        try {
            await adminApi.setUpdateMode(updateMode.mode, enabled);
            await loadUpdateMode();
        } catch (e: unknown) {
            updateError = e instanceof Error ? e.message : 'Einstellung konnte nicht gespeichert werden';
        } finally {
            modeSaving = false;
        }
    }

    async function loadUpdateStatus() {
        updateLoading = true;
        updateError = '';
        try {
            updateStatus = await adminApi.getUpdateStatus();
            // Die Fußzeile darunter hat /api/version einmal beim Laden geholt;
            // ohne Abgleich stand dort „Update verfügbar“ neben „Aktuell ✓“.
            versionStore.uebernehme(
                updateStatus.update_available,
                updateStatus.latest_release ?? updateStatus.remote_sha ?? null,
            );
        } catch {
            updateError = 'Status konnte nicht geladen werden';
        } finally {
            updateLoading = false;
        }
    }

    async function startLogStream() {
        if (_updateLogSource) { _updateLogSource.close(); _updateLogSource = null; }
        updateLogSammler.verwerfen();
        updateLogLines = [];
        updateLogDone = false;
        showUpdateLog = true;

        // SSE cannot send an Authorization header — use a short-lived stream
        // ticket instead of the long-lived superadmin token in the URL.
        const ticket = await getStreamTicket();
        if (!ticket) {
            updateLogLines = ['[Authentifizierung fehlgeschlagen — bitte neu anmelden]'];
            updateLogDone = true;
            return;
        }
        const es = new EventSource(`/api/admin/update-log?token=${encodeURIComponent(ticket)}`);
        _updateLogSource = es;

        es.onmessage = (e) => {
            updateLogSammler.push(e.data);
        };

        es.addEventListener('done', () => {
            updateLogSammler.leeren();
            updateLogDone = true;
            es.close();
            _updateLogSource = null;
            // Refresh status after stream ends
            setTimeout(async () => {
                await loadUpdateStatus();
                updateTriggering = false;
                if (updateStatus && !updateStatus.update_available) {
                    updateSuccess = `Aktualisiert auf ${updateStatus.deployed_sha?.slice(0, 7) ?? '?'}`;
                }
            }, 2000);
        });

        es.onerror = () => {
            // Connection dropped (e.g. backend restarted after update)
            updateLogSammler.leeren();
            updateLogLines = [...updateLogLines, '[Verbindung getrennt — Backend wird neu gestartet…]'];
            updateLogDone = true;
            es.close();
            _updateLogSource = null;
            setTimeout(async () => {
                await loadUpdateStatus();
                updateTriggering = false;
                if (updateStatus && !updateStatus.update_available) {
                    updateSuccess = `Aktualisiert auf ${updateStatus.deployed_sha?.slice(0, 7) ?? '?'}`;
                }
            }, 5000);
        };
    }

    async function triggerUpdate() {
        updateError = '';
        updateSuccess = '';
        updateTriggering = true;
        try {
            await adminApi.triggerUpdate();
        } catch (e: unknown) {
            const msg = e instanceof Error ? e.message : 'Fehler beim Trigger';
            if (msg.includes('409') || msg.includes('already')) {
                updateError = 'Update läuft bereits';
            } else {
                updateError = msg;
            }
            updateTriggering = false;
            return;
        }
        startLogStream();
    }

    // ── Demo-Modus ────────────────────────────────────────────────────────────
    let demoSettings = $state<DemoSettings | null>(null);
    let demoSaving = $state(false);
    let demoSettingsError = $state('');
    let demoSettingsSuccess = $state('');

    let demoStats = $state<DemoStats | null>(null);

    async function loadDemoSettings() {
        try {
            demoStats = await adminApi.getDemoStats();
        } catch { demoStats = null; }
        try {
            demoSettings = await adminApi.getDemoSettings();
            demoHoursInput = demoSettings.session_hours;
            demoCooldownInput = demoSettings.ip_cooldown_hours;
        } catch { /* Abschnitt zeigt dann "Status nicht verfügbar" */ }
        try {
            demoSessions = await adminApi.listDemoSessions();
        } catch { demoSessions = []; }
        try {
            demoIpLocks = await adminApi.listDemoIpLocks();
        } catch { demoIpLocks = []; }
        try {
            demoIpAllowlist = await adminApi.listDemoIpAllowlist();
        } catch { demoIpAllowlist = []; }
        try {
            demoLeads = await adminApi.listDemoLeads();
        } catch { demoLeads = []; }
    }

    let demoSessions = $state<DemoSessionInfo[]>([]);
    let endingDemoSession = $state<string | null>(null);

    async function endDemoSession(session: DemoSessionInfo) {
        if (!confirm(`Demo-Sitzung „${session.name}" (${session.slug}) sofort beenden? Alle Daten der Sitzung werden gelöscht.`)) return;
        endingDemoSession = session.id;
        demoSettingsError = '';
        try {
            await adminApi.endDemoSession(session.id);
            demoSessions = demoSessions.filter(s => s.id !== session.id);
        } catch (e) {
            demoSettingsError = e instanceof Error ? e.message : 'Fehler beim Beenden der Demo-Sitzung';
        } finally {
            endingDemoSession = null;
        }
    }

    async function toggleDemo() {
        if (!demoSettings) return;
        demoSaving = true;
        demoSettingsError = '';
        demoSettingsSuccess = '';
        try {
            demoSettings = await adminApi.saveDemoSettings(!demoSettings.enabled);
            demoSettingsSuccess = demoSettings.enabled
                ? 'Demo-Modus aktiviert — der Demo-Button erscheint auf der Startseite.'
                : 'Demo-Modus deaktiviert.';
            setTimeout(() => { demoSettingsSuccess = ''; }, 5000);
        } catch (e) {
            demoSettingsError = e instanceof Error ? e.message : 'Fehler beim Speichern';
        } finally {
            demoSaving = false;
        }
    }

    // ── Nachfrage nach Sitzungsende ───────────────────────────────────────────
    let demoFollowupSaving = $state(false);
    let demoLeads = $state<DemoLeadInfo[]>([]);
    let deletingLead = $state<string | null>(null);

    async function toggleDemoFollowup() {
        if (!demoSettings) return;
        demoFollowupSaving = true;
        demoSettingsError = '';
        demoSettingsSuccess = '';
        try {
            demoSettings = await adminApi.saveDemoSettings(
                demoSettings.enabled, undefined, undefined, !demoSettings.followup_enabled,
            );
            demoSettingsSuccess = demoSettings.followup_enabled
                ? 'Nachfrage aktiviert — nach Ablauf einer Sitzung geht einmalig eine E-Mail raus.'
                : 'Nachfrage deaktiviert.';
            setTimeout(() => { demoSettingsSuccess = ''; }, 5000);
        } catch (e) {
            demoSettingsError = e instanceof Error ? e.message : 'Fehler beim Speichern';
        } finally {
            demoFollowupSaving = false;
        }
    }

    async function deleteDemoLead(lead: DemoLeadInfo) {
        if (!confirm(`Kontakt ${lead.email} löschen? Eine noch laufende Demo-Sitzung bleibt davon unberührt.`)) return;
        deletingLead = lead.id;
        demoSettingsError = '';
        try {
            await adminApi.deleteDemoLead(lead.id);
            demoLeads = demoLeads.filter(l => l.id !== lead.id);
        } catch (e) {
            demoSettingsError = e instanceof Error ? e.message : 'Kontakt konnte nicht gelöscht werden';
        } finally {
            deletingLead = null;
        }
    }

    /** Stand der Nachfrage in einem Wort — für die Spalte in der Kontaktliste. */
    function followupState(lead: DemoLeadInfo): string {
        if (lead.unsubscribed_at) return 'abbestellt';
        if (lead.followup_sent_at) return `versandt ${new Date(lead.followup_sent_at).toLocaleDateString('de-DE')}`;
        if (lead.followup_attempts >= 3) return 'aufgegeben';
        if (lead.followup_attempts > 0) return `fehlgeschlagen (${lead.followup_attempts}×)`;
        return new Date(lead.session_expires_at) > new Date() ? 'wartet auf Ablauf' : 'ausstehend';
    }

    let demoHoursInput = $state(24);
    let demoHoursSaving = $state(false);

    async function saveDemoHours() {
        if (!demoSettings) return;
        const hours = Math.round(demoHoursInput);
        if (!Number.isFinite(hours) || hours < 1 || hours > 720) {
            demoSettingsError = 'Laufzeit muss zwischen 1 und 720 Stunden liegen.';
            return;
        }
        demoHoursSaving = true;
        demoSettingsError = '';
        demoSettingsSuccess = '';
        try {
            demoSettings = await adminApi.saveDemoSettings(demoSettings.enabled, hours);
            demoHoursInput = demoSettings.session_hours;
            demoSettingsSuccess = `Laufzeit gespeichert — neue Demo-Sitzungen laufen ${hours} Stunden.`;
            setTimeout(() => { demoSettingsSuccess = ''; }, 5000);
        } catch (e) {
            demoSettingsError = e instanceof Error ? e.message : 'Fehler beim Speichern';
        } finally {
            demoHoursSaving = false;
        }
    }

    // ── IP-Karenzzeit ─────────────────────────────────────────────────────────
    let demoCooldownInput = $state(24);
    let demoCooldownSaving = $state(false);
    let demoIpLocks = $state<DemoIpLock[]>([]);
    let releasingIpLock = $state<string | null>(null);

    async function saveDemoCooldown() {
        if (!demoSettings) return;
        const hours = Math.round(demoCooldownInput);
        if (!Number.isFinite(hours) || hours < 0 || hours > 720) {
            demoSettingsError = 'Karenzzeit muss zwischen 0 und 720 Stunden liegen.';
            return;
        }
        demoCooldownSaving = true;
        demoSettingsError = '';
        demoSettingsSuccess = '';
        try {
            demoSettings = await adminApi.saveDemoSettings(
                demoSettings.enabled, undefined, hours,
            );
            demoCooldownInput = demoSettings.ip_cooldown_hours;
            demoSettingsSuccess = hours === 0
                ? 'Karenzzeit deaktiviert — eine IP-Adresse kann beliebig viele Demos starten.'
                : `Karenzzeit gespeichert — je IP-Adresse eine Demo alle ${hours} Stunden.`;
            demoIpLocks = await adminApi.listDemoIpLocks();
            setTimeout(() => { demoSettingsSuccess = ''; }, 5000);
        } catch (e) {
            demoSettingsError = e instanceof Error ? e.message : 'Fehler beim Speichern';
        } finally {
            demoCooldownSaving = false;
        }
    }

    // ── Dauerhafte Ausnahmen ──────────────────────────────────────────────────
    let demoIpAllowlist = $state<DemoIpAllowlistEntry[]>([]);
    let allowlistPatternInput = $state('');
    let allowlistNoteInput = $state('');
    let allowlistSaving = $state(false);
    let removingAllowlistEntry = $state<string | null>(null);

    async function addAllowlistEntry() {
        const pattern = allowlistPatternInput.trim();
        if (!pattern) return;
        allowlistSaving = true;
        demoSettingsError = '';
        demoSettingsSuccess = '';
        try {
            const entry = await adminApi.addDemoIpAllowlistEntry(
                pattern, allowlistNoteInput.trim() || undefined,
            );
            demoIpAllowlist = [entry, ...demoIpAllowlist];
            allowlistPatternInput = '';
            allowlistNoteInput = '';
            // Eine laufende Sperre für diese Adresse hebt das Backend mit auf —
            // die Sperrliste ist danach also nicht mehr aktuell.
            demoIpLocks = await adminApi.listDemoIpLocks();
            demoSettingsSuccess = `${entry.pattern} ist dauerhaft von der Karenzzeit ausgenommen.`;
            setTimeout(() => { demoSettingsSuccess = ''; }, 5000);
        } catch (e) {
            demoSettingsError = e instanceof Error ? e.message : 'Eintrag konnte nicht angelegt werden';
        } finally {
            allowlistSaving = false;
        }
    }

    async function removeAllowlistEntry(entry: DemoIpAllowlistEntry) {
        if (!confirm(`Ausnahme für ${entry.pattern} entfernen? Ab dann gilt dort wieder die normale Karenzzeit.`)) return;
        removingAllowlistEntry = entry.id;
        demoSettingsError = '';
        try {
            await adminApi.removeDemoIpAllowlistEntry(entry.id);
            demoIpAllowlist = demoIpAllowlist.filter(e => e.id !== entry.id);
        } catch (e) {
            demoSettingsError = e instanceof Error ? e.message : 'Eintrag konnte nicht entfernt werden';
        } finally {
            removingAllowlistEntry = null;
        }
    }

    async function releaseIpLock(lock: DemoIpLock) {
        releasingIpLock = lock.ip;
        demoSettingsError = '';
        try {
            await adminApi.releaseDemoIpLock(lock.ip);
            demoIpLocks = demoIpLocks.filter(l => l.ip !== lock.ip);
        } catch (e) {
            demoSettingsError = e instanceof Error ? e.message : 'Fehler beim Aufheben der Sperre';
        } finally {
            releasingIpLock = null;
        }
    }

    let extendingDemoSession = $state<string | null>(null);

    async function extendDemoSession(session: DemoSessionInfo) {
        extendingDemoSession = session.id;
        demoSettingsError = '';
        try {
            const updated = await adminApi.extendDemoSession(session.id, 24);
            demoSessions = demoSessions.map(s => s.id === updated.id ? updated : s);
        } catch (e) {
            demoSettingsError = e instanceof Error ? e.message : 'Fehler beim Verlängern der Demo-Sitzung';
        } finally {
            extendingDemoSession = null;
        }
    }

    // ── GitHub-Token Konfiguration ────────────────────────────────────────────
    let githubTokenSet = $state<{ set: boolean; source: string | null } | null>(null);
    let githubTokenInput = $state('');
    let githubTokenSaving = $state(false);
    let githubTokenSuccess = $state('');
    let githubTokenError = $state('');
    let showGithubToken = $state(false);

    async function loadGithubTokenStatus() {
        try {
            githubTokenSet = await adminApi.getGithubTokenStatus();
        } catch { /* ignore */ }
    }

    async function saveGithubToken() {
        if (!githubTokenInput.trim()) return;
        githubTokenSaving = true;
        githubTokenError = '';
        githubTokenSuccess = '';
        try {
            await adminApi.setGithubToken(githubTokenInput.trim());
            githubTokenSet = { set: true, source: 'db' };
            githubTokenInput = '';
            githubTokenSuccess = 'Token gespeichert. GitHub-Check wird beim nächsten Laden aktiv.';
            setTimeout(() => { githubTokenSuccess = ''; }, 5000);
        } catch (e: unknown) {
            githubTokenError = e instanceof Error ? e.message : 'Fehler beim Speichern';
        } finally {
            githubTokenSaving = false;
        }
    }

    async function clearGithubToken() {
        if (!confirm('GitHub-Token entfernen?')) return;
        githubTokenSaving = true;
        try {
            await adminApi.setGithubToken('');
            githubTokenSet = { set: false, source: null };
            githubTokenSuccess = 'Token entfernt.';
            setTimeout(() => { githubTokenSuccess = ''; }, 3000);
        } catch { githubTokenError = 'Fehler beim Entfernen'; }
        finally { githubTokenSaving = false; }
    }

    // ── Live-Verkehrslage (HERE / TomTom) ─────────────────────────────────────
    let trafficKeys = $state<import('$lib/api').TrafficKeysResponse | null>(null);
    let hereKeyInput = $state('');
    let tomtomKeyInput = $state('');
    let trafficProviderInput = $state('');
    let trafficSaving = $state(false);
    let trafficSuccess = $state('');
    let trafficError = $state('');

    async function loadTrafficKeys() {
        try {
            trafficKeys = await adminApi.getTrafficKeys();
            trafficProviderInput = trafficKeys.forced ?? '';
        } catch { /* ignore */ }
    }

    async function saveTrafficKeys() {
        trafficSaving = true;
        trafficError = '';
        trafficSuccess = '';
        try {
            const payload: { here_key?: string; tomtom_key?: string; provider?: string } = {
                provider: trafficProviderInput,
            };
            // Leere Eingabefelder lassen den bestehenden Key unverändert.
            if (hereKeyInput.trim()) payload.here_key = hereKeyInput.trim();
            if (tomtomKeyInput.trim()) payload.tomtom_key = tomtomKeyInput.trim();
            await adminApi.setTrafficKeys(payload);
            hereKeyInput = '';
            tomtomKeyInput = '';
            await loadTrafficKeys();
            trafficSuccess = 'Gespeichert. Verkehrslage ist beim nächsten Routen-Laden aktiv.';
            setTimeout(() => { trafficSuccess = ''; }, 5000);
        } catch (e: unknown) {
            trafficError = e instanceof Error ? e.message : 'Fehler beim Speichern';
        } finally {
            trafficSaving = false;
        }
    }

    async function clearTrafficKey(which: 'here' | 'tomtom') {
        if (!confirm(`${which === 'here' ? 'HERE' : 'TomTom'}-Key entfernen?`)) return;
        trafficSaving = true;
        try {
            await adminApi.setTrafficKeys(which === 'here' ? { here_key: '' } : { tomtom_key: '' });
            await loadTrafficKeys();
            trafficSuccess = 'Key entfernt.';
            setTimeout(() => { trafficSuccess = ''; }, 3000);
        } catch { trafficError = 'Fehler beim Entfernen'; }
        finally { trafficSaving = false; }
    }


    // ── MFA ──────────────────────────────────────────────────────────────────
    let mfaEnabled = $state(false);
    let mfaSetupSecret = $state('');
    let mfaSetupQrDataUrl = $state('');
    let mfaSetupStep = $state<'idle' | 'setup' | 'confirm'>('idle');
    let mfaCode = $state('');
    let mfaWorking = $state(false);
    let mfaError = $state('');
    let mfaSuccess = $state('');

    async function loadMfaStatus() {
        try {
            const s = await mfaApi.status();
            mfaEnabled = s.mfa_enabled;
        } catch { /* ignore */ }
    }

    async function startMfaSetup() {
        mfaWorking = true;
        mfaError = '';
        try {
            const data = await mfaApi.setup();
            mfaSetupSecret = data.secret;
            mfaSetupQrDataUrl = await QRCode.toDataURL(data.provisioning_uri, { width: 200, margin: 1 });
            mfaSetupStep = 'setup';
        } catch (e: unknown) {
            mfaError = e instanceof Error ? e.message : 'Fehler beim Setup';
        } finally {
            mfaWorking = false;
        }
    }

    async function confirmMfa() {
        if (mfaCode.length < 6) return;
        mfaWorking = true;
        mfaError = '';
        try {
            await mfaApi.confirm(mfaCode);
            mfaEnabled = true;
            mfaSetupStep = 'idle';
            mfaCode = '';
            mfaSuccess = 'MFA erfolgreich aktiviert.';
            setTimeout(() => { mfaSuccess = ''; }, 4000);
        } catch (e: unknown) {
            mfaError = e instanceof Error ? e.message : 'Ungültiger Code';
        } finally {
            mfaWorking = false;
        }
    }

    async function disableMfa() {
        if (mfaCode.length < 6) return;
        mfaWorking = true;
        mfaError = '';
        try {
            await mfaApi.disable(mfaCode);
            mfaEnabled = false;
            mfaSetupStep = 'idle';
            mfaCode = '';
            mfaSuccess = 'MFA deaktiviert.';
            setTimeout(() => { mfaSuccess = ''; }, 4000);
        } catch (e: unknown) {
            mfaError = e instanceof Error ? e.message : 'Ungültiger Code';
        } finally {
            mfaWorking = false;
        }
    }

    // ── SMTP ─────────────────────────────────────────────────────────────────
    let smtpConfig = $state<SmtpConfigResponse | null>(null);
    let smtpForm = $state<SmtpConfig>({
        host: '', port: 587, username: '', password: '',
        from_email: '', from_name: 'ConvoyPlan', use_tls: 'starttls',
    });
    let smtpSaving = $state(false);
    let smtpTesting = $state(false);
    let smtpError = $state('');
    let smtpSuccess = $state('');
    let showSmtpPassword = $state(false);

    async function loadSmtpSettings() {
        try {
            smtpConfig = await adminApi.getSmtpSettings();
            smtpForm = {
                host: smtpConfig.host,
                port: smtpConfig.port,
                username: smtpConfig.username,
                password: '',  // never pre-fill password
                from_email: smtpConfig.from_email,
                from_name: smtpConfig.from_name,
                use_tls: smtpConfig.use_tls as SmtpConfig['use_tls'],
            };
        } catch { /* ignore */ }
    }

    async function saveSmtp() {
        smtpSaving = true;
        smtpError = '';
        smtpSuccess = '';
        try {
            await adminApi.saveSmtpSettings(smtpForm);
            smtpSuccess = 'SMTP-Einstellungen gespeichert.';
            await loadSmtpSettings();
            setTimeout(() => { smtpSuccess = ''; }, 4000);
        } catch (e: unknown) {
            smtpError = e instanceof Error ? e.message : 'Fehler beim Speichern';
        } finally {
            smtpSaving = false;
        }
    }

    async function testSmtp() {
        smtpTesting = true;
        smtpError = '';
        smtpSuccess = '';
        try {
            await adminApi.testSmtp();
            smtpSuccess = 'Verbindung erfolgreich ✓';
            setTimeout(() => { smtpSuccess = ''; }, 4000);
        } catch (e: unknown) {
            smtpError = e instanceof Error ? e.message : 'Verbindungsfehler';
        } finally {
            smtpTesting = false;
        }
    }

    // ── Rückläufer (IMAP) ────────────────────────────────────────────────────
    // Die Auswertung läuft stündlich im Retention-Durchgang; hier Zugang, Stand,
    // ein Abruf von Hand und die Sperrliste (services/bounces.py).
    let imapConfig = $state<ImapConfigResponse | null>(null);
    let imapForm = $state<ImapConfig>({
        host: '', port: 993, username: '', password: '', use_tls: 'ssl', folder: 'INBOX',
    });
    let imapArbeitet = $state<'' | 'speichern' | 'testen' | 'abrufen'>('');
    let imapError = $state('');
    let imapSuccess = $state('');
    let emailSperren = $state<EmailSperre[]>([]);

    async function loadImap() {
        try {
            const [cfg, sperren] = await Promise.all([adminApi.getImapSettings(), adminApi.listEmailSperren()]);
            imapConfig = cfg;
            emailSperren = sperren;
            imapForm = {
                host: cfg.host, port: cfg.port, username: cfg.username, password: '',
                use_tls: cfg.use_tls as ImapConfig['use_tls'], folder: cfg.folder,
            };
        } catch { /* ignore */ }
    }

    async function imapAktion(art: 'speichern' | 'testen' | 'abrufen') {
        imapArbeitet = art;
        imapError = '';
        imapSuccess = '';
        try {
            if (art === 'speichern') {
                await adminApi.saveImapSettings(imapForm);
                imapSuccess = 'IMAP-Einstellungen gespeichert.';
            } else if (art === 'testen') {
                await adminApi.testImap();
                imapSuccess = 'Anmeldung am Postfach erfolgreich ✓';
            } else {
                const { gesperrt } = await adminApi.imapAbrufen();
                imapSuccess = gesperrt === 0
                    ? 'Postfach gelesen — keine neuen Rückläufer.'
                    : `Postfach gelesen — ${gesperrt} Adresse${gesperrt === 1 ? '' : 'n'} gesperrt.`;
            }
            await loadImap();
            setTimeout(() => { imapSuccess = ''; }, 5000);
        } catch (e: unknown) {
            imapError = e instanceof Error ? e.message : 'Fehler';
            await loadImap();
        } finally {
            imapArbeitet = '';
        }
    }

    // Altbestand: Rückläufer zu Mails von vor der Kopfzeile. Erst Vorschau, dann
    // Sperren der Auswahl — der Server liest dabei das Postfach erneut.
    let altbestand = $state<AltbestandEintrag[] | null>(null);
    let altbestandAuswahl = $state<Record<string, boolean>>({});
    let altbestandArbeitet = $state<'' | 'suchen' | 'sperren'>('');

    async function altbestandSuchen() {
        altbestandArbeitet = 'suchen';
        imapError = '';
        imapSuccess = '';
        try {
            const funde = await adminApi.imapAltbestand();
            altbestand = funde;
            altbestandAuswahl = Object.fromEntries(funde.filter((f) => !f.schon_gesperrt).map((f) => [f.email, true]));
        } catch (e: unknown) {
            imapError = e instanceof Error ? e.message : 'Altbestand nicht lesbar';
        } finally {
            altbestandArbeitet = '';
        }
    }

    async function altbestandSperren() {
        const adressen = Object.entries(altbestandAuswahl).filter(([, an]) => an).map(([a]) => a);
        if (adressen.length === 0) return;
        altbestandArbeitet = 'sperren';
        imapError = '';
        try {
            const { gesperrt } = await adminApi.imapAltbestandSperren(adressen);
            imapSuccess = `${gesperrt} Adresse${gesperrt === 1 ? '' : 'n'} aus dem Altbestand gesperrt.`;
            altbestand = null;
            await loadImap();
            setTimeout(() => { imapSuccess = ''; }, 5000);
        } catch (e: unknown) {
            imapError = e instanceof Error ? e.message : 'Sperren fehlgeschlagen';
        } finally {
            altbestandArbeitet = '';
        }
    }

    const BEKANNT_ALS: Record<string, string> = { konto: 'Konto', demo: 'Demo-Anfrage' };

    async function entsperren(sperre: EmailSperre) {
        if (!confirm(`${sperre.email} wieder anschreiben? Kommt erneut ein Rückläufer, wird die Adresse wieder gesperrt.`)) return;
        try {
            await adminApi.deleteEmailSperre(sperre.id);
            emailSperren = emailSperren.filter((s) => s.id !== sperre.id);
        } catch (e: unknown) {
            imapError = e instanceof Error ? e.message : 'Entsperren fehlgeschlagen';
        }
    }

    // ── Send-password / Reset-password per user ─────────────────────────────
    let sendingPasswordFor = $state<string | null>(null);
    let sendPasswordResult = $state<Record<string, 'ok' | 'error'>>({});
    let resettingPasswordFor = $state<string | null>(null);
    // Stores the generated plaintext password per userId for display
    let generatedPasswords = $state<Record<string, string>>({});

    async function sendUserPassword(userId: string) {
        sendingPasswordFor = userId;
        try {
            await adminApi.sendUserPassword(userId);
            sendPasswordResult = { ...sendPasswordResult, [userId]: 'ok' };
            setTimeout(() => {
                sendPasswordResult = Object.fromEntries(
                    Object.entries(sendPasswordResult).filter(([k]) => k !== userId)
                );
            }, 4000);
        } catch (e: unknown) {
            sendPasswordResult = { ...sendPasswordResult, [userId]: 'error' };
        } finally {
            sendingPasswordFor = null;
        }
    }

    async function resetUserPassword(userId: string) {
        resettingPasswordFor = userId;
        try {
            const res = await adminApi.resetUserPassword(userId);
            generatedPasswords = { ...generatedPasswords, [userId]: res.password };
        } catch (e: unknown) {
            alert('Fehler beim Zurücksetzen des Passworts.');
        } finally {
            resettingPasswordFor = null;
        }
    }

    function clearGeneratedPassword(userId: string) {
        const { [userId]: _, ...rest } = generatedPasswords;
        generatedPasswords = rest;
    }

    // ── Leitstellen: Gebiets-Picker & Übersicht ─────────────────────────────────
    let areaSel = $state<AreaSelection | null>(null);
    let areaPickerKey = $state(0);
    let editingGeo = $state<GeoJSON.Geometry | null>(null);
    let lsGeojson = $state<GeoJSON.FeatureCollection | null>(null);

    // Vorschläge (pending) zur Freigabe und bereits vergebene Kreise.
    let pendingLs = $derived(leitstellen.filter((l) => l.status === 'pending'));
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
            leitstellen = await leistellenApi.list();
            lsGeojson = await leistellenApi.geojson();
        } catch { lsError = 'Leitstellen konnten nicht geladen werden'; }
        try { abgleich = await leistellenApi.abgleich(); } catch { abgleich = null; }
        // Nur auf dem Hosting-Server; selbst gehostet antwortet der Pfad mit 404.
        try { datenbezug = await datenbezugApi.uebersicht(); } catch { datenbezug = null; }
        // Je registriertem Datensatz eine Karte; selbst gehostet 404 → keine.
        try {
            const liste = await datenstandApi.liste();
            datenstaende = await Promise.all(liste.map((d) => datenstandApi.uebersicht(d.name)));
        } catch { datenstaende = []; }
    }

    let datenbezug = $state<DatenbezugDaten | null>(null);
    let datenstaende = $state<DatenstandUebersicht[]>([]);
    // Datensätze mit eigenem Reiter zeigen ihre Datenstand-Karte dort, nicht unter Leitstellen.
    const EIGENER_REITER = new Set(['rastplaetze']);
    async function datenstandNeu(name: string) {
        try {
            const d = await datenstandApi.uebersicht(name);
            datenstaende = datenstaende.map((s) => (s.datensatz === name ? d : s));
        } catch { /* selbst gehostet: keine Karte */ }
    }

    // Abgleich mit dem zentralen Katalog (nur selbst gehostet aktiv)
    let abgleich = $state<LeitstellenAbgleichStatus | null>(null);
    async function abgleichAktualisiert(s: LeitstellenAbgleichStatus) {
        abgleich = s;
        await loadLeitstellen();
    }

    async function zentralEinreichen(ls: Leitstelle) {
        const frage = (ls.zentral_id
            ? `Eure Änderungen an „${ls.name}" dem Hersteller vorschlagen?`
            : `„${ls.name}" beim Hersteller einreichen?`)
            + ' Nach der Prüfung steht sie im zentralen Katalog — mit Anrufgruppe und Rufgruppen für alle lizenzierten Instanzen.'
            + ' Reicht nur ein, was dort stehen darf (Rufgruppenpläne sind vielerorts nur für den Dienstgebrauch).';
        if (!confirm(frage)) return;
        try {
            await leistellenApi.zentralEinreichen(ls.id);
            await loadLeitstellen();
        } catch (e: unknown) {
            lsError = e instanceof Error ? e.message : 'Einreichen fehlgeschlagen';
        }
    }

    const kannEinreichen = (ls: Leitstelle) =>
        !!abgleich?.aktiv && ls.status === 'global' && !ls.org_id && ls.zentral_einreichung !== 'offen';

    function openCreateLs() {
        editingLs = null;
        lsForm = { name: '', anrufgruppe: '', zusatz_kanaele: [] };
        areaSel = null;
        editingGeo = null;
        areaPickerKey++;
        showLsModal = true;
    }

    async function openEditLs(ls: Leitstelle) {
        try {
            editingLs = await leistellenApi.get(ls.id);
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

    async function importiereGrenze(file: File) {
        if (!editingLs) return;
        await leistellenApi.importBoundary(editingLs.id, file);
        editingLs = await leistellenApi.get(editingLs.id);
        editingGeo = (editingLs.geometry_geojson as GeoJSON.Geometry) ?? null;
        areaSel = null;
        areaPickerKey++;
        await loadLeitstellen();
    }

    async function saveLs() {
        if (!lsForm.name.trim() || !lsForm.anrufgruppe.trim() || lsSpeichert) return;
        lsSpeichert = true;
        lsDialogFehler = '';
        try {
            const payload = { ...bereinigt(lsForm), district_codes: areaSel && !areaSel.entfernen ? areaSel.districtCodes : undefined };
            const saved = editingLs
                ? await leistellenApi.update(editingLs.id, payload)
                : await leistellenApi.create(payload);
            if (areaSel?.boundaryFile) {
                await leistellenApi.importBoundary(saved.id, areaSel.boundaryFile);
            }
            if (areaSel?.entfernen) {
                await leistellenApi.removeBoundary(saved.id);
            }
            showLsModal = false;
            await loadLeitstellen();
        } catch (e: unknown) {
            lsDialogFehler = e instanceof Error ? e.message : 'Fehler beim Speichern';
        } finally {
            lsSpeichert = false;
        }
    }

    async function approveLs(ls: Leitstelle) {
        if (ls.basis_id && !confirm(
            `Änderung von ${ls.proposed_by_org_name ?? 'der Organisation'} in „${ls.basis_name ?? ls.name}" übernehmen? ` +
            'Sie gilt danach für alle Organisationen; der Vorschlag selbst entfällt.'
        )) return;
        try {
            await leistellenApi.approve(ls.id);
            await loadLeitstellen();
        } catch (e: unknown) {
            lsError = e instanceof Error ? e.message : 'Fehler bei der Freigabe';
        }
    }

    async function rejectLs(ls: Leitstelle) {
        const note = prompt(`Vorschlag „${ls.name}" ablehnen. Optionaler Grund (für die Organisation sichtbar):`);
        if (note === null) return;
        try {
            await leistellenApi.reject(ls.id, note || undefined);
            await loadLeitstellen();
        } catch (e: unknown) {
            lsError = e instanceof Error ? e.message : 'Fehler beim Ablehnen';
        }
    }

    async function deleteLs(ls: Leitstelle) {
        if (!confirm(`${ls.name} wirklich löschen?`)) return;
        try {
            await leistellenApi.delete(ls.id);
            await loadLeitstellen();
        } catch { lsError = 'Leitstelle konnte nicht gelöscht werden'; }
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
        if (activeTab !== 'branding') {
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
            const data = await brandingApi.get();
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
            const result = await brandingApi.update(brandingForm);
            brandingStore.set(normalizeBranding(result));
            applyBranding(result);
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

    function resetBrandingDefaults() {
        brandingForm = {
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
        };
        logoMainPreview = null;
        logoHorizPreview = null;
    }

    function onAdminLogoMainChange(e: Event) {
        const file = (e.target as HTMLInputElement).files?.[0];
        if (!file) return;
        logoMainPreview = URL.createObjectURL(file);
        brandingApi.uploadLogo('main', file)
            .then(result => { brandingStore.set(normalizeBranding(result)); applyBranding(result); })
            .catch(() => { brandingError = 'Logo-Upload fehlgeschlagen'; });
    }

    function onAdminLogoHorizChange(e: Event) {
        const file = (e.target as HTMLInputElement).files?.[0];
        if (!file) return;
        logoHorizPreview = URL.createObjectURL(file);
        brandingApi.uploadLogo('horizontal', file)
            .then(result => { brandingStore.set(normalizeBranding(result)); applyBranding(result); })
            .catch(() => { brandingError = 'Logo-Upload fehlgeschlagen'; });
    }

    // ── MCP ──────────────────────────────────────────────────────────────
    let mcpStatus = $state<McpStatus | null>(null);
    let mcpToggleSaving = $state(false);
    let mcpProxyRepairing = $state(false);

    /**
     * Die MCP-Pfade im Reverse Proxy herstellen.
     *
     * Der Schalter allein reicht nicht: er mountet die Routen im Backend, ans
     * Weiterleiten kommt er nicht heran. Fehlt das, zeigt das Portal „An" und
     * von außen ist trotzdem nichts erreichbar — deshalb dieser Knopf, statt
     * dass jemand sich dafür per SSH auf den Server schalten muss.
     */
    async function repairMcpProxy() {
        mcpProxyRepairing = true;
        mcpToggleError = '';
        mcpToggleSuccess = '';
        try {
            mcpStatus = await mcpAdminApi.repairProxy();
            // Der Text kommt vom Backend, nicht von hier: eine Reparatur kann
            // gelingen, ohne dauerhaft zu sein (Routen geladen, Konfiguration
            // nicht hinterlegt). Ein festverdrahtetes „jetzt erledigt" wäre in
            // genau dem Fall falsch. Bleibt dann auch stehen — der Satz will
            // gelesen werden.
            mcpToggleSuccess =
                mcpStatus.proxy_repair_note ??
                'Der Reverse Proxy leitet die MCP-Pfade jetzt ans Backend.';
            if (!mcpStatus.proxy_repairable) {
                setTimeout(() => { mcpToggleSuccess = ''; }, 6000);
            }
        } catch (e) {
            mcpToggleError = e instanceof Error ? e.message : 'Reparatur fehlgeschlagen';
        } finally {
            mcpProxyRepairing = false;
        }
    }
    let mcpToggleError = $state('');
    let mcpToggleSuccess = $state('');

    /**
     * Die KI-Schnittstelle ein- oder ausschalten.
     *
     * Wirkt ohne Neustart und vollständig: ausgeschaltet sind die Routen weg,
     * nicht nur mit 404 bedeckt. Was das Ausschalten *nicht* tut, steht neben
     * dem Knopf — bereits ausgestellte Tokens bleiben Tokens, sie laufen nur
     * ins Leere.
     */
    async function toggleMcp() {
        if (!mcpStatus) return;
        mcpToggleSaving = true;
        mcpToggleError = '';
        mcpToggleSuccess = '';
        try {
            mcpStatus = await mcpAdminApi.setEnabled(!mcpStatus.enabled);
            mcpToggleSuccess = mcpStatus.enabled
                ? 'KI-Schnittstelle aktiviert — /mcp ist jetzt erreichbar.'
                : 'KI-Schnittstelle deaktiviert — /mcp existiert nicht mehr.';
            setTimeout(() => { mcpToggleSuccess = ''; }, 5000);
        } catch (e) {
            mcpToggleError = e instanceof Error ? e.message : 'Fehler beim Speichern';
        } finally {
            mcpToggleSaving = false;
        }
    }
    /**
     * Ausweis per Metadatendokument (CIMD) erlauben oder verbieten.
     *
     * Eigener Schalter und nicht Teil von `toggleMcp`, weil es eine andere
     * Frage ist: nicht ob es die Schnittstelle gibt, sondern ob diese Instanz
     * beim Verbinden eine fremde Adresse abruft. Wer das nicht will, kann
     * die Schnittstelle trotzdem betreiben — dann eben mit DCR.
     */
    async function toggleMcpCimd() {
        if (!mcpStatus) return;
        mcpCimdSaving = true;
        mcpToggleError = '';
        mcpToggleSuccess = '';
        try {
            mcpStatus = await mcpAdminApi.setAllowCimd(!mcpStatus.allow_cimd);
            mcpToggleSuccess = mcpStatus.allow_cimd
                ? 'Ausweis per Metadatendokument erlaubt — ChatGPT bevorzugt diesen Weg.'
                : 'Ausweis per Metadatendokument abgeschaltet — es bleibt bei der Selbstregistrierung.';
            setTimeout(() => { mcpToggleSuccess = ''; }, 5000);
        } catch (e) {
            mcpToggleError = e instanceof Error ? e.message : 'Fehler beim Speichern';
        } finally {
            mcpCimdSaving = false;
        }
    }
    let mcpCimdSaving = $state(false);
    let mcpClients = $state<McpClient[]>([]);
    let mcpConnections = $state<McpConnection[]>([]);
    let mcpError = $state('');
    let mcpLoading = $state(false);
    let mcpBusy = $state('');
    let mcpUrlCopied = $state(false);
    let mcpCleanupNote = $state('');

    // Alle Organisationen mit ihrem KI-Zugriff. Nur zum Ansehen — einstellen
    // kann es allein der Admin der Organisation.
    let mcpOrgs = $state<McpOrgPolicy[]>([]);
    // Abgeschaltete Organisationen sind auf einer großen Instanz die Mehrheit
    // und verdrängen die interessanten Zeilen. Eingeklappt, aber vorhanden:
    // „warum kommt die Anbindung bei denen nicht zustande?" ist die häufigere
    // Frage, und die Antwort ist genau diese Zeile.
    let mcpZeigeAlleOrgs = $state(false);
    const mcpSichtbareOrgs = $derived(
        mcpZeigeAlleOrgs ? mcpOrgs : mcpOrgs.filter((o) => o.enabled)
    );

    async function loadMcp() {
        mcpLoading = true;
        mcpError = '';
        try {
            const [status, clients, connections, orgs] = await Promise.all([
                mcpAdminApi.status(),
                mcpAdminApi.listClients(),
                mcpAdminApi.listConnections(),
                mcpAdminApi.listOrganizations(),
            ]);
            mcpStatus = status;
            mcpClients = clients;
            mcpConnections = connections;
            mcpOrgs = orgs;
        } catch (e) {
            mcpError = e instanceof Error ? e.message : 'MCP-Daten konnten nicht geladen werden.';
        } finally {
            mcpLoading = false;
        }
    }

    // ── Pläne je Organisation (Hosting-Pakete) ─────────────────────────────
    // Regeln und Begründung: backend/app/services/org_plan.py. Grenzen sind
    // weich (nur Hinweis), nach Ablauf + Kulanz ist die Organisation lesend.
    let planRows = $state<AdminOrgPlanRow[]>([]);
    let planCatalog = $state<OrgPlanCatalogEntry[]>([]);
    let planLoading = $state(false);
    let planError = $state('');
    let planSaving = $state(false);
    let planEdit = $state<{
        orgId: string;
        name: string;
        plan: string;
        maxVehicles: string;
        maxPlanners: string;
        maxTrackers: string;
        validUntil: string;
        note: string;
    } | null>(null);

    async function loadPlans() {
        planLoading = true;
        planError = '';
        try {
            [planCatalog, planRows] = await Promise.all([
                orgPlanAdminApi.catalog(),
                orgPlanAdminApi.list(),
            ]);
        } catch (e) {
            planError = e instanceof Error ? e.message : 'Pläne konnten nicht geladen werden.';
        } finally {
            planLoading = false;
        }
    }

    function planZahl(n: number | null): string {
        return n === null ? '' : String(n);
    }

    function planKatalogUebernehmen(key: string) {
        if (!planEdit) return;
        const k = planCatalog.find((c) => c.plan === key);
        planEdit.plan = key;
        if (k) {
            planEdit.maxVehicles = planZahl(k.max_vehicles);
            planEdit.maxPlanners = planZahl(k.max_planners);
            planEdit.maxTrackers = planZahl(k.max_trackers);
            // Leer lassen: das Backend setzt die Laufzeit aus dem Katalog.
            if (k.laufzeit_tage) planEdit.validUntil = '';
        }
    }

    function planBearbeiten(row: AdminOrgPlanRow) {
        planEdit = {
            orgId: row.organization_id,
            name: row.organization_name,
            plan: row.plan ?? '',
            maxVehicles: planZahl(row.max_vehicles),
            maxPlanners: planZahl(row.max_planners),
            maxTrackers: planZahl(row.max_trackers),
            validUntil: row.valid_until ?? '',
            note: row.note ?? '',
        };
        if (!row.plan) planKatalogUebernehmen(planCatalog[0]?.plan ?? 'hosting_s');
    }

    /** Leeres Feld = unbegrenzt (null), sonst die Zahl. */
    function planGrenze(text: string): number | null {
        const t = text.trim();
        return t === '' ? null : Math.max(0, Math.floor(Number(t)));
    }

    async function planSpeichern() {
        if (!planEdit) return;
        planSaving = true;
        planError = '';
        const k = planCatalog.find((c) => c.plan === planEdit!.plan);
        const data: Parameters<typeof orgPlanAdminApi.set>[1] = {
            plan: planEdit.plan,
            max_vehicles: planGrenze(planEdit.maxVehicles),
            max_planners: planGrenze(planEdit.maxPlanners),
            max_trackers: planGrenze(planEdit.maxTrackers),
            note: planEdit.note.trim() || null,
        };
        // Ohne Datum bei einem Paket mit Laufzeit rechnet das Backend sie aus;
        // sonst heißt leer: bis auf Weiteres.
        if (planEdit.validUntil || !k?.laufzeit_tage) data.valid_until = planEdit.validUntil || null;
        try {
            await orgPlanAdminApi.set(planEdit.orgId, data);
            planEdit = null;
            await loadPlans();
        } catch (e) {
            planError = e instanceof Error ? e.message : 'Plan konnte nicht gespeichert werden.';
        } finally {
            planSaving = false;
        }
    }

    async function planEntfernen(row: AdminOrgPlanRow) {
        if (!confirm(`Plan für „${row.organization_name}“ entfernen? Die Organisation läuft danach ohne Grenzen weiter.`)) return;
        planError = '';
        try {
            await orgPlanAdminApi.remove(row.organization_id);
            await loadPlans();
        } catch (e) {
            planError = e instanceof Error ? e.message : 'Plan konnte nicht entfernt werden.';
        }
    }

    const VERTRAG_LABEL: Record<string, string> = {
        free: 'Kostenlos (Self-hosted)',
        wartung_basis: 'Wartung Basis',
        wartung_plus: 'Wartung Plus',
        hosting: 'Hosting (Betreiberinstanz)',
        individuell: 'Individuell',
        legacy: 'Altschlüssel',
    };

    async function copyMcpUrl() {
        if (!mcpStatus) return;
        try {
            await navigator.clipboard.writeText(mcpStatus.connection_url);
            mcpUrlCopied = true;
            setTimeout(() => (mcpUrlCopied = false), 2000);
        } catch {
            mcpError = 'Die Adresse konnte nicht in die Zwischenablage kopiert werden.';
        }
    }

    async function disconnectMcp(conn: McpConnection) {
        const wer = conn.user_email ?? 'diesem Benutzer';
        if (!confirm(
            `Verbindung von „${conn.client_name}" für ${wer} trennen?\n\n` +
            'Der Client verliert den Zugang sofort. Ein bereits ausgegebenes ' +
            `Zugriffstoken bleibt noch bis zu ${mcpStatus?.access_token_ttl_minutes ?? 15} Minuten gültig.`
        )) return;
        mcpBusy = conn.family_id;
        mcpError = '';
        try {
            await mcpAdminApi.disconnect(conn.family_id);
            await loadMcp();
        } catch (e) {
            mcpError = e instanceof Error ? e.message : 'Die Verbindung konnte nicht getrennt werden.';
        } finally {
            mcpBusy = '';
        }
    }

    const mcpVerwaiste = $derived(mcpClients.filter((c) => c.orphaned));

    async function cleanupMcpClients() {
        const anzahl = mcpVerwaiste.length;
        if (!anzahl) return;
        if (!confirm(
            `${anzahl} verwaiste ${anzahl === 1 ? 'Registrierung' : 'Registrierungen'} entfernen?\n\n` +
            'Betroffen ist nur, woran nichts mehr hängt: keine Verbindung, kein laufender ' +
            'Verbindungsversuch. Kein Zugang wird dadurch entzogen — eine Registrierung ist keiner.'
        )) return;
        mcpBusy = 'cleanup';
        mcpError = '';
        try {
            const { removed } = await mcpAdminApi.cleanupClients();
            await loadMcp();
            mcpCleanupNote = removed === 0
                ? 'Es war nichts zu entfernen.'
                : `${removed} ${removed === 1 ? 'Registrierung' : 'Registrierungen'} entfernt.`;
            setTimeout(() => (mcpCleanupNote = ''), 6000);
        } catch (e) {
            mcpError = e instanceof Error ? e.message : 'Die Registrierungen konnten nicht entfernt werden.';
        } finally {
            mcpBusy = '';
        }
    }

    async function revokeMcpClient(client: McpClient) {
        if (!confirm(
            `Client „${client.client_name}" sperren?\n\n` +
            `Alle ${client.active_connections} Verbindungen dieses Clients werden getrennt. ` +
            'Er kann sich danach nicht mehr neu autorisieren.'
        )) return;
        mcpBusy = client.client_id;
        mcpError = '';
        try {
            await mcpAdminApi.revokeClient(client.client_id);
            await loadMcp();
        } catch (e) {
            mcpError = e instanceof Error ? e.message : 'Der Client konnte nicht gesperrt werden.';
        } finally {
            mcpBusy = '';
        }
    }

    // Die Beschriftungen kommen absichtlich nicht vom Server: diese Tabelle
    // ist eine Übersicht, keine Einstellung. Wer einstellt, sieht die
    // ausführlichen Texte im Org-Adminbereich.
    const MCP_BEREICH_KURZ: Record<string, string> = {
        konvois: 'Konvois',
        fahrzeuge: 'Fahrzeuge',
        wegpunkte: 'Wegpunkte',
        routen: 'Routen',
        status: 'Status',
    };
    const MCP_SCOPE_KURZ: Record<string, string> = {
        'convoy:read': 'lesen',
        'fleet:status': 'Status melden',
        'convoy:write': 'schreiben',
    };

    function mcpListe(werte: string[], namen: Record<string, string>): string {
        if (werte.length === 0) return '—';
        return werte.map((w) => namen[w] ?? w).join(', ');
    }

    function mcpDatum(iso: string | null): string {
        if (!iso) return '—';
        return new Date(iso).toLocaleString('de-DE', {
            dateStyle: 'short', timeStyle: 'short',
        });
    }
</script>

{#if authed}
<div class="admin-page">
    <div class="admin-header">
        <h1 class="saison-deko">Admin</h1>
        <div class="header-actions">
            {#if $saisonStore.saison}
                <button
                    class="saison-knopf"
                    onclick={() => saisonStore.umschalten()}
                    aria-pressed={$saisonStore.aktiv}
                    aria-label="Saison-Design {$saisonStore.saison.name} {$saisonStore.aktiv ? 'ausschalten' : 'einschalten'}"
                >{$saisonStore.saison.symbol}</button>
            {/if}
            <a href="/plan" class="back-link">← Plan</a>
            <button class="logout-btn" onclick={logout}>Abmelden</button>
        </div>
    </div>

    {#if funktionen?.hosting_hinweis}
        <div class="error-bar" role="alert" data-testid="hosting-hinweis">
            {#if funktionen.hosting_erlaubt}
                Hosting-Server: {funktionen.hosting_hinweis}. Der Betrieb läuft weiter — bitte die Lizenz verlängern.
            {:else}
                <code>INSTANCE_MODE=hosting</code> ist gesetzt, die Instanz läuft aber als selbst gehostet:
                {funktionen.hosting_hinweis}. Hosting braucht eine an diese Instanz gebundene Lizenz mit dem Modul
                <code>hosting</code> (System → Lizenz).
            {/if}
        </div>
    {/if}

    <TabLeiste aktiv={activeTab}>
        <button class="tab" class:active={activeTab === 'benutzer'} onclick={() => waehleReiter('benutzer')}>Benutzer</button>
        <button class="tab" class:active={activeTab === 'organisationen'} onclick={() => waehleReiter('organisationen')}>Organisationen</button>
        {#if zeigePlaene}
            <button class="tab" class:active={activeTab === 'plaene'} onclick={() => waehleReiter('plaene')}>Pläne</button>
        {/if}
        <button class="tab" class:active={activeTab === 'api-keys'} onclick={() => waehleReiter('api-keys')}>API-Keys</button>
        <button class="tab" class:active={activeTab === 'mcp'} onclick={() => waehleReiter('mcp')}>MCP</button>
        <button class="tab" class:active={activeTab === 'meldungen'} onclick={() => waehleReiter('meldungen')}>
            Meldungen
            {#if feedbackStats && feedbackStats.offen > 0}<span class="tab-zaehler">{feedbackStats.offen}</span>{/if}
        </button>
        <button class="tab" class:active={activeTab === 'leitstellen'} onclick={() => waehleReiter('leitstellen')}>Leitstellen</button>
        <button class="tab" class:active={activeTab === 'rastplaetze'} onclick={() => waehleReiter('rastplaetze')}>Rastplätze</button>
        <button class="tab" class:active={activeTab === 'branding'} onclick={() => waehleReiter('branding')}>Branding</button>
        <button class="tab" class:active={activeTab === 'demo'} onclick={() => waehleReiter('demo')}>Demo</button>
        <button class="tab" class:active={activeTab === 'uebersicht'} onclick={() => waehleReiter('uebersicht')}>Systemübersicht</button>
        <button class="tab" class:active={activeTab === 'system'} onclick={() => waehleReiter('system')}
            aria-label={systemHinweis ? `System – ${systemHinweis.text}` : undefined}
            title={systemHinweis?.text}
        >
            System
            {#if systemHinweis}<span class="tab-hinweis {systemHinweis.klasse}" data-testid="system-hinweis">{systemHinweis.zeichen}</span>{/if}
        </button>
    </TabLeiste>

    <!-- ── Benutzer ── -->
    {#if activeTab === 'benutzer'}
        {#if error}
            <div class="error-bar">{error} <button onclick={() => (error = '')}>✕</button></div>
        {/if}

        <div class="section">
            <div class="section-header">
                <strong>Benutzer ({users.length - demoUserCount}{demoUserCount > 0 ? ` + ${demoUserCount} Demo` : ''})</strong>
                <button class="btn-small" onclick={toggleCreateForm}>+ Neu</button>
            </div>

            {#if showCreateForm}
                <form class="create-form" onsubmit={(e) => { e.preventDefault(); createUser(); }}>
                    <div class="name-input-row">
                        <input placeholder="Vorname" type="text" bind:value={newUser.first_name} autocomplete="off" />
                        <input placeholder="Nachname" type="text" bind:value={newUser.last_name} autocomplete="off" />
                    </div>
                    <input
                        id="neuer-benutzer-email"
                        placeholder="E-Mail *"
                        type="email"
                        bind:value={newUser.email}
                        required
                        aria-invalid={emailHinweis ? 'true' : undefined}
                        aria-describedby={emailHinweis ? 'neuer-benutzer-email-hinweis' : undefined}
                        oninput={() => (emailHinweis = null)}
                    />
                    {#if emailHinweis}
                        <EmailHinweis
                            id="neuer-benutzer-email-hinweis"
                            meldung={emailHinweis.message}
                            vorschlag={emailHinweis.vorschlag}
                            neinLabel="Nein, trotzdem anlegen"
                            onja={() => { newUser.email = emailHinweis?.vorschlag ?? newUser.email; anlageWiederholen(false); }}
                            onnein={() => anlageWiederholen(true)}
                        />
                    {/if}
                    <div class="org-input-row">
                        <select bind:value={newUser.org_id} class="org-select">
                            <option value="">Organisation (optional)…</option>
                            {#each createOrgs.filter(o => !o.is_demo) as o}
                                <option value={o.id}>{o.name} ({o.slug})</option>
                            {/each}
                        </select>
                        {#if newUser.org_id}
                            <select bind:value={newUser.org_role} class="role-select">
                                <option value="beobachter">Beobachter</option>
                                <option value="fahrer">Fahrer</option>
                                <option value="planer">Planer</option>
                                <option value="admin">Admin</option>
                            </select>
                        {/if}
                    </div>
                    <label class="checkbox-label">
                        <input type="checkbox" bind:checked={newUser.is_superadmin} />
                        Superadmin
                    </label>
                    <p class="hint create-pw-hint">
                        🔑 Das Passwort wird automatisch generiert. Mit „Anlegen &amp; Einladen" erhält
                        der Benutzer seine Zugangsdaten (inkl. Login-Link) per E-Mail.
                    </p>
                    <div class="create-actions">
                        <button type="submit">Anlegen</button>
                        <button
                            type="button"
                            class="btn-invite"
                            onclick={() => createAndEmailUser()}
                            disabled={createAndEmailWorking || !smtpConfig?.configured}
                            title={smtpConfig?.configured ? 'Anlegen & Zugangsdaten per E-Mail senden' : 'SMTP zuerst unter System → E-Mail konfigurieren'}
                        >
                            {createAndEmailWorking ? '…' : 'Anlegen & ✉ Einladen'}
                        </button>
                    </div>
                </form>
            {/if}

            {#if loading}
                <p class="hint">Lade…</p>
            {:else}
                <div class="user-filter">
                    <input
                        type="search"
                        placeholder="Suchen: Name, E-Mail, Organisation…"
                        aria-label="Benutzer suchen"
                        bind:value={userSuche}
                    />
                    <select bind:value={userOrgFilter} aria-label="Nach Organisation filtern">
                        <option value="">Alle Organisationen</option>
                        {#each userFilterOrgs as o}
                            <option value={o.id}>{o.name}</option>
                        {/each}
                    </select>
                    {#if userFilterAktiv}
                        <span class="hint">{sortedUsers.length} von {users.length}</span>
                        <button class="btn-small" onclick={() => { userSuche = ''; userOrgFilter = ''; }}>Zurücksetzen</button>
                    {/if}
                </div>
                <table class="user-table">
                    <thead>
                        <tr>
                            {#each USER_SPALTEN as sp}
                                <th aria-sort={userSort.spalte === sp.key ? (userSort.absteigend ? 'descending' : 'ascending') : 'none'}>
                                    <button class="sort-th" class:active={userSort.spalte === sp.key} onclick={() => (userSort = umschalten(userSort, sp.key))}>
                                        {sp.label}
                                        <span class="sort-arrow" aria-hidden="true">{userSort.spalte === sp.key ? (userSort.absteigend ? '▼' : '▲') : '↕'}</span>
                                    </button>
                                </th>
                            {/each}
                            <th></th>
                        </tr>
                    </thead>
                    <tbody>
                        {#if sortedUsers.length === 0}
                            <tr><td colspan="7" class="hint">Kein Benutzer passt zum Filter.</td></tr>
                        {/if}
                        {#each sortedUsers as user, i}
                            {#if user.is_demo && (i === 0 || !sortedUsers[i - 1].is_demo)}
                                <tr class="group-divider-row">
                                    <td colspan="7">▶ Demo-Sitzungen ({shownDemoCount}) — temporär, werden automatisch gelöscht</td>
                                </tr>
                            {/if}
                            <tr class:inactive={!user.is_active} class:demo-row={user.is_demo} use:kontextmenue={() => benutzerEintraege(user)}>
                                <td>
                                    {#if user.first_name || user.last_name}
                                        {[user.first_name, user.last_name].filter(Boolean).join(' ')}
                                    {:else}
                                        <span class="hint">—</span>
                                    {/if}
                                </td>
                                <td class="email-cell">{user.email}</td>
                                <td>
                                    <div class="orgs-cell">
                                        {#each orgsSortiert(user.orgs) as org}
                                            <span class="tag">{org.name} ({org.role})</span>
                                        {/each}
                                        {#if user.orgs.length === 0}
                                            <span class="hint">—</span>
                                        {/if}
                                    </div>
                                </td>
                                <td>
                                    <button class="toggle-btn" class:on={user.is_active} onclick={() => toggleActive(user)}>
                                        {user.is_active ? 'Aktiv' : 'Inaktiv'}
                                    </button>
                                </td>
                                <td>
                                    <button class="toggle-btn" class:on={user.is_superadmin} onclick={() => toggleSuperadmin(user)}>
                                        {user.is_superadmin ? 'Ja' : 'Nein'}
                                    </button>
                                </td>
                                <td>
                                    {#if user.mfa_enabled}
                                        <span class="mfa-on" title="MFA aktiv">Aktiv</span>
                                    {:else}
                                        <span class="hint">—</span>
                                    {/if}
                                </td>
                                <td class="actions-cell">
                                    <div>
                                        <button class="btn-small" onclick={() => openEditUser(user)} title="Bearbeiten">✎</button>
                                        {#if user.mfa_enabled}
                                            <button
                                                class="btn-small"
                                                onclick={() => resetUserMfa(user)}
                                                disabled={resettingMfaFor === user.id}
                                                title="MFA zurücksetzen — Benutzer kann sich danach wieder ohne MFA anmelden"
                                            >
                                                {resettingMfaFor === user.id ? '…' : '🔓'}
                                            </button>
                                        {/if}
                                        <button
                                            class="btn-small"
                                            onclick={() => resetUserPassword(user.id)}
                                            disabled={resettingPasswordFor === user.id}
                                            title="Neues Passwort generieren und anzeigen"
                                        >
                                            {resettingPasswordFor === user.id ? '…' : '🔑'}
                                        </button>
                                        <button
                                            class="btn-small"
                                            class:success-btn={sendPasswordResult[user.id] === 'ok'}
                                            class:danger={sendPasswordResult[user.id] === 'error'}
                                            onclick={() => sendUserPassword(user.id)}
                                            disabled={sendingPasswordFor === user.id || !smtpConfig?.configured}
                                            title={smtpConfig?.configured ? 'Neues Passwort generieren & per E-Mail senden' : 'SMTP zuerst unter Einstellungen konfigurieren'}
                                        >
                                            {sendingPasswordFor === user.id ? '…' : sendPasswordResult[user.id] === 'ok' ? '✓' : sendPasswordResult[user.id] === 'error' ? '✕' : '✉'}
                                        </button>
                                        <button class="btn-small danger" onclick={() => deleteUser(user)} title="Löschen">🗑</button>
                                    </div>
                                    {#if generatedPasswords[user.id]}
                                        <div class="generated-pw-box">
                                            <span class="generated-pw-label">Neues Passwort:</span>
                                            <code class="generated-pw">{generatedPasswords[user.id]}</code>
                                            <button
                                                class="btn-tiny"
                                                onclick={() => navigator.clipboard.writeText(generatedPasswords[user.id])}
                                                title="Kopieren"
                                            >📋</button>
                                            <button
                                                class="btn-tiny"
                                                onclick={() => clearGeneratedPassword(user.id)}
                                                title="Schließen"
                                            >✕</button>
                                        </div>
                                    {/if}
                                </td>
                            </tr>
                        {/each}
                    </tbody>
                </table>
            {/if}
        </div>
    {/if}

    <!-- ── Organisationen ── -->
    {#if activeTab === 'organisationen'}
        {#if orgsError}
            <div class="error-bar">{orgsError} <button onclick={() => (orgsError = '')}>✕</button></div>
        {/if}

        <div class="section">
            <div class="section-header">
                <strong>Organisationen ({orgs.length - demoOrgCount}{demoOrgCount > 0 ? ` + ${demoOrgCount} Demo` : ''})</strong>
                <div style="display:flex;gap:.4rem">
                    <button class="btn-small" onclick={() => { createOrgForm = { name: '', slug: '', slugManual: false }; createOrgError = ''; showCreateOrgModal = true; }}>+ Neu</button>
                    <button class="btn-small" onclick={loadOrgs}>↺</button>
                </div>
            </div>

            {#if modulKatalog && zeigeModule}
                <p class="hint" style="margin:-.25rem 0 .75rem">
                    <strong>Module</strong> schalten Sie je Organisation frei; ein gesperrtes Modul sieht der
                    Org-Admin als ausgegrauten Reiter, und das Backend lehnt es ab (Tracker schweigen,
                    Aktionsseiten sind nicht abrufbar). Gelöscht wird beim Sperren nichts. Neue
                    Organisationen bekommen auf dieser Instanz
                    {modulKatalog.standard ? 'alle Module' : 'zunächst keine Module'}
                    ({modulKatalog.betriebsart === 'hosting' ? 'Hosting-Server' : 'selbst gehostet'}).
                </p>
            {/if}
            {#if orgsLoading}
                <p class="hint">Lade…</p>
            {:else}
                <table class="user-table">
                    <thead>
                        <tr>
                            <th>Name</th>
                            <th>Code (Slug)</th>
                            <th>Inhaber</th>
                            <th>Mitglieder</th>
                            {#if zeigeModule}<th title="Klick schaltet ein Modul für diese Organisation frei oder sperrt es">Module</th>{/if}
                            {#if zeigeKartengebiet}<th title="Länder, in denen die Organisation planen darf">Kartengebiet</th>{/if}
                            <th></th>
                        </tr>
                    </thead>
                    <tbody>
                        {#each sortedOrgs as org, i}
                            {#if org.is_demo && (i === 0 || !sortedOrgs[i - 1].is_demo)}
                                <tr class="group-divider-row">
                                    <td colspan={5 + Number(zeigeModule) + Number(zeigeKartengebiet)}>▶ Demo-Sitzungen ({demoOrgCount}) — temporär, werden automatisch gelöscht</td>
                                </tr>
                            {/if}
                            <tr class:demo-row={org.is_demo} use:kontextmenue={() => orgEintraege(org)}>
                                <td>{org.name}</td>
                                <td><code>{org.slug}</code></td>
                                <td class="hint email-cell">{org.owner_email ?? '–'}</td>
                                <td>{org.member_count}</td>
                                {#if zeigeModule}<td class="module-cell">
                                    {#if org.is_demo}
                                        <span class="hint" title="Demo-Organisationen haben immer alle Module">alle</span>
                                    {:else if modulKatalog && orgModule[org.id]}
                                        {#each modulKatalog.module as m (m.modul)}
                                            <button
                                                class="modul-chip"
                                                class:an={orgModule[org.id][m.modul]}
                                                aria-pressed={orgModule[org.id][m.modul]}
                                                disabled={modulSpeichert === `${org.id}:${m.modul}`}
                                                title="{m.beschreibung} — {orgModule[org.id][m.modul] ? 'freigeschaltet, Klick sperrt' : 'gesperrt, Klick schaltet frei'}"
                                                onclick={() => modulUmschalten(org, m.modul)}
                                            >{orgModule[org.id][m.modul] ? '✓' : '🔒'} {m.label}</button>
                                        {/each}
                                    {/if}
                                </td>{/if}
                                {#if zeigeKartengebiet}<td class="module-cell" data-testid="kartengebiet-{org.slug}">
                                    {#if org.is_demo}
                                        <span class="hint" title="Demo-Organisationen planen in der ganzen Region">ganze Region</span>
                                    {:else}
                                        <button
                                            class="modul-chip an"
                                            title="Kartengebiet ändern"
                                            onclick={() => gebietOeffnen(org)}
                                        >🗺 {gebietText(kartengebiete[org.id])}</button>
                                        {#if kartengebiete[org.id] && !kartengebiete[org.id].entschieden}
                                            <span class="hint" title="Keine Entscheidung — es gilt der Standard dieser Instanz">(Standard)</span>
                                        {/if}
                                    {/if}
                                </td>{/if}
                                <td class="actions-cell">
                                    <div>
                                        <button class="btn-small" onclick={() => openEditOrgModal(org)} title="Inhaber ändern">✎</button>
                                        <button class="btn-small" onclick={() => exportOrg(org)} title="Alle Daten exportieren">⬇</button>
                                        <button class="btn-small danger" onclick={() => deleteOrg(org)} title="Löschen">🗑</button>
                                    </div>
                                </td>
                            </tr>
                        {/each}
                        {#if orgs.length === 0}
                            <tr><td colspan={5 + Number(zeigeModule) + Number(zeigeKartengebiet)} class="hint" style="text-align:center">Keine Organisationen vorhanden.</td></tr>
                        {/if}
                    </tbody>
                </table>
            {/if}
        </div>
    {/if}

    <!-- ── API-Keys ── -->
    {#if activeTab === 'plaene'}
        {#if planError}
            <div class="error-bar">{planError} <button onclick={() => (planError = '')}>✕</button></div>
        {/if}
        <div class="section">
            <div class="section-header">
                <strong>Pläne je Organisation</strong>
                <button class="btn-small" onclick={loadPlans}>↺</button>
            </div>
            <p class="hint" style="margin:-.25rem 0 .75rem">
                Für Organisationen, die Sie auf dieser Instanz betreiben (Hosting, Einsatz-Paket).
                <strong>Ohne Plan gibt es keine Grenzen</strong> — der Normalfall bei einer eigenen
                Installation. Grenzen sind weich: Mehr Fahrzeuge oder Planer als gebucht werden nicht
                abgewiesen, sondern hier und beim Org-Admin angezeigt. Nach dem Ablaufdatum laufen noch
                14 Tage Kulanz, danach ist die Organisation nur noch lesbar. Fahrer und Beobachter
                zählen nie.
            </p>

            {#if planLoading}
                <p class="hint">Lade…</p>
            {:else if planRows.length === 0}
                <p class="hint">Es gibt keine Organisationen.</p>
            {:else}
                <table class="user-table">
                    <thead>
                        <tr>
                            <th>Organisation</th>
                            <th>Plan</th>
                            <th>Fahrzeuge</th>
                            <th>Planer</th>
                            <th>Tracker</th>
                            <th>Gültig bis</th>
                            <th></th>
                        </tr>
                    </thead>
                    <tbody>
                        {#each planRows as row (row.organization_id)}
                            <tr>
                                <td>{row.organization_name} <span class="hint">({row.organization_slug})</span></td>
                                <td>
                                    {#if row.plan}
                                        {row.label}
                                    {:else}
                                        <span class="badge badge-muted">ohne</span>
                                    {/if}
                                </td>
                                <td>
                                    {row.vehicles}{#if row.max_vehicles !== null} / {row.max_vehicles}{/if}
                                    {#if row.vehicles_over}<span class="badge badge-warn">über</span>{/if}
                                </td>
                                <td>
                                    {row.planners}{#if row.max_planners !== null} / {row.max_planners}{/if}
                                    {#if row.planners_over}<span class="badge badge-warn">über</span>{/if}
                                </td>
                                <td>
                                    {row.trackers}{#if row.max_trackers !== null} / {row.max_trackers}{/if}
                                    {#if row.trackers_over}<span class="badge badge-warn">über</span>{/if}
                                </td>
                                <td>
                                    {#if row.valid_until}
                                        {row.valid_until}
                                        {#if row.locked}
                                            <span class="badge badge-warn" title="Nur noch lesbar">gesperrt</span>
                                        {:else if row.expired}
                                            <span class="badge badge-update" title="Kulanz bis {row.locked_from}">Kulanz</span>
                                        {/if}
                                    {:else if row.plan}
                                        <span class="hint">Vertrag</span>
                                    {/if}
                                </td>
                                <td style="white-space:nowrap">
                                    <button class="btn-small" onclick={() => planBearbeiten(row)}>{row.plan ? 'Ändern' : 'Plan setzen'}</button>
                                    {#if row.plan}
                                        <button class="btn-danger-small" onclick={() => planEntfernen(row)}>Entfernen</button>
                                    {/if}
                                </td>
                            </tr>
                        {/each}
                    </tbody>
                </table>
            {/if}

            {#if planEdit}
                <div class="section" style="margin-top:1rem">
                    <div class="section-header"><strong>Plan für {planEdit.name}</strong></div>
                    <div class="form-row" style="align-items:flex-end;flex-wrap:wrap;gap:.6rem">
                        <label>Paket
                            <select value={planEdit.plan} onchange={(e) => planKatalogUebernehmen((e.currentTarget as HTMLSelectElement).value)}>
                                {#each planCatalog as k (k.plan)}
                                    <option value={k.plan}>{k.label}</option>
                                {/each}
                            </select>
                        </label>
                        <label>Fahrzeuge (leer = ∞)
                            <input type="number" min="0" style="width:7rem" bind:value={planEdit.maxVehicles} />
                        </label>
                        <label>Planer (leer = ∞)
                            <input type="number" min="0" style="width:7rem" bind:value={planEdit.maxPlanners} />
                        </label>
                        <label>Tracker (leer = ∞)
                            <input type="number" min="0" style="width:7rem" bind:value={planEdit.maxTrackers} />
                        </label>
                        <label>Gültig bis (leer = Vertrag{planCatalog.find((k) => k.plan === planEdit?.plan)?.laufzeit_tage ? ' / Laufzeit' : ''})
                            <input type="date" bind:value={planEdit.validUntil} />
                        </label>
                        <label style="flex:1;min-width:180px">Notiz (nur für Sie)
                            <input type="text" bind:value={planEdit.note} placeholder="z. B. Angebot CP-2026-001" />
                        </label>
                        <button class="btn-primary" onclick={planSpeichern} disabled={planSaving || !planEdit.plan}>
                            {planSaving ? 'Speichere…' : 'Speichern'}
                        </button>
                        <button class="btn-small" onclick={() => (planEdit = null)}>Abbrechen</button>
                    </div>
                </div>
            {/if}
        </div>
    {/if}

    {#if activeTab === 'api-keys'}
        {#if apiKeysError}
            <div class="error-bar">{apiKeysError} <button onclick={() => (apiKeysError = '')}>✕</button></div>
        {/if}

        <div class="section">
            <div class="section-header">
                <strong>API-Keys</strong>
                <button class="btn-small" onclick={loadApiKeys} disabled={!apiKeyOrgId}>↺</button>
            </div>
            <p class="hint" style="margin:.2rem 0 .8rem">
                API-Keys erlauben Fremdsystemen den programmatischen Zugriff auf die Daten <em>einer</em>
                Organisation. Der Key wird per Header <code>X-API-Key</code> gesendet und besitzt die hier
                gewählte Rolle. Der Klartext wird nur einmal bei der Erstellung angezeigt.
            </p>

            <div class="form-row" style="margin-bottom:1rem">
                <label>Geltungsbereich
                    <select bind:value={apiKeyOrgId} onchange={onApiKeyOrgChange}>
                        {#each apiKeyOrgs as org}
                            <option value={org.id}>{org.name} ({org.slug})</option>
                        {/each}
                        <option value={SYSTEM_SCOPE}>⚙ System (instanzweit, nur lesen)</option>
                    </select>
                </label>
            </div>

            {#if systemScope}
                <p class="hint" style="margin:-.4rem 0 .8rem">
                    System-Keys gehören keiner Organisation. Sie öffnen ausschließlich die lesenden
                    Endpunkte der Systemübersicht unter <code>/api/admin/system/…</code> — gedacht für
                    Monitoring, das die Kennzahlen dauerhaft abholen soll, ohne dass ein Benutzer-Token
                    nach sieben Tagen abläuft. Auf Kolonnen, Fahrzeuge oder andere Organisationsdaten
                    haben sie keinen Zugriff.
                </p>
            {/if}

            {#if createdApiKey}
                <div class="key-reveal">
                    <strong>Neuer API-Key — jetzt kopieren, er wird nur einmal angezeigt:</strong>
                    <div class="key-reveal-row">
                        <code>{createdApiKey.key}</code>
                        <button class="btn-small" onclick={() => copyApiKey(createdApiKey!.key)}>Kopieren</button>
                        <button class="btn-small" onclick={() => (createdApiKey = null)}>Schließen</button>
                    </div>
                </div>
            {/if}

            {#if apiKeyOrgId}
                <div class="form-row" style="align-items:flex-end;flex-wrap:wrap;gap:.6rem">
                    <label style="flex:1;min-width:180px">Name / Verwendungszweck
                        <input type="text" bind:value={newApiKeyForm.name} placeholder={systemScope ? 'z. B. Monitoring Uptime Kuma' : 'z. B. Leitstellen-Anbindung'} />
                    </label>
                    {#if !systemScope}
                        <label>Rolle
                            <select bind:value={newApiKeyForm.role}>
                                <option value="beobachter">Beobachter (nur lesen)</option>
                                <option value="fahrer">Fahrer</option>
                                <option value="planer">Planer (schreiben)</option>
                                <option value="admin">Admin (voll)</option>
                            </select>
                        </label>
                    {/if}
                    <label>Ablauf (optional)
                        <input type="date" bind:value={newApiKeyForm.expires_at} />
                    </label>
                    <button class="btn-primary" onclick={createApiKey} disabled={creatingApiKey || !newApiKeyForm.name.trim()}>
                        {creatingApiKey ? 'Erstelle…' : '+ Key erstellen'}
                    </button>
                </div>

                {#if apiKeysLoading}
                    <p class="hint">Lade…</p>
                {:else}
                    <table class="user-table">
                        <thead>
                            <tr>
                                <th>Name</th>
                                <th>Key</th>
                                <th>Rolle</th>
                                <th>Erstellt</th>
                                <th>Zuletzt genutzt</th>
                                <th>Ablauf</th>
                                <th>Status</th>
                                <th></th>
                            </tr>
                        </thead>
                        <tbody>
                            {#each apiKeys as key}
                                <tr style:opacity={key.revoked ? 0.5 : 1} use:kontextmenue={() => [
                                    { titel: key.name },
                                    kopieren('Präfix kopieren', `cvp_${key.prefix}`),
                                    TRENNER,
                                    !key.revoked && { label: 'Widerrufen', icon: '🗑', gefahr: true, aktion: () => revokeApiKey(key) },
                                ]}>
                                    <td>{key.name}</td>
                                    <td><code>cvp_{key.prefix}…</code></td>
                                    <td>{key.scope === 'system' ? 'System (nur lesen)' : key.role}</td>
                                    <td class="hint">{fmtDate(key.created_at)}</td>
                                    <td class="hint">{fmtDate(key.last_used_at)}</td>
                                    <td class="hint">{fmtDate(key.expires_at)}</td>
                                    <td>{key.revoked ? '⛔ widerrufen' : '✓ aktiv'}</td>
                                    <td class="actions-cell">
                                        {#if !key.revoked}
                                            <div><button class="btn-small danger" onclick={() => revokeApiKey(key)} title="Widerrufen">🗑</button></div>
                                        {/if}
                                    </td>
                                </tr>
                            {/each}
                            {#if apiKeys.length === 0}
                                <tr><td colspan="8" class="hint" style="text-align:center">
                                    {systemScope ? 'Noch keine System-Keys.' : 'Noch keine API-Keys für diese Organisation.'}
                                </td></tr>
                            {/if}
                        </tbody>
                    </table>
                {/if}
            {:else}
                <p class="hint">Keine Organisationen vorhanden — zuerst eine Organisation anlegen.</p>
            {/if}
        </div>
    {/if}

    <!-- ── Leitstellen ── -->
    {#if activeTab === 'mcp'}
        {#if mcpError}
            <div class="error-bar">{mcpError} <button onclick={() => (mcpError = '')}>✕</button></div>
        {/if}

        <div class="section" use:klappbar={'mcp-schalter'}>
            <div class="section-header">
                <strong>KI-Schnittstelle (MCP)</strong>
                <button class="btn-small" onclick={loadMcp} disabled={mcpLoading} title="Aktualisieren">⟳</button>
            </div>
            <p class="hint" style="margin:.2rem 0 .8rem">
                Über den Model-Context-Protocol-Server können KI-Programme wie Claude Desktop
                oder Claude Code nach einer ausdrücklichen Zustimmung auf die Fachdaten
                <em>einer</em> Organisation zugreifen. Gelöscht werden kann über die
                Schnittstelle nichts.
            </p>

            {#if mcpStatus}
                <div class="kpi-grid">
                    <div class="kpi">
                        <span class="kpi-value">{mcpStatus.enabled ? 'An' : 'Aus'}</span>
                        <span class="kpi-label">Schnittstelle</span>
                        <span class="kpi-sub">
                            {#if mcpStatus.enabled}
                                erreichbar unter /mcp
                            {:else}
                                MCP_ENABLED=true setzen und neu starten
                            {/if}
                        </span>
                    </div>
                    <div class="kpi">
                        <span class="kpi-value">{mcpStatus.registered_clients}</span>
                        <span class="kpi-label">Registrierte Clients</span>
                        <span class="kpi-sub">
                            {mcpStatus.allow_dcr ? 'Selbstregistrierung erlaubt' : 'Selbstregistrierung aus'}
                        </span>
                    </div>
                    <div class="kpi">
                        <span class="kpi-value">{mcpStatus.active_connections}</span>
                        <span class="kpi-label">Aktive Verbindungen</span>
                        <span class="kpi-sub">je erteilter Zustimmung eine</span>
                    </div>
                    <div class="kpi">
                        <span class="kpi-value">
                            {mcpStatus.organizations_enabled} / {mcpStatus.organizations_total}
                        </span>
                        <span class="kpi-label">Organisationen mit Zugriff</span>
                        <span class="kpi-sub">standardmäßig aus, der Org-Admin schaltet frei</span>
                    </div>
                    <div class="kpi">
                        <span class="kpi-value">{mcpStatus.access_token_ttl_minutes} min</span>
                        <span class="kpi-label">Zugriffstoken gültig</span>
                        <span class="kpi-sub">so lange wirkt ein Widerruf verzögert</span>
                    </div>
                </div>

                {#if !mcpStatus.enabled}
                    <p class="hint" style="margin:.8rem 0 0">
                        Die Schnittstelle ist abgeschaltet — es existieren weder <code>/mcp</code>
                        noch die Discovery-Dokumente. Sie wird über die Umgebungsvariable
                        <code>MCP_ENABLED=true</code> eingeschaltet und erfordert einen Neustart
                        des Backends. Das ist Absicht: solange sie aus ist, gibt es keinen
                        Endpunkt, der versehentlich offenstehen könnte.
                    </p>
                {:else}
                    <div class="form-row" style="margin:.8rem 0 0; align-items:flex-end">
                        <label style="flex:1">Adresse für den Client
                            <input type="text" readonly value={mcpStatus.connection_url} />
                        </label>
                        <button class="btn-small" onclick={copyMcpUrl}>
                            {mcpUrlCopied ? '✓ Kopiert' : 'Kopieren'}
                        </button>
                    </div>
                    <p class="hint" style="margin:.4rem 0 0">
                        Diese Adresse im KI-Programm als <em>Remote-MCP-Server</em> eintragen.
                        Das Programm führt dann durch die Anmeldung; erst nach der Zustimmung
                        eines Benutzers entsteht ein Zugang, und zwar nur für die dabei
                        gewählte Organisation mit dessen Rolle.
                    </p>
                {/if}
            {:else if mcpLoading}
                <p class="hint">Wird geladen …</p>
            {/if}
        </div>

        <!-- ── Organisationen und ihr KI-Zugriff ── -->
        <div class="section" use:klappbar={'mcp-organisationen'}>
            <div class="section-header">
                <strong>
                    Organisationen mit KI-Zugriff
                    ({mcpOrgs.filter((o) => o.enabled).length} von {mcpOrgs.length})
                </strong>
                {#if mcpOrgs.some((o) => !o.enabled)}
                    <button class="btn-small" onclick={() => (mcpZeigeAlleOrgs = !mcpZeigeAlleOrgs)}>
                        {mcpZeigeAlleOrgs ? 'Nur freigegebene' : 'Alle anzeigen'}
                    </button>
                {/if}
            </div>
            <p class="hint" style="margin:-.25rem 0 .75rem">
                Ob eine Organisation über die Schnittstelle erreichbar ist, entscheidet ihr
                eigener Admin — im Org-Adminbereich unter „KI-Zugriff“, und standardmäßig ist
                das aus. Diese Übersicht ist deshalb <strong>nur zum Ansehen</strong>: Sie
                betreiben die Instanz, über die Einsatzdaten einer Organisation entscheidet
                sie selbst.
            </p>

            {#if mcpOrgs.length === 0}
                <p class="hint">Es gibt keine Organisationen.</p>
            {:else}
                <table class="user-table">
                    <thead>
                        <tr>
                            <th>Organisation</th>
                            <th>KI-Zugriff</th>
                            <th>Bereiche</th>
                            <th>Rechte</th>
                            <th>Verbindungen</th>
                            <th>Geändert</th>
                        </tr>
                    </thead>
                    <tbody>
                        {#each mcpSichtbareOrgs as org (org.organization_id)}
                            <tr>
                                <td>
                                    {org.name}
                                    {#if org.is_demo}
                                        <span class="badge badge-muted" title="Demo-Organisation, wird nach Ablauf gelöscht">Demo</span>
                                    {/if}
                                </td>
                                <td>
                                    {#if org.enabled}
                                        <span class="badge badge-ok">frei</span>
                                    {:else}
                                        <span class="badge badge-muted">aus</span>
                                        {#if !org.konfiguriert}
                                            <span class="hint" title="Es wurde nie etwas eingestellt — der Standard gilt">(Standard)</span>
                                        {/if}
                                    {/if}
                                </td>
                                <td class="hint">{mcpListe(org.bereiche, MCP_BEREICH_KURZ)}</td>
                                <td class="hint">{mcpListe(org.scopes, MCP_SCOPE_KURZ)}</td>
                                <td>
                                    {org.active_connections}
                                    {#if org.active_connections > 0 && !org.enabled}
                                        <span class="badge badge-update" title="Die Verbindungen bestehen noch, laufen aber ins Leere">ruht</span>
                                    {/if}
                                </td>
                                <td class="hint">{mcpDatum(org.updated_at)}</td>
                            </tr>
                        {/each}
                        {#if mcpSichtbareOrgs.length === 0}
                            <tr>
                                <td colspan="6" class="hint" style="text-align:center">
                                    Keine Organisation hat den KI-Zugriff freigegeben.
                                </td>
                            </tr>
                        {/if}
                    </tbody>
                </table>
            {/if}
        </div>

        <!-- ── Aktive Verbindungen ── -->
        <div class="section" use:klappbar={'mcp-verbindungen'}>
            <div class="section-header"><strong>Aktive Verbindungen</strong></div>
            {#if mcpConnections.length === 0}
                <p class="hint">Derzeit ist keine Verbindung erteilt.</p>
            {:else}
                <table class="user-table">
                    <thead>
                            <tr>
                                <th>Programm</th>
                                <th>Benutzer</th>
                                <th>Organisation</th>
                                <th>Rechte</th>
                                <th>Zuletzt genutzt</th>
                                <th></th>
                            </tr>
                    </thead>
                    <tbody>
                            {#each mcpConnections as conn (conn.family_id)}
                                <tr>
                                    <td>
                                        {conn.client_name}
                                        <span class="badge badge-warn" title="Diesen Namen hat sich das Programm bei der Registrierung selbst gegeben">ungeprüft</span>
                                    </td>
                                    <td>{conn.user_email ?? '—'}</td>
                                    <td>{conn.organization_name ?? '—'}</td>
                                    <td><code>{conn.scopes.join(' ')}</code></td>
                                    <td>{mcpDatum(conn.last_used_at ?? conn.created_at)}</td>
                                    <td>
                                        <button
                                            class="btn-small danger"
                                            onclick={() => disconnectMcp(conn)}
                                            disabled={mcpBusy === conn.family_id}
                                        >
                                            {mcpBusy === conn.family_id ? '…' : 'Trennen'}
                                        </button>
                                    </td>
                                </tr>
                            {/each}
                    </tbody>
                </table>
            {/if}
        </div>

        <!-- ── Registrierte Clients ── -->
        <div class="section" use:klappbar={'mcp-programme'}>
            <div class="section-header">
                <strong>Registrierte Programme</strong>
                {#if mcpVerwaiste.length > 0}
                    <button
                        class="btn-small"
                        onclick={cleanupMcpClients}
                        disabled={mcpBusy === 'cleanup'}
                        title="Registrierungen ohne Verbindung und ohne laufenden Verbindungsversuch löschen"
                    >
                        {mcpBusy === 'cleanup' ? '…' : `${mcpVerwaiste.length} verwaiste entfernen`}
                    </button>
                {/if}
            </div>
            <p class="hint" style="margin:.2rem 0 .8rem">
                Bei aktivierter Selbstregistrierung kann sich jedes Programm eintragen, das die
                Instanz erreicht — der angegebene Name ist deshalb <strong>ungeprüft</strong>.
                Überprüft wird allein die Zieladresse, an die der Autorisierungscode geht.
                Eine Registrierung allein verschafft keinen Zugriff; dafür braucht es die
                Zustimmung eines angemeldeten Benutzers.
            </p>
            {#if mcpClients.length > 0}
                <p class="hint" style="margin:0 0 .8rem">
                    Weil <em>jeder</em> Verbindungsversuch eine Zeile anlegt, auch der abgebrochene,
                    bleiben Karteileichen zurück. Als <strong>verwaist</strong> gilt eine Zeile, an
                    der nichts mehr hängt: keine Verbindung, kein laufender Verbindungsversuch. Sie
                    verschwinden ohnehin von selbst — der Knopf nimmt das vorweg.
                </p>
            {/if}
            {#if mcpCleanupNote}
                <p class="hint" style="margin:0 0 .8rem">{mcpCleanupNote}</p>
            {/if}
            {#if mcpClients.length === 0}
                <p class="hint">Es hat sich noch kein Programm registriert.</p>
            {:else}
                <table class="user-table">
                    <thead>
                            <tr>
                                <th>Name (ungeprüft)</th>
                                <th>Zieladresse (geprüft)</th>
                                <th>Registriert</th>
                                <th>Verbindungen</th>
                                <th></th>
                            </tr>
                    </thead>
                    <tbody>
                            {#each mcpClients as client (client.client_id)}
                                <tr style:opacity={client.revoked ? 0.5 : 1}>
                                    <td>
                                        {client.client_name}
                                        {#if client.revoked}<span class="badge badge-warn">gesperrt</span>{/if}
                                        {#if client.orphaned}<span class="badge badge-muted" title="Trägt weder Verbindung noch laufenden Verbindungsversuch — wird beim Aufräumen entfernt">verwaist</span>{/if}
                                    </td>
                                    <td><code>{client.redirect_uris.join(', ')}</code></td>
                                    <td>{mcpDatum(client.created_at)}</td>
                                    <td>{client.active_connections}</td>
                                    <td>
                                        {#if !client.revoked}
                                            <button
                                                class="btn-small danger"
                                                onclick={() => revokeMcpClient(client)}
                                                disabled={mcpBusy === client.client_id}
                                            >
                                                {mcpBusy === client.client_id ? '…' : 'Sperren'}
                                            </button>
                                        {/if}
                                    </td>
                                </tr>
                            {/each}
                    </tbody>
                </table>
            {/if}
        </div>
    {/if}

    {#if activeTab === 'meldungen'}
        {#if feedbackError}
            <div class="error-bar">{feedbackError} <button onclick={() => (feedbackError = '')}>✕</button></div>
        {/if}

        <div class="section">
            <div class="section-header">
                <strong>Meldungen aus der Anwendung</strong>
                <button class="btn-small" onclick={loadFeedback} disabled={feedbackLoading} title="Aktualisieren">⟳</button>
            </div>
            <p class="hint" style="margin:.2rem 0 .8rem">
                Was Anwender über den Melden-Knopf in der Anwendung abschicken — Fehler und
                Wünsche. Jede Meldung trägt Seite, Browser und Fassung mit, oft ein
                Bildschirmfoto. Sichtbar ist das nur hier.
            </p>

            {#if feedbackStats}
                <div class="kpi-grid">
                    <div class="kpi" class:kpi-attention={feedbackStats.kritisch_offen > 0}>
                        <span class="kpi-value">{feedbackStats.offen}</span>
                        <span class="kpi-label">Offen</span>
                        <span class="kpi-sub">von {feedbackStats.gesamt} insgesamt</span>
                    </div>
                    <div class="kpi">
                        <span class="kpi-value">{feedbackStats.bugs_offen}</span>
                        <span class="kpi-label">Fehler offen</span>
                        <span class="kpi-sub">nicht erledigt, abgelehnt oder Duplikat</span>
                    </div>
                    <div class="kpi">
                        <span class="kpi-value">{feedbackStats.features_offen}</span>
                        <span class="kpi-label">Wünsche offen</span>
                        <span class="kpi-sub">Vorschläge aus dem Einsatz</span>
                    </div>
                    <div class="kpi" class:kpi-attention={feedbackStats.kritisch_offen > 0}>
                        <span class="kpi-value">{feedbackStats.kritisch_offen}</span>
                        <span class="kpi-label">Kritisch offen</span>
                        <span class="kpi-sub">Priorität „kritisch", noch offen</span>
                    </div>
                    <div class="kpi">
                        <span class="kpi-value">{feedbackStats.neu_7_tage}</span>
                        <span class="kpi-label">Neu (7 Tage)</span>
                        <span class="kpi-sub">unabhängig vom Status</span>
                    </div>
                </div>
            {/if}

            <div class="meldungs-filter">
                <label class="checkbox-label">
                    <input type="checkbox" bind:checked={feedbackNurOffen} onchange={loadFeedback} disabled={!!feedbackStatusFilter} />
                    Nur offene
                </label>
                <select bind:value={feedbackKind} onchange={loadFeedback} aria-label="Art">
                    <option value="">Alle Arten</option>
                    <option value="bug">Fehler</option>
                    <option value="feature">Wünsche</option>
                </select>
                <select bind:value={feedbackStatusFilter} onchange={loadFeedback} aria-label="Status">
                    <option value="">Alle Status</option>
                    {#each FEEDBACK_STATUS as st}
                        <option value={st}>{FEEDBACK_STATUS_LABEL[st]}{#if feedbackStats}&nbsp;({feedbackStats.je_status[st] ?? 0}){/if}</option>
                    {/each}
                </select>
            </div>

            {#if feedbackLoading}
                <p class="hint">Wird geladen …</p>
            {:else if feedbackItems.length === 0}
                <p class="hint">
                    {feedbackNurOffen && !feedbackKind && !feedbackStatusFilter
                        ? 'Keine offenen Meldungen. Entweder läuft alles rund oder niemand meldet — der Melden-Knopf sitzt in der Planungsansicht unten links.'
                        : 'Zu diesem Filter gibt es keine Meldungen.'}
                </p>
            {:else}
                <div class="meldungs-layout">
                    <ul class="meldungs-liste">
                        {#each feedbackItems as item}
                            <li>
                                <button
                                    class="meldungs-zeile"
                                    class:aktiv={feedbackDetail?.id === item.id}
                                    onclick={() => openFeedback(item)}
                                >
                                    <span class="m-kopf">
                                        <span class="m-art" title={item.kind === 'bug' ? 'Fehler' : 'Wunsch'}>
                                            {item.kind === 'bug' ? '🐞' : '💡'}
                                        </span>
                                        <span class="m-titel">{item.title}</span>
                                        <span class="badge {item.status === 'neu' ? 'badge-update' : item.status === 'erledigt' ? 'badge-ok' : 'badge-muted'}">
                                            {FEEDBACK_STATUS_LABEL[item.status] ?? item.status}
                                        </span>
                                    </span>
                                    <span class="m-meta">
                                        <span class="prio prio-{item.priority}">{FEEDBACK_STUFE_LABEL[item.priority] ?? item.priority}</span>
                                        <span>{item.org_name ?? '—'}</span>
                                        {#if item.herkunft}<span class="tag" title="Weitergeleitet von {item.herkunft}">extern</span>{/if}
                                        {#if item.is_demo}<span class="tag">Demo</span>{/if}
                                        {#if item.has_screenshot}<span class="tag" title="Mit Bildschirmfoto">📷</span>{/if}
                                        <span>{feedbackDatum(item.created_at)}</span>
                                    </span>
                                </button>
                            </li>
                        {/each}
                    </ul>

                    <div class="meldungs-detail">
                        {#if !feedbackDetail}
                            <p class="hint">Eine Meldung auswählen, um Beschreibung, Umgebung und Bildschirmfoto zu sehen.</p>
                        {:else}
                            <div class="d-kopf">
                                <h3>{feedbackDetail.kind === 'bug' ? '🐞' : '💡'} {feedbackDetail.title}</h3>
                                <button class="btn-small" onclick={() => { if (antwortVerwerfen()) feedbackDetail = null; }} title="Schließen">✕</button>
                            </div>

                            <div class="d-steuerung">
                                <label>
                                    <span>Status</span>
                                    <select
                                        value={feedbackDetail.status}
                                        disabled={feedbackBusy}
                                        onchange={(e) => patchFeedback({ status: (e.currentTarget as HTMLSelectElement).value as FeedbackStatus })}
                                    >
                                        {#each FEEDBACK_STATUS as st}
                                            <option value={st}>{FEEDBACK_STATUS_LABEL[st]}</option>
                                        {/each}
                                    </select>
                                </label>
                                <label>
                                    <span>Priorität</span>
                                    <select
                                        value={feedbackDetail.priority}
                                        disabled={feedbackBusy}
                                        onchange={(e) => patchFeedback({ priority: (e.currentTarget as HTMLSelectElement).value as FeedbackSeverity })}
                                    >
                                        {#each FEEDBACK_STUFEN as stufe}
                                            <option value={stufe}>{FEEDBACK_STUFE_LABEL[stufe]}</option>
                                        {/each}
                                    </select>
                                </label>
                                <span class="d-gemeldet">
                                    Gemeldet als <strong>{FEEDBACK_STUFE_LABEL[feedbackDetail.severity] ?? feedbackDetail.severity}</strong>
                                </span>
                            </div>

                            <p class="d-beschreibung">{feedbackDetail.description}</p>

                            {#if feedbackDetail.has_screenshot}
                                <div class="d-bild">
                                    <a href={feedbackAdminApi.screenshotUrl(feedbackDetail.id)} target="_blank" rel="noopener">
                                        <img src={feedbackAdminApi.screenshotUrl(feedbackDetail.id)} alt="Bildschirmfoto zur Meldung" />
                                    </a>
                                    <span class="hint">Klicken öffnet das Bild in voller Größe.</span>
                                </div>
                            {/if}

                            <dl class="d-umgebung">
                                <dt>Melder</dt>
                                <dd>
                                    {feedbackDetail.reporter_name || '—'}
                                    {#if feedbackDetail.reporter_email}<br /><span class="mono">{feedbackDetail.reporter_email}</span>{/if}
                                    {#if feedbackDetail.reporter_role}<br /><span class="tag">{feedbackDetail.reporter_role}</span>{/if}
                                </dd>
                                <dt>Organisation</dt>
                                <dd>
                                    {feedbackDetail.org_name ?? '—'}
                                    {#if feedbackDetail.org_slug}<span class="mono"> ({feedbackDetail.org_slug})</span>{/if}
                                    {#if !feedbackDetail.org_vorhanden && feedbackDetail.org_slug && !feedbackDetail.herkunft}
                                        <br /><span class="hint">gelöscht — Angaben sind eine Kopie aus der Meldung</span>
                                    {/if}
                                </dd>
                                {#if feedbackDetail.herkunft}
                                    <dt>Instanz</dt>
                                    <dd class="mono">{feedbackDetail.herkunft}<br /><span class="hint">selbst gehostet, weitergeleitet</span></dd>
                                {/if}
                                {#if feedbackDetail.weiterleitung}
                                    <dt>Hersteller</dt>
                                    <dd>{feedbackDetail.weiterleitung === 'erledigt' ? 'weitergeleitet' : feedbackDetail.weiterleitung === 'offen' ? 'Weiterleitung steht aus' : 'nicht zustellbar (aufgegeben)'}</dd>
                                {/if}
                                <dt>Seite</dt>
                                <dd class="mono">{feedbackDetail.page_url ?? '—'}</dd>
                                <dt>Browser</dt>
                                <dd class="mono">{feedbackDetail.user_agent ?? '—'}</dd>
                                <dt>Fassung</dt>
                                <dd class="mono">{feedbackDetail.app_version ?? '—'}{#if feedbackDetail.viewport} · {feedbackDetail.viewport}{/if}</dd>
                                <dt>Eingegangen</dt>
                                <dd>{feedbackDatum(feedbackDetail.created_at)}</dd>
                                {#if feedbackDetail.handled_by_email}
                                    <dt>Zuletzt bearbeitet</dt>
                                    <dd>
                                        <span class="mono">{feedbackDetail.handled_by_email}</span>
                                        {#if feedbackDetail.handled_at}<br />{feedbackDatum(feedbackDetail.handled_at)}{/if}
                                    </dd>
                                {/if}
                            </dl>

                            {#if feedbackDetail.benachrichtigung !== 'aus'}
                                <label class="d-notiz d-antwort">
                                    <span>Antwort an den Melder <em>— wird per E-Mail verschickt</em></span>
                                    <textarea bind:value={feedbackAntwort} rows="3" maxlength="8000" placeholder="z. B. „Behoben in der nächsten Fassung.“"></textarea>
                                </label>
                                {#if antwortUngespeichert}
                                    <p class="d-ungespeichert" data-ungespeichert>Noch nicht gespeichert — erst „Antwort speichern" verschickt sie.</p>
                                {/if}
                                <p class="d-benachrichtigung" data-benachrichtigung={feedbackDetail.benachrichtigung}>
                                    ✉ {benachrichtigungText(feedbackDetail)}
                                </p>
                                <div class="d-aktionen">
                                    <button class="btn-small primary" disabled={feedbackBusy} onclick={() => patchFeedback({ antwort: feedbackAntwort })}>
                                        Antwort speichern
                                    </button>
                                </div>
                            {/if}

                            <label class="d-notiz">
                                <span>Interne Notiz <em>— nur für Sie</em></span>
                                <textarea bind:value={feedbackNote} rows="3" maxlength="8000" placeholder="Einordnung, Ticketnummer, Rückfrage …"></textarea>
                            </label>
                            <div class="d-aktionen">
                                <button class="btn-small primary" disabled={feedbackBusy} onclick={() => patchFeedback({ admin_note: feedbackNote })}>
                                    Notiz speichern
                                </button>
                                <button class="btn-danger-small" disabled={feedbackBusy} onclick={() => feedbackDetail && deleteFeedback(feedbackDetail)}>
                                    Löschen
                                </button>
                            </div>
                        {/if}
                    </div>
                </div>
            {/if}
        </div>

        <!-- ── Wortlaut der Mail an den Melder — gemailt wird nur auf dem Hosting-Server ── -->
        {#if zeigeMelderVorlage}
            <EmailTemplateEditor
                kind="feedback_status"
                title="E-Mail-Vorlage: Stand einer Meldung"
                klappId="meldung-vorlage"
            />
        {/if}
    {/if}

    {#if activeTab === 'leitstellen'}
        {#if lsError}
            <div class="error-bar">{lsError} <button onclick={() => (lsError = '')}>✕</button></div>
        {/if}

        {#if lsGeojson && lsGeojson.features.length > 0}
            <div class="section" use:klappbar={'leitstellen-karte'}>
                <div class="section-header"><strong>Übersicht</strong></div>
                <LeitstellenOverviewMap geojson={lsGeojson} />
                <p class="hint" style="margin:.4rem 0 0">Blau = global · Rot = org-eigen/Vorschlag</p>
            </div>
        {/if}

        {#if abgleich?.aktiv && $auth.is_superadmin}
            <LeitstellenAbgleich status={abgleich} onaktualisiert={abgleichAktualisiert} />
        {/if}

        {#if $auth.is_superadmin}
            {#each datenstaende.filter((d) => !EIGENER_REITER.has(d.datensatz)) as stand (stand.datensatz)}
                <DatenstandVeroeffentlichen daten={stand}
                    onaktualisiert={(d) => (datenstaende = datenstaende.map((s) => (s.datensatz === d.datensatz ? d : s)))} />
            {/each}
        {/if}

        {#if datenbezug && $auth.is_superadmin}
            <DatenbezugUebersicht daten={datenbezug} onaktualisiert={(d) => (datenbezug = d)} />
        {/if}

        {#if pendingLs.length > 0}
            <div class="section">
                <div class="section-header"><strong>Vorschläge zur Freigabe ({pendingLs.length})</strong></div>
                <table class="user-table">
                    <thead>
                        <tr><th>Name</th><th>Anrufgruppe</th><th>Vorgeschlagen von</th><th>Art</th><th>Grenzen</th><th></th></tr>
                    </thead>
                    <tbody>
                        {#each pendingLs as ls}
                            <tr use:kontextmenue={() => leitstelleEintraege(ls)}>
                                <td>{ls.name}</td>
                                <td><code>{ls.anrufgruppe}</code></td>
                                <td>{ls.proposed_by_org_name ?? ls.org_name ?? (ls.herkunft ? `Instanz ${ls.herkunft}` : '–')}</td>
                                <td data-testid="leitstelle-vorschlag-art">
                                    {#if ls.basis_id}
                                        Änderung an „{ls.basis_name ?? '…'}"
                                        {#if ls.aenderungen && ls.aenderungen.length > 0}
                                            <ul class="ls-aenderungen">
                                                {#each ls.aenderungen as a (a.feld)}<li>{aenderungText(a)}</li>{/each}
                                            </ul>
                                        {:else}
                                            <div class="hint">keine inhaltliche Änderung</div>
                                        {/if}
                                        {#if ls.basis_geaendert}
                                            <div class="hint" style="color:#f59e0b">⚠ globale seit dem Vorschlag geändert — Freigabe überschreibt das</div>
                                        {/if}
                                    {:else}
                                        Neue Leitstelle
                                    {/if}
                                </td>
                                <td>{ls.has_geometry ? '✓' : '✗'}</td>
                                <td class="actions-cell">
                                    <div>
                                        <button class="btn-small primary" onclick={() => approveLs(ls)}>✓ Freigeben</button>
                                        <button class="btn-small danger" onclick={() => rejectLs(ls)}>✕ Ablehnen</button>
                                        <button class="btn-small" onclick={() => openEditLs(ls)}>✎ Bearbeiten</button>
                                    </div>
                                </td>
                            </tr>
                        {/each}
                    </tbody>
                </table>
            </div>
        {/if}

        <div class="section">
            <div class="section-header">
                <strong>Leitstellen ({leitstellen.length})</strong>
                {#if $auth.is_superadmin}
                    <button class="btn-small" onclick={openCreateLs}>+ Neu</button>
                {/if}
            </div>

            <LeitstellenTable items={leitstellen} showOrg kontext={leitstelleEintraege}>
                {#snippet actions(ls)}
                    {#if $auth.is_superadmin}
                        <div>
                            {#if kannEinreichen(ls)}
                                <button class="btn-small" onclick={() => zentralEinreichen(ls)} title="Beim Hersteller einreichen">📤</button>
                            {/if}
                            <button class="btn-small" onclick={() => openEditLs(ls)}>✎</button>
                            <button class="btn-small danger" onclick={() => deleteLs(ls)}>✕</button>
                        </div>
                    {/if}
                {/snippet}
            </LeitstellenTable>
        </div>
    {/if}

    <!-- ── Branding ── -->
    {#if activeTab === 'rastplaetze'}
        <RastplaetzeVerwaltung ongeaendert={() => datenstandNeu('rastplaetze')} />
        {#each datenstaende.filter((d) => d.datensatz === 'rastplaetze') as stand (stand.datensatz)}
            <DatenstandVeroeffentlichen daten={stand}
                onaktualisiert={(d) => (datenstaende = datenstaende.map((s) => (s.datensatz === d.datensatz ? d : s)))} />
        {/each}
    {/if}

    {#if activeTab === 'branding'}
    <div class="section branding-panel" use:klappbar={'branding'}>
        <div class="section-header"><strong>Branding</strong></div>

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
            <button class="btn-secondary" onclick={resetBrandingDefaults}>Defaults wiederherstellen</button>
            <button class="btn-primary" onclick={saveBranding} disabled={brandingSaving}>
                {brandingSaving ? 'Wird gespeichert…' : 'Speichern'}
            </button>
        </div>
    </div>

    <!-- ── E-Mail-Vorlage: Zugangsdaten ── -->
    <EmailTemplateEditor kind="password" title="E-Mail-Vorlage: Zugangsdaten" klappId="branding-vorlage" />
    {/if}

    <!-- ── Systemübersicht ── -->
    {#if activeTab === 'uebersicht'}
        <!-- Eigene Komponente: die Übersicht bringt Diagramme, Live-Abfragen und
             Exporte mit und hätte diese Seite sonst weiter aufgebläht. -->
        <SystemOverview />
    {/if}

    {#if activeTab === 'demo'}
        <!-- ── Übersicht ── -->
        <div class="section" use:klappbar={'demo-uebersicht'}>
            <div class="section-header">
                <strong>Übersicht</strong>
                <button class="btn-small" onclick={loadDemoSettings} title="Aktualisieren">⟳</button>
            </div>
            {#if demoStats}
                <div class="kpi-grid">
                    <div class="kpi">
                        <span class="kpi-value">{demoStats.sessions_open}</span>
                        <span class="kpi-label">Offene Sitzungen</span>
                        <span class="kpi-sub">
                            {#if demoStats.sessions_expiring_24h > 0}
                                {demoStats.sessions_expiring_24h} laufen in 24 h ab
                            {:else}
                                keine läuft in 24 h ab
                            {/if}
                        </span>
                    </div>
                    <div class="kpi">
                        <span class="kpi-value">{demoStats.convoys_in_demo}</span>
                        <span class="kpi-label">Marschverbände</span>
                        <span class="kpi-sub">in laufenden Sitzungen angelegt</span>
                    </div>
                    <div class="kpi">
                        <span class="kpi-value">{demoStats.leads_total}</span>
                        <span class="kpi-label">Interessenten</span>
                        <span class="kpi-sub">{demoStats.leads_last_7d} in 7 Tagen · {demoStats.leads_last_30d} in 30 Tagen</span>
                    </div>
                    <div class="kpi">
                        <span class="kpi-value">{demoStats.followups_sent}</span>
                        <span class="kpi-label">Nachfragen versandt</span>
                        <span class="kpi-sub">
                            {#if demoStats.followups_waiting > 0}
                                {demoStats.followups_waiting} folgen nach Sitzungsende
                            {:else}
                                keine weitere vorgemerkt
                            {/if}
                        </span>
                    </div>
                    <!-- Die beiden folgenden Kacheln sind Ausnahmezustände: Sie
                         bleiben auf 0 stehen, solange der Versand läuft wie
                         gedacht — deshalb heben sie sich erst dann hervor. -->
                    <div class="kpi" class:kpi-attention={demoStats.followups_due > 0}>
                        <span class="kpi-value">{demoStats.followups_due}</span>
                        <span class="kpi-label">Nachfragen ausstehend</span>
                        <span class="kpi-sub">
                            {#if demoStats.followups_due === 0}
                                nichts in der Warteschlange
                            {:else if demoSettings && !demoSettings.followup_enabled}
                                Nachfrage ist abgeschaltet
                            {:else if demoSettings && !demoSettings.smtp_configured}
                                kein SMTP — bleibt liegen
                            {:else}
                                gehen im nächsten Durchgang raus
                            {/if}
                        </span>
                    </div>
                    <div class="kpi" class:kpi-attention={demoStats.followups_failed > 0}>
                        <span class="kpi-value">{demoStats.followups_failed}</span>
                        <span class="kpi-label">Nachfragen aufgegeben</span>
                        <span class="kpi-sub">nach 3 Fehlversuchen liegen geblieben</span>
                    </div>
                    <div class="kpi">
                        <span class="kpi-value">{demoStats.unsubscribed}</span>
                        <span class="kpi-label">Abbestellt</span>
                        <span class="kpi-sub">bekommen keine Nachfrage mehr</span>
                    </div>
                    <div class="kpi">
                        <span class="kpi-value">{demoStats.ip_locks_active}</span>
                        <span class="kpi-label">Gesperrte IPs</span>
                        <span class="kpi-sub">{demoStats.allowlist_entries} dauerhaft freigestellt</span>
                    </div>
                </div>
            {:else}
                <p class="hint">Kennzahlen nicht verfügbar</p>
            {/if}
        </div>


        <!-- ── Demo-Modus ── -->
        <div class="section" use:klappbar={'demo-modus'}>
            <div class="section-header">
                <strong>Demo-Modus</strong>
            </div>

            {#if demoSettingsError}
                <div class="error-bar">{demoSettingsError} <button onclick={() => demoSettingsError = ''}>✕</button></div>
            {/if}
            {#if demoSettingsSuccess}
                <div class="success-bar">{demoSettingsSuccess}</div>
            {/if}

            {#if demoSettings}
                <div class="update-grid" style="margin-bottom:.75rem">
                    <div class="update-row">
                        <span class="update-label">Status</span>
                        {#if demoSettings.enabled}
                            <span class="badge badge-ok">Aktiv ({demoSettings.source === 'env' ? 'Umgebungsvariable' : 'Datenbank'}) ✓</span>
                        {:else}
                            <span class="badge badge-warn">Deaktiviert</span>
                        {/if}
                    </div>
                </div>

                <p class="hint" style="margin-bottom:.6rem">
                    Bei aktivem Demo-Modus erscheint auf der Startseite ein „Demo ausprobieren"-Button.
                    Besucher erhalten ohne Registrierung eine eigene temporäre Organisation, die nach
                    {demoSettings.session_hours} Stunden automatisch gelöscht wird.
                    {#if demoSettings.ip_cooldown_hours > 0}
                        Je IP-Adresse ist dabei alle {demoSettings.ip_cooldown_hours} Stunden genau
                        eine Demo-Sitzung möglich.
                    {:else}
                        <strong>Ohne Karenzzeit</strong> — dieselbe IP-Adresse kann beliebig viele
                        Demo-Sitzungen hintereinander starten.
                    {/if}
                </p>

                <div style="display:flex; align-items:center; gap:.75rem; flex-wrap:wrap; margin-bottom:.75rem">
                    <button
                        class={demoSettings.enabled ? 'btn-small danger' : 'btn-primary'}
                        onclick={toggleDemo}
                        disabled={demoSaving}
                    >
                        {demoSaving ? '…' : demoSettings.enabled ? 'Demo-Modus deaktivieren' : 'Demo-Modus aktivieren'}
                    </button>
                    <span class="update-label" style="margin-left:.5rem">Laufzeit</span>
                    <input
                        type="number"
                        min="1"
                        max="720"
                        bind:value={demoHoursInput}
                        style="width:5rem; padding:.35rem .5rem; border:1px solid var(--border); border-radius:6px; background:var(--surface-2); color:var(--text-1)"
                    />
                    <span class="hint">Stunden</span>
                    <button
                        class="btn-small"
                        onclick={saveDemoHours}
                        disabled={demoHoursSaving || demoHoursInput === demoSettings.session_hours}
                    >
                        {demoHoursSaving ? '…' : 'Speichern'}
                    </button>
                </div>
                <p class="hint" style="margin-bottom:.6rem; font-size:var(--text-xs)">
                    Gilt für neue Demo-Sitzungen. Bestehende Sitzungen behalten ihr Ablaufdatum — einzeln verlängerbar über „+24 h".
                </p>

                <div style="display:flex; align-items:center; gap:.75rem; flex-wrap:wrap; margin-bottom:.35rem">
                    <span class="update-label">Nachfrage nach Sitzungsende</span>
                    <button
                        class={demoSettings.followup_enabled ? 'btn-small danger' : 'btn-small'}
                        onclick={toggleDemoFollowup}
                        disabled={demoFollowupSaving}
                    >
                        {demoFollowupSaving ? '…' : demoSettings.followup_enabled ? 'Abschalten' : 'Einschalten'}
                    </button>
                    <span class="hint">{demoSettings.followup_enabled ? 'aktiv' : 'aus'}</span>
                </div>
                <p class="hint" style="margin-bottom:.6rem; font-size:var(--text-xs)">
                    Einmalige E-Mail an die beim Start angegebene Adresse, sobald die Sitzung
                    abgelaufen ist: hat alles gepasst, sind Fragen offen, wird eine gemeinsame
                    Session gebraucht. Verschickt der Retention-Durchgang, stündlich. Den
                    Wortlaut bearbeitest du unten unter „E-Mail-Vorlage".
                    {#if !demoSettings.smtp_configured}
                        <strong> Ohne konfiguriertes SMTP bleibt der Schalter wirkungslos.</strong>
                    {/if}
                </p>

                <div style="display:flex; align-items:center; gap:.75rem; flex-wrap:wrap; margin-bottom:.35rem">
                    <span class="update-label">Karenzzeit je IP</span>
                    <input
                        type="number"
                        min="0"
                        max="720"
                        bind:value={demoCooldownInput}
                        style="width:5rem; padding:.35rem .5rem; border:1px solid var(--border); border-radius:6px; background:var(--surface-2); color:var(--text-1)"
                    />
                    <span class="hint">Stunden (0 = keine Sperre)</span>
                    <button
                        class="btn-small"
                        onclick={saveDemoCooldown}
                        disabled={demoCooldownSaving || demoCooldownInput === demoSettings.ip_cooldown_hours}
                    >
                        {demoCooldownSaving ? '…' : 'Speichern'}
                    </button>
                </div>
                <p class="hint" style="margin-bottom:.6rem; font-size:var(--text-xs)">
                    Die Sperre wird in der Datenbank geführt und übersteht einen Neustart des Backends.
                    Hinter einem Firmenanschluss oder Messe-WLAN teilen sich alle Besucher eine
                    Adresse — dann die Sperre unten einmalig aufheben oder die Adresse gleich
                    dauerhaft freistellen.
                </p>

                <div class="section-header" style="margin-top:1.25rem">
                    <strong>Offene Demo-Sitzungen ({demoSessions.length})</strong>
                    <button class="btn-small" onclick={loadDemoSettings} title="Aktualisieren">⟳</button>
                </div>
                {#if demoSessions.length === 0}
                    <p class="hint">Keine offenen Demo-Sitzungen.</p>
                {:else}
                    <table class="user-table">
                        <thead>
                            <tr>
                                <th>Name</th>
                                <th>Kontakt</th>
                                <th>Code (Slug)</th>
                                <th>Gestartet</th>
                                <th>Läuft ab</th>
                                <th>Herkunft</th>
                                <th>Marschverbände</th>
                                <th></th>
                            </tr>
                        </thead>
                        <tbody>
                            {#each demoSessions as session}
                                <tr>
                                    <td>{session.name}</td>
                                    <td>
                                        {#if session.contact_email}
                                            {#if session.contact_name}
                                                {session.contact_name}<br>
                                            {/if}
                                            <a href="mailto:{session.contact_email}" class="hint">{session.contact_email}</a>
                                        {:else}
                                            <span class="hint" title="Sitzung aus der Zeit vor der Kontaktabfrage">–</span>
                                        {/if}
                                    </td>
                                    <td><code>{session.slug}</code></td>
                                    <td class="hint">{new Date(session.created_at).toLocaleString('de-DE', { day:'2-digit', month:'2-digit', hour:'2-digit', minute:'2-digit' })}</td>
                                    <td class="hint">{new Date(session.expires_at).toLocaleString('de-DE', { day:'2-digit', month:'2-digit', hour:'2-digit', minute:'2-digit' })}</td>
                                    <td>
                                        {#if session.created_location || session.created_ip}
                                            {#if session.created_location}
                                                {session.created_location}<br>
                                            {/if}
                                            {#if session.created_ip}
                                                <code class="hint" title="IP-Adresse bei Sitzungsstart">{session.created_ip}</code>
                                            {/if}
                                        {:else}
                                            <span class="hint">–</span>
                                        {/if}
                                    </td>
                                    <td>{session.convoy_count}</td>
                                    <td class="actions-cell">
                                        <div>
                                            <button
                                                class="btn-small"
                                                onclick={() => extendDemoSession(session)}
                                                disabled={extendingDemoSession === session.id}
                                                title="Ablauf um 24 Stunden verlängern"
                                            >
                                                {extendingDemoSession === session.id ? '…' : '+24 h'}
                                            </button>
                                            <button
                                                class="btn-small danger"
                                                onclick={() => endDemoSession(session)}
                                                disabled={endingDemoSession === session.id}
                                                title="Sitzung beenden und Daten löschen"
                                            >
                                                {endingDemoSession === session.id ? '…' : '✕ Beenden'}
                                            </button>
                                        </div>
                                    </td>
                                </tr>
                            {/each}
                        </tbody>
                    </table>
                {/if}

                <div class="section-header" style="margin-top:1.25rem">
                    <strong>Interessenten aus der Demo ({demoLeads.length})</strong>
                    <button class="btn-small" onclick={loadDemoSettings} title="Aktualisieren">⟳</button>
                </div>
                <p class="hint" style="margin-bottom:.6rem; font-size:var(--text-xs)">
                    Bleibt über das Ende der Sitzung hinaus stehen — die Demo-Umgebung ist dann
                    längst gelöscht. Wird nach der Aufbewahrungsfrist automatisch abgeräumt
                    (RETENTION_DEMO_LEADS_DAYS, Standard 180 Tage).
                </p>
                {#if demoLeads.length === 0}
                    <p class="hint">Noch keine Kontaktangaben.</p>
                {:else}
                    <table class="user-table">
                        <thead>
                            <tr>
                                <th>E-Mail</th>
                                <th>Name</th>
                                <th>Sitzung</th>
                                <th>Gestartet</th>
                                <th>Nachfrage</th>
                                <th></th>
                            </tr>
                        </thead>
                        <tbody>
                            {#each demoLeads as lead}
                                <tr>
                                    <td><a href="mailto:{lead.email}">{lead.email}</a></td>
                                    <td>{[lead.first_name, lead.last_name].filter(Boolean).join(' ') || '—'}</td>
                                    <td>
                                        <code>{lead.org_slug}</code>
                                        {#if !lead.session_active}
                                            <span class="hint" title="Die Demo-Umgebung wurde bereits gelöscht"> (beendet)</span>
                                        {/if}
                                    </td>
                                    <td class="hint">{new Date(lead.created_at).toLocaleString('de-DE', { day:'2-digit', month:'2-digit', hour:'2-digit', minute:'2-digit' })}</td>
                                    <td class="hint" title={lead.followup_error ?? ''}>{followupState(lead)}</td>
                                    <td class="actions-cell">
                                        <button
                                            class="btn-small danger"
                                            onclick={() => deleteDemoLead(lead)}
                                            disabled={deletingLead === lead.id}
                                            title="Kontakt löschen (Löschersuchen nach DSGVO Art. 17)"
                                        >
                                            {deletingLead === lead.id ? '…' : '✕ Löschen'}
                                        </button>
                                    </td>
                                </tr>
                            {/each}
                        </tbody>
                    </table>
                {/if}
                <div class="section-header" style="margin-top:1.25rem">
                    <strong>Gesperrte IP-Adressen ({demoIpLocks.length})</strong>
                    <button class="btn-small" onclick={loadDemoSettings} title="Aktualisieren">⟳</button>
                </div>
                {#if demoSettings.ip_cooldown_hours === 0}
                    <p class="hint">Karenzzeit deaktiviert — es werden keine IP-Adressen gesperrt.</p>
                {:else if demoIpLocks.length === 0}
                    <p class="hint">Aktuell keine gesperrte IP-Adresse.</p>
                {:else}
                    <table class="user-table">
                        <thead>
                            <tr>
                                <th>IP-Adresse</th>
                                <th>Letzte Demo</th>
                                <th>Frei ab</th>
                                <th>Sitzungen gesamt</th>
                                <th></th>
                            </tr>
                        </thead>
                        <tbody>
                            {#each demoIpLocks as lock}
                                <tr>
                                    <td>{lock.ip}</td>
                                    <td>{new Date(lock.last_created_at).toLocaleString('de-DE')}</td>
                                    <td>{new Date(lock.blocked_until).toLocaleString('de-DE')}</td>
                                    <td>{lock.sessions}</td>
                                    <td>
                                        <button
                                            class="btn-small"
                                            onclick={() => releaseIpLock(lock)}
                                            disabled={releasingIpLock === lock.ip}
                                        >
                                            {releasingIpLock === lock.ip ? '…' : 'Sperre aufheben'}
                                        </button>
                                    </td>
                                </tr>
                            {/each}
                        </tbody>
                    </table>
                {/if}

                <div class="section-header" style="margin-top:1.25rem">
                    <strong>Dauerhaft freigestellte Adressen ({demoIpAllowlist.length})</strong>
                </div>
                <p class="hint" style="margin-bottom:.6rem">
                    Für diese Adressen gilt die Karenzzeit nicht — gedacht für Anschlüsse, hinter denen
                    planmäßig viele Interessenten sitzen: Firmenanschluss, Messe- oder Schulungs-WLAN,
                    der eigene Vertrieb. Einzelne Adresse (<code>203.0.113.7</code>) oder ganzes Netz
                    in CIDR-Schreibweise (<code>203.0.113.0/24</code>, auch IPv6). Eine bereits
                    laufende Sperre für die Adresse wird beim Anlegen mit aufgehoben.
                </p>
                <div style="display:flex; align-items:center; gap:.5rem; flex-wrap:wrap; margin-bottom:.75rem">
                    <input
                        type="text"
                        placeholder="203.0.113.0/24"
                        bind:value={allowlistPatternInput}
                        maxlength="64"
                        style="width:13rem; padding:.35rem .5rem; border:1px solid var(--border); border-radius:6px; background:var(--surface-2); color:var(--text-1)"
                    />
                    <input
                        type="text"
                        placeholder="Notiz, z. B. „Messe Hannover“"
                        bind:value={allowlistNoteInput}
                        maxlength="200"
                        style="flex:1; min-width:12rem; padding:.35rem .5rem; border:1px solid var(--border); border-radius:6px; background:var(--surface-2); color:var(--text-1)"
                    />
                    <button
                        class="btn-small"
                        onclick={addAllowlistEntry}
                        disabled={allowlistSaving || !allowlistPatternInput.trim()}
                    >
                        {allowlistSaving ? '…' : 'Freistellen'}
                    </button>
                </div>
                {#if demoIpAllowlist.length === 0}
                    <p class="hint">Keine dauerhafte Ausnahme eingetragen.</p>
                {:else}
                    <table class="user-table">
                        <thead>
                            <tr>
                                <th>Adresse / Netz</th>
                                <th>Notiz</th>
                                <th>Angelegt</th>
                                <th>Von</th>
                                <th></th>
                            </tr>
                        </thead>
                        <tbody>
                            {#each demoIpAllowlist as entry}
                                <tr>
                                    <td>{entry.pattern}</td>
                                    <td>{entry.note ?? '—'}</td>
                                    <td>{new Date(entry.created_at).toLocaleString('de-DE')}</td>
                                    <td>{entry.created_by ?? '—'}</td>
                                    <td>
                                        <button
                                            class="btn-small danger"
                                            onclick={() => removeAllowlistEntry(entry)}
                                            disabled={removingAllowlistEntry === entry.id}
                                        >
                                            {removingAllowlistEntry === entry.id ? '…' : 'Entfernen'}
                                        </button>
                                    </td>
                                </tr>
                            {/each}
                        </tbody>
                    </table>
                {/if}

            {:else}
                <p class="hint">Status nicht verfügbar</p>
            {/if}
        </div>

        <!-- ── Wortlaut der Nachfrage-Mail ── -->
        <EmailTemplateEditor
            kind="demo_followup"
            title="E-Mail-Vorlage: Nachfrage nach der Demo"
            klappId="demo-vorlage"
        />
    {/if}

    {#if activeTab === 'system'}
        <!-- ── KI-Schnittstelle (MCP) ── -->
        <div class="section" use:klappbar={'system-mcp'}>
            <div class="section-header">
                <strong>KI-Schnittstelle (MCP)</strong>
                <button class="btn-small" onclick={loadMcp}>↺</button>
            </div>

            {#if mcpToggleError}
                <div class="error-bar">{mcpToggleError} <button onclick={() => mcpToggleError = ''}>✕</button></div>
            {/if}
            {#if mcpToggleSuccess}
                <div class="success-bar">{mcpToggleSuccess}</div>
            {/if}

            {#if mcpStatus}
                <div class="license-status-row">
                    {#if mcpStatus.enabled}
                        <span class="badge badge-ok">An</span>
                    {:else}
                        <span class="badge badge-warn">Aus</span>
                    {/if}
                    <span class="hint" style="margin-left:.5rem">
                        {mcpStatus.enabled
                            ? (mcpStatus.proxy_routes_live === false
                                ? 'Im Backend aktiv — aber von außen nicht erreichbar'
                                : `${mcpStatus.connection_url} ist erreichbar`)
                            : 'Es existiert kein MCP-Endpunkt'}
                    </span>
                </div>

                <!-- Der Reverse Proxy. Ohne ihn nützt der Schalter nichts:
                     er mountet die Routen im Backend, ans Weiterleiten kommt
                     er nicht heran. -->
                {#if mcpStatus.proxy_hint}
                    <div class="license-status-row" style="margin-top:.75rem">
                        {#if mcpStatus.proxy_routes_live === false || mcpStatus.proxy_repairable}
                            <span class="badge badge-warn">Proxy</span>
                        {:else}
                            <span class="badge">Proxy</span>
                        {/if}
                        <span class="hint" style="margin-left:.5rem">{mcpStatus.proxy_hint}</span>
                    </div>
                    <!-- Nur an proxy_repairable geknüpft, nicht zusätzlich an
                         „Routen fehlen": leiten sie bereits weiter, ohne dass
                         die Konfiguration hinterlegt ist, muss der Knopf
                         erreichbar bleiben — sonst überlebt der Zustand den
                         nächsten Neustart nicht und niemand käme mehr heran. -->
                    {#if mcpStatus.proxy_repairable}
                        <button
                            class="btn-primary"
                            style="margin-top:.5rem"
                            onclick={repairMcpProxy}
                            disabled={mcpProxyRepairing}
                        >
                            {mcpProxyRepairing ? 'Einen Moment …' : 'Proxy reparieren'}
                        </button>
                    {/if}
                {/if}

                <p class="hint" style="margin-top:.75rem">
                    KI-Programme lesen und ändern über diese Schnittstelle Konvois, Fahrzeuge,
                    Wegpunkte, Routen und Status — im Rahmen dessen, was der zustimmende Benutzer
                    selbst darf. <strong>Was ein Modell dabei liest, verlässt die Instanz</strong>
                    und geht an den Anbieter des KI-Programms.
                </p>
                <p class="hint">
                    Ausgeschaltet gibt es weder <code>/mcp</code> noch die Discovery-Dokumente —
                    nicht als Fehlerseite, sondern gar nicht. Das Umschalten wirkt sofort, ein
                    Neustart ist nicht nötig.
                </p>

                <div style="display:flex; align-items:center; gap:.75rem; flex-wrap:wrap; margin:.75rem 0">
                    <button
                        class={mcpStatus.enabled ? 'btn-small danger' : 'btn-primary'}
                        onclick={toggleMcp}
                        disabled={mcpToggleSaving}
                    >
                        {mcpToggleSaving
                            ? '…'
                            : mcpStatus.enabled
                                ? 'Schnittstelle deaktivieren'
                                : 'Schnittstelle aktivieren'}
                    </button>
                    {#if mcpStatus.enabled && mcpStatus.active_connections > 0}
                        <span class="hint">
                            {mcpStatus.active_connections}
                            {mcpStatus.active_connections === 1 ? 'aktive Verbindung' : 'aktive Verbindungen'}
                            — Verwaltung im Reiter <strong>MCP</strong>
                        </span>
                    {/if}
                </div>

                {#if mcpStatus.enabled}
                    <p class="hint">
                        <strong>Beim Ausschalten:</strong> bereits ausgestellte Zugriffstoken werden
                        nicht ungültig, sie laufen nur ins Leere, weil der Endpunkt fehlt. Wer sie
                        wirklich entziehen will, trennt die Verbindungen im Reiter
                        <strong>MCP</strong>.
                    </p>
                {/if}

                {#if mcpStatus.source === 'db' && mcpStatus.env_enabled !== mcpStatus.enabled}
                    <p class="hint">
                        Diese Einstellung stammt aus dem Portal und überschreibt
                        <code>MCP_ENABLED={mcpStatus.env_enabled}</code> aus der <code>.env</code>.
                    </p>
                {/if}

                {#if mcpStatus.enabled}
                    <div class="section-header" style="margin-top:1.25rem">
                        <strong>Ausweis per Metadatendokument (CIMD)</strong>
                    </div>
                    <p class="hint">
                        Normalerweise <em>registriert</em> sich ein KI-Programm vorher bei dieser
                        Instanz. Mit CIMD weist es sich stattdessen mit einer HTTPS-Adresse aus,
                        unter der sein Metadatendokument liegt. <strong>ChatGPT bevorzugt diesen
                        Weg</strong>; ohne ihn bleibt es bei der Selbstregistrierung, die
                        weiterhin funktioniert.
                    </p>
                    <p class="hint">
                        <strong>Der Preis:</strong> diese Instanz ruft beim Verbinden eine Adresse
                        ab, die der Anfragende bestimmt. Erlaubt sind nur HTTPS-Adressen, keine
                        privaten oder Link-Local-Ziele, keine Weiterleitungen, mit harten
                        Zeit- und Größengrenzen. Wer auch das nicht möchte, lässt den Schalter aus.
                    </p>

                    <div style="display:flex; align-items:center; gap:.75rem; flex-wrap:wrap; margin:.75rem 0">
                        <button
                            class={mcpStatus.allow_cimd ? 'btn-small danger' : 'btn-small'}
                            onclick={toggleMcpCimd}
                            disabled={mcpCimdSaving}
                        >
                            {mcpCimdSaving
                                ? '…'
                                : mcpStatus.allow_cimd
                                    ? 'Metadatendokumente nicht mehr annehmen'
                                    : 'Metadatendokumente annehmen'}
                        </button>
                        <span class="hint">
                            derzeit {mcpStatus.allow_cimd ? 'erlaubt' : 'aus'}
                        </span>
                    </div>

                    {#if mcpStatus.cimd_source === 'db' && mcpStatus.env_allow_cimd !== mcpStatus.allow_cimd}
                        <p class="hint">
                            Diese Einstellung stammt aus dem Portal und überschreibt
                            <code>MCP_ALLOW_CIMD={mcpStatus.env_allow_cimd}</code> aus der
                            <code>.env</code>.
                        </p>
                    {/if}
                    <p class="hint">
                        Eine Änderung wirkt sofort. Programme, die das Discovery-Dokument
                        zwischenspeichern, sehen sie allerdings erst nach bis zu einer Stunde.
                    </p>
                {/if}
            {:else}
                <p class="hint">Lade…</p>
            {/if}
        </div>

        <!-- ── HTTPS-Zertifikat (TLS-Modus des Proxy) ── -->
        <div class="section" use:klappbar={'system-https'}>
            <div class="section-header">
                <strong>HTTPS-Zertifikat</strong>
                {#if tlsStand?.hinweise.length}
                    <span class="badge badge-warn kopf-status" data-testid="tls-kopf-status">
                        {tlsDroht ? 'Zertifikat prüfen' : 'Hinweis'}
                    </span>
                {/if}
            </div>
            <ProxyTls bind:stand={tlsStand} onNeuLaden={loadProxyTls} />
        </div>

        <!-- ── Lizenz-Sektion ── -->
        <div class="section" use:klappbar={'system-lizenz'}>
            <div class="section-header">
                <strong>Lizenz</strong>
                <button class="btn-small" onclick={loadLicenseStatus}>↺</button>
            </div>

            {#if licenseError}
                <div class="error-bar">{licenseError} <button onclick={() => licenseError = ''}>✕</button></div>
            {/if}
            {#if licenseSuccess}
                <div class="success-bar">{licenseSuccess}</div>
            {/if}

            {#if licenseLoading}
                <p class="hint">Lade…</p>
            {:else if licenseStatus}
                <!-- Instanzschlüssel neu erzeugt: Bis 2026.12.5 geschah das bei jedem
                     automatischen Update still, und die gebundene Lizenz galt nicht
                     mehr. Stand nur im Log (instanz_identitaet.NEU_ERZEUGT). -->
                {#if licenseStatus.instanzschluessel_neu}
                    <div class="warn-bar" data-testid="instanzschluessel-neu" style="margin-bottom:.75rem">
                        <strong>Instanzschlüssel neu erzeugt</strong>
                        (am {new Date(licenseStatus.instanzschluessel_neu.seit).toLocaleString('de-DE')}).
                        Der alte war nicht mehr lesbar — meist, weil <code>MFA_ENCRYPTION_KEY</code>
                        oder <code>JWT_SECRET</code> sich geändert haben.
                        {#if licenseStatus.instanzschluessel_neu.lizenz_betroffen}
                            <span data-testid="instanzschluessel-lizenz-betroffen">
                                Die gespeicherte Lizenz ist an den alten Schlüssel gebunden und gilt hier nicht mehr —
                                bitte neu aktivieren.
                            </span>
                        {/if}
                        Zwei-Faktor-Codes, die mit dem alten Schlüssel eingerichtet wurden, sind ebenfalls
                        nicht mehr lesbar; betroffene Konten richten sie neu ein.
                        <button class="btn-small" style="margin-left:.5rem" onclick={schluesselHinweisQuittieren}>
                            Verstanden
                        </button>
                    </div>
                {/if}
                <!-- Status-Badge -->
                <div class="license-status-row">
                    {#if licenseStatus.valid}
                        <span class="badge badge-ok">Lizenziert ✓</span>
                        <span class="hint" style="margin-left:.5rem">{licenseStatus.customer ?? ''}</span>
                        <button
                            class="btn-danger-small"
                            onclick={removeLicense}
                            disabled={licenseRemoving}
                            style="margin-left:auto"
                        >
                            {licenseRemoving ? '…' : 'Lizenz entfernen'}
                        </button>
                    {:else if licenseStatus.revoked}
                        <span class="badge badge-warn" data-testid="lizenz-widerrufen">Demo-Modus — Lizenz vom Hersteller widerrufen</span>
                    {:else}
                        <span class="badge badge-warn">Demo-Modus — keine gültige Lizenz</span>
                    {/if}
                </div>

                <!-- Lizenz-Details wenn aktiv -->
                {#if licenseStatus.valid}
                    <div class="update-grid" style="margin-top:.75rem">
                        {#if licenseStatus.customer}
                            <div class="update-row">
                                <span class="update-label">Kunde</span>
                                <span>{licenseStatus.customer}</span>
                            </div>
                        {/if}
                        {#if licenseStatus.expires}
                            <div class="update-row">
                                <span class="update-label">Gültig bis</span>
                                <span>
                                    {licenseStatus.expires}
                                    {#if licenseStatus.expiry_warning && licenseStatus.expires_in_days !== null}
                                        <span class="badge badge-warn" title="Neuen Schlüssel beim Anbieter anfordern — danach Demo-Modus">
                                            {licenseStatus.expires_in_days === 0 ? 'läuft heute ab' : licenseStatus.expires_in_days === 1 ? 'läuft morgen ab' : `läuft in ${licenseStatus.expires_in_days} Tagen ab`}
                                        </span>
                                    {/if}
                                </span>
                            </div>
                        {/if}
                        {#if licenseStatus.hosting?.gewuenscht === 'hosting'}
                            <div class="update-row" data-testid="lizenz-hosting">
                                <span class="update-label">Hosting-Server</span>
                                <span>
                                    {#if licenseStatus.hosting.hosting_erlaubt}
                                        <span class="badge badge-ok">erlaubt</span>
                                        {#if licenseStatus.hosting.hosting_lizenz_abgelaufen}<span class="hint">{licenseStatus.hosting.hosting_grund}</span>{/if}
                                    {:else}
                                        <span class="badge badge-warn">nicht erlaubt — läuft als selbst gehostet</span>
                                        <span class="hint">{licenseStatus.hosting.hosting_grund}</span>
                                    {/if}
                                </span>
                            </div>
                        {/if}
                        {#if licenseStatus.contract}
                            <div class="update-row">
                                <span class="update-label">Vertrag</span>
                                <span>{VERTRAG_LABEL[licenseStatus.contract] ?? licenseStatus.contract}</span>
                            </div>
                        {/if}
                        {#if licenseStatus.contract_until}
                            <div class="update-row">
                                <span class="update-label">Vertragsende</span>
                                <span>
                                    {licenseStatus.contract_until}
                                    {#if licenseStatus.contract_ended}
                                        <span class="badge badge-warn" title="Neue Organisationen nur noch bis zur kostenlosen Stufe">beendet</span>
                                    {/if}
                                </span>
                            </div>
                        {/if}
                        <div class="update-row">
                            <span class="update-label">Organisationen</span>
                            <span>
                                {licenseStatus.orgs_count} von {licenseStatus.orgs_limit ?? 'unbegrenzt'}
                                {#if licenseStatus.orgs_limit !== null && licenseStatus.orgs_count >= licenseStatus.orgs_limit}
                                    <span class="badge badge-update" title="Weitere Organisationen brauchen einen erweiterten Schlüssel">voll</span>
                                {/if}
                            </span>
                        </div>
                        {#if licenseStatus.max_users}
                            <div class="update-row">
                                <span class="update-label">Max. Benutzer</span>
                                <span>{licenseStatus.max_users}</span>
                            </div>
                        {/if}
                        {#if licenseStatus.license_id}
                            <div class="update-row">
                                <span class="update-label">Lizenz-ID</span>
                                <code>{licenseStatus.license_id}</code>
                            </div>
                        {/if}
                    </div>
                {/if}

                <!-- Instanz-UUID -->
                <div class="update-grid" style="margin-top:.75rem">
                    <div class="update-row">
                        <span class="update-label">Instanz-UUID</span>
                        <code class="uuid-code">{licenseStatus.instance_id}</code>
                        <button class="btn-small" onclick={() => navigator.clipboard.writeText(licenseStatus!.instance_id)} title="Kopieren">⎘</button>
                    </div>
                </div>

                <LizenzAktivierung onLizenzGeaendert={() => { loadLicenseStatus(); window.dispatchEvent(new Event(LIZENZ_GEAENDERT)); }} />

                <LizenzMeldung onLizenzGeaendert={() => { loadLicenseStatus(); window.dispatchEvent(new Event(LIZENZ_GEAENDERT)); }} />

                <!-- Lizenzschlüssel eingeben -->
                <div class="license-input-section">
                    <label class="license-input-label">
                        {licenseStatus.valid ? 'Lizenzschlüssel ersetzen' : 'Lizenzschlüssel eingeben'}
                    </label>
                    <div class="license-input-row">
                        <input
                            type={showLicenseKey ? 'text' : 'password'}
                            class="license-input"
                            placeholder="CPL3… oder eyJ…"
                            data-testid="lizenz-schluessel"
                            bind:value={licenseKeyInput}
                            onkeydown={(e) => { if (e.key === 'Enter') activateLicense(); }}
                        />
                        <button class="btn-small" onclick={() => showLicenseKey = !showLicenseKey} title="Anzeigen/Verstecken">
                            {showLicenseKey ? '🙈' : '👁'}
                        </button>
                        <label class="btn-small" title="Lizenzdatei vom Hersteller laden">
                            Datei…
                            <input
                                type="file"
                                accept=".txt,.lic,.key,text/plain"
                                hidden
                                data-testid="lizenz-datei"
                                onchange={lizenzDateiLaden}
                            />
                        </label>
                        <button
                            class="btn-primary"
                            onclick={activateLicense}
                            disabled={licenseActivating || !licenseKeyInput.trim()}
                        >
                            {licenseActivating ? '…' : 'Aktivieren'}
                        </button>
                    </div>
                    {#if !licenseStatus.valid}
                        <p class="hint" style="margin-top:.4rem">
                            Im Demo-Modus sind Schreiboperationen gesperrt. Mit einem Aktivierungscode des Herstellers geht es oben; einen Schlüssel oder eine Lizenzdatei von ihm hier einspielen.
                        </p>
                    {/if}
                </div>
            {:else}
                <p class="hint">Lizenzstatus nicht verfügbar</p>
            {/if}
        </div>

        <!-- ── Software-Update ── -->
        <div class="section" use:klappbar={'system-update'}>
            <div class="section-header">
                <strong>Software-Update</strong>
                {#if updateKopfStatus}
                    <span class="badge kopf-status {updateKopfStatus.klasse}" data-testid="kopf-status">{updateKopfStatus.text}</span>
                {/if}
                {#if !updateTriggering}
                    <button class="btn-small" onclick={loadUpdateStatus} title="Aktualisieren" aria-label="Aktualisieren">↺</button>
                {/if}
            </div>

            {#if updateError}
                <div class="error-bar">{updateError} <button onclick={() => updateError = ''}>✕</button></div>
            {/if}
            {#if updateSuccess}
                <div class="success-bar">{updateSuccess}</div>
            {/if}

            {#if updateChannel}
                <div class="update-row" style="margin-bottom:.75rem; flex-wrap:wrap;">
                    <span class="update-label">Update-Kanal</span>
                    <div class="channel-toggle">
                        <button
                            class="channel-btn"
                            class:active={updateChannel.channel === 'stable'}
                            disabled={channelSaving}
                            onclick={() => setChannel('stable')}
                        >Stable</button>
                        <button
                            class="channel-btn"
                            class:active={updateChannel.channel === 'beta'}
                            disabled={channelSaving}
                            onclick={() => setChannel('beta')}
                        >Beta</button>
                        <button
                            class="channel-btn"
                            class:active={updateChannel.channel === 'nightly'}
                            disabled={channelSaving}
                            onclick={() => setChannel('nightly')}
                        >Nightly</button>
                        {#if updateChannel.lts_available || updateChannel.channel === 'lts'}
                            <button
                                class="channel-btn"
                                class:active={updateChannel.channel === 'lts'}
                                disabled={channelSaving || !updateChannel.lts_available}
                                onclick={() => setChannel('lts')}
                            >LTS</button>
                        {/if}
                    </div>
                </div>
                <p class="hint" style="margin:-.25rem 0 1rem;">
                    {#if updateChannel.channel === 'stable'}
                        <strong>Stable:</strong> Updates nur bei veröffentlichten GitHub-Releases — einzelne Commits auf <code>main</code> lösen kein Update aus.
                    {:else if updateChannel.channel === 'lts'}
                        <strong>LTS:</strong> Eine gehaltene Versionslinie, die 12 Monate lang nur Sicherheits- und Fehlerkorrekturen bekommt, keine neuen Funktionen. Beginnt eine neue Linie, wechselt der Kanal mit.
                        {#if updateChannel.lts_available && updateChannel.lts_until}
                            Freigegeben bis {new Date(updateChannel.lts_until).toLocaleDateString('de-DE')}.
                        {:else if !updateChannel.lts_available}
                            <strong>Die LTS-Freigabe der Lizenz ist abgelaufen</strong> — die Installation bleibt auf dem Kanal, bis ein anderer gewählt wird.
                        {/if}
                    {:else if updateChannel.channel === 'beta'}
                        <strong>Beta:</strong> Nummerierte Vorabversionen (Release-Kandidaten, z. B. <code>v2026.2.1-beta.1</code>) zum gezielten Testen des nächsten Releases.
                    {:else}
                        <strong>Nightly:</strong> Jeder Commit auf <code>main</code> wird installiert, sobald seine Nightly-Images gebaut sind (ca. 10–15 Min. nach dem Merge; für Entwickler/Tester).
                    {/if}
                </p>
            {/if}

            {#if updateMode}
                <div class="update-row" style="margin-bottom:.75rem; flex-wrap:wrap;">
                    <span class="update-label">Update-Modus</span>
                    <div class="channel-toggle">
                        <button
                            class="channel-btn"
                            class:active={updateMode.mode === 'auto'}
                            disabled={modeSaving}
                            onclick={() => setMode('auto')}
                        >Automatisch</button>
                        <button
                            class="channel-btn"
                            class:active={updateMode.mode === 'notify'}
                            disabled={modeSaving}
                            onclick={() => setMode('notify')}
                        >Benachrichtigen</button>
                    </div>
                </div>
                <p class="hint" style="margin:-.25rem 0 1rem;">
                    {#if updateMode.mode === 'auto'}
                        <strong>Automatisch:</strong> Verfügbare Updates im gewählten Kanal werden ohne weiteres Zutun installiert — aber erst, wenn keine Nutzer, Demo-Nutzer, Fahrer-Links oder Tracker laufender Konvois mehr aktiv sind (Superadmins zählen nicht; spätestens nach 24 Stunden, einstellbar über UPDATE_HOLD_MAX). „Jetzt updaten" wartet darauf nicht, nur auf ein laufendes Backup.
                    {:else}
                        <strong>Benachrichtigen:</strong> Es wird nichts automatisch installiert. Alle Superadmins erhalten eine E-Mail, sobald im gewählten Kanal ein Update verfügbar ist (SMTP muss konfiguriert sein) — installiert wird über „Jetzt updaten".
                    {/if}
                </p>
                {#if updateMode.mode === 'auto'}
                    <label class="hint" style="margin:-.5rem 0 1rem; display:flex; align-items:center; gap:.5rem; cursor:pointer;">
                        <input
                            type="checkbox"
                            checked={updateMode.notify_on_auto}
                            disabled={modeSaving}
                            onchange={(e) => setNotifyOnAuto(e.currentTarget.checked)}
                        />
                        Nach automatischen Updates alle Superadmins per E-Mail informieren (SMTP muss konfiguriert sein)
                    </label>
                {/if}
            {/if}

            {#if updateLoading}
                <p class="hint">Lade Status…</p>
            {:else if updateStatus}
                <div class="update-grid">
                    <div class="update-row">
                        <span class="update-label">Installiert</span>
                        <code>{updateStatus.deployed_sha?.slice(0, 7) ?? '—'}</code>
                        {#if updateStatus.deployed_at}
                            <span class="hint">{new Date(updateStatus.deployed_at).toLocaleString('de-DE')}</span>
                        {/if}
                    </div>
                    <div class="update-row">
                        {#if updateStatus.channel === 'nightly'}
                            <span class="update-label">Letzter Nightly-Build</span>
                        {:else if updateStatus.channel === 'beta'}
                            <span class="update-label">Neuestes Beta-Release</span>
                        {:else if updateStatus.channel === 'lts'}
                            <span class="update-label">Neuestes LTS-Release</span>
                        {:else}
                            <span class="update-label">Neuestes Release</span>
                        {/if}
                        {#if !updateStatus.github_reachable}
                            <span class="hint">nicht erreichbar</span>
                        {:else if updateStatus.no_release}
                            <span class="hint">{updateStatus.channel === 'beta' ? 'noch kein Prerelease veröffentlicht' : updateStatus.channel === 'lts' ? 'noch kein Release der LTS-Linie veröffentlicht' : 'noch kein Release veröffentlicht'}</span>
                        {:else}
                            {#if updateStatus.latest_release}
                                <code>{updateStatus.latest_release}</code>
                            {/if}
                            <code>{updateStatus.remote_sha?.slice(0, 7) ?? '—'}</code>
                        {/if}
                    </div>
                    <div class="update-row">
                        <span class="update-label">Status</span>
                        {#if !updateStatus.github_reachable}
                            <span class="badge badge-warn">GitHub nicht erreichbar</span>
                        {:else if updateStatus.no_release}
                            <span class="badge badge-ok">Kein Release — aktuell ✓</span>
                        {:else if updateStatus.ahead_of_release}
                            <span class="badge badge-ok">Neuer als letztes Release (Beta-Stand) ✓</span>
                            <span class="hint">Kein automatisches Downgrade — Stable greift wieder, sobald ein neueres Release erscheint. „Jetzt updaten" setzt bewusst auf das Release zurück.</span>
                        {:else if updateStatus.update_available}
                            <span class="badge badge-update">Update verfügbar ↑</span>
                            {#if updateStatus.held_back && updateMode?.mode !== 'notify'}
                                <span class="hint" data-testid="update-zurueckgehalten">
                                    Zurückgehalten seit {new Date(updateStatus.held_back.since).toLocaleString('de-DE')}:
                                    {wartetAuf(updateStatus.held_back)} aktiv — wird installiert, sobald niemand mehr aktiv ist.
                                </span>
                            {/if}
                        {:else}
                            <span class="badge badge-ok">Aktuell ✓</span>
                        {/if}
                    </div>
                </div>

                <div style="margin-top: 1rem; display:flex; align-items:center; gap:.75rem; flex-wrap:wrap;">
                    {#if updateTriggering}
                        <button class="btn-primary" disabled>
                            <span class="spinner"></span> Update läuft…
                        </button>
                    {:else if updateStatus.github_reachable}
                        <button
                            class="btn-primary"
                            disabled={!updateStatus.update_available || regionSwitchBusy}
                            onclick={triggerUpdate}
                        >
                            Jetzt updaten
                        </button>
                    {:else}
                        <button class="btn-primary" disabled={regionSwitchBusy} onclick={triggerUpdate}>
                            Manuell aktualisieren
                        </button>
                        <span class="hint" style="font-size:var(--text-xs)">GitHub nicht erreichbar — zieht trotzdem neueste Images</span>
                    {/if}
                    {#if showUpdateLog && !updateTriggering}
                        <button class="btn-small" onclick={() => showUpdateLog = false}>Log ausblenden</button>
                    {/if}
                </div>
                {#if regionSwitchBusy && !updateTriggering}
                    <p class="hint" style="margin-top:.4rem">Ein Regionswechsel läuft — Software-Updates sind währenddessen gesperrt.</p>
                {/if}

                {#if showUpdateLog}
                    <div class="update-terminal" use:folgtDemEnde>
                        {#each updateLogLines as line}
                            <div class="log-line">{line}</div>
                        {/each}
                        {#if !updateLogDone}
                            <div class="log-cursor">▌</div>
                        {:else}
                            <div class="log-line log-done">─── Fertig ───</div>
                        {/if}
                    </div>
                {/if}
            {:else}
                <p class="hint">Status nicht verfügbar</p>
            {/if}
        </div>

        <!-- ── Kartenregion ── -->
        <RegionCard />

        <!-- ── Sicherung (Instanz-Backup) ── -->
        <SicherungKarte stand={sicherungStand} neuLaden={loadSicherung} />

        <!-- ── GitHub-Konfiguration ── -->
        <div class="section" use:klappbar={'system-github'}>
            <div class="section-header">
                <strong>GitHub-Konfiguration</strong>
            </div>

            {#if githubTokenError}
                <div class="error-bar">{githubTokenError} <button onclick={() => githubTokenError = ''}>✕</button></div>
            {/if}
            {#if githubTokenSuccess}
                <div class="success-bar">{githubTokenSuccess}</div>
            {/if}

            <div class="update-grid" style="margin-bottom:.75rem">
                <div class="update-row">
                    <span class="update-label">GitHub-Token</span>
                    {#if githubTokenSet?.set}
                        <span class="badge badge-ok">Gesetzt ({githubTokenSet.source === 'env' ? 'Umgebungsvariable' : 'Datenbank'}) ✓</span>
                        {#if githubTokenSet.source === 'db'}
                            <button class="btn-small danger" onclick={clearGithubToken} disabled={githubTokenSaving}>Entfernen</button>
                        {/if}
                    {:else}
                        <span class="badge badge-muted">Nicht gesetzt (optional)</span>
                    {/if}
                </div>
            </div>

            <p class="hint" style="margin-bottom:.6rem">
                Nicht nötig: Das Repository ist öffentlich, Updates funktionieren ohne Token.
                Ohne Token erlaubt GitHub 60 API-Anfragen pro Stunde und IP-Adresse — das reicht für eine Instanz.
                Erst wenn mehrere Instanzen oder andere Werkzeuge hinter derselben IP GitHub abfragen, hilft ein Token
                (5000/Stunde): einen <a href="https://github.com/settings/personal-access-tokens/new" target="_blank" rel="noopener" style="color:var(--color-primary)">fine-grained Token</a>
                mit „Public repositories (read-only)" und <strong>ohne</strong> weitere Berechtigungen.
                Keinen klassischen Token mit <code>repo</code> oder <code>public_repo</code> — beide erlauben Schreibzugriff.
            </p>

            <div class="license-input-row">
                <input
                    type={showGithubToken ? 'text' : 'password'}
                    class="license-input"
                    placeholder={githubTokenSet?.set ? '••• Token ersetzen •••' : 'ghp_xxxxxxxxxxxx'}
                    bind:value={githubTokenInput}
                    onkeydown={(e) => { if (e.key === 'Enter') saveGithubToken(); }}
                    autocomplete="off"
                />
                <button class="btn-small" onclick={() => showGithubToken = !showGithubToken} title="Anzeigen/Verstecken">
                    {showGithubToken ? '🙈' : '👁'}
                </button>
                <button
                    class="btn-primary"
                    onclick={saveGithubToken}
                    disabled={githubTokenSaving || !githubTokenInput.trim()}
                >
                    {githubTokenSaving ? '…' : 'Speichern'}
                </button>
            </div>
        </div>

        <!-- ── Live-Verkehrslage (HERE / TomTom) ── -->
        <div class="section" use:klappbar={'system-verkehr'}>
            <div class="section-header">
                <strong>Live-Verkehrslage (Stau)</strong>
            </div>

            {#if trafficError}
                <div class="error-bar">{trafficError} <button onclick={() => trafficError = ''}>✕</button></div>
            {/if}
            {#if trafficSuccess}
                <div class="success-bar">{trafficSuccess}</div>
            {/if}

            <p class="hint" style="margin-bottom:.6rem">
                Optional. Ohne Key ist die Verkehrslage aus; sobald ein Key hinterlegt ist,
                lässt sich die Echtzeit-Verkehrslage (grün→rot) entlang der Route einblenden –
                im gesamten DACH-Raum. Kostenlose Kontingente:
                <a href="https://platform.here.com/" target="_blank" rel="noopener" style="color:var(--color-primary)">HERE</a>
                (250k Anfragen/Monat) oder
                <a href="https://developer.tomtom.com/" target="_blank" rel="noopener" style="color:var(--color-primary)">TomTom</a>.
                Hinweis: Die Anzeige dieser Daten auf der OSM-Karte kann lizenzpflichtig sein –
                bitte die Nutzungsbedingungen des Anbieters prüfen.
            </p>

            {#if trafficKeys}
                <div class="update-grid" style="margin-bottom:.75rem">
                    <div class="update-row">
                        <span class="update-label">HERE-Key</span>
                        {#if trafficKeys.here.set}
                            <span class="badge badge-ok">Gesetzt ({trafficKeys.here.source === 'env' ? 'Umgebungsvariable' : 'Datenbank'}) ✓</span>
                            {#if trafficKeys.here.source === 'db'}
                                <button class="btn-small danger" onclick={() => clearTrafficKey('here')} disabled={trafficSaving}>Entfernen</button>
                            {/if}
                        {:else}
                            <span class="badge badge-warn">Nicht konfiguriert</span>
                        {/if}
                    </div>
                    <div class="update-row">
                        <span class="update-label">TomTom-Key</span>
                        {#if trafficKeys.tomtom.set}
                            <span class="badge badge-ok">Gesetzt ({trafficKeys.tomtom.source === 'env' ? 'Umgebungsvariable' : 'Datenbank'}) ✓</span>
                            {#if trafficKeys.tomtom.source === 'db'}
                                <button class="btn-small danger" onclick={() => clearTrafficKey('tomtom')} disabled={trafficSaving}>Entfernen</button>
                            {/if}
                        {:else}
                            <span class="badge badge-warn">Nicht konfiguriert</span>
                        {/if}
                    </div>
                    <div class="update-row">
                        <span class="update-label">Aktiver Anbieter</span>
                        {#if trafficKeys.provider}
                            <span class="badge badge-ok">{trafficKeys.provider.toUpperCase()}</span>
                        {:else}
                            <span class="badge badge-warn">Keiner (kein Key)</span>
                        {/if}
                    </div>
                </div>
            {/if}

            <label class="hint" style="display:block;margin-bottom:.25rem">HERE-API-Key</label>
            <div class="license-input-row" style="margin-bottom:.5rem">
                <input
                    type="password"
                    class="license-input"
                    placeholder={trafficKeys?.here.set ? '••• Key ersetzen •••' : 'HERE apiKey'}
                    bind:value={hereKeyInput}
                    autocomplete="off"
                />
            </div>

            <label class="hint" style="display:block;margin-bottom:.25rem">TomTom-API-Key</label>
            <div class="license-input-row" style="margin-bottom:.5rem">
                <input
                    type="password"
                    class="license-input"
                    placeholder={trafficKeys?.tomtom.set ? '••• Key ersetzen •••' : 'TomTom key'}
                    bind:value={tomtomKeyInput}
                    autocomplete="off"
                />
            </div>

            <label class="hint" style="display:block;margin-bottom:.25rem">Bevorzugter Anbieter (bei zwei Keys)</label>
            <div class="license-input-row">
                <select class="license-input" bind:value={trafficProviderInput}>
                    <option value="">Automatisch (HERE bevorzugt)</option>
                    <option value="here">HERE</option>
                    <option value="tomtom">TomTom</option>
                </select>
                <button class="btn-primary" onclick={saveTrafficKeys} disabled={trafficSaving}>
                    {trafficSaving ? '…' : 'Speichern'}
                </button>
            </div>
        </div>


        <!-- ── Zwei-Faktor-Authentifizierung ── -->
        <div class="section" use:klappbar={'system-mfa'}>
            <div class="section-header">
                <strong>Zwei-Faktor-Authentifizierung (MFA)</strong>
            </div>

            {#if mfaError}
                <div class="error-bar">{mfaError} <button onclick={() => mfaError = ''}>✕</button></div>
            {/if}
            {#if mfaSuccess}
                <div class="success-bar">{mfaSuccess}</div>
            {/if}

            {#if mfaSetupStep === 'idle'}
                <div class="update-row" style="margin-bottom:.75rem">
                    <span class="update-label">Status</span>
                    {#if mfaEnabled}
                        <span class="badge badge-ok">Aktiv ✓</span>
                    {:else}
                        <span class="badge badge-warn">Nicht aktiv</span>
                    {/if}
                </div>

                {#if mfaEnabled}
                    <p class="hint" style="margin-bottom:.75rem">MFA ist aktiv. Zum Deaktivieren bitte Code eingeben:</p>
                    <div class="mfa-code-row">
                        <input
                            type="text"
                            inputmode="numeric"
                            maxlength="6"
                            placeholder="000000"
                            bind:value={mfaCode}
                            class="mfa-input"
                            autocomplete="one-time-code"
                        />
                        <button class="btn-small danger" onclick={disableMfa} disabled={mfaWorking || mfaCode.length < 6}>
                            {mfaWorking ? '…' : 'Deaktivieren'}
                        </button>
                    </div>
                {:else}
                    <button class="btn-primary" onclick={startMfaSetup} disabled={mfaWorking}>
                        {mfaWorking ? '…' : 'MFA einrichten'}
                    </button>
                {/if}

            {:else if mfaSetupStep === 'setup'}
                <p class="hint" style="margin-bottom:1rem">Scanne den QR-Code mit einer Authenticator-App (z.B. Authy, Google Authenticator) oder gib den Secret manuell ein.</p>
                <div class="mfa-setup-qr">
                    {#if mfaSetupQrDataUrl}
                        <img src={mfaSetupQrDataUrl} alt="MFA QR Code" class="qr-img" />
                    {/if}
                    <div class="mfa-secret-box">
                        <span class="update-label">Secret (manuell)</span>
                        <code class="mfa-secret">{mfaSetupSecret}</code>
                    </div>
                </div>
                <p class="hint" style="margin:.75rem 0 .5rem">Danach Code eingeben um MFA zu aktivieren:</p>
                <div class="mfa-code-row">
                    <input
                        type="text"
                        inputmode="numeric"
                        maxlength="6"
                        placeholder="000000"
                        bind:value={mfaCode}
                        class="mfa-input"
                        autocomplete="one-time-code"
                    />
                    <button class="btn-primary" onclick={confirmMfa} disabled={mfaWorking || mfaCode.length < 6}>
                        {mfaWorking ? '…' : 'Bestätigen'}
                    </button>
                    <button class="btn-small" onclick={() => { mfaSetupStep = 'idle'; mfaCode = ''; }}>Abbrechen</button>
                </div>
            {/if}
        </div>

        <!-- ── Passkeys ── -->
        <div class="section" use:klappbar={'system-passkeys'}>
            <div class="section-header">
                <strong>Passkeys</strong>
            </div>
            <PasskeyVerwaltung />
        </div>

        <!-- ── E-Mail / SMTP ── -->
        <div class="section" use:klappbar={'system-smtp'}>
            <div class="section-header">
                <strong>E-Mail (SMTP)</strong>
            </div>

            {#if smtpError}
                <div class="error-bar">{smtpError} <button onclick={() => smtpError = ''}>✕</button></div>
            {/if}
            {#if smtpSuccess}
                <div class="success-bar">{smtpSuccess}</div>
            {/if}

            <div class="smtp-grid">
                <label class="smtp-label">Host
                    <input type="text" bind:value={smtpForm.host} placeholder="smtp.example.com" autocomplete="off" />
                </label>
                <label class="smtp-label smtp-port">Port
                    <input type="number" bind:value={smtpForm.port} min="1" max="65535" />
                </label>
                <label class="smtp-label">Sicherheit
                    <select bind:value={smtpForm.use_tls}>
                        <option value="starttls">STARTTLS (Port 587)</option>
                        <option value="ssl">SSL/TLS (Port 465)</option>
                        <option value="false">Kein TLS (unsicher)</option>
                    </select>
                </label>
                <label class="smtp-label">Benutzername
                    <input type="text" bind:value={smtpForm.username} placeholder="user@example.com" autocomplete="off" />
                </label>
                <label class="smtp-label">
                    Passwort {#if smtpConfig?.password_set}<span class="hint">(gesetzt — leer lassen = nicht ändern)</span>{/if}
                    <div class="smtp-pw-row">
                        <input
                            type={showSmtpPassword ? 'text' : 'password'}
                            bind:value={smtpForm.password}
                            placeholder={smtpConfig?.password_set ? '••••••••' : 'Passwort'}
                            autocomplete="new-password"
                        />
                        <button type="button" class="btn-small" onclick={() => showSmtpPassword = !showSmtpPassword}>
                            {showSmtpPassword ? '🙈' : '👁'}
                        </button>
                    </div>
                </label>
                <label class="smtp-label">Absender-E-Mail
                    <input type="email" bind:value={smtpForm.from_email} placeholder="noreply@example.com" />
                </label>
                <label class="smtp-label">Absender-Name
                    <input type="text" bind:value={smtpForm.from_name} placeholder="ConvoyPlan" />
                </label>
            </div>

            <div style="margin-top:1rem; display:flex; gap:.5rem; flex-wrap:wrap;">
                <button class="btn-primary" onclick={saveSmtp} disabled={smtpSaving}>
                    {smtpSaving ? '…' : 'Speichern'}
                </button>
                <button class="btn-secondary" onclick={testSmtp} disabled={smtpTesting || !smtpConfig?.configured}>
                    {smtpTesting ? 'Teste…' : 'Verbindung testen'}
                </button>
            </div>
        </div>

        <!-- ── Rückläufer (IMAP) ── -->
        <div class="section" use:klappbar={'system-ruecklaeufer'}>
            <div class="section-header">
                <strong>Rückläufer (IMAP)</strong>
                {#if emailSperren.length > 0}
                    <span class="kopf-status">{emailSperren.length} gesperrt</span>
                {/if}
            </div>
            <p class="hint">
                Liest stündlich das Absenderpostfach und sperrt Adressen, die mit „Undelivered Mail
                Returned to Sender" endgültig zurückgekommen sind — an sie geht danach keine Mail mehr.
                Das Postfach wird nur gelesen: nichts wird markiert, verschoben oder gelöscht. Gezählt
                werden nur Rückläufer zu Mails von ConvoyPlan.
            </p>

            {#if imapError}
                <div class="error-bar">{imapError} <button onclick={() => imapError = ''}>✕</button></div>
            {/if}
            {#if imapSuccess}
                <div class="success-bar">{imapSuccess}</div>
            {/if}

            <div class="smtp-grid">
                <label class="smtp-label">Host
                    <input id="imap-host" type="text" bind:value={imapForm.host} placeholder="imap.example.com" autocomplete="off" />
                </label>
                <label class="smtp-label smtp-port">Port
                    <input type="number" bind:value={imapForm.port} min="1" max="65535" />
                </label>
                <label class="smtp-label">Sicherheit
                    <select bind:value={imapForm.use_tls}>
                        <option value="ssl">SSL/TLS (Port 993)</option>
                        <option value="starttls">STARTTLS (Port 143)</option>
                        <option value="false">Kein TLS (unsicher)</option>
                    </select>
                </label>
                <label class="smtp-label">Ordner
                    <input type="text" bind:value={imapForm.folder} placeholder="INBOX" />
                </label>
                <label class="smtp-label">Benutzername
                    <input type="text" bind:value={imapForm.username} placeholder="leer = wie SMTP" autocomplete="off" />
                </label>
                <label class="smtp-label">
                    Passwort {#if imapConfig?.password_set}<span class="hint">(gesetzt — leer lassen = nicht ändern)</span>{:else}<span class="hint">(leer = wie SMTP)</span>{/if}
                    <input type="password" bind:value={imapForm.password} autocomplete="new-password"
                           placeholder={imapConfig?.password_set ? '••••••••' : 'Passwort'} />
                </label>
            </div>

            {#if imapConfig?.configured}
                <p class="hint imap-stand">
                    {#if imapConfig.letzter_fehler}
                        ⚠ Letzter Abruf {imapConfig.letzter_lauf ? fmtDate(imapConfig.letzter_lauf) : ''} fehlgeschlagen: {imapConfig.letzter_fehler}
                    {:else if imapConfig.letzter_lauf}
                        Zuletzt gelesen {fmtDate(imapConfig.letzter_lauf)}{#if imapConfig.letzte_sperren} — {imapConfig.letzte_sperren} neu gesperrt{/if}.
                    {:else}
                        Noch nicht gelesen — der erste Durchgang sieht die letzten 30 Tage durch.
                    {/if}
                </p>
            {/if}

            <div style="margin-top:1rem; display:flex; gap:.5rem; flex-wrap:wrap;">
                <button class="btn-primary" onclick={() => imapAktion('speichern')} disabled={imapArbeitet !== ''}>
                    {imapArbeitet === 'speichern' ? '…' : 'Speichern'}
                </button>
                <button class="btn-secondary" onclick={() => imapAktion('testen')} disabled={imapArbeitet !== '' || !imapConfig?.configured}>
                    {imapArbeitet === 'testen' ? 'Teste…' : 'Verbindung testen'}
                </button>
                <button class="btn-secondary" onclick={() => imapAktion('abrufen')} disabled={imapArbeitet !== '' || !imapConfig?.configured}>
                    {imapArbeitet === 'abrufen' ? 'Lese…' : 'Jetzt abrufen'}
                </button>
            </div>

            <details class="altbestand" data-testid="altbestand">
                <summary>Ältere Rückläufer übernehmen</summary>
                <p class="hint">
                    Mails von vor der Rückläufer-Auswertung tragen das Kennzeichen noch nicht, an dem
                    ConvoyPlan seine eigenen Rückläufer erkennt; der stündliche Abruf übergeht sie deshalb. Hier
                    lassen sie sich einmalig übernehmen, unter strengeren Bedingungen: endgültig
                    zurückgekommen (5.x.x), an den eingestellten Absender, und nur für Adressen, die
                    ConvoyPlan kennt (Konto oder Demo-Anfrage). Gesucht wird ein Jahr zurück; erst die
                    Vorschau, gesperrt wird nur die Auswahl.
                </p>
                <button class="btn-secondary" onclick={altbestandSuchen}
                        disabled={altbestandArbeitet !== '' || !imapConfig?.configured}>
                    {altbestandArbeitet === 'suchen' ? 'Durchsuche…' : 'Postfach durchsuchen'}
                </button>
                {#if altbestand !== null}
                    {#if altbestand.length === 0}
                        <p class="hint">Keine älteren Rückläufer zu bekannten Adressen gefunden.</p>
                    {:else}
                        <table class="user-table sperr-tabelle">
                            <thead>
                                <tr><th></th><th>Adresse</th><th>Grund</th><th>Zuletzt</th></tr>
                            </thead>
                            <tbody>
                                {#each altbestand as fund (fund.email)}
                                    <tr>
                                        <td>
                                            <input type="checkbox" aria-label={`${fund.email} sperren`}
                                                   bind:checked={altbestandAuswahl[fund.email]}
                                                   disabled={fund.schon_gesperrt} />
                                        </td>
                                        <td>
                                            {fund.email}
                                            <span class="hint">({fund.bekannt_als.map((b) => BEKANNT_ALS[b] ?? b).join(', ')}{fund.schon_gesperrt ? ', schon gesperrt' : ''})</span>
                                        </td>
                                        <td title={fund.diagnose ?? ''}>
                                            {fund.status}{#if fund.diagnose}<span class="hint"> — {fund.diagnose}</span>{/if}
                                        </td>
                                        <td class="hint">{fund.zuletzt ? fmtDate(fund.zuletzt) : '–'}{#if fund.anzahl > 1} ({fund.anzahl}×){/if}</td>
                                    </tr>
                                {/each}
                            </tbody>
                        </table>
                        <button class="btn-primary" onclick={altbestandSperren}
                                disabled={altbestandArbeitet !== '' || !Object.values(altbestandAuswahl).some(Boolean)}>
                            {altbestandArbeitet === 'sperren' ? '…' : 'Ausgewählte sperren'}
                        </button>
                    {/if}
                {/if}
            </details>

            <p class="imap-liste-titel"><strong>Gesperrte Adressen</strong></p>
            {#if emailSperren.length === 0}
                <p class="hint">Keine — bisher ist keine Mail endgültig zurückgekommen.</p>
            {:else}
                <table class="user-table sperr-tabelle">
                    <thead>
                        <tr><th>Adresse</th><th>Grund</th><th>Zuletzt</th><th></th></tr>
                    </thead>
                    <tbody>
                        {#each emailSperren as sperre (sperre.id)}
                            <tr>
                                <td>{sperre.email}</td>
                                <td title={sperre.diagnose ?? ''}>
                                    {sperre.status}{#if sperre.diagnose}<span class="hint"> — {sperre.diagnose}</span>{/if}
                                </td>
                                <td class="hint">{fmtDate(sperre.zuletzt_at)}{#if sperre.anzahl > 1} ({sperre.anzahl}×){/if}</td>
                                <td><button class="btn-small" onclick={() => entsperren(sperre)}>Entsperren</button></td>
                            </tr>
                        {/each}
                    </tbody>
                </table>
            {/if}
        </div>
    {/if}
</div>

<!-- ── Benutzer bearbeiten Modal ── -->
{#if showEditUserModal && editingUser}
    <div class="modal-backdrop" onclick={() => (showEditUserModal = false)}>
        <div class="modal" onclick={(e) => e.stopPropagation()}>
            <div class="modal-header">
                <h2>Benutzer bearbeiten</h2>
                <button onclick={() => (showEditUserModal = false)}>✕</button>
            </div>
            <div class="modal-body">
                {#if editUserError}
                    <div class="error-bar" style="margin-bottom:.75rem">{editUserError} <button onclick={() => (editUserError = '')}>✕</button></div>
                {/if}

                <!-- Zugangsdaten -->
                <div class="edit-section">
                    <p class="edit-section-title">Zugangsdaten</p>
                    <div class="ls-form">
                        <div class="name-input-row">
                            <label style="flex:1">Vorname
                                <input type="text" bind:value={editUserForm.first_name} placeholder="Vorname" />
                            </label>
                            <label style="flex:1">Nachname
                                <input type="text" bind:value={editUserForm.last_name} placeholder="Nachname" />
                            </label>
                        </div>
                        <label>E-Mail
                            <input type="email" bind:value={editUserForm.email} placeholder="E-Mail" required />
                        </label>
                        <label>Neues Passwort <span class="hint" style="font-weight:400">(leer = nicht ändern)</span>
                            <input type="password" bind:value={editUserForm.password} placeholder="Neues Passwort" autocomplete="new-password" />
                        </label>
                    </div>
                </div>

                <!-- Organisationen -->
                <div class="edit-section">
                    <p class="edit-section-title">Organisationen</p>

                    <!-- Bestehende Mitgliedschaften -->
                    {#if editingUser.orgs.length > 0}
                        <div class="org-memberships">
                            {#each editingUser.orgs as org}
                                <div class="org-membership-row">
                                    <span class="org-name">{org.name}</span>
                                    <span class="tag">{org.role}</span>
                                    <button class="btn-small danger" onclick={() => removeUserFromOrg(org.id)} title="Entfernen">✕</button>
                                </div>
                            {/each}
                        </div>
                    {:else}
                        <p class="hint" style="margin-bottom:.5rem">Noch keiner Organisation zugeordnet.</p>
                    {/if}

                    <!-- Neue Zuordnung -->
                    {#if allOrgsForModal.length > 0}
                        {@const availableOrgs = allOrgsForModal.filter(o => !editingUser!.orgs.some(m => m.id === o.id))}
                        {#if availableOrgs.length > 0}
                            <div class="add-org-row">
                                <select bind:value={addOrgForm.org_id} class="org-select">
                                    <option value="">Organisation wählen…</option>
                                    {#each availableOrgs as o}
                                        <option value={o.id}>{o.name} ({o.slug})</option>
                                    {/each}
                                </select>
                                <select bind:value={addOrgForm.role} class="role-select">
                                    <option value="beobachter">Beobachter</option>
                                    <option value="fahrer">Fahrer</option>
                                    <option value="planer">Planer</option>
                                    <option value="admin">Admin</option>
                                </select>
                                <button class="btn-small" onclick={addUserToOrg} disabled={addOrgWorking || !addOrgForm.org_id}>
                                    {addOrgWorking ? '…' : '+ Zuordnen'}
                                </button>
                            </div>
                        {/if}
                    {/if}
                </div>

                <!-- Datenschutz (DSGVO) -->
                <div class="edit-section">
                    <p class="edit-section-title">Datenschutz (DSGVO)</p>
                    <div class="dsgvo-actions">
                        <button class="btn-small" onclick={() => exportUserData(editingUser!)} disabled={dsgvoWorking}>
                            ⬇ Daten exportieren
                        </button>
                        <button class="btn-small danger" onclick={() => eraseUserData(editingUser!)} disabled={dsgvoWorking}>
                            🗑 Daten löschen (Art. 17)
                        </button>
                    </div>
                    <p class="hint" style="margin-top:.4rem">
                        Export = alle gespeicherten Daten als JSON (Art. 15). Löschen entfernt den
                        Benutzer samt abhängiger Daten; der Audit-Trail wird pseudonymisiert beibehalten.
                    </p>
                </div>
            </div>
            <div class="modal-footer">
                <button onclick={() => (showEditUserModal = false)}>Schließen</button>
                <button class="btn-primary" onclick={saveEditUser} disabled={editUserSaving || !editUserForm.email}>
                    {editUserSaving ? 'Speichern…' : 'Zugangsdaten speichern'}
                </button>
            </div>
        </div>
    </div>
{/if}

<!-- ── Organisation anlegen Modal ── -->
{#if showCreateOrgModal}
    <div class="modal-backdrop" onclick={() => (showCreateOrgModal = false)}>
        <div class="modal" style="max-width:440px" onclick={(e) => e.stopPropagation()}>
            <div class="modal-header">
                <h2>Organisation anlegen</h2>
                <button onclick={() => (showCreateOrgModal = false)}>✕</button>
            </div>
            <div class="modal-body">
                {#if createOrgError}
                    <div class="error-bar" style="margin-bottom:.75rem">{createOrgError} <button onclick={() => (createOrgError = '')}>✕</button></div>
                {/if}
                <div class="ls-form">
                    <label>Name *
                        <input
                            type="text"
                            bind:value={createOrgForm.name}
                            placeholder="z.B. Johanniter Peißenberg"
                            oninput={onOrgNameInput}
                            required
                        />
                    </label>
                    <label>Code (Slug) *
                        <input
                            type="text"
                            bind:value={createOrgForm.slug}
                            placeholder="z.B. jpbg"
                            maxlength="8"
                            oninput={(e) => {
                                createOrgForm.slugManual = true;
                                createOrgForm.slug = (e.target as HTMLInputElement).value
                                    .toLowerCase().replace(/[^a-z0-9-]/g, '');
                            }}
                            required
                        />
                        <span class="hint" style="font-weight:400;margin-top:.15rem">4–8 Zeichen, wie bei HiOrg (wird automatisch aus dem Namen generiert)</span>
                    </label>
                </div>
            </div>
            <div class="modal-footer">
                <button onclick={() => (showCreateOrgModal = false)}>Abbrechen</button>
                <button class="btn-primary" onclick={createOrg}
                    disabled={createOrgSaving || !createOrgForm.name.trim() || !createOrgForm.slug.trim()}>
                    {createOrgSaving ? 'Anlegen…' : 'Organisation anlegen'}
                </button>
            </div>
        </div>
    </div>
{/if}

<!-- ── Kartengebiet einer Organisation ── -->
{#if gebietOrg}
    <div class="modal-backdrop" onclick={() => (gebietOrg = null)}>
        <div class="modal" style="max-width:480px" role="dialog" aria-label="Kartengebiet" onclick={(e) => e.stopPropagation()}>
            <div class="modal-header">
                <h2>Kartengebiet — {gebietOrg.name}</h2>
                <button onclick={() => (gebietOrg = null)}>✕</button>
            </div>
            <div class="modal-body">
                {#if gebietFehler}
                    <div class="error-bar" style="margin-bottom:.75rem">{gebietFehler} <button onclick={() => (gebietFehler = '')}>✕</button></div>
                {/if}
                <p class="hint" style="margin-top:0">
                    Außerhalb der freigegebenen Länder lehnt die Instanz Start, Ziel und Wegpunkte ab, und
                    die Route verlässt das Gebiet nicht — auch nicht für eine Abkürzung durchs Nachbarland.
                    Live-Tracking ist davon nicht betroffen.
                </p>
                <div class="ls-form">
                    <label class="radio-zeile">
                        <input type="radio" bind:group={gebietModus} value="standard" />
                        Standard dieser Instanz
                        ({gebietAuswahl ? (gebietAuswahl.standard ? gebietAuswahl.standard.map((l) => l.name).join(', ') : 'ganze Region') : '…'})
                    </label>
                    <label class="radio-zeile">
                        <input type="radio" bind:group={gebietModus} value="alle" />
                        Ganze geladene Region
                    </label>
                    <label class="radio-zeile">
                        <input type="radio" bind:group={gebietModus} value="laender" />
                        Nur diese Länder:
                    </label>
                </div>
                {#if gebietLaedt}
                    <p class="hint">Lade Länder der Region…</p>
                {:else if gebietAuswahl}
                    <div class="gebiet-laender" class:aus={gebietModus !== 'laender'}>
                        {#each gebietAuswahl.laender as land (land.pfad)}
                            <label>
                                <input
                                    type="checkbox"
                                    value={land.pfad}
                                    bind:group={gebietLaender}
                                    disabled={gebietModus !== 'laender'}
                                />
                                {land.name}
                            </label>
                        {/each}
                    </div>
                {/if}
            </div>
            <div class="modal-footer">
                <button onclick={() => (gebietOrg = null)}>Abbrechen</button>
                <button class="btn-primary" onclick={gebietSpeichern}
                    disabled={gebietSpeichert || (gebietModus === 'laender' && gebietLaender.length === 0)}>
                    {gebietSpeichert ? 'Speichern…' : 'Speichern'}
                </button>
            </div>
        </div>
    </div>
{/if}

<!-- ── Edit Org Owner Modal ── -->
{#if showEditOrgModal && editingOrg}
    <div class="modal-backdrop" onclick={() => (showEditOrgModal = false)}>
        <div class="modal" style="max-width:440px" onclick={(e) => e.stopPropagation()}>
            <div class="modal-header">
                <h2>Inhaber ändern</h2>
                <button onclick={() => (showEditOrgModal = false)}>✕</button>
            </div>
            <div class="modal-body">
                <p class="hint" style="margin-bottom:.75rem">Organisation: <strong>{editingOrg.name}</strong></p>
                {#if editOrgError}
                    <div class="error-bar" style="margin-bottom:.75rem">{editOrgError} <button onclick={() => (editOrgError = '')}>✕</button></div>
                {/if}
                <div class="ls-form">
                    <label>Neuer Inhaber *
                        <select bind:value={editOrgOwnerId}>
                            <option value="">– Benutzer wählen –</option>
                            {#each users as u}
                                <option value={u.id}>{u.email}</option>
                            {/each}
                        </select>
                    </label>
                </div>
            </div>
            <div class="modal-footer">
                <button onclick={() => (showEditOrgModal = false)}>Abbrechen</button>
                <button class="btn-primary" onclick={saveOrgOwner}
                    disabled={editOrgSaving || !editOrgOwnerId}>
                    {editOrgSaving ? 'Speichern…' : 'Speichern'}
                </button>
            </div>
        </div>
    </div>
{/if}

<!-- ── Leitstelle Modal ── -->
{#if showLsModal}
    <LeitstelleDialog
        titel={editingLs ? 'Leitstelle bearbeiten' : 'Neue Leitstelle'}
        bind:form={lsForm}
        bind:areaSel
        fehler={lsDialogFehler}
        onschliessen={() => { showLsModal = false; lsDialogFehler = ''; }}
        initialGeo={editingGeo}
        initialCodes={editingLs?.district_codes ?? []}
        {takenCodes}
        {takenOwnerByCode}
        bestand={lsGeojson}
        ausgenommen={editingLs ? [editingLs.id] : []}
        importieren={editingLs ? importiereGrenze : undefined}
        pickerKey={areaPickerKey}
    >
        {#snippet aktionen({ gueltig })}
            <button type="button" class="btn-primary" onclick={saveLs} disabled={!gueltig || lsSpeichert}>
                {lsSpeichert ? 'Speichert …' : 'Speichern'}
            </button>
        {/snippet}
    </LeitstelleDialog>
{/if}
{:else if $auth.ready}
    <SuperadminLogin onsuccess={handleAuthenticated} />
{/if}

<style>
    :global(body) { margin: 0; font-family: system-ui, sans-serif; background: var(--bg); color: var(--text-1); }
    /* Eine Breite für alle Reiter: die Systemübersicht behält bei dieser Breite
       ihre dreispaltigen Diagramme, und Kopfzeile/Reiterleiste bleiben beim
       Reiterwechsel an Ort und Stelle. */
    .admin-page { max-width: var(--admin-width, 1120px); margin: 0 auto; padding: 2rem 1rem; }
    .admin-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 1rem; }
    h1 { margin: 0; font-size: var(--text-lg); }
    .back-link { color: var(--text-2); font-size: var(--text-sm); text-decoration: none; }
    .back-link:hover { color: var(--text-1); }
    .header-actions { display: flex; align-items: center; gap: 1rem; }
    .saison-knopf { background: none; border: 1px solid var(--border); border-radius: 6px; padding: .3rem .6rem; cursor: pointer; font-size: var(--text-sm); }
    .saison-knopf[aria-pressed='true'] { border-color: var(--color-primary); }
    .logout-btn {
        padding: .4rem .8rem;
        background: var(--surface-2);
        color: var(--text-1);
        border: 1px solid var(--border);
        border-radius: 6px;
        font-size: var(--text-sm);
        cursor: pointer;
    }
    .logout-btn:hover { background: var(--surface-1); border-color: var(--color-primary); color: var(--color-primary); }

    /* Die Leiste selbst (Scrollen, Überlauf) steht in TabLeiste.svelte. */
    .tab { flex: 0 0 auto; white-space: nowrap; padding: .5rem 1rem; background: none; border: none; cursor: pointer; font-size: var(--text-sm); color: var(--text-2); border-radius: 4px 4px 0 0; margin-bottom: -1px; }
    .tab.active { color: var(--color-primary); background: var(--surface-2); font-weight: 600; border-bottom: 2px solid var(--color-primary); }

    .error-bar { background: var(--color-primary-hover); color: white; padding: .4rem .75rem; border-radius: 4px; margin-bottom: 1rem; display: flex; justify-content: space-between; }
    .warn-bar { background: rgba(200,140,20,.12); border: 1px solid rgba(200,140,20,.45); color: var(--text, inherit); padding: .6rem .75rem; border-radius: 4px; line-height: 1.5; }
    .error-bar button { background: none; border: none; color: white; cursor: pointer; }
    /* overflow-x: Breite Tabellen scrollen innerhalb der Karte statt rechts
       über den Kartenrand hinauszulaufen. */
    .section { background: var(--surface-1); border: 1px solid var(--border); border-radius: 8px; padding: 1rem; margin-bottom: 1rem; box-shadow: var(--shadow); overflow-x: auto; -webkit-overflow-scrolling: touch; }
    .section-header { display: flex; flex-wrap: wrap; gap: .5rem; justify-content: space-between; align-items: center; margin-bottom: .75rem; font-size: var(--text-sm); font-weight: 500; color: var(--text-1); }
    /* Titel + Statusabzeichen bleiben beieinander, statt auseinandergezogen zu werden. */

    .create-form { display: flex; flex-direction: column; gap: .5rem; margin-bottom: 1rem; padding: .75rem; background: var(--surface-2); border-radius: 6px; border: 1px solid var(--border); max-width: var(--admin-field, 34rem); }
    .create-form input { padding: .5rem .75rem; border-radius: 6px; border: 1px solid var(--border); background: var(--surface-1); color: var(--text-1); font-size: var(--text-sm); }
    .create-form input:focus { outline: none; border-color: var(--color-primary); }
    .create-form button[type="submit"] { align-self: flex-start; padding: .5rem 1rem; background: #6B7F4D; color: white; border: none; border-radius: 6px; cursor: pointer; font-weight: 600; font-size: var(--text-sm); }
    .pw-input-row { display: flex; align-items: center; gap: .3rem; }
    .pw-input-row .pw-field { flex: 1; }
    .org-input-row { display: flex; gap: .5rem; align-items: center; }
    .create-pw-hint { margin: 0; font-size: var(--text-sm); color: var(--text-2); line-height: 1.4; }
    .name-input-row { display: flex; gap: .5rem; }
    .name-input-row input { flex: 1; min-width: 0; }
    .create-actions { display: flex; gap: .5rem; flex-wrap: wrap; align-items: center; }
    .btn-invite { padding: .5rem 1rem; background: #3d6080; color: white; border: none; border-radius: 6px; cursor: pointer; font-weight: 600; font-size: var(--text-sm); }
    .btn-invite:hover:not(:disabled) { background: #4d77a0; }
    .btn-invite:disabled { opacity: .45; cursor: not-allowed; }
    .checkbox-label { display: flex; align-items: center; gap: .4rem; font-size: var(--text-sm); color: var(--text-2); cursor: pointer; }
    .user-table { width: 100%; border-collapse: collapse; font-size: var(--text-sm); }
    .user-table th { text-align: left; padding: .5rem; color: var(--text-muted); font-size: var(--text-xs); text-transform: uppercase; letter-spacing: .04em; border-bottom: 1px solid var(--border); }
    .user-table td { padding: .5rem; border-bottom: 1px solid var(--border); vertical-align: middle; color: var(--text-2); }
    /* Lange E-Mails (z. B. Demo-Adressen) dürfen umbrechen, damit die
       Tabelle nicht breiter als die Karte wird. */
    .user-table td.email-cell { overflow-wrap: anywhere; }
    .user-filter { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; margin-bottom: .75rem; }
    .user-filter input, .user-filter select { padding: .4rem .6rem; border-radius: 6px; border: 1px solid var(--border); background: var(--surface-1); color: var(--text-1); font-size: var(--text-sm); }
    .user-filter input { flex: 1 1 16rem; min-width: 0; }
    .user-filter input:focus, .user-filter select:focus { outline: none; border-color: var(--color-primary); }
    .sort-th { all: unset; cursor: pointer; display: inline-flex; gap: .3rem; align-items: center; color: inherit; font: inherit; text-transform: inherit; letter-spacing: inherit; }
    .sort-th:hover, .sort-th.active { color: var(--text-1); }
    .sort-th:focus-visible { outline: 2px solid var(--color-primary); outline-offset: 2px; border-radius: 3px; }
    .sort-arrow { opacity: .5; font-size: .85em; }
    .sort-th.active .sort-arrow { opacity: 1; }
    .user-table tr.inactive td { opacity: .45; }
    .user-table tr.group-divider-row td {
        padding: .6rem .5rem .35rem;
        color: #d97706;
        font-size: var(--text-xs);
        text-transform: uppercase;
        letter-spacing: .04em;
        font-weight: 600;
        border-bottom: 1px solid color-mix(in srgb, #d97706 35%, transparent);
        background: color-mix(in srgb, #d97706 6%, transparent);
    }
    .user-table tr.demo-row td { background: color-mix(in srgb, #d97706 4%, transparent); }
    .user-table tr.demo-row td:first-child { border-left: 2px solid color-mix(in srgb, #d97706 50%, transparent); }
    .orgs-cell { display: flex; flex-wrap: wrap; gap: .25rem; align-items: center; min-height: 1.4rem; }
    .tag { display: inline-block; padding: .1rem .35rem; background: var(--surface-2); border: 1px solid var(--border); border-radius: 3px; font-size: var(--text-xs); color: var(--text-2); }
    .mfa-on { display: inline-block; padding: .1rem .4rem; background: rgba(39,174,96,.18); color: #2c9c4e; border: 1px solid rgba(39,174,96,.35); border-radius: 3px; font-size: var(--text-xs); font-weight: 600; }
    .toggle-btn { padding: .2rem .5rem; border-radius: 3px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-2); font-size: var(--text-xs); cursor: pointer; }
    .toggle-btn.on { background: rgba(107,127,77,.3); border-color: #6B7F4D; color: #a8c070; }
    .actions-cell { white-space: nowrap; }
    .actions-cell > div { display: flex; gap: .3rem; }
    .generated-pw-box { display: flex; align-items: center; gap: .3rem; margin-top: .3rem; padding: .3rem .4rem; background: var(--surface-2); border: 1px solid var(--border); border-radius: 4px; flex-wrap: nowrap; }
    .generated-pw-label { font-size: var(--text-xs); color: var(--text-muted); white-space: nowrap; }
    .generated-pw { font-size: var(--text-xs); color: var(--text-1); user-select: all; letter-spacing: .03em; }
    .btn-tiny { padding: .1rem .25rem; font-size: .65rem; border-radius: 3px; border: 1px solid var(--border); background: transparent; color: var(--text-2); cursor: pointer; line-height: 1; }
    .btn-tiny:hover { background: var(--surface-1); }
    .hint { color: var(--text-muted); font-size: var(--text-sm); }
    .dsgvo-actions { display: flex; gap: .5rem; flex-wrap: wrap; }
    code { background: var(--surface-2); padding: .1rem .3rem; border-radius: 3px; font-size: var(--text-xs); font-family: monospace; color: var(--text-1); }

    .btn-small { padding: .2rem .5rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-2); cursor: pointer; }
    .btn-small:hover { background: var(--surface-1); }
    .btn-small.danger { border-color: var(--color-primary); color: var(--color-primary); }
    .btn-small.active { background: #e74c3c; color: white; border-color: #e74c3c; }
    .btn-small.primary { background: #2563eb; color: #fff; border-color: #2563eb; }
    .btn-primary { padding: .5rem 1rem; background: var(--color-primary); color: white; border: none; border-radius: 6px; font-weight: 600; cursor: pointer; font-size: var(--text-sm); }
    .btn-primary:disabled { opacity: .5; cursor: not-allowed; }
    .btn-primary:hover:not(:disabled) { background: var(--color-primary-hover); }
    .btn-danger-small { padding: .2rem .6rem; font-size: var(--text-xs); border-radius: 3px; border: 1px solid #e74c3c; background: transparent; color: #e74c3c; cursor: pointer; }
    .btn-danger-small:hover:not(:disabled) { background: #e74c3c; color: white; }
    .btn-danger-small:disabled { opacity: .5; cursor: not-allowed; }

    /* API-Keys */
    .form-row { display: flex; gap: 1rem; align-items: center; }
    .form-row label { display: flex; flex-direction: column; gap: .25rem; font-size: var(--text-xs); color: var(--text-muted); }
    .form-row input, .form-row select { padding: .4rem .5rem; border: 1px solid var(--border); border-radius: 4px; background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); }
    .key-reveal { background: var(--surface-2); border: 1px solid var(--color-primary); border-radius: 6px; padding: .75rem; margin-bottom: 1rem; font-size: var(--text-sm); }
    .key-reveal-row { display: flex; align-items: center; gap: .5rem; margin-top: .5rem; flex-wrap: wrap; }
    .key-reveal-row code { word-break: break-all; flex: 1; min-width: 200px; }

    /* Modal */
    /* `100dvh` statt `vh`: iOS Safari rechnet `vh` gegen die Anzeigefläche mit
       eingefahrener Adressleiste — ein Dialog über die volle `vh`-Höhe endet
       hinter der Leiste. `vh` bleibt als Rückfall für Browser ohne `dvh`. */
    .modal-backdrop { position: fixed; inset: 0; height: 100vh; height: 100dvh; background: rgba(0,0,0,.6); display: flex; align-items: center; justify-content: center; padding: 1rem; padding-bottom: calc(1rem + env(safe-area-inset-bottom)); z-index: 100; }
    .modal { background: var(--surface-1); border: 1px solid var(--border); border-radius: 8px; width: 600px; max-width: 100%; max-height: 100%; display: flex; flex-direction: column; color: var(--text-1); box-shadow: 0 8px 32px rgba(0,0,0,.3); }
    .modal-header { display: flex; justify-content: space-between; align-items: center; padding: 1rem; border-bottom: 1px solid var(--border); }
    .modal-header h2 { margin: 0; font-size: var(--text-base); }
    .modal-header button { background: none; border: none; font-size: 1.1rem; cursor: pointer; color: var(--text-muted); }
    .modal-header button:hover { color: var(--text-1); }
    .modal-body { padding: 1rem; overflow-y: auto; overscroll-behavior: contain; flex: 1; min-height: 0; }
    .modal-footer { padding: .75rem 1rem; border-top: 1px solid var(--border); display: flex; justify-content: flex-end; gap: .5rem; }
    .ls-form { display: flex; flex-direction: column; gap: .75rem; }
    .ls-form label { display: flex; flex-direction: column; gap: .3rem; font-size: var(--text-sm); font-weight: 600; color: var(--text-2); }
    .ls-form input { padding: .5rem .75rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); font-weight: 400; }
    .ls-form input::placeholder { color: var(--text-muted); }
    .ls-form input:focus { outline: none; border-color: var(--color-primary); }

    /* Branding und E-Mail-Template liegen in denselben Karten wie die übrigen
       Reiter — nur die Eingabefelder bleiben auf Lesebreite begrenzt. */
    .branding-panel h3 { margin: 0 0 .5rem; font-size: var(--text-sm); color: var(--text-2); font-weight: 600; }
    .bf-section { margin-bottom: 1.5rem; }
    .bf-label { display: flex; flex-direction: column; gap: .25rem; font-size: var(--text-sm); color: var(--text-2); }
    /* Einzeilige Felder auf Lesebreite; das HTML-Template darf die Karte füllen. */
    .bf-label input[type="text"] { padding: .5rem .75rem; border: 1px solid var(--border); border-radius: 6px; font-size: var(--text-base); width: 100%; max-width: var(--admin-field, 34rem); box-sizing: border-box; background: var(--surface-2); color: var(--text-1); }
    .bf-label input[type="text"]:focus { outline: none; border-color: var(--color-primary); }
    .bf-sublabel { font-size: var(--text-xs); color: var(--text-muted); margin-bottom: .25rem; display: block; }
    .success-bar { background: rgba(107,127,77,.15); border: 1px solid rgba(107,127,77,.4); color: #a8c070; padding: .4rem .75rem; border-radius: 4px; margin-bottom: 1rem; font-size: var(--text-sm); }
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
    .update-grid { display: flex; flex-direction: column; gap: .6rem; }
    .update-row { display: flex; align-items: center; gap: .75rem; font-size: var(--text-sm); }
    .update-label { width: 130px; color: var(--text-muted); font-size: var(--text-xs); text-transform: uppercase; letter-spacing: .04em; flex-shrink: 0; }
    .channel-toggle { display: inline-flex; border: 1px solid var(--border); border-radius: 5px; overflow: hidden; }
    .channel-btn { padding: .3rem .9rem; font-size: var(--text-sm); background: var(--surface-2); color: var(--text-2); border: none; cursor: pointer; }
    .channel-btn + .channel-btn { border-left: 1px solid var(--border); }
    .channel-btn.active { background: var(--color-primary); color: #fff; }
    .channel-btn:disabled { opacity: .6; cursor: default; }
    /* ── Kennzahlen im Demo-Tab ────────────────────────────────────────────
       auto-fit statt fester Spaltenzahl: auf dem Telefon eine Spalte, auf dem
       Schreibtisch so viele wie hineinpassen — ohne eigene Breakpoints. */
    .kpi-grid {
        display: grid;
        /* Auf dem Telefon zwei Spalten statt acht gestapelter Karten — eine
           Übersicht, für die man scrollen muss, ist keine. Ab Tablet-Breite
           feste 4×2 statt auto-fit: Sonst stünden sechs Kacheln oben und zwei
           verloren darunter. grid-auto-rows gleicht die Zeilenhöhen an, damit
           unterschiedlich lange Unterzeilen keine Treppe erzeugen. */
        grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
        grid-auto-rows: 1fr;
        gap: .75rem;
    }
    @media (min-width: 760px) {
        .kpi-grid { grid-template-columns: repeat(4, 1fr); }
    }
    .kpi {
        display: flex;
        flex-direction: column;
        gap: .15rem;
        padding: .85rem 1rem;
        border: 1px solid var(--border);
        border-radius: 6px;
        background: var(--surface-2);
    }
    .kpi-value { font-size: 1.6rem; font-weight: 700; line-height: 1.1; color: var(--text-1); }
    .kpi-label { font-size: var(--text-sm); font-weight: 600; color: var(--text-1); }
    .kpi-sub { font-size: var(--text-xs); color: var(--text-muted); line-height: 1.4; }
    /* Nur für Zahlen, die im Normalbetrieb 0 sind — sonst wäre das Hervorheben
       Dauerzustand und damit wertlos. */
    .kpi-attention { border-color: rgba(180,60,40,.45); }
    .kpi-attention .kpi-value { color: var(--color-primary); }

    /* Status in der Kopfzeile: klebt am Titel, Knöpfe bleiben rechts. */
    .kopf-status { margin-right: auto; }
    .badge { display: inline-block; padding: .15rem .5rem; border-radius: 3px; font-size: var(--text-xs); font-weight: 600; }

    /* ── Meldungen ──────────────────────────────────────────────────────── */
    /* Hinweis am Reiter „System" (systemHinweis): gleiche Form wie der Zähler,
       Farbe wie das Abzeichen in der Kopfzeile der betroffenen Karte. */
    .tab-hinweis { display: inline-block; min-width: 1.1rem; margin-left: .35rem; padding: .05rem .3rem; border-radius: 999px; font-size: .65rem; font-weight: 700; line-height: 1.5; text-align: center; color: #fff; }
    .tab-hinweis.update, .tab-hinweis.laeuft { background: #c46a1a; }
    .tab-hinweis.warn { background: var(--color-primary); }
    .tab-zaehler { display: inline-block; margin-left: .35rem; padding: .05rem .35rem; border-radius: 999px; background: var(--color-primary); color: #fff; font-size: .65rem; font-weight: 700; line-height: 1.5; }
    .meldungs-filter { display: flex; gap: .6rem; align-items: center; flex-wrap: wrap; margin: .9rem 0 .75rem; }
    .meldungs-filter select { padding: .3rem .5rem; border: 1px solid var(--border); border-radius: 4px; background: var(--surface-1); color: var(--text-1); font-size: var(--text-sm); }
    /* Liste links, Detail rechts — erst ab Tablettbreite. Darunter stehen beide
       untereinander, sonst wird das Bildschirmfoto unlesbar schmal. */
    .meldungs-layout { display: grid; grid-template-columns: 1fr; gap: 1rem; }
    @media (min-width: 900px) { .meldungs-layout { grid-template-columns: minmax(0, 1fr) minmax(0, 1.1fr); align-items: start; } }
    .meldungs-liste { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: .35rem; max-height: 34rem; overflow-y: auto; }
    .meldungs-zeile { width: 100%; text-align: left; display: flex; flex-direction: column; gap: .25rem; padding: .55rem .65rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); cursor: pointer; font: inherit; }
    .meldungs-zeile:hover { background: var(--surface-1); }
    .meldungs-zeile.aktiv { border-color: var(--color-primary); background: var(--surface-1); }
    .m-kopf { display: flex; align-items: center; gap: .4rem; }
    .m-titel { flex: 1; min-width: 0; font-size: var(--text-sm); font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .m-meta { display: flex; flex-wrap: wrap; gap: .4rem; align-items: center; font-size: var(--text-xs); color: var(--text-muted); }
    .prio { padding: .05rem .35rem; border-radius: 3px; border: 1px solid var(--border); font-weight: 600; }
    .prio-hoch { color: #d97706; border-color: rgba(217,119,6,.45); }
    .prio-kritisch { color: var(--color-primary); border-color: rgba(180,60,40,.5); }
    .meldungs-detail { border: 1px solid var(--border); border-radius: 8px; padding: .9rem; background: var(--surface-2); }
    .d-kopf { display: flex; align-items: flex-start; justify-content: space-between; gap: .5rem; }
    .d-kopf h3 { margin: 0 0 .5rem; font-size: var(--text-base); line-height: 1.35; overflow-wrap: anywhere; }
    .d-steuerung { display: flex; gap: .75rem; align-items: flex-end; flex-wrap: wrap; margin-bottom: .75rem; }
    .d-steuerung label { display: flex; flex-direction: column; gap: .2rem; font-size: var(--text-xs); color: var(--text-muted); }
    .d-steuerung select { padding: .3rem .5rem; border: 1px solid var(--border); border-radius: 4px; background: var(--surface-1); color: var(--text-1); font-size: var(--text-sm); }
    .d-gemeldet { font-size: var(--text-xs); color: var(--text-muted); padding-bottom: .35rem; }
    /* `pre-wrap`: die Beschreibung kommt oft als nummerierte Schrittfolge —
       ohne die Zeilenumbrüche wird daraus ein Absatz und die Reihenfolge
       unlesbar. */
    .d-beschreibung { white-space: pre-wrap; overflow-wrap: anywhere; font-size: var(--text-sm); line-height: 1.55; color: var(--text-1); background: var(--surface-1); border: 1px solid var(--border); border-radius: 6px; padding: .6rem .7rem; margin: 0 0 .75rem; }
    .d-bild { margin-bottom: .75rem; }
    .d-bild img { width: 100%; max-height: 22rem; object-fit: contain; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-1); display: block; }
    .d-bild .hint { display: block; margin-top: .25rem; font-size: var(--text-xs); }
    .d-umgebung { display: grid; grid-template-columns: 7rem minmax(0, 1fr); gap: .25rem .7rem; margin: 0 0 .75rem; font-size: var(--text-xs); }
    .d-umgebung dt { color: var(--text-muted); }
    .d-umgebung dd { margin: 0; color: var(--text-2); overflow-wrap: anywhere; }
    .d-umgebung .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
    .d-notiz { display: flex; flex-direction: column; gap: .25rem; font-size: var(--text-xs); color: var(--text-muted); }
    .d-notiz textarea { width: 100%; padding: .45rem .55rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-1); color: var(--text-1); font: inherit; font-size: var(--text-sm); resize: vertical; }
    .d-aktionen { display: flex; gap: .5rem; margin-top: .5rem; }
    .d-notiz em { font-style: normal; color: var(--text-muted); }
    .d-antwort { margin-bottom: .1rem; }
    .d-antwort span { color: var(--text-1); }
    .d-benachrichtigung { margin: .3rem 0 0; font-size: var(--text-xs); color: var(--text-muted); }
    .d-ungespeichert { margin: .3rem 0 0; font-size: var(--text-xs); color: var(--color-primary); font-weight: 600; }
    .d-antwort + .d-benachrichtigung + .d-aktionen,
    .d-antwort + .d-ungespeichert + .d-benachrichtigung + .d-aktionen { margin-bottom: 1rem; }
    .badge-ok { background: rgba(107,127,77,.2); color: #a8c070; border: 1px solid rgba(107,127,77,.4); }
    .badge-update { background: rgba(210,120,30,.2); color: #e8a050; border: 1px solid rgba(210,120,30,.4); }
    .badge-warn { background: rgba(180,60,40,.15); color: var(--color-primary); border: 1px solid rgba(180,60,40,.3); }
    /* „verwaist" ist ein Ordnungshinweis, keine Warnung — gedämpft statt rot. */
    .badge-muted { background: var(--surface-2); color: var(--text-2); border: 1px solid var(--border); }
    .module-cell { white-space: normal; }
    .modul-chip { margin: .1rem .2rem .1rem 0; padding: .15rem .45rem; font-size: var(--text-xs); border-radius: 999px; border: 1px solid var(--border); background: var(--surface-2); color: var(--text-muted); cursor: pointer; }
    .modul-chip.an { color: var(--text); border-color: var(--color-primary); }
    .modul-chip:disabled { opacity: .5; cursor: wait; }
    .ls-form .radio-zeile { flex-direction: row; align-items: center; gap: .4rem; font-weight: 400; }
    .gebiet-laender { display: grid; grid-template-columns: repeat(auto-fill, minmax(10rem, 1fr)); gap: .25rem .75rem; margin: .25rem 0 0 1.4rem; max-height: 16rem; overflow-y: auto; }
    .gebiet-laender.aus { opacity: .5; }
    .gebiet-laender label { display: flex; align-items: center; gap: .35rem; font-size: var(--text-sm); }
    .spinner { display: inline-block; width: 12px; height: 12px; border: 2px solid rgba(255,255,255,.3); border-top-color: white; border-radius: 50%; animation: spin .7s linear infinite; vertical-align: middle; margin-right: .3rem; }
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
    .mfa-code-row { display: flex; align-items: center; gap: .5rem; flex-wrap: wrap; }
    .mfa-input { width: 120px; padding: .4rem .6rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font-size: var(--text-base); text-align: center; letter-spacing: .15em; font-family: monospace; }
    .mfa-setup-qr { display: flex; align-items: flex-start; gap: 1.5rem; flex-wrap: wrap; margin-bottom: .5rem; }
    .qr-img { border-radius: 6px; border: 4px solid white; }
    .mfa-secret-box { display: flex; flex-direction: column; gap: .5rem; }
    .mfa-secret { display: block; font-size: 13px; letter-spacing: .08em; word-break: break-all; background: var(--surface-2); border: 1px solid var(--border); border-radius: 4px; padding: .4rem .6rem; }
    .imap-stand { margin-top: .75rem; }
    .imap-liste-titel { margin: 1.25rem 0 .5rem; }
    .altbestand { margin-top: 1rem; }
    .altbestand summary { cursor: pointer; font-weight: 600; }
    .altbestand > button, .altbestand > table { margin-top: .5rem; }
    .sperr-tabelle td { overflow-wrap: anywhere; }
    .smtp-grid { display: grid; grid-template-columns: 1fr 1fr; gap: .75rem; max-width: var(--admin-field, 34rem); }
    @media (max-width: 600px) { .smtp-grid { grid-template-columns: 1fr; } }
    .smtp-port { grid-column: span 1; }
    .smtp-label { display: flex; flex-direction: column; gap: .3rem; font-size: var(--text-sm); font-weight: 500; color: var(--text-2); }
    .smtp-label input, .smtp-label select { padding: .4rem .6rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); }
    .smtp-pw-row { display: flex; gap: .3rem; }
    .smtp-pw-row input { flex: 1; }
    .success-btn { background: rgba(107,127,77,.2) !important; color: #a8c070 !important; border-color: rgba(107,127,77,.4) !important; }
    @keyframes spin { to { transform: rotate(360deg); } }

    .license-status-row { display: flex; align-items: center; margin-bottom: .25rem; }
    .uuid-code { font-size: var(--text-xs); font-family: monospace; word-break: break-all; background: var(--surface-2); padding: .1rem .3rem; border-radius: 3px; color: var(--text-1); }
    .license-input-section { margin-top: 1rem; padding-top: .75rem; border-top: 1px solid var(--border); display: flex; flex-direction: column; gap: .3rem; max-width: var(--admin-field, 34rem); }
    .license-input-label { font-size: var(--text-xs); font-weight: 600; color: var(--text-muted); text-transform: uppercase; letter-spacing: .04em; }
    .license-input-row { display: flex; gap: .4rem; align-items: center; }
    .license-input { flex: 1; padding: .45rem .65rem; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); font-family: monospace; }
    .license-input:focus { outline: none; border-color: var(--color-primary); }

    /* Edit user modal */
    .edit-section { margin-bottom: 1.25rem; }
    .edit-section:last-child { margin-bottom: 0; }
    .edit-section-title { font-size: var(--text-xs); font-weight: 600; color: var(--text-muted); text-transform: uppercase; letter-spacing: .05em; margin: 0 0 .6rem; }
    .org-memberships { display: flex; flex-direction: column; gap: .3rem; margin-bottom: .5rem; }
    .org-membership-row { display: flex; align-items: center; gap: .5rem; padding: .3rem .5rem; background: var(--surface-2); border-radius: 4px; border: 1px solid var(--border); }
    .org-name { flex: 1; font-size: var(--text-sm); color: var(--text-1); }
    .add-org-row { display: flex; gap: .4rem; align-items: center; margin-top: .3rem; flex-wrap: wrap; }
    .org-select { flex: 1; min-width: 140px; padding: .35rem .5rem; border: 1px solid var(--border); border-radius: 4px; background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); }
    .role-select { padding: .35rem .5rem; border: 1px solid var(--border); border-radius: 4px; background: var(--surface-2); color: var(--text-1); font-size: var(--text-sm); }
    .org-select:focus, .role-select:focus { outline: none; border-color: var(--color-primary); }

    /* ── Mobile (≤ 768px) ───────────────────────────────────────── */
    @media (max-width: 768px) {
        .admin-page {
            padding: 1rem .75rem calc(1rem + env(safe-area-inset-bottom));
            padding-left: max(.75rem, env(safe-area-inset-left));
            padding-right: max(.75rem, env(safe-area-inset-right));
        }
        .admin-header { margin-bottom: .75rem; }

        .tab { flex-shrink: 0; padding: .55rem .85rem; font-size: var(--text-sm); }

        .section { padding: .75rem; }
        .section :global(table) { white-space: nowrap; }

        .colors-grid { grid-template-columns: 1fr; }
        .logo-row { gap: 1rem; }
        .bf-actions {
            flex-direction: column-reverse;
            align-items: stretch;
            gap: .5rem;
        }
        .bf-actions > * { width: 100%; }

        .create-actions { flex-direction: column; align-items: stretch; }
        .create-actions > * { width: 100%; }

        .update-row { flex-wrap: wrap; gap: .35rem .75rem; }
        .update-label { width: auto; }
        .license-input-row { flex-wrap: wrap; }
        .license-input { min-width: 0; }

        /* Modal: edge-to-edge, footer wraps. Die Begrenzung auf die sichtbare
           Fläche und der sichere Abstand unten sitzen im Hintergrund
           (.modal-backdrop), damit sie für beide Größen gleich gelten. */
        .modal-backdrop { padding: .5rem; padding-bottom: calc(.5rem + env(safe-area-inset-bottom)); }
        .modal { width: 100%; }
        .modal-body { padding: .75rem; }
        .modal-footer { flex-wrap: wrap; }
        .modal-footer > * { flex: 1 1 auto; min-width: 0; }

        .update-terminal { font-size: 11px; max-height: 200px; }
    }
    .ls-aenderungen { margin: .2rem 0 0; padding-left: 1rem; font-size: var(--text-xs); color: var(--text-2); }
</style>
