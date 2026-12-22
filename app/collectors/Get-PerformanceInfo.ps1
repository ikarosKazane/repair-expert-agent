param([Parameter(Mandatory = $true)][string]$OutputPath)
. "$PSScriptRoot\_Common.ps1"

$data = [ordered]@{}

$data['memory'] = Invoke-CollectorSection -Area 'memory' -Body {
    $os = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop
    $totalMb = [math]::Round([double]$os.TotalVisibleMemorySize / 1KB, 0)
    $freeMb = [math]::Round([double]$os.FreePhysicalMemory / 1KB, 0)
    $usedPct = 0
    if ($totalMb -gt 0) { $usedPct = [math]::Round((($totalMb - $freeMb) / $totalMb) * 100, 1) }
    [ordered]@{
        total_mb            = [int64]$totalMb
        free_mb             = [int64]$freeMb
        used_percent        = $usedPct
        committed_bytes_gb  = [math]::Round([double]$os.TotalVirtualMemorySize / 1MB, 1)
    }
}

$data['top_cpu'] = Invoke-CollectorSection -Area 'top_cpu' -Body {
    $items = @()
    $processes = Get-Process -ErrorAction SilentlyContinue | Sort-Object CPU -Descending | Select-Object -First 12
    foreach ($process in $processes) {
        $cpu = $null
        if ($null -ne $process.CPU) { $cpu = [math]::Round([double]$process.CPU, 1) }
        $items += [ordered]@{
            name           = (Limit-Text ([string]$process.ProcessName) 80)
            pid            = [int]$process.Id
            cpu_seconds    = $cpu
            working_set_mb = [math]::Round([double]$process.WorkingSet64 / 1MB, 1)
            handles        = [int]$process.HandleCount
            threads        = [int]$process.Threads.Count
        }
    }
    [ordered]@{
        note    = 'cpu_seconds 是进程启动以来累计占用的 CPU 秒数，不是当前瞬时占用率。'
        process = $items
    }
}

$data['top_memory'] = Invoke-CollectorSection -Area 'top_memory' -Body {
    $items = @()
    $processes = Get-Process -ErrorAction SilentlyContinue | Sort-Object WorkingSet64 -Descending | Select-Object -First 12
    foreach ($process in $processes) {
        $items += [ordered]@{
            name           = (Limit-Text ([string]$process.ProcessName) 80)
            pid            = [int]$process.Id
            working_set_mb = [math]::Round([double]$process.WorkingSet64 / 1MB, 1)
        }
    }
    $items
}

$data['startup'] = Invoke-CollectorSection -Area 'startup' -Body {
    $items = @()
    $entries = @(Get-CimInstance -ClassName Win32_StartupCommand -ErrorAction Stop)
    foreach ($entry in $entries) {
        if ($items.Count -ge 60) { break }
        $items += [ordered]@{
            name       = (Limit-Text ([string]$entry.Name) 100)
            executable = (Get-ExecutableName ([string]$entry.Command))
            source     = (Limit-Text ([string]$entry.Location) 120)
        }
    }
    $items
}

$data['key_services'] = Invoke-CollectorSection -Area 'key_services' -Body {
    $items = @()
    $names = @('Spooler', 'Dnscache', 'Dhcp', 'NlaSvc', 'WlanSvc', 'wuauserv', 'BITS', 'AudioSrv', 'Audiosrv', 'WinDefend', 'MpsSvc', 'EventLog', 'CryptSvc', 'gpsvc')
    foreach ($name in $names) {
        $service = Get-Service -Name $name -ErrorAction SilentlyContinue
        if ($null -eq $service) {
            $items += [ordered]@{ name = $name; display_name = ''; status = 'missing'; start_type = '' }
            continue
        }
        $items += [ordered]@{
            name         = [string]$service.Name
            display_name = (Limit-Text ([string]$service.DisplayName) 100)
            status       = [string]$service.Status
            start_type   = [string]$service.StartType
        }
    }
    $items
}

$data['stopped_auto_services'] = Invoke-CollectorSection -Area 'stopped_auto_services' -Body {
    $items = @()
    $services = @(Get-Service -ErrorAction Stop | Where-Object { [string]$_.StartType -eq 'Automatic' -and [string]$_.Status -ne 'Running' } | Sort-Object Name | Select-Object -First 40)
    foreach ($service in $services) {
        $items += [ordered]@{
            name         = [string]$service.Name
            display_name = (Limit-Text ([string]$service.DisplayName) 100)
            status       = [string]$service.Status
            start_type   = [string]$service.StartType
        }
    }
    [ordered]@{
        note     = '部分“自动”服务是按触发启动的，平时停止属于正常现象，需结合服务用途判断。'
        services = $items
    }
}

$data['hotfixes'] = Invoke-CollectorSection -Area 'hotfixes' -Body {
    $items = @()
    $hotfixes = @(Get-HotFix -ErrorAction Stop | Sort-Object InstalledOn -Descending | Select-Object -First 8)
    foreach ($hotfix in $hotfixes) {
        $installed = $null
        if ($hotfix.InstalledOn) { $installed = ([datetime]$hotfix.InstalledOn).ToString('yyyy-MM-dd') }
        $items += [ordered]@{
            id           = [string]$hotfix.HotFixID
            description  = (Limit-Text ([string]$hotfix.Description) 100)
            installed_on = $installed
        }
    }
    $items
}

$data['pending_reboot'] = Invoke-CollectorSection -Area 'pending_reboot' -Body {
    $cbs = $false
    $wu = $false
    $rename = $false
    try { $cbs = (Test-Path -LiteralPath 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending') } catch { $cbs = $false }
    try { $wu = (Test-Path -LiteralPath 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired') } catch { $wu = $false }
    try {
        $session = Get-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager' -Name 'PendingFileRenameOperations' -ErrorAction Stop
        if ($null -ne $session.PendingFileRenameOperations -and @($session.PendingFileRenameOperations).Count -gt 0) { $rename = $true }
    } catch { $rename = $false }
    [ordered]@{
        cbs_reboot_pending          = $cbs
        windows_update_reboot       = $wu
        pending_file_rename         = $rename
        any_pending                 = ($cbs -or $wu -or $rename)
    }
}

$data['uptime'] = Invoke-CollectorSection -Area 'uptime' -Body {
    $os = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop
    [ordered]@{
        last_boot    = (Format-Time $os.LastBootUpTime)
        uptime_hours = [math]::Round(((Get-Date) - $os.LastBootUpTime).TotalHours, 1)
    }
}

Write-CollectorResult -Data $data -Scope 'performance' -OutputPath $OutputPath