from thermtrace.textual_ui import (
    ThermTraceApp,
    build_sensor_summary,
    classify_process_emphasis,
    compact_command,
    format_compact_time_range,
    format_compact_timestamp,
    render_bar,
    render_line_chart,
    select_processes,
    style_analysis_block,
    style_summary_block,
    styled_process_command,
    summarize_thermal_status,
)


def test_select_processes_filters_and_sorts_by_cpu():
    processes = [
        {"pid": 2, "user_name": "alice", "cpu_pct": 10.0, "mem_pct": 40.0, "command_text": "Slack Helper"},
        {"pid": 1, "user_name": "bob", "cpu_pct": 80.0, "mem_pct": 10.0, "command_text": "Google Chrome"},
        {"pid": 3, "user_name": "alice", "cpu_pct": 30.0, "mem_pct": 20.0, "command_text": "WindowServer"},
    ]

    selected = select_processes(processes, sort_key="cpu", filter_text="alice", limit=10)

    assert [proc["pid"] for proc in selected] == [3, 2]


def test_select_processes_sorts_by_mem_and_pid():
    processes = [
        {"pid": 20, "user_name": "alice", "cpu_pct": 10.0, "mem_pct": 30.0, "command_text": "A"},
        {"pid": 5, "user_name": "bob", "cpu_pct": 80.0, "mem_pct": 10.0, "command_text": "B"},
        {"pid": 9, "user_name": "cara", "cpu_pct": 30.0, "mem_pct": 40.0, "command_text": "C"},
    ]

    by_mem = select_processes(processes, sort_key="mem", filter_text="", limit=10)
    by_pid = select_processes(processes, sort_key="pid", filter_text="", limit=10)

    assert [proc["pid"] for proc in by_mem] == [9, 20, 5]
    assert [proc["pid"] for proc in by_pid] == [5, 9, 20]


def test_compact_command_and_render_bar():
    command = "/Applications/Visual Studio Code.app/Contents/MacOS/Code Helper --type=renderer --very-long-flag=value"
    compact = compact_command(command, width=40)
    bar = render_bar("busy cpu", 50.0, 100.0, width=10)
    plain_bar = bar.plain

    assert compact.startswith("Code")
    assert "..." in compact
    assert "busy cpu" in plain_bar
    assert "50.0" in plain_bar


def test_render_line_chart_renders_points():
    chart = render_line_chart("cpu %", [10.0, 50.0, 30.0, 80.0], width=8, height=4, max_value=100.0)
    plain_chart = chart.plain

    assert "cpu %" in plain_chart
    assert "last= 80.0" in plain_chart
    assert "●" in plain_chart


def test_classify_process_emphasis_distinguishes_hot_and_system_processes():
    hot_proc = {"cpu_pct": 92.0, "mem_pct": 4.0, "command_text": "Google Chrome Helper"}
    system_proc = {"cpu_pct": 12.0, "mem_pct": 2.0, "command_text": "/System/Library/CoreServices/WindowServer"}

    assert classify_process_emphasis(hot_proc) == "critical"
    assert classify_process_emphasis(system_proc) == "system"


def test_styled_process_command_applies_emphasis_style():
    proc = {"cpu_pct": 75.0, "mem_pct": 3.0, "command_text": "/Applications/Slack.app/Contents/MacOS/Slack"}
    text = styled_process_command(proc)

    assert "Slack" in text.plain
    assert text.style == "bold yellow" or any(span.style == "bold yellow" for span in text.spans)


def test_build_sensor_summary_prioritizes_cpu_temperatures():
    text = build_sensor_summary(
        [
            {"sensor_name": "Airport 1", "metric_name": "temperature", "value": 60.5, "unit": "C", "source": "ismc"},
            {"sensor_name": "CPU Performance Core 4", "metric_name": "temperature", "value": 97.0, "unit": "C", "source": "ismc"},
            {"sensor_name": "CPU Efficiency Core Cluster", "metric_name": "temperature", "value": 83.8, "unit": "C", "source": "ismc"},
            {"sensor_name": "Battery 1", "metric_name": "temperature", "value": 35.2, "unit": "C", "source": "ismc"},
        ],
        ["critical temperature detected at CPU Performance Core 4: 97.0C"],
    )

    lines = text.plain.splitlines()

    assert "CPU Performance Core 4" in lines[0]
    assert "CPU Efficiency Core Cluster" in lines[1]
    assert "Airport 1" in lines[2]
    assert "critical temperature detected" in lines[3]


