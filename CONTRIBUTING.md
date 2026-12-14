# Mitwirken an ConvoyPlan

Fehlermeldungen, Wünsche und Pull Requests sind willkommen. ConvoyPlan läuft in
Einsätzen und verarbeitet Einsatzdaten. Deshalb gelten ein paar Regeln, die
strenger sind als in vielen anderen Projekten.

*English summary below.*

## Fehler und Wünsche

- **In der Anwendung:** der Melde-Knopf in der Planung oder im Org-Admin. Die
  Meldung kommt mit Version und, wenn gewünscht, mit Bildschirmfoto an.
- **Auf GitHub:** ein Issue. Bitte mit Version (Admin → System) und den
  Schritten, die zum Fehler führen.
- **Sicherheitslücken nicht als Issue**, sondern vertraulich über
  *Security → Report a vulnerability* in diesem Repo.

## Pull Requests

Für kleine Korrekturen (Tippfehler, Doku, ein klarer Fehler) reicht ein PR.
Größere Änderungen bitte vorher in einem Issue besprechen. Die Projektregeln
stehen in `CLAUDE.md`, die verbindliche Liste der Tests in
`.github/workflows/ci.yml`.

### Was ein PR aus einem Fork nicht ändern kann

Diese Dateien werden nur im Repo selbst geändert:

- Abhängigkeiten: `requirements*.txt`, `pyproject.toml`, `package.json`,
  `package-lock.json`, `.npmrc`
- Images und Betrieb: `Dockerfile*`, `docker-compose*.yml`, `.trivyignore`
- Automatisierung: alles unter `.github/`
- Installer: `scripts/install.*`, `scripts/uninstall.*`

Ein PR aus einem Fork, der eine davon berührt, scheitert am Pflicht-Check
*Security – Dependency Audit* und kann nicht gemergt werden.

Der Grund: Was hier steht, läuft auf jedem Server, der ConvoyPlan betreibt,
teils mit Root-Rechten oder mit Zugriff auf den Docker-Socket. Abhängigkeiten
hebt Dependabot, Wechsel auf ein anderes Paket entscheiden die Maintainer.

Wenn du so eine Änderung für nötig hältst, eröffne ein Issue mit Begründung.
Wird sie angenommen, übernimmt ein Maintainer deine Commits auf einen eigenen
Branch, und du bleibst als Autor im Verlauf.

**Ungefragte PRs, die eine Abhängigkeit gegen ein anderes Paket tauschen**
(etwa gegen einen eigenen Fork), werden ohne Diskussion geschlossen.

---

## English summary

Bug reports and pull requests are welcome. Report security issues privately via
*Security → Report a vulnerability*, not as a public issue.

Pull requests from forks **cannot change** dependency manifests
(`requirements*.txt`, `pyproject.toml`, `package.json`, `package-lock.json`,
`.npmrc`), Dockerfiles, compose files, `.trivyignore`, anything under
`.github/`, or the installer scripts. CI fails such PRs. Dependency updates come
from Dependabot. Switching to a different package is the maintainers' decision.
Open an issue first if you think one is needed.

Unsolicited PRs that replace a dependency with another package (including a
fork you maintain) will be closed without discussion.
