import io
import sqlite3
from contextlib import redirect_stdout

from thermtrace.queries import (
    analyze_run,
    analyze_vscode_run,
    build_agent_prompt,
    build_temperature_cutoff,
    fetch_db_summary,
    has_meaningful_thermal_warning,
    infer_command_family,
    print_sensor_history,
)
from pathlib import Path

from thermtrace.storage import default_db_path, ensure_schema, extract_short_name, insert_run, insert_sample


def test_schema_and_insert_sample():
    conn = sqlite3.connect(":memory:")
    ensure_schema(conn)
    run_id = insert_run(conn, interval_sec=5, note="test")
    sample_id = insert_sample(
        conn,
        run_id,
        {
            "load_1": 1.0,
            "load_5": 0.8,
            "load_15": 0.7,
            "cpu_user_pct": 20.0,
            "cpu_sys_pct": 10.0,
            "cpu_idle_pct": 70.0,
            "physmem_raw": "8G used",
            "thermal_raw": "thermal warning level: 0",
            "thermal_warning": "thermal warning level: 0",
            "performance_warning": "performance warning level: 0",
            "cpu_power_status": "CPU power status: 0",
        },
        [
            {
                "pid": 123,
                "ppid": 1,
                "user_name": "revol",
                "cpu_pct": 42.0,
                "mem_pct": 3.5,
                "state": "R",
                "cpu_time_seconds": 10.5,
                "command_text": "/usr/bin/python3 script.py",
            }
        ],
        [
            {
                "sensor_name": "CPU",
                "metric_name": "temperature",
                "value": 64.5,
                "unit": "C",
                "source": "osx-cpu-temp",
            }
        ],
    )

    sample_count = conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
    process_row = conn.execute(
        """
        SELECT ps.pid, c.short_name, c.command_text
        FROM process_samples ps
        JOIN commands c ON c.id = ps.command_id
        WHERE ps.sample_id = ?
        """,
        (sample_id,),
    ).fetchone()
    sensor_row = conn.execute(
        """
        SELECT sensor_name, metric_name, value, unit, source
        FROM sensor_samples
        WHERE sample_id = ?
        """,
        (sample_id,),
    ).fetchone()

    assert sample_count == 1
    assert process_row == (123, "python3", "/usr/bin/python3 script.py")
    assert sensor_row == ("CPU", "temperature", 64.5, "C", "osx-cpu-temp")


def test_extract_short_name_preserves_app_names_and_handles_broken_quotes():
    assert (
        extract_short_name(
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --type=renderer"
        )
        == "Google Chrome"
    )
    assert extract_short_name('/usr/bin/python3 -c "print(1)') == "python3"


