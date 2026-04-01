import argparse
import signal
import sys
import time
from pathlib import Path
from typing import List, Optional

from .collector import collect_once
from .queries import (
    analyze_run,
    analyze_vscode_run,
    fetch_db_summary,
    format_db_summary,
    print_agent_prompt,
    print_analysis,
    print_db_summary,
    print_hot_samples,
    print_runs,
    print_sample_detail,
    print_sensor_history,
    print_timeline,
    print_top_commands,
    print_vscode_analysis,
)
from .storage import DEFAULT_DB, connect_db, finish_run, insert_run, utc_now
from .sensors import print_sensor_diagnostics
from .textual_ui import run_collect_tui


def normalize_argv(argv: Optional[List[str]] = None) -> List[str]:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        return ["collect"]

    commands = {"collect", "runs", "top", "hot-samples", "sample", "timeline", "sensors", "db-summary", "agent-prompt", "analyze", "vscode", "diagnose-sensors"}
    global_options_with_values = {"--db"}

    idx = 0
    while idx < len(args):
        token = args[idx]
        if token in commands:
            return args
        if token in global_options_with_values:
            idx += 2
            continue
        if token.startswith("-"):
            idx += 1
            continue
        return args

    return [*args, "collect"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Structured macOS process and thermal monitor")
    parser.add_argument("--db", default=str(DEFAULT_DB), help=f"SQLite database path (default: {DEFAULT_DB})")

    sub = parser.add_subparsers(dest="command", required=True)

    collect = sub.add_parser("collect", help="Collect structured samples")
    collect.add_argument("-i", "--interval", type=int, default=2, help="Sampling interval in seconds")
    collect.add_argument("-d", "--duration", type=int, default=0, help="Total duration in seconds, 0 means until Ctrl-C")
    collect.add_argument("--process-limit", type=int, default=40, help="How many CPU-sorted processes to store per sample")
    collect.add_argument("--note", default=None, help="Optional note stored with the run")
    collect.add_argument(
        "--non-interactive",
        action="store_true",
        help="Disable the terminal UI and log samples as plain text",
    )

    runs = sub.add_parser("runs", help="List recent runs")
    runs.add_argument("--limit", type=int, default=20)

    top_cmd = sub.add_parser("top", help="Aggregate hottest commands")
    top_cmd.add_argument("--limit", type=int, default=20)
    top_cmd.add_argument("--since-minutes", type=int, default=None)
    top_cmd.add_argument("--run-id", type=int, default=None)

    hot = sub.add_parser("hot-samples", help="Show busiest samples")
    hot.add_argument("--limit", type=int, default=20)
    hot.add_argument("--run-id", type=int, default=None)

    sample = sub.add_parser("sample", help="Inspect one sample with top processes")
    sample.add_argument("sample_id", type=int)
    sample.add_argument("--process-limit", type=int, default=20)

    timeline = sub.add_parser("timeline", help="Summarize busy CPU by time bucket within a run")
    timeline.add_argument("--run-id", type=int, required=True)
    timeline.add_argument("--bucket-minutes", type=int, default=1)

    sensors = sub.add_parser("sensors", help="Show recorded sensor readings")
    sensors.add_argument("--limit", type=int, default=50)
    sensors.add_argument("--run-id", type=int, default=None)
    sensors.add_argument("--since-minutes", type=int, default=None)
    sensors.add_argument("--metric", default=None, help="Filter by metric name, e.g. temperature")

    db_summary = sub.add_parser("db-summary", help="Show recorded database summary")
    db_summary.add_argument("--run-id", type=int, default=None, help="Run to summarize, defaults to latest run")
    db_summary.add_argument("--watch", type=int, default=0, help="Refresh every N seconds until Ctrl-C")

    agent_prompt = sub.add_parser("agent-prompt", help="Print a reusable prompt for Codex or other agents")
    agent_prompt.add_argument("--run-id", type=int, default=None, help="Run to focus the prompt on, defaults to latest run")

    analyze = sub.add_parser("analyze", help="Analyze likely high CPU and heat culprit processes")
    analyze.add_argument("--run-id", type=int, default=None, help="Run to analyze, defaults to latest run")
    analyze.add_argument("--limit", type=int, default=10, help="How many suspect commands to print")

    vscode = sub.add_parser("vscode", help="Break down VS Code load by role such as window, extension host, and GPU")
    vscode.add_argument("--run-id", type=int, default=None, help="Run to analyze, defaults to latest run")
    vscode.add_argument("--limit", type=int, default=10, help="How many hot samples and top processes to print")

    sub.add_parser("diagnose-sensors", help="Print raw sensor command outputs and parse results")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(normalize_argv(argv))

    db_path = Path(args.db).expanduser()
    conn = connect_db(db_path)
    conn_closed = False

    try:
        if args.command == "collect":
            run_id = insert_run(conn, args.interval, args.note)
            stop = False
            finalized = False
            shutdown_reason = ""

            def finalize_collect(emit_progress: bool) -> None:
                nonlocal finalized
                if finalized:
                    return
                finalized = True
                if emit_progress:
                    print(f"Shutting down run_id={run_id}: writing final run metadata...")
                finish_run(conn, run_id)
                if emit_progress:
                    print(f"Shutting down run_id={run_id}: final metadata committed.")

            def close_connection(emit_progress: bool) -> None:
                nonlocal conn_closed
                if conn_closed:
                    return
                close = getattr(conn, "close", None)
                if emit_progress:
                    print(f"Shutting down run_id={run_id}: closing database connection...")
                if callable(close):
                    close()
                if emit_progress:
                    print(f"Shutting down run_id={run_id}: database connection closed.")
                conn_closed = True

            def handle_stop(signum, frame):
                del signum, frame
                nonlocal stop, shutdown_reason
                stop = True
                shutdown_reason = "signal received"

            signal.signal(signal.SIGINT, handle_stop)
            signal.signal(signal.SIGTERM, handle_stop)

            started = time.time()
            use_tui = sys.stdin.isatty() and sys.stdout.isatty() and not args.non_interactive

            try:
                if use_tui:
                    def collect_step():
                        if stop or (args.duration > 0 and (time.time() - started) >= args.duration):
                            raise StopIteration
                        return collect_once(conn, run_id, args.process_limit)

                    run_collect_tui(
                        collect_step,
                        args.interval,
                        str(db_path),
                        run_id,
                        args.duration,
                        lambda: format_db_summary(fetch_db_summary(conn, run_id)),
                        lambda: analyze_run(conn, run_id, limit=8),
                        lambda: finalize_collect(False),
                        lambda: close_connection(False),
                    )
                else:
                    print(f"Collecting into {db_path} with run_id={run_id}")
                    while not stop:
                        snapshot = collect_once(conn, run_id, args.process_limit)
                        print(f"sample_id={snapshot['sample_id']} ts={utc_now()}")
                        print_db_summary(conn, run_id)
                        if args.duration > 0 and (time.time() - started) >= args.duration:
                            shutdown_reason = "duration reached"
                            break
                        time.sleep(args.interval)
            finally:
                if not use_tui and shutdown_reason:
                    print(f"Shutting down run_id={run_id}: {shutdown_reason}, current sample finished.")
                finalize_collect(not use_tui)
                close_connection(not use_tui)
                print(f"Finished run_id={run_id}")
            return 0

        if args.command == "runs":
            print_runs(conn, args.limit)
            return 0

        if args.command == "top":
            print_top_commands(conn, args.limit, args.since_minutes, args.run_id)
            return 0

        if args.command == "hot-samples":
            print_hot_samples(conn, args.limit, args.run_id)
            return 0

        if args.command == "sample":
            print_sample_detail(conn, args.sample_id, args.process_limit)
            return 0

        if args.command == "timeline":
            print_timeline(conn, args.run_id, args.bucket_minutes)
            return 0

        if args.command == "sensors":
            print_sensor_history(conn, args.limit, args.run_id, args.since_minutes, args.metric)
            return 0

        if args.command == "db-summary":
            while True:
                print_db_summary(conn, args.run_id)
                if args.watch <= 0:
                    break
                time.sleep(args.watch)
            return 0

        if args.command == "agent-prompt":
            print_agent_prompt(str(db_path), conn, args.run_id)
            return 0

        if args.command == "analyze":
            print_analysis(conn, args.run_id, args.limit)
            return 0

        if args.command == "vscode":
            print_vscode_analysis(conn, args.run_id, args.limit)
            return 0

        if args.command == "diagnose-sensors":
            print_sensor_diagnostics()
            return 0

        parser.error("unknown command")
        return 2
    finally:
        if not conn_closed:
            close = getattr(conn, "close", None)
            if callable(close):
                close()


if __name__ == "__main__":
    sys.exit(main())
