param(
    [Parameter(Mandatory = $true)][ValidateSet('Check', 'Apply')][string]$Mode,
    [Parameter(Mandatory = $true)][string]$OutputPath
)
. "$PSScriptRoot\_FixCommon.ps1"

$fixId = 'restart-spooler'

if ($Mode -eq 'Check') {
    $service = Get-Service -Name 'Spooler' -ErrorAction SilentlyContinue
    if ($null -eq $service) {
        Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Message '打印后台处理程序服务（Spooler）不存在。' -OutputPath $OutputPath
        exit 0
    }
    if ([string]$service.StartType -eq 'Disabled') {
        Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Message 'Spooler 服务被禁用；修改启动类型不在自动修复范围内，请人工处理。' -OutputPath $OutputPath
        exit 0
    }
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $true -Message '将重启打印后台处理程序（Spooler）；打印会暂停几秒，已提交的任务通常会在恢复后继续。' -Details @("当前状态：$($service.Status)", "启动类型：$($service.StartType)") -OutputPath $OutputPath
    exit 0
}

try {
    $service = Get-Service -Name 'Spooler' -ErrorAction Stop
    $before = [string]$service.Status
    if ([string]$service.Status -eq 'Running') {
        Restart-Service -Name 'Spooler' -Force -ErrorAction Stop
    } else {
        Start-Service -Name 'Spooler' -ErrorAction Stop
    }
    $after = [string](Get-Service -Name 'Spooler' -ErrorAction Stop).Status
    if ($after -eq 'Running') {
        Write-FixResult -FixId $fixId -Mode $Mode -Ok $true -Changed $true -Message '打印后台处理程序已重启并处于运行状态。' -Details @("执行前：$before", "执行后：$after") -OutputPath $OutputPath
    } else {
        Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Changed $true -Message "重启后服务状态仍为 $after。" -Details @("执行前：$before", "执行后：$after") -OutputPath $OutputPath
    }
} catch {
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Message ('重启打印服务失败：' + $_.Exception.Message) -OutputPath $OutputPath
}