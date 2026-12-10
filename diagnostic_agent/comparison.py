"""
comparison.py – Deterministic hardware change detection & component verification.

Compares a current hardware snapshot against the manufacturer's original
baseline and produces:
  1. Structured Flag dicts for additions, removals, replacements, modifications,
     and persistent health/security degradations.
  2. Per-component verification outcomes ('verified', 'modified', 'added',
     'removed', 'degraded', or 'unverifiable' when identifiers are missing).

Never claims a component is verified when its identity cannot be matched.
Ignores volatile telemetry (CPU usage, temperature, free RAM, free disk,
battery charge %, AC plugged state, network IPv4/traffic, uptime, timestamps).
"""

from __future__ import annotations

from typing import Any

from config import BATTERY_HEALTH_WARN_THRESHOLD

Flag = dict  # {type, change_kind, component, severity, message, baseline_value, current_value}


def _flag(
    component: str,
    severity: str,
    message: str,
    baseline_val: Any = None,
    current_val: Any = None,
    flag_type: str = "hardware_change",
    change_kind: str = "modified",
) -> Flag:
    f: Flag = {
        "type": flag_type,
        "change_kind": change_kind,
        "component": component,
        "severity": severity,
        "message": message,
    }
    if baseline_val is not None:
        f["baseline_value"] = str(baseline_val)
    if current_val is not None:
        f["current_value"] = str(current_val)
    return f


def _is_meaningful(val: Any) -> bool:
    if val is None:
        return False
    s = str(val).strip().lower()
    return s not in ("", "unknown", "to be filled by o.e.m.", "none", "default string")


# ──────────────────────────────────────────────────────────────
# Component Comparisons
# ──────────────────────────────────────────────────────────────

def _compare_cpu(base: dict, curr: dict) -> tuple[list[Flag], dict[str, str]]:
    flags: list[Flag] = []
    bm = (base.get("model") or "").strip()
    cm = (curr.get("model") or "").strip()

    if not _is_meaningful(bm) or not _is_meaningful(cm):
        return flags, {"component": "cpu", "status": "unverifiable", "detail": "CPU model identifier unavailable."}

    if bm.lower() != cm.lower():
        flags.append(_flag(
            "cpu", "critical",
            f"CPU replaced: '{bm}' → '{cm}'.",
            bm, cm, change_kind="replaced",
        ))
        return flags, {"component": "cpu", "status": "modified", "detail": f"Expected {bm}, detected {cm}."}

    b_cores = base.get("physical_cores")
    c_cores = curr.get("physical_cores")
    if b_cores and c_cores and b_cores != c_cores:
        flags.append(_flag(
            "cpu", "warning",
            f"CPU physical core count changed ({b_cores} → {c_cores}).",
            b_cores, c_cores, change_kind="modified",
        ))
        return flags, {"component": "cpu", "status": "modified", "detail": f"Core count changed ({b_cores} → {c_cores})."}

    return flags, {"component": "cpu", "status": "verified", "detail": cm}


def _module_sig(m: dict) -> str:
    part = (m.get("part_number") or "").strip()
    ser = (m.get("serial_number") or "").strip()
    cap = m.get("capacity_gb")
    mfg = (m.get("manufacturer") or "").strip()
    return f"{cap}GB {mfg} {part} ({ser})".strip()


