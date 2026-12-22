param([Parameter(Mandatory = $true)][string]$OutputPath)
. "$PSScriptRoot\_Common.ps1"

$data = [ordered]@{}

$data['battery'] = Invoke-CollectorSection -Area 'battery' -Body {
    $batteries = @(Get-CimInstance -ClassName Win32_Battery -ErrorAction Stop)
    if ($batteries.Count -eq 0) {
        return [ordered]@{ present = $false }
    }
    $battery = $batteries[0]
    $designCapacity = $null
    $fullCapacity = $null
    $cycleCount = $null
    try {
        $static = Get-CimInstance -Namespace 'root\wmi' -ClassName BatteryStaticData -ErrorAction Stop | Select-Object -First 1
        if ($null -ne $static -and $null -ne $static.DesignedCapacity) { $designCapacity = [int]$static.DesignedCapacity }
    } catch { $designCapacity = $null }
    try {
        $full = Get-CimInstance -Namespace 'root\wmi' -ClassName BatteryFullChargedCapacity -ErrorAction Stop | Select-Object -First 1
        if ($null -ne $full -and $null -ne $full.FullChargedCapacity) { $fullCapacity = [int]$full.FullChargedCapacity }
    } catch { $fullCapacity = $null }
    try {
        $cycles = Get-CimInstance -Namespace 'root\wmi' -ClassName BatteryCycleCount -ErrorAction Stop | Select-Object -First 1
        if ($null -ne $cycles -and $null -ne $cycles.CycleCount) { $cycleCount = [int]$cycles.CycleCount }
    } catch { $cycleCount = $null }

    $healthPercent = $null
    if ($designCapacity -and $designCapacity -gt 0 -and $fullCapacity) {
        $healthPercent = [math]::Round(($fullCapacity / $designCapacity) * 100, 1)
    }

    [ordered]@{
        present                    = $true
        name                       = (Limit-Text ([string]$battery.Name) 100)
        charge_remaining_percent   = [int]$battery.EstimatedChargeRemaining
        battery_status             = [int]$battery.BatteryStatus
        design_capacity_mwh        = $designCapacity
        full_charge_capacity_mwh   = $fullCapacity
        health_percent             = $healthPercent
        cycle_count                = $cycleCount
        note                       = '部分电池固件不提供设计容量或循环次数；读取不到时对应字段为 null。'
    }
}

$data['power_plan'] = Invoke-CollectorSection -Area 'power_plan' -Body {
    $output = & powercfg.exe /getactivescheme 2>$null
    $text = (($output | Out-String).Trim())
    $guid = $null
    $name = $null
    $guidMatch = [regex]::Match($text, '[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}')
    if ($guidMatch.Success) { $guid = $guidMatch.Value }
    $nameMatch = [regex]::Match($text, '\((.*)\)')
    if ($nameMatch.Success) { $name = (Limit-Text $nameMatch.Groups[1].Value 100) }
    [ordered]@{
        guid = $guid
        name = $name
    }
}

$data['sleep_events'] = Invoke-CollectorSection -Area 'sleep_events' -Body {
    $since = (Get-Date).AddDays(-14)
    $items = @()
    $power = Get-EventListSafe -Filter @{ LogName = 'System'; ProviderName = 'Microsoft-Windows-Kernel-Power'; Id = @(42, 107, 506, 507); StartTime = $since } -MaxEvents 25
    foreach ($event in $power) {
        $label = 'power_event'
        if ($event.Id -eq 42) { $label = 'entered_sleep' }
        elseif ($event.Id -eq 107) { $label = 'resumed_from_sleep' }
        elseif ($event.Id -in 506, 507) { $label = 'modern_standby' }
        $record = ConvertTo-EventRecord -Event $event -MessageLimit 160
        $record['category'] = $label
        $items += $record
    }
    $troubleshooter = Get-EventListSafe -Filter @{ LogName = 'System'; ProviderName = 'Power-Troubleshooter'; Id = 1; StartTime = $since } -MaxEvents 10
    foreach ($event in $troubleshooter) {
        $record = ConvertTo-EventRecord -Event $event -MessageLimit 160
        $record['category'] = 'wake_from_sleep'
        $items += $record
    }
    $items
}

$data['last_wake'] = Invoke-CollectorSection -Area 'last_wake' -Body {
    $since = (Get-Date).AddDays(-14)
    $events = Get-EventListSafe -Filter @{ LogName = 'System'; ProviderName = 'Power-Troubleshooter'; Id = 1; StartTime = $since } -MaxEvents 1
    if ($events.Count -eq 0) { return $null }
    return (ConvertTo-EventRecord -Event $events[0] -MessageLimit 160)
}

Write-CollectorResult -Data $data -Scope 'power' -OutputPath $OutputPath