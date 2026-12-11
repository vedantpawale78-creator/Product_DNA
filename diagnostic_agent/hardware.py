"""
hardware.py – Hardware and OS snapshot collection for ProductDNA.

Uses unified Windows CIM/WMI/Registry batch querying + psutil + ctypes (TBS/TPM).
Never fabricates fake or placeholder hardware specifications; unavailable
fields are returned cleanly as None or "Unknown".
All storage/memory capacities use binary GiB (1024^3).
"""

from __future__ import annotations

import ctypes
import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any

import psutil


# ──────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────

def _safe(fn, *args, default=None, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception:
        return default


def _clean_str(v: Any, default: str | None = None) -> str | None:
    if v is None:
        return default
    s = str(v).strip()
    if not s or s.lower() in ("to be filled by o.e.m.", "default string", "none"):
        return default
    return s


def _str(v: Any, default: str = "Unknown") -> str:
    cleaned = _clean_str(v, default=None)
    return cleaned if cleaned is not None else default


def _to_int(v: Any) -> int | None:
    if v is None or v == "":
        return None
    try:
        return int(v)
    except Exception:
        return None


def _to_float(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except Exception:
        return None


def _parse_wmi_date(d: Any) -> str | None:
    if not d:
        return None
    s = str(d)
    m = re.search(r"/Date\((\d+)\)/", s)
    if m:
        try:
            return datetime.fromtimestamp(int(m.group(1)) / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        except Exception:
            pass
    m2 = re.match(r"(\d{4})(\d{2})(\d{2})", s)
    if m2:
        return f"{m2.group(1)}-{m2.group(2)}-{m2.group(3)}"
    return s[:10] if len(s) >= 10 else None


def _as_list(val: Any) -> list:
    if val is None:
        return []
    if isinstance(val, list):
        return val
    if isinstance(val, dict):
        return [val]
    return []


# ──────────────────────────────────────────────────────────────
# Fast Batch Windows Hardware Collector
# ──────────────────────────────────────────────────────────────

_WIN_CACHE: dict[str, Any] | None = None
_WIN_CACHE_TIME: float = 0.0
_WIN_FAIL_TIME: float = 0.0
_WIN_CACHE_LOCK = threading.Lock()


def _get_windows_batch_data(max_age_sec: float = 15.0, force_refresh: bool = False) -> dict[str, Any]:
    """
    Run collect_hardware.ps1 to gather Windows hardware data in a single PowerShell call.
    Caches output briefly during a single snapshot collection pass.
    """
    global _WIN_CACHE, _WIN_CACHE_TIME, _WIN_FAIL_TIME
    with _WIN_CACHE_LOCK:
        now = time.time()
        if not force_refresh and _WIN_CACHE is not None and (now - _WIN_CACHE_TIME) < max_age_sec:
            return _WIN_CACHE
        if not force_refresh and _WIN_FAIL_TIME > 0.0 and (now - _WIN_FAIL_TIME) < 10.0:
            return _WIN_CACHE or {}

        if platform.system() != "Windows":
            return {}

        script_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "collect_hardware.ps1")
        if not os.path.exists(script_path):
            return {}

        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script_path],
                capture_output=True,
                text=True,
                timeout=30,
            )
            stdout = (r.stdout or "").strip()
            if r.returncode == 0 and stdout:
                # Guard against stray non-JSON lines before the JSON object
                json_start = stdout.find("{")
                if json_start >= 0:
                    data = json.loads(stdout[json_start:])
                    if isinstance(data, dict):
                        _WIN_CACHE = data
                        _WIN_CACHE_TIME = time.time()
                        _WIN_FAIL_TIME = 0.0
                        return data
        except Exception as e:
            print(f"[hardware] PowerShell batch query warning: {e}", file=sys.stderr)

        _WIN_FAIL_TIME = time.time()
        return _WIN_CACHE or {}


# ──────────────────────────────────────────────────────────────
# OS & System Info
# ──────────────────────────────────────────────────────────────

