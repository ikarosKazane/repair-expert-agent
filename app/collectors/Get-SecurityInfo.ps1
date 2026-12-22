param([Parameter(Mandatory = $true)][string]$OutputPath)
. "$PSScriptRoot\_Common.ps1"

$data = [ordered]@{}

$data['defender'] = Invoke-CollectorSection -Area 'defender' -Body {
    $status = Get-MpComputerStatus -ErrorAction Stop
    # Defender uses 4294967295 (unavailable) for some age fields; signed Int32 cannot hold it.
    $sigAge = $null
    $quickAge = $null
    $fullAge = $null
    try { $raw = [int64]$status.AntivirusSignatureAge; if ($raw -ge 0 -and $raw -lt 100000) { $sigAge = [int]$raw } } catch { $sigAge = $null }
    try { $raw = [int64]$status.QuickScanAge; if ($raw -ge 0 -and $raw -lt 100000) { $quickAge = [int]$raw } } catch { $quickAge = $null }
    try { $raw = [int64]$status.FullScanAge; if ($raw -ge 0 -and $raw -lt 100000) { $fullAge = [int]$raw } } catch { $fullAge = $null }
    [ordered]@{
        am_service_enabled              = [bool]$status.AMServiceEnabled
        antivirus_enabled               = [bool]$status.AntivirusEnabled
        real_time_protection_enabled    = [bool]$status.RealTimeProtectionEnabled
        behavior_monitor_enabled        = [bool]$status.BehaviorMonitorEnabled
        ioav_protection_enabled         = [bool]$status.IoavProtectionEnabled
        antispyware_enabled             = [bool]$status.AntispywareEnabled
        antivirus_signature_version     = [string]$status.AntivirusSignatureVersion
        antivirus_signature_last_updated = (Format-Time $status.AntivirusSignatureLastUpdated)
        antivirus_signature_age_days    = $sigAge
        quick_scan_age_days             = $quickAge
        full_scan_age_days              = $fullAge
    }
}

$data['threats'] = Invoke-CollectorSection -Area 'threats' -Body {
    $items = @()
    $detections = @(Get-MpThreatDetection -ErrorAction Stop | Sort-Object InitialDetectionTime -Descending | Select-Object -First 15)
    foreach ($detection in $detections) {
        $items += [ordered]@{
            detected_at     = (Format-Time $detection.InitialDetectionTime)
            threat_id       = [int64]$detection.ThreatID
            action_success  = [bool]$detection.ActionSuccess
            active          = [bool]$detection.IsActive
        }
    }
    $activeCount = $null
    try {
        $activeCount = @(Get-MpThreat -ErrorAction Stop | Where-Object { $_.IsActive }).Count
    } catch { $activeCount = $null }
    [ordered]@{
        recent_detections = $items
        active_threats    = $activeCount
        note              = '不包含被检测文件的路径和内容。'
    }
}

$data['firewall'] = Invoke-CollectorSection -Area 'firewall' -Body {
    $items = @()
    $profiles = @(Get-NetFirewallProfile -ErrorAction Stop)
    foreach ($profile in $profiles) {
        $items += [ordered]@{
            name                    = [string]$profile.Name
            enabled                 = [bool]$profile.Enabled
            default_inbound_action  = [string]$profile.DefaultInboundAction
            default_outbound_action = [string]$profile.DefaultOutboundAction
        }
    }
    $items
}

$data['startup'] = Invoke-CollectorSection -Area 'startup' -Body {
    $items = @()
    $entries = @(Get-CimInstance -ClassName Win32_StartupCommand -ErrorAction Stop)
    foreach ($entry in $entries) {
        if ($items.Count -ge 40) { break }
        $items += [ordered]@{
            name       = (Limit-Text ([string]$entry.Name) 100)
            executable = (Get-ExecutableName ([string]$entry.Command))
            source     = (Limit-Text ([string]$entry.Location) 120)
        }
    }
    $items
}

$data['expiring_certificates'] = Invoke-CollectorSection -Area 'expiring_certificates' -Body {
    $items = @()
    $now = Get-Date
    $certs = @(Get-ChildItem -Path 'Cert:\LocalMachine\My' -ErrorAction Stop)
    foreach ($cert in $certs) {
        $daysLeft = [math]::Floor(($cert.NotAfter - $now).TotalDays)
        if ($daysLeft -gt 30 -or $daysLeft -lt -90) { continue }
        if ($items.Count -ge 15) { break }
        $items += [ordered]@{
            subject    = (Limit-Text ([string]$cert.Subject) 160)
            not_after  = (Format-Time $cert.NotAfter)
            days_left  = [int]$daysLeft
        }
    }
    $items
}

Write-CollectorResult -Data $data -Scope 'security' -OutputPath $OutputPath