def _compare_ram(base_list: list, curr_list: list) -> tuple[list[Flag], dict[str, str]]:
    flags: list[Flag] = []
    b_sum = base_list[0].get("summary", {}) if base_list else {}
    c_sum = curr_list[0].get("summary", {}) if curr_list else {}

    base_total = b_sum.get("installed_gb") or b_sum.get("total_gb")
    curr_total = c_sum.get("installed_gb") or c_sum.get("total_gb")

    if base_total is None or curr_total is None:
        return flags, {"component": "ram", "status": "unverifiable", "detail": "RAM capacity unavailable."}

    if abs(base_total - curr_total) > 0.5:
        kind = "added" if curr_total > base_total else "removed"
        flags.append(_flag(
            "ram", "warning",
            f"Installed RAM capacity changed from {base_total} GB to {curr_total} GB.",
            f"{base_total} GB", f"{curr_total} GB",
            change_kind=kind,
        ))

    bm = base_list[0].get("modules", []) if base_list else []
    cm = curr_list[0].get("modules", []) if curr_list else []
    if bm and cm:
        base_by_loc = {(m.get("locator") or f"Slot-{i}"): m for i, m in enumerate(bm)}
        curr_by_loc = {(m.get("locator") or f"Slot-{i}"): m for i, m in enumerate(cm)}

        for loc in sorted(set(base_by_loc) | set(curr_by_loc)):
            bmod = base_by_loc.get(loc)
            cmod = curr_by_loc.get(loc)
            if bmod and not cmod:
                flags.append(_flag(
                    "ram", "warning",
                    f"RAM module removed from {loc} ({_module_sig(bmod)}).",
                    _module_sig(bmod), "Empty",
                    change_kind="removed",
                ))
            elif cmod and not bmod:
                flags.append(_flag(
                    "ram", "warning",
                    f"New RAM module added in {loc} ({_module_sig(cmod)}).",
                    "Empty", _module_sig(cmod),
                    change_kind="added",
                ))
            elif bmod and cmod:
                b_ser = (bmod.get("serial_number") or "").strip()
                c_ser = (cmod.get("serial_number") or "").strip()
                b_part = (bmod.get("part_number") or "").strip()
                c_part = (cmod.get("part_number") or "").strip()
                b_cap = bmod.get("capacity_gb")
                c_cap = cmod.get("capacity_gb")

                changed = (
                    (_is_meaningful(b_ser) and _is_meaningful(c_ser) and b_ser != c_ser)
                    or (_is_meaningful(b_part) and _is_meaningful(c_part) and b_part != c_part)
                    or (b_cap is not None and c_cap is not None and abs(b_cap - c_cap) > 0.2)
                )
                if changed:
                    flags.append(_flag(
                        "ram", "warning",
                        f"RAM module replaced in {loc}.",
                        _module_sig(bmod), _module_sig(cmod),
                        change_kind="replaced",
                    ))

    if flags:
        return flags, {"component": "ram", "status": flags[0]["change_kind"], "detail": flags[0]["message"]}
    return flags, {"component": "ram", "status": "verified", "detail": f"{curr_total} GB"}


def _drive_key(d: dict) -> str:
    ser = (d.get("serial") or "").strip()
    if _is_meaningful(ser):
        return f"serial:{ser.lower()}"
    model = (d.get("model") or "").strip().lower()
    size = d.get("size_gb")
    return f"model:{model}:{size}"


def _drive_label(d: dict) -> str:
    model = d.get("model") or "Unknown Drive"
    size = d.get("size_gb")
    ser = d.get("serial")
    parts = [model]
    if size:
        parts.append(f"{size} GB")
    if _is_meaningful(ser):
        parts.append(f"S/N {ser}")
    return " · ".join(parts)


def _compare_disks(base_list: list, curr_list: list) -> tuple[list[Flag], dict[str, str]]:
    flags: list[Flag] = []
    b_phys = base_list[0].get("physical_drives", []) if base_list else []
    c_phys = curr_list[0].get("physical_drives", []) if curr_list else []

    if not b_phys and not c_phys:
        return flags, {"component": "storage", "status": "unverifiable", "detail": "Physical storage identifiers unavailable."}

    b_map = {_drive_key(d): d for d in b_phys}
    c_map = {_drive_key(d): d for d in c_phys}

    removed_keys = [k for k in b_map if k not in c_map]
    added_keys = [k for k in c_map if k not in b_map]

    if removed_keys and added_keys and len(removed_keys) == len(added_keys) == 1:
        flags.append(_flag(
            "storage", "warning",
            f"Storage drive replaced: '{_drive_label(b_map[removed_keys[0]])}' → '{_drive_label(c_map[added_keys[0]])}'.",
            _drive_label(b_map[removed_keys[0]]),
            _drive_label(c_map[added_keys[0]]),
            change_kind="replaced",
        ))
    else:
        for k in removed_keys:
            flags.append(_flag(
                "storage", "warning",
                f"Storage drive removed: {_drive_label(b_map[k])}.",
                _drive_label(b_map[k]), "Removed",
                change_kind="removed",
            ))
        for k in added_keys:
            flags.append(_flag(
                "storage", "warning",
                f"Storage drive added: {_drive_label(c_map[k])}.",
                "None", _drive_label(c_map[k]),
                change_kind="added",
            ))

    c_smart = curr_list[0].get("smart_drives", []) if curr_list else []
    for s in c_smart:
        hs = (s.get("health_status") or "").strip()
        if hs and hs.lower() not in ("healthy", "ok", "unknown"):
            flags.append(_flag(
                "storage", "critical",
                f"Drive '{s.get('name', 'Disk')}' SMART health reported '{hs}'.",
                "Healthy", hs,
                flag_type="storage_health",
                change_kind="degraded",
            ))

    if flags:
        return flags, {"component": "storage", "status": flags[0]["change_kind"], "detail": flags[0]["message"]}
    if not b_phys or not c_phys:
        return flags, {"component": "storage", "status": "unverifiable", "detail": "Drive list incomplete."}
    return flags, {"component": "storage", "status": "verified", "detail": ", ".join(d.get("model") or "Drive" for d in c_phys)}