def collect_os() -> dict[str, Any]:
    uname = platform.uname()
    batch = _get_windows_batch_data()
    os_wmi = batch.get("os_wmi") or {}
    if isinstance(os_wmi, list) and os_wmi:
        os_wmi = os_wmi[0]

    edition = _clean_str(os_wmi.get("Caption"))
    build = _clean_str(os_wmi.get("BuildNumber"))
    display_version = None
    ubr = None

    if platform.system() == "Windows":
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion",
            ) as key:
                if not edition:
                    edition, _ = winreg.QueryValueEx(key, "ProductName")
                try:
                    display_version, _ = winreg.QueryValueEx(key, "DisplayVersion")
                except Exception:
                    pass
                try:
                    cbuild, _ = winreg.QueryValueEx(key, "CurrentBuild")
                    build = build or str(cbuild)
                except Exception:
                    pass
                try:
                    ubr, _ = winreg.QueryValueEx(key, "UBR")
                except Exception:
                    pass
        except Exception:
            pass

    full_build = f"{build}.{ubr}" if build and ubr is not None else build

    return {
        "name": _str(uname.system),
        "version": _clean_str(os_wmi.get("Version")) or uname.version,
        "release": uname.release,
        "architecture": _clean_str(os_wmi.get("OSArchitecture")) or uname.machine,
        "hostname": uname.node,
        "python": sys.version.split(" ")[0],
        "edition": edition or f"{uname.system} {uname.release}".strip(),
        "display_version": display_version,
        "build": display_version or full_build or uname.release,
        "build_number": full_build,
        "install_date": _parse_wmi_date(os_wmi.get("InstallDate")),
    }


# ──────────────────────────────────────────────────────────────
# CPU Info
# ──────────────────────────────────────────────────────────────

def collect_cpu() -> dict[str, Any]:
    batch = _get_windows_batch_data()
    cpu_row = batch.get("cpu") or {}
    if isinstance(cpu_row, list) and cpu_row:
        cpu_row = cpu_row[0]

    model = _clean_str(batch.get("cpu_reg")) or _clean_str(cpu_row.get("Name"))
    if (not model or "Intel64 Family" in model) and platform.system() == "Windows":
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                model = _clean_str(val) or model
        except Exception:
            pass

    if not model:
        model = _clean_str(platform.processor()) or "Unknown"

    freq = _safe(psutil.cpu_freq)
    per_core = _safe(psutil.cpu_percent, interval=0.1, percpu=True, default=None)
    util = _safe(psutil.cpu_percent, interval=0.1, default=None)
    if util is None:
        util = _to_float(cpu_row.get("LoadPercentage"))

    raw_mfg = _clean_str(cpu_row.get("Manufacturer"))
    if raw_mfg and "GenuineIntel" in raw_mfg:
        mfg = "Intel"
    elif raw_mfg and "AuthenticAMD" in raw_mfg:
        mfg = "AMD"
    else:
        mfg = raw_mfg or "Unknown"

    phys_cores = _safe(psutil.cpu_count, logical=False, default=None) or _to_int(cpu_row.get("NumberOfCores"))
    log_cores = _safe(psutil.cpu_count, logical=True, default=None) or _to_int(cpu_row.get("NumberOfLogicalProcessors"))

    max_freq = round(freq.max, 0) if freq and freq.max else _to_int(cpu_row.get("MaxClockSpeed"))
    min_freq = round(freq.min, 0) if freq and freq.min else None
    cur_freq = round(freq.current, 0) if freq and freq.current else _to_int(cpu_row.get("CurrentClockSpeed"))

    return {
        "model": model,
        "manufacturer": mfg,
        "physical_cores": phys_cores,
        "logical_cores": log_cores,
        "max_freq_mhz": max_freq,
        "min_freq_mhz": min_freq,
        "current_freq_mhz": cur_freq,
        "utilization_pct": util,
        "per_core_pct": per_core,
        "temperature_c": None,
        "l2_cache_kb": _to_int(cpu_row.get("L2CacheSize")),
        "l3_cache_kb": _to_int(cpu_row.get("L3CacheSize")),
        "socket": _clean_str(cpu_row.get("SocketDesignation")),
        "processor_id": _clean_str(cpu_row.get("ProcessorId")),
        "address_width_bits": _to_int(cpu_row.get("AddressWidth")),
        "virtualization_enabled": cpu_row.get("VirtualizationFirmwareEnabled"),
    }


# ──────────────────────────────────────────────────────────────
# RAM Info
# ──────────────────────────────────────────────────────────────

_MEM_TYPE = {
    0: "Unknown",
    20: "DDR",
    21: "DDR2",
    22: "DDR2 FB-DIMM",
    24: "DDR3",
    26: "DDR4",
    34: "DDR5",
}
_FORM_FACTOR = {
    0: "Unknown",
    8: "DIMM",
    12: "SODIMM",
    13: "TSOP",
    22: "Chip",
}


