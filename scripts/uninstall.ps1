#Requires -Version 5.1
# ConvoyPlan-Deinstallation fuer Windows (Docker Desktop) - Gegenstueck zu install.ps1.
#
#   irm https://convoyplan.de/uninstall.ps1 | iex
#
# Dieselben Regeln wie scripts/uninstall.sh - wer eine aendert, zieht die andere mit:
# Standard ist die zurueckhaltende Seite. Container, Netz, hosts-Eintrag und die
# ConvoyPlan-Images gehen; Datenbank, Uploads, Zertifikate, Routing-Graph und das
# Installationsverzeichnis mit der .env bleiben, install.ps1 nimmt sie wieder auf.
#
# Ohne Rueckfragen (irm | iex nimmt keine Parameter, deshalb ueber die Umgebung):
#   $env:CONVOYPLAN_YES='1'; $env:CONVOYPLAN_DIR='C:\convoyplan'
#   $env:CONVOYPLAN_DELETE_DATA='1'     # auch alle Daten und das Verzeichnis
#   $env:CONVOYPLAN_DELETE_BACKUPS='1'  # mit DELETE_DATA auch <Verzeichnis>\backups
#   $env:CONVOYPLAN_KEEP_IMAGES='1'     # Images behalten
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# `irm … | iex` laeuft in der Sitzung des Aufrufers: ein `exit` schloesse dort
# das PowerShell-Fenster, bevor jemand die Meldung gelesen hat - auch nach einem
# erfolgreichen Update. Deshalb endet das Skript ueber Exit-Skript (throw mit
# Marke) und der Rumpf steht in einem try (das in PowerShell keinen eigenen
# Gueltigkeitsbereich hat, Funktionen und Variablen bleiben, wo sie waren).
# Als Datei oder in einem Einmalprozess (-Command, -File, -NonInteractive)
# folgt das echte `exit $Code` fuer den Exitcode; an einer offenen
# Eingabeaufforderung nur $LASTEXITCODE, das Fenster bleibt offen.
$EndeMarke = 'ConvoyPlan-Skriptende'
function Exit-Skript {
    param([int]$Code)
    $global:LASTEXITCODE = $Code
    throw $EndeMarke
}
function Test-OffeneEingabe {
    if ($PSCommandPath) { return $false }
    $argumente = @([Environment]::GetCommandLineArgs() | Select-Object -Skip 1 |
        Where-Object { $_ -match '^[-/]' } | ForEach-Object { $_.Substring(1).ToLowerInvariant() })
    if ($argumente | Where-Object { $_ -like 'noe*' }) { return $true }    # -NoExit
    $einmal = $argumente | Where-Object {
        $_ -like 'noni*' -or ($_ -and ('command'.StartsWith($_) -or 'file'.StartsWith($_) -or
                                       'encodedcommand'.StartsWith($_) -or $_ -eq 'ec'))
    }
    return -not $einmal
}

