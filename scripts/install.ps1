#Requires -Version 5.1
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


Write-Host ''
Write-Host @'
   ____                            ____  _
  / ___|___  _ ____   _____  _   _|  _ \| | __ _ _ __
 | |   / _ \| '_ \ \ / / _ \| | | | |_) | |/ _` | '_ \
 | |__| (_) | | | \ V / (_) | |_| |  __/| | (_| | | | |
  \____\___/|_| |_|\_/ \___/ \__, |_|   |_|\__,_|_| |_|
                             |___/            Installer
'@ -ForegroundColor Cyan
Write-Host @'

  _________ ___    _________ ___       __*__
 |_________|__|\  |_________|__|\   __/__|__\_
==(o)(o)====(o)====(o)(o)====(o)===='-(o)--(o)'=======

'@

# ── Konvoi-Ladebalken ────────────────────────────────────────────────────────
# Lange Schritte laufen im Hintergrund, waehrend ein Konvoi ueber die Strasse
# faehrt. Wo der Fortschritt messbar ist (Images ziehen), faehrt er genau so
# weit; sonst rollt er langsam aus und erreicht das Ziel erst am Ende. Die
# Ausgabe des Befehls landet in Logdateien und wird nur bei einem Fehler
# gezeigt. Ohne Konsole (umgeleitet, ISE, CONVOYPLAN_PLAIN=1) laeuft alles wie
# frueher mit voller Ausgabe. Gleiche Bilder wie in install.sh.
$KonvoiLkw  = @(' _________ ___ ', '|_________|__|\', ' (o)(o)    (o) ')
$KonvoiKdow = @('    __*__   ', ' __/__|__\_ ', " '-(o)--(o)'")

function Test-KonvoiMoeglich {
    if ($env:CONVOYPLAN_PLAIN) { return $false }
    if ($Host.Name -ne 'ConsoleHost') { return $false }
    try {
        if ([Console]::IsOutputRedirected) { return $false }
        return ([Console]::WindowWidth -ge 60)
    } catch { return $false }
}

function Write-KonvoiBild {
    param([int]$Start, [int]$Promille, [int]$Bild, [string]$Status, [ConsoleColor]$StatusFarbe = 'Gray')
    $breite = [Math]::Min([Console]::WindowWidth - 1, 100)
    $konvoiBreite = $KonvoiLkw[0].Length * 2 + $KonvoiKdow[0].Length + 4
    $x = [int][Math]::Floor(($breite - $konvoiBreite) * $Promille / 1000)
    $einzug = ' ' * $x
    [Console]::SetCursorPosition(0, $Start)
    for ($i = 0; $i -lt 3; $i++) {
        $zeile = $einzug + $KonvoiLkw[$i] + '  ' + $KonvoiLkw[$i] + '  ' + $KonvoiKdow[$i]
        if ($i -eq 0) {
            # Blaulicht blinkt
            $pos = $zeile.IndexOf('*')
            Write-Host $zeile.Substring(0, $pos) -NoNewline
            $farbe = if ($Bild % 2) { 'Blue' } else { 'Cyan' }
            Write-Host '*' -NoNewline -ForegroundColor $farbe
            Write-Host $zeile.Substring($pos + 1).PadRight($breite - $pos - 1)
        } else {
            Write-Host $zeile.PadRight($breite)
        }
    }
    $strasse = -join (0..($breite - 1) | ForEach-Object { if ((($_ + $Bild) % 4) -lt 2) { '=' } else { '-' } })
    Write-Host $strasse
    Write-Host ('  ' + $Status).PadRight($breite) -ForegroundColor $StatusFarbe
}

function Read-KonvoiLog {
    param([string[]]$Pfade)
    $text = ''
    foreach ($p in $Pfade) {
        try {
            $fs = [IO.File]::Open($p, 'Open', 'Read', 'ReadWrite')
            try { $text += (New-Object IO.StreamReader($fs)).ReadToEnd() } finally { $fs.Dispose() }
        } catch { }
    }
    return $text
}

# Invoke-Konvoi 'Beschriftung' @('compose', ..., 'pull') [-Gesamt n]
# Gibt den Exit-Code von docker zurueck. Mit -Gesamt zaehlt der Balken fertige Dienste.
function Invoke-Konvoi {
    param([string]$Beschriftung, [string[]]$DockerArgs, [int]$Gesamt = 0)
    $start = -1
    if (Test-KonvoiMoeglich) {
        # Platz fuer das Bild schaffen; die Konsole muss die Cursorposition
        # kennen, sonst lieber ohne Animation als mit kaputtem Bild.
        Write-Host ''
        1..5 | ForEach-Object { Write-Host '' }
        try { $start = [Console]::CursorTop - 5 } catch { $start = -1 }
    }
    if ($start -lt 0) {
        Write-Host "-> $Beschriftung..."
        & docker @DockerArgs | Out-Host
        return $LASTEXITCODE
    }

    # Start-Process setzt die Argumente nur mit Leerzeichen zusammen — Pfade
    # wie C:\Users\Max Muster\convoyplan muessen selbst in Anfuehrungszeichen.
    $Argumente = ($DockerArgs | ForEach-Object { if ($_ -match '\s') { "`"$_`"" } else { $_ } }) -join ' '

    $out = [IO.Path]::GetTempFileName()
    $err = [IO.Path]::GetTempFileName()
    $p = Start-Process docker -ArgumentList $Argumente -NoNewWindow -PassThru `
        -RedirectStandardOutput $out -RedirectStandardError $err
    $null = $p.Handle   # sonst bleibt ExitCode unter Windows PowerShell leer

    $bild = 0; $promille = 0
    try {
        [Console]::CursorVisible = $false
        while (-not $p.HasExited) {
            $anzeige = ''
            if ($Gesamt -gt 0) {
                $fertig = ([regex]::Matches((Read-KonvoiLog @($out, $err)), ' (Pulled|Skipped)')).Count
                $fertig = [Math]::Min($fertig, $Gesamt)
                $ziel = [int]($fertig * 1000 / $Gesamt)
                # Nicht erkannt (anderes Ausgabeformat)? Langsam weiterrollen.
                $ziel = [Math]::Max($ziel, [int](950 * $bild / ($bild + 2000)))
                $anzeige = "  [$fertig/$Gesamt]"
            } else {
                $ziel = [int](950 * $bild / ($bild + 80))
            }
            $ziel = [Math]::Min($ziel, 950)
            if ($promille -lt $ziel) { $promille += [int][Math]::Ceiling(($ziel - $promille) / 10) }
            Write-KonvoiBild -Start $start -Promille $promille -Bild $bild -Status ($Beschriftung + $anzeige)
            $bild++
            Start-Sleep -Milliseconds 120
        }
        $p.WaitForExit()
        $rc = $p.ExitCode
        if ($rc -eq 0) {
            Write-KonvoiBild -Start $start -Promille 1000 -Bild 0 -Status "✓ $Beschriftung" -StatusFarbe Green
        } else {
            Write-KonvoiBild -Start $start -Promille $promille -Bild 0 -Status "✗ $Beschriftung fehlgeschlagen (Exit $rc):" -StatusFarbe Red
            # Fortschrittszeilen der Schichten ausblenden, sonst geht der Fehler
            # zwischen lauter "Downloading 1.049MB" unter
            (Read-KonvoiLog @($out, $err)) -split "`r?`n" |
                Where-Object { $_ -and $_ -notmatch ' (Downloading|Extracting|Waiting|Verifying Checksum|Download complete|Pull complete|Pulling fs layer|Already exists)' } |
                Select-Object -Last 20 | ForEach-Object { Write-Host "    $_" }
        }
        return $rc
    } finally {
        if (-not $p.HasExited) { $p.Kill() }
        [Console]::CursorVisible = $true
        Remove-Item $out, $err -ErrorAction SilentlyContinue
    }
}

# Bis zu drei Versuche: ein Timeout zur Registry (Docker Hub, ghcr.io) ist
# meist voruebergehend, und bereits geladene Schichten bleiben liegen.
function Invoke-ImagesZiehen {
    param([string]$Verzeichnis)
    $gesamt = @(docker compose --project-directory $Verzeichnis config --services 2>$null).Count
    $beschriftung = 'Images laden (kann einige Minuten dauern)'
    for ($versuch = 1; $versuch -le 3; $versuch++) {
        $rc = Invoke-Konvoi $beschriftung @('compose', '--project-directory', $Verzeichnis, 'pull') -Gesamt $gesamt
        if ($rc -eq 0) { return }
        if ($versuch -lt 3) {
            Write-Host "  Neuer Versuch in $($versuch * 10) s; bereits geladene Schichten bleiben erhalten."
            Start-Sleep -Seconds ($versuch * 10)
            $beschriftung = "Images laden (Versuch $($versuch + 1)/3)"
        }
    }
    Write-Host ''
    Write-Host 'FEHLER: Die Images liessen sich nicht laden. Meist ist die Verbindung zur' -ForegroundColor Red
    Write-Host '        Registry gestoert (Docker Hub, ghcr.io): Netzwerk, Proxy oder DNS pruefen.' -ForegroundColor Red
    Write-Host '        Danach den Installer erneut starten und [J] Nur aktualisieren waehlen.' -ForegroundColor Red
    Write-Host '        Die Einstellungen sind bereits gespeichert.' -ForegroundColor Red
    Exit-Skript 1
}

# ── Optionen ─────────────────────────────────────────────────────────────────
# `irm … | iex` nimmt keine Parameter, deshalb nur ueber die Umgebung — dieselben
# Namen wie in install.sh:
#   $env:CONVOYPLAN_YES='1'; $env:CONVOYPLAN_DOMAIN='convoy.example.org'
#   $env:CONVOYPLAN_EMAIL='it@example.org'; irm https://convoyplan.de/install.ps1 | iex
# CONVOYPLAN_DIR, _REGION (dach|germany|bayern|berlin|https://…osm.pbf),
# _TLS (letsencrypt|internal), _LICENSE, _DB_PASSWORD, _REF, _SKIP_PREFLIGHT,
# _HOSTS (1|0: Domain ohne DNS in die hosts-Datei, nur bei interner CA),
# _ADDITIONAL_HOSTS (weitere Namen: IP, .local, zweiter DNS-Eintrag; Komma oder
# Leerzeichen getrennt; '-' entfernt sie — ein leerer Wert loescht unter Windows
# die Variable selbst).
$Repo       = 'RettTechSolutions/ConvoyPlan'
$Unattended = [bool]($env:CONVOYPLAN_YES -match '^(1|true|yes|ja)$')

function Stop-Installer {
    param([string]$Meldung, [int]$Code = 1)
    Write-Host "FEHLER: $Meldung" -ForegroundColor Red
    Exit-Skript $Code
}

# Read-Host wirft ohne Konsole (powershell -NonInteractive, Aufruf aus einem
# Werkzeug) eine Ausnahme samt Stacktrace. Wie in uninstall.ps1 und install.sh
# ohne Terminal: klar abbrechen und den Weg ohne Rueckfragen nennen.
function Read-Frage {
    param([string]$Text)
    try { return Read-Host $Text }
    catch [System.Management.Automation.PSInvalidOperationException] {
        Stop-Installer 'Keine Konsole fuer Rueckfragen. Ohne Rueckfragen: $env:CONVOYPLAN_YES=''1'' und die CONVOYPLAN_*-Variablen (siehe Kopf dieses Skripts bzw. Wiki).' 2
    }
}

# Dieselben Regeln wie in install.sh (_domain_gueltig, _email_gueltig,
# _db_passwort_gueltig) — wer eine aendert, zieht die andere mit.
function Test-Domain   { param([string]$D) return ($D.Length -le 253 -and $D -match '^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)*$') }
function Test-Email    { param([string]$E) return ($E -match '^[^@\s"''$]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$') }
# Steht in DATABASE_URL und ungequotet in der .env: '@', '/', ':', '#', '$' braechen eine der beiden.
function Test-DbPasswort { param([string]$P) return ($P -cmatch '^[A-Za-z0-9._~-]{12,128}$') }
function Test-IpAdresse  { param([string]$D) return ($D -match '^[0-9]{1,3}(\.[0-9]{1,3}){3}$') }

# Weitere Namen der Instanz (ADDITIONAL_HOSTS) als "a, b": klein, ohne Doppelte.
# $null, sobald einer weder IPv4 noch Hostname ist. Dieselbe Regel wie
# _zusatz_hosts_normalisieren in install.sh, caddy/entrypoint.sh und
# backend/app/services/caddy_config.py.
function Get-ZusatzHosts {
    param([string]$Liste)
    $ergebnis = New-Object System.Collections.Generic.List[string]
    foreach ($h in ($Liste.ToLowerInvariant() -split '[\s,]+')) {
        $h = $h.TrimEnd('.')
        if (-not $h) { continue }
        if (Test-IpAdresse $h) {
            foreach ($o in $h.Split('.')) { if ([int]$o -gt 255) { return $null } }
        } elseif ($h -match '^[0-9.]+$' -or -not (Test-Domain $h)) {
            return $null
        }
        if (-not $ergebnis.Contains($h)) { $ergebnis.Add($h) }
    }
    return ($ergebnis -join ', ')
}

function New-ZufallsHex {
    param([int]$Bytes)
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    $b = New-Object byte[] $Bytes
    $rng.GetBytes($b)
    return (($b | ForEach-Object { $_.ToString('x2') }) -join '')
}

# Die Images heissen :latest (stabiles Release); die Compose-Datei muss vom
# selben Stand kommen und nicht von main — siehe _release_ref in install.sh.
function Get-ReleaseRef {
    if ($env:CONVOYPLAN_REF) { return $env:CONVOYPLAN_REF }
    try {
        $tag = (Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/latest" -TimeoutSec 15 -UseBasicParsing).tag_name
        if ($tag -match '^v[0-9A-Za-z.+-]+$') { return $tag }
    } catch { }
    Write-Host "  WARNUNG: Letztes Release nicht ermittelbar (GitHub nicht erreichbar?) - nehme 'main'." -ForegroundColor Yellow
    return 'main'
}

function Get-RepoDatei {
    param([string]$Ref, [string]$Pfad, [string]$Ziel)
    $tmp = "$Ziel.neu"
    try {
        Invoke-WebRequest -Uri "https://raw.githubusercontent.com/$Repo/$Ref/$Pfad" -OutFile $tmp -UseBasicParsing -TimeoutSec 60
    } catch {
        Remove-Item $tmp -ErrorAction SilentlyContinue
        Stop-Installer "$Pfad ($Ref) konnte nicht heruntergeladen werden."
    }
    Move-Item -Force $tmp $Ziel
}

function Get-StackDateien {
    param([string]$Verzeichnis, [string]$Ref)
    Write-Host ''
    Write-Host "-> Stack-Konfiguration herunterladen (Stand: $Ref)..."
    New-Item -ItemType Directory -Force -Path (Join-Path $Verzeichnis 'caddy') | Out-Null
    Get-RepoDatei $Ref 'docker-compose.yml'  (Join-Path $Verzeichnis 'docker-compose.yml')
    Get-RepoDatei $Ref 'caddy/entrypoint.sh' (Join-Path $Verzeichnis 'caddy\entrypoint.sh')
}

# Voraussetzungen prüfen
function Test-DockerAvailable {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Write-Host 'FEHLER: docker nicht gefunden. Docker Desktop installieren:' -ForegroundColor Red
        Write-Host '        https://docs.docker.com/desktop/install/windows-install/'
        Exit-Skript 1
    }
    # try/catch UND Exit-Code: Windows PowerShell 5.1 wirft bei Ausgabe auf
    # stderr (ErrorActionPreference Stop), PowerShell 7 setzt nur den Exit-Code.
    $ok = $true
    try { docker compose version 2>&1 | Out-Null; $ok = ($LASTEXITCODE -eq 0) } catch { $ok = $false }
    if (-not $ok) {
        Write-Host 'FEHLER: Docker Compose Plugin nicht gefunden.' -ForegroundColor Red
        Exit-Skript 1
    }
    try { docker info 2>&1 | Out-Null; $ok = ($LASTEXITCODE -eq 0) } catch { $ok = $false }
    if (-not $ok) {
        Write-Host 'FEHLER: Docker laeuft nicht. Docker Desktop starten.' -ForegroundColor Red
        Exit-Skript 1
    }
    Write-Host '✓ Docker und Docker Compose gefunden' -ForegroundColor Green
}
Test-DockerAvailable
Write-Host ''

# Hilfsfunktionen
# Read-Input 'Text' 'Standard' 'CONVOYPLAN_…' — mit CONVOYPLAN_YES ohne
# Rueckfrage: Standard nehmen oder abbrechen, wenn es keinen gibt.
function Read-Input {
    param([string]$Prompt, [string]$Default = '', [string]$EnvName = '')
    if ($Unattended) {
        if ($Default) { return $Default }
        Stop-Installer "$Prompt fehlt - ohne Rueckfragen bitte `$env:$EnvName setzen." 2
    }
    if ($Default) {
        $val = Read-Frage "$Prompt [$Default]"
        if (-not $val) { return $Default }
        return $val
    }
    do {
        $val = Read-Frage $Prompt
        if (-not $val) { Write-Host '  Dieses Feld ist Pflicht.' -ForegroundColor Yellow }
    } while (-not $val)
    return $val
}

function Read-Gueltig {
    param([string]$Prompt, [string]$Default, [string]$EnvName, [scriptblock]$Pruefung, [string]$Hinweis)
    $vorgabe = [Environment]::GetEnvironmentVariable($EnvName)
    if ($vorgabe) {
        if (-not (& $Pruefung $vorgabe)) { Stop-Installer "${EnvName} '$vorgabe': $Hinweis" 2 }
        return $vorgabe
    }
    while ($true) {
        $val = Read-Input $Prompt $Default $EnvName
        if (& $Pruefung $val) { return $val }
        if ($Unattended) { Stop-Installer "${EnvName} '$val': $Hinweis" 2 }
        Write-Host "  $Hinweis" -ForegroundColor Yellow
        $Default = ''
    }
}

function Get-EnvValue {
    param([string]$Key, [string]$File)
    $line = Get-Content $File -ErrorAction SilentlyContinue | Where-Object { $_ -match "^${Key}=" } | Select-Object -First 1
    if ($line) { return $line.Substring($Key.Length + 1) }
    return ''
}

# Ersetzt die Zeile oder haengt sie an; leerer Wert entfernt sie.
function Set-EnvZeile {
    param([string]$Key, [string]$Value, [string]$File)
    $zeilen = @(Get-Content $File -ErrorAction SilentlyContinue | Where-Object { $_ -notmatch "^${Key}=" })
    if ($Value) { $zeilen += "${Key}=`"${Value}`"" }
    $Utf8NoBom = New-Object System.Text.UTF8Encoding $false
    [System.IO.File]::WriteAllText($File, (($zeilen -join "`n") + "`n"), $Utf8NoBom)
}

function Add-EnvKeyIfMissing {
    param([string]$Key, [string]$Value, [string]$File)
    $existing = Get-Content $File -ErrorAction SilentlyContinue | Where-Object { $_ -match "^${Key}=" }
    if (-not $existing) {
        Add-Content -Path $File -Value "${Key}=${Value}"
        Write-Host "  + ${Key} ergaenzt" -ForegroundColor DarkGray
    }
}

# Zustand eines Dienstes: healthy, unhealthy, starting, running, exited … oder ''.
function Get-DienstZustand {
    param([string]$Verzeichnis, [string]$Dienst)
    try {
        $id = @(docker compose --project-directory $Verzeichnis ps -q $Dienst 2>$null) | Select-Object -First 1
        if (-not $id) { return '' }
        $z = docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' $id 2>$null
        return "$z".Trim()
    } catch { return '' }
}

# Startet den Stack und wartet aufs Backend. Bis 2026-12 meldete der Installer
# „ConvoyPlan laeuft!", auch wenn `up -d` gescheitert war.
function Start-Stack {
    param([string]$Verzeichnis, [string]$Beschriftung)
    $rc = Invoke-Konvoi $Beschriftung @('compose', '--project-directory', $Verzeichnis, 'up', '-d')
    if ($rc -ne 0) {
        Write-Host ''
        Write-Host 'FEHLER: Der Stack liess sich nicht starten (Port 80/443 belegt? .env beschaedigt?).' -ForegroundColor Red
        Write-Host "        docker compose --project-directory `"$Verzeichnis`" ps"
        Write-Host "        docker compose --project-directory `"$Verzeichnis`" logs --tail 50"
        Exit-Skript 1
    }
    Write-Host '-> Warten, bis das Backend bereit ist' -NoNewline
    $frist = 420; $t = 0; $zustand = ''
    while ($t -lt $frist) {
        $zustand = Get-DienstZustand $Verzeichnis 'backend'
        if ($zustand -eq 'healthy') { Write-Host ' ✓' -ForegroundColor Green; return }
        if ($zustand -in @('unhealthy', 'exited', 'dead')) {
            Write-Host ''
            Write-Host "FEHLER: Das Backend startet nicht (Zustand: $zustand). Letzte Zeilen:" -ForegroundColor Red
            docker compose --project-directory $Verzeichnis logs --tail 30 backend 2>&1 | ForEach-Object { Write-Host "    $_" }
            Exit-Skript 1
        }
        Write-Host '.' -NoNewline
        Start-Sleep -Seconds 5; $t += 5
    }
    Write-Host ''
    Write-Host "  WARNUNG: Backend nach $frist s noch nicht bereit (Zustand: $zustand)." -ForegroundColor Yellow
    Write-Host "           docker compose --project-directory `"$Verzeichnis`" logs -f backend"
}

function Write-HinweisInterneCa {
    param([string]$Verzeichnis)
    Write-Host '  Interne CA: Browser warnen, bis sie der Wurzel vertrauen. Wurzelzertifikat holen:' -ForegroundColor Yellow
    Write-Host "    docker compose --project-directory `"$Verzeichnis`" exec caddy cat /data/caddy/pki/authorities/local/root.crt > convoyplan-root.crt"
    Write-Host '  und auf den Geraeten als vertrauenswuerdig installieren.'
}

# Vorabpruefung: RAM der Docker-VM gegen den Heap des Graph-Imports, Ports frei.
# Dieselben Schwellen wie _preflight_bewerten in install.sh.
function Test-Vorab {
    param([int]$XmxGb, [int]$HttpPort, [int]$HttpsPort)
    if ($env:CONVOYPLAN_SKIP_PREFLIGHT) { Write-Host '  (Vorabpruefung uebersprungen)'; return }
    $fehler = @(); $warnungen = @()
    $bytes = 0
    try { [void][int64]::TryParse("$(docker info --format '{{.MemTotal}}' 2>$null)".Trim(), [ref]$bytes) } catch { }
    if ($bytes -gt 0) {
        $mb = [int64]($bytes / 1MB)
        if ($mb -lt $XmxGb * 1024) {
            $fehler += "Docker hat $([int]($mb / 1024)) GB RAM, der Import des Routing-Graphen braucht $XmxGb GB Heap. In Docker Desktop (Einstellungen > Ressourcen bzw. .wslconfig) mehr zuweisen oder eine kleinere Region waehlen."
        } elseif ($mb -lt ($XmxGb + 2) * 1024) {
            $warnungen += "Docker hat $([int]($mb / 1024)) GB RAM - knapp fuer $XmxGb GB Graph-Import plus Datenbank und Backend."
        }
    }
    $eigenerProxy = $null
    try { $eigenerProxy = docker ps -q --filter 'name=^convoyplan-caddy-1$' 2>$null } catch { }
    if (-not $eigenerProxy -and (Get-Command Get-NetTCPConnection -ErrorAction SilentlyContinue)) {
        foreach ($p in @($HttpPort, $HttpsPort)) {
            if (Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue) {
                $fehler += "Port $p ist schon belegt (IIS, anderer Webserver?)."
            }
        }
    }
    if (-not $fehler -and -not $warnungen) { Write-Host '✓ Vorabpruefung: RAM und Ports in Ordnung' -ForegroundColor Green; return }
    Write-Host ''
    $warnungen | ForEach-Object { Write-Host "  WARNUNG: $_" -ForegroundColor Yellow }
    $fehler    | ForEach-Object { Write-Host "  FEHLER: $_" -ForegroundColor Red }
    if ($fehler) { Stop-Installer 'Vorabpruefung nicht bestanden. Trotzdem versuchen: $env:CONVOYPLAN_SKIP_PREFLIGHT=''1''' }
    if (-not $Unattended) {
        $weiter = Read-Frage 'Trotzdem fortfahren? [j/N]'
        if ($weiter -notmatch '^[jJyY]$') { Stop-Installer 'Abgebrochen.' }
    }
}

# hosts-Datei: dieselbe Regel wie _hosts_einrichten in install.sh — wer eine
# aendert, zieht die andere mit. Nur bei interner CA, nur wenn der Name nicht
# aufloest (ein DNS-Eintrag wird nie uebersteuert), nur 127.0.0.1. Schreiben
# braucht eine PowerShell als Administrator; ohne bleibt es bei einem Hinweis.
function Test-HostsHat {
    param([string]$Datei, [string]$Name)
    if (-not (Test-Path -LiteralPath $Datei)) { return $false }
    foreach ($zeile in [IO.File]::ReadAllLines($Datei)) {
        $z = ($zeile -split '#', 2)[0].Trim()
        if (-not $z) { continue }
        $teile = @($z -split '\s+')
        for ($i = 1; $i -lt $teile.Count; $i++) { if ($teile[$i] -ieq $Name) { return $true } }
    }
    return $false
}

function Set-HostsEintrag {
    param([string]$Domain, [string]$TlsMode)
    if ($TlsMode -ne 'internal' -or (Test-IpAdresse $Domain) -or $Domain -eq 'localhost') { return }
    $datei = if ($env:CONVOYPLAN_HOSTS_DATEI) { $env:CONVOYPLAN_HOSTS_DATEI } else { Join-Path $env:SystemRoot 'System32\drivers\etc\hosts' }
    if (Test-HostsHat $datei $Domain) { return }
    try { [void][Net.Dns]::GetHostAddresses($Domain); return } catch { }
    $wahl = "$env:CONVOYPLAN_HOSTS"
    if ($wahl -match '^(0|false|no|nein)$') { $eintragen = $false }
    elseif ($wahl -match '^(1|true|yes|ja)$' -or $Unattended) { $eintragen = $true }
    else {
        Write-Host ''
        Write-Host "'$Domain' loest auf diesem Rechner nicht auf."
        $eintragen = (Read-Frage "In $datei auf 127.0.0.1 eintragen? [J/n]") -notmatch '^[nN]$'
    }
    if (-not $eintragen) {
        Write-Host "  Hinweis: '$Domain' per DNS oder '127.0.0.1 $Domain' in $datei erreichbar machen." -ForegroundColor Yellow
        return
    }
    try {
        $vorweg = ''
        if ((Test-Path -LiteralPath $datei) -and (Get-Item -LiteralPath $datei).Length -gt 0) {
            $bytes = [IO.File]::ReadAllBytes($datei)
            if ($bytes[$bytes.Length - 1] -ne 10) { $vorweg = "`r`n" }
        }
        [IO.File]::AppendAllText($datei, "${vorweg}127.0.0.1`t$Domain`t# ConvoyPlan (Installer)`r`n", [Text.Encoding]::ASCII)
        Write-Host "✓ ${datei}: 127.0.0.1 $Domain" -ForegroundColor Green
    } catch {
        Write-Host "  WARNUNG: $datei liess sich nicht aendern (PowerShell als Administrator?). Von Hand eintragen:" -ForegroundColor Yellow
        Write-Host "           127.0.0.1 $Domain"
    }
}

# Eigene Overpass-Instanz (docker/overpass) - dieselbe Regel wie _overpass_waehlen
# und _overpass_env in install.sh. Ergebnis: @(an, rueckfall) als 1/0.
$OverpassEigeneUrl = 'http://overpass/api/interpreter'
$OverpassOeffentlichUrl = 'https://overpass-api.de/api/interpreter'
function Get-OverpassWahl {
    param([hashtable]$Alt, [switch]$OhneFrage)
    $an = if ("$($Alt['OVERPASS_LOCAL'])" -eq 'true') { 1 } else { 0 }
    $urls = "$($Alt['OVERPASS_URLS'])"
    $rueck = if ($an -and $urls -match 'overpass-api\.de') { 1 } else { 0 }
    if ($env:CONVOYPLAN_OVERPASS -match '^(1|true|yes|ja)$') { $an = 1 }
    elseif ($env:CONVOYPLAN_OVERPASS -match '^(0|false|no|nein)$') { $an = 0 }
    elseif (-not $Unattended -and -not $OhneFrage) {
        Write-Host ''
        Write-Host 'Eigene OpenStreetMap-Abfrage-Instanz (Overpass): Bruecken, Tankstellen und'
        Write-Host 'Baustellen kommen dann aus dieser Installation statt von overpass-api.de.'
        Write-Host 'Sie baut aus derselben Kartenregion wie das Routing, braucht zusaetzlich Platte'
        Write-Host 'und beim Aufbau Stunden.'
        $std = if ($an) { 'J/n' } else { 'j/N' }
        $antwort = Read-Frage "Eigene Instanz betreiben? [$std]"
        if ($antwort) { $an = if ($antwort -match '^[jJyY]') { 1 } else { 0 } }
    }
    if (-not $an) { return @(0, 0) }
    if ($env:CONVOYPLAN_OVERPASS_FALLBACK -match '^(1|true|yes|ja)$') { $rueck = 1 }
    elseif ($env:CONVOYPLAN_OVERPASS_FALLBACK -match '^(0|false|no|nein)$') { $rueck = 0 }
    elseif (-not $Unattended -and -not $OhneFrage) {
        $std = if ($rueck) { 'J/n' } else { 'j/N' }
        $antwort = Read-Frage "Solange sie baut, overpass-api.de fragen (die Route geht dann dorthin)? [$std]"
        if ($antwort) { $rueck = if ($antwort -match '^[jJyY]') { 1 } else { 0 } }
    }
    return @($an, $rueck)
}

# Schreibt OVERPASS_LOCAL/OVERPASS_URLS - nur, wenn die Compose-Datei (vom letzten
# Release) den Dienst kennt; eine von Hand gesetzte OVERPASS_URLS bleibt beim Abschalten.
function Set-OverpassEnv {
    param([string]$Verzeichnis, [int]$An, [int]$Rueckfall)
    $datei = Join-Path $Verzeichnis '.env'
    if ($An) {
        $compose = Get-Content (Join-Path $Verzeichnis 'docker-compose.yml') -ErrorAction SilentlyContinue
        if (-not ($compose | Where-Object { $_ -match '^  overpass:' })) {
            Write-Host '  WARNUNG: Diese Fassung der Stack-Dateien kennt die eigene Overpass-Instanz noch' -ForegroundColor Yellow
            Write-Host '           nicht. Sie kommt mit dem naechsten Release; bis dahin bleibt es bei' -ForegroundColor Yellow
            Write-Host '           overpass-api.de. Danach erneut mit CONVOYPLAN_OVERPASS=1.' -ForegroundColor Yellow
            return
        }
        $urls = if ($Rueckfall) { "$OverpassEigeneUrl,$OverpassOeffentlichUrl" } else { $OverpassEigeneUrl }
        Set-EnvZeile 'OVERPASS_LOCAL' 'true' $datei
        Set-EnvZeile 'OVERPASS_URLS' $urls $datei
        Write-Host '✓ Eigene Overpass-Instanz an' -ForegroundColor Green
    } else {
        Set-EnvZeile 'OVERPASS_LOCAL' '' $datei
        if ((Get-EnvValue 'OVERPASS_URLS' $datei).Trim('"').StartsWith($OverpassEigeneUrl)) {
            Set-EnvZeile 'OVERPASS_URLS' '' $datei
        }
    }
}

# Eingaben
$InstallDir = if ($env:CONVOYPLAN_DIR) { $env:CONVOYPLAN_DIR } else { Read-Input 'Installationsverzeichnis' (Join-Path $env:USERPROFILE 'convoyplan') 'CONVOYPLAN_DIR' }
$Ref = Get-ReleaseRef

# ── Bestehende Installation erkennen ─────────────────────────────────────────
$EnvFile = Join-Path $InstallDir '.env'
$Vorher = @{}
if (Test-Path $EnvFile) {
    foreach ($k in 'DOMAIN', 'ACME_EMAIL', 'POSTGRES_PASSWORD', 'JWT_SECRET', 'INSTANCE_MODE',
                   'OSM_DOWNLOAD_URL', 'OSM_FILENAME', 'JAVA_OPTS', 'LICENSE_KEY', 'GITHUB_TOKEN', 'CADDY_TLS_MODE',
                   'ADDITIONAL_HOSTS', 'OVERPASS_LOCAL', 'OVERPASS_URLS') {
        $Vorher[$k] = Get-EnvValue $k $EnvFile
    }
    # JAVA_OPTS steht in Anfuehrungszeichen in der .env — abziehen, sonst kommt bei
    # jeder Neukonfiguration eine Schicht dazu (""-Xmx8g ..."" liest Compose als leer).
    $Vorher['JAVA_OPTS'] = $Vorher['JAVA_OPTS'].Trim('"')
    $Vorher['ADDITIONAL_HOSTS'] = $Vorher['ADDITIONAL_HOSTS'].Trim('"')
    $Vorher['OVERPASS_LOCAL'] = $Vorher['OVERPASS_LOCAL'].Trim('"')
    $Vorher['OVERPASS_URLS'] = $Vorher['OVERPASS_URLS'].Trim('"')

    if ($Vorher['POSTGRES_PASSWORD'] -and $Vorher['DOMAIN']) {
        if ($Unattended) {
            $updateChoice = 'J'
        } else {
            Write-Host ''
            Write-Host "Bestehende ConvoyPlan-Installation in '$InstallDir' gefunden." -ForegroundColor Cyan
            Write-Host '  [J] Nur aktualisieren - Einstellungen beibehalten  (empfohlen)' -ForegroundColor Green
            Write-Host '  [n] Neu konfigurieren - Werte als Vorauswahl laden'
            $updateChoice = Read-Frage 'Auswahl [J/n]'
        }

        if ($updateChoice -ine 'n') {
            # ── UPDATE-MODUS ─────────────────────────────────────────────────
            Write-Host ''
            Write-Host '-> Fehlende Konfigurationseintraege ergaenzen...'
            Add-EnvKeyIfMissing 'STACK_FILE_PATH'       "$InstallDir\docker-compose.yml"                          $EnvFile
            Add-EnvKeyIfMissing 'CADDY_ENTRYPOINT_PATH' "$InstallDir\caddy\entrypoint.sh"                        $EnvFile
            Add-EnvKeyIfMissing 'COMPOSE_PROJECT_NAME'  'convoyplan'                                             $EnvFile
            Add-EnvKeyIfMissing 'UPDATER_IMAGE'         'ghcr.io/retttechsolutions/convoyplan/updater:latest'    $EnvFile
            Add-EnvKeyIfMissing 'BACKEND_IMAGE'         'ghcr.io/retttechsolutions/convoyplan/backend:latest'    $EnvFile
            Add-EnvKeyIfMissing 'FRONTEND_IMAGE'        'ghcr.io/retttechsolutions/convoyplan/frontend:latest'   $EnvFile
            Add-EnvKeyIfMissing 'GRAPHHOPPER_IMAGE'     'ghcr.io/retttechsolutions/convoyplan/graphhopper:latest' $EnvFile
            Add-EnvKeyIfMissing 'REGION_MERGE_IMAGE'    'ghcr.io/retttechsolutions/convoyplan/osmium:latest'      $EnvFile
            Add-EnvKeyIfMissing 'MEDIEN_IMAGE'          'ghcr.io/retttechsolutions/convoyplan/medien:latest'      $EnvFile
            Add-EnvKeyIfMissing 'OVERPASS_IMAGE'        'ghcr.io/retttechsolutions/convoyplan/overpass:latest'    $EnvFile
            Add-EnvKeyIfMissing 'GITHUB_REPO'           'RettTechSolutions/ConvoyPlan'                          $EnvFile
            if ($env:CONVOYPLAN_ADDITIONAL_HOSTS) {
                $zusatz = if ($env:CONVOYPLAN_ADDITIONAL_HOSTS -eq '-') { '' } else { Get-ZusatzHosts $env:CONVOYPLAN_ADDITIONAL_HOSTS }
                if ($null -eq $zusatz) { Stop-Installer "CONVOYPLAN_ADDITIONAL_HOSTS enthaelt einen ungueltigen Namen." 2 }
                Set-EnvZeile 'ADDITIONAL_HOSTS' $zusatz $EnvFile
                Write-Host "  ~ ADDITIONAL_HOSTS=$(if ($zusatz) { $zusatz } else { '(entfernt)' })" -ForegroundColor DarkGray
            }

            Get-StackDateien $InstallDir $Ref
            # Beim Update nur auf ausdruecklichen Wunsch (CONVOYPLAN_OVERPASS), ohne Rueckfrage.
            if ($env:CONVOYPLAN_OVERPASS) {
                $op = Get-OverpassWahl $Vorher -OhneFrage
                Set-OverpassEnv $InstallDir $op[0] $op[1]
            }
            Invoke-ImagesZiehen $InstallDir
            Start-Stack $InstallDir 'ConvoyPlan neu starten'

            Write-Host ''
            Write-Host '╔══════════════════════════════════════════════════════════╗' -ForegroundColor Green
            Write-Host '║  ConvoyPlan wurde aktualisiert!                          ║' -ForegroundColor Green
            Write-Host (("║  URL: https://$($Vorher['DOMAIN'])/").PadRight(59) + "║")    -ForegroundColor Green
            Write-Host '╚══════════════════════════════════════════════════════════╝' -ForegroundColor Green
            if ($Vorher['CADDY_TLS_MODE'] -eq 'internal') { Write-HinweisInterneCa $InstallDir }
            Write-Host ''
            Exit-Skript 0
        }
        Write-Host ''
        Write-Host '✓ Bestehende Werte als Vorauswahl geladen.'
    }
}
function Get-Vorher { param([string]$K) if ($Vorher.ContainsKey($K)) { return $Vorher[$K] } return '' }

$Domain = Read-Gueltig 'Domain (z.B. convoy.example.com)' (Get-Vorher 'DOMAIN') 'CONVOYPLAN_DOMAIN' `
    { param($v) Test-Domain $v } 'Nur Buchstaben, Ziffern, Punkte und Bindestriche.'

# TLS: Let's Encrypt oder Caddys interne CA (Server ohne Erreichbarkeit aus dem Internet)
$TlsMode = $env:CONVOYPLAN_TLS
if ($TlsMode -and $TlsMode -notin @('letsencrypt', 'internal')) {
    Stop-Installer "CONVOYPLAN_TLS kennt nur 'letsencrypt' oder 'internal' (nicht '$TlsMode')." 2
}
if (-not $TlsMode) {
    $TlsMode = if ((Get-Vorher 'CADDY_TLS_MODE') -eq 'internal') { 'internal' } else { 'letsencrypt' }
    if (-not $Unattended -and -not (Test-IpAdresse $Domain)) {
        Write-Host ''
        Write-Host 'HTTPS-Zertifikat:'
        Write-Host '  1) Let''s Encrypt - der Server ist aus dem Internet auf Port 80/443 erreichbar'
        Write-Host '  2) Interne CA    - nur im internen Netz; Browser muessen der Wurzel vertrauen'
        Write-Host '     (Ein eigenes Zertifikat der Organisation laedt man im Setup-Assistenten hoch.)'
        $std = if ($TlsMode -eq 'internal') { '2' } else { '1' }
        $wahl = Read-Frage "Auswahl [$std]"
        if (-not $wahl) { $wahl = $std }
        switch ($wahl) {
            '1' { $TlsMode = 'letsencrypt' }
            '2' { $TlsMode = 'internal' }
            default { Stop-Installer "Ungueltige Auswahl '$wahl'." 2 }
        }
    }
}
if (Test-IpAdresse $Domain) {
    Write-Host '  WARNUNG: Mit einer IP-Adresse laeuft ConvoyPlan nur ueber HTTP - ohne GPS im' -ForegroundColor Yellow
    Write-Host '           Fahrer-Link, Passkeys und Offline-Karten. Besser: DNS-Name + interne CA.' -ForegroundColor Yellow
}

# Weitere Namen: ohne Angabe bleibt, was in der .env stand.
if ($env:CONVOYPLAN_ADDITIONAL_HOSTS) {
    $ZusatzHosts = if ($env:CONVOYPLAN_ADDITIONAL_HOSTS -eq '-') { '' } else { Get-ZusatzHosts $env:CONVOYPLAN_ADDITIONAL_HOSTS }
    if ($null -eq $ZusatzHosts) { Stop-Installer "CONVOYPLAN_ADDITIONAL_HOSTS enthaelt einen ungueltigen Namen." 2 }
} else {
    $ZusatzHosts = Get-ZusatzHosts (Get-Vorher 'ADDITIONAL_HOSTS')
    if ($null -eq $ZusatzHosts) { $ZusatzHosts = '' }
}

$AcmeEmail = Read-Gueltig 'E-Mail fuer Lets Encrypt und Benachrichtigungen' (Get-Vorher 'ACME_EMAIL') 'CONVOYPLAN_EMAIL' `
    { param($v) Test-Email $v } 'Keine gueltige E-Mail-Adresse.'

# Datenbankpasswort: bestehendes bleibt, sonst Umgebung, sonst zufaellig.
$PrevPw = Get-Vorher 'POSTGRES_PASSWORD'
if ($env:CONVOYPLAN_DB_PASSWORD) {
    if (-not (Test-DbPasswort $env:CONVOYPLAN_DB_PASSWORD)) {
        Stop-Installer 'CONVOYPLAN_DB_PASSWORD: mindestens 12 Zeichen aus A-Z a-z 0-9 . _ ~ -' 2
    }
    if ($PrevPw -and $env:CONVOYPLAN_DB_PASSWORD -ne $PrevPw) {
        Stop-Installer 'Das Datenbankpasswort laesst sich hier nicht aendern: die Datenbank hat das alte schon.' 2
    }
    $DbPassword = $env:CONVOYPLAN_DB_PASSWORD
} elseif ($PrevPw) {
    $DbPassword = $PrevPw
} else {
    $DbPassword = New-ZufallsHex 24
    Write-Host '✓ Datenbankpasswort zufaellig erzeugt (steht in der .env)' -ForegroundColor Green
}

# Region — dieselben Werte wie _region_aufloesen in install.sh
$PrevOsmUrl   = Get-Vorher 'OSM_DOWNLOAD_URL'
$PrevOsmFile  = Get-Vorher 'OSM_FILENAME'
$PrevJavaOpts = Get-Vorher 'JAVA_OPTS'
$OsmChoice = $env:CONVOYPLAN_REGION
if (-not $OsmChoice) {
    if ($Unattended) {
        $OsmChoice = if ($PrevOsmFile) { '' } else { 'dach' }
    } else {
        Write-Host ''
        Write-Host 'OSM-Region waehlen:'
        Write-Host '  1) DACH: DE+AT+CH+LI (~6 GB Download, 8 GB Heap fuer den Import)'
        Write-Host '  2) Deutschland       (~4,5 GB, 6 GB Heap)'
        Write-Host '  3) Bayern            (~0,8 GB, 3 GB Heap)'
        Write-Host '  4) Berlin            (~0,1 GB, fuer Tests)'
        Write-Host '  5) Eigene URL eingeben (https://download.geofabrik.de/...osm.pbf)'
        # Bei einer Neukonfiguration bleibt die bisherige Region mit Enter erhalten.
        if ($PrevOsmFile) {
            $OsmChoice = Read-Frage "Auswahl [Enter = beibehalten: $PrevOsmFile]"
        } else {
            $OsmChoice = Read-Frage 'Auswahl [1]'
            if (-not $OsmChoice) { $OsmChoice = '1' }
        }
        if ($OsmChoice -eq '5') { $OsmChoice = Read-Input 'OSM-Download-URL' '' 'CONVOYPLAN_REGION' }
    }
}

# JAVA_OPTS scale with the region's PBF size — must match install.sh, otherwise
# the DACH default OOMs on a 2 GB heap during the graph import.
$XmxGb = 4
switch -Regex ($OsmChoice) {
    '^$'                  { $OsmUrl  = $PrevOsmUrl
                            $OsmFile = $PrevOsmFile
                            $JavaOpts = if ($PrevJavaOpts) { $PrevJavaOpts } else { '-Xmx4g -Xms1g -XX:+UseG1GC' }
                            if ($JavaOpts -match '-Xmx([0-9]+)[gG]') { $XmxGb = [int]$Matches[1] } }
    '^(1|dach)$'          { $OsmUrl  = 'https://download.geofabrik.de/europe/dach/dach-latest.osm.pbf'
                            $OsmFile = 'dach-latest.osm.pbf'
                            $JavaOpts = '-Xmx8g -Xms1g -XX:+UseG1GC'; $XmxGb = 8 }
    '^(2|germany|deutschland)$' { $OsmUrl  = 'https://download.geofabrik.de/europe/germany/germany-latest.osm.pbf'
                            $OsmFile = 'germany-latest.osm.pbf'
                            $JavaOpts = '-Xmx6g -Xms1g -XX:+UseG1GC'; $XmxGb = 6 }
    '^(3|bayern)$'        { $OsmUrl  = 'https://download.geofabrik.de/europe/germany/bayern/bayern-latest.osm.pbf'
                            $OsmFile = 'bayern-latest.osm.pbf'
                            $JavaOpts = '-Xmx3g -Xms512m -XX:+UseG1GC'; $XmxGb = 3 }
    '^(4|berlin)$'        { $OsmUrl  = 'https://download.geofabrik.de/europe/germany/berlin/berlin-latest.osm.pbf'
                            $OsmFile = 'berlin-latest.osm.pbf'
                            $JavaOpts = '-Xmx1g -Xms256m -XX:+UseG1GC'; $XmxGb = 1 }
    '^https://[A-Za-z0-9./_-]+\.osm\.pbf$' { $OsmUrl  = $OsmChoice
                            $OsmFile = [IO.Path]::GetFileName($OsmChoice)
                            $JavaOpts = '-Xmx4g -Xms1g -XX:+UseG1GC' }
    default { Stop-Installer "Unbekannte Region '$OsmChoice' (dach, germany, bayern, berlin oder https://...osm.pbf)." 2 }
}

# Lizenzschluessel: bei einer Neukonfiguration bleibt ein vorhandener
# Wert mit Enter erhalten. Frueher schrieb das Skript die .env ohne ihn neu, und
# der Schluessel war weg.
$PrevLicense = Get-Vorher 'LICENSE_KEY'
$LicenseKey = $env:CONVOYPLAN_LICENSE
if (-not $LicenseKey -and -not $Unattended) {
    if ($PrevLicense) {
        $LicenseKey = Read-Frage 'Lizenzschluessel [Enter = bestehenden beibehalten]'
    } else {
        $LicenseKey = Read-Frage 'Lizenzschluessel [Enter = Demo-Modus]'
    }
}
if (-not $LicenseKey) { $LicenseKey = $PrevLicense }
if ($LicenseKey -and $LicenseKey -notmatch '^[A-Za-z0-9._~+/=:-]+$') {
    Stop-Installer 'Der Lizenzschluessel enthaelt unzulaessige Zeichen.' 2
}
# Kein GitHub-Token: Das Repository ist oeffentlich, Updater und Backend lesen
# die GitHub-API auch ohne. Ein Token hebt nur das Rate-Limit (60 -> 5000
# Anfragen/Stunde je IP) und laesst sich bei Bedarf im Admin-Panel hinterlegen.
# Ein vorhandener Eintrag aus einer frueheren Installation bleibt erhalten.
$GithubToken = Get-Vorher 'GITHUB_TOKEN'

# JWT_SECRET: bestehenden beibehalten oder neu generieren
$JwtSecret = Get-Vorher 'JWT_SECRET'
if (-not $JwtSecret) { $JwtSecret = New-ZufallsHex 32 }

$Overpass = Get-OverpassWahl $Vorher

Write-Host ''
Test-Vorab $XmxGb 80 443
Set-HostsEintrag $Domain $TlsMode

New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Get-StackDateien $InstallDir $Ref

# .env schreiben — die Betriebsart bleibt, wie sie war (Standard: selfhost)
$InstanceMode = Get-Vorher 'INSTANCE_MODE'
if (-not $InstanceMode) { $InstanceMode = 'selfhost' }
$EnvContent = @"
POSTGRES_USER=convoyplan
POSTGRES_PASSWORD=$DbPassword
POSTGRES_DB=convoyplan
JWT_SECRET=$JwtSecret
DOMAIN=$Domain
ACME_EMAIL=$AcmeEmail
HTTP_PORT=80
HTTPS_PORT=443
OSM_DOWNLOAD_URL=$OsmUrl
OSM_FILENAME=$OsmFile
JAVA_OPTS="$JavaOpts"
BACKEND_IMAGE=ghcr.io/retttechsolutions/convoyplan/backend:latest
FRONTEND_IMAGE=ghcr.io/retttechsolutions/convoyplan/frontend:latest
GRAPHHOPPER_IMAGE=ghcr.io/retttechsolutions/convoyplan/graphhopper:latest
UPDATER_IMAGE=ghcr.io/retttechsolutions/convoyplan/updater:latest
REGION_MERGE_IMAGE=ghcr.io/retttechsolutions/convoyplan/osmium:latest
MEDIEN_IMAGE=ghcr.io/retttechsolutions/convoyplan/medien:latest
OVERPASS_IMAGE=ghcr.io/retttechsolutions/convoyplan/overpass:latest
GITHUB_REPO=RettTechSolutions/ConvoyPlan
INSTANCE_MODE=$InstanceMode
STACK_FILE_PATH=$InstallDir\docker-compose.yml
CADDY_ENTRYPOINT_PATH=$InstallDir\caddy\entrypoint.sh
COMPOSE_PROJECT_NAME=convoyplan
"@
if ($TlsMode -eq 'internal') { $EnvContent += "`nCADDY_TLS_MODE=internal" }
if ($LicenseKey)  { $EnvContent += "`nLICENSE_KEY=$LicenseKey" }
if ($GithubToken) { $EnvContent += "`nGITHUB_TOKEN=$GithubToken" }
if ($ZusatzHosts) { $EnvContent += "`n# Weitere Namen der Instanz (IP, .local, zweiter DNS-Eintrag)`nADDITIONAL_HOSTS=`"$ZusatzHosts`"" }

# Write UTF-8 WITHOUT BOM — Windows PowerShell 5.1's `Set-Content -Encoding UTF8`
# prepends a BOM, which makes Docker Compose read the first line as
# "﻿POSTGRES_USER" and silently fall back to defaults.
$Utf8NoBom = New-Object System.Text.UTF8Encoding $false
# Mit Zeilenende am Schluss — sonst klebt ein spaeteres `echo ... >> .env`
# an der letzten Zeile fest.
[System.IO.File]::WriteAllText((Join-Path $InstallDir '.env'), $EnvContent + "`n", $Utf8NoBom)
Set-OverpassEnv $InstallDir $Overpass[0] $Overpass[1]

# Stack starten
Invoke-ImagesZiehen $InstallDir
Start-Stack $InstallDir 'ConvoyPlan starten'

$Schema = if (Test-IpAdresse $Domain) { 'http' } else { 'https' }
Write-Host ''
Write-Host '╔══════════════════════════════════════════════════════════╗' -ForegroundColor Green
Write-Host '║  ConvoyPlan laeuft!                                      ║' -ForegroundColor Green
Write-Host (("║  Setup-Wizard: ${Schema}://$Domain/setup").PadRight(59) + "║") -ForegroundColor Green
Write-Host '╚══════════════════════════════════════════════════════════╝' -ForegroundColor Green
if ($TlsMode -eq 'internal') { Write-HinweisInterneCa $InstallDir }
Write-Host '  Backup: die Skripte scripts/backup.sh und restore.sh brauchen eine Linux-Shell.' -ForegroundColor DarkGray
Write-Host '  Unter Windows Docker Desktop ist ConvoyPlan fuer Test und Erprobung gedacht.' -ForegroundColor DarkGray
Write-Host '  Deinstallieren (Daten bleiben, ausser auf ausdruecklichen Wunsch):' -ForegroundColor DarkGray
Write-Host "    `$env:CONVOYPLAN_DIR='$InstallDir'; irm https://convoyplan.de/uninstall.ps1 | iex" -ForegroundColor DarkGray
Write-Host ''

} catch {
    if ("$($_.Exception.Message)" -ne $EndeMarke) { throw }
    if (-not (Test-OffeneEingabe)) { exit $global:LASTEXITCODE }
}
