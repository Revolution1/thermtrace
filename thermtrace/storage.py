import datetime as dt
import hashlib
import os
import re
import shlex
import socket
import sqlite3
import sys
from pathlib import Path
from typing import Dict, List, Optional


APP_NAME = "thermtrace"
APP_EXECUTABLE_RE = re.compile(r"/Contents/MacOS/([^/]+?)(?=\s+-|$)")


def default_db_path(home: Optional[Path] = None, platform: Optional[str] = None) -> Path:
    resolved_home = home or Path.home()
    resolved_platform = platform or sys.platform
    if resolved_platform == "darwin":
        return resolved_home / "Library" / "Application Support" / APP_NAME / "thermtrace.sqlite3"
    xdg_data_home = os.getenv("XDG_DATA_HOME")
    if xdg_data_home:
        return Path(xdg_data_home) / APP_NAME / "thermtrace.sqlite3"
    return resolved_home / ".local" / "share" / APP_NAME / "thermtrace.sqlite3"


DEFAULT_DB = default_db_path()


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def connect_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    ensure_schema(conn)
    return conn


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=NORMAL;
        PRAGMA temp_store=MEMORY;
        PRAGMA foreign_keys=ON;

        CREATE TABLE IF NOT EXISTS runs (
          id INTEGER PRIMARY KEY,
          started_at TEXT NOT NULL,
          ended_at TEXT,
          hostname TEXT NOT NULL,
          user_name TEXT NOT NULL,
          interval_sec INTEGER NOT NULL,
          note TEXT
        );

        CREATE TABLE IF NOT EXISTS samples (
          id INTEGER PRIMARY KEY,
          run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
          collected_at TEXT NOT NULL,
          load_1 REAL,
          load_5 REAL,
          load_15 REAL,
          cpu_user_pct REAL,
          cpu_sys_pct REAL,
          cpu_idle_pct REAL,
          physmem_raw TEXT,
          thermal_raw TEXT,
          thermal_warning TEXT,
          performance_warning TEXT,
          cpu_power_status TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_samples_run_time
          ON samples(run_id, collected_at);

        CREATE TABLE IF NOT EXISTS commands (
          id INTEGER PRIMARY KEY,
          command_hash TEXT NOT NULL UNIQUE,
          short_name TEXT NOT NULL,
          command_text TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS process_samples (
          id INTEGER PRIMARY KEY,
          sample_id INTEGER NOT NULL REFERENCES samples(id) ON DELETE CASCADE,
          pid INTEGER NOT NULL,
          ppid INTEGER,
          user_name TEXT,
          cpu_pct REAL,
          mem_pct REAL,
          state TEXT,
          cpu_time_seconds REAL,
          command_id INTEGER NOT NULL REFERENCES commands(id)
        );

        CREATE INDEX IF NOT EXISTS idx_process_samples_sample
          ON process_samples(sample_id);

        CREATE INDEX IF NOT EXISTS idx_process_samples_pid
          ON process_samples(pid);

        CREATE INDEX IF NOT EXISTS idx_process_samples_cpu
          ON process_samples(cpu_pct DESC);

        CREATE TABLE IF NOT EXISTS sensor_samples (
          id INTEGER PRIMARY KEY,
          sample_id INTEGER NOT NULL REFERENCES samples(id) ON DELETE CASCADE,
          sensor_name TEXT NOT NULL,
          metric_name TEXT NOT NULL,
          value REAL NOT NULL,
          unit TEXT,
          source TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_sensor_samples_sample
          ON sensor_samples(sample_id);
        """
    )
    conn.commit()


def insert_run(conn: sqlite3.Connection, interval_sec: int, note: Optional[str]) -> int:
    cur = conn.execute(
        """
        INSERT INTO runs (started_at, hostname, user_name, interval_sec, note)
        VALUES (?, ?, ?, ?, ?)
        """,
        (utc_now(), socket.gethostname(), os.getenv("USER", "unknown"), interval_sec, note),
    )
    conn.commit()
    return int(cur.lastrowid)


def finish_run(conn: sqlite3.Connection, run_id: int) -> None:
    conn.execute("UPDATE runs SET ended_at = ? WHERE id = ?", (utc_now(), run_id))
    conn.commit()


def extract_short_name(command_text: str) -> str:
    normalized = " ".join(command_text.split())
    if not normalized:
        return "unknown"

    app_match = APP_EXECUTABLE_RE.search(normalized)
    if app_match:
        return app_match.group(1).strip()

    try:
        argv = shlex.split(normalized)
    except ValueError:
        argv = [normalized.split()[0]]
    return Path(argv[0]).name if argv else "unknown"


def get_or_create_command(conn: sqlite3.Connection, command_text: str) -> int:
    short_name = extract_short_name(command_text)
    command_hash = hashlib.sha1(command_text.encode("utf-8")).hexdigest()
    row = conn.execute("SELECT id FROM commands WHERE command_hash = ?", (command_hash,)).fetchone()
    if row:
        return int(row[0])

    cur = conn.execute(
        """
        INSERT INTO commands (command_hash, short_name, command_text)
        VALUES (?, ?, ?)
        """,
        (command_hash, short_name, command_text),
    )
    return int(cur.lastrowid)


def insert_sample(
    conn: sqlite3.Connection,
    run_id: int,
    sample: Dict[str, object],
    processes: List[Dict[str, object]],
    sensor_samples: Optional[List[Dict[str, object]]] = None,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO samples (
          run_id, collected_at, load_1, load_5, load_15,
          cpu_user_pct, cpu_sys_pct, cpu_idle_pct,
          physmem_raw, thermal_raw, thermal_warning, performance_warning, cpu_power_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            utc_now(),
            sample.get("load_1"),
            sample.get("load_5"),
            sample.get("load_15"),
            sample.get("cpu_user_pct"),
            sample.get("cpu_sys_pct"),
            sample.get("cpu_idle_pct"),
            sample.get("physmem_raw"),
            sample.get("thermal_raw"),
            sample.get("thermal_warning"),
            sample.get("performance_warning"),
            sample.get("cpu_power_status"),
        ),
    )
    sample_id = int(cur.lastrowid)

    command_ids = {}
    for proc in processes:
        command_text = str(proc["command_text"])
        if command_text not in command_ids:
            command_ids[command_text] = get_or_create_command(conn, command_text)

    conn.executemany(
        """
        INSERT INTO process_samples (
          sample_id, pid, ppid, user_name, cpu_pct, mem_pct, state, cpu_time_seconds, command_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                sample_id,
                proc["pid"],
                proc["ppid"],
                proc["user_name"],
                proc["cpu_pct"],
                proc["mem_pct"],
                proc["state"],
                proc["cpu_time_seconds"],
                command_ids[str(proc["command_text"])],
            )
            for proc in processes
        ],
    )

    conn.executemany(
        """
        INSERT INTO sensor_samples (sample_id, sensor_name, metric_name, value, unit, source)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (
                sample_id,
                sensor["sensor_name"],
                sensor["metric_name"],
                sensor["value"],
                sensor.get("unit"),
                sensor["source"],
            )
            for sensor in sensor_samples or []
        ],
    )
    conn.commit()
    return sample_id
