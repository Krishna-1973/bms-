<#
.SYNOPSIS
    Starts Building Value Discovery: makes sure Ollama and the models are ready, starts the server and opens the
    application in its own desktop window.

.DESCRIPTION
    The application opens in a window of its own (Microsoft Edge or Chrome in app mode: no tabs, no address bar), not
    in a browser tab. Closing that window closes the application. It runs in the background with an icon in the
    notification area: double-click it to open the window again, right-click it for the logs or to stop.
    -Console shows the server output in this window instead. Starting it again while it runs just opens the window.

.PARAMETER Port
    Port to use. Default: APP_PORT from runtime\bvd.env (8000). When it is taken, the next free port is used, except
    with network access on (APP_HOST=0.0.0.0, Install.bat -AllowNetwork), where the port stays fixed.
#>
[CmdletBinding()]
param(
    [int]$Port,
    [switch]$NoBrowser,
    [switch]$Console
)

. (Join-Path $PSScriptRoot 'common.ps1')

$UseTray = -not $Console
$StartLog = Join-Path $LogDir 'start.log'
$ServerLog = Join-Path $LogDir 'server.log'
$ServerOutLog = Join-Path $LogDir 'server.stdout.log'
$script:Tray = $null
$script:Server = $null
$script:Mutex = $null

function Show-Status([string]$Text) {
    Write-Info $Text
    if ($script:Tray) {
        $tip = "$AppName - $Text"
        if ($tip.Length -gt 63) { $tip = $tip.Substring(0, 63) }
        $script:Tray.Text = $tip
        [System.Windows.Forms.Application]::DoEvents()
    }
}

function Show-Notice([string]$Text, [string]$Kind = 'Info') {
    if ($Kind -eq 'Warning') { Write-Warn $Text } else { Write-Ok $Text }
    if ($script:Tray) { $script:Tray.ShowBalloonTip(8000, $AppName, $Text, [System.Windows.Forms.ToolTipIcon]::$Kind) }
}

function Exit-WithError([string]$Message) {
    Write-Host ''
    Write-Host $Message -ForegroundColor Red
    if ($UseTray) {
        Add-Type -AssemblyName System.Windows.Forms
        [System.Windows.Forms.MessageBox]::Show("$Message`n`nDetails: $LogDir", $AppName, 'OK', 'Error') | Out-Null
    } elseif ($Host.Name -eq 'ConsoleHost') {
        Read-Host 'Press Enter to close' | Out-Null
    }
    exit 1
}

function Open-App([string]$Url) {
    if ($NoBrowser) { return }
    if (Open-AppWindow $Url) { $script:WindowOpened = $true }
}

function Get-LogTail([string]$Path, [int]$Lines = 8) {
    if (-not (Test-Path $Path)) { return '' }
    return ((Get-Content $Path -Tail $Lines -ErrorAction SilentlyContinue) -join "`n")
}

function New-TrayIcon {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    [System.Windows.Forms.Application]::EnableVisualStyles()
    $tray = New-Object System.Windows.Forms.NotifyIcon
    try { $tray.Icon = New-Object System.Drawing.Icon -ArgumentList $IconFile, 32, 32 } catch { $tray.Icon = [System.Drawing.SystemIcons]::Application }
    $tray.Text = "$AppName - starting"
    $tray.Visible = $true
    return $tray
}

function Wait-TrayLoop {
    $menu = New-Object System.Windows.Forms.ContextMenuStrip
    $open = $menu.Items.Add("Open $AppName")
    $open.Font = New-Object System.Drawing.Font($open.Font, [System.Drawing.FontStyle]::Bold)
    $open.Add_Click({ Open-AppWindow $script:AppUrl | Out-Null })
    if ($script:NetworkUrl) {
        $menu.Items.Add('Connection details (for other applications)').Add_Click({ Start-Process notepad.exe $script:ConnectionFile }) | Out-Null
    }
    $menu.Items.Add('Show logs').Add_Click({ Start-Process explorer.exe $script:LogDir }) | Out-Null
    $menu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator)) | Out-Null
    $menu.Items.Add("Stop $AppName").Add_Click({ [System.Windows.Forms.Application]::ExitThread() }) | Out-Null
    $script:Tray.ContextMenuStrip = $menu
    $script:Tray.Add_MouseDoubleClick({ Open-AppWindow $script:AppUrl | Out-Null })
    $tip = if ($script:NetworkUrl) { "$AppName - $script:NetworkUrl" } else { "$AppName - running on port $script:AppPort" }
    $script:Tray.Text = if ($tip.Length -gt 63) { $tip.Substring(0, 63) } else { $tip }

    $script:ServerDied = $false
    $script:WindowSeen = $false
    $timer = New-Object System.Windows.Forms.Timer
    $timer.Interval = 3000
    $timer.Add_Tick({
        if ($script:Server.HasExited) {
            Start-Sleep -Milliseconds 500
            # stop.ps1 removes server.json before it stops the server; otherwise the server stopped by itself
            $script:ServerDied = Test-Path $script:ServerFile
            [System.Windows.Forms.Application]::ExitThread()
        } elseif ($script:WindowOpened) {
            # Keep the server running in the tray after the window closes so long analyses,
            # AI reads and report renders can finish. Stop via the tray menu or Stop.bat.
            if (Test-AppWindowOpen) { $script:WindowSeen = $true }
        }
    })
    $timer.Start()
    [System.Windows.Forms.Application]::Run()
    $timer.Stop()
    if ($script:ServerDied) {
        [System.Windows.Forms.MessageBox]::Show("$AppName stopped unexpectedly.`n`n$(Get-LogTail $ServerLog)`n`nDetails: $LogDir",
            $AppName, 'OK', 'Error') | Out-Null
    }
}

