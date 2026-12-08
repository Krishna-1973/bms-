<#
.SYNOPSIS
    Installs Building Value Discovery on this Windows machine, with its local AI, and starts it.

.DESCRIPTION
    Every step checks first and only installs what is missing, so it is safe to run again (to repair or update):
      1. Checks Windows, disk space and the internet connection
      2. Python 3.12 (winget, else the python.org installer; per-user, no admin rights needed)
      3. Ollama (winget, else OllamaSetup.exe from ollama.com), then starts the Ollama server
      4. The AI models: a chat model chosen from the GPU memory, plus the bge-m3 embedding model; then tests them
      5. The application's Python environment (runtime\venv) and packages
      6. Tesseract OCR for scanned PDFs (optional; asks for admin rights)
      7. Chromium for PDF reports (Playwright's own copy, about 150 MB)
      8. The configuration (runtime\bvd.env, your earlier settings are kept) and the database (data\bvd.db)
      9. Network access: only this PC (default), or other computers with an API key (-AllowNetwork)
     10. A test start of the application: database, storage, Ollama and its models, OCR and PDF reports
     11. Desktop and Start menu shortcuts, then starts the application in its own desktop window

.PARAMETER Model
    Chat model to use. Default: the model chosen on the previous install (an older default such as qwen3:4b is moved
    to the current one), else qwen3.5:27b with 20 GB or more of GPU memory and qwen3.5:4b otherwise (3.3 GB, runs on
    a small GPU or on the CPU).

.PARAMETER AllowNetwork
    Let other computers (another BMS application, browsers on other PCs) connect: the server listens on the network,
    Windows Firewall is opened for its port (asks for administrator rights), an API key is created, and the
    connection details for the other application are written to runtime\connection.txt. Kept on later runs until
    -LocalOnly.

.PARAMETER AllowFrom
    With -AllowNetwork: who the firewall lets in, as IP addresses or ranges (192.168.1.0/24,10.0.0.5).
    Default: LocalSubnet (computers on the same network).

.PARAMETER AllowedOrigins
    Web addresses of other applications' pages that call this API from the browser (CORS), for example
    https://bms.example.com. Added to the ones already allowed.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File installer\install.ps1
    powershell -ExecutionPolicy Bypass -File installer\install.ps1 -Model qwen3.5:9b -SkipOcr
    powershell -ExecutionPolicy Bypass -File installer\install.ps1 -AllowNetwork -AllowFrom 192.168.1.0/24
#>
[CmdletBinding()]
param(
    [string]$Model,
    [string]$EmbeddingModel = 'bge-m3',
    [switch]$SkipModels,
    [switch]$SkipAiTest,
    [switch]$SkipOcr,
    [switch]$SkipPdf,
    [switch]$SkipCheck,
    [switch]$EnableDemo,
    [switch]$NoShortcut,
    [switch]$NoLaunch,
    [switch]$AllowNetwork,
    [switch]$LocalOnly,
    [string[]]$AllowFrom,
    [string[]]$AllowedOrigins,
    [switch]$NewApiKey
)

. (Join-Path $PSScriptRoot 'common.ps1')

$LargeModel = 'qwen3.5:27b'
$SmallModel = 'qwen3.5:4b'
$LargeModelMinVramGB = 20
# defaults of earlier installers: an install that still uses one of them is moved to the current model
$SupersededModels = @('qwen3:4b', 'qwen2.5:7b')
$EmbeddingDimension = 1024
# approximate download sizes, for the disk space check only
$ModelSizeGB = @{ 'qwen3.5:27b' = 17; 'qwen3.5:9b' = 7; 'qwen3.5:4b' = 3.4; 'qwen3:4b' = 2.5; 'bge-m3' = 1.2 }
$AppDiskGB = 2
$PythonInstallerUrl = 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe'
$OllamaInstallerUrl = 'https://ollama.com/download/OllamaSetup.exe'
# no double quotes: Windows PowerShell 5.1 strips them from native command arguments
$PyVersionCode = "import sys; print('%d.%d' % sys.version_info[:2])"
$PackagesCode = 'import fastapi, uvicorn, alembic, sqlalchemy, httpx, fitz, pdfplumber, docx, openpyxl, pytesseract, playwright'
# same test as app/reports/pdf_chromium.py
$ChromiumCode = 'from pathlib import Path; from playwright.sync_api import sync_playwright; p = sync_playwright().start(); ' +
                'ok = Path(p.chromium.executable_path).exists(); p.stop(); print(ok)'

# ---------------------------------------------------------------- checks

function Test-Prerequisites {
    Write-Step 'Checking this computer'
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'A 64-bit version of Windows is required.' }
    $os = [Environment]::OSVersion.Version
    if ($os.Major -lt 10) { throw "Windows 10 or 11 is required (this is Windows $($os.Major).$($os.Minor))." }
    Write-Ok "Windows $($os.Major) build $($os.Build), 64-bit"

    $drive = (Split-Path -Qualifier $Root).TrimEnd(':')
    $freeGB = [math]::Round((Get-PSDrive $drive).Free / 1GB, 1)
    if ($freeGB -lt $AppDiskGB) { throw "The application needs about $AppDiskGB GB on ${drive}: and only $freeGB GB is free." }
    Write-Ok "$freeGB GB free on ${drive}:"

    if (Test-Internet) { Write-Ok 'Internet connection works' }
    else { Write-Warn 'No internet connection: anything that is not installed yet cannot be downloaded.' }
}

