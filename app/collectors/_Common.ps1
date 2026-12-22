# Shared helpers for read-only collectors (Windows PowerShell 5.1+).
# This file only formats output and records errors; it does not change the system.

$script:CollectorErrors = @()

function Add-CollectorError {
    param(
        [Parameter(Mandatory = $true)][string]$Area,
        [Parameter(Mandatory = $true)]$ErrorRecord
    )
    $message = ''
    try {
        if ($ErrorRecord.Exception) { $message = [string]$ErrorRecord.Exception.Message }
        else { $message = [string]$ErrorRecord }
    } catch { $message = 'unknown error' }
    if ($message.Length -gt 300) { $message = $message.Substring(0, 300) + '...' }
    $script:CollectorErrors += [ordered]@{ area = $Area; message = $message }
}

function Invoke-CollectorSection {
    param(
        [Parameter(Mandatory = $true)][string]$Area,
        [Parameter(Mandatory = $true)][scriptblock]$Body
    )
    try {
        return (& $Body)
    } catch {
        Add-CollectorError -Area $Area -ErrorRecord $_
        return $null
    }
}

function Test-IsElevated {
    try {
        $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
        $principal = New-Object Security.Principal.WindowsPrincipal($identity)
        return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    } catch {
        return $false
    }
}

function Format-Time {
    param($Value)
    if ($null -eq $Value) { return $null }
    try { return ([datetime]$Value).ToString('o') } catch { return [string]$Value }
}

function Limit-Text {
    param([string]$Text, [int]$MaxLength = 400)
    if ($null -eq $Text) { return '' }
    $clean = ($Text -replace '\s+', ' ').Trim()
    if ($clean.Length -gt $MaxLength) { return $clean.Substring(0, $MaxLength) + '...' }
    return $clean
}

function Get-ExecutableName {
    param([string]$Command)
    if ([string]::IsNullOrWhiteSpace($Command)) { return '' }
    $quoted = [regex]::Match($Command, '^\s*"([^"]+)"')
    if ($quoted.Success) {
        try { return [System.IO.Path]::GetFileName($quoted.Groups[1].Value) } catch { return 'unknown' }
    }
    $plain = [regex]::Match($Command, '^\s*(.+?\.(exe|com|bat|cmd|vbs|ps1|lnk|url))\b', [System.Text.RegularExpressions.RegexOptions]::IgnoreCase)
    if ($plain.Success) {
        try { return [System.IO.Path]::GetFileName($plain.Groups[1].Value) } catch { return 'unknown' }
    }
    return 'unknown'
}

function Get-EventListSafe {
    param(
        [Parameter(Mandatory = $true)][hashtable]$Filter,
        [int]$MaxEvents = 50
    )
    # "No events found" is a normal outcome, not a collector failure.
    try {
        $events = Get-WinEvent -FilterHashtable $Filter -MaxEvents $MaxEvents -ErrorAction Stop
        return @($events)
    } catch {
        return @()
    }
}

function ConvertTo-EventRecord {
    param($Event, [int]$MessageLimit = 350)
    return [ordered]@{
        time     = (Format-Time $Event.TimeCreated)
        id       = [int]$Event.Id
        provider = [string]$Event.ProviderName
        level    = [int]$Event.Level
        message  = (Limit-Text ([string]$Event.Message) $MessageLimit)
    }
}

function Write-CollectorResult {
    param(
        [Parameter(Mandatory = $true)][System.Collections.IDictionary]$Data,
        [Parameter(Mandatory = $true)][string]$Scope,
        [Parameter(Mandatory = $true)][string]$OutputPath
    )
    $result = [ordered]@{
        schema_version = 1
        scope          = $Scope
        collected_at   = (Get-Date).ToString('o')
        elevated       = (Test-IsElevated)
        errors         = @($script:CollectorErrors)
        data           = $Data
    }
    $json = $result | ConvertTo-Json -Depth 10
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($OutputPath, $json, $utf8)
}