def _gpu_list(snapshot: dict) -> list[dict]:
    gpus = snapshot.get("gpus")
    if isinstance(gpus, list) and gpus:
        return [g for g in gpus if _is_meaningful(g.get("name"))]
    g = snapshot.get("gpu")
    if isinstance(g, dict) and _is_meaningful(g.get("name")):
        return [g]
    return []


def _compare_gpus(base_snap: dict, curr_snap: dict) -> tuple[list[Flag], dict[str, str]]:
    flags: list[Flag] = []
    b_gpus = _gpu_list(base_snap)
    c_gpus = _gpu_list(curr_snap)
    if not b_gpus or not c_gpus:
        return flags, {"component": "gpu", "status": "unverifiable", "detail": "GPU details unavailable."}

    b_names = {g["name"].strip().lower(): g["name"].strip() for g in b_gpus}
    c_names = {g["name"].strip().lower(): g["name"].strip() for g in c_gpus}

    removed = [v for k, v in b_names.items() if k not in c_names]
    added = [v for k, v in c_names.items() if k not in b_names]

    if len(removed) == 1 and len(added) == 1:
        flags.append(_flag(
            "gpu", "critical",
            f"GPU replaced: '{removed[0]}' → '{added[0]}'.",
            removed[0], added[0],
            change_kind="replaced",
        ))
    else:
        for r in removed:
            flags.append(_flag(
                "gpu", "critical",
                f"GPU removed: '{r}'.",
                r, "Removed",
                change_kind="removed",
            ))
        for a in added:
            flags.append(_flag(
                "gpu", "critical",
                f"GPU added: '{a}'.",
                "None", a,
                change_kind="added",
            ))

    if flags:
        return flags, {"component": "gpu", "status": flags[0]["change_kind"], "detail": flags[0]["message"]}
    return flags, {"component": "gpu", "status": "verified", "detail": ", ".join(c_names.values())}


def _compare_motherboard(base: dict, curr: dict) -> tuple[list[Flag], dict[str, str]]:
    flags: list[Flag] = []
    bs = (base.get("serial") or "").strip()
    cs = (curr.get("serial") or "").strip()
    bp = (base.get("product") or "").strip()
    cp = (curr.get("product") or "").strip()

    has_serial_pair = _is_meaningful(bs) and _is_meaningful(cs)
    has_prod_pair = _is_meaningful(bp) and _is_meaningful(cp)

    if not has_serial_pair and not has_prod_pair:
        return flags, {"component": "motherboard", "status": "unverifiable", "detail": "Motherboard identifiers unavailable."}

    if has_serial_pair and bs != cs:
        flags.append(_flag(
            "motherboard", "critical",
            "Motherboard serial number changed – possible board replacement.",
            bs, cs, change_kind="replaced",
        ))

    if has_prod_pair and bp.lower() != cp.lower():
        flags.append(_flag(
            "motherboard", "critical",
            f"Motherboard model changed from '{bp}' to '{cp}'.",
            bp, cp, change_kind="replaced",
        ))

    if flags:
        return flags, {"component": "motherboard", "status": "modified", "detail": flags[0]["message"]}
    return flags, {"component": "motherboard", "status": "verified", "detail": cp or cs}