# ---------------------------------------------------------------- Python

function Find-Python312 {
    $candidates = @()
    $fromLauncher = Get-NativeOutput 'py' @('-3.12', '-c', 'import sys; print(sys.executable)')
    if ($fromLauncher) { $candidates += $fromLauncher }
    $candidates += "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe", "$env:ProgramFiles\Python312\python.exe"
    $onPath = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($onPath) { $candidates += $onPath.Source }
    foreach ($c in $candidates) {
        if ($c -and (Test-Path $c)) {
            $v = Get-NativeOutput $c @('-c', $PyVersionCode)
            if ($v -eq '3.12') { return $c }
        }
    }
    return $null
}

function Install-Python {
    Write-Step 'Checking Python 3.12'
    $py = Find-Python312
    if ($py) { Write-Ok "Found $py"; return $py }

    Write-Info 'Python 3.12 is not installed. Installing it...'
    if (-not (Install-WithWinget 'Python.Python.3.12' @('--scope', 'user')) -or -not (Find-Python312)) {
        $setup = Join-Path $env:TEMP 'python-3.12-setup.exe'
        Invoke-Download $PythonInstallerUrl $setup
        $p = Start-Process -FilePath $setup -ArgumentList '/quiet', 'InstallAllUsers=0', 'PrependPath=1', 'Include_launcher=1', 'Include_test=0' -Wait -PassThru
        if ($p.ExitCode -ne 0) { throw "The Python installer failed (exit code $($p.ExitCode))." }
        Update-SessionPath
    }
    $py = Find-Python312
    if (-not $py) { throw 'Python 3.12 was installed but cannot be found. Open a new window and run the installer again.' }
    Write-Ok "Installed $py"
    return $py
}

# ---------------------------------------------------------------- Ollama and models

function Install-Ollama {
    Write-Step 'Checking Ollama (local AI)'
    $exe = Find-Ollama
    if ($exe) {
        Write-Ok "Found $exe"
    } else {
        Write-Info 'Ollama is not installed. Installing it...'
        if (-not (Install-WithWinget 'Ollama.Ollama') -or -not (Find-Ollama)) {
            $setup = Join-Path $env:TEMP 'OllamaSetup.exe'
            Invoke-Download $OllamaInstallerUrl $setup
            $p = Start-Process -FilePath $setup -ArgumentList '/VERYSILENT', '/NORESTART', '/SUPPRESSMSGBOXES' -Wait -PassThru
            if ($p.ExitCode -ne 0) { throw "The Ollama installer failed (exit code $($p.ExitCode))." }
            Update-SessionPath
        }
        $exe = Find-Ollama
        if (-not $exe) { throw 'Ollama was installed but ollama.exe cannot be found.' }
        Write-Ok "Installed $exe"
    }
    if (-not (Start-OllamaServer $exe)) { throw "The Ollama server did not start on $OllamaUrl." }
    $version = (Invoke-RestMethod "$OllamaUrl/api/version" -TimeoutSec 5).version
    Write-Ok "Ollama $version is running on $OllamaUrl"
    return $exe
}

