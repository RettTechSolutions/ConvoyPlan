# Repo-Härtung & Auto-Merge — Einrichtungs-Checkliste

Dieses Repo enthält die **automatisierbaren** Bausteine für Branch-Schutz,
Auto-Merge und Auto-Release als Code:

- `.github/workflows/auto-merge.yml` — aktiviert Auto-Merge für PRs mit Label `auto-merge`.
- `.github/workflows/auto-release.yml` — schneidet nach einer abgearbeiteten
  Dependabot-Welle automatisch ein Patch-Release.
- `.github/rulesets/main.json` — importierbares Ruleset zum Schutz von `main`
  (inkl. **Merge Queue**).

Ein paar Schritte lassen sich **nur in den Repo-Settings** (UI) erledigen und
müssen einmalig von einem Repo-Admin ausgeführt werden. Reihenfolge einhalten.

## 1. Ruleset importieren (schützt `main`, aktiviert die Merge Queue)

> **Bestandsrepos:** Wenn bereits ein älteres „Protect main"-Ruleset existiert,
> dieses löschen bzw. ersetzen und die aktuelle `main.json` neu importieren —
> sonst fehlt die Merge Queue und Dependabot-PRs stauen sich wieder.

1. **Settings → Rules → Rulesets → New ruleset → Import a ruleset**
2. Datei `.github/rulesets/main.json` aus diesem Repo hochladen.
3. Speichern. Das Ruleset erzwingt auf dem Default-Branch (`main`):
   - **Pull Request Pflicht** — keine direkten Pushes auf `main`.
   - **Required Status Checks** (müssen grün sein, bevor gemergt werden kann):
     - `Backend – Lint & Tests`
     - `Frontend – Type Check`
     - `Frontend – E2E (Playwright)`
     - `Docker – Build check`
     - `Security – Dependency Audit`
     - `Shell – Updater und Entrypoint`
     - `Region – Wechsel end-to-end (Berlin)`
     - `Region – Grenzrouting bei zusammengeführten Extracts`

     Bewusst **nicht** Pflicht ist `Security – Container Image Scan (…)`: Er
     meldet neue CVEs unabhängig vom Diff, und eine frische Lücke in einem
     Base-Image sperrte sonst jeden PR, bis `.trivyignore` nachgezogen ist.
     Er läuft trotzdem auf jedem PR und wöchentlich.

     Ein Name hier ist ein String, der wörtlich zum `name:` des Jobs passen
     muss (Gedankenstrich `–`, nicht `-`). Benennt jemand einen Job um, wartet
     das Ruleset auf einen Check, der nie kommt, und kein PR ist mehr
     mergebar. `.github/workflows/tests/test_ruleset_pflichtchecks.sh` hält
     beides aneinander.
   - **Merge Queue** — Merges laufen seriell durch eine Warteschlange: GitHub
     baut pro Eintrag einen temporären Merge-Branch (PR + aktueller `main`),
     lässt die Required Checks darauf laufen (`merge_group`-Trigger in
     `ci.yml`) und mergt erst bei Grün. Dadurch ist **kein manuelles „Update
     branch" mehr nötig**, auch wenn sich `main` laufend ändert — genau das
     Szenario vieler gleichzeitiger Dependabot-PRs.
     > Der E2E-Job trägt ein `timeout-minutes` im Workflow — das ist die
     > Voraussetzung dafür, dass er als Required Check gefahrlos ist: Die Queue
     > wartet sonst `check_response_timeout_minutes` (60) auf einen Job, der
     > steht. Genau das ist einmal passiert, als `npx playwright install` nach
     > dem Download hängenblieb.
   - **Strict up-to-date ist dafür deaktiviert** — die Queue testet ohnehin
     jeden PR gegen den aktuellen Stand von `main` (stärkere Garantie).
   - **Nur Squash-Merge** erlaubt (auch in der Queue).
   - **Conversation Resolution** Pflicht (alle Review-Threads aufgelöst).
   - **Kein Force-Push**, **kein Löschen** von `main`.
   - **0 Approvals** nötig — passend für Solo-/Kleinteam-Betrieb; Schutz kommt
     über die grünen Checks. Wenn das Team wächst: `required_approving_review_count`
     im Ruleset auf `1` (oder höher) anheben.

> **Notfall-Bypass:** `bypass_actors` ist absichtlich leer (maximale Sicherheit).
> Wer sich für Notfälle einen Direkt-Push offenhalten will, fügt im Ruleset unter
> **Bypass list** die Rolle *Repository admin* (Bypass: *Always*) hinzu.