def _compare_bios(base: dict, curr: dict) -> tuple[list[Flag], dict[str, str]]:
    flags: list[Flag] = []
    bm = (base.get("manufacturer") or "").strip()
    cm = (curr.get("manufacturer") or "").strip()
    bv = (base.get("version") or "").strip()
    cv = (curr.get("version") or "").strip()

    if not _is_meaningful(bv) or not _is_meaningful(cv):
        return flags, {"component": "bios", "status": "unverifiable", "detail": "BIOS version unavailable."}

    if _is_meaningful(bm) and _is_meaningful(cm) and bm.lower() != cm.lower():
        flags.append(_flag(
            "bios", "critical",
            f"BIOS manufacturer changed ('{bm}' → '{cm}').",
            bm, cm, change_kind="replaced",
        ))

    bs = (base.get("serial") or "").strip()
    cs = (curr.get("serial") or "").strip()
    if _is_meaningful(bs) and _is_meaningful(cs) and bs != cs:
        flags.append(_flag(
            "bios", "warning",
            "BIOS serial number changed.",
            bs, cs, change_kind="modified",
        ))

    if bv != cv:
        flags.append(_flag(
            "bios", "info",
            f"BIOS firmware updated ({bv} → {cv}).",
            bv, cv,
            flag_type="firmware_update",
            change_kind="modified",
        ))

    if any(f["severity"] != "info" for f in flags):
        return flags, {"component": "bios", "status": "modified", "detail": flags[0]["message"]}
    return flags, {"component": "bios", "status": "verified", "detail": cv}


def _compare_battery(base: dict, curr: dict) -> tuple[list[Flag], dict[str, str]]:
    flags: list[Flag] = []
    if base.get("available") is False and curr.get("available") is False:
        return flags, {"component": "battery", "status": "verified", "detail": "No battery (desktop/workstation)."}

    if not base.get("available") and curr.get("available"):
        flags.append(_flag(
            "battery", "info",
            "Battery detected (not listed in manufacturing profile).",
            "None", curr.get("manufacturer") or "Battery",
            change_kind="added",
        ))
        return flags, {"component": "battery", "status": "added", "detail": flags[0]["message"]}

    if base.get("available") and curr.get("available") is False:
        flags.append(_flag(
            "battery", "warning",
            "Battery is no longer detected.",
            base.get("manufacturer") or "Battery", "Removed",
            change_kind="removed",
        ))
        return flags, {"component": "battery", "status": "removed", "detail": flags[0]["message"]}

    bm = (base.get("manufacturer") or "").strip()
    cm = (curr.get("manufacturer") or "").strip()
    bd = base.get("design_capacity_mwh")
    cd = curr.get("design_capacity_mwh")
    if (_is_meaningful(bm) and _is_meaningful(cm) and bm != cm) or (
        bd and cd and abs(bd - cd) > max(500, bd * 0.05)
    ):
        flags.append(_flag(
            "battery", "warning",
            "Battery unit appears to have been replaced.",
            f"{bm or 'Battery'} ({bd or '?'} mWh)",
            f"{cm or 'Battery'} ({cd or '?'} mWh)",
            change_kind="replaced",
        ))

    bh = base.get("health_pct")
    ch = curr.get("health_pct")
    if bh is not None and ch is not None:
        degradation = bh - ch
        if degradation > 15:
            flags.append(_flag(
                "battery", "warning",
                f"Battery health degraded significantly ({bh:.1f}% → {ch:.1f}%).",
                f"{bh:.1f}%", f"{ch:.1f}%",
                flag_type="battery_degradation",
                change_kind="degraded",
            ))
        elif ch < BATTERY_HEALTH_WARN_THRESHOLD:
            flags.append(_flag(
                "battery", "info",
                f"Battery health is below {BATTERY_HEALTH_WARN_THRESHOLD:.0f}% ({ch:.1f}%).",
                f"{bh:.1f}%", f"{ch:.1f}%",
                flag_type="battery_degradation",
                change_kind="degraded",
            ))

    if flags:
        return flags, {"component": "battery", "status": flags[0]["change_kind"], "detail": flags[0]["message"]}
    if ch is None and bd is None:
        return flags, {"component": "battery", "status": "unverifiable", "detail": "Battery identifiers unavailable."}
    return flags, {"component": "battery", "status": "verified", "detail": f"{ch:.1f}% health" if ch is not None else "Present"}


