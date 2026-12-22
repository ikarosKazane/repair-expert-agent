param([Parameter(Mandatory = $true)][string]$OutputPath)
. "$PSScriptRoot\_Common.ps1"

$data = [ordered]@{}

$data['printers'] = Invoke-CollectorSection -Area 'printers' -Body {
    $items = @()
    $printers = @(Get-CimInstance -ClassName Win32_Printer -ErrorAction Stop)
    foreach ($printer in $printers) {
        if ($items.Count -ge 20) { break }
        $items += [ordered]@{
            name           = (Limit-Text ([string]$printer.Name) 120)
            driver         = (Limit-Text ([string]$printer.DriverName) 120)
            port           = (Limit-Text ([string]$printer.PortName) 80)
            status         = [string]$printer.PrinterStatus
            default        = [bool]$printer.Default
            shared         = [bool]$printer.Shared
            work_offline   = [bool]$printer.WorkOffline
        }
    }
    $items
}

$data['print_environment'] = Invoke-CollectorSection -Area 'print_environment' -Body {
    $spooler = Get-Service -Name 'Spooler' -ErrorAction SilentlyContinue
    $spoolDir = Join-Path $env:SystemRoot 'System32\spool\PRINTERS'
    $queueFiles = $null
    try {
        $queueFiles = @(Get-ChildItem -LiteralPath $spoolDir -File -ErrorAction Stop).Count
    } catch {
        $queueFiles = $null
    }
    $defaultPrinter = $null
    try {
        $default = Get-CimInstance -ClassName Win32_Printer -Filter 'Default=TRUE' -ErrorAction Stop | Select-Object -First 1
        if ($null -ne $default) { $defaultPrinter = (Limit-Text ([string]$default.Name) 120) }
    } catch { $defaultPrinter = $null }

    [ordered]@{
        spooler_status      = if ($null -ne $spooler) { [string]$spooler.Status } else { 'missing' }
        spooler_start_type  = if ($null -ne $spooler) { [string]$spooler.StartType } else { 'missing' }
        default_printer     = $defaultPrinter
        spool_queue_files   = $queueFiles
        spool_queue_readable = ($null -ne $queueFiles)
    }
}

$data['problem_devices'] = Invoke-CollectorSection -Area 'problem_devices' -Body {
    $items = @()
    $devices = @(Get-PnpDevice -PresentOnly -ErrorAction Stop | Where-Object { [string]$_.Status -ne 'OK' } | Select-Object -First 30)
    foreach ($device in $devices) {
        $problemCode = $null
        try {
            $prop = Get-PnpDeviceProperty -InstanceId $device.InstanceId -KeyName 'DEVPKEY_Device_ProblemCode' -ErrorAction Stop
            if ($null -ne $prop.Data) { $problemCode = [int]$prop.Data }
        } catch { $problemCode = $null }
        $items += [ordered]@{
            class        = [string]$device.Class
            name         = (Limit-Text ([string]$device.FriendlyName) 120)
            status       = [string]$device.Status
            problem_code = $problemCode
        }
    }
    $items
}

$data['sound_devices'] = Invoke-CollectorSection -Area 'sound_devices' -Body {
    $items = @()
    $devices = @(Get-CimInstance -ClassName Win32_SoundDevice -ErrorAction Stop | Select-Object -First 20)
    foreach ($device in $devices) {
        $items += [ordered]@{
            name       = (Limit-Text ([string]$device.Name) 120)
            status     = [string]$device.Status
            error_code = [int]$device.ConfigManagerErrorCode
        }
    }
    $items
}

$data['bluetooth_devices'] = Invoke-CollectorSection -Area 'bluetooth_devices' -Body {
    $items = @()
    try {
        $devices = @(Get-PnpDevice -Class Bluetooth -PresentOnly -ErrorAction Stop | Select-Object -First 30)
        foreach ($device in $devices) {
            $items += [ordered]@{
                name   = (Limit-Text ([string]$device.FriendlyName) 120)
                status = [string]$device.Status
            }
        }
    } catch {
        $items = @()
    }
    $items
}

$data['usb_host_controllers'] = Invoke-CollectorSection -Area 'usb_host_controllers' -Body {
    $items = @()
    $controllers = @(Get-CimInstance -ClassName Win32_USBController -ErrorAction Stop | Select-Object -First 15)
    foreach ($controller in $controllers) {
        $items += [ordered]@{
            name       = (Limit-Text ([string]$controller.Name) 140)
            status     = [string]$controller.Status
            error_code = [int]$controller.ConfigManagerErrorCode
        }
    }
    $items
}

Write-CollectorResult -Data $data -Scope 'devices' -OutputPath $OutputPath