try {
# Rumpf bewusst nicht eingerueckt; das try endet am Dateiende.


$ImagePrefix = 'ghcr.io/retttechsolutions/convoyplan/'
$HostsMarke  = '# ConvoyPlan (Installer)'

function Stop-Deinstallation {
    param([string]$Meldung, [int]$Code = 1)
    Write-Host "FEHLER: $Meldung" -ForegroundColor Red
    Exit-Skript $Code
}

# Read-Host wirft ohne Konsole (powershell -NonInteractive, Aufruf aus einem Werkzeug).
# Alle Rueckfragen stehen vor dem ersten Eingriff, deshalb reicht hier ein Abbruch.
function Read-Frage {
    param([string]$Text)
    try { return Read-Host $Text }
    catch [System.Management.Automation.PSInvalidOperationException] {
        Stop-Deinstallation 'Keine Konsole fuer Rueckfragen. Ohne Rueckfragen: $env:CONVOYPLAN_YES=''1'' (dazu CONVOYPLAN_DIR, CONVOYPLAN_DELETE_DATA nach Bedarf).' 2
    }
}

function Get-JaNein {
    param([string]$Wert)
    if ($Wert -match '^(1|true|yes|ja)$') { return 1 }
    if ($Wert -match '^(0|false|no|nein)$') { return 0 }
    return $null
}

$Unattended    = (Get-JaNein $env:CONVOYPLAN_YES) -eq 1
$DatenLoeschen = Get-JaNein $env:CONVOYPLAN_DELETE_DATA
$BackupsWeg    = Get-JaNein $env:CONVOYPLAN_DELETE_BACKUPS
$ImagesBleiben = (Get-JaNein $env:CONVOYPLAN_KEEP_IMAGES) -eq 1
if ($BackupsWeg -eq 1 -and $DatenLoeschen -eq 0) {
    Stop-Deinstallation 'CONVOYPLAN_DELETE_BACKUPS nur zusammen mit CONVOYPLAN_DELETE_DATA.' 2
}

# Hier folgt ein Remove-Item -Recurse: Laufwerkswurzel, Windows, Programme und
# das Benutzerprofil selbst fasst das Skript nie an.
function Test-Verzeichnis {
    param([string]$D)
    if (-not [IO.Path]::IsPathRooted($D)) { return $false }
    $voll = [IO.Path]::GetFullPath($D).TrimEnd('\', '/')
    if ($voll -match '^[A-Za-z]:$' -or $voll -eq '') { return $false }
    $gesperrt = @($env:SystemRoot, $env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:ProgramData,
                  $env:USERPROFILE, (Split-Path $env:USERPROFILE -Parent)) |
        Where-Object { $_ } | ForEach-Object { $_.TrimEnd('\') }
    foreach ($g in $gesperrt) {
        if ($voll -ieq $g) { return $false }
        if ($g -ieq $env:SystemRoot -and $voll -like "$g\*") { return $false }
    }
    return $true
}

function Get-EnvWert {
    param([string]$Datei, [string]$Key)
    $zeile = Get-Content $Datei -ErrorAction SilentlyContinue | Where-Object { $_ -match "^${Key}=" } | Select-Object -Last 1
    if ($zeile) { return $zeile.Substring($Key.Length + 1) }
    return ''
}

function Test-Installation {
    param([string]$D)
    if (Get-EnvWert (Join-Path $D '.env') 'POSTGRES_PASSWORD') { return $true }
    $compose = Join-Path $D 'docker-compose.yml'
    return ((Test-Path -LiteralPath $compose) -and (Select-String -LiteralPath $compose -SimpleMatch $ImagePrefix -Quiet))
}

function Invoke-DockerZeilen {
    # docker-Ausgabe als Zeilen; ein Fehler ergibt keine Zeilen statt einer Ausnahme.
    param([string[]]$Argumente)
    try { return @(& docker @Argumente 2>$null | Where-Object { $_ }) } catch { return @() }
}

# ── Voraussetzungen ──────────────────────────────────────────────────────────
Write-Host ''
Write-Host 'ConvoyPlan - Deinstallation' -ForegroundColor Cyan
Write-Host ''
$DockerDa = $false
if (Get-Command docker -ErrorAction SilentlyContinue) {
    try { docker info 2>&1 | Out-Null; $DockerDa = ($LASTEXITCODE -eq 0) } catch { $DockerDa = $false }
}
if (-not $DockerDa) { Write-Host '  ! Docker laeuft nicht - Container, Volumes und Images bleiben unberuehrt.' -ForegroundColor Yellow }

$Standard = Join-Path $env:USERPROFILE 'convoyplan'
$Dir = $env:CONVOYPLAN_DIR
if (-not $Dir) {
    if ($Unattended) { $Dir = $Standard }
    else {
        $Dir = Read-Frage "Installationsverzeichnis [$Standard]"
        if (-not $Dir) { $Dir = $Standard }
    }
}
if (-not (Test-Verzeichnis $Dir)) {
    Stop-Deinstallation "'$Dir' ist kein Installationsverzeichnis, das dieses Skript anfasst (absoluter, eigener Pfad noetig)."
}
$Dir = [IO.Path]::GetFullPath($Dir).TrimEnd('\', '/')
$EnvDatei = Join-Path $Dir '.env'
$Installiert = Test-Installation $Dir
$Projekt = Get-EnvWert $EnvDatei 'COMPOSE_PROJECT_NAME'
if (-not $Projekt) { $Projekt = 'convoyplan' }
if ($Projekt -cnotmatch '^[a-z0-9][a-z0-9_-]*$') { Stop-Deinstallation "COMPOSE_PROJECT_NAME '$Projekt' ist ungueltig." }
$Domain = Get-EnvWert $EnvDatei 'DOMAIN'

# ── Bestandsaufnahme ─────────────────────────────────────────────────────────
function Get-Container {
    $ids = @()
    if ($DockerDa) {
        $ids += @(Invoke-DockerZeilen @('ps', '-aq', '--filter', "label=com.docker.compose.project=$Projekt"))
        $ids += @(Invoke-DockerZeilen @('ps', '-aq', '--filter', 'name=^convoyplan-region-import-'))
        $ids += @(Invoke-DockerZeilen @('ps', '-aq', '--filter', "name=^$Projekt-updater-restart-"))
        $ids += @(Invoke-DockerZeilen @('ps', '-aq', '--filter', "name=^[0-9a-f]{12}_$Projekt-updater-1$"))
    }
    return @($ids | Sort-Object -Unique)
}
function Get-Volumes {
    $v = @()
    if ($DockerDa) {
        $v += @(Invoke-DockerZeilen @('volume', 'ls', '-q', '--filter', "label=com.docker.compose.project=$Projekt"))
        $v += @(Invoke-DockerZeilen @('volume', 'ls', '-q', '--filter', "name=^${Projekt}_"))
    }
    return @($v | Where-Object { $_ -like "${Projekt}_*" } | Sort-Object -Unique)
}

$Container = @(Get-Container)
$Volumes = @(Get-Volumes)
if (-not $Installiert -and $Container.Count -eq 0 -and $Volumes.Count -eq 0) {
    Stop-Deinstallation "In '$Dir' liegt keine ConvoyPlan-Installation, und Docker kennt kein Projekt '$Projekt'."
}

# Gehoert das Projekt einer anderen Installation, ist das Verzeichnis falsch -
# wie in uninstall.sh ueber STACK_FILE_PATH des Updaters, nicht ueber working_dir.
if ($DockerDa) {
    $upd = Invoke-DockerZeilen @('ps', '-aq', '--filter', "label=com.docker.compose.project=$Projekt",
                                 '--filter', 'label=com.docker.compose.service=updater') | Select-Object -First 1
    if ($upd) {
        $stack = Invoke-DockerZeilen @('inspect', '-f', '{{range .Config.Env}}{{println .}}{{end}}', $upd) |
            Where-Object { $_ -like 'STACK_FILE_PATH=*' } | Select-Object -First 1
        if ($stack) {
            $andere = (Split-Path ($stack.Substring(16)) -Parent).TrimEnd('\', '/')
            if ($andere -and $andere -ine $Dir -and (Test-Path -LiteralPath $andere) -and (Test-Installation $andere)) {
                Stop-Deinstallation "Das Docker-Projekt '$Projekt' gehoert zur Installation in '$andere'. CONVOYPLAN_DIR='$andere' setzen."
            }
        }
    }
}

$BackupDir = Join-Path $Dir 'backups'
$BackupsDa = Test-Path -LiteralPath $BackupDir
Write-Host 'Gefunden:'
Write-Host "  Verzeichnis:  $Dir $(if ($Installiert) { '(Installation)' } else { '(keine Installation - wird nicht geloescht)' })"
if ($Domain) { Write-Host "  Domain:       $Domain" }
Write-Host "  Projekt:      $Projekt - $($Container.Count) Container, $($Volumes.Count) Volumes"
if ($BackupsDa) { Write-Host "  Backups:      $BackupDir" }
Write-Host ''

# ── Entscheidungen ───────────────────────────────────────────────────────────
if ($null -eq $DatenLoeschen) {
    $DatenLoeschen = 0
    if (-not $Unattended) {
        $a = Read-Frage 'Auch alle Daten loeschen (Datenbank, Uploads, Zertifikate, Routing-Graph, .env)? [j/N]'
        if ($a -match '^[jJyY]$') {
            $soll = if ($Domain) { $Domain } else { 'loeschen' }
            Write-Host '  Das laesst sich nicht rueckgaengig machen.' -ForegroundColor Yellow
            $b = Read-Frage "  Zur Bestaetigung '$soll' eintippen"
            if ($b -ceq $soll) { $DatenLoeschen = 1 } else { Write-Host '  Keine Uebereinstimmung - Daten bleiben.' }
        }
    }
}
if ($DatenLoeschen -eq 1 -and $null -eq $BackupsWeg) {
    $BackupsWeg = 0
    if (-not $Unattended -and $BackupsDa) {
        if ((Read-Frage "Auch die Backups in $BackupDir loeschen? [j/N]") -match '^[jJyY]$') { $BackupsWeg = 1 }
    }
}
if ($DatenLoeschen -ne 1) { $BackupsWeg = 0 }

if (-not $Unattended) {
    Write-Host ''
    if ($DatenLoeschen -eq 1) {
        Write-Host "Entfernt werden: Container, Netz, hosts-Eintrag, Images UND alle Daten samt $Dir" -ForegroundColor Yellow
    } else {
        Write-Host 'Entfernt werden: Container, Netz, hosts-Eintrag, Images. Daten und .env bleiben.'
    }
    if ((Read-Frage 'Fortfahren? [j/N]') -notmatch '^[jJyY]$') { Stop-Deinstallation 'Abgebrochen.' }
}
Write-Host ''

# ── Ausfuehren ───────────────────────────────────────────────────────────────
if ($DockerDa) {
    if ((Test-Path -LiteralPath (Join-Path $Dir 'docker-compose.yml')) -and (Test-Path -LiteralPath $EnvDatei)) {
        Write-Host '-> Stack anhalten und entfernen...'
        $down = @('compose', '--project-directory', $Dir, 'down', '--remove-orphans')
        if ($DatenLoeschen -eq 1) { $down += '--volumes' }
        try { & docker @down | Out-Host } catch { }
    }
    $ids = @(Get-Container)
    if ($ids.Count -gt 0) { try { & docker rm -f @ids 2>&1 | Out-Null } catch { } }
    $netze = @(Invoke-DockerZeilen @('network', 'ls', '-q', '--filter', "label=com.docker.compose.project=$Projekt"))
    if ($netze.Count -gt 0) { try { & docker network rm @netze 2>&1 | Out-Null } catch { } }
    Write-Host '✓ Container und Netz entfernt' -ForegroundColor Green
    if ($DatenLoeschen -eq 1) {
        $vols = @(Get-Volumes)
        if ($vols.Count -gt 0) { try { & docker volume rm @vols 2>&1 | Out-Null } catch { } }
        Write-Host '✓ Volumes geloescht' -ForegroundColor Green
    }
    if (-not $ImagesBleiben) {
        $imgs = @(Invoke-DockerZeilen @('images', '--format', '{{.Repository}} {{.ID}}') |
            Where-Object { $_.StartsWith($ImagePrefix) } | ForEach-Object { ($_ -split ' ')[1] } | Sort-Object -Unique)
        if ($imgs.Count -gt 0) { try { & docker rmi -f @imgs 2>&1 | Out-Null } catch { } }
        Write-Host '✓ ConvoyPlan-Images entfernt' -ForegroundColor Green
    }
}

# hosts-Eintrag: nur die Zeile, die install.ps1 fuer diese Domain geschrieben hat.
if ($Domain) {
    $hosts = if ($env:CONVOYPLAN_HOSTS_DATEI) { $env:CONVOYPLAN_HOSTS_DATEI } else { Join-Path $env:SystemRoot 'System32\drivers\etc\hosts' }
    if (Test-Path -LiteralPath $hosts) {
        $alt = [IO.File]::ReadAllLines($hosts)
        $neu = @($alt | Where-Object {
            $k = $_.IndexOf('#')
            if ($k -lt 0 -or -not $_.Substring($k).StartsWith($HostsMarke)) { return $true }
            $f = @($_.Substring(0, $k).Trim() -split '\s+')
            return -not ($f.Count -eq 2 -and $f[0] -eq '127.0.0.1' -and $f[1] -ieq $Domain)
        })
        if ($neu.Count -ne $alt.Count) {
            try {
                [IO.File]::WriteAllText($hosts, (($neu -join "`r`n") + "`r`n"), [Text.Encoding]::ASCII)
                Write-Host "✓ ${hosts}: Eintrag fuer $Domain entfernt" -ForegroundColor Green
            } catch {
                Write-Host "  ! $hosts liess sich nicht aendern (PowerShell als Administrator?) - Zeile '127.0.0.1 $Domain' von Hand loeschen." -ForegroundColor Yellow
            }
        }
    }
}

if ($DatenLoeschen -eq 1 -and $Installiert -and (Test-Path -LiteralPath $Dir)) {
    if ($BackupsWeg -eq 1 -or -not $BackupsDa) {
        Remove-Item -LiteralPath $Dir -Recurse -Force
        Write-Host "✓ $Dir geloescht" -ForegroundColor Green
    } else {
        Get-ChildItem -LiteralPath $Dir -Force | Where-Object { $_.Name -ne 'backups' } |
            Remove-Item -Recurse -Force
        Write-Host "✓ $Dir geleert - nur backups\ bleibt" -ForegroundColor Green
    }
}

Write-Host ''
Write-Host 'ConvoyPlan ist deinstalliert.' -ForegroundColor Green
if ($DatenLoeschen -ne 1) {
    Write-Host "  Daten und Konfiguration liegen noch in den Volumes '${Projekt}_*' und in $Dir."
    Write-Host '  Wieder starten: install.ps1 mit demselben Verzeichnis (erkennt die Installation).'
    Write-Host '  Endgueltig loeschen: $env:CONVOYPLAN_DELETE_DATA=''1'' und dieses Skript erneut.'
}
Write-Host ''

} catch {
    if ("$($_.Exception.Message)" -ne $EndeMarke) { throw }
    if (-not (Test-OffeneEingabe)) { exit $global:LASTEXITCODE }
}
