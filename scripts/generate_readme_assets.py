#!/usr/bin/env python3

import asyncio
import sqlite3
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax

from thermtrace.queries import analyze_run, build_agent_prompt, fetch_db_summary, format_db_summary
from thermtrace.storage import ensure_schema, insert_run, insert_sample
from thermtrace.textual_ui import ThermTraceApp


ROOT = Path(__file__).resolve().parents[1]
ASSET_DIR = ROOT / "docs" / "assets"
DEMO_DB = ROOT / "docs" / "assets" / "demo.sqlite3"
DISPLAY_DB_PATH = "~/Library/Application Support/thermtrace/thermtrace.sqlite3"


class DemoThermTraceApp(ThermTraceApp):
    def on_mount(self) -> None:
        self.title = "thermtrace"
        self.sub_title = f"run={self.run_id} interval={self.interval_sec}s"
        self._configure_table()
        self._refresh_filter()


def ensure_demo_db() -> sqlite3.Connection:
    if DEMO_DB.exists():
        DEMO_DB.unlink()
    DEMO_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DEMO_DB))
    ensure_schema(conn)
    run_id = insert_run(conn, interval_sec=2, note="Demo capture for README")

    samples = [
        (
            {
                "load_1": 2.8,
                "load_5": 2.3,
                "load_15": 1.9,
                "cpu_user_pct": 34.0,
                "cpu_sys_pct": 12.0,
                "cpu_idle_pct": 54.0,
                "physmem_raw": "12.1G used, 5.8G available",
                "thermal_raw": "thermal warning level: 0",
                "thermal_warning": "thermal warning level: 0",
                "performance_warning": "performance warning level: 0",
                "cpu_power_status": "CPU power status: 0",
            },
            [
                {
                    "pid": 4211,
                    "ppid": 1,
                    "user_name": "revol",
                    "cpu_pct": 58.2,
                    "mem_pct": 4.6,
                    "state": "R",
                    "cpu_time_seconds": 120.5,
                    "command_text": "/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
                },
                {
                    "pid": 5122,
                    "ppid": 1,
                    "user_name": "revol",
                    "cpu_pct": 41.1,
                    "mem_pct": 7.2,
                    "state": "R",
                    "cpu_time_seconds": 85.2,
                    "command_text": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --type=renderer",
                },
                {
                    "pid": 88,
                    "ppid": 1,
                    "user_name": "_windowserver",
                    "cpu_pct": 22.4,
                    "mem_pct": 1.1,
                    "state": "S",
                    "cpu_time_seconds": 920.0,
                    "command_text": "/System/Library/CoreServices/WindowServer -daemon",
                },
            ],
            [
                {
                    "sensor_name": "CPU Performance Core 4",
                    "metric_name": "temperature",
                    "value": 82.4,
                    "unit": "C",
                    "source": "apple-hid",
                },
                {
                    "sensor_name": "CPU Efficiency Core Cluster",
                    "metric_name": "temperature",
                    "value": 73.1,
                    "unit": "C",
                    "source": "apple-hid",
                },
            ],
            "2026-04-01T09:00:00+08:00",
        ),
        (
            {
                "load_1": 5.7,
                "load_5": 4.1,
                "load_15": 2.8,
                "cpu_user_pct": 49.0,
                "cpu_sys_pct": 18.0,
                "cpu_idle_pct": 33.0,
                "physmem_raw": "13.4G used, 4.5G available",
                "thermal_raw": "thermal warning level: 0",
                "thermal_warning": "thermal warning level: 0",
                "performance_warning": "performance warning level: 0",
                "cpu_power_status": "CPU power status: 0",
            },
            [
                {
                    "pid": 4211,
                    "ppid": 1,
                    "user_name": "revol",
                    "cpu_pct": 74.8,
                    "mem_pct": 4.9,
                    "state": "R",
                    "cpu_time_seconds": 148.5,
                    "command_text": "/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
                },
                {
                    "pid": 4302,
                    "ppid": 4211,
                    "user_name": "revol",
                    "cpu_pct": 68.3,
                    "mem_pct": 3.8,
                    "state": "R",
                    "cpu_time_seconds": 72.4,
                    "command_text": "/Applications/Visual Studio Code.app/Contents/MacOS/Code Helper --type=utility --utility-sub-type=node.mojom.NodeService",
                },
                {
                    "pid": 5122,
                    "ppid": 1,
                    "user_name": "revol",
                    "cpu_pct": 54.0,
                    "mem_pct": 7.4,
                    "state": "R",
                    "cpu_time_seconds": 108.2,
                    "command_text": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --type=renderer",
                },
                {
                    "pid": 88,
                    "ppid": 1,
                    "user_name": "_windowserver",
                    "cpu_pct": 33.8,
                    "mem_pct": 1.2,
                    "state": "S",
                    "cpu_time_seconds": 964.0,
                    "command_text": "/System/Library/CoreServices/WindowServer -daemon",
                },
            ],
            [
                {
                    "sensor_name": "CPU Performance Core 4",
                    "metric_name": "temperature",
                    "value": 94.2,
                    "unit": "C",
                    "source": "apple-hid",
                },
                {
                    "sensor_name": "CPU Efficiency Core Cluster",
                    "metric_name": "temperature",
                    "value": 84.3,
                    "unit": "C",
                    "source": "apple-hid",
                },
                {
                    "sensor_name": "Battery 1",
                    "metric_name": "temperature",
                    "value": 37.2,
                    "unit": "C",
                    "source": "apple-hid",
                },
            ],
            "2026-04-01T09:00:02+08:00",
        ),
        (
            {
                "load_1": 4.9,
                "load_5": 4.4,
                "load_15": 3.0,
                "cpu_user_pct": 43.0,
                "cpu_sys_pct": 16.0,
                "cpu_idle_pct": 41.0,
                "physmem_raw": "13.1G used, 4.7G available",
                "thermal_raw": "thermal warning level: 0",
                "thermal_warning": "thermal warning level: 0",
                "performance_warning": "performance warning level: 0",
                "cpu_power_status": "CPU power status: 0",
            },
            [
                {
                    "pid": 4211,
                    "ppid": 1,
                    "user_name": "revol",
                    "cpu_pct": 62.2,
                    "mem_pct": 5.1,
                    "state": "R",
                    "cpu_time_seconds": 166.7,
                    "command_text": "/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
                },
                {
                    "pid": 4302,
                    "ppid": 4211,
                    "user_name": "revol",
                    "cpu_pct": 57.4,
                    "mem_pct": 4.0,
                    "state": "R",
                    "cpu_time_seconds": 88.1,
                    "command_text": "/Applications/Visual Studio Code.app/Contents/MacOS/Code Helper --type=utility --utility-sub-type=node.mojom.NodeService",
                },
                {
                    "pid": 5122,
                    "ppid": 1,
                    "user_name": "revol",
                    "cpu_pct": 36.8,
                    "mem_pct": 7.3,
                    "state": "S",
                    "cpu_time_seconds": 130.0,
                    "command_text": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --type=renderer",
                },
                {
                    "pid": 88,
                    "ppid": 1,
                    "user_name": "_windowserver",
                    "cpu_pct": 27.0,
                    "mem_pct": 1.1,
                    "state": "S",
                    "cpu_time_seconds": 998.0,
                    "command_text": "/System/Library/CoreServices/WindowServer -daemon",
                },
            ],
            [
                {
                    "sensor_name": "CPU Performance Core 4",
                    "metric_name": "temperature",
                    "value": 90.7,
                    "unit": "C",
                    "source": "apple-hid",
                },
                {
                    "sensor_name": "CPU Efficiency Core Cluster",
                    "metric_name": "temperature",
                    "value": 81.6,
                    "unit": "C",
                    "source": "apple-hid",
                },
            ],
            "2026-04-01T09:00:04+08:00",
        ),
    ]

    for sample, processes, sensors, collected_at in samples:
        sample_id = insert_sample(conn, run_id, sample, processes, sensors)
        conn.execute("UPDATE samples SET collected_at = ? WHERE id = ?", (collected_at, sample_id))

    conn.execute(
        "UPDATE runs SET started_at = ?, ended_at = ? WHERE id = ?",
        ("2026-04-01T09:00:00+08:00", "2026-04-01T09:00:06+08:00", run_id),
    )
    conn.commit()
    return conn


