import datetime as dt
import sqlite3
import re
from typing import Dict, List, Optional, Tuple


def has_meaningful_thermal_warning(value: Optional[str]) -> bool:
    if not value:
        return False
    normalized = value.strip().lower()
    if not normalized or normalized == "-":
        return False
    if normalized.startswith("note: no "):
        return False
    if normalized.endswith(": 0"):
        return False
    return True


def infer_command_family(short_name: str, command_text: str) -> str:
    match = re.search(r"/Applications/([^/]+)\.app/", command_text)
    if match:
        app_name = match.group(1)
        aliases = {
            "Visual Studio Code": "VS Code",
            "Google Chrome": "Chrome",
        }
        return aliases.get(app_name, app_name)
    for marker in ("WindowServer", "mds_stores", "mdworker", "launchd", "opendirectoryd"):
        if marker.lower() in command_text.lower() or marker.lower() in short_name.lower():
            return marker
    return short_name


def compact_command_text(command_text: str, width: int = 120) -> str:
    normalized = " ".join(command_text.split())
    if len(normalized) <= width:
        return normalized
    return normalized[: width - 3] + "..."


def _is_vscode_main_process(command_text: str) -> bool:
    normalized = command_text.lower()
    return (
        "/applications/visual studio code.app/contents/macos/code" in normalized
        and "--type=" not in normalized
    )


def _is_vscode_process(command_text: str) -> bool:
    return "/applications/visual studio code.app/" in command_text.lower()


def classify_vscode_role(command_text: str, parent_role: Optional[str] = None) -> str:
    normalized = command_text.lower()
    if _is_vscode_main_process(command_text):
        return "app"
    if "--type=renderer" in normalized and "--vscode-window-config=" in normalized:
        return "window"
    if "--type=renderer" in normalized:
        return "renderer"
    if "--type=gpu-process" in normalized:
        return "gpu-process"
    if "code helper (plugin)" in normalized and "--type=utility" in normalized:
        return "extension-host"
    if parent_role in {"extension-host", "extension-child"}:
        return "extension-child"
    if parent_role in {"pty-host", "pty-child"}:
        return "pty-child"
    if "code-tunnel" in normalized:
        return "shared-process"
    if "/bin/zsh" in normalized or "/bin/bash" in normalized or "/bin/sh" in normalized:
        return "pty-child"
    if "code helper" in normalized and "--type=utility" in normalized:
        return "pty-host"
    if _is_vscode_process(command_text):
        return "helper"
    return "child"