def collect_ram() -> list[dict[str, Any]]:
    batch = _get_windows_batch_data()
    vm = _safe(psutil.virtual_memory)
    swap = _safe(psutil.swap_memory)
    GIB = 1024 ** 3

    mods_raw = _as_list(batch.get("ram_mods"))
    ram_array = batch.get("ram_array") or {}
    if isinstance(ram_array, list) and ram_array:
        ram_array = ram_array[0]

    slots_total = _to_int(ram_array.get("MemoryDevices"))
    max_cap_kb = _to_int(ram_array.get("MaxCapacity"))
    max_cap_gb = round(max_cap_kb / (1024 * 1024), 0) if max_cap_kb else None

    total_installed_bytes = 0
    modules = []
    for idx, m in enumerate(mods_raw):
        cap_int = _to_int(m.get("Capacity"))
        if cap_int and cap_int > 0:
            total_installed_bytes += cap_int
            cap_gb: float | None = round(cap_int / GIB, 2)
        else:
            cap_gb = None

        type_code = _to_int(m.get("SMBIOSMemoryType")) or _to_int(m.get("MemoryType")) or 0
        ff_code = _to_int(m.get("FormFactor")) or 0
        speed = _to_int(m.get("ConfiguredClockSpeed")) or _to_int(m.get("Speed"))
        rated_speed = _to_int(m.get("Speed"))
        voltage_mv = _to_int(m.get("ConfiguredVoltage"))
        voltage_v = round(voltage_mv / 1000.0, 2) if voltage_mv else None

        modules.append({
            "locator": _clean_str(m.get("DeviceLocator")) or _clean_str(m.get("BankLabel")) or f"Slot-{idx + 1}",
            "bank_label": _clean_str(m.get("BankLabel")),
            "capacity_gb": cap_gb,
            "speed_mhz": speed,
            "rated_speed_mhz": rated_speed,
            "manufacturer": _clean_str(m.get("Manufacturer")) or "Unknown",
            "part_number": _clean_str(m.get("PartNumber")),
            "serial_number": _clean_str(m.get("SerialNumber")),
            "type": _MEM_TYPE.get(type_code, "Unknown"),
            "form_factor": _FORM_FACTOR.get(ff_code, "Unknown"),
            "configured_voltage_v": voltage_v,
        })

    installed_gb = (
        round(total_installed_bytes / GIB, 1)
        if total_installed_bytes > 0
        else (round(vm.total / GIB, 1) if vm else None)
    )

    slots_used = len(modules) if modules else None
    slots_avail = max(0, slots_total - len(modules)) if slots_total is not None else None

    summary = {
        "total_gb": round(vm.total / GIB, 2) if vm else None,
        "installed_gb": installed_gb,
        "available_gb": round(vm.available / GIB, 2) if vm else None,
        "used_gb": round(vm.used / GIB, 2) if vm else None,
        "percent": vm.percent if vm else None,
        "swap_total_gb": round(swap.total / GIB, 2) if swap else None,
        "swap_used_gb": round(swap.used / GIB, 2) if swap else None,
        "slots_total": slots_total,
        "slots_used": slots_used,
        "slots_available": slots_avail,
        "max_capacity_gb": max_cap_gb,
    }

    return [{"summary": summary, "modules": modules}]


# ──────────────────────────────────────────────────────────────
# Storage Info
# ──────────────────────────────────────────────────────────────

def collect_disks() -> list[dict[str, Any]]:
    batch = _get_windows_batch_data()
    GIB = 1024 ** 3

    disks_log = _as_list(batch.get("disks_log"))
    vol_names: dict[str, str] = {}
    for d in disks_log:
        dev_id = (d.get("DeviceID") or "").upper()
        name = _clean_str(d.get("VolumeName"))
        if dev_id and name:
            vol_names[dev_id] = name
            vol_names[dev_id + "\\"] = name

    partitions = []
    seen = set()
    for part in _safe(psutil.disk_partitions, default=[]):
        mp = part.mountpoint
        if not mp or mp in seen or part.fstype in ("", "cdfs", "udf"):
            continue
        seen.add(mp)
        u = _safe(psutil.disk_usage, mp)
        if not u:
            continue

        vol_name = vol_names.get(part.device.upper()) or vol_names.get(mp.upper())
        partitions.append({
            "device": part.device,
            "mountpoint": mp,
            "volume_name": vol_name,
            "filesystem": part.fstype,
            "total_gb": round(u.total / GIB, 1),
            "used_gb": round(u.used / GIB, 1),
            "free_gb": round(u.free / GIB, 1),
            "percent": round((u.used / u.total) * 100, 1) if u.total > 0 else 0.0,
        })

    phys_raw = _as_list(batch.get("disks_phys"))
    physical = []
    for d in phys_raw:
        sz_int = _to_int(d.get("Size"))
        sz_gb = round(sz_int / GIB, 1) if sz_int and sz_int > 0 else None
        raw_ser = _clean_str(d.get("SerialNumber"))
        serial = raw_ser.replace(" ", "") if raw_ser else None
        physical.append({
            "model": _str(d.get("Model")),
            "size_gb": sz_gb,
            "serial": serial,
            "media_type": _clean_str(d.get("MediaType")),
            "interface": _clean_str(d.get("InterfaceType")),
            "firmware": _clean_str(d.get("FirmwareRevision")),
            "status": _clean_str(d.get("Status")) or "Unknown",
        })

    smart_raw = _as_list(batch.get("disks_smart"))
    smart = []
    for d in smart_raw:
        sz_int = _to_int(d.get("Size"))
        sz_gb = round(sz_int / GIB, 1) if sz_int and sz_int > 0 else None
        smart.append({
            "name": _str(d.get("FriendlyName")),
            "serial": _clean_str(d.get("SerialNumber")),
            "media_type": _clean_str(d.get("MediaType")),
            "health_status": _clean_str(d.get("HealthStatus")) or "Unknown",
            "operational_status": _clean_str(d.get("OperationalStatus")) or "Unknown",
            "size_gb": sz_gb,
            "bus_type": _clean_str(d.get("BusType")),
            "temperature_c": _to_int(d.get("Temperature")),
            "wear_pct": _to_int(d.get("Wear")),
            "power_on_hours": _to_int(d.get("PowerOnHours")),
            "read_errors": _to_int(d.get("ReadErrors")),
        })

    return [{"partitions": partitions, "physical_drives": physical, "smart_drives": smart}]


