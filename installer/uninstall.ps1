<#
.SYNOPSIS
    Removes what install.ps1 set up in this folder: the shortcuts, the Python environment, settings and logs.
    Asks before deleting your buildings and documents (data\) and the AI models. Python, Ollama and Tesseract stay
    installed because other programs may use them (remove them in Windows Settings > Apps if you want).
    Setup.exe installs have their own uninstaller in Windows Settings > Apps instead.
#>
[CmdletBinding()]
param(
    [switch]$RemoveData,
    [switch]$RemoveModels,
    [switch]$Yes
)

. (Join-Path $PSScriptRoot 'common.ps1')

function Confirm-Choice([string]$Question) {
    if ($Yes) { return $false }
    return ((Read-Host "$Question [y/N]") -match '^(y|yes)$')
}

Write-Host "Uninstalling $AppName from $Root" -ForegroundColor White
$cfg = Read-Config

Write-Step 'Stopping the application'
if (Stop-AppServer) { Write-Ok 'Stopped' } else { Write-Info 'It was not running.' }

Write-Step 'Removing the shortcuts and the firewall rule'
$desktop = [Environment]::GetFolderPath('Desktop')
$programs = [Environment]::GetFolderPath('Programs')
foreach ($lnk in @((Join-Path $desktop "$AppName.lnk"), (Join-Path $programs "$AppName.lnk"), (Join-Path $programs "Stop $AppName.lnk"))) {
    if (Test-Path $lnk) { Remove-Item $lnk -Force; Write-Ok "Removed $lnk" }
}
if (Invoke-Firewall @('-Remove')) { Write-Ok 'No firewall rule left for the application' }
else { Write-Warn "The firewall rule was not removed (permission declined). Remove '$AppName (TCP ...)' in Windows Defender Firewall." }

$models = @($cfg['OLLAMA_MODEL'], $cfg['OLLAMA_FALLBACK_MODEL'], $cfg['OLLAMA_EMBEDDING_MODEL']) | Where-Object { $_ } | Select-Object -Unique
if ($models -and ($RemoveModels -or (Confirm-Choice "Delete the AI models ($($models -join ', ')) from Ollama to free disk space?"))) {
    Write-Step 'Removing the AI models'
    $ollama = Find-Ollama
    if ($ollama -and (Start-OllamaServer $ollama)) {
        foreach ($m in $models) {
            if ($null -ne (Get-NativeOutput $ollama @('rm', $m))) { Write-Ok "Removed $m" } else { Write-Info "$m was not installed." }
        }
    } else {
        Write-Warn 'Ollama is not available; the models were not removed.'
    }
}

Write-Step 'Removing the Python environment, settings and logs'
if (Test-Path $Runtime) { Remove-Item $Runtime -Recurse -Force; Write-Ok "Removed $Runtime" }

if (Test-Path $DataDir) {
    if ($RemoveData -or (Confirm-Choice "Delete your buildings, documents and reports in $DataDir? This cannot be undone.")) {
        Remove-Item $DataDir -Recurse -Force
        Write-Ok "Removed $DataDir"
    } else {
        Write-Info "Kept your data in $DataDir (running Install.bat again uses it)."
    }
}

Write-Host ''
Write-Host "$AppName is uninstalled." -ForegroundColor Green
