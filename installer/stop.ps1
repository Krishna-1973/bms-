<#
.SYNOPSIS
    Stops Building Value Discovery (the server started by start.ps1). Ollama keeps running for other programs.
#>
[CmdletBinding()]
param()

. (Join-Path $PSScriptRoot 'common.ps1')

if (Stop-AppServer) { Write-Ok "$AppName stopped." } else { Write-Info "$AppName is not running." }