# ──────────────────────────────────────────────────────────────
# GPU Info
# ──────────────────────────────────────────────────────────────

def _get_nvidia_details() -> dict[str, dict[str, Any]]:
    """Optional NVML lookup for accurate discrete NVIDIA GPU VRAM/temperature."""
    out: dict[str, dict[str, Any]] = {}
    try:
        import pynvml  # type: ignore
        pynvml.nvmlInit()
        count = pynvml.nvmlDeviceGetCount()
        for idx in range(count):
            handle = pynvml.nvmlDeviceGetHandleByIndex(idx)
            name = pynvml.nvmlDeviceGetName(handle)
            if isinstance(name, bytes):
                name = name.decode("utf-8", errors="ignore")
            mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
            temp = None
            try:
                temp = pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)
            except Exception:
                pass
            out[name.strip().lower()] = {
                "vram_gb": round(mem.total / (1024 ** 3), 2),
                "temperature_c": temp,
            }
        pynvml.nvmlShutdown()
    except Exception:
        pass
    return out


def collect_gpus() -> list[dict[str, Any]]:
    batch = _get_windows_batch_data()
    gpu_rows = _as_list(batch.get("gpus"))
    gpu_reg_rows = _as_list(batch.get("gpu_reg"))
    nvml_map = _get_nvidia_details()

    reg_vram_by_name: dict[str, float] = {}
    for gr in gpu_reg_rows:
        desc = _clean_str(gr.get("DriverDesc"))
        vbytes = _to_int(gr.get("VRAMBytes"))
        if desc and vbytes and vbytes > 0:
            reg_vram_by_name[desc.lower()] = round(vbytes / (1024 ** 3), 2)

    gpus = []
    for r in gpu_rows:
        name = _clean_str(r.get("Name"))
        if not name:
            continue

        # 64-bit VRAM priority: NVML -> Registry qwMemorySize -> WMI AdapterRAM (32-bit capped)
        vram_gb = None
        nvml_info = nvml_map.get(name.lower())
        if nvml_info and nvml_info.get("vram_gb"):
            vram_gb = nvml_info["vram_gb"]
        elif name.lower() in reg_vram_by_name:
            vram_gb = reg_vram_by_name[name.lower()]
        else:
            vram_bytes = _to_int(r.get("AdapterRAM"))
            if vram_bytes and vram_bytes > 0:
                vram_gb = round(vram_bytes / (1024 ** 3), 2)

        res_h = _to_int(r.get("CurrentHorizontalResolution"))
        res_v = _to_int(r.get("CurrentVerticalResolution"))
        is_discrete = any(
            x in name.lower()
            for x in ("geforce", "rtx", "gtx", "quadro", "radeon rx", "radeon pro", "arc a", "nvidia")
        )
        gpu_type = "discrete" if is_discrete else "integrated"

        gpus.append({
            "name": name,
            "manufacturer": _clean_str(r.get("AdapterCompatibility")),
            "type": gpu_type,
            "vram_gb": vram_gb,
            "driver_version": _clean_str(r.get("DriverVersion")),
            "driver_date": _parse_wmi_date(r.get("DriverDate")),
            "video_processor": _clean_str(r.get("VideoProcessor")),
            "resolution": f"{res_h}x{res_v}" if res_h and res_v else None,
            "refresh_rate_hz": _to_int(r.get("CurrentRefreshRate")),
            "temperature_c": nvml_info.get("temperature_c") if nvml_info else None,
            "status": _clean_str(r.get("Status")) or "Unknown",
        })

    gpus.sort(key=lambda g: 0 if g["type"] == "discrete" else 1)
    return gpus


