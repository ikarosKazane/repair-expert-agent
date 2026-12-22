param(
    [Parameter(Mandatory = $true)][ValidateSet('Check', 'Apply')][string]$Mode,
    [Parameter(Mandatory = $true)][string]$OutputPath
)
. "$PSScriptRoot\_FixCommon.ps1"

$fixId = 'sfc-scan'

if ($Mode -eq 'Check') {
    if (-not (Get-Command -Name 'sfc.exe' -ErrorAction SilentlyContinue)) {
        Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Message '找不到 sfc.exe。' -OutputPath $OutputPath
        exit 0
    }
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $true -Message '将运行系统文件检查器（sfc /scannow），自动修复受保护的系统文件。过程可能持续 5–20 分钟，期间可以继续使用电脑但会占用磁盘和 CPU。' -Details @('sfc /scannow') -OutputPath $OutputPath
    exit 0
}

$started = Get-Date
try {
    $output = & sfc.exe /scannow 2>&1
    $code = $LASTEXITCODE
    $lastLines = @($output | Where-Object { $_.ToString().Trim().Length -gt 0 } | Select-Object -Last 4 | ForEach-Object { ($_.ToString()).Trim() })
    $minutes = [math]::Round(((Get-Date) - $started).TotalMinutes, 1)
    $ok = ($code -eq 0 -or $code -eq 1)
    $message = '系统文件检查完成。'
    if ($code -eq 1) { $message = '系统文件检查完成并修复了文件（退出码 1）。' }
    elseif ($code -eq 2) { $message = '系统文件检查发现问题但无法修复（退出码 2），建议查看 CBS.log 或运行 DISM 后再试。' }
    elseif ($code -eq 3) { $message = '系统文件检查未能完成（退出码 3）。' }
    elseif (-not $ok) { $message = "系统文件检查返回未知退出码 $code。" }
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $ok -Changed $ok -Message $message -Details (@("退出码：$code", "耗时：$minutes 分钟") + $lastLines) -OutputPath $OutputPath
} catch {
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Message ('运行 sfc /scannow 失败：' + $_.Exception.Message) -OutputPath $OutputPath
}