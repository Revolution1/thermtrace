import re
from typing import Dict, Iterable, Optional


TOP_SUMMARY_RE = {
    "load": re.compile(r"Load Avg:\s+([0-9.]+),\s+([0-9.]+),\s+([0-9.]+)"),
    "cpu": re.compile(r"CPU usage:\s+([0-9.]+)% user,\s+([0-9.]+)% sys,\s+([0-9.]+)% idle"),
    "phys": re.compile(r"PhysMem:\s+(.+)"),
}


def parse_size_to_bytes(value: str) -> Optional[int]:
    value = value.strip()
    match = re.match(r"([0-9.]+)\s*([KMGTP]?)(?:B)?", value, re.IGNORECASE)
    if not match:
        return None
    number = float(match.group(1))
    unit = match.group(2).upper()
    scale = {
        "": 1,
        "K": 1024,
        "M": 1024 ** 2,
        "G": 1024 ** 3,
        "T": 1024 ** 4,
        "P": 1024 ** 5,
    }[unit]
    return int(number * scale)


def parse_elapsed_to_seconds(value: str) -> Optional[float]:
    value = value.strip()
    parts = value.split(":")
    try:
        if len(parts) == 2:
            minutes, seconds = parts
            return int(minutes) * 60 + float(seconds)
        if len(parts) == 3:
            hours, minutes, seconds = parts
            return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    except ValueError:
        return None
    return None


def parse_top_summary(raw: str) -> Dict[str, Optional[float]]:
    result: Dict[str, Optional[float]] = {
        "load_1": None,
        "load_5": None,
        "load_15": None,
        "cpu_user_pct": None,
        "cpu_sys_pct": None,
        "cpu_idle_pct": None,
        "physmem_raw": None,
    }
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        load_match = TOP_SUMMARY_RE["load"].search(line)
        if load_match:
            result["load_1"] = float(load_match.group(1))
            result["load_5"] = float(load_match.group(2))
            result["load_15"] = float(load_match.group(3))
        cpu_match = TOP_SUMMARY_RE["cpu"].search(line)
        if cpu_match:
            result["cpu_user_pct"] = float(cpu_match.group(1))
            result["cpu_sys_pct"] = float(cpu_match.group(2))
            result["cpu_idle_pct"] = float(cpu_match.group(3))
        phys_match = TOP_SUMMARY_RE["phys"].search(line)
        if phys_match:
            result["physmem_raw"] = phys_match.group(1)
    return result


def parse_thermal(raw: str) -> Dict[str, Optional[str]]:
    parsed = {
        "thermal_raw": raw.strip(),
        "thermal_warning": None,
        "performance_warning": None,
        "cpu_power_status": None,
    }
    for line in raw.splitlines():
        if "thermal warning level" in line:
            parsed["thermal_warning"] = line.strip()
        elif "performance warning level" in line:
            parsed["performance_warning"] = line.strip()
        elif "CPU power status" in line:
            parsed["cpu_power_status"] = line.strip()
    return parsed


def parse_ps_snapshot(raw: str) -> Iterable[Dict[str, object]]:
    lines = raw.splitlines()
    for line in lines:
        if not line.strip():
            continue
        parts = line.strip().split(None, 7)
        if len(parts) < 8:
            continue
        pid, ppid, user_name, cpu_pct, mem_pct, state, cpu_time, command_text = parts
        if not pid.isdigit() or not ppid.isdigit():
            continue
        yield {
            "pid": int(pid),
            "ppid": int(ppid),
            "user_name": user_name,
            "cpu_pct": float(cpu_pct),
            "mem_pct": float(mem_pct),
            "state": state,
            "cpu_time_seconds": parse_elapsed_to_seconds(cpu_time),
            "command_text": command_text,
        }