# ──────────────────────────────────────────────────────────────
# Motherboard & System Chassis
# ──────────────────────────────────────────────────────────────

def collect_motherboard() -> dict[str, Any]:
    batch = _get_windows_batch_data()
    bb = batch.get("board") or {}
    if isinstance(bb, list) and bb:
        bb = bb[0]
    cs = batch.get("cs") or {}
    if isinstance(cs, list) and cs:
        cs = cs[0]

    mfg = _clean_str(bb.get("Manufacturer")) or _clean_str(cs.get("Manufacturer")) or "Unknown"
    sys_mfg = _clean_str(cs.get("Manufacturer")) or mfg
    product = _clean_str(bb.get("Product")) or "Unknown"
    serial = _clean_str(bb.get("SerialNumber")) or "Unknown"
    model = _clean_str(cs.get("Model"))
    family = _clean_str(cs.get("SystemFamily"))
    sku = _clean_str(cs.get("SystemSKUNumber"))

    if family and model and family.lower() != model.lower():
        sys_model = f"{family} ({model})"
    else:
        sys_model = family or model

    return {
        "manufacturer": mfg,
        "product": product,
        "serial": serial,
        "version": _clean_str(bb.get("Version")),
        "system_manufacturer": sys_mfg,
        "system_model": sys_model,
        "system_family": family,
        "system_sku": sku,
    }


# ──────────────────────────────────────────────────────────────
# BIOS & Firmware Info
# ──────────────────────────────────────────────────────────────

def collect_bios() -> dict[str, Any]:
    batch = _get_windows_batch_data()
    b = batch.get("bios") or {}
    if isinstance(b, list) and b:
        b = b[0]

    major = _to_int(b.get("SMBIOSMajorVersion"))
    minor = _to_int(b.get("SMBIOSMinorVersion"))
    smbios_ver = f"{major}.{minor}" if major is not None and minor is not None else None

    return {
        "manufacturer": _clean_str(b.get("Manufacturer")) or "Unknown",
        "version": _clean_str(b.get("SMBIOSBIOSVersion")) or "Unknown",
        "release_date": _parse_wmi_date(b.get("ReleaseDate")),
        "serial": _clean_str(b.get("SerialNumber")) or "Unknown",
        "smbios_major": major,
        "smbios_minor": minor,
        "smbios_version": smbios_ver,
    }


# ──────────────────────────────────────────────────────────────
# Battery Info
# ──────────────────────────────────────────────────────────────

_BATTERY_CHEMISTRY = {
    1: "Other",
    2: "Unknown",
    3: "Lead Acid",
    4: "Nickel Cadmium",
    5: "Nickel Metal Hydride",
    6: "Lithium-Ion",
    7: "Zinc Air",
    8: "Lithium-Polymer",
}


def collect_battery() -> dict[str, Any]:
    batt = _safe(psutil.sensors_battery)
    if batt is None:
        return {"available": False, "status": "No battery detected"}

    batch = _get_windows_batch_data()
    batt_wmi = batch.get("batt") or {}
    if isinstance(batt_wmi, list) and batt_wmi:
        batt_wmi = batt_wmi[0]

    plugged = bool(batt.power_plugged)
    percent = round(batt.percent, 1) if batt.percent is not None else None

    design = _to_int(batch.get("batt_static")) or _to_int(batt_wmi.get("DesignCapacity"))
    full = _to_int(batch.get("batt_full")) or _to_int(batt_wmi.get("FullChargeCapacity"))
    cycles = _to_int(batch.get("batt_cycles")) or _to_int(batt_wmi.get("CycleCount"))

    health = None
    if design and full and design > 0:
        health = round(min(100.0, (full / design) * 100.0), 1)

    time_str = None
    if plugged:
        if percent is not None and percent >= 98:
            status_str = "Fully Charged (Plugged in)"
        else:
            status_str = "Charging (AC Connected)"
    else:
        status_str = "Discharging (On Battery)"
        if batt.secsleft and batt.secsleft > 0 and batt.secsleft != psutil.POWER_TIME_UNLIMITED:
            hrs = batt.secsleft // 3600
            mins = (batt.secsleft % 3600) // 60
            time_str = f"~{hrs}h {mins}m remaining"

    chem_code = _to_int(batt_wmi.get("Chemistry"))
    chemistry = _BATTERY_CHEMISTRY.get(chem_code, "Lithium-Ion") if chem_code else None

    return {
        "available": True,
        "percent": percent,
        "plugged": plugged,
        "health_pct": health,
        "design_capacity_mwh": design,
        "full_charge_capacity_mwh": full,
        "cycle_count": cycles,
        "status": status_str,
        "time_remaining_str": time_str,
        "chemistry": chemistry,
        "manufacturer": _clean_str(batt_wmi.get("Name")),
    }