## 2. "Allow auto-merge" aktivieren

**Settings → General → Pull Requests** → Häkchen bei **Allow auto-merge**.

Ohne diese Einstellung schlägt der Auto-Merge-Workflow fehl (GitHub erlaubt das
Aktivieren von Auto-Merge nur, wenn die Repo-Option gesetzt ist).

Empfohlen, gleich mit anhaken:
- **Allow squash merging** (an) — die anderen Merge-Methoden können deaktiviert
  werden, das Ruleset erzwingt ohnehin Squash.
- **Automatically delete head branches** (an) — räumt gemergte Branches auf.

## 3. Label `auto-merge` anlegen

**Issues/PRs → Labels → New label**, Name exakt: `auto-merge`.

> Die in `dependabot.yml` verwendeten Labels müssen existieren, sonst postet
> Dependabot auf jedem PR einen Fehlerkommentar. Aktuell genutzt: `dependencies`
> und `auto-merge`. Wer zusätzlich Bereichs-Labels (`backend`, `frontend`, `ci`,
> `docker`) möchte, legt sie hier an und trägt sie in `dependabot.yml` wieder ein.

## 4. Merge-Queue-Token hinterlegen (`MERGE_QUEUE_TOKEN`) — Pflicht für Auto-Merge

> **Ohne diesen Schritt wandern Dependabot-PRs NICHT in die Merge Queue** — sie
> bleiben mit aktiviertem Auto-Merge und grünen Checks offen liegen. Das war
> (zusammen mit der Merge-Methode, siehe Hinweis unten) die Ursache, warum
> „der Dependabot-Auto-Merge nicht funktioniert".
>
> **Zweite Ursache (im Workflow bereits behoben):** `gh pr merge --auto --squash`
> verwirft unter einer Merge Queue das `--squash` und aktiviert Auto-Merge mit
> der Repo-Default-Methode (meist MERGE). Da die Queue nur **SQUASH** erlaubt,
> wird ein MERGE-Auto-Merge nicht eingereiht. `auto-merge.yml` aktiviert
> Auto-Merge deshalb jetzt per GraphQL fest mit `mergeMethod: SQUASH`. Damit das
> auch bei manuellen Merges konsistent ist, sollte unter **Settings → General →
> Pull Requests** die **Standard-Merge-Methode auf „Squash" stehen** und
> „Merge commits" deaktiviert sein.