function Get-GpuInfo {
    $smi = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
    $smiPath = if ($smi) { $smi.Source } else { "$env:ProgramFiles\NVIDIA Corporation\NVSMI\nvidia-smi.exe" }
    if (Test-Path $smiPath) {
        $out = Get-NativeOutput $smiPath @('--query-gpu=name,memory.total', '--format=csv,noheader,nounits')
        if ($out) {
            $best = $out -split "`r?`n" | ForEach-Object {
                $parts = $_ -split ','
                [pscustomobject]@{ Name = $parts[0].Trim(); MemoryGB = [math]::Round([double]$parts[-1].Trim() / 1024, 1) }
            } | Sort-Object MemoryGB -Descending | Select-Object -First 1
            if ($best) { return $best }
        }
    }
    # Other GPUs: the display driver's 64-bit memory size (Win32_VideoController.AdapterRAM stops at 4 GB)
    $best = [pscustomobject]@{ Name = 'none detected'; MemoryGB = 0 }
    $key = 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0*'
    foreach ($item in (Get-ItemProperty $key -ErrorAction SilentlyContinue)) {
        $v = $item.'HardwareInformation.qwMemorySize'
        if ($v -is [byte[]]) { $v = [BitConverter]::ToUInt64($v, 0) }
        if ($v -and ([double]$v / 1GB) -gt $best.MemoryGB) {
            $best = [pscustomobject]@{ Name = [string]$item.DriverDesc; MemoryGB = [math]::Round([double]$v / 1GB, 1) }
        }
    }
    return $best
}

function Select-ChatModel([string]$Previous) {
    $gpu = Get-GpuInfo
    $ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)
    Write-Info "GPU: $($gpu.Name), $($gpu.MemoryGB) GB; system memory: $ram GB"
    if ($ram -lt 12) { Write-Warn "$ram GB of memory is low for a local AI model; AI answers will be slow." }
    if ($Model) { Write-Info "Chat model: $Model (requested)"; return $Model }
    if ($Previous -and $SupersededModels -contains $Previous) {
        Write-Info "Chat model: $Previous was the default of an earlier version; moving to the current default."
        $Previous = $null
    }
    if ($Previous) { Write-Info "Chat model: $Previous (chosen on the previous install; use -Model to change it)"; return $Previous }
    if ($gpu.MemoryGB -ge $LargeModelMinVramGB) {
        Write-Info "Chat model: $LargeModel (the GPU has $LargeModelMinVramGB GB or more)"
        return $LargeModel
    }
    Write-Info "Chat model: $SmallModel ($LargeModel needs $LargeModelMinVramGB GB of GPU memory)"
    return $SmallModel
}

function Test-ModelDiskSpace([string[]]$Models) {
    $dir = if ($env:OLLAMA_MODELS) { $env:OLLAMA_MODELS } else { Join-Path $env:USERPROFILE '.ollama\models' }
    $drive = (Split-Path -Qualifier $dir).TrimEnd(':')
    $freeGB = [math]::Round((Get-PSDrive $drive).Free / 1GB, 1)
    $installed = Get-OllamaModels
    $needGB = 0
    foreach ($m in $Models) {
        if (-not (Test-ModelInstalled $m $installed)) {
            $size = $ModelSizeGB[$m]
            if (-not $size) { $size = 10 }
            $needGB += $size
        }
    }
    if ($needGB -gt 0) { Write-Info "About $needGB GB to download; $freeGB GB free on ${drive}:" }
    if ($needGB -gt 0 -and $freeGB -lt $needGB + 2) {
        Write-Warn "There may not be enough disk space on ${drive}: for the models."
    }
}

# One short chat call and one embedding, so a model that is installed but cannot run (memory, drivers) shows up now.
function Test-AiModels([string]$Chat, [string]$Embedding) {
    Write-Info "Testing $Chat (the first load can take a minute)..."
    try {
        $body = @{ model = $Chat; prompt = 'Reply with the word OK.'; stream = $false; options = @{ num_predict = 16 } } | ConvertTo-Json
        $sw = [Diagnostics.Stopwatch]::StartNew()
        Invoke-RestMethod "$OllamaUrl/api/generate" -Method Post -Body $body -ContentType 'application/json' -TimeoutSec 900 | Out-Null
        Write-Ok "$Chat answered in $([math]::Round($sw.Elapsed.TotalSeconds, 1)) s"
    } catch {
        Write-Warn "$Chat is installed but did not answer: $($_.Exception.Message)"
    }
    try {
        $body = @{ model = $Embedding; input = 'air handling unit supply air temperature' } | ConvertTo-Json
        $r = Invoke-RestMethod "$OllamaUrl/api/embed" -Method Post -Body $body -ContentType 'application/json' -TimeoutSec 300
        # Use .Length on the vector itself — @($nestedArray).Count is 1 on Windows PowerShell 5.1.
        $row = $r.embeddings[0]
        $dim = if ($null -eq $row) { 0 } elseif ($row -is [System.Array]) { $row.Length } else { 1 }
        if ($dim -eq $EmbeddingDimension) { Write-Ok "$Embedding returns $dim-dimension embeddings" }
        else { Write-Warn "$Embedding returns $dim dimensions; the application needs $EmbeddingDimension." }
    } catch {
        Write-Warn "$Embedding is installed but did not answer: $($_.Exception.Message)"
    }
}