# ──────────────────────────────────────────────────────────────
# Network Adapters
# ──────────────────────────────────────────────────────────────

def collect_network() -> dict[str, Any]:
    batch = _get_windows_batch_data()
    phys_rows = _as_list(batch.get("net_phys"))
    phys_by_name: dict[str, dict[str, Any]] = {}
    for p in phys_rows:
        n = _clean_str(p.get("Name"))
        if n:
            phys_by_name[n.lower()] = p

    addrs = _safe(psutil.net_if_addrs, default={}) or {}
    stats = _safe(psutil.net_if_stats, default={}) or {}
    adapters = []
    for name, addr_list in addrs.items():
        st = stats.get(name)
        ipv4 = next((a.address for a in addr_list if a.family.name == "AF_INET"), None)
        mac = next((a.address for a in addr_list if a.family.name in ("AF_LINK", "AF_PACKET")), None)
        if not mac or mac.replace(":", "").replace("-", "") in ("", "000000000000"):
            continue
        phys = phys_by_name.get(name.lower())
        adapters.append({
            "name": name,
            "description": _clean_str(phys.get("InterfaceDescription")) if phys else None,
            "media_type": _clean_str(phys.get("MediaType")) if phys else None,
            "physical": phys is not None,
            "ipv4": ipv4,
            "mac": mac,
            "speed_mb": st.speed if st else None,
            "is_up": st.isup if st else None,
        })

    # Put physical adapters first
    adapters.sort(key=lambda a: (0 if a["physical"] else 1, a["name"]))

    io = _safe(psutil.net_io_counters)
    return {
        "adapters": adapters,
        "bytes_sent_gb": round(io.bytes_sent / (1024 ** 3), 2) if io else None,
        "bytes_recv_gb": round(io.bytes_recv / (1024 ** 3), 2) if io else None,
    }


# ──────────────────────────────────────────────────────────────
# Monitors & Connected Peripherals
# ──────────────────────────────────────────────────────────────

def collect_monitors() -> list[dict[str, Any]]:
    batch = _get_windows_batch_data()
    rows = _as_list(batch.get("monitors"))
    monitors = []
    for r in rows:
        name = _clean_str(r.get("Name"))
        if not name:
            continue
        w = _to_int(r.get("Width"))
        h = _to_int(r.get("Height"))
        monitors.append({
            "name": name,
            "manufacturer": _clean_str(r.get("Manufacturer")),
            "serial_number": _clean_str(r.get("SerialNumber")),
            "year": _to_int(r.get("Year")),
            "resolution": f"{w}x{h}" if w and h else None,
            "status": _clean_str(r.get("Status")) or "OK",
        })
    return monitors


def collect_peripherals() -> list[dict[str, Any]]:
    batch = _get_windows_batch_data()
    rows = _as_list(batch.get("peripherals"))
    peripherals = []
    seen: set[tuple[str, str]] = set()
    for r in rows:
        name = _clean_str(r.get("FriendlyName"))
        cls = _clean_str(r.get("Class")) or "Device"
        if not name:
            continue
        key = (name.lower(), cls.lower())
        if key in seen:
            continue
        seen.add(key)
        peripherals.append({
            "name": name,
            "category": cls,
            "manufacturer": _clean_str(r.get("Manufacturer")),
            "status": _clean_str(r.get("Status")) or "OK",
            "instance_id": _clean_str(r.get("InstanceId")),
        })
    return peripherals


# ──────────────────────────────────────────────────────────────
# TPM & Security Hardware
# ──────────────────────────────────────────────────────────────

class _TBS_DEVICE_INFO(ctypes.Structure):
    _fields_ = [
        ("structVersion", ctypes.c_uint32),
        ("tpmVersion", ctypes.c_uint32),
        ("tpmInterfaceType", ctypes.c_uint32),
        ("tpmImpRevision", ctypes.c_uint32),
    ]


_TPM_VERSIONS = {1: "1.2", 2: "2.0"}
_TPM_IFACES = {1: "MMIO", 2: "LPC", 3: "CRB", 4: "SPB", 5: "ACPI"}


