param([Parameter(Mandatory = $true)][string]$OutputPath)
. "$PSScriptRoot\_Common.ps1"

$data = [ordered]@{}
$since14 = (Get-Date).AddDays(-14)
$since90 = (Get-Date).AddDays(-90)

$data['shutdowns'] = Invoke-CollectorSection -Area 'shutdowns' -Body {
    $events = Get-EventListSafe -Filter @{ LogName = 'System'; Id = @(41, 6008); StartTime = $since14 } -MaxEvents 30
    $items = @()
    foreach ($event in $events) {
        $record = ConvertTo-EventRecord -Event $event -MessageLimit 200
        $record['category'] = if ($event.Id -eq 41) { 'unexpected_shutdown' } else { 'unexpected_shutdown_eventlog' }
        $items += $record
    }
    $items
}

$data['bugchecks'] = Invoke-CollectorSection -Area 'bugchecks' -Body {
    $items = @()
    $bugchecks = Get-EventListSafe -Filter @{ LogName = 'System'; Id = 1001; ProviderName = 'BugCheck'; StartTime = $since90 } -MaxEvents 20
    foreach ($event in $bugchecks) {
        $record = ConvertTo-EventRecord -Event $event -MessageLimit 350
        $record['category'] = 'bugcheck'
        $items += $record
    }
    $whea = Get-EventListSafe -Filter @{ LogName = 'System'; Id = @(17, 18, 19, 46); ProviderName = 'Microsoft-Windows-WHEA-Logger'; StartTime = $since90 } -MaxEvents 20
    foreach ($event in $whea) {
        $record = ConvertTo-EventRecord -Event $event -MessageLimit 350
        $record['category'] = 'hardware_error'
        $items += $record
    }
    $items
}

$data['driver_errors'] = Invoke-CollectorSection -Area 'driver_errors' -Body {
    $items = @()
    # Restrict service-control event IDs to the Service Control Manager provider;
    # other providers reuse IDs 7000/7001 for unrelated informational events.
    $driverEvents = Get-EventListSafe -Filter @{ LogName = 'System'; Id = @(219, 4101); StartTime = $since14 } -MaxEvents 20
    foreach ($event in $driverEvents) {
        $category = 'driver_load_failure'
        if ($event.Id -eq 4101) { $category = 'display_driver_reset' }
        $record = ConvertTo-EventRecord -Event $event -MessageLimit 300
        $record['category'] = $category
        $items += $record
    }
    $serviceEvents = Get-EventListSafe -Filter @{ LogName = 'System'; ProviderName = 'Service Control Manager'; Id = @(7000, 7001, 7031, 7034); StartTime = $since14 } -MaxEvents 25
    foreach ($event in $serviceEvents) {
        $category = 'service_start_failure'
        if ($event.Id -in 7031, 7034) { $category = 'service_terminated_unexpectedly' }
        $record = ConvertTo-EventRecord -Event $event -MessageLimit 300
        $record['category'] = $category
        $items += $record
    }
    $items
}

$data['app_crashes'] = Invoke-CollectorSection -Area 'app_crashes' -Body {
    $events = Get-EventListSafe -Filter @{ LogName = 'Application'; Id = @(1000, 1002, 1026); StartTime = $since14 } -MaxEvents 30
    $items = @()
    foreach ($event in $events) {
        $items += (ConvertTo-EventRecord -Event $event -MessageLimit 300)
    }
    $items
}

$data['minidumps'] = Invoke-CollectorSection -Area 'minidumps' -Body {
    $items = @()
    $dumpDir = Join-Path $env:SystemRoot 'Minidump'
    if (Test-Path -LiteralPath $dumpDir -PathType Container) {
        $files = Get-ChildItem -LiteralPath $dumpDir -Filter '*.dmp' -File -ErrorAction Stop | Sort-Object LastWriteTime -Descending | Select-Object -First 20
        foreach ($file in $files) {
            $items += [ordered]@{
                name       = [string]$file.Name
                size_kb    = [math]::Round($file.Length / 1KB, 1)
                last_write = (Format-Time $file.LastWriteTime)
            }
        }
    }
    $kernelDump = Join-Path $env:SystemRoot 'MEMORY.DMP'
    [ordered]@{
        files             = $items
        kernel_dump_exists = (Test-Path -LiteralPath $kernelDump -PathType Leaf)
    }
}

Write-CollectorResult -Data $data -Scope 'stability' -OutputPath $OutputPath