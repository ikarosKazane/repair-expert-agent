param(
    [Parameter(Mandatory = $true)][ValidateSet('Check', 'Apply')][string]$Mode,
    [Parameter(Mandatory = $true)][string]$OutputPath
)
. "$PSScriptRoot\_FixCommon.ps1"

$fixId = 'restart-audio-service'

if ($Mode -eq 'Check') {
    $audio = Get-Service -Name 'Audiosrv' -ErrorAction SilentlyContinue
    $endpoint = Get-Service -Name 'AudioEndpointBuilder' -ErrorAction SilentlyContinue
    if ($null -eq $audio -or $null -eq $endpoint) {
        Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Message 'Windows 音频服务（Audiosrv / AudioEndpointBuilder）不完整，不适合只做重启。' -OutputPath $OutputPath
        exit 0
    }
    if ([string]$audio.StartType -eq 'Disabled') {
        Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Message 'Windows Audio 服务被禁用；修改启动类型不在自动修复范围内，请人工处理。' -OutputPath $OutputPath
        exit 0
    }
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $true -Message '将重启 Windows Audio 和音频终结点生成器服务；声音会中断几秒，正在进行的语音/会议可能短暂无声。' -Details @("Audiosrv：$($audio.Status)", "AudioEndpointBuilder：$($endpoint.Status)") -OutputPath $OutputPath
    exit 0
}

try {
    $beforeAudio = [string](Get-Service -Name 'Audiosrv' -ErrorAction Stop).Status
    $beforeEndpoint = [string](Get-Service -Name 'AudioEndpointBuilder' -ErrorAction Stop).Status

    $endpoint = Get-Service -Name 'AudioEndpointBuilder' -ErrorAction Stop
    if ([string]$endpoint.Status -eq 'Running') {
        Restart-Service -Name 'AudioEndpointBuilder' -Force -ErrorAction Stop
    } else {
        Start-Service -Name 'AudioEndpointBuilder' -ErrorAction Stop
    }

    $audio = Get-Service -Name 'Audiosrv' -ErrorAction Stop
    if ([string]$audio.Status -eq 'Running') {
        Restart-Service -Name 'Audiosrv' -Force -ErrorAction Stop
    } else {
        Start-Service -Name 'Audiosrv' -ErrorAction Stop
    }

    $afterAudio = [string](Get-Service -Name 'Audiosrv' -ErrorAction Stop).Status
    $afterEndpoint = [string](Get-Service -Name 'AudioEndpointBuilder' -ErrorAction Stop).Status
    $ok = ($afterAudio -eq 'Running' -and $afterEndpoint -eq 'Running')
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $ok -Changed $true -Message $(if ($ok) { '音频服务已重启并处于运行状态。' } else { '音频服务重启后未全部处于运行状态。' }) -Details @("Audiosrv：$beforeAudio -> $afterAudio", "AudioEndpointBuilder：$beforeEndpoint -> $afterEndpoint") -OutputPath $OutputPath
} catch {
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Message ('重启音频服务失败：' + $_.Exception.Message) -OutputPath $OutputPath
}