def collect_security() -> dict[str, Any]:
    batch = _get_windows_batch_data()
    sb_raw = batch.get("secure_boot")
    secure_boot: bool | None = None
    if sb_raw is not None:
        secure_boot = bool(int(sb_raw))

    tpm_present: bool | None = None
    tpm_version: str | None = None
    tpm_interface: str | None = None

    if platform.system() == "Windows":
        try:
            tbs = ctypes.windll.LoadLibrary("tbs.dll")
            info = _TBS_DEVICE_INFO()
            rc = tbs.Tbsi_GetDeviceInfo(ctypes.sizeof(info), ctypes.byref(info))
            if rc == 0:
                tpm_present = True
                tpm_version = _TPM_VERSIONS.get(info.tpmVersion, str(info.tpmVersion))
                tpm_interface = _TPM_IFACES.get(info.tpmInterfaceType, str(info.tpmInterfaceType))
            else:
                tpm_present = False
        except Exception:
            pass

    return {
        "tpm_present": tpm_present,
        "tpm_version": tpm_version,
        "tpm_interface": tpm_interface,
        "secure_boot_enabled": secure_boot,
    }


# ──────────────────────────────────────────────────────────────
# System Uptime
# ──────────────────────────────────────────────────────────────

def collect_uptime() -> dict[str, Any]:
    boot = _safe(psutil.boot_time)
    if not boot:
        return {}
    boot_dt = datetime.fromtimestamp(boot)
    delta = datetime.now() - boot_dt
    h, rem = divmod(int(delta.total_seconds()), 3600)
    m = rem // 60
    return {
        "boot_time": boot_dt.strftime("%Y-%m-%d %H:%M"),
        "uptime_hours": round(delta.total_seconds() / 3600, 1),
        "uptime_str": f"{h}h {m}m",
    }


_CHASSIS_TYPES = {
    3: "Desktop",
    4: "Low Profile Desktop",
    6: "Mini Tower",
    7: "Tower",
    8: "Portable",
    9: "Laptop",
    10: "Notebook",
    11: "Hand Held",
    14: "Sub Notebook",
    30: "Tablet",
    31: "Convertible",
    32: "Detachable",
}


def collect_chassis() -> dict[str, Any]:
    batch = _get_windows_batch_data()
    ch = batch.get("chassis") or {}
    if isinstance(ch, list) and ch:
        ch = ch[0]
    raw_types = _as_list(ch.get("ChassisTypes"))
    code = _to_int(raw_types[0]) if raw_types else None
    ctype = _CHASSIS_TYPES.get(code, f"Type {code}" if code is not None else "Unknown")
    return {
        "chassis_type": ctype,
        "manufacturer": _clean_str(ch.get("Manufacturer")),
        "serial": _clean_str(ch.get("SerialNumber")),
        "asset_tag": _clean_str(ch.get("SMBIOSAssetTag")),
    }


# ──────────────────────────────────────────────────────────────
# Active Wireless (Connected Only) & Physical Hardware Connections
# ──────────────────────────────────────────────────────────────