function Install-Models([string]$OllamaExe, [string]$Previous) {
    Write-Step 'Checking the AI models'
    $chat = Select-ChatModel $Previous
    $fallback = $SmallModel
    $wanted = @($chat, $fallback, $EmbeddingModel) | Select-Object -Unique
    Test-ModelDiskSpace $wanted
    $failed = Install-OllamaModels $OllamaExe $wanted

    if ($failed -contains $chat -and $chat -ne $fallback -and $failed -notcontains $fallback) {
        Write-Warn "Could not download $chat; the application will use $fallback."
        $chat = $fallback
    }
    if ($failed -contains $chat) { Write-Warn 'No chat model is available: AI findings and the assistant stay off until one is installed.' }
    if ($failed -contains $EmbeddingModel) { Write-Warn "No embedding model: document search uses keywords only until $EmbeddingModel is installed." }
    if (-not $SkipAiTest -and $failed -notcontains $chat -and $failed -notcontains $EmbeddingModel) { Test-AiModels $chat $EmbeddingModel }
    return @{ Chat = $chat; Fallback = $fallback }
}

# ---------------------------------------------------------------- application

function Install-AppEnvironment([string]$Python) {
    Write-Step 'Setting up the application'
    New-Item -ItemType Directory -Force -Path $Runtime, $LogDir, $DataDir, (Join-Path $DataDir 'storage') | Out-Null
    if (Stop-AppServer) { Write-Info 'Stopped the running application so it can be updated.' }

    if (Test-Path $VenvPython) {
        $v = Get-NativeOutput $VenvPython @('-c', $PyVersionCode)
        if ($v -ne '3.12') { Write-Info 'Rebuilding the Python environment...'; Remove-Item -Recurse -Force $Venv }
    }
    if (-not (Test-Path $VenvPython)) {
        Write-Info "Creating the Python environment in $Venv"
        Invoke-Native $Python @('-m', 'venv', $Venv) 'Creating the Python environment'
    }

    $requirements = Join-Path $Backend 'requirements.txt'
    $stamp = Join-Path $Runtime 'requirements.sha256'
    $hash = (Get-FileHash $requirements -Algorithm SHA256).Hash
    $current = (Test-Path $stamp) -and ((Get-Content $stamp -Raw).Trim() -eq $hash)
    if ($current -and $null -ne (Get-NativeOutput $VenvPython @('-c', $PackagesCode))) {
        Write-Ok 'Python packages are up to date'
        return
    }
    Write-Info 'Installing the Python packages (a few minutes the first time)...'
    $pipArgs = @('-m', 'pip', 'install', '--disable-pip-version-check', '--no-input', '--quiet')
    Invoke-WithRetry { Invoke-Native $VenvPython ($pipArgs + @('--upgrade', 'pip')) 'Upgrading pip' } 'Upgrading pip'
    Invoke-WithRetry { Invoke-Native $VenvPython ($pipArgs + @('-r', $requirements)) 'Installing the Python packages' } 'Installing the Python packages'
    if ($null -eq (Get-NativeOutput $VenvPython @('-c', $PackagesCode))) {
        throw 'The Python packages were installed but some cannot be loaded. See the log above, then run the installer again.'
    }
    Set-Content -Path $stamp -Value $hash -Encoding ASCII
    Write-Ok 'Python packages installed'
}

function Test-Chromium { return (Get-NativeOutput $VenvPython @('-c', $ChromiumCode)) -eq 'True' }

function Install-PdfEngine {
    Write-Step 'Checking the PDF report engine (Chromium)'
    if ($SkipPdf) { Write-Info 'Skipped (-SkipPdf). Reports can still be downloaded as HTML.'; return }
    if (Test-Chromium) { Write-Ok 'Chromium for PDF reports is installed'; return }
    Write-Info 'Downloading Chromium for PDF reports (about 150 MB)...'
    try {
        Invoke-WithRetry { Invoke-Native $VenvPython @('-m', 'playwright', 'install', 'chromium') 'Installing Chromium' } 'Installing Chromium'
    } catch {
        Write-Warn "$($_.Exception.Message)"
    }
    if (Test-Chromium) { Write-Ok 'Chromium for PDF reports installed' }
    else { Write-Warn 'Chromium could not be installed: reports download as HTML (PDF only if WeasyPrint works). Run the installer again to retry.' }
}

