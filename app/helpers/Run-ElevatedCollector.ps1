# Ask Windows for administrator approval and run exactly one fixed read-only collector.
# Invoked by repair-mcp with validated paths; it accepts no free-form command.
param(
    [Parameter(Mandatory = $true)][string]$ScriptPath,
    [Parameter(Mandatory = $true)][string]$OutputPath
)

try {
    if (-not (Test-Path -LiteralPath $ScriptPath -PathType Leaf)) { exit 2 }
    $argumentLine = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $ScriptPath + '" -OutputPath "' + $OutputPath + '"'
    $process = Start-Process -FilePath 'powershell.exe' -ArgumentList $argumentLine -Verb RunAs -WindowStyle Hidden -Wait -PassThru
    if ($null -eq $process) { exit 1 }
    exit $process.ExitCode
} catch {
    # 1223 = ERROR_CANCELLED (the user declined the UAC prompt).
    exit 1223
}