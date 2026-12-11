# collect_hardware.ps1 - Unified Windows hardware collection for ProductDNA
$ErrorActionPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'

$cpu = Get-CimInstance Win32_Processor | Select-Object Name,Manufacturer,MaxClockSpeed,CurrentClockSpeed,NumberOfCores,NumberOfLogicalProcessors,LoadPercentage,L2CacheSize,L3CacheSize,SocketDesignation,ProcessorId,Architecture,AddressWidth,VirtualizationFirmwareEnabled
$cpu_reg = (Get-ItemProperty 'HKLM:\HARDWARE\DESCRIPTION\System\CentralProcessor\0').ProcessorNameString

$ram_mods = @(Get-CimInstance Win32_PhysicalMemory | Select-Object DeviceLocator,BankLabel,Capacity,ConfiguredClockSpeed,Speed,Manufacturer,PartNumber,SerialNumber,SMBIOSMemoryType,MemoryType,FormFactor,ConfiguredVoltage)
$ram_array = Get-CimInstance Win32_PhysicalMemoryArray | Select-Object MemoryDevices,MaxCapacity

$disks_log = @(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Select-Object DeviceID,VolumeName,FileSystem,Size,FreeSpace)
$disks_phys = @(Get-CimInstance Win32_DiskDrive | Select-Object Model,Size,SerialNumber,MediaType,InterfaceType,FirmwareRevision,Status,PNPDeviceID)
$disks_smart = @(try {
    Get-PhysicalDisk | ForEach-Object {
        $rel = $_ | Get-StorageReliabilityCounter -ErrorAction SilentlyContinue
        [PSCustomObject]@{
            FriendlyName       = $_.FriendlyName
            SerialNumber       = $_.SerialNumber
            MediaType          = [string]$_.MediaType
            HealthStatus       = [string]$_.HealthStatus
            OperationalStatus  = [string]$_.OperationalStatus
            Size               = $_.Size
            BusType            = [string]$_.BusType
            Temperature        = if ($rel) { $rel.Temperature } else { $null }
            Wear               = if ($rel) { $rel.Wear } else { $null }
            PowerOnHours       = if ($rel) { $rel.PowerOnHours } else { $null }
            ReadErrors         = if ($rel) { $rel.ReadErrorsUncorrected } else { $null }
        }
    }
} catch { @() })

