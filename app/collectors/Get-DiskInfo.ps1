param([Parameter(Mandatory = $true)][string]$OutputPath)
. "$PSScriptRoot\_Common.ps1"

$data = [ordered]@{}

$data['physical_disks'] = Invoke-CollectorSection -Area 'physical_disks' -Body {
    $items = @()
    $disks = @(Get-PhysicalDisk -ErrorAction Stop)
    foreach ($disk in $disks) {
        $counter = $null
        try { $counter = $disk | Get-StorageReliabilityCounter -ErrorAction Stop } catch { $counter = $null }
        $sizeGb = [math]::Round([double]$disk.Size / 1GB, 1)
        $temperature = $null
        $wear = $null
        $readErrors = $null
        $writeErrors = $null
        $powerOnHours = $null
        if ($null -ne $counter) {
            if ($counter.Temperature -and [int]$counter.Temperature -gt 0) { $temperature = [int]$counter.Temperature }
            if ($null -ne $counter.Wear) { $wear = [int]$counter.Wear }
            if ($null -ne $counter.ReadErrorsTotal) { $readErrors = [int64]$counter.ReadErrorsTotal }
            if ($null -ne $counter.WriteErrorsTotal) { $writeErrors = [int64]$counter.WriteErrorsTotal }
            if ($null -ne $counter.PowerOnHours) { $powerOnHours = [int64]$counter.PowerOnHours }
        }
        $items += [ordered]@{
            name            = (Limit-Text ([string]$disk.FriendlyName) 100)
            media_type      = [string]$disk.MediaType
            bus_type        = [string]$disk.BusType
            health          = [string]$disk.HealthStatus
            operational     = ((@($disk.OperationalStatus) | ForEach-Object { [string]$_ }) -join ',')
            size_gb         = $sizeGb
            temperature_c   = $temperature
            wear_percent    = $wear
            read_errors     = $readErrors
            write_errors    = $writeErrors
            power_on_hours  = $powerOnHours
            reliability_available = ($null -ne $counter)
        }
    }
    $items
}

$data['volumes'] = Invoke-CollectorSection -Area 'volumes' -Body {
    $items = @()
    $volumes = @(Get-Volume -ErrorAction Stop)
    foreach ($volume in $volumes) {
        if ([string]$volume.DriveType -ne 'Fixed') { continue }
        $letter = ''
        if ($null -ne $volume.DriveLetter) { $letter = ([string]$volume.DriveLetter) + ':' }
        $sizeGb = 0
        $remainingGb = 0
        $freePct = 0
        if ($volume.Size -and [int64]$volume.Size -gt 0) {
            $sizeGb = [math]::Round([double]$volume.Size / 1GB, 1)
            $remainingGb = [math]::Round([double]$volume.SizeRemaining / 1GB, 1)
            $freePct = [math]::Round(([double]$volume.SizeRemaining / [double]$volume.Size) * 100, 1)
        }
        $items += [ordered]@{
            drive             = if ($letter) { $letter } else { '(no drive letter)' }
            file_system       = [string]$volume.FileSystem
            health            = [string]$volume.HealthStatus
            operational       = [string]$volume.OperationalStatus
            size_gb           = $sizeGb
            remaining_gb      = $remainingGb
            free_percent      = $freePct
            dedup_enabled     = [bool]$volume.DedupEnabled
        }
    }
    $items
}

$data['bitlocker'] = Invoke-CollectorSection -Area 'bitlocker' -Body {
    $items = @()
    $volumes = @(Get-BitLockerVolume -ErrorAction Stop)
    foreach ($volume in $volumes) {
        $items += [ordered]@{
            mount_point             = [string]$volume.MountPoint
            volume_status           = [string]$volume.VolumeStatus
            protection_status       = [string]$volume.ProtectionStatus
            encryption_percent      = [int]$volume.EncryptionPercentage
            encryption_method       = [string]$volume.EncryptionMethod
            auto_unlock_enabled     = [bool]$volume.AutoUnlockEnabled
            lock_status             = [string]$volume.LockStatus
        }
    }
    $items
}

Write-CollectorResult -Data $data -Scope 'disk' -OutputPath $OutputPath