# Shared by install.ps1, start.ps1, stop.ps1 and uninstall.ps1 (dot-sourced).
# Written for Windows PowerShell 5.1, which every Windows 10/11 has.
$ErrorActionPreference = 'Stop'
# Invoke-WebRequest is many times slower with the progress bar on
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$AppName = 'Building Value Discovery'
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root 'backend'
$Frontend = Join-Path $Root 'frontend'
$Runtime = Join-Path $Root 'runtime'
$DataDir = Join-Path $Root 'data'
$LogDir = Join-Path $Runtime 'logs'
$Venv = Join-Path $Runtime 'venv'
$VenvPython = Join-Path $Venv 'Scripts\python.exe'
$ConfigFile = Join-Path $Runtime 'bvd.env'
$ServerFile = Join-Path $Runtime 'server.json'
$ConnectionFile = Join-Path $Runtime 'connection.txt'
$FirewallScript = Join-Path $PSScriptRoot 'firewall.ps1'
$IconFile = Join-Path $PSScriptRoot 'bvd.ico'
$DefaultPort = 8000
$AppPort = $DefaultPort
$AppUrl = "http://localhost:$AppPort"

# Same address Ollama itself listens on: OLLAMA_HOST when set (a bind address such as 0.0.0.0 is reached on 127.0.0.1)
function Get-OllamaUrl {
    $h = $env:OLLAMA_HOST
    if (-not $h) { return 'http://127.0.0.1:11434' }
    if ($h -notmatch '^https?://') { $h = "http://$h" }
    $u = [uri]$h
    $hostName = if ($u.Host -in @('0.0.0.0', '::', '[::]', '')) { '127.0.0.1' } else { $u.Host }
    $port = if ($h -match ':\d+/?$') { $u.Port } else { 11434 }
    return "$($u.Scheme)://${hostName}:$port"
}
$OllamaUrl = Get-OllamaUrl

# ---------------------------------------------------------------- desktop window

# The application opens in its own window (no tabs, no address bar, its own taskbar entry), not in a browser tab.
# That window is Microsoft Edge (on every Windows 10/11) or Google Chrome in app mode, with a private profile folder so
# it never touches the user's own browser. With neither installed the default browser is used.
$AppWindowProfile = Join-Path $Runtime 'window'

function Find-AppBrowser {
    foreach ($p in @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
                     "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
                     "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
                     "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
                     "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe")) {
        if ($p -and (Test-Path $p)) { return $p }
    }
    return $null
}

# $true when the application opened in its own window, $false when it fell back to the default browser.
function Open-AppWindow([string]$Url) {
    $browser = Find-AppBrowser
    if (-not $browser) { Start-Process $Url; return $false }
    New-Item -ItemType Directory -Force -Path $AppWindowProfile | Out-Null
    # sync and extensions off: a new Edge profile would otherwise sign in with the Windows account and pull in the
    # user's extensions and their welcome pages
    $windowArgs = @("--app=$Url", "--user-data-dir=`"$AppWindowProfile`"", '--window-size=1440,900', '--no-first-run',
                    '--no-default-browser-check', '--disable-background-mode', '--disable-sync', '--disable-extensions',
                    '--disable-features=msEdgeSidebarV2,msShoppingAssistant,msEdgeOnRamp,EdgeEntraSignin')
    Start-Process -FilePath $browser -ArgumentList $windowArgs | Out-Null
    return $true
}

# $true while a window of that private profile is open. $true when it cannot be told, so the application is never
# stopped by mistake.
function Test-AppWindowOpen {
    try {
        $found = Get-CimInstance Win32_Process -Filter "Name = 'msedge.exe' OR Name = 'chrome.exe'" -ErrorAction Stop |
            Where-Object { $_.CommandLine -and $_.CommandLine.Contains($AppWindowProfile) } | Select-Object -First 1
        return [bool]$found
    } catch {
        return $true
    }
}

# ---------------------------------------------------------------- console output

$script:StepNo = 0
$script:TotalSteps = 0
function Write-Step([string]$Message) {
    Write-Host ''
    if ($script:TotalSteps -gt 0) {
        $script:StepNo++
        Write-Host "[$($script:StepNo)/$($script:TotalSteps)] $Message" -ForegroundColor Cyan
    } else {
        Write-Host "==> $Message" -ForegroundColor Cyan
    }
}
function Write-Ok([string]$Message) { Write-Host "    OK  $Message" -ForegroundColor Green }
function Write-Info([string]$Message) { Write-Host "        $Message" }
function Write-Warn([string]$Message) { Write-Host "    !!  $Message" -ForegroundColor Yellow }

function Update-SessionPath {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}

# Cursor (and similar) shells set PLAYWRIGHT_BROWSERS_PATH to an empty sandbox cache, so Chromium
# PDF rendering fails even when browsers are already installed under %LOCALAPPDATA%\ms-playwright.
function Reset-PlaywrightBrowsersPath {
    $current = $env:PLAYWRIGHT_BROWSERS_PATH
    if (-not $current) { return }
    $default = Join-Path $env:LOCALAPPDATA 'ms-playwright'
    if ($current -like '*cursor-sandbox-cache*' -or -not (Test-Path $current)) {
        if (Test-Path $default) { $env:PLAYWRIGHT_BROWSERS_PATH = $default }
        else { Remove-Item Env:PLAYWRIGHT_BROWSERS_PATH -ErrorAction SilentlyContinue }
    }
}

# ---------------------------------------------------------------- native programs, downloads, retries

# Runs a native program and returns its trimmed stdout, or $null when it fails or is missing.
# PowerShell 5.1 turns native stderr into terminating errors under ErrorActionPreference=Stop, hence the local Continue.
function Get-NativeOutput([string]$Exe, [string[]]$Arguments) {
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $Exe @Arguments 2>$null
        if ($LASTEXITCODE -eq 0) { return ($out | Out-String).Trim() }
        return $null
    } catch {
        return $null
    } finally {
        $ErrorActionPreference = $old
    }
}

# Runs a native program with its output shown in the console; throws when it exits non-zero.
function Invoke-Native([string]$Exe, [string[]]$Arguments, [string]$What) {
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $Exe @Arguments | Out-Host } finally { $ErrorActionPreference = $old }
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit code $LASTEXITCODE)." }
}

function Invoke-WithRetry([scriptblock]$Action, [string]$What, [int]$Attempts = 3) {
    for ($i = 1; $i -le $Attempts; $i++) {
        try { return (& $Action) } catch {
            if ($i -eq $Attempts) { throw }
            $wait = 5 * $i
            Write-Warn "$What failed ($($_.Exception.Message)). Retrying in $wait s (attempt $($i + 1) of $Attempts)..."
            Start-Sleep -Seconds $wait
        }
    }
}

function Invoke-Download([string]$Url, [string]$OutFile) {
    Write-Info "Downloading $Url"
    Invoke-WithRetry { Invoke-WebRequest -Uri $Url -OutFile $OutFile -UseBasicParsing } "Download of $Url"
}

function Test-Internet {
    try { Invoke-WebRequest 'https://ollama.com' -Method Head -UseBasicParsing -TimeoutSec 8 | Out-Null; return $true } catch { return $false }
}

function Test-Winget { return [bool](Get-Command winget.exe -ErrorAction SilentlyContinue) }

function Install-WithWinget([string]$Id, [string[]]$Extra = @()) {
    if (-not (Test-Winget)) { return $false }
    $wingetArgs = @('install', '--id', $Id, '-e', '--silent', '--accept-package-agreements', '--accept-source-agreements', '--disable-interactivity') + $Extra
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & winget.exe @wingetArgs | Out-Host } finally { $ErrorActionPreference = $old }
    Update-SessionPath
    # -1978335189 = already installed / no newer version
    return ($LASTEXITCODE -eq 0 -or $LASTEXITCODE -eq -1978335189)
}

# ---------------------------------------------------------------- configuration (runtime\bvd.env)

function Read-Config {
    $cfg = [ordered]@{}
    if (Test-Path $ConfigFile) {
        foreach ($line in Get-Content $ConfigFile) {
            if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$') { $cfg[$Matches[1]] = $Matches[2].Trim() }
        }
    }
    return $cfg
}

# Process environment variables take precedence over backend\.env in the app's settings.
function Import-Config {
    $cfg = Read-Config
    foreach ($k in $cfg.Keys) { [Environment]::SetEnvironmentVariable($k, $cfg[$k], 'Process') }
    return $cfg
}

# ---------------------------------------------------------------- network access (APP_HOST, API_KEY)

# Network mode: the server listens on every interface instead of only this PC (127.0.0.1).
function Test-NetworkHost([string]$HostName) {
    return [bool]$HostName -and $HostName -notin @('127.0.0.1', 'localhost', '::1')
}

# "a,b" and @('a', 'b') alike: Install.bat passes lists as one comma-separated string
function Split-List([string[]]$Items) {
    return @($Items | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
}

# Runs firewall.ps1 (which asks for administrator rights when it has to change the rule); $true when the rule is as asked.
function Invoke-Firewall([string[]]$FirewallArgs) {
    if (-not (Test-Path $FirewallScript)) { return $false }
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & (Join-Path $PSHOME 'powershell.exe') -NoProfile -ExecutionPolicy Bypass -File $FirewallScript @FirewallArgs | Out-Host }
    finally { $ErrorActionPreference = $old }
    return $LASTEXITCODE -eq 0
}

# 32 random bytes, base64url (43 characters, safe in headers, URLs and .env files)
function New-ApiKey {
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

# This PC's IPv4 addresses that other computers can reach: adapters with a default gateway first; no loopback,
# link-local or virtual switch (Hyper-V, WSL, VirtualBox, VMware) adapters.
function Get-LanAddresses {
    $routed = @(Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue | ForEach-Object { $_.InterfaceIndex })
    $addrs = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object {
        $_.IPAddress -notmatch '^(127\.|169\.254\.)' -and $_.AddressState -eq 'Preferred' -and
        $_.InterfaceAlias -notmatch 'vEthernet|WSL|VirtualBox|VMware|Loopback'
    }
    return @($addrs | Sort-Object { $routed -notcontains $_.InterfaceIndex } |
        ForEach-Object { $_.IPAddress } | Select-Object -Unique)
}

# Networks with the Public profile: the firewall rule (Private and Domain only) does not open the port there.
function Get-PublicNetworks {
    return @(Get-NetConnectionProfile -ErrorAction SilentlyContinue | Where-Object { $_.NetworkCategory -eq 'Public' } |
        ForEach-Object { "$($_.Name) ($($_.InterfaceAlias))" })
}

# The connection sheet to give to the team of the other application (runtime\connection.txt).
function Write-ConnectionInfo($Config, [int]$Port) {
    $ips = @(Get-LanAddresses)
    $main = if ($ips) { $ips[0] } else { $env:COMPUTERNAME }
    $base = "http://${main}:$Port"
    $key = $Config['API_KEY']
    $scope = if ($Config['FIREWALL_ALLOW_FROM']) { $Config['FIREWALL_ALLOW_FROM'] } else { 'LocalSubnet' }
    $lines = @(
        "$AppName - connection details",
        "Written $(Get-Date -Format 'yyyy-MM-dd HH:mm') on $env:COMPUTERNAME. Give this to the team of the other application.",
        '',
        "Application (browser):      $base/",
        "API base URL:               $base/api/v1",
        "API documentation:          $base/docs   (OpenAPI schema: $base/openapi.json)",
        "API key:                    $key",
        '',
        'Send the key on every /api/v1 request, in either header:',
        "    X-API-Key: $key",
        "    Authorization: Bearer $key",
        'The health checks (/api/v1/health, /api/v1/health/ready) and /api/v1/auth/me work without it.',
        'People opening the application in a browser on another computer are asked for the key once.',
        '',
        'Try it:',
        "    curl -H `"X-API-Key: $key`" $base/api/v1/buildings",
        "    Invoke-RestMethod $base/api/v1/buildings -Headers @{ 'X-API-Key' = '$key' }",
        ''
    )
    if ($ips.Count -gt 1) { $lines += "Other addresses of this PC:  $(($ips | Select-Object -Skip 1 | ForEach-Object { "http://${_}:$Port" }) -join ', ')" }
    $lines += "By computer name:            http://${env:COMPUTERNAME}:$Port"
    $lines += "Firewall allows:             $scope (Private and Domain networks)"
    $lines += ''
    $lines += "Integration guide: $(Join-Path $Root 'docs\INTEGRATION.md')"
    $lines += 'New key: Install.bat -AllowNetwork -NewApiKey (the other application must then use the new key).'
    $lines += 'Turn network access off: Install.bat -LocalOnly'
    Set-Content -Path $ConnectionFile -Value $lines -Encoding UTF8
    return $base
}

# ---------------------------------------------------------------- Ollama

function Find-Ollama {
    $cmd = Get-Command ollama.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($p in @("$env:LOCALAPPDATA\Programs\Ollama\ollama.exe", "$env:ProgramFiles\Ollama\ollama.exe")) {
        if (Test-Path $p) { return $p }
    }
    return $null
}

function Test-OllamaServer {
    try { Invoke-RestMethod "$OllamaUrl/api/version" -TimeoutSec 3 | Out-Null; return $true } catch { return $false }
}

function Wait-OllamaServer([int]$Seconds) {
    for ($i = 0; $i -lt $Seconds; $i++) {
        if (Test-OllamaServer) { return $true }
        Start-Sleep -Seconds 1
    }
    return $false
}

function Start-OllamaServer([string]$OllamaExe) {
    if (Test-OllamaServer) { return $true }
    $trayApp = Join-Path (Split-Path $OllamaExe) 'ollama app.exe'
    if (Test-Path $trayApp) {
        Write-Info 'Starting the Ollama app...'
        Start-Process -FilePath $trayApp | Out-Null
        if (Wait-OllamaServer 30) { return $true }
    }
    Write-Info 'Starting the Ollama server...'
    Start-Process -FilePath $OllamaExe -ArgumentList 'serve' -WindowStyle Hidden | Out-Null
    return (Wait-OllamaServer 60)
}

function Get-OllamaModels {
    $r = Invoke-RestMethod "$OllamaUrl/api/tags" -TimeoutSec 15
    return @($r.models | ForEach-Object { [string]$_.name })
}

# Same rule as app/ai/registry.py: "bge-m3" matches "bge-m3:latest".
function Test-ModelInstalled([string]$Name, [string[]]$Installed) {
    if ($Installed -contains $Name) { return $true }
    return ($Name -notmatch ':' -and $Installed -contains "${Name}:latest")
}

# Pulls every model in $Models that Ollama does not have yet (an interrupted pull resumes). Returns the ones that failed.
function Install-OllamaModels([string]$OllamaExe, [string[]]$Models) {
    $failed = @()
    $installed = Get-OllamaModels
    foreach ($m in ($Models | Select-Object -Unique)) {
        if (Test-ModelInstalled $m $installed) { Write-Ok "Model $m is installed"; continue }
        Write-Info "Downloading model $m (this can take a long time on the first install)..."
        try {
            Invoke-WithRetry { Invoke-Native $OllamaExe @('pull', $m) "ollama pull $m" } "Download of model $m"
            Write-Ok "Model $m downloaded"
        } catch {
            Write-Warn $_.Exception.Message
            $failed += $m
        }
    }
    return $failed
}

# Loads the chat model in the background so the first AI request in the app does not wait for it.
function Start-ModelWarmup([string]$ChatModel) {
    if (-not $ChatModel) { return }
    try {
        $wc = New-Object System.Net.WebClient
        $wc.Headers['Content-Type'] = 'application/json'
        $wc.UploadStringAsync([uri]"$OllamaUrl/api/generate", (@{ model = $ChatModel } | ConvertTo-Json -Compress))
    } catch { }
}

# ---------------------------------------------------------------- the application server

function Test-AppHealth([int]$Port = $AppPort) {
    try { Invoke-RestMethod "http://127.0.0.1:$Port/api/v1/health" -TimeoutSec 3 | Out-Null; return $true } catch { return $false }
}

function Test-AppReady([int]$Port = $AppPort) {
    try { Invoke-RestMethod "http://127.0.0.1:$Port/api/v1/health/ready" -TimeoutSec 5 | Out-Null; return $true } catch { return $false }
}

function Test-PortFree([int]$Port) {
    return -not (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
}

function Find-FreePort([int]$Preferred) {
    for ($p = $Preferred; $p -lt $Preferred + 50; $p++) { if (Test-PortFree $p) { return $p } }
    throw "No free port between $Preferred and $($Preferred + 49)."
}

function Invoke-Migrations {
    Push-Location $Backend
    try { Invoke-Native $VenvPython @('-m', 'alembic', 'upgrade', 'head') 'Database migration' } finally { Pop-Location }
}

# The server started by start.ps1, from runtime\server.json, or $null when it is not running.
function Get-RunningServer {
    if (-not (Test-Path $ServerFile)) { return $null }
    try { $s = Get-Content $ServerFile -Raw | ConvertFrom-Json } catch { return $null }
    if (-not (Get-Process -Id $s.pid -ErrorAction SilentlyContinue)) { return $null }
    if (-not (Test-AppHealth $s.port)) { return $null }
    return $s
}

# Kills the process and its children: the venv's python.exe is a launcher that runs the real interpreter as a child.
function Stop-ProcessTree([int]$ProcessId) {
    if (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue) {
        Get-NativeOutput 'taskkill.exe' @('/PID', "$ProcessId", '/T', '/F') | Out-Null
    }
}

# Stops the server started by start.ps1 and any interpreter of this install still serving the app.
function Stop-AppServer {
    $stopped = $false
    $port = $null
    if (Test-Path $ServerFile) {
        $s = $null
        try { $s = Get-Content $ServerFile -Raw | ConvertFrom-Json } catch { }
        # removed first: start.ps1 treats a server that exits while this file exists as a crash
        Remove-Item $ServerFile -Force -ErrorAction SilentlyContinue
        if ($s) {
            $port = [int]$s.port
            if (Get-Process -Id $s.pid -ErrorAction SilentlyContinue) { Stop-ProcessTree $s.pid; $stopped = $true }
            # the tray launcher notices within a few seconds and exits; wait so its log is closed (uninstall deletes it)
            if ($s.launcher -and $s.launcher -ne $PID) {
                Wait-Process -Id $s.launcher -Timeout 15 -ErrorAction SilentlyContinue
            }
        }
    }
    # launchers of this install whose start.ps1 is gone
    $venvPattern = [regex]::Escape($Venv)
    Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.ExecutablePath -match $venvPattern -and $_.CommandLine -match 'app\.main:app' } |
        ForEach-Object { Stop-ProcessTree $_.ProcessId; $stopped = $true }
    # an interpreter left behind on this install's port (it runs as the base python.exe, so only the port identifies it)
    if ($port) {
        foreach ($c in @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)) {
            $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $($c.OwningProcess)" -ErrorAction SilentlyContinue
            if ($proc -and $proc.CommandLine -match 'app\.main:app') { Stop-ProcessTree $proc.ProcessId; $stopped = $true }
        }
    }
    return $stopped
}
