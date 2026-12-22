param(
    [Parameter(Mandatory = $true)][ValidateSet('Check', 'Apply')][string]$Mode,
    [Parameter(Mandatory = $true)][string]$OutputPath
)
. "$PSScriptRoot\_FixCommon.ps1"

$fixId = 'flush-dns'

if ($Mode -eq 'Check') {
    $service = Get-Service -Name 'Dnscache' -ErrorAction SilentlyContinue
    if ($null -eq $service) {
        Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Message 'DNS Client 服务（Dnscache）不存在，不适合执行清理缓存。' -OutputPath $OutputPath
        exit 0
    }
    if ([string]$service.Status -ne 'Running') {
        Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Message ('DNS Client 服务当前为 ' + $service.Status + '，请先排查该服务。') -OutputPath $OutputPath
        exit 0
    }
    $countText = '未知'
    try { $countText = [string](@(Get-DnsClientCache -ErrorAction Stop).Count) } catch { $countText = '未知' }
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $true -Message '将清空本机 DNS 解析缓存；不会改动网卡、DNS 服务器或 hosts 文件。' -Details @("当前缓存条目数：$countText") -OutputPath $OutputPath
    exit 0
}

try {
    if (Get-Command -Name 'Clear-DnsClientCache' -ErrorAction SilentlyContinue) {
        Clear-DnsClientCache -ErrorAction Stop
    } else {
        $output = & ipconfig.exe /flushdns 2>&1
        if ($LASTEXITCODE -ne 0) { throw "ipconfig /flushdns 返回错误码 $LASTEXITCODE" }
    }
    $remaining = '未知'
    try { $remaining = [string](@(Get-DnsClientCache -ErrorAction Stop).Count) } catch { }
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $true -Changed $true -Message 'DNS 解析缓存已清理。' -Details @("清理后缓存条目数：$remaining") -OutputPath $OutputPath
} catch {
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Message ('清理 DNS 缓存失败：' + $_.Exception.Message) -OutputPath $OutputPath
}