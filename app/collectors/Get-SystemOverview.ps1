param([Parameter(Mandatory = $true)][string]$OutputPath)
. "$PSScriptRoot\_Common.ps1"

$data = [ordered]@{}

$data['os'] = Invoke-CollectorSection -Area 'os' -Body {
    $os = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop
    $cv = Get-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' -ErrorAction Stop
    $ubr = 0
    try { $ubr = [int]$cv.UBR } catch { $ubr = 0 }
    [ordered]@{
        caption         = (Limit-Text ([string]$os.Caption) 120)
        display_version = [string]$cv.DisplayVersion
        build           = [string]$cv.CurrentBuild
        ubr             = $ubr
        build_number    = [string]$cv.CurrentBuildNumber
        architecture    = [string]$os.OSArchitecture
        installed_at    = (Format-Time $os.InstallDate)
        last_boot       = (Format-Time $os.LastBootUpTime)
        uptime_hours    = [math]::Round(((Get-Date) - $os.LastBootUpTime).TotalHours, 1)
        ui_locale       = [System.Globalization.CultureInfo]::CurrentUICulture.Name
    }
}

$data['hardware'] = Invoke-CollectorSection -Area 'hardware' -Body {
    $cs = Get-CimInstance -ClassName Win32_ComputerSystem -ErrorAction Stop
    $cpu = Get-CimInstance -ClassName Win32_Processor -ErrorAction Stop | Select-Object -First 1
    [ordered]@{
        manufacturer        = (Limit-Text ([string]$cs.Manufacturer) 80)
        model               = (Limit-Text ([string]$cs.Model) 120)
        system_type         = (Limit-Text ([string]$cs.SystemType) 80)
        total_memory_gb     = [math]::Round($cs.TotalPhysicalMemory / 1GB, 1)
        cpu_name            = (Limit-Text ([string]$cpu.Name) 120)
        cpu_cores           = [int]$cpu.NumberOfCores
        logical_processors  = [int]$cpu.NumberOfLogicalProcessors
        max_clock_mhz       = [int]$cpu.MaxClockSpeed
    }
}

$data['security_boot'] = Invoke-CollectorSection -Area 'security_boot' -Body {
    $secureBoot = $null
    try { $secureBoot = [bool](Confirm-SecureBootUEFI -ErrorAction Stop) } catch { $secureBoot = $null }

    $tpm = $null
    try {
        $tpmObj = Get-CimInstance -Namespace 'root\cimv2\security\microsofttpm' -ClassName Win32_Tpm -ErrorAction Stop | Select-Object -First 1
        if ($null -ne $tpmObj) {
            $tpm = [ordered]@{
                present   = $true
                enabled   = [bool]$tpmObj.IsEnabled_InitialValue
                activated = [bool]$tpmObj.IsActivated_InitialValue
            }
        }
    } catch { $tpm = $null }

    $firmware = 'unknown'
    try {
        $pk = Get-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control' -Name 'PEFirmwareType' -ErrorAction Stop
        if ([int]$pk.PEFirmwareType -eq 2) { $firmware = 'UEFI' } else { $firmware = 'BIOS' }
    } catch { $firmware = 'unknown' }

    [ordered]@{
        secure_boot_enabled = $secureBoot
        tpm                 = $tpm
        firmware_type       = $firmware
    }
}

$data['time'] = Invoke-CollectorSection -Area 'time' -Body {
    $tz = Get-TimeZone -ErrorAction Stop
    $w32 = Get-Service -Name 'w32time' -ErrorAction SilentlyContinue
    [ordered]@{
        timezone          = [string]$tz.Id
        utc_offset_hours  = [math]::Round($tz.BaseUtcOffset.TotalHours, 1)
        w32time_status    = if ($null -ne $w32) { [string]$w32.Status } else { 'missing' }
    }
}

$data['volumes'] = Invoke-CollectorSection -Area 'volumes' -Body {
    $items = @()
    $disks = Get-CimInstance -ClassName Win32_LogicalDisk -Filter 'DriveType=3' -ErrorAction Stop
    foreach ($disk in $disks) {
        $sizeGb = 0
        $freeGb = 0
        $freePct = 0
        if ($disk.Size -and [int64]$disk.Size -gt 0) {
            $sizeGb = [math]::Round([double]$disk.Size / 1GB, 1)
            $freeGb = [math]::Round([double]$disk.FreeSpace / 1GB, 1)
            $freePct = [math]::Round(([double]$disk.FreeSpace / [double]$disk.Size) * 100, 1)
        }
        $items += [ordered]@{
            drive        = [string]$disk.DeviceID
            file_system  = [string]$disk.FileSystem
            size_gb      = $sizeGb
            free_gb      = $freeGb
            free_percent = $freePct
        }
    }
    $items
}

Write-CollectorResult -Data $data -Scope 'overview' -OutputPath $OutputPath