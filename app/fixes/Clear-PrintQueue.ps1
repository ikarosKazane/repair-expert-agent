param(
    [Parameter(Mandatory = $true)][ValidateSet('Check', 'Apply')][string]$Mode,
    [Parameter(Mandatory = $true)][string]$OutputPath
)
. "$PSScriptRoot\_FixCommon.ps1"

$fixId = 'clear-print-queue'
$spoolDir = Join-Path $env:SystemRoot 'System32\spool\PRINTERS'

if ($Mode -eq 'Check') {
    $service = Get-Service -Name 'Spooler' -ErrorAction SilentlyContinue
    if ($null -eq $service) {
        Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Message '打印后台处理程序服务（Spooler）不存在。' -OutputPath $OutputPath
        exit 0
    }
    $count = $null
    try { $count = @(Get-ChildItem -LiteralPath $spoolDir -File -ErrorAction Stop).Count } catch { $count = $null }
    $detail = if ($null -eq $count) { '无法读取打印队列文件数量（可能需要管理员权限）。' } else { "当前队列文件数：$count" }
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $true -Message '将停止 Spooler、删除排队中的打印任务文件、再启动 Spooler。队列中的任务会被永久丢弃且无法恢复。' -Details @($detail) -OutputPath $OutputPath
    exit 0
}

$removed = 0
$errorText = $null
try {
    $service = Get-Service -Name 'Spooler' -ErrorAction Stop
    if ([string]$service.Status -eq 'Running') {
        Stop-Service -Name 'Spooler' -Force -ErrorAction Stop
    }
    try {
        if (Test-Path -LiteralPath $spoolDir -PathType Container) {
            $files = @(Get-ChildItem -LiteralPath $spoolDir -File -ErrorAction Stop)
            foreach ($file in $files) {
                Remove-Item -LiteralPath $file.FullName -Force -ErrorAction Stop
                $removed++
            }
        }
    } finally {
        Start-Service -Name 'Spooler' -ErrorAction Stop
    }
} catch {
    $errorText = $_.Exception.Message
}

$afterService = Get-Service -Name 'Spooler' -ErrorAction SilentlyContinue
$afterStatus = if ($null -ne $afterService) { [string]$afterService.Status } else { 'missing' }
$remaining = $null
try { $remaining = @(Get-ChildItem -LiteralPath $spoolDir -File -ErrorAction Stop).Count } catch { $remaining = $null }

if ($null -eq $errorText -and $afterStatus -eq 'Running' -and ($remaining -eq 0 -or $null -eq $remaining)) {
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $true -Changed $true -Message '打印队列已清空，打印后台处理程序正在运行。' -Details @("已删除队列文件数：$removed", "清理后剩余文件数：$remaining", "服务状态：$afterStatus") -OutputPath $OutputPath
} else {
    $details = @("已删除队列文件数：$removed", "清理后剩余文件数：$remaining", "服务状态：$afterStatus")
    if ($errorText) { $details += "错误：$errorText" }
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Changed ($removed -gt 0) -Message '清空打印队列未完全成功，请检查上面的状态。' -Details $details -OutputPath $OutputPath
}