def snapshot(
    sample_id: int,
    sample: dict,
    processes: list[dict],
    sensor_samples: list[dict],
) -> dict:
    return {
        "sample_id": sample_id,
        "sample": sample,
        "processes": processes,
        "sensor_samples": sensor_samples,
        "sensor_status": [
            "apple-hid helper available",
            "powermetrics available but needs sudo password",
        ],
        "preferred_temperature": max(sensor_samples, key=lambda item: float(item["value"])),
    }


async def build_collect_ui(summary_text: str, analysis_text: str) -> None:
    sample_rows = [
        (
            {
                "load_1": 2.8,
                "load_5": 2.3,
                "load_15": 1.9,
                "cpu_user_pct": 34.0,
                "cpu_sys_pct": 12.0,
                "cpu_idle_pct": 54.0,
                "physmem_raw": "12.1G used, 5.8G available",
                "thermal_warning": "thermal warning level: 0",
                "performance_warning": "performance warning level: 0",
                "cpu_power_status": "CPU power status: 0",
            },
            [
                {
                    "pid": 4211,
                    "ppid": 1,
                    "user_name": "revol",
                    "cpu_pct": 58.2,
                    "mem_pct": 4.6,
                    "state": "R",
                    "command_text": "/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
                },
                {
                    "pid": 5122,
                    "ppid": 1,
                    "user_name": "revol",
                    "cpu_pct": 41.1,
                    "mem_pct": 7.2,
                    "state": "R",
                    "command_text": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --type=renderer",
                },
                {
                    "pid": 88,
                    "ppid": 1,
                    "user_name": "_windowserver",
                    "cpu_pct": 22.4,
                    "mem_pct": 1.1,
                    "state": "S",
                    "command_text": "/System/Library/CoreServices/WindowServer -daemon",
                },
            ],
            [
                {
                    "sensor_name": "CPU Performance Core 4",
                    "metric_name": "temperature",
                    "value": 82.4,
                    "unit": "C",
                    "source": "apple-hid",
                },
                {
                    "sensor_name": "CPU Efficiency Core Cluster",
                    "metric_name": "temperature",
                    "value": 73.1,
                    "unit": "C",
                    "source": "apple-hid",
                },
            ],
        ),
        (
            {
                "load_1": 5.7,
                "load_5": 4.1,
                "load_15": 2.8,
                "cpu_user_pct": 49.0,
                "cpu_sys_pct": 18.0,
                "cpu_idle_pct": 33.0,
                "physmem_raw": "13.4G used, 4.5G available",
                "thermal_warning": "thermal warning level: 0",
                "performance_warning": "performance warning level: 0",
                "cpu_power_status": "CPU power status: 0",
            },
            [
                {
                    "pid": 4302,
                    "ppid": 4211,
                    "user_name": "revol",
                    "cpu_pct": 68.3,
                    "mem_pct": 3.8,
                    "state": "R",
                    "command_text": "/Applications/Visual Studio Code.app/Contents/MacOS/Code Helper --type=utility --utility-sub-type=node.mojom.NodeService",
                },
                {
                    "pid": 4211,
                    "ppid": 1,
                    "user_name": "revol",
                    "cpu_pct": 74.8,
                    "mem_pct": 4.9,
                    "state": "R",
                    "command_text": "/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
                },
                {
                    "pid": 5122,
                    "ppid": 1,
                    "user_name": "revol",
                    "cpu_pct": 54.0,
                    "mem_pct": 7.4,
                    "state": "R",
                    "command_text": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --type=renderer",
                },
                {
                    "pid": 88,
                    "ppid": 1,
                    "user_name": "_windowserver",
                    "cpu_pct": 33.8,
                    "mem_pct": 1.2,
                    "state": "S",
                    "command_text": "/System/Library/CoreServices/WindowServer -daemon",
                },
            ],
            [
                {
                    "sensor_name": "CPU Performance Core 4",
                    "metric_name": "temperature",
                    "value": 94.2,
                    "unit": "C",
                    "source": "apple-hid",
                },
                {
                    "sensor_name": "CPU Efficiency Core Cluster",
                    "metric_name": "temperature",
                    "value": 84.3,
                    "unit": "C",
                    "source": "apple-hid",
                },
                {
                    "sensor_name": "Battery 1",
                    "metric_name": "temperature",
                    "value": 37.2,
                    "unit": "C",
                    "source": "apple-hid",
                },
            ],
        ),
        (
            {
                "load_1": 4.9,
                "load_5": 4.4,
                "load_15": 3.0,
                "cpu_user_pct": 43.0,
                "cpu_sys_pct": 16.0,
                "cpu_idle_pct": 41.0,
                "physmem_raw": "13.1G used, 4.7G available",
                "thermal_warning": "thermal warning level: 0",
                "performance_warning": "performance warning level: 0",
                "cpu_power_status": "CPU power status: 0",
            },
            [
                {
                    "pid": 4211,
                    "ppid": 1,
                    "user_name": "revol",
                    "cpu_pct": 62.2,
                    "mem_pct": 5.1,
                    "state": "R",
                    "command_text": "/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
                },
                {
                    "pid": 4302,
                    "ppid": 4211,
                    "user_name": "revol",
                    "cpu_pct": 57.4,
                    "mem_pct": 4.0,
                    "state": "R",
                    "command_text": "/Applications/Visual Studio Code.app/Contents/MacOS/Code Helper --type=utility --utility-sub-type=node.mojom.NodeService",
                },
                {
                    "pid": 5122,
                    "ppid": 1,
                    "user_name": "revol",
                    "cpu_pct": 36.8,
                    "mem_pct": 7.3,
                    "state": "S",
                    "command_text": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --type=renderer",
                },
                {
                    "pid": 88,
                    "ppid": 1,
                    "user_name": "_windowserver",
                    "cpu_pct": 27.0,
                    "mem_pct": 1.1,
                    "state": "S",
                    "command_text": "/System/Library/CoreServices/WindowServer -daemon",
                },
            ],
            [
                {
                    "sensor_name": "CPU Performance Core 4",
                    "metric_name": "temperature",
                    "value": 90.7,
                    "unit": "C",
                    "source": "apple-hid",
                },
                {
                    "sensor_name": "CPU Efficiency Core Cluster",
                    "metric_name": "temperature",
                    "value": 81.6,
                    "unit": "C",
                    "source": "apple-hid",
                },
            ],
        ),
    ]

    app = DemoThermTraceApp(
        collect_step=lambda: {},
        interval_sec=2,
        db_path=str(DEMO_DB),
        run_id=1,
        db_summary_provider=lambda: summary_text,
        analysis_provider=lambda: analysis_text,
    )
    async with app.run_test(size=(150, 44)) as pilot:
        for sample_id, (sample, processes, sensor_samples) in enumerate(sample_rows, start=1):
            app.sample_count = sample_id
            app._apply_snapshot(snapshot(sample_id, sample, processes, sensor_samples))
            await pilot.pause(0.05)
        app.save_screenshot(filename="collect-ui.svg", path=str(ASSET_DIR))