def test_default_db_path_uses_platform_specific_app_data_locations(monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", "/tmp/xdg-data")

    assert default_db_path(home=Path("/Users/demo"), platform="darwin") == Path(
        "/Users/demo/Library/Application Support/thermtrace/thermtrace.sqlite3"
    )
    assert default_db_path(home=Path("/home/demo"), platform="linux") == Path(
        "/tmp/xdg-data/thermtrace/thermtrace.sqlite3"
    )


def test_print_sensor_history():
    conn = sqlite3.connect(":memory:")
    ensure_schema(conn)
    run_id = insert_run(conn, interval_sec=5, note="sensor-test")
    insert_sample(
        conn,
        run_id,
        {
            "load_1": 1.0,
            "load_5": 1.0,
            "load_15": 1.0,
            "cpu_user_pct": 20.0,
            "cpu_sys_pct": 10.0,
            "cpu_idle_pct": 70.0,
            "physmem_raw": "8G used",
            "thermal_raw": "thermal warning level: 0",
            "thermal_warning": "thermal warning level: 0",
            "performance_warning": "performance warning level: 0",
            "cpu_power_status": "CPU power status: 0",
        },
        [],
        [
            {
                "sensor_name": "CPU",
                "metric_name": "temperature",
                "value": 64.5,
                "unit": "C",
                "source": "osx-cpu-temp",
            }
        ],
    )

    output = io.StringIO()
    with redirect_stdout(output):
        print_sensor_history(conn, limit=10, run_id=run_id, since_minutes=None, metric_name="temperature")

    rendered = output.getvalue()
    assert "source=osx-cpu-temp" in rendered
    assert "metric=temperature" in rendered
    assert "value=64.5C" in rendered


def test_fetch_db_summary_build_agent_prompt_and_analyze():
    conn = sqlite3.connect(":memory:")
    ensure_schema(conn)
    run_id = insert_run(conn, interval_sec=5, note="analysis-test")
    insert_sample(
        conn,
        run_id,
        {
            "load_1": 2.0,
            "load_5": 1.5,
            "load_15": 1.2,
            "cpu_user_pct": 55.0,
            "cpu_sys_pct": 20.0,
            "cpu_idle_pct": 25.0,
            "physmem_raw": "10G used",
            "thermal_raw": "thermal warning level: 0",
            "thermal_warning": "thermal warning level: 0",
            "performance_warning": "performance warning level: 0",
            "cpu_power_status": "CPU power status: 0",
        },
        [
            {
                "pid": 321,
                "ppid": 1,
                "user_name": "revol",
                "cpu_pct": 88.0,
                "mem_pct": 4.0,
                "state": "R",
                "cpu_time_seconds": 22.0,
                "command_text": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --type=renderer",
            }
        ],
        [
            {
                "sensor_name": "CPU",
                "metric_name": "temperature",
                "value": 92.0,
                "unit": "C",
                "source": "osx-cpu-temp",
            }
        ],
    )

    summary = fetch_db_summary(conn, run_id)
    prompt = build_agent_prompt("/tmp/thermtrace.sqlite3", summary)
    analysis = analyze_run(conn, run_id, limit=5)

    assert summary["run_id"] == run_id
    assert summary["run_samples"] == 1
    assert summary["top_command"] == "Google Chrome"
    assert "Database path: /tmp/thermtrace.sqlite3" in prompt
    assert f"Primary run_id to inspect first: {run_id}" in prompt
    assert "flagged_samples=1" in analysis
    assert "suspects:" in analysis
    assert "Google" in analysis


def test_has_meaningful_thermal_warning_ignores_no_warning_text():
    assert has_meaningful_thermal_warning(None) is False
    assert has_meaningful_thermal_warning("-") is False
    assert has_meaningful_thermal_warning("thermal warning level: 0") is False
    assert has_meaningful_thermal_warning("performance warning level: 0") is False
    assert has_meaningful_thermal_warning("Note: No thermal warning level has been recorded") is False
    assert has_meaningful_thermal_warning("Note: No performance warning level has been recorded") is False
    assert has_meaningful_thermal_warning("thermal warning level: 1") is True
    assert has_meaningful_thermal_warning("performance warning level: 2") is True


def test_infer_command_family_uses_app_bundle_name():
    assert (
        infer_command_family(
            "Visual",
            "/Applications/Visual Studio Code.app/Contents/MacOS/Electron --type=renderer",
        )
        == "VS Code"
    )
    assert (
        infer_command_family(
            "Google",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --type=renderer",
        )
        == "Chrome"
    )
    assert infer_command_family("WindowServer", "/System/Library/.../WindowServer -daemon") == "WindowServer"


def test_build_temperature_cutoff_tracks_near_peak_heat():
    assert build_temperature_cutoff([]) is None
    assert build_temperature_cutoff([92.0]) == 90.0
    assert build_temperature_cutoff([95.0, 96.0, 97.5]) == 96.0
    assert build_temperature_cutoff([95.3, 96.5, 97.0, 97.2, 97.7]) == 96.7


def test_analyze_run_flags_hot_cpu_samples_even_without_os_warning():
    conn = sqlite3.connect(":memory:")
    ensure_schema(conn)
    run_id = insert_run(conn, interval_sec=5, note="hot-cpu-test")

    insert_sample(
        conn,
        run_id,
        {
            "load_1": 1.0,
            "load_5": 1.0,
            "load_15": 1.0,
            "cpu_user_pct": 20.0,
            "cpu_sys_pct": 5.0,
            "cpu_idle_pct": 75.0,
            "physmem_raw": "8G used",
            "thermal_raw": "Note: No thermal warning level has been recorded",
            "thermal_warning": "Note: No thermal warning level has been recorded",
            "performance_warning": "Note: No performance warning level has been recorded",
            "cpu_power_status": "Note: No CPU power status has been recorded",
        },
        [
            {
                "pid": 999,
                "ppid": 1,
                "user_name": "revol",
                "cpu_pct": 42.0,
                "mem_pct": 2.0,
                "state": "R",
                "cpu_time_seconds": 12.0,
                "command_text": "/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
            }
        ],
        [
            {
                "sensor_name": "CPU Performance Core 4",
                "metric_name": "temperature",
                "value": 96.8,
                "unit": "C",
                "source": "ismc",
            },
            {
                "sensor_name": "Airport 1",
                "metric_name": "temperature",
                "value": 61.0,
                "unit": "C",
                "source": "ismc",
            },
        ],
    )
    insert_sample(
        conn,
        run_id,
        {
            "load_1": 0.8,
            "load_5": 0.8,
            "load_15": 0.8,
            "cpu_user_pct": 18.0,
            "cpu_sys_pct": 4.0,
            "cpu_idle_pct": 78.0,
            "physmem_raw": "8G used",
            "thermal_raw": "Note: No thermal warning level has been recorded",
            "thermal_warning": "Note: No thermal warning level has been recorded",
            "performance_warning": "Note: No performance warning level has been recorded",
            "cpu_power_status": "Note: No CPU power status has been recorded",
        },
        [
            {
                "pid": 999,
                "ppid": 1,
                "user_name": "revol",
                "cpu_pct": 30.0,
                "mem_pct": 2.0,
                "state": "S",
                "cpu_time_seconds": 18.0,
                "command_text": "/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
            }
        ],
        [
            {
                "sensor_name": "CPU Performance Core 4",
                "metric_name": "temperature",
                "value": 92.2,
                "unit": "C",
                "source": "ismc",
            }
        ],
    )
    insert_sample(
        conn,
        run_id,
        {
            "load_1": 0.6,
            "load_5": 0.6,
            "load_15": 0.6,
            "cpu_user_pct": 12.0,
            "cpu_sys_pct": 3.0,
            "cpu_idle_pct": 85.0,
            "physmem_raw": "8G used",
            "thermal_raw": "Note: No thermal warning level has been recorded",
            "thermal_warning": "Note: No thermal warning level has been recorded",
            "performance_warning": "Note: No performance warning level has been recorded",
            "cpu_power_status": "Note: No CPU power status has been recorded",
        },
        [
            {
                "pid": 999,
                "ppid": 1,
                "user_name": "revol",
                "cpu_pct": 12.0,
                "mem_pct": 2.0,
                "state": "S",
                "cpu_time_seconds": 24.0,
                "command_text": "/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
            }
        ],
        [
            {
                "sensor_name": "CPU Performance Core 4",
                "metric_name": "temperature",
                "value": 88.5,
                "unit": "C",
                "source": "ismc",
            }
        ],
    )

    analysis = analyze_run(conn, run_id, limit=5)

    assert "temperature_cutoff=95.3" in analysis
    assert "flagged_samples=1" in analysis
    assert "thermal_warning_samples=0" in analysis
    assert "summary: hottest windows were dominated by VS Code" in analysis
    assert "suspect_families:" in analysis
    assert "VS Code avg_cpu_sum=42.00" in analysis
    assert "Electron" in analysis


def test_analyze_vscode_run_groups_window_and_extension_roles():
    conn = sqlite3.connect(":memory:")
    ensure_schema(conn)
    run_id = insert_run(conn, interval_sec=2, note="vscode-test")

    insert_sample(
        conn,
        run_id,
        {
            "load_1": 1.5,
            "load_5": 1.4,
            "load_15": 1.3,
            "cpu_user_pct": 35.0,
            "cpu_sys_pct": 10.0,
            "cpu_idle_pct": 55.0,
            "physmem_raw": "10G used",
            "thermal_raw": "thermal warning level: 0",
            "thermal_warning": "thermal warning level: 0",
            "performance_warning": "performance warning level: 0",
            "cpu_power_status": "CPU power status: 0",
        },
        [
            {
                "pid": 100,
                "ppid": 1,
                "user_name": "revol",
                "cpu_pct": 1.0,
                "mem_pct": 0.9,
                "state": "S",
                "cpu_time_seconds": 12.0,
                "command_text": "/Applications/Visual Studio Code.app/Contents/MacOS/Code",
            },
            {
                "pid": 110,
                "ppid": 100,
                "user_name": "revol",
                "cpu_pct": 120.0,
                "mem_pct": 2.3,
                "state": "R",
                "cpu_time_seconds": 30.0,
                "command_text": "/Applications/Visual Studio Code.app/Contents/Frameworks/Code Helper (Renderer).app/Contents/MacOS/Code Helper (Renderer) --type=renderer --vscode-window-config=vscode:window-1",
            },
            {
                "pid": 120,
                "ppid": 100,
                "user_name": "revol",
                "cpu_pct": 20.0,
                "mem_pct": 1.6,
                "state": "S",
                "cpu_time_seconds": 20.0,
                "command_text": "/Applications/Visual Studio Code.app/Contents/Frameworks/Code Helper (Plugin).app/Contents/MacOS/Code Helper (Plugin) --type=utility",
            },
            {
                "pid": 121,
                "ppid": 120,
                "user_name": "revol",
                "cpu_pct": 2.0,
                "mem_pct": 0.4,
                "state": "S",
                "cpu_time_seconds": 8.0,
                "command_text": "node /Users/revol/.vscode/extensions/openai.chatgpt/worker.js",
            },
            {
                "pid": 130,
                "ppid": 100,
                "user_name": "revol",
                "cpu_pct": 1.5,
                "mem_pct": 0.3,
                "state": "S",
                "cpu_time_seconds": 5.0,
                "command_text": "/Applications/Visual Studio Code.app/Contents/Frameworks/Code Helper (GPU).app/Contents/MacOS/Code Helper (GPU) --type=gpu-process",
            },
        ],
        [],
    )

    analysis = analyze_vscode_run(conn, run_id, limit=5)

    assert f"run={run_id}" in analysis
    assert "dominant_role=window" in analysis
    assert "window" in analysis
    assert "extension-host" in analysis
    assert "extension-child" in analysis
    assert "gpu-process" in analysis