function Assert-FilledDefaultMatrix {
    # Other PCs fail with overall ~25 when an empty AIRAH "specs" file is used as the default.
    $candidates = @(
        (Join-Path $Root 'samples\defaults\AIRAH_Site_Points_Matrix.xlsx'),
        (Join-Path $Root 'samples\BMS_Points.xlsx'),
        (Join-Path $Root 'backend\app\data\defaults\AIRAH_Site_Points_Matrix.xlsx')
    )
    $matrix = $null
    foreach ($c in $candidates) { if (Test-Path $c) { $matrix = $c; break } }
    if (-not $matrix) { throw 'Filled default AIRAH matrix missing from this install. Use Setup 1.8.5 or later.' }

    $script = Join-Path $PSScriptRoot 'verify_default_matrix.py'
    if (-not (Test-Path $script)) { throw "verify_default_matrix.py missing next to install.ps1" }
    $backend = Join-Path $Root 'backend'
    $output = & $VenvPython @($script, $backend, $matrix) 2>&1
    foreach ($line in @($output)) {
        $text = [string]$line
        if ($text.Trim()) { Write-Info $text }
    }
    if ($LASTEXITCODE -ne 0) { throw "Default AIRAH matrix is empty or unreadable ($matrix)." }
    Write-Ok 'Default AIRAH matrix is filled (site object references present)'
    return $matrix
}

function Repair-LegacyPiccadillyReports([string]$Base, [hashtable]$Headers) {
    # Fresh installs have an empty DB — Setup.exe does not contain report numbers.
    # Seed / repair Piccadilly from samples/ so every laptop opens known-good reports.
    # Windows PowerShell 5.1 cannot multipart-upload (-Form missing); Python/httpx does it.
    $samples = Join-Path $Root 'samples'
    try { $matrix = Assert-FilledDefaultMatrix } catch {
        Write-Warn "$($_.Exception.Message); skipping sample report seed."
        return
    }
    if (-not (Test-Path $matrix)) {
        Write-Warn "Sample matrix not found ($matrix); skipping sample report seed."
        return
    }
    $script = Join-Path $PSScriptRoot 'repair_legacy_reports.py'
    if (-not (Test-Path $script)) {
        Write-Warn "Sample seed script not found ($script); skipping sample report seed."
        return
    }
    $apiKey = ''
    if ($Headers -and $Headers.ContainsKey('X-API-Key')) { $apiKey = [string]$Headers['X-API-Key'] }
    Write-Info 'Seeding / repairing Piccadilly Tower sample reports (so other PCs get correct scores)...'
    $pyArgs = @($script, $Base, $matrix, $apiKey, $samples)
    try {
        $output = & $VenvPython @pyArgs 2>&1
        foreach ($line in @($output)) {
            $text = [string]$line
            if ($text -match '^\s*WARN:') { Write-Warn ($text -replace '^\s*WARN:\s*', '') }
            elseif ($text -match '^\s*OK:') { Write-Ok ($text -replace '^\s*OK:\s*', '') }
            elseif ($text -match '^\s*INFO:') { Write-Info ($text -replace '^\s*INFO:\s*', '') }
            elseif ($text.Trim()) { Write-Info $text }
        }
        if ($LASTEXITCODE -ne 0) {
            Write-Warn "Sample report seed exited with code $LASTEXITCODE"
        }
    } catch {
        Write-Warn "Sample report seed failed: $($_.Exception.Message)"
    }
}

