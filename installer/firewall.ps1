<#
.SYNOPSIS
    Opens Windows Firewall for Building Value Discovery's port so other computers can connect, or closes it (-Remove).

.DESCRIPTION
    One inbound TCP rule, "Building Value Discovery (TCP <port>)", for Private and Domain networks. Changing it needs
    administrator rights: when this runs without them it starts itself again elevated, and Windows asks for permission.
    Nothing happens (and nothing is asked) when the rule is already as requested. Exit code 0 when the rule is as
    requested, 1 when it could not be changed (for example, permission was declined).

.PARAMETER RemoteAddress
    Who may connect: LocalSubnet (default), or IP addresses and ranges such as 192.168.1.0/24,10.0.0.5.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File installer\firewall.ps1 -Port 8000 -RemoteAddress 192.168.1.0/24
    powershell -ExecutionPolicy Bypass -File installer\firewall.ps1 -Remove
#>
[CmdletBinding()]
param(
    [int]$Port = 8000,
    [string[]]$RemoteAddress = @('LocalSubnet'),
    [switch]$Remove,
    [switch]$Elevated
)

$ErrorActionPreference = 'Stop'
$Group = 'Building Value Discovery'
$Name = "Building Value Discovery (TCP $Port)"
# -File passes "a,b" as one string
$RemoteAddress = @($RemoteAddress | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
if (-not $RemoteAddress) { $RemoteAddress = @('LocalSubnet') }
# what was asked for, kept in the rule's description to tell whether it needs changing
$Wanted = "port=$Port; remote=$($RemoteAddress -join ',')"

function Get-Rules { return @(Get-NetFirewallRule -Group $Group -ErrorAction SilentlyContinue) }

function Test-Done {
    $rules = @(Get-Rules)
    if ($Remove) { return $rules.Count -eq 0 }
    return $rules.Count -eq 1 -and $rules[0].Description -eq $Wanted -and "$($rules[0].Enabled)" -eq 'True'
}

if (Test-Done) { exit 0 }

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    if ($Elevated) { exit 1 }
    $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"", '-Port', "$Port", '-Elevated')
    if ($Remove) { $argList += '-Remove' } else { $argList += @('-RemoteAddress', ($RemoteAddress -join ',')) }
    try {
        Start-Process -FilePath (Join-Path $PSHOME 'powershell.exe') -Verb RunAs -WindowStyle Hidden -ArgumentList $argList -Wait
    } catch {
        Write-Host "Windows Firewall was not changed: administrator permission was not given ($($_.Exception.Message))." -ForegroundColor Yellow
        exit 1
    }
    exit $(if (Test-Done) { 0 } else { 1 })
}

try {
    Get-Rules | Remove-NetFirewallRule
    if (-not $Remove) {
        New-NetFirewallRule -DisplayName $Name -Group $Group -Description $Wanted -Direction Inbound -Action Allow `
            -Protocol TCP -LocalPort $Port -RemoteAddress $RemoteAddress -Profile Private, Domain | Out-Null
    }
} catch {
    Write-Host "Windows Firewall was not changed: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
exit 0