def test_summarize_thermal_status_shortens_pmset_note_lines():
    assert summarize_thermal_status("Note: No thermal warning level has been recorded") == "thermal ok"
    assert summarize_thermal_status("Note: No performance warning level has been recorded") == "performance ok"
    assert summarize_thermal_status("Note: No CPU power status has been recorded") == "power status unavailable"


def test_compact_timestamp_helpers_shorten_iso_dates():
    rendered = format_compact_timestamp("2026-04-01T05:46:55+00:00")
    time_range = format_compact_time_range("2026-04-01T05:46:55+00:00 -> 2026-04-01T06:03:52+00:00")

    assert rendered.startswith("04-01 ")
    assert rendered.count(":") == 2
    assert "04-01 " in time_range
    assert "->" in time_range


def test_style_blocks_make_right_panels_more_compact():
    summary = style_summary_block(
        "\n".join(
            [
                "db totals   runs=7  samples=616  proc_rows=24640  sensors=44352",
                "run 7   samples=174  proc_rows=6960  sensor_rows=12528  interval=5s",
                "time       2026-04-01T05:46:55+00:00 -> 2026-04-01T06:03:52+00:00",
                "busy cpu   avg=19.69  peak=70.62",
            ]
        )
    )
    analysis = style_analysis_block(
        "\n".join(
            [
                "run=7 samples=174 avg_busy_cpu=19.7 high_cpu_cutoff=65.0",
                "temperature_cutoff=90.0",
                "flagged_samples=2 thermal_warning_samples=0",
                "flagged_windows:",
                "sample=31 at=2026-04-01T05:47:10+00:00 busy_cpu=70.6 temp=89.0",
            ]
        )
    )

    assert "db    " in summary.plain
    assert "time   04-01 " in summary.plain
    assert "avg_cpu=19.7" in analysis.plain
    assert "cpu_cut=65.0" in analysis.plain
    assert "flagged=2 thermal_warn=0" in analysis.plain
    assert "at=04-01 " in analysis.plain


def test_style_summary_block_compacts_top_command_row():
    summary = style_summary_block("top cmd    Code Helper avg_cpu=14.1 peak_cpu=145.5 hits=17")

    assert "top   " in summary.plain
    assert "name=Code Helper" in summary.plain
    assert "avg=14.1" in summary.plain
    assert "peak=145.5" in summary.plain


def test_style_analysis_block_limits_suspect_rows_and_drops_cmd_tail():
    analysis = style_analysis_block(
        "\n".join(
            [
                "suspects:",
                "Chrome/Google Chrome avg_cpu=21.0 peak_cpu=80.0 avg_mem=3.0 sample_hits=6 reasons=peak_cpu,recurs_in_hot_windows cmd=/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --type=renderer",
                "Code Helper/Code Helper avg_cpu=15.0 peak_cpu=70.0 avg_mem=2.0 sample_hits=5 reasons=peak_cpu cmd=/Applications/Visual Studio Code.app/Contents/MacOS/Code Helper --type=renderer",
                "WindowServer/WindowServer avg_cpu=11.0 peak_cpu=66.0 avg_mem=1.0 sample_hits=4 reasons=recurs_in_hot_windows cmd=/System/Library/CoreServices/WindowServer -daemon",
                "Slack/Slack avg_cpu=8.0 peak_cpu=40.0 avg_mem=1.0 sample_hits=2 reasons=present_during_heat cmd=/Applications/Slack.app/Contents/MacOS/Slack",
            ]
        )
    )

    plain = analysis.plain
    assert "top suspects" in plain
    assert "cmd=" not in plain
    assert "Slack/Slack" not in plain


def test_collect_loop_shuts_down_after_collection_error():
    app = ThermTraceApp(lambda: None, interval_sec=5, db_path="/tmp/test.sqlite3", run_id=9)
    events = []

    def fail():
        raise RuntimeError("collector exploded")

    app.collect_step = fail
    app.call_from_thread = lambda fn, *args: fn(*args)
    app._apply_error = lambda message: events.append(("error", message))
    app._begin_shutdown = lambda reason: events.append(("shutdown", reason))

    ThermTraceApp.collect_loop.__wrapped__(app)

    assert events == [
        ("error", "collector exploded"),
        ("shutdown", "collector failed: collector exploded"),
    ]