# Starts the installed application on a spare port, checks it as a user would, and stops it again.
function Test-Installation($Cfg) {
    Write-Step 'Testing the installed application'
    if ($SkipCheck) { Write-Info 'Skipped (-SkipCheck).'; return }
    $port = Find-FreePort 8790
    $headers = @{}
    if ($Cfg['API_KEY']) { $headers['X-API-Key'] = $Cfg['API_KEY'] }
    $errLog = Join-Path $LogDir 'install-check.log'
    $server = Start-Process -FilePath $VenvPython -WorkingDirectory $Backend -PassThru -WindowStyle Hidden `
        -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$port") `
        -RedirectStandardError $errLog -RedirectStandardOutput "$errLog.out"
    try {
        $ready = $false
        for ($i = 0; $i -lt 120 -and -not $server.HasExited; $i++) {
            if (Test-AppReady $port) { $ready = $true; break }
            Start-Sleep -Seconds 1
        }
        if (-not $ready) {
            $tail = (Get-Content $errLog -Tail 6 -ErrorAction SilentlyContinue) -join "`n"
            throw "The application did not start. Last lines of $errLog`:`n$tail"
        }
        Write-Ok 'The application starts; the database and document storage are ready'

        $base = "http://127.0.0.1:$port/api/v1"
        try { $ai = Invoke-RestMethod "$base/ai/status" -Headers $headers -TimeoutSec 60 }
        catch { Write-Warn "Could not read the AI status: $($_.Exception.Message)"; $ai = $null }
        if ($ai -and -not $ai.enabled) {
            Write-Info 'AI is turned off in the settings (AI_ENABLED=false)'
        } elseif ($ai -and $ai.reachable -and $ai.chat_available) {
            $fb = if ($ai.using_fallback) { ' (fallback model)' } else { '' }
            Write-Ok "Ollama is connected: chat model $($ai.chat_model)$fb"
            if ($ai.embedding_available) { Write-Ok "Document search model $($ai.embedding_model) is available" }
            else { Write-Warn "Embedding model $($ai.embedding_model) is not available: document search uses keywords only." }
        } elseif ($ai) {
            Write-Warn "Ollama is not connected: $($ai.reason) The application works; AI features stay off until it is."
        }
        if ($ai -and $ai.ocr_available) { Write-Ok 'OCR for scanned PDFs works' }
        elseif ($ai) { Write-Warn 'OCR is not available: scanned PDF pages are not read.' }

        try {
            $ref = Invoke-RestMethod "$base/reference" -Headers $headers -TimeoutSec 90
            if ($ref.pdf_engine) { Write-Ok "PDF reports work ($($ref.pdf_engine))" }
            else { Write-Warn 'No PDF engine: reports download as HTML.' }
        } catch { Write-Warn "Could not check the PDF engine: $($_.Exception.Message)" }

        # Only seed the labelled demonstration / sample reports when explicitly requested.
        # Never put real client buildings into a fresh customer DB by default.
        if ($EnableDemo) {
            Repair-LegacyPiccadillyReports $base $headers
        } else {
            Write-Info 'Sample report seed skipped (pass -EnableDemo to load demonstration reports).'
        }
    } finally {
        Stop-ProcessTree $server.Id
    }
}

function Find-Tesseract {
    $cmd = Get-Command tesseract.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($p in @("$env:ProgramFiles\Tesseract-OCR\tesseract.exe", "$env:LOCALAPPDATA\Programs\Tesseract-OCR\tesseract.exe")) {
        if (Test-Path $p) { return $p }
    }
    return $null
}

function Install-Ocr {
    Write-Step 'Checking Tesseract OCR (for scanned PDFs)'
    $t = Find-Tesseract
    if (-not $t -and -not $SkipOcr) {
        Write-Info 'Tesseract is not installed. Installing it (Windows may ask for permission)...'
        if (Install-WithWinget 'UB-Mannheim.TesseractOCR') { $t = Find-Tesseract }
    }
    if ($t) { Write-Ok "Found $t" } else { Write-Warn 'Tesseract is not installed: scanned PDF pages will not be read (everything else works).' }
    return $t
}

# Origins other applications were allowed before, plus -AllowedOrigins; the local ones always follow the port.
function Get-CorsOrigins([string]$Existing, [string]$Port) {
    $local = @("http://localhost:$Port", "http://127.0.0.1:$Port")
    $extra = @()
    foreach ($o in (Split-List (@($Existing) + $AllowedOrigins))) {
        $o = $o.TrimEnd('/')
        if ($o -notmatch '^https?://[^/\s*]+$') { throw "CORS origin '$o' must look like https://host or http://host:port (no path, no *)." }
        if ($local -notcontains $o -and $extra -notcontains $o) { $extra += $o }
    }
    return (($local + $extra) -join ',')
}

