param(
    [Parameter(Mandatory = $true)][ValidateSet('Check', 'Apply')][string]$Mode,
    [Parameter(Mandatory = $true)][string]$OutputPath
)
. "$PSScriptRoot\_FixCommon.ps1"

$fixId = 'reset-network-stack'

if ($Mode -eq 'Check') {
    if (-not (Get-Command -Name 'netsh.exe' -ErrorAction SilentlyContinue)) {
        Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Message '找不到 netsh.exe，无法执行网络栈重置。' -OutputPath $OutputPath
        exit 0
    }
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $true -RequiresRestart $true -Message '将重置 Winsock 目录和 TCP/IP 协议栈；必须重启后才生效，VPN、代理或静态 IP 配置可能需要重新设置。' -Details @('netsh winsock reset', 'netsh int ip reset') -OutputPath $OutputPath
    exit 0
}

$details = @()
$codes = @{}
foreach ($commandArgs in @(@('winsock', 'reset'), @('int', 'ip', 'reset'))) {
    $output = & netsh.exe @commandArgs 2>&1
    $code = $LASTEXITCODE
    $label = 'netsh ' + ($commandArgs -join ' ')
    $codes[$label] = $code
    $details += ("{0} 退出码：{1}" -f $label, $code)
}

$allOk = $true
foreach ($key in $codes.Keys) { if ($codes[$key] -ne 0) { $allOk = $false } }

if ($allOk) {
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $true -Changed $true -RequiresRestart $true -Message 'Winsock 与 TCP/IP 已重置，需要重启电脑后生效。' -Details $details -OutputPath $OutputPath
} else {
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Changed $true -RequiresRestart $true -Message '网络栈重置有一条命令失败，请查看退出码；即使部分成功也需要重启后生效。' -Details $details -OutputPath $OutputPath
}