def get_latest_run_id(conn: sqlite3.Connection) -> Optional[int]:
    row = conn.execute("SELECT id FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    return int(row[0]) if row else None


def resolve_run_id(conn: sqlite3.Connection, run_id: Optional[int]) -> int:
    resolved = run_id if run_id is not None else get_latest_run_id(conn)
    if resolved is None:
        raise SystemExit("no runs found in database")
    return resolved


def fetch_db_summary(conn: sqlite3.Connection, run_id: Optional[int] = None) -> Dict[str, object]:
    resolved_run_id = resolve_run_id(conn, run_id)
    totals = conn.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM runs),
          (SELECT COUNT(*) FROM samples),
          (SELECT COUNT(*) FROM process_samples),
          (SELECT COUNT(*) FROM sensor_samples)
        """
    ).fetchone()
    run_row = conn.execute(
        """
        SELECT
          r.id,
          r.started_at,
          r.ended_at,
          r.interval_sec,
          COALESCE(r.note, ''),
          COUNT(DISTINCT s.id) AS sample_count,
          COUNT(DISTINCT ps.id) AS process_count,
          COUNT(DISTINCT ss.id) AS sensor_count,
          MIN(s.collected_at),
          MAX(s.collected_at),
          ROUND(MAX(s.cpu_user_pct + s.cpu_sys_pct), 2),
          ROUND(AVG(s.cpu_user_pct + s.cpu_sys_pct), 2),
          ROUND(MAX(CASE WHEN ss.metric_name = 'temperature' THEN ss.value END), 2)
        FROM runs r
        LEFT JOIN samples s ON s.run_id = r.id
        LEFT JOIN process_samples ps ON ps.sample_id = s.id
        LEFT JOIN sensor_samples ss ON ss.sample_id = s.id
        WHERE r.id = ?
        GROUP BY r.id, r.started_at, r.ended_at, r.interval_sec, r.note
        """,
        (resolved_run_id,),
    ).fetchone()
    hot_cmd = conn.execute(
        """
        SELECT
          c.short_name,
          ROUND(AVG(ps.cpu_pct), 2) AS avg_cpu,
          ROUND(MAX(ps.cpu_pct), 2) AS peak_cpu,
          COUNT(*) AS hits
        FROM process_samples ps
        JOIN samples s ON s.id = ps.sample_id
        JOIN commands c ON c.id = ps.command_id
        WHERE s.run_id = ?
        GROUP BY c.command_hash, c.short_name
        ORDER BY peak_cpu DESC, avg_cpu DESC, hits DESC
        LIMIT 1
        """,
        (resolved_run_id,),
    ).fetchone()
    return {
        "run_id": resolved_run_id,
        "run_started_at": run_row[1],
        "run_ended_at": run_row[2],
        "interval_sec": run_row[3],
        "note": run_row[4],
        "run_samples": run_row[5],
        "run_process_rows": run_row[6],
        "run_sensor_rows": run_row[7],
        "first_sample_at": run_row[8],
        "last_sample_at": run_row[9],
        "peak_busy_cpu": run_row[10],
        "avg_busy_cpu": run_row[11],
        "peak_temp": run_row[12],
        "total_runs": totals[0],
        "total_samples": totals[1],
        "total_process_rows": totals[2],
        "total_sensor_rows": totals[3],
        "top_command": hot_cmd[0] if hot_cmd else None,
        "top_command_avg_cpu": hot_cmd[1] if hot_cmd else None,
        "top_command_peak_cpu": hot_cmd[2] if hot_cmd else None,
        "top_command_hits": hot_cmd[3] if hot_cmd else None,
    }


def format_db_summary(summary: Dict[str, object]) -> str:
    lines = [
        f"db totals   runs={summary['total_runs']}  samples={summary['total_samples']}  proc_rows={summary['total_process_rows']}  sensors={summary['total_sensor_rows']}",
        f"run {summary['run_id']}   samples={summary['run_samples']}  proc_rows={summary['run_process_rows']}  sensor_rows={summary['run_sensor_rows']}  interval={summary['interval_sec']}s",
        f"time       {summary['first_sample_at'] or '-'} -> {summary['last_sample_at'] or '-'}",
        f"busy cpu   avg={summary['avg_busy_cpu'] or '-'}  peak={summary['peak_busy_cpu'] or '-'}",
        f"peak temp  {summary['peak_temp'] if summary['peak_temp'] is not None else '-'}",
    ]
    if summary.get("top_command"):
        lines.append(
            f"top cmd    {summary['top_command']} avg_cpu={summary['top_command_avg_cpu']} peak_cpu={summary['top_command_peak_cpu']} hits={summary['top_command_hits']}"
        )
    if summary.get("note"):
        lines.append(f"note       {summary['note']}")
    return "\n".join(lines)


def print_db_summary(conn: sqlite3.Connection, run_id: Optional[int]) -> None:
    print(format_db_summary(fetch_db_summary(conn, run_id)))


def build_agent_prompt(db_path: str, summary: Dict[str, object]) -> str:
    run_id = summary["run_id"]
    return "\n".join(
        [
            "You are analyzing a thermtrace SQLite database.",
            f"Database path: {db_path}",
            f"Primary run_id to inspect first: {run_id}",
            "",
            "Schema overview:",
            "- runs(id, started_at, ended_at, hostname, user_name, interval_sec, note)",
            "- samples(id, run_id, collected_at, load_1, load_5, load_15, cpu_user_pct, cpu_sys_pct, cpu_idle_pct, physmem_raw, thermal_raw, thermal_warning, performance_warning, cpu_power_status)",
            "- commands(id, command_hash, short_name, command_text)",
            "- process_samples(id, sample_id, pid, ppid, user_name, cpu_pct, mem_pct, state, cpu_time_seconds, command_id)",
            "- sensor_samples(id, sample_id, sensor_name, metric_name, value, unit, source)",
            "",
            "Analysis goals:",
            "1. Identify the busiest time windows for the selected run.",
            "2. Rank the processes and commands most associated with high CPU and temperature.",
            "3. Separate steady background load from short spikes.",
            "4. Call out whether thermal or performance warnings appeared.",
            "5. Provide a short conclusion with likely culprit processes and supporting evidence.",
            "",
            "Suggested workflow:",
            f"1. Start with run {run_id} summary statistics and timeline.",
            "2. Inspect samples with the highest busy CPU and highest temperature.",
            "3. Join process_samples with commands to aggregate by command_hash and short_name.",
            "4. Compare hot samples against adjacent cooler samples to find recurring offenders.",
            "5. Prefer quoting concrete timestamps, sample ids, avg_cpu, peak_cpu, and peak temperature.",
            "",
            "Helpful SQL starting points:",
            f"SELECT id, collected_at, ROUND(cpu_user_pct + cpu_sys_pct, 2) AS busy_cpu FROM samples WHERE run_id = {run_id} ORDER BY busy_cpu DESC LIMIT 10;",
            f"SELECT s.id, s.collected_at, ss.value AS temperature_c FROM samples s JOIN sensor_samples ss ON ss.sample_id = s.id WHERE s.run_id = {run_id} AND ss.metric_name = 'temperature' ORDER BY ss.value DESC LIMIT 10;",
            f"SELECT c.short_name, ROUND(AVG(ps.cpu_pct), 2) AS avg_cpu, ROUND(MAX(ps.cpu_pct), 2) AS peak_cpu, COUNT(*) AS hits FROM process_samples ps JOIN samples s ON s.id = ps.sample_id JOIN commands c ON c.id = ps.command_id WHERE s.run_id = {run_id} GROUP BY c.command_hash, c.short_name ORDER BY peak_cpu DESC, avg_cpu DESC LIMIT 20;",
            "",
            "If the database has multiple runs, compare the selected run against the most recent baseline only if it materially clarifies the result.",
        ]
    )


def print_agent_prompt(db_path: str, conn: sqlite3.Connection, run_id: Optional[int]) -> None:
    print(build_agent_prompt(db_path, fetch_db_summary(conn, run_id)))


def build_temperature_cutoff(temp_values: List[float]) -> Optional[float]:
    if not temp_values:
        return None
    sorted_values = sorted(float(value) for value in temp_values)
    max_temp = sorted_values[-1]
    if len(sorted_values) >= 5:
        near_peak = sorted_values[max(0, len(sorted_values) - 3)]
        return max(90.0, min(max_temp - 1.0, near_peak))
    if len(sorted_values) >= 3:
        return max(90.0, max_temp - 1.5)
    return max(88.0, max_temp - 2.0)


def analyze_run(conn: sqlite3.Connection, run_id: Optional[int], limit: int) -> str:
    resolved_run_id = resolve_run_id(conn, run_id)
    sample_rows = conn.execute(
        """
        SELECT
          s.id,
          s.collected_at,
          (s.cpu_user_pct + s.cpu_sys_pct) AS busy_cpu,
          COALESCE(
            MAX(
              CASE
                WHEN ss.metric_name = 'temperature' AND (
                  lower(ss.sensor_name) LIKE '%cpu%' OR
                  lower(ss.sensor_name) LIKE '%tdie%' OR
                  lower(ss.sensor_name) LIKE '%tdev%' OR
                  lower(ss.sensor_name) LIKE '%performance%' OR
                  lower(ss.sensor_name) LIKE '%efficiency%'
                ) THEN ss.value
              END
            ),
            MAX(CASE WHEN ss.metric_name = 'temperature' THEN ss.value END)
          ) AS temperature_c,
          s.thermal_warning,
          s.performance_warning
        FROM samples s
        LEFT JOIN sensor_samples ss ON ss.sample_id = s.id
        WHERE s.run_id = ?
        GROUP BY s.id, s.collected_at, s.cpu_user_pct, s.cpu_sys_pct, s.thermal_warning, s.performance_warning
        ORDER BY s.collected_at
        """,
        (resolved_run_id,),
    ).fetchall()
    if not sample_rows:
        raise SystemExit(f"run_id={resolved_run_id} has no samples")

    busy_values = [float(row[2] or 0.0) for row in sample_rows]
    temp_values = [float(row[3]) for row in sample_rows if row[3] is not None]
    avg_busy = sum(busy_values) / len(busy_values)
    high_cpu_cutoff = max(65.0, avg_busy + 10.0)
    hot_temp_cutoff = build_temperature_cutoff(temp_values)
    if len(sample_rows) < 3:
        high_cpu_cutoff = max(60.0, avg_busy)

    flagged_sample_ids = []
    hot_sample_descriptions = []
    thermal_events = 0
    for sample_id, collected_at, busy_cpu, temperature_c, thermal_warning, performance_warning in sample_rows:
        busy_cpu = float(busy_cpu or 0.0)
        is_hot = hot_temp_cutoff is not None and temperature_c is not None and float(temperature_c) >= hot_temp_cutoff
        is_busy = busy_cpu >= high_cpu_cutoff
        has_warning = any(has_meaningful_thermal_warning(value) for value in (thermal_warning, performance_warning))
        if has_warning:
            thermal_events += 1
        if is_busy or is_hot or has_warning:
            flagged_sample_ids.append(int(sample_id))
            temp_text = f"{float(temperature_c):.1f}" if temperature_c is not None else "-"
            hot_sample_descriptions.append(
                f"sample={sample_id} at={collected_at} busy_cpu={busy_cpu:.1f} temp={temp_text}"
            )

    suspect_rows = []
    if flagged_sample_ids:
        placeholders = ",".join("?" for _ in flagged_sample_ids)
        suspect_rows = conn.execute(
            f"""
            SELECT
              c.short_name,
              c.command_text,
              ROUND(AVG(ps.cpu_pct), 2) AS avg_cpu,
              ROUND(MAX(ps.cpu_pct), 2) AS peak_cpu,
              ROUND(AVG(ps.mem_pct), 2) AS avg_mem,
              COUNT(DISTINCT ps.sample_id) AS sample_hits
            FROM process_samples ps
            JOIN commands c ON c.id = ps.command_id
            WHERE ps.sample_id IN ({placeholders})
            GROUP BY c.command_hash, c.short_name, c.command_text
            ORDER BY sample_hits DESC, peak_cpu DESC, avg_cpu DESC
            LIMIT ?
            """,
            (*flagged_sample_ids, limit),
        ).fetchall()

    lines = [
        f"run={resolved_run_id} samples={len(sample_rows)} avg_busy_cpu={avg_busy:.1f} high_cpu_cutoff={high_cpu_cutoff:.1f}",
        f"temperature_cutoff={hot_temp_cutoff:.1f}" if hot_temp_cutoff is not None else "temperature_cutoff=not_available",
        f"flagged_samples={len(flagged_sample_ids)} thermal_warning_samples={thermal_events}",
    ]
    if hot_sample_descriptions:
        lines.append("flagged_windows:")
        lines.extend(hot_sample_descriptions[:5])
    if suspect_rows:
        family_totals: Dict[str, Dict[str, float]] = {}
        for short_name, command_text, avg_cpu, peak_cpu, avg_mem, sample_hits in suspect_rows:
            family = infer_command_family(str(short_name), str(command_text))
            bucket = family_totals.setdefault(
                family,
                {"avg_cpu_sum": 0.0, "avg_mem_sum": 0.0, "peak_cpu": 0.0, "sample_hits": 0.0, "variants": 0.0},
            )
            bucket["avg_cpu_sum"] += float(avg_cpu or 0.0)
            bucket["avg_mem_sum"] += float(avg_mem or 0.0)
            bucket["peak_cpu"] = max(bucket["peak_cpu"], float(peak_cpu or 0.0))
            bucket["sample_hits"] += float(sample_hits or 0.0)
            bucket["variants"] += 1.0

        ranked_families = sorted(
            family_totals.items(),
            key=lambda item: (-item[1]["sample_hits"], -item[1]["peak_cpu"], -item[1]["avg_cpu_sum"]),
        )
        top_family_names = ", ".join(family for family, _ in ranked_families[:3])
        if top_family_names:
            lines.append(f"summary: hottest windows were dominated by {top_family_names}")
        lines.append("suspect_families:")
        for family, metrics in ranked_families[:5]:
            variants = int(metrics["variants"])
            avg_cpu_sum = metrics["avg_cpu_sum"]
            avg_mem_sum = metrics["avg_mem_sum"]
            peak_cpu = metrics["peak_cpu"]
            sample_hits = int(metrics["sample_hits"])
            lines.append(
                f"{family} avg_cpu_sum={avg_cpu_sum:.2f} peak_cpu={peak_cpu:.1f} avg_mem_sum={avg_mem_sum:.2f} sample_hits={sample_hits} variants={variants}"
            )
        lines.append("suspects:")
        for short_name, command_text, avg_cpu, peak_cpu, avg_mem, sample_hits in suspect_rows:
            reasons = []
            if float(peak_cpu or 0.0) >= high_cpu_cutoff:
                reasons.append("peak_cpu")
            if sample_hits >= max(2, len(flagged_sample_ids) // 3):
                reasons.append("recurs_in_hot_windows")
            if hot_temp_cutoff is not None:
                reasons.append("present_during_heat")
            family = infer_command_family(str(short_name), str(command_text))
            lines.append(
                f"{family}/{short_name} avg_cpu={avg_cpu} peak_cpu={peak_cpu} avg_mem={avg_mem} sample_hits={sample_hits} reasons={','.join(reasons) or 'high_activity'} cmd={compact_command_text(str(command_text))}"
            )
    else:
        lines.append("suspects: no process rows matched the flagged samples")
    return "\n".join(lines)


def analyze_vscode_run(conn: sqlite3.Connection, run_id: Optional[int], limit: int) -> str:
    resolved_run_id = resolve_run_id(conn, run_id)
    rows = conn.execute(
        """
        SELECT
          s.id,
          s.collected_at,
          ps.pid,
          ps.ppid,
          ROUND(ps.cpu_pct, 2),
          ROUND(ps.mem_pct, 2),
          c.short_name,
          c.command_text
        FROM process_samples ps
        JOIN samples s ON s.id = ps.sample_id
        JOIN commands c ON c.id = ps.command_id
        WHERE s.run_id = ?
        ORDER BY s.id, ps.pid
        """,
        (resolved_run_id,),
    ).fetchall()
    if not rows:
        raise SystemExit(f"run_id={resolved_run_id} has no process rows")

    by_sample: Dict[int, List[Tuple[object, ...]]] = {}
    sample_times: Dict[int, str] = {}
    for row in rows:
        sample_id = int(row[0])
        by_sample.setdefault(sample_id, []).append(row)
        sample_times[sample_id] = str(row[1])

    role_totals: Dict[str, Dict[str, float]] = {}
    sample_role_totals: Dict[int, Dict[str, float]] = {}
    top_processes: Dict[str, List[Tuple[float, int, int, str, float, str]]] = {}

    for sample_id, sample_rows in by_sample.items():
        pid_map = {
            int(row[2]): {
                "pid": int(row[2]),
                "ppid": int(row[3]),
                "cpu_pct": float(row[4] or 0.0),
                "mem_pct": float(row[5] or 0.0),
                "short_name": str(row[6]),
                "command_text": str(row[7]),
            }
            for row in sample_rows
        }
        child_map: Dict[int, List[int]] = {}
        for proc in pid_map.values():
            child_map.setdefault(int(proc["ppid"]), []).append(int(proc["pid"]))

        root_pids = [pid for pid, proc in pid_map.items() if _is_vscode_main_process(str(proc["command_text"]))]
        if not root_pids:
            continue

        role_by_pid: Dict[int, str] = {}
        queue = list(root_pids)
        while queue:
            pid = queue.pop(0)
            proc = pid_map[pid]
            parent_role = role_by_pid.get(int(proc["ppid"]))
            role = classify_vscode_role(str(proc["command_text"]), parent_role)
            role_by_pid[pid] = role
            for child_pid in child_map.get(pid, []):
                if child_pid not in role_by_pid:
                    queue.append(child_pid)

        sample_bucket = sample_role_totals.setdefault(sample_id, {})
        for pid, role in role_by_pid.items():
            proc = pid_map[pid]
            cpu_pct = float(proc["cpu_pct"])
            mem_pct = float(proc["mem_pct"])
            bucket = role_totals.setdefault(
                role,
                {"cpu_sum": 0.0, "mem_sum": 0.0, "hits": 0.0, "peak_cpu": 0.0},
            )
            bucket["cpu_sum"] += cpu_pct
            bucket["mem_sum"] += mem_pct
            bucket["hits"] += 1.0
            bucket["peak_cpu"] = max(bucket["peak_cpu"], cpu_pct)
            sample_bucket[role] = sample_bucket.get(role, 0.0) + cpu_pct
            top_processes.setdefault(role, []).append(
                (cpu_pct, sample_id, pid, str(proc["short_name"]), mem_pct, compact_command_text(str(proc["command_text"])))
            )

    if not role_totals:
        return f"run={resolved_run_id}\nno_vs_code_processes_found"

    role_lines = []
    for role, metrics in sorted(role_totals.items(), key=lambda item: (-item[1]["cpu_sum"], -item[1]["peak_cpu"], item[0])):
        role_lines.append(
            f"{role:15} avg_cpu={metrics['cpu_sum'] / metrics['hits']:.2f} peak_cpu={metrics['peak_cpu']:.1f} avg_mem={metrics['mem_sum'] / metrics['hits']:.2f} samples={int(metrics['hits'])}"
        )

    sample_lines = []
    ranked_samples = sorted(
        sample_role_totals.items(),
        key=lambda item: (
            -item[1].get("window", 0.0) - item[1].get("renderer", 0.0),
            -item[1].get("extension-host", 0.0),
            -sum(item[1].values()),
        ),
    )
    for sample_id, metrics in ranked_samples[:limit]:
        ordered_roles = ", ".join(
            f"{role}={value:.1f}"
            for role, value in sorted(metrics.items(), key=lambda item: (-item[1], item[0]))
            if value > 0.0
        )
        sample_lines.append(f"sample={sample_id} at={sample_times[sample_id]} {ordered_roles}")

    proc_lines = []
    for role in sorted(top_processes, key=lambda key: (-role_totals[key]["cpu_sum"], key)):
        best = sorted(top_processes[role], key=lambda item: (-item[0], item[2]))[: min(2, limit)]
        for cpu_pct, sample_id, pid, short_name, mem_pct, command_text in best:
            proc_lines.append(
                f"{role}/{short_name} sample={sample_id} pid={pid} cpu={cpu_pct:.1f} mem={mem_pct:.1f} cmd={command_text}"
            )

    summary_role = max(
        role_totals.items(),
        key=lambda item: (item[1]["cpu_sum"], item[1]["peak_cpu"]),
    )[0]
    lines = [
        f"run={resolved_run_id} vs_code_samples={len(sample_role_totals)} dominant_role={summary_role}",
        "role_totals:",
        *role_lines,
        "hot_samples:",
        *sample_lines,
        "top_processes:",
        *proc_lines,
    ]
    return "\n".join(lines)


def print_analysis(conn: sqlite3.Connection, run_id: Optional[int], limit: int) -> None:
    print(analyze_run(conn, run_id, limit))


def print_vscode_analysis(conn: sqlite3.Connection, run_id: Optional[int], limit: int) -> None:
    print(analyze_vscode_run(conn, run_id, limit))


def print_runs(conn: sqlite3.Connection, limit: int) -> None:
    rows = conn.execute(
        """
        SELECT id, started_at, ended_at, interval_sec, COALESCE(note, '')
        FROM runs
        ORDER BY id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    for row in rows:
        print(f"run={row[0]} started={row[1]} ended={row[2] or '-'} interval={row[3]}s note={row[4]}")