# APP_HOST, API_KEY and the firewall scope for -AllowNetwork / -LocalOnly; without either, the previous mode is kept.
function Set-NetworkConfig($Cfg) {
    if (-not $script:Network) { $Cfg['APP_HOST'] = '127.0.0.1'; return }
    $Cfg['APP_HOST'] = '0.0.0.0'
    if ($NewApiKey -or -not $Cfg['API_KEY']) { $Cfg['API_KEY'] = New-ApiKey; $script:KeyCreated = $true }
    if (-not $Cfg.Contains('API_KEY_LOCAL_EXEMPT')) { $Cfg['API_KEY_LOCAL_EXEMPT'] = 'true' }
    if ($AllowFrom) { $Cfg['FIREWALL_ALLOW_FROM'] = (Split-List $AllowFrom) -join ',' }
    elseif (-not $Cfg['FIREWALL_ALLOW_FROM']) { $Cfg['FIREWALL_ALLOW_FROM'] = 'LocalSubnet' }
}

# Paths and the AI connection are always rewritten; settings you changed (port, demo, log level, ...) are kept.
function Write-AppConfig($Existing, [hashtable]$Models, [string]$Tesseract) {
    $cfg = [ordered]@{}
    foreach ($k in $Existing.Keys) { $cfg[$k] = $Existing[$k] }
    $defaults = [ordered]@{
        APP_ENV = 'production'; LOG_LEVEL = 'INFO'; LOG_JSON = 'false'; APP_PORT = "$DefaultPort"
        ENABLE_DEMO = 'false'; AI_ENABLED = 'true'; OCR_ENABLED = 'true'
    }
    foreach ($k in $defaults.Keys) { if (-not $cfg.Contains($k)) { $cfg[$k] = $defaults[$k] } }
    $port = $cfg['APP_PORT']
    Set-NetworkConfig $cfg
    $managed = [ordered]@{
        DATABASE_URL = "sqlite:///$($DataDir -replace '\\', '/')/bvd.db"
        STORAGE_BACKEND = 'local'
        STORAGE_DIR = Join-Path $DataDir 'storage'
        CELERY_EAGER = 'true'
        FRONTEND_DIR = $Frontend
        CORS_ORIGINS = Get-CorsOrigins $cfg['CORS_ORIGINS'] $port
        TRUSTED_HOSTS = 'localhost,127.0.0.1,[::1]'
        OLLAMA_BASE_URL = $OllamaUrl
        OLLAMA_MODEL = $Models.Chat
        OLLAMA_FALLBACK_MODEL = $Models.Fallback
        OLLAMA_EMBEDDING_MODEL = $EmbeddingModel
    }
    foreach ($k in $managed.Keys) { $cfg[$k] = $managed[$k] }
    if ($EnableDemo) { $cfg['ENABLE_DEMO'] = 'true' }
    if ($Tesseract) { $cfg['TESSERACT_CMD'] = $Tesseract }

    $lines = @(
        "# $AppName settings, loaded by installer\start.ps1. Edit and restart to change them.",
        '# Re-running the installer keeps your values but rewrites the paths and the Ollama connection.'
    )
    foreach ($k in $cfg.Keys) { $lines += "$k=$($cfg[$k])" }
    Set-Content -Path $ConfigFile -Value $lines -Encoding UTF8
    Write-Ok "Settings saved in $ConfigFile"
    return $cfg
}

function Set-NetworkAccess($Cfg) {
    Write-Step 'Network access'
    $port = [int]$Cfg['APP_PORT']
    if (-not (Test-NetworkHost $Cfg['APP_HOST'])) {
        if (-not (Invoke-Firewall @('-Remove'))) { Write-Warn 'The firewall rule from network mode could not be removed (permission declined?).' }
        Remove-Item $ConnectionFile -Force -ErrorAction SilentlyContinue
        Write-Ok 'Only this PC can open the application (run with -AllowNetwork to let other computers connect)'
        return
    }
    $scope = $Cfg['FIREWALL_ALLOW_FROM']
    Write-Info "Opening Windows Firewall for TCP port $port to $scope (Windows asks for permission)..."
    if (Invoke-Firewall @('-Port', "$port", '-RemoteAddress', $scope)) {
        Write-Ok "Firewall: TCP $port is open to $scope on Private and Domain networks"
    } else {
        Write-Warn "Windows Firewall was not changed, so other computers cannot connect yet. Run Install.bat -AllowNetwork again and allow it."
    }
    foreach ($n in Get-PublicNetworks) {
        Write-Warn "The network $n is set to Public, where the port stays closed. Set it to Private in Windows Settings > Network & internet."
    }
    $base = Write-ConnectionInfo $Cfg $port
    if ($script:KeyCreated) { Write-Ok 'Created a new API key' }
    Write-Ok "Other computers connect to $base (API: $base/api/v1, header X-API-Key)"
    Write-Ok "Connection details with the key, for the other application: $ConnectionFile"
}