$gpus = @(Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM,AdapterCompatibility,DriverVersion,DriverDate,VideoProcessor,CurrentHorizontalResolution,CurrentVerticalResolution,CurrentRefreshRate,Status,PNPDeviceID)
$gpu_reg = @(Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\00*' | Where-Object { $_.DriverDesc } | Select-Object DriverDesc, @{Name='VRAMBytes';Expression={ $_.'HardwareInformation.qwMemorySize' }})

$board = Get-CimInstance Win32_BaseBoard | Select-Object Manufacturer,Product,SerialNumber,Version
$cs = Get-CimInstance Win32_ComputerSystem | Select-Object Manufacturer,Model,SystemFamily,SystemSKUNumber,TotalPhysicalMemory
$chassis = Get-CimInstance Win32_SystemEnclosure | Select-Object ChassisTypes,Manufacturer,SerialNumber,SMBIOSAssetTag
$bios = Get-CimInstance Win32_BIOS | Select-Object Manufacturer,SMBIOSBIOSVersion,ReleaseDate,SerialNumber,SMBIOSMajorVersion,SMBIOSMinorVersion
$os_wmi = Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,BuildNumber,OSArchitecture,InstallDate,LastBootUpTime
$secure_boot = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\SecureBoot\State').UEFISecureBootEnabled

$batt = Get-CimInstance Win32_Battery | Select-Object DesignCapacity,FullChargeCapacity,CycleCount,EstimatedChargeRemaining,Chemistry,BatteryStatus,Name
$batt_static = try { (Get-WmiObject -Namespace root/WMI -Class BatteryStaticData).DesignedCapacity } catch { $null }
$batt_full = try { (Get-WmiObject -Namespace root/WMI -Class BatteryFullChargedCapacity).FullChargedCapacity } catch { $null }
$batt_cycles = try { (Get-WmiObject -Namespace root/WMI -Class BatteryCycleCount).CycleCount } catch { $null }

$net_phys = @(try {
    Get-NetAdapter -Physical | Select-Object Name,InterfaceDescription,MacAddress,Status,LinkSpeed,MediaType
} catch { @() })

# Active Wi-Fi connections only (State == connected)
$wifi_connected = @(try {
    $wlanLines = @(netsh wlan show interfaces 2>$null)
    $list = @()
    $cur = $null
    foreach ($raw in $wlanLines) {
        $line = [string]$raw
        if ($line -match '^\s*Name\s*:\s*(.+)$') {
            if ($cur -and ($cur['State'] -eq 'connected')) { $list += [PSCustomObject]$cur }
            $cur = [ordered]@{ Name = $matches[1].Trim() }
        } elseif ($cur -and ($line -match '^\s*([^:]+?)\s*:\s*(.*)$')) {
            $k = $matches[1].Trim()
            $v = $matches[2].Trim()
            $cur[$k] = $v
        }
    }
    if ($cur -and ($cur['State'] -eq 'connected')) { $list += [PSCustomObject]$cur }
    $list
} catch { @() })

# Currently connected Bluetooth devices only (DEVPKEY_Device_IsConnected == true on DEV_ entries)
$bt_all = @(try {
    Get-CimInstance Win32_PnPEntity -Filter "PNPClass='Bluetooth'" -ErrorAction SilentlyContinue |
        Select-Object @{Name='FriendlyName';Expression={$_.Name}},Status,@{Name='InstanceId';Expression={$_.DeviceID}},Manufacturer
} catch { @() })

$bt_connected = @(try {
    $seenBt = @{}
    $btDevMap = @{}
    foreach ($dev in $bt_all) {
        if ($dev.InstanceId -match '^(BTHENUM\\DEV_|BTHLE\\DEV_)') {
            $btDevMap[$dev.InstanceId] = $dev
        }
    }
    if ($btDevMap.Count -gt 0) {
        $connProps = @(Get-PnpDeviceProperty -InstanceId @($btDevMap.Keys) -KeyName '{83DA6326-97A6-4088-9453-A1923F573B29} 15' -ErrorAction SilentlyContinue | Where-Object { $_.Data -eq $true })
        $connIds = @($connProps | ForEach-Object { $_.InstanceId })
        $addrById = @{}
        if ($connIds.Count -gt 0) {
            foreach ($ap in @(Get-PnpDeviceProperty -InstanceId $connIds -KeyName '{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 1' -ErrorAction SilentlyContinue)) {
                $addrById[$ap.InstanceId] = $ap.Data
            }
        }
        foreach ($cid in $connIds) {
            $dev = $btDevMap[$cid]
            if (-not $dev) { continue }
            $btAddr = $addrById[$cid]
            $key = if ($btAddr) { [string]$btAddr } else { [string]$dev.FriendlyName }
            if (-not $seenBt.ContainsKey($key)) {
                $seenBt[$key] = $true
                [PSCustomObject]@{
                    FriendlyName = $dev.FriendlyName
                    Manufacturer = $dev.Manufacturer
                    Status       = $dev.Status
                    Address      = $btAddr
                    InstanceId   = $dev.InstanceId
                }
            }
        }
    }
} catch { @() })

$bt_radio = @(try {
    $bt_all | Where-Object { $_.InstanceId -match '^(USB|PCI|ACPI)\\' } | Select-Object -First 3 FriendlyName,Manufacturer,Status,InstanceId
} catch { @() })

$audio = @(try {
    Get-CimInstance Win32_SoundDevice | Select-Object Name,Manufacturer,Status,PNPDeviceID
} catch { @() })

$slots = @(try {
    Get-CimInstance Win32_SystemSlot | Select-Object SlotDesignation,CurrentUsage,Status,MaxDataWidth
} catch { @() })

$ports = @(try {
    Get-CimInstance Win32_PortConnector | Select-Object ExternalReferenceDesignator,InternalReferenceDesignator,ConnectorType,PortType
} catch { @() })

$monitors = @(try {
    $desktop = @(Get-CimInstance Win32_DesktopMonitor | Select-Object Name,MonitorManufacturer,MonitorType,ScreenWidth,ScreenHeight,Status)
    $wmi_ids = @(Get-CimInstance -Namespace root\wmi -ClassName WmiMonitorID -ErrorAction SilentlyContinue)
    if ($wmi_ids.Count -gt 0) {
        $wmi_ids | ForEach-Object -Begin { $idx = 0 } -Process {
            $mName = ([char[]]($_.UserFriendlyName | Where-Object { $_ -gt 0 }) -join '').Trim()
            $mMfg  = ([char[]]($_.ManufacturerName | Where-Object { $_ -gt 0 }) -join '').Trim()
            $mSer  = ([char[]]($_.SerialNumberID | Where-Object { $_ -gt 0 }) -join '').Trim()
            $d = if ($idx -lt $desktop.Count) { $desktop[$idx] } else { $null }
            $idx++
            [PSCustomObject]@{
                Name         = if ($mName) { $mName } elseif ($d) { $d.Name } else { 'Monitor' }
                Manufacturer = if ($mMfg) { $mMfg } elseif ($d) { $d.MonitorManufacturer } else { $null }
                SerialNumber = if ($mSer) { $mSer } else { $null }
                Year         = $_.YearOfManufacture
                Width        = if ($d) { $d.ScreenWidth } else { $null }
                Height       = if ($d) { $d.ScreenHeight } else { $null }
                Status       = if ($d) { $d.Status } else { 'OK' }
            }
        }
    } else {
        $desktop | Where-Object { $_.Name -and $_.Name -ne 'Default Monitor' } | ForEach-Object {
            [PSCustomObject]@{
                Name         = $_.Name
                Manufacturer = $_.MonitorManufacturer
                SerialNumber = $null
                Year         = $null
                Width        = $_.ScreenWidth
                Height       = $_.ScreenHeight
                Status       = $_.Status
            }
        }
    }
} catch { @() })

# Physical hardware peripherals & attached devices (exclude Bluetooth & generic HID bloat)
$peripherals = @(try {
    Get-PnpDevice -PresentOnly -Class USB,Camera,Image,Biometric,AudioEndpoint,Keyboard,Mouse,HIDClass |
        Where-Object {
            $_.FriendlyName -and
            $_.InstanceId -notmatch '^(BTH|BTHENUM|BTHLE|BTHLEDEVICE|SWD\\SYNTHETIC)' -and
            $_.FriendlyName -notmatch 'Root Hub|Host Controller|Generic USB Hub|Composite Device|USB Input Device|vendor-defined device|consumer control device|wireless radio controls|Input Configuration Device|Avrcp Transport'
        } |
        Select-Object -Unique FriendlyName,Class,Manufacturer,Status,InstanceId |
        Select-Object -First 25
} catch { @() })

[PSCustomObject]@{
    cpu            = $cpu
    cpu_reg        = $cpu_reg
    ram_mods       = $ram_mods
    ram_array      = $ram_array
    disks_log      = $disks_log
    disks_phys     = $disks_phys
    disks_smart    = $disks_smart
    gpus           = $gpus
    gpu_reg        = $gpu_reg
    board          = $board
    cs             = $cs
    chassis        = $chassis
    bios           = $bios
    os_wmi         = $os_wmi
    secure_boot    = $secure_boot
    batt           = $batt
    batt_static    = $batt_static
    batt_full      = $batt_full
    batt_cycles    = $batt_cycles
    net_phys       = $net_phys
    wifi_connected = $wifi_connected
    bt_connected   = $bt_connected
    bt_radio       = $bt_radio
    audio          = $audio
    slots          = $slots
    ports          = $ports
    monitors       = $monitors
    peripherals    = $peripherals
} | ConvertTo-Json -Depth 5 -Compress