def _compare_security(base: dict, curr: dict) -> tuple[list[Flag], dict[str, str]]:
    flags: list[Flag] = []
    if not base or not curr or base.get("tpm_present") is None or curr.get("tpm_present") is None:
        return flags, {"component": "security", "status": "unverifiable", "detail": "Security telemetry unavailable."}

    if base.get("tpm_present") is True and curr.get("tpm_present") is False:
        flags.append(_flag(
            "security", "warning",
            "TPM security hardware was present in baseline but is now unavailable.",
            f"TPM {base.get('tpm_version') or 'Present'}", "Unavailable",
            flag_type="security_change",
            change_kind="removed",
        ))
    if base.get("secure_boot_enabled") is True and curr.get("secure_boot_enabled") is False:
        flags.append(_flag(
            "security", "warning",
            "UEFI Secure Boot has been disabled since baseline.",
            "Enabled", "Disabled",
            flag_type="security_change",
            change_kind="modified",
        ))

    if flags:
        return flags, {"component": "security", "status": "modified", "detail": flags[0]["message"]}
    return flags, {"component": "security", "status": "verified", "detail": f"TPM {curr.get('tpm_version') or 'Active'}"}


def _compare_network(base_adapters: list, curr_adapters: list) -> list[Flag]:
    flags: list[Flag] = []
    b_phys = {
        (a.get("mac") or "").lower(): a
        for a in (base_adapters or [])
        if a.get("physical") and _is_meaningful(a.get("mac"))
    }
    c_phys = {
        (a.get("mac") or "").lower(): a
        for a in (curr_adapters or [])
        if a.get("physical") and _is_meaningful(a.get("mac"))
    }
    if not b_phys or not c_phys:
        return flags

    for mac, a in b_phys.items():
        if mac not in c_phys:
            flags.append(_flag(
                "network", "warning",
                f"Physical network adapter removed or changed ({a.get('description') or a.get('name')}).",
                mac, "Removed",
                change_kind="removed",
            ))
    for mac, a in c_phys.items():
        if mac not in b_phys:
            flags.append(_flag(
                "network", "info",
                f"New physical network adapter detected ({a.get('description') or a.get('name')}).",
                "None", mac,
                change_kind="added",
            ))
    return flags


# ──────────────────────────────────────────────────────────────
# Main Entry Points
# ──────────────────────────────────────────────────────────────

def assess_components(baseline: dict, current: dict) -> tuple[list[Flag], list[dict[str, str]]]:
    """
    Compare current hardware against baseline and return:
      (flags, component_verification_results)
    """
    if not baseline or not current:
        return [], []

    flags: list[Flag] = []
    results: list[dict[str, str]] = []

    for fn, b_arg, c_arg in [
        (_compare_cpu, baseline.get("cpu", {}), current.get("cpu", {})),
        (_compare_ram, baseline.get("ram", []), current.get("ram", [])),
        (_compare_disks, baseline.get("disks", []), current.get("disks", [])),
        (_compare_gpus, baseline, current),
        (_compare_motherboard, baseline.get("motherboard", {}), current.get("motherboard", {})),
        (_compare_bios, baseline.get("bios", {}), current.get("bios", {})),
        (_compare_battery, baseline.get("battery", {}), current.get("battery", {})),
        (_compare_security, baseline.get("security", {}), current.get("security", {})),
    ]:
        f_list, comp_res = fn(b_arg, c_arg)
        flags.extend(f_list)
        results.append(comp_res)

    flags.extend(_compare_network(baseline.get("network_adapters", []), current.get("network_adapters", [])))
    return flags, results


def compare_snapshots(baseline: dict, current: dict) -> list[Flag]:
    """Return Flag dicts comparing current snapshot against baseline."""
    flags, _ = assess_components(baseline, current)
    return flags