def print_top_commands(conn: sqlite3.Connection, limit: int, since_minutes: Optional[int], run_id: Optional[int]) -> None:
    where = []
    params: List[object] = []
    if since_minutes is not None:
        cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=since_minutes)).replace(microsecond=0).isoformat()
        where.append("s.collected_at >= ?")
        params.append(cutoff)
    if run_id is not None:
        where.append("s.run_id = ?")
        params.append(run_id)
    where_clause = f"WHERE {' AND '.join(where)}" if where else ""

    rows = conn.execute(
        f"""
        SELECT
          c.short_name,
          ROUND(AVG(ps.cpu_pct), 2) AS avg_cpu,
          ROUND(MAX(ps.cpu_pct), 2) AS peak_cpu,
          ROUND(AVG(ps.mem_pct), 2) AS avg_mem,
          COUNT(*) AS samples,
          MIN(s.collected_at) AS first_seen,
          MAX(s.collected_at) AS last_seen
        FROM process_samples ps
        JOIN samples s ON s.id = ps.sample_id
        JOIN commands c ON c.id = ps.command_id
        {where_clause}
        GROUP BY c.command_hash, c.short_name
        HAVING samples > 0
        ORDER BY peak_cpu DESC, avg_cpu DESC
        LIMIT ?
        """,
        (*params, limit),
    ).fetchall()

    for row in rows:
        print(
            f"{row[0]:24} avg_cpu={row[1]:>6} peak_cpu={row[2]:>6} "
            f"avg_mem={row[3]:>5} samples={row[4]:>4} "
            f"first={row[5]} last={row[6]}"
        )


