import os
import shlex
import subprocess
from typing import Dict, List, Optional

import psutil

from .parsers import parse_thermal
from .sensors import collect_sensor_snapshot
from .storage import insert_sample


_CPU_TRACKING_PRIMED = False
_STATUS_MAP = {
    psutil.STATUS_RUNNING: "R",
    psutil.STATUS_SLEEPING: "S",
    psutil.STATUS_DISK_SLEEP: "D",
    psutil.STATUS_STOPPED: "T",
    psutil.STATUS_TRACING_STOP: "T",
    psutil.STATUS_ZOMBIE: "Z",
    psutil.STATUS_DEAD: "X",
    psutil.STATUS_WAKING: "W",
    psutil.STATUS_IDLE: "I",
    psutil.STATUS_PARKED: "P",
}


def run_command(args: List[str]) -> str:
    proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    return proc.stdout


def _format_bytes(value: float) -> str:
    units = ("B", "K", "M", "G", "T", "P")
    size = float(value)
    for unit in units:
        if size < 1024.0 or unit == units[-1]:
            if unit == "B":
                return f"{int(size)}{unit}"
            return f"{size:.1f}{unit}"
        size /= 1024.0
    return f"{size:.1f}P"


def _build_physmem_summary() -> str:
    memory = psutil.virtual_memory()
    used = memory.total - memory.available
    return f"{_format_bytes(used)} used, {_format_bytes(memory.available)} available"


def _prime_process_cpu_tracking() -> None:
    global _CPU_TRACKING_PRIMED
    if _CPU_TRACKING_PRIMED:
        return
    for proc in psutil.process_iter(["pid"]):
        try:
            proc.cpu_percent(interval=None)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    _CPU_TRACKING_PRIMED = True


def collect_top_summary() -> Dict[str, Optional[float]]:
    load_1, load_5, load_15 = os.getloadavg()
    cpu_split = psutil.cpu_times_percent(interval=None)
    return {
        "load_1": round(load_1, 2),
        "load_5": round(load_5, 2),
        "load_15": round(load_15, 2),
        "cpu_user_pct": round(float(cpu_split.user), 1),
        "cpu_sys_pct": round(float(cpu_split.system), 1),
        "cpu_idle_pct": round(float(cpu_split.idle), 1),
        "physmem_raw": _build_physmem_summary(),
    }


def collect_thermal() -> Dict[str, Optional[str]]:
    raw = run_command(["pmset", "-g", "therm"])
    return parse_thermal(raw)


def _process_command_text(info: Dict[str, object]) -> str:
    cmdline = info.get("cmdline") or []
    if isinstance(cmdline, list) and cmdline:
        return " ".join(shlex.quote(str(arg)) for arg in cmdline)
    exe = info.get("exe")
    if exe:
        return str(exe)
    name = info.get("name")
    if name:
        return str(name)
    return f"[pid {info.get('pid', '?')}]"


def _process_state(status: object) -> str:
    if not status:
        return "?"
    return _STATUS_MAP.get(str(status), str(status)[:2].upper())


def collect_ps_snapshot(limit: int) -> List[Dict[str, object]]:
    _prime_process_cpu_tracking()
    rows: List[Dict[str, object]] = []
    for proc in psutil.process_iter(["pid", "ppid", "username", "memory_percent", "status", "cpu_times", "cmdline", "name", "exe"]):
        try:
            info = proc.info
            cpu_times = info.get("cpu_times")
            cpu_time_seconds = None
            if cpu_times is not None:
                cpu_time_seconds = float(getattr(cpu_times, "user", 0.0)) + float(getattr(cpu_times, "system", 0.0))
            rows.append(
                {
                    "pid": int(info.get("pid") or 0),
                    "ppid": int(info.get("ppid") or 0),
                    "user_name": info.get("username") or "unknown",
                    "cpu_pct": round(float(proc.cpu_percent(interval=None)), 1),
                    "mem_pct": round(float(info.get("memory_percent") or 0.0), 1),
                    "state": _process_state(info.get("status")),
                    "cpu_time_seconds": cpu_time_seconds,
                    "command_text": _process_command_text(info),
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    rows.sort(key=lambda row: (-float(row["cpu_pct"]), -float(row["mem_pct"]), int(row["pid"])))
    return rows[:limit]


def collect_snapshot(process_limit: int) -> Dict[str, object]:
    summary = collect_top_summary()
    thermal = collect_thermal()
    processes = collect_ps_snapshot(process_limit)
    sensor_snapshot = collect_sensor_snapshot()
    sample = {**summary, **thermal}
    return {
        "sample": sample,
        "processes": processes,
        "sensor_samples": sensor_snapshot["sensor_samples"],
        "sensor_status": sensor_snapshot["sensor_status"],
        "preferred_temperature": sensor_snapshot.get("preferred_temperature"),
    }


def persist_snapshot(conn, run_id: int, snapshot: Dict[str, object]) -> int:
    return insert_sample(
        conn,
        run_id,
        snapshot["sample"],
        snapshot["processes"],
        snapshot["sensor_samples"],
    )


def collect_once(conn, run_id: int, process_limit: int) -> Dict[str, object]:
    snapshot = collect_snapshot(process_limit)
    sample_id = persist_snapshot(conn, run_id, snapshot)
    snapshot["sample_id"] = sample_id
    return snapshot
