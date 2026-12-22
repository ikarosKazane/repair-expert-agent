param(
    [Parameter(Mandatory = $true)][ValidateSet('Check', 'Apply')][string]$Mode,
    [Parameter(Mandatory = $true)][string]$OutputPath
)
. "$PSScriptRoot\_FixCommon.ps1"

$fixId = 'dism-restore-health'

if ($Mode -eq 'Check') {
    if (-not (Get-Command -Name 'DISM.exe' -ErrorAction SilentlyContinue)) {
        Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Message '找不到 DISM.exe。' -OutputPath $OutputPath
        exit 0
    }
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $true -Message '将运行 DISM /Online /Cleanup-Image /RestoreHealth 修复 Windows 组件存储。需要联网下载修复文件，可能持续 10–30 分钟。' -Details @('DISM.exe /Online /Cleanup-Image /RestoreHealth') -OutputPath $OutputPath
    exit 0
}

$started = Get-Date
try {
    $output = & DISM.exe /Online /Cleanup-Image /RestoreHealth 2>&1
    $code = $LASTEXITCODE
    $lastLines = @($output | Where-Object { $_.ToString().Trim().Length -gt 0 } | Select-Object -Last 5 | ForEach-Object { ($_.ToString()).Trim() })
    $minutes = [math]::Round(((Get-Date) - $started).TotalMinutes, 1)
    $ok = ($code -eq 0)
    $message = if ($ok) { '组件存储修复完成（退出码 0）。' } else { "组件存储修复未成功（退出码 $code），可能需要检查网络、Windows 更新服务或安装源。" }
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $ok -Changed $ok -Message $message -Details (@("退出码：$code", "耗时：$minutes 分钟") + $lastLines) -OutputPath $OutputPath
} catch {
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Message ('运行 DISM 修复失败：' + $_.Exception.Message) -OutputPath $OutputPath
}