def print_hot_samples(conn: sqlite3.Connection, limit: int, run_id: Optional[int]) -> None:
    where = "WHERE s.run_id = ?" if run_id is not None else ""
    params: Tuple[object, ...] = (run_id, limit) if run_id is not None else (limit,)
    rows = conn.execute(
        f"""
        SELECT
          s.id,
          s.collected_at,
          ROUND(s.cpu_user_pct + s.cpu_sys_pct, 2) AS busy_cpu,
          ROUND(s.cpu_idle_pct, 2) AS idle_cpu,
          s.physmem_raw
        FROM samples s
        {where}
        ORDER BY busy_cpu DESC
        LIMIT ?
        """,
        params,
    ).fetchall()
    for row in rows:
        print(f"sample={row[0]} at={row[1]} busy_cpu={row[2]} idle_cpu={row[3]} physmem={row[4]}")


def print_sample_detail(conn: sqlite3.Connection, sample_id: int, process_limit: int) -> None:
    sample = conn.execute(
        """
        SELECT
          s.id, s.run_id, s.collected_at, s.load_1, s.load_5, s.load_15,
          s.cpu_user_pct, s.cpu_sys_pct, s.cpu_idle_pct,
          s.physmem_raw, s.thermal_warning, s.performance_warning, s.cpu_power_status
        FROM samples s
        WHERE s.id = ?
        """,
        (sample_id,),
    ).fetchone()
    if not sample:
        raise SystemExit(f"sample_id={sample_id} not found")

    print(
        " ".join(
            [
                f"sample={sample[0]}",
                f"run={sample[1]}",
                f"at={sample[2]}",
                f"load=({sample[3]}, {sample[4]}, {sample[5]})",
                f"cpu_user={sample[6]}",
                f"cpu_sys={sample[7]}",
                f"cpu_idle={sample[8]}",
                f"physmem={sample[9]}",
                f"thermal={sample[10] or '-'}",
                f"perf={sample[11] or '-'}",
                f"power={sample[12] or '-'}",
            ]
        )
    )

    sensors = conn.execute(
        """
        SELECT sensor_name, metric_name, value, unit, source
        FROM sensor_samples
        WHERE sample_id = ?
        ORDER BY source, sensor_name, metric_name
        """,
        (sample_id,),
    ).fetchall()
    if sensors:
        for row in sensors:
            print(f"sensor={row[0]} metric={row[1]} value={row[2]}{row[3] or ''} source={row[4]}")

    rows = conn.execute(
        """
        SELECT
          ps.pid,
          ps.ppid,
          ps.user_name,
          ROUND(ps.cpu_pct, 2),
          ROUND(ps.mem_pct, 2),
          ps.state,
          ps.cpu_time_seconds,
          c.short_name,
          c.command_text
        FROM process_samples ps
        JOIN commands c ON c.id = ps.command_id
        WHERE ps.sample_id = ?
        ORDER BY ps.cpu_pct DESC, ps.mem_pct DESC, ps.pid ASC
        LIMIT ?
        """,
        (sample_id, process_limit),
    ).fetchall()
    for row in rows:
        print(
            f"pid={row[0]:>6} ppid={row[1]:>6} user={row[2]:<12} cpu={row[3]:>6} mem={row[4]:>5} "
            f"state={row[5]:<6} cpu_time={row[6]} cmd={row[7]} :: {row[8]}"
        )


