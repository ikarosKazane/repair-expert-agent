param([Parameter(Mandatory = $true)][string]$OutputPath)
. "$PSScriptRoot\_Common.ps1"

$data = [ordered]@{}

$data['adapters'] = Invoke-CollectorSection -Area 'adapters' -Body {
    $items = @()
    $adapters = @(Get-NetAdapter -ErrorAction Stop | Sort-Object InterfaceIndex)
    foreach ($adapter in $adapters) {
        $items += [ordered]@{
            name                = (Limit-Text ([string]$adapter.Name) 100)
            description         = (Limit-Text ([string]$adapter.InterfaceDescription) 160)
            status              = [string]$adapter.Status
            link_speed          = [string]$adapter.LinkSpeed
            media_type          = [string]$adapter.MediaType
            physical_media_type = [string]$adapter.PhysicalMediaType
            virtual             = [bool]$adapter.Virtual
            interface_index     = [int]$adapter.InterfaceIndex
        }
    }
    $items
}

$data['ipv4_addresses'] = Invoke-CollectorSection -Area 'ipv4_addresses' -Body {
    $items = @()
    $addresses = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop)
    foreach ($address in $addresses) {
        if ([string]$address.AddressState -ne 'Preferred') { continue }
        if ([string]$address.IPAddress -like '169.254.*') { continue }
        $items += [ordered]@{
            interface     = [string]$address.InterfaceAlias
            ip            = [string]$address.IPAddress
            prefix_length = [int]$address.PrefixLength
            origin        = [string]$address.PrefixOrigin
        }
    }
    $items
}

$data['default_gateways'] = Invoke-CollectorSection -Area 'default_gateways' -Body {
    $items = @()
    $routes = @(Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction Stop | Sort-Object RouteMetric)
    foreach ($route in $routes) {
        $items += [ordered]@{
            interface        = [string]$route.InterfaceAlias
            next_hop         = [string]$route.NextHop
            route_metric     = [int]$route.RouteMetric
            interface_metric = [int]$route.InterfaceMetric
        }
    }
    $items
}

$data['dns_servers'] = Invoke-CollectorSection -Area 'dns_servers' -Body {
    $items = @()
    $rows = @(Get-DnsClientServerAddress -AddressFamily IPv4 -ErrorAction Stop)
    foreach ($row in $rows) {
        $servers = @($row.ServerAddresses)
        if ($servers.Count -eq 0) { continue }
        $items += [ordered]@{
            interface = [string]$row.InterfaceAlias
            servers   = $servers
        }
    }
    $items
}

$data['proxy'] = Invoke-CollectorSection -Area 'proxy' -Body {
    $result = [ordered]@{
        proxy_enabled     = $false
        proxy_server      = $null
        proxy_override    = $null
        auto_config_url   = $null
        auto_detect       = $null
    }
    try {
        $settings = Get-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' -ErrorAction Stop
        if ($null -ne $settings.ProxyEnable) { $result.proxy_enabled = ([int]$settings.ProxyEnable -eq 1) }
        if ($settings.ProxyServer) {
            $raw = [string]$settings.ProxyServer
            if ($raw -match '@') { $raw = ($raw -split '@')[-1] }
            $result.proxy_server = (Limit-Text $raw 200)
        }
        if ($settings.ProxyOverride) { $result.proxy_override = (Limit-Text ([string]$settings.ProxyOverride) 200) }
        if ($settings.AutoConfigURL) {
            $url = [string]$settings.AutoConfigURL
            $questionMark = $url.IndexOf('?')
            if ($questionMark -ge 0) { $url = $url.Substring(0, $questionMark) }
            $result.auto_config_url = (Limit-Text $url 200)
        }
    } catch {
        Add-CollectorError -Area 'proxy' -ErrorRecord $_
    }
    $result
}

$data['hosts_entries'] = Invoke-CollectorSection -Area 'hosts_entries' -Body {
    $items = @()
    $hostsPath = Join-Path $env:SystemRoot 'System32\drivers\etc\hosts'
    if (Test-Path -LiteralPath $hostsPath -PathType Leaf) {
        $lines = Get-Content -LiteralPath $hostsPath -ErrorAction Stop
        foreach ($line in $lines) {
            $trimmed = $line.Trim()
            if (-not $trimmed -or $trimmed.StartsWith('#')) { continue }
            $withoutComment = ($trimmed -split '#', 2)[0].Trim()
            $parts = $withoutComment -split '\s+'
            if ($parts.Count -lt 2) { continue }
            $ip = $parts[0]
            $names = @($parts[1..($parts.Count - 1)])
            if ($ip -in @('127.0.0.1', '::1') -and ($names -contains 'localhost')) { continue }
            if ($items.Count -ge 40) { break }
            $items += [ordered]@{
                ip        = $ip
                hostnames = (($names | Select-Object -First 5) -join ', ')
            }
        }
    }
    $items
}

$data['vpn_connections'] = Invoke-CollectorSection -Area 'vpn_connections' -Body {
    $items = @()
    try {
        $connections = @(Get-VpnConnection -ErrorAction Stop)
        foreach ($connection in $connections) {
            $items += [ordered]@{
                name                  = (Limit-Text ([string]$connection.Name) 100)
                server_address        = (Limit-Text ([string]$connection.ServerAddress) 120)
                connection_status     = [string]$connection.ConnectionStatus
                tunnel_type           = [string]$connection.TunnelType
                split_tunneling       = [bool]$connection.SplitTunneling
                authentication_method = [string]$connection.AuthenticationMethod
            }
        }
    } catch {
        # No VPN connections / cmdlet unavailable is a normal result.
        $items = @()
    }
    $items
}

$data['probes'] = Invoke-CollectorSection -Area 'probes' -Body {
    $result = [ordered]@{
        gateway_ping_ok       = $null
        dns_resolve_ok        = $null
        internet_tcp_443_ok   = $null
        notes                 = @(
            'ICMP 可能被网关或防火墙禁用，ping 不通不等于断网。',
            '连通性探测只访问固定的 Microsoft 连接测试域名，不上传本机数据。'
        )
    }

    $gateway = $null
    try {
        $route = Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction Stop | Sort-Object RouteMetric | Select-Object -First 1
        if ($null -ne $route -and $route.NextHop) { $gateway = [string]$route.NextHop }
    } catch { $gateway = $null }
    if ($gateway) {
        try {
            $result.gateway_ping_ok = [bool](Test-Connection -ComputerName $gateway -Count 1 -Quiet -ErrorAction Stop)
        } catch {
            $result.gateway_ping_ok = $false
        }
    }

    try {
        $addresses = [System.Net.Dns]::GetHostAddresses('www.msftconnecttest.com')
        $result.dns_resolve_ok = ($addresses.Length -gt 0)
    } catch {
        $result.dns_resolve_ok = $false
    }

    $client = $null
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $task = $client.ConnectAsync('www.microsoft.com', 443)
        if ($task.Wait(4000) -and $client.Connected) { $result.internet_tcp_443_ok = $true }
        else { $result.internet_tcp_443_ok = $false }
    } catch {
        $result.internet_tcp_443_ok = $false
    } finally {
        if ($null -ne $client) { try { $client.Close() } catch { } }
    }

    $result
}

Write-CollectorResult -Data $data -Scope 'network' -OutputPath $OutputPath