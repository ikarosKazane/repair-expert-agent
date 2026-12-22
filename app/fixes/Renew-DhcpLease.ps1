param(
    [Parameter(Mandatory = $true)][ValidateSet('Check', 'Apply')][string]$Mode,
    [Parameter(Mandatory = $true)][string]$OutputPath
)
. "$PSScriptRoot\_FixCommon.ps1"

$fixId = 'renew-dhcp'

$adapters = @()
$fallbackToVirtual = $false
try {
    $connected = @(Get-NetIPInterface -AddressFamily IPv4 -ErrorAction Stop | Where-Object {
        [string]$_.Dhcp -eq 'Enabled' -and [string]$_.ConnectionState -eq 'Connected'
    })
    $physical = @()
    $allConnected = @()
    foreach ($entry in $connected) {
        $alias = [string]$entry.InterfaceAlias
        if ([string]::IsNullOrWhiteSpace($alias)) { continue }
        if ($allConnected -notcontains $alias) { $allConnected += $alias }
        $adapter = Get-NetAdapter -InterfaceIndex $entry.ifIndex -ErrorAction SilentlyContinue
        if ($null -ne $adapter -and -not [bool]$adapter.Virtual) {
            if ($physical -notcontains $alias) { $physical += $alias }
        }
    }
    if ($physical.Count -gt 0) {
        $adapters = @($physical)
    } elseif ($allConnected.Count -gt 0) {
        $adapters = @($allConnected)
        $fallbackToVirtual = $true
    }
} catch {
    $adapters = @()
}

if ($Mode -eq 'Check') {
    if ($adapters.Count -eq 0) {
        Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Message '没有找到已连接且启用 DHCP 的 IPv4 网卡，重新获取地址可能不适用。' -OutputPath $OutputPath
        exit 0
    }
    $checkDetails = @('目标网卡：' + ($adapters -join '、'))
    if ($fallbackToVirtual) { $checkDetails += '未发现已连接的物理 DHCP 网卡，将尝试已连接的虚拟网卡。' }
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $true -Message '将对当前已连接、启用 DHCP 的网卡重新获取 IP 地址（优先物理网卡，不会操作已断开的网卡）；网络会短暂中断，正在进行的下载或远程会议会受影响。' -Details $checkDetails -OutputPath $OutputPath
    exit 0
}

$details = @()
$allOk = $true
foreach ($name in $adapters) {
    $output = & ipconfig.exe /renew $name 2>&1
    $code = $LASTEXITCODE
    $details += ("{0}：ipconfig /renew 退出码 {1}" -f $name, $code)
    if ($code -ne 0) { $allOk = $false }
}

$stillApipa = @()
try {
    $addresses = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop | Where-Object { $adapters -contains $_.InterfaceAlias -and [string]$_.IPAddress -like '169.254.*' })
    foreach ($address in $addresses) { $stillApipa += $address.InterfaceAlias }
} catch { }

if ($allOk -and $stillApipa.Count -eq 0) {
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $true -Changed $true -Message '已请求重新获取 DHCP 地址，未发现 169.254 开头的自动私有地址。' -Details $details -OutputPath $OutputPath
} else {
    if ($stillApipa.Count -gt 0) { $details += ('仍在使用 169.254 地址的网卡：' + ($stillApipa -join '、')) }
    Write-FixResult -FixId $fixId -Mode $Mode -Ok $false -Changed ($allOk) -Message '重新获取地址未完全成功，请检查网线/Wi-Fi、路由器 DHCP 或继续排查。' -Details $details -OutputPath $OutputPath
}