def print_timeline(conn: sqlite3.Connection, run_id: int, bucket_minutes: int) -> None:
    rows = conn.execute(
        """
        SELECT
          strftime(
            '%Y-%m-%dT%H:%M:00+00:00',
            ((CAST(strftime('%s', collected_at) AS INTEGER) / (? * 60)) * (? * 60)),
            'unixepoch'
          ) AS bucket_start,
          ROUND(AVG(cpu_user_pct + cpu_sys_pct), 2) AS avg_busy_cpu,
          ROUND(MAX(cpu_user_pct + cpu_sys_pct), 2) AS peak_busy_cpu,
          COUNT(*) AS samples
        FROM samples
        WHERE run_id = ?
        GROUP BY bucket_start
        ORDER BY bucket_start
        """,
        (bucket_minutes, bucket_minutes, run_id),
    ).fetchall()
    for row in rows:
        print(f"bucket={row[0]} avg_busy_cpu={row[1]} peak_busy_cpu={row[2]} samples={row[3]}")


def print_sensor_history(
    conn: sqlite3.Connection,
    limit: int,
    run_id: Optional[int],
    since_minutes: Optional[int],
    metric_name: Optional[str],
) -> None:
    where = []
    params: List[object] = []
    if run_id is not None:
        where.append("s.run_id = ?")
        params.append(run_id)
    if since_minutes is not None:
        cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=since_minutes)).replace(microsecond=0).isoformat()
        where.append("s.collected_at >= ?")
        params.append(cutoff)
    if metric_name is not None:
        where.append("ss.metric_name = ?")
        params.append(metric_name)
    where_clause = f"WHERE {' AND '.join(where)}" if where else ""

    rows = conn.execute(
        f"""
        SELECT
          s.run_id,
          s.id,
          s.collected_at,
          ss.source,
          ss.sensor_name,
          ss.metric_name,
          ss.value,
          ss.unit
        FROM sensor_samples ss
        JOIN samples s ON s.id = ss.sample_id
        {where_clause}
        ORDER BY s.collected_at DESC, ss.source, ss.sensor_name
        LIMIT ?
        """,
        (*params, limit),
    ).fetchall()
    for row in rows:
        print(
            f"run={row[0]} sample={row[1]} at={row[2]} "
            f"source={row[3]} sensor={row[4]} metric={row[5]} value={row[6]}{row[7] or ''}"
        )