def collect_connections(network_adapters: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Collect ONLY currently connected Wi-Fi networks, ONLY currently connected
    Bluetooth devices, plus physical hardware connections (wired links, slots, ports).
    """
    batch = _get_windows_batch_data()
    adapter_by_name = {a["name"].lower(): a for a in network_adapters if a.get("name")}

    wifi_connections: list[dict[str, Any]] = []
    for w in _as_list(batch.get("wifi_connected")):
        iface_name = _clean_str(w.get("Name")) or "Wi-Fi"
        nic = adapter_by_name.get(iface_name.lower())
        sig_raw = _clean_str(w.get("Signal")) or ""
        sig_match = re.search(r"(\d+)", sig_raw)
        wifi_connections.append({
            "interface_name": iface_name,
            "adapter": _clean_str(w.get("Description")) or (nic.get("description") if nic else None),
            "ssid": _clean_str(w.get("SSID")),
            "bssid": _clean_str(w.get("AP BSSID")),
            "band": _clean_str(w.get("Band")),
            "channel": _clean_str(w.get("Channel")),
            "radio_type": _clean_str(w.get("Radio type")),
            "authentication": _clean_str(w.get("Authentication")),
            "signal_pct": int(sig_match.group(1)) if sig_match else None,
            "rx_mbps": _to_int(w.get("Receive rate (Mbps)")),
            "tx_mbps": _to_int(w.get("Transmit rate (Mbps)")),
            "mac": _clean_str(w.get("Physical address")) or (nic.get("mac") if nic else None),
            "ipv4": nic.get("ipv4") if nic else None,
            "state": "connected",
        })

    bluetooth_connections: list[dict[str, Any]] = []
    for b in _as_list(batch.get("bt_connected")):
        name = _clean_str(b.get("FriendlyName"))
        if not name:
            continue
        bluetooth_connections.append({
            "name": name,
            "manufacturer": _clean_str(b.get("Manufacturer")),
            "address": _clean_str(b.get("Address")),
            "status": _clean_str(b.get("Status")) or "OK",
            "instance_id": _clean_str(b.get("InstanceId")),
            "connected": True,
        })

    bluetooth_radios: list[dict[str, Any]] = []
    for br in _as_list(batch.get("bt_radio")):
        name = _clean_str(br.get("FriendlyName"))
        if name:
            bluetooth_radios.append({
                "name": name,
                "manufacturer": _clean_str(br.get("Manufacturer")),
                "status": _clean_str(br.get("Status")) or "OK",
            })

    wired_connections = [
        {
            "name": a.get("name"),
            "description": a.get("description"),
            "media_type": a.get("media_type"),
            "ipv4": a.get("ipv4"),
            "mac": a.get("mac"),
            "speed_mb": a.get("speed_mb"),
        }
        for a in network_adapters
        if a.get("physical") and a.get("is_up") and "wi-fi" not in (a.get("name") or "").lower()
    ]

    return {
        "wifi": wifi_connections,
        "bluetooth": bluetooth_connections,
        "bluetooth_radios": bluetooth_radios,
        "wired": wired_connections,
    }


def collect_audio_devices() -> list[dict[str, Any]]:
    batch = _get_windows_batch_data()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for a in _as_list(batch.get("audio")):
        name = _clean_str(a.get("Name"))
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        pnp = (_clean_str(a.get("PNPDeviceID")) or "").upper()
        is_virtual = pnp.startswith("SWD\\") or "VAD" in name.upper() or "MIRROR" in name.upper()
        out.append({
            "name": name,
            "manufacturer": _clean_str(a.get("Manufacturer")),
            "status": _clean_str(a.get("Status")) or "OK",
            "kind": "Virtual" if is_virtual else "Hardware",
        })
    out.sort(key=lambda x: (0 if x["kind"] == "Hardware" else 1, x["name"]))
    return out


_SLOT_USAGE = {1: "Other", 2: "Unknown", 3: "Available", 4: "In Use"}


def collect_expansion_and_ports() -> dict[str, Any]:
    batch = _get_windows_batch_data()
    slots: list[dict[str, Any]] = []
    for s in _as_list(batch.get("slots")):
        desig = _clean_str(s.get("SlotDesignation"))
        if not desig:
            continue
        usage_code = _to_int(s.get("CurrentUsage"))
        slots.append({
            "designation": desig,
            "usage": _SLOT_USAGE.get(usage_code, "Unknown") if usage_code is not None else "Unknown",
            "status": _clean_str(s.get("Status")) or "OK",
        })

    port_counts: dict[str, int] = {}
    for p in _as_list(batch.get("ports")):
        ext = _clean_str(p.get("ExternalReferenceDesignator")) or _clean_str(p.get("InternalReferenceDesignator"))
        if not ext:
            continue
        low = ext.lower()
        # Skip legacy SMBIOS placeholder entries that don't represent real modern ports
        if any(x in low for x in ("floppy", "ide", "crt", "com 1")):
            continue
        port_counts[ext] = port_counts.get(ext, 0) + 1

    ports = [{"name": k, "count": v} for k, v in port_counts.items()]
    return {"slots": slots, "ports": ports}


# ──────────────────────────────────────────────────────────────
# Full Snapshot
# ──────────────────────────────────────────────────────────────

def collect_snapshot(force_refresh: bool = True, max_age_sec: float = 15.0) -> dict[str, Any]:
    # Warm the batch cache once per snapshot call
    _get_windows_batch_data(max_age_sec=max_age_sec, force_refresh=force_refresh)

    gpus = collect_gpus()
    network = collect_network()
    connections = collect_connections(network["adapters"])
    expansion = collect_expansion_and_ports()

    return {
        "os": collect_os(),
        "cpu": collect_cpu(),
        "ram": collect_ram(),
        "disks": collect_disks(),
        "gpu": gpus[0] if gpus else {"name": "Unknown", "type": "unknown", "vram_gb": None},
        "gpus": gpus,
        "motherboard": collect_motherboard(),
        "chassis": collect_chassis(),
        "bios": collect_bios(),
        "battery": collect_battery(),
        "audio_devices": collect_audio_devices(),
        "monitors": collect_monitors(),
        "peripherals": collect_peripherals(),
        "security": collect_security(),
        "cpu_temperature_c": None,
        "network_adapters": network["adapters"],
        "wifi_connections": connections["wifi"],
        "bluetooth_connections": connections["bluetooth"],
        "bluetooth_radios": connections["bluetooth_radios"],
        "wired_connections": connections["wired"],
        "expansion_slots": expansion["slots"],
        "ports": expansion["ports"],
        "network_io": {
            "bytes_sent_gb": network["bytes_sent_gb"],
            "bytes_recv_gb": network["bytes_recv_gb"],
        },
        "uptime": collect_uptime(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


if __name__ == "__main__":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    snap = collect_snapshot()
    print(json.dumps(snap, indent=2, default=str))