GitHub lässt den **eingebauten `GITHUB_TOKEN` einen PR nicht in eine Merge Queue
einreihen** (offizielle Einschränkung: *„the built-in GITHUB_TOKEN cannot add
pull requests to the queue"*). Der Auto-Merge-Workflow kann Auto-Merge damit
zwar aktivieren, aber der PR erreicht die Queue nie. Deshalb braucht der
Merge-Schritt ein **eigenes Token** mit den Rechten **Contents: write** +
**Pull requests: write**:

**Variante A — Fine-grained PAT (einfachste Einrichtung):**
1. **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token.**
2. Repository access: nur dieses Repo. Permissions: **Contents → Read and write**,
   **Pull requests → Read and write**.
3. Token kopieren, dann **Repo → Settings → Secrets and variables → Actions →
   New repository secret**: Name exakt **`MERGE_QUEUE_TOKEN`**, Wert = das Token.

**Variante B — GitHub-App-Token (empfohlen für Orgs, kurzlebig/rotierend):**
Eine GitHub App mit `contents:write` + `pull_requests:write` installieren, im
Workflow per `actions/create-github-app-token` ein Token erzeugen und dieses
statt `MERGE_QUEUE_TOKEN` als `GH_TOKEN` an den Merge-Schritt geben.

**Zusätzlich als Dependabot-Secret:** `auto-merge.yml` läuft seit 2026-12 auf
`pull_request` (GitHub sperrt `pull_request_target` in öffentlichen Repos per
Standard-Policy). Workflows, die Dependabot auslöst, sehen dabei **nur
Dependabot-Secrets**. Deshalb dasselbe Token ein zweites Mal anlegen:
**Repo → Settings → Secrets and variables → Dependabot → New repository secret**,
Name exakt **`MERGE_QUEUE_TOKEN`**, gleicher Wert. Fehlt es dort, wird bei
Dependabot-PRs Auto-Merge zwar aktiviert, der PR geht aber nicht in die Queue.
Eine Actions-Policy, die `pull_request_target` erlaubt, ist **nicht** nötig.

> Hinweis: Ist `MERGE_QUEUE_TOKEN` nicht gesetzt, fällt der Workflow auf
> `GITHUB_TOKEN` zurück und schreibt eine Warnung ins Job-Log — Auto-Merge wird
> aktiviert, der PR landet aber nicht in der Queue.

## 5. Fork-PRs: CI nur nach Freigabe

**Settings → Actions → General → Approval for running fork pull request
workflows from contributors** auf **„Require approval for all external
contributors“** stellen.

Ohne diese Einstellung laufen Workflows aus Fork-PRs von früheren Mitwirkenden
ohne Rückfrage. Das Token dort ist nur lesend, Secrets fehlen. Trotzdem soll
fremder Code nicht unbesehen auf unseren Runnern laufen.

Unabhängig davon sperrt der Schritt *Abhaengigkeiten aus Forks* im Pflicht-Check
*Security – Dependency Audit* jeden Fork-PR, der Abhängigkeiten, Dockerfiles,
Compose-Dateien, `.github/` oder die Installer ändert (Anlass: #880; Regeln für
Mitwirkende in `CONTRIBUTING.md`, Test
`.github/workflows/tests/test_fork_abhaengigkeiten.sh`). Ein angenommener
Beitrag dieser Art wird auf einen eigenen Branch übernommen
(`git fetch <fork> <branch> && git cherry-pick …`), nicht aus dem Fork gemergt.

## Nutzung im Alltag

1. Branch erstellen, Änderungen pushen, **Pull Request** öffnen.
2. PR das Label **`auto-merge`** geben.
3. Fertig. Sobald die eigenen Checks grün sind, stellt GitHub den PR in die
   **Merge Queue**; die Queue testet ihn gegen den aktuellen `main` und mergt
   per Squash. Schlägt ein Check fehl, fliegt der PR aus der Queue und bleibt
   offen.

**Dependabot-PRs** bekommen das Label `auto-merge` **automatisch** vom Workflow.
Patch-/Minor-Bumps wandern damit ohne weiteres Zutun durch die Queue — von
unten nach oben, ein PR nach dem anderen, ohne manuelles Branch-Update. Nur
**Major-Bumps** bleiben zur manuellen Review offen. Voraussetzung: Das Label
`auto-merge` (Schritt 3) existiert.

**Automatisches Release:** Sobald die letzte Dependabot-PR einer Welle gemergt
ist (Queue leer), erstellt `auto-release.yml` nach einer 3-Minuten-Karenz
automatisch den nächsten Patch-Tag (`vX.Y.Z+1`) und startet `release.yml` —
Images werden gebaut, das GitHub-Release veröffentlicht, und die
Kunden-Updater rollen es automatisch aus. Menschliche Merges lösen **kein**
automatisches Release aus (weiterhin Tag-getrieben, siehe `RELEASING.md`).
Achtung: Unreleaste menschliche Commits, die zu dem Zeitpunkt bereits auf
`main` liegen, werden dabei mit ausgeliefert.

## Warum nicht alles per API automatisiert?

Branch-Protection/Rulesets und Repo-Settings (`Allow auto-merge`, Labels) sind
Administrations-Einstellungen, die ein Token mit `administration: write` bzw.
einen Admin-Klick erfordern. Sie sind hier als Code/Checkliste hinterlegt, damit
sie versioniert, reproduzierbar und nachvollziehbar sind.

## Installer-Weiterleitungen (`convoyplan.de/install.sh`)

`scripts/install.sh` und `scripts/install.ps1` in diesem Repo sind die Quelle der
Wahrheit. Die kurzen Download-URLs auf der Marketingsite sind HTTP-302-Weiter-
leitungen, konfiguriert in `public/_redirects` des Website-Repos:

```
https://convoyplan.de/install.sh   →  raw.githubusercontent.com/<org>/<repo>/main/scripts/install.sh
https://convoyplan.de/install.ps1  →  raw.githubusercontent.com/<org>/<repo>/main/scripts/install.ps1
```

Daraus folgt: **kein Sync nötig.** Eine Änderung an den Skripten ist nach dem
Merge nach `main` sofort über die kurzen URLs erreichbar.

Nachziehen muss man `public/_redirects` nur, wenn sich **Repo-Name, Default-Branch
oder Dateipfad** ändern — sonst zeigen die kurzen URLs ins Leere, und zwar ohne
dass in diesem Repo irgendein Check rot wird.