def render_analysis_terminal(summary_text: str, analysis_text: str) -> None:
    console = Console(record=True, width=108)
    console.print("[bold cyan]$[/] uv run thermtrace db-summary --run-id 1")
    console.print()
    console.print(Panel.fit(summary_text, title="db-summary", border_style="green"))
    console.print()
    console.print("[bold cyan]$[/] uv run thermtrace analyze --run-id 1")
    console.print()
    console.print(Panel.fit(analysis_text, title="analyze", border_style="red"))
    (ASSET_DIR / "analysis-terminal.svg").write_text(console.export_svg(title="CLI analysis"), encoding="utf-8")


def render_agent_prompt(prompt_text: str) -> None:
    command = "$ uv run thermtrace agent-prompt --run-id 1"
    preview = "\n".join(prompt_text.splitlines()[:24])
    console = Console(record=True, width=108)
    console.print("[bold cyan]" + command + "[/]")
    console.print()
    console.print(
        Panel(
            Syntax(preview, "markdown", theme="ansi_dark", word_wrap=False),
            title="agent-prompt",
            border_style="blue",
        )
    )
    (ASSET_DIR / "agent-prompt.svg").write_text(console.export_svg(title="Agent prompt"), encoding="utf-8")


async def main() -> None:
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    conn = ensure_demo_db()
    try:
        summary = fetch_db_summary(conn, 1)
        summary_text = format_db_summary(summary)
        analysis_text = analyze_run(conn, 1, limit=5)
        prompt_text = build_agent_prompt(DISPLAY_DB_PATH, summary)
        await build_collect_ui(summary_text, analysis_text)
        render_analysis_terminal(summary_text, analysis_text)
        render_agent_prompt(prompt_text)
    finally:
        conn.close()
        for suffix in ("-shm", "-wal"):
            sidecar = DEMO_DB.with_name(DEMO_DB.name + suffix)
            if sidecar.exists():
                sidecar.unlink()


if __name__ == "__main__":
    asyncio.run(main())
