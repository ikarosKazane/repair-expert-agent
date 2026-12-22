# Shared helpers for allowlisted fix scripts.
# Fix scripts only run through app/fix-runner/Invoke-PendingFix.ps1 after explicit confirmation.

function Test-FixIsAdmin {
    try {
        $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
        $principal = New-Object Security.Principal.WindowsPrincipal($identity)
        return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    } catch {
        return $false
    }
}

function Write-FixResult {
    param(
        [Parameter(Mandatory = $true)][string]$FixId,
        [Parameter(Mandatory = $true)][string]$Mode,
        [Parameter(Mandatory = $true)][bool]$Ok,
        [Parameter(Mandatory = $true)][string]$Message,
        [string[]]$Details = @(),
        [bool]$Changed = $false,
        [bool]$RequiresRestart = $false,
        [Parameter(Mandatory = $true)][string]$OutputPath
    )
    $result = [ordered]@{
        fix_id           = $FixId
        mode             = $Mode
        ok               = $Ok
        changed          = $Changed
        requires_restart = $RequiresRestart
        elevated         = (Test-FixIsAdmin)
        message          = $Message
        details          = @($Details)
        at               = (Get-Date).ToString('o')
    }
    $json = $result | ConvertTo-Json -Depth 6
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($OutputPath, $json, $utf8)
}