# ---------------------------------------------------------------- main

if (-not (Test-Path $ConfigFile) -or -not (Test-Path $VenvPython)) {
    Exit-WithError "$AppName is not installed yet. Run Install.bat first."
}
$running = Get-RunningServer
if ($running) {
    Write-Ok "$AppName is already running on port $($running.port)"
    Open-App "http://localhost:$($running.port)"
    exit 0
}

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$transcript = $true
try { Start-Transcript -Path $StartLog | Out-Null } catch { $transcript = $false }
try {
    if ($Console) { $Host.UI.RawUI.WindowTitle = $AppName }
    Update-SessionPath
    Reset-PlaywrightBrowsersPath
    $cfg = Import-Config

    # one launcher at a time: a second double-click waits for the first one and opens the browser
    $script:Mutex = New-Object System.Threading.Mutex($false, 'Local\BuildingValueDiscovery.Start')
    try { $owned = $script:Mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $owned = $true }
    if (-not $owned) {
        $script:Mutex = $null
        Write-Info 'Another start is in progress; waiting for it...'
        for ($i = 0; $i -lt 600; $i++) {
            $running = Get-RunningServer
            if ($running) { Open-App "http://localhost:$($running.port)"; exit 0 }
            Start-Sleep -Seconds 1
        }
        Exit-WithError "Another copy of $AppName is starting but did not finish within 10 minutes."
    }

    $network = Test-NetworkHost $cfg['APP_HOST']
    $bindHost = if ($network) { $cfg['APP_HOST'] } else { '127.0.0.1' }
    if ($network -and -not $cfg['API_KEY']) {
        Exit-WithError "Network access is on but there is no API_KEY in $ConfigFile. Run Install.bat -AllowNetwork to create one."
    }
    if (-not $Port) { $Port = if ($cfg['APP_PORT']) { [int]$cfg['APP_PORT'] } else { $DefaultPort } }
    if (-not (Test-PortFree $Port)) {
        if ($network) {
            Exit-WithError ("Port $Port is used by another program. With network access the port stays fixed, because the " +
                "firewall rule and the other applications use it. Close that program and start again, or change APP_PORT in " +
                "$ConfigFile and run Install.bat -AllowNetwork.")
        }
        $taken = $Port
        $Port = Find-FreePort ($Port + 1)
        Write-Warn "Port $taken is used by another program; using port $Port."
    }
    $script:AppPort = $Port
    $script:AppUrl = "http://localhost:$Port"
    # the local origins follow the port; origins added for other applications are kept
    $env:CORS_ORIGINS = (@("http://localhost:$Port", "http://127.0.0.1:$Port") + (Split-List $cfg['CORS_ORIGINS']) |
        Select-Object -Unique) -join ','
    $env:TRUSTED_HOSTS = if ($cfg['TRUSTED_HOSTS']) { $cfg['TRUSTED_HOSTS'] } else { 'localhost,127.0.0.1,[::1]' }
    # rewritten on every start: the PC's network address can change
    $script:NetworkUrl = if ($network) { Write-ConnectionInfo $cfg $Port } else { $null }

    if ($UseTray) { $script:Tray = New-TrayIcon }

    Write-Step 'Checking the local AI'
    $aiReady = $false
    if ($cfg['AI_ENABLED'] -ne 'true') {
        Show-Status 'AI is turned off in the settings'
    } else {
        Show-Status 'Starting the local AI...'
        $ollama = Find-Ollama
        if (-not $ollama) {
            Show-Notice 'Ollama is not installed, so AI features are off. Run Install.bat to install it.' 'Warning'
        } elseif (-not (Start-OllamaServer $ollama)) {
            Show-Notice 'The Ollama server did not start, so AI features are off for now.' 'Warning'
        } else {
            Write-Ok "Ollama is running on $OllamaUrl"
            $models = @($cfg['OLLAMA_MODEL'], $cfg['OLLAMA_FALLBACK_MODEL'], $cfg['OLLAMA_EMBEDDING_MODEL']) | Where-Object { $_ } | Select-Object -Unique
            $installed = Get-OllamaModels
            $missing = @($models | Where-Object { -not (Test-ModelInstalled $_ $installed) })
            if ($missing) {
                Show-Status 'Downloading AI models...'
                Show-Notice "Downloading AI model $($missing -join ', '). The application opens when it is done." 'Info'
            }
            $failed = Install-OllamaModels $ollama $models
            if ($failed) { Show-Notice "AI model not available: $($failed -join ', '). The application says which AI features are off." 'Warning' }
            $aiReady = $failed -notcontains $cfg['OLLAMA_MODEL']
        }
    }

    # Alembic only applies missing schema changes — it does not wipe buildings or reports.
    Write-Step 'Checking the database'
    Show-Status 'Checking the database (your reports stay saved)...'
    try { Invoke-Migrations } catch { Exit-WithError $_.Exception.Message }

    Write-Step "Starting $AppName"
    Show-Status 'Starting the server...'
    foreach ($log in @($ServerLog, $ServerOutLog)) {
        if (Test-Path $log) { Move-Item $log "$log.previous" -Force -ErrorAction SilentlyContinue }
    }
    $serverArgs = @('-m', 'uvicorn', 'app.main:app', '--host', $bindHost, '--port', "$Port")
    if ($UseTray) {
        $script:Server = Start-Process -FilePath $VenvPython -ArgumentList $serverArgs -WorkingDirectory $Backend -PassThru `
            -WindowStyle Hidden -RedirectStandardError $ServerLog -RedirectStandardOutput $ServerOutLog
    } else {
        $script:Server = Start-Process -FilePath $VenvPython -ArgumentList $serverArgs -WorkingDirectory $Backend -PassThru -NoNewWindow
    }
    @{ pid = $script:Server.Id; launcher = $PID; port = $Port; started = (Get-Date).ToString('s') } |
        ConvertTo-Json | Set-Content $ServerFile -Encoding ASCII

    $ready = $false
    $deadline = (Get-Date).AddMinutes(3)
    while ((Get-Date) -lt $deadline -and -not $script:Server.HasExited) {
        if (Test-AppReady $Port) { $ready = $true; break }
        for ($i = 0; $i -lt 10; $i++) {
            Start-Sleep -Milliseconds 100
            if ($script:Tray) { [System.Windows.Forms.Application]::DoEvents() }
        }
    }
    if (-not $ready) {
        $why = if ($script:Server.HasExited) { "The server stopped while starting (exit code $($script:Server.ExitCode))." }
               else { 'The server did not become ready within 3 minutes.' }
        Exit-WithError "$why`n`n$(Get-LogTail $ServerLog)"
    }

    if ($aiReady) { Start-ModelWarmup $cfg['OLLAMA_MODEL'] }
    Write-Host ''
    Write-Host "$AppName is running at $AppUrl" -ForegroundColor Green
    if ($script:NetworkUrl) { Write-Host "Other computers: $script:NetworkUrl (API key and details in $ConnectionFile)" -ForegroundColor Green }
    Open-App $AppUrl

    if ($UseTray) {
        $where = if ($script:NetworkUrl) { "on the network at $script:NetworkUrl" } else { 'on this computer' }
        Show-Notice "Running $where. Close its window to quit, or right-click this icon to open or stop it." 'Info'
        Wait-TrayLoop
    } else {
        Write-Host 'Keep this window open while you use it. Close it (or press Ctrl+C) to stop the application.'
        $script:Server.WaitForExit()
    }
} finally {
    if ($script:Server -and -not $script:Server.HasExited) { Stop-ProcessTree $script:Server.Id }
    if ($script:Server) { Remove-Item $ServerFile -Force -ErrorAction SilentlyContinue }
    if ($script:Tray) { $script:Tray.Visible = $false; $script:Tray.Dispose() }
    if ($script:Mutex) { $script:Mutex.ReleaseMutex(); $script:Mutex.Dispose() }
    if ($transcript) { Stop-Transcript | Out-Null }
}