function New-Shortcut([string]$Path, [string]$Script, [string]$Description) {
    $shell = New-Object -ComObject WScript.Shell
    $lnk = $shell.CreateShortcut($Path)
    $lnk.TargetPath = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $lnk.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$(Join-Path $PSScriptRoot $Script)`""
    $lnk.WorkingDirectory = $Root
    $lnk.Description = $Description
    if (Test-Path $IconFile) { $lnk.IconLocation = $IconFile }
    $lnk.Save()
    Write-Ok $Path
}

function New-Shortcuts {
    $desktop = [Environment]::GetFolderPath('Desktop')
    $programs = [Environment]::GetFolderPath('Programs')
    New-Shortcut (Join-Path $desktop "$AppName.lnk") 'start.ps1' "Start $AppName"
    New-Shortcut (Join-Path $programs "$AppName.lnk") 'start.ps1' "Start $AppName"
    New-Shortcut (Join-Path $programs "Stop $AppName.lnk") 'stop.ps1' "Stop $AppName"
}

# ---------------------------------------------------------------- main

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$transcript = $true
try { Start-Transcript -Path (Join-Path $LogDir 'install.log') -Append | Out-Null } catch { $transcript = $false }
$clock = [Diagnostics.Stopwatch]::StartNew()
$script:TotalSteps = if ($NoShortcut) { 10 } else { 11 }
$script:KeyCreated = $false
try {
    Write-Host "$AppName installer" -ForegroundColor White
    Write-Host "Installing into $Root"
    Update-SessionPath
    Reset-PlaywrightBrowsersPath
    $existing = Read-Config
    if ($LocalOnly -and ($AllowNetwork -or $AllowFrom -or $NewApiKey)) { throw '-LocalOnly cannot be combined with -AllowNetwork, -AllowFrom or -NewApiKey.' }
    $script:Network = if ($LocalOnly) { $false }
                      elseif ($AllowNetwork -or $AllowFrom -or $NewApiKey) { $true }
                      else { Test-NetworkHost $existing['APP_HOST'] }

    Test-Prerequisites
    $python = Install-Python
    $models = @{ Chat = $SmallModel; Fallback = $SmallModel }
    if ($existing['OLLAMA_MODEL']) { $models.Chat = $existing['OLLAMA_MODEL'] }
    if ($Model) { $models.Chat = $Model }
    $ollamaOk = $false
    try {
        $ollama = Install-Ollama
        $ollamaOk = $true
    } catch {
        Write-Warn "$($_.Exception.Message) The application will run without AI until Ollama works; run this installer again to retry."
    }
    if (-not $ollamaOk) { Write-Step 'Checking the AI models'; Write-Warn 'Skipped: Ollama is not available.' }
    elseif ($SkipModels) { Write-Step 'Checking the AI models'; Write-Info 'Skipped (-SkipModels).' }
    else { $models = Install-Models $ollama $existing['OLLAMA_MODEL'] }

    Install-AppEnvironment $python
    $tesseract = Install-Ocr
    Install-PdfEngine

    Write-Step 'Saving the settings and preparing the database'
    $cfg = Write-AppConfig $existing $models $tesseract
    Import-Config | Out-Null
    Invoke-Migrations
    Write-Ok "Database ready in $DataDir"

    Set-NetworkAccess $cfg
    Test-Installation $cfg

    if (-not $NoShortcut) { Write-Step 'Creating shortcuts'; New-Shortcuts }

    Write-Host ''
    Write-Host "$AppName is installed ($([math]::Round($clock.Elapsed.TotalMinutes, 1)) min)." -ForegroundColor Green
    Write-Host 'Start it from the desktop shortcut or Start.bat. It opens in its own window; closing the window closes the'
    Write-Host 'application. While it runs there is an icon in the taskbar notification area (right-click it to open or stop).'
    if ($script:Network) { Write-Host "Other applications: give them $ConnectionFile (also in the tray menu: Connection details)." }
} catch {
    Write-Host ''
    Write-Host "Installation failed: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "The full log is in $(Join-Path $LogDir 'install.log'). Fix the problem above, then run the installer again."
    if ($transcript) { Stop-Transcript | Out-Null }
    exit 1
}
if ($transcript) { Stop-Transcript | Out-Null }

if (-not $NoLaunch) {
    Write-Host 'Starting the application...'
    Start-Process -FilePath (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe') -WindowStyle Hidden `
        -ArgumentList '-NoProfile', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass', '-File', "`"$(Join-Path $PSScriptRoot 'start.ps1')`""
}

