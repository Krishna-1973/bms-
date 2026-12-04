<#
.SYNOPSIS
    Builds dist\BuildingValueDiscovery-Setup-<version>.exe from installer\BuildingValueDiscovery.iss with Inno Setup 6.
    Pass -InstallInnoSetup to install Inno Setup with winget when it is missing.
#>
[CmdletBinding()]
param([switch]$InstallInnoSetup)

$ErrorActionPreference = 'Stop'

function Find-Iscc {
    $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($p in @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
                     "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe")) {
        if (Test-Path $p) { return $p }
    }
    return $null
}

$iscc = Find-Iscc
if (-not $iscc -and $InstallInnoSetup) {
    winget install --id JRSoftware.InnoSetup -e --silent --accept-package-agreements --accept-source-agreements
    $iscc = Find-Iscc
}
if (-not $iscc) {
    throw 'Inno Setup 6 is not installed. Run this script with -InstallInnoSetup, or install it from https://jrsoftware.org/isdl.php'
}

& $iscc (Join-Path $PSScriptRoot 'BuildingValueDiscovery.iss')
if ($LASTEXITCODE -ne 0) { throw "ISCC failed (exit code $LASTEXITCODE)." }
Get-ChildItem (Join-Path (Split-Path -Parent $PSScriptRoot) 'dist') -Filter *.exe | Select-Object FullName, @{ n = 'MB'; e = { [math]::Round($_.Length / 1MB, 1) } }
