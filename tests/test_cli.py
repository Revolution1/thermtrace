from pathlib import Path

from thermtrace import cli


def test_normalize_argv_defaults_to_collect():
    assert cli.normalize_argv([]) == ["collect"]


def test_normalize_argv_preserves_explicit_args():
    assert cli.normalize_argv(["runs", "--limit", "5"]) == ["runs", "--limit", "5"]
    assert cli.normalize_argv(["vscode", "--limit", "5"]) == ["vscode", "--limit", "5"]
    assert cli.normalize_argv(["diagnose-sensors"]) == ["diagnose-sensors"]


def test_normalize_argv_appends_collect_after_global_options():
    assert cli.normalize_argv(["--db", "/tmp/test.sqlite3"]) == ["--db", "/tmp/test.sqlite3", "collect"]


def test_main_uses_tui_by_default_in_interactive_terminal(monkeypatch, tmp_path):
    calls = {"run_collect_tui": None, "finish_run": None}

    monkeypatch.setattr(cli, "connect_db", lambda db_path: object())
    monkeypatch.setattr(cli, "insert_run", lambda conn, interval, note: 7)
    monkeypatch.setattr(cli, "finish_run", lambda conn, run_id: calls.__setitem__("finish_run", run_id))
    monkeypatch.setattr(cli.signal, "signal", lambda *args, **kwargs: None)
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: True)

    def fake_run_collect_tui(
        collect_step,
        interval_sec,
        db_path,
        run_id,
        duration_sec,
        db_summary_provider,
        analysis_provider,
        finalize_run,
        close_resources,
    ):
        calls["run_collect_tui"] = {
            "interval_sec": interval_sec,
            "db_path": db_path,
            "run_id": run_id,
            "duration_sec": duration_sec,
            "db_summary": db_summary_provider(),
            "analysis": analysis_provider(),
        }
        finalize_run()
        close_resources()

    monkeypatch.setattr(cli, "run_collect_tui", fake_run_collect_tui)
    monkeypatch.setattr(cli.time, "time", lambda: 100.0)
    monkeypatch.setattr(cli, "fetch_db_summary", lambda conn, run_id: {"run_id": run_id, "total_runs": 1, "total_samples": 0, "total_process_rows": 0, "total_sensor_rows": 0, "run_samples": 0, "run_process_rows": 0, "run_sensor_rows": 0, "interval_sec": 5, "first_sample_at": None, "last_sample_at": None, "avg_busy_cpu": None, "peak_busy_cpu": None, "peak_temp": None, "top_command": None, "note": ""})
    monkeypatch.setattr(cli, "format_db_summary", lambda summary: f"run={summary['run_id']}")
    monkeypatch.setattr(cli, "analyze_run", lambda conn, run_id, limit: f"analysis run={run_id} limit={limit}")

    exit_code = cli.main(["--db", str(tmp_path / "test.sqlite3")])

    assert exit_code == 0
    assert calls["run_collect_tui"] == {
        "interval_sec": 2,
        "db_path": str(tmp_path / "test.sqlite3"),
        "run_id": 7,
        "duration_sec": 0,
        "db_summary": "run=7",
        "analysis": "analysis run=7 limit=8",
    }
    assert calls["finish_run"] == 7


def test_main_uses_non_interactive_loop_when_requested(monkeypatch, tmp_path, capsys):
    calls = {"collect_once": 0, "finish_run": None}

    monkeypatch.setattr(cli, "connect_db", lambda db_path: object())
    monkeypatch.setattr(cli, "insert_run", lambda conn, interval, note: 11)
    monkeypatch.setattr(cli, "finish_run", lambda conn, run_id: calls.__setitem__("finish_run", run_id))
    monkeypatch.setattr(cli.signal, "signal", lambda *args, **kwargs: None)
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: True)

    time_values = iter([100.0, 100.0, 106.0])
    monkeypatch.setattr(cli.time, "time", lambda: next(time_values))
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(cli, "utc_now", lambda: "2026-03-31T16:00:00+00:00")
    monkeypatch.setattr(cli, "print_db_summary", lambda conn, run_id: print(f"db-summary run={run_id}"))

    def fake_collect_once(conn, run_id, process_limit):
        calls["collect_once"] += 1
        return {"sample_id": 3}

    monkeypatch.setattr(cli, "collect_once", fake_collect_once)

    exit_code = cli.main(
        ["--db", str(tmp_path / "test.sqlite3"), "collect", "--non-interactive", "--duration", "5"]
    )

    assert exit_code == 0
    assert calls["collect_once"] == 2
    assert calls["finish_run"] == 11
    rendered = capsys.readouterr().out
    assert "Collecting into" in rendered
    assert "sample_id=3" in rendered
    assert "current sample finished" in rendered
    assert "writing final run metadata" in rendered
    assert "closing database connection" in rendered
    assert "Finished run_id=11" in rendered


def test_main_runs_sensor_diagnostics(monkeypatch, tmp_path):
    calls = {"diagnose": 0}

    class FakeConn:
        def close(self):
            return None

    monkeypatch.setattr(cli, "connect_db", lambda db_path: FakeConn())
    monkeypatch.setattr(cli, "print_sensor_diagnostics", lambda: calls.__setitem__("diagnose", calls["diagnose"] + 1))

    exit_code = cli.main(["--db", str(tmp_path / "test.sqlite3"), "diagnose-sensors"])

    assert exit_code == 0
    assert calls["diagnose"] == 1


def test_main_runs_vscode_analysis(monkeypatch, tmp_path):
    calls = {"vscode": None}

    class FakeConn:
        def close(self):
            return None

    monkeypatch.setattr(cli, "connect_db", lambda db_path: FakeConn())
    monkeypatch.setattr(
        cli,
        "print_vscode_analysis",
        lambda conn, run_id, limit: calls.__setitem__("vscode", (run_id, limit)),
    )

    exit_code = cli.main(["--db", str(tmp_path / "test.sqlite3"), "vscode", "--run-id", "9", "--limit", "7"])

    assert exit_code == 0
    assert calls["vscode"] == (9, 7)
