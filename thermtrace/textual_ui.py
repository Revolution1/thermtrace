import signal
import threading
import time
import datetime as dt
from pathlib import Path
import re
from typing import Callable, Dict, List, Optional

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable, Footer, Header, Static

from .storage import utc_now


def select_processes(
    processes: List[Dict[str, object]],
    sort_key: str,
    filter_text: str,
    limit: int,
) -> List[Dict[str, object]]:
    query = filter_text.strip().lower()
    filtered = []
    for proc in processes:
        haystacks = [
            str(proc.get("command_text", "")).lower(),
            str(proc.get("user_name", "")).lower(),
            str(proc.get("pid", "")).lower(),
        ]
        if query and not any(query in haystack for haystack in haystacks):
            continue
        filtered.append(proc)

    if sort_key == "mem":
        filtered.sort(
            key=lambda proc: (
                -float(proc.get("mem_pct", 0.0)),
                -float(proc.get("cpu_pct", 0.0)),
                int(proc.get("pid", 0)),
            )
        )
    elif sort_key == "pid":
        filtered.sort(key=lambda proc: (int(proc.get("pid", 0)),))
    else:
        filtered.sort(
            key=lambda proc: (
                -float(proc.get("cpu_pct", 0.0)),
                -float(proc.get("mem_pct", 0.0)),
                int(proc.get("pid", 0)),
            )
        )

    return filtered[:limit]


def compact_command(command_text: str, width: int = 96) -> str:
    normalized = " ".join(command_text.split())
    if len(normalized) <= width:
        return normalized
    executable_match = re.search(r"/MacOS/([^/\s]+(?:\s+[^/\s]+)?)", normalized)
    if executable_match:
        argv0 = executable_match.group(1)
    else:
        argv0 = Path(normalized.split()[0]).name if normalized else ""
    tail_budget = max(width - len(argv0) - 6, 12)
    tail = normalized[-tail_budget:]
    return f"{argv0} ... {tail}"


def label_text(label: str, width: int = 10) -> Text:
    return Text(f"{label:<{width}}", style="bold bright_cyan")


def classify_cpu_style(value: Optional[float]) -> str:
    if value is None:
        return "dim"
    if value >= 85.0:
        return "bold red"
    if value >= 60.0:
        return "bold yellow"
    if value >= 30.0:
        return "bold green"
    return "bold cyan"


def classify_temp_style(value: Optional[float]) -> str:
    if value is None:
        return "dim"
    if value >= 90.0:
        return "bold red"
    if value >= 80.0:
        return "bold yellow"
    if value >= 65.0:
        return "bold green"
    return "bold cyan"


def classify_load_style(value: Optional[float]) -> str:
    if value is None:
        return "dim"
    if value >= 8.0:
        return "bold red"
    if value >= 4.0:
        return "bold yellow"
    if value >= 2.0:
        return "bold green"
    return "bold cyan"


def classify_status_style(value: str) -> str:
    normalized = value.strip().lower()
    if normalized in {"-", "", "none"} or normalized.endswith(": 0"):
        return "green"
    if "warning" in normalized:
        return "bold yellow"
    return "bold cyan"


def classify_mem_style(value: Optional[float]) -> str:
    if value is None:
        return "dim"
    if value >= 25.0:
        return "bold red"
    if value >= 15.0:
        return "bold yellow"
    if value >= 8.0:
        return "bold green"
    return "white"


def classify_process_emphasis(proc: Dict[str, object]) -> str:
    cpu_pct = float(proc.get("cpu_pct", 0.0) or 0.0)
    mem_pct = float(proc.get("mem_pct", 0.0) or 0.0)
    command_text = str(proc.get("command_text", "")).lower()
    command_name = compact_command(str(proc.get("command_text", "")), width=32).lower()
    system_markers = ("windowserver", "kernel_task", "mds", "mdworker", "launchd")

    if cpu_pct >= 85.0 or mem_pct >= 25.0:
        return "critical"
    if cpu_pct >= 60.0 or mem_pct >= 15.0:
        return "hot"
    if any(marker in command_text or marker in command_name for marker in system_markers):
        return "system"
    if cpu_pct >= 30.0 or mem_pct >= 8.0:
        return "warm"
    return "normal"


def styled_process_command(proc: Dict[str, object]) -> Text:
    emphasis = classify_process_emphasis(proc)
    command = compact_command(str(proc.get("command_text", "")))
    style = {
        "critical": "bold red",
        "hot": "bold yellow",
        "system": "bold cyan",
        "warm": "green",
        "normal": "white",
    }[emphasis]
    return Text(command, style=style)


def styled_process_user(user_name: object, emphasis: str) -> Text:
    if emphasis == "system":
        return Text(str(user_name)[:12], style="bold cyan")
    return Text(str(user_name)[:12], style="white")


def styled_process_state(state: object, emphasis: str) -> Text:
    style = {
        "critical": "bold red",
        "hot": "bold yellow",
        "system": "bold cyan",
        "warm": "green",
        "normal": "grey70",
    }[emphasis]
    return Text(str(state)[:2], style=style)


def styled_process_pid(pid: object, emphasis: str) -> Text:
    style = {
        "critical": "bold red",
        "hot": "yellow",
        "system": "cyan",
        "warm": "green",
        "normal": "grey70",
    }[emphasis]
    return Text(str(int(pid)), style=style)


def render_bar(label: str, value: Optional[float], max_value: float, width: int = 18) -> Text:
    metric_style = classify_temp_style(value) if "temp" in label.lower() else classify_load_style(value) if "load" in label.lower() else classify_cpu_style(value)
    text = Text()
    text.append_text(label_text(label, width=8))
    text.append(" ")
    if value is None:
        text.append("[", style="dim")
        text.append("n/a".ljust(width), style="dim")
        text.append("]", style="dim")
        return text
    safe_max = max(max_value, 1.0)
    ratio = max(0.0, min(value / safe_max, 1.0))
    filled = int(round(width * ratio))
    text.append("[", style="dim")
    text.append("█" * filled, style=metric_style)
    text.append("░" * (width - filled), style="grey35")
    text.append("]", style="dim")
    text.append(" ")
    text.append(f"{value:>6.1f}", style=metric_style)
    return text


def render_trend(values: List[float], width: int = 24) -> str:
    if not values:
        return "." * width
    charset = "._-:=+*#%@"
    trimmed = values[-width:]
    lo = min(trimmed)
    hi = max(trimmed)
    if hi <= lo:
        return charset[0] * len(trimmed)
    rendered = []
    for value in trimmed:
        index = int((value - lo) / (hi - lo) * (len(charset) - 1))
        rendered.append(charset[index])
    return "".join(rendered)


def render_line_chart(
    title: str,
    values: List[float],
    width: int = 34,
    height: int = 5,
    max_value: Optional[float] = None,
) -> Text:
    trimmed = values[-width:] if values else [0.0]
    lo = min(trimmed)
    hi = max(trimmed)
    if max_value is not None:
        lo = min(lo, 0.0)
        hi = max(hi, max_value)
    if hi <= lo:
        hi = lo + 1.0

    cols = min(width, max(1, len(trimmed)))
    if len(trimmed) == 1:
        x_positions = [cols - 1]
    else:
        x_positions = [round(index * (cols - 1) / (len(trimmed) - 1)) for index in range(len(trimmed))]

    grid = [["·" for _ in range(cols)] for _ in range(height)]

    def to_row(value: float) -> int:
        ratio = max(0.0, min((value - lo) / (hi - lo), 1.0))
        return height - 1 - round(ratio * (height - 1))

    prev_x = None
    prev_y = None
    for x, value in zip(x_positions, trimmed):
        y = to_row(float(value))
        if prev_x is not None and prev_y is not None:
            steps = max(abs(x - prev_x), abs(y - prev_y), 1)
            for step in range(steps + 1):
                xi = round(prev_x + (x - prev_x) * step / steps)
                yi = round(prev_y + (y - prev_y) * step / steps)
                grid[yi][xi] = "•"
        grid[y][x] = "●"
        prev_x = x
        prev_y = y

    latest = trimmed[-1]
    metric_style = classify_temp_style(latest) if "temp" in title.lower() else classify_cpu_style(latest)
    text = Text()
    text.append_text(label_text(title, width=8))
    text.append(" ")
    text.append("last=", style="grey70")
    text.append(f"{latest:>5.1f}", style=metric_style)
    text.append(" ")
    text.append("min=", style="grey70")
    text.append(f"{min(trimmed):>5.1f}", style="cyan")
    text.append(" ")
    text.append("max=", style="grey70")
    text.append(f"{max(trimmed):>5.1f}", style=metric_style)
    for row in grid:
        text.append("\n")
        for char in row:
            if char == "·":
                text.append(char, style="grey19")
            elif char == "●":
                text.append(char, style=metric_style)
            else:
                text.append(char, style="grey58")
    return text


def build_sensor_summary(sensor_samples: List[Dict[str, object]], sensor_status: List[str]) -> Text:
    def sensor_rank(item: Dict[str, object]) -> tuple:
        metric_name = str(item.get("metric_name") or "")
        sensor_name = str(item.get("sensor_name") or "")
        value = float(item.get("value") or 0.0)
        is_temperature = metric_name == "temperature"
        is_cpu = any(
            token in sensor_name.lower()
            for token in (
                "cpu efficiency",
                "cpu performance",
                "cpu super core",
                "cpu",
                "tdie",
                "tdev",
                "e-core",
                "p-core",
                "efficiency",
                "performance",
            )
        )
        if is_temperature and is_cpu:
            bucket = 0
        elif is_temperature:
            bucket = 1
        else:
            bucket = 2
        return (bucket, -value, sensor_name.lower())

    text = Text()
    if sensor_samples:
        ranked_samples = sorted(sensor_samples, key=sensor_rank)
        for index, item in enumerate(ranked_samples[:3]):
            if index:
                text.append("\n")
            value = float(item["value"])
            unit = item.get("unit") or ""
            metric_style = classify_temp_style(value) if item.get("metric_name") == "temperature" else "bold green"
            text.append(str(item["source"]), style="bold white")
            text.append(" ", style="dim")
            sensor_name = str(item["sensor_name"])
            sensor_style = "bold white" if sensor_rank(item)[0] == 0 else "grey70"
            text.append(sensor_name, style=sensor_style)
            text.append(" ", style="dim")
            text.append(str(item["metric_name"]), style="bright_cyan")
            text.append("=", style="grey50")
            text.append(f"{value:.1f}{unit}", style=metric_style)
        if sensor_status:
            for status in sensor_status[:2]:
                text.append("\n")
                is_alert = any(token in status.lower() for token in ("critical", "out of plausible range", "overrides", "disagree"))
                text.append(("alert" if is_alert else "status").ljust(8), style="bold red" if is_alert else "bold grey70")
                text.append(status, style="bold red" if is_alert else "grey54")
        return text
    if sensor_status:
        for index, status in enumerate(sensor_status[:3]):
            if index:
                text.append("\n")
            is_alert = any(token in status.lower() for token in ("critical", "out of plausible range", "overrides", "disagree"))
            text.append(("alert" if is_alert else "status").ljust(8), style="bold red" if is_alert else "bold grey70")
            text.append(status, style="bold red" if is_alert else "grey54")
        return text
    text.append("No sensor source detected.", style="grey50")
    return text


def preferred_temperature_text(preferred_temperature: Optional[Dict[str, object]]) -> Text:
    text = Text()
    if preferred_temperature is None:
        text.append("temp source unknown", style="grey50")
        return text
    value = float(preferred_temperature["value"])
    source = str(preferred_temperature.get("source") or "unknown")
    sensor_name = str(preferred_temperature.get("sensor_name") or "unknown")
    text.append("temp source", style="bold bright_cyan")
    text.append(" ")
    text.append(source, style="bold white")
    text.append(" ")
    text.append(sensor_name, style="white")
    text.append(" ")
    text.append(f"{value:.1f}C", style=classify_temp_style(value))
    return text


def summarize_thermal_status(value: object) -> str:
    rendered = "-" if value in (None, "") else str(value).strip()
    lowered = rendered.lower()
    if lowered.startswith("note: no "):
        if "thermal warning level" in lowered:
            return "thermal ok"
        if "performance warning level" in lowered:
            return "performance ok"
        if "cpu power status" in lowered:
            return "power status unavailable"
    if lowered.endswith(": 0"):
        if "thermal warning level" in lowered:
            return "thermal ok"
        if "performance warning level" in lowered:
            return "performance ok"
        if "cpu power status" in lowered:
            return "power ok"
    return rendered


def build_status_line(label: str, value: object, style: Optional[str] = None) -> Text:
    text = Text()
    text.append_text(label_text(label))
    text.append(" ")
    rendered = "-" if value in (None, "") else str(value)
    text.append(rendered, style=style or classify_status_style(rendered))
    return text


def format_compact_timestamp(value: str) -> str:
    raw = value.strip()
    if raw in {"", "-"}:
        return "-"
    try:
        parsed = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return raw
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone()
        tz_name = parsed.tzname() or ""
        return f"{parsed:%m-%d %H:%M:%S} {tz_name}".strip()
    return parsed.strftime("%m-%d %H:%M:%S")


def format_compact_time_range(value: str) -> str:
    if "->" not in value:
        return format_compact_timestamp(value)
    start_raw, end_raw = [part.strip() for part in value.split("->", 1)]
    return f"{format_compact_timestamp(start_raw)} -> {format_compact_timestamp(end_raw)}"


def append_metric_tokens(text: Text, content: str, default_style: str = "white") -> None:
    for index, token in enumerate(content.split()):
        if index:
            text.append(" ")
        if "=" in token:
            key, value = token.split("=", 1)
            key_style = "grey54"
            value_style = default_style
            key_lower = key.lower()
            if any(marker in key_lower for marker in ("temp",)):
                value_style = classify_temp_style(float(value)) if value not in {"-", "not_available"} else "grey58"
            elif any(marker in key_lower for marker in ("cpu", "peak", "avg")):
                try:
                    value_style = classify_cpu_style(float(value))
                except ValueError:
                    value_style = default_style
            elif any(marker in key_lower for marker in ("samples", "hits", "rows", "runs", "vars")):
                value_style = "bold white"
            elif any(marker in key_lower for marker in ("cmd", "why")):
                value_style = "white"
            elif value in {"-", "not_available"}:
                value_style = "grey58"
            text.append(f"{key}=", style=key_style)
            text.append(value, style=value_style)
            continue
        text.append(token, style=default_style)


def compact_family_name(value: str, width: int = 18) -> str:
    normalized = " ".join(value.split())
    if len(normalized) <= width:
        return normalized
    if "/" in normalized:
        normalized = normalized.split("/", 1)[0]
    if len(normalized) <= width:
        return normalized
    return normalized[: max(8, width - 1)] + "…"


def style_summary_block(raw: str) -> Text:
    text = Text()
    key_map = {
        "db totals": "db",
        "run": "run",
        "time": "time",
        "busy cpu": "cpu",
        "peak temp": "temp",
        "top cmd": "top",
        "note": "note",
    }
    for index, line in enumerate(raw.splitlines()):
        if index:
            text.append("\n")
        stripped = line.strip()
        if not stripped:
            continue
        key = None
        rest = stripped
        for prefix in key_map:
            if stripped.startswith(prefix):
                key = prefix
                rest = stripped[len(prefix):].strip()
                break
        label = key_map.get(key or "", (key or stripped.split(None, 1)[0])[:9])
        text.append(label.ljust(6), style="bold bright_cyan")
        text.append(" ")
        value_style = "white"
        rendered = rest
        if key == "time":
            rendered = format_compact_time_range(rest)
            value_style = "grey70"
        elif key == "peak temp":
            match = re.search(r"(-?\d+(?:\.\d+)?)", stripped)
            value_style = classify_temp_style(float(match.group(1))) if match else "white"
        elif key == "busy cpu":
            value_style = "bold yellow"
        elif key == "top cmd":
            top_match = re.match(r"(.+?)\s+avg_cpu=(\S+)\s+peak_cpu=(\S+)\s+hits=(\S+)", rendered)
            if top_match:
                rendered = (
                    f"name={compact_family_name(top_match.group(1), width=16)} "
                    f"avg={top_match.group(2)} peak={top_match.group(3)} hits={top_match.group(4)}"
                )
            value_style = "bold green"
        if key in {"db totals", "run", "busy cpu", "top cmd"}:
            append_metric_tokens(text, rendered, default_style=value_style)
        else:
            text.append(rendered, style=value_style)
    return text


def style_analysis_block(raw: str) -> Text:
    text = Text()
    suspect_count = 0
    for index, line in enumerate(raw.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        if text.plain:
            text.append("\n")
        if stripped.endswith(":"):
            if stripped == "suspects:":
                text.append("top suspects", style="bold bright_cyan")
                continue
            text.append(stripped, style="bold bright_cyan")
            continue
        if stripped.startswith("summary:"):
            text.append("summary".ljust(10), style="bold bright_cyan")
            text.append(" ")
            text.append(stripped.split(":", 1)[1].strip(), style="bold yellow")
            continue
        if stripped.startswith("run="):
            compact = re.sub(
                r"high_cpu_cutoff=",
                "cpu_cut=",
                stripped,
            )
            compact = compact.replace("avg_busy_cpu=", "avg_cpu=")
            append_metric_tokens(text, compact)
            continue
        if stripped.startswith("temperature_cutoff="):
            compact = stripped.replace("temperature_cutoff=", "temp_cut=")
            append_metric_tokens(text, compact)
            continue
        if stripped.startswith("flagged_samples="):
            compact = stripped.replace("flagged_samples=", "flagged=").replace("thermal_warning_samples=", "thermal_warn=")
            append_metric_tokens(text, compact)
            continue
        if stripped.startswith("sample="):
            compact = re.sub(
                r"at=([0-9T:+-]+)",
                lambda match: f"at={format_compact_timestamp(match.group(1))}",
                stripped,
            )
            compact = compact.replace("busy_cpu=", "cpu=").replace("temp=", "temp=")
            append_metric_tokens(text, compact, default_style="grey70")
            continue
        if "avg_cpu_sum=" in stripped:
            family = stripped.split(None, 1)[0]
            rest = stripped[len(family):].strip()
            rest = rest.replace("avg_cpu_sum=", "avg=").replace("peak_cpu=", "peak=").replace("avg_mem_sum=", "mem=").replace("sample_hits=", "hits=").replace("variants=", "vars=")
            text.append(compact_family_name(family, width=12).ljust(12), style="bold white")
            text.append(" ")
            append_metric_tokens(text, rest)
            continue
        if "avg_cpu=" in stripped:
            if suspect_count >= 3:
                continue
            family, _, rest = stripped.partition(" ")
            rest = re.sub(r"\s+cmd=.*$", "", rest)
            rest = rest.replace("avg_cpu=", "avg=").replace("peak_cpu=", "peak=").replace("avg_mem=", "mem=").replace("sample_hits=", "hits=").replace("reasons=", "why=")
            family_label, _, short_name = family.partition("/")
            lead = compact_family_name(family_label, width=10)
            if short_name:
                lead = f"{lead}/{compact_family_name(short_name, width=8)}"
            text.append(lead, style="bold white")
            if rest:
                text.append(" ")
                append_metric_tokens(text, rest, default_style="grey70")
            suspect_count += 1
            continue
        text.append(stripped, style="white")
    return text


class ThermTraceApp(App[None]):
    BINDINGS = [
        ("q", "quit_app", "Quit"),
        ("ctrl+c", "quit_app", "Quit"),
        ("c", "sort_cpu", "Sort CPU"),
        ("m", "sort_mem", "Sort Mem"),
        ("p", "sort_pid", "Sort PID"),
        ("/", "toggle_filter_mode", "Filter"),
        ("escape", "clear_filter_or_exit_mode", "Clear Filter"),
        ("backspace", "backspace_filter", "Backspace"),
    ]

    CSS = """
    Screen {
        layout: vertical;
    }

    #top {
        height: 22;
        layout: horizontal;
    }

    .panel {
        padding: 0 1;
        border: solid $accent;
    }

    #main {
        width: 1fr;
        margin-right: 1;
    }

    #summary {
        height: 8;
    }

    #charts {
        height: 1fr;
        border: solid $primary;
        margin-top: 1;
    }

    #dbstats {
        border: solid $success;
        height: 9;
    }

    #right {
        width: 38;
    }

    #suspects {
        height: 1fr;
        margin-top: 1;
        border: solid $error;
    }

    #filter {
        height: 3;
        border: solid $warning;
        padding: 0 1;
        margin-top: 1;
    }

    #sensors {
        height: 4;
        border: solid $secondary;
        padding: 0 1;
        margin-top: 1;
    }

    #processes {
        height: 1fr;
        margin-top: 1;
    }
    """

    def __init__(
        self,
        collect_step: Callable[[], Dict[str, object]],
        interval_sec: int,
        db_path: str,
        run_id: int,
        duration_sec: int = 0,
        db_summary_provider: Optional[Callable[[], str]] = None,
        analysis_provider: Optional[Callable[[], str]] = None,
        finalize_run: Optional[Callable[[], None]] = None,
        close_resources: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__()
        self.collect_step = collect_step
        self.interval_sec = interval_sec
        self.db_path = db_path
        self.run_id = run_id
        self.duration_sec = duration_sec
        self.db_summary_provider = db_summary_provider
        self.analysis_provider = analysis_provider
        self.finalize_run = finalize_run
        self.close_resources = close_resources
        self.started = time.time()
        self.sample_count = 0
        self.last_error = ""
        self._stop_event = threading.Event()
        self.sort_key = "cpu"
        self.filter_text = ""
        self.filter_mode = False
        self.latest_snapshot: Dict[str, object] = {}
        self.busy_cpu_history: List[float] = []
        self.load_history: List[float] = []
        self.temp_history: List[float] = []
        self.latest_db_summary = "Waiting for first persisted sample..."
        self.latest_analysis = "Waiting for first hot-window analysis..."
        self.shutting_down = False
        self.shutdown_message = ""

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="top"):
            with Vertical(id="main"):
                yield Static("Waiting for first sample...", id="summary", classes="panel")
                yield Static("", id="charts", classes="panel")
            with Vertical(id="right"):
                yield Static(self.latest_db_summary, id="dbstats", classes="panel")
                yield Static(self.latest_analysis, id="suspects", classes="panel")
        yield Static("", id="filter")
        yield Static("", id="sensors")
        yield DataTable(id="processes")
        yield Footer()

    def on_mount(self) -> None:
        self.title = "thermtrace"
        self.sub_title = f"run={self.run_id} interval={self.interval_sec}s"
        self._configure_table()
        self._refresh_filter()
        self._install_signal_handlers()
        self.collect_loop()

    def _install_signal_handlers(self) -> None:
        def handle_signal(signum, frame):
            del signum, frame
            self.call_from_thread(self.action_quit_app)

        signal.signal(signal.SIGINT, handle_signal)
        signal.signal(signal.SIGTERM, handle_signal)

    def _configure_table(self) -> None:
        table = self.query_one("#processes", DataTable)
        table.cursor_type = "row"
        table.zebra_stripes = True
        table.add_columns("PID", "USER", "CPU%", "MEM%", "ST", "COMMAND")

    def action_quit_app(self) -> None:
        self._begin_shutdown("signal received, stopping collection")

    def _begin_shutdown(self, reason: str) -> None:
        if self.shutting_down:
            return
        self.shutting_down = True
        self._stop_event.set()
        self.shutdown_message = reason
        self._refresh_shutdown_status("waiting for current sample to finish")
        self.finalize_and_exit()

    def _refresh_shutdown_status(self, stage: str) -> None:
        status = Text()
        status.append_text(build_status_line("run", self.run_id, style="bold white"))
        status.append("\n")
        status.append_text(build_status_line("status", "shutting down", style="bold yellow"))
        status.append("\n")
        status.append_text(build_status_line("stage", stage, style="white"))
        status.append("\n")
        status.append_text(build_status_line("reason", self.shutdown_message or "-", style="grey70"))
        status.append("\n")
        status.append_text(build_status_line("at", utc_now(), style="grey70"))
        self.query_one("#summary", Static).update(status)

        filter_text = Text()
        filter_text.append("SHUTDOWN MODE", style="bold yellow")
        filter_text.append("   ")
        filter_text.append(stage, style="bold white")
        filter_text.append("\n")
        filter_text.append("Please wait. Finalizing run metadata and closing cleanly.", style="grey62")
        self.query_one("#filter", Static).update(filter_text)

    def action_sort_cpu(self) -> None:
        self.sort_key = "cpu"
        self._refresh_processes()
        self._refresh_filter()

    def action_sort_mem(self) -> None:
        self.sort_key = "mem"
        self._refresh_processes()
        self._refresh_filter()

    def action_sort_pid(self) -> None:
        self.sort_key = "pid"
        self._refresh_processes()
        self._refresh_filter()

    def action_toggle_filter_mode(self) -> None:
        self.filter_mode = True
        self._refresh_filter()

    def action_clear_filter_or_exit_mode(self) -> None:
        if self.filter_text:
            self.filter_text = ""
            self._refresh_processes()
        self.filter_mode = False
        self._refresh_filter()

    def action_backspace_filter(self) -> None:
        if not self.filter_mode or not self.filter_text:
            return
        self.filter_text = self.filter_text[:-1]
        self._refresh_processes()
        self._refresh_filter()

    def on_key(self, event) -> None:
        if not self.filter_mode:
            return
        if len(event.character or "") == 1 and event.character.isprintable():
            self.filter_text += event.character
            self._refresh_processes()
            self._refresh_filter()
            event.stop()

    @work(thread=True, exclusive=True)
    def collect_loop(self) -> None:
        while not self._stop_event.is_set():
            if self.duration_sec > 0 and (time.time() - self.started) >= self.duration_sec:
                self.call_from_thread(self._begin_shutdown, "duration reached, finishing run")
                return

            try:
                snapshot = self.collect_step()
                self.sample_count += 1
                self.last_error = ""
                self.call_from_thread(self._apply_snapshot, snapshot)
            except StopIteration:
                self.call_from_thread(self._begin_shutdown, "collector requested stop")
                return
            except Exception as exc:  # pragma: no cover
                self.last_error = str(exc)
                self.call_from_thread(self._apply_error, self.last_error)
                self.call_from_thread(self._begin_shutdown, f"collector failed: {exc}")
                return

            deadline = time.time() + self.interval_sec
            while time.time() < deadline and not self._stop_event.is_set():
                time.sleep(0.1)

    @work(thread=True, exclusive=True)
    def finalize_and_exit(self) -> None:
        try:
            self.call_from_thread(self._refresh_shutdown_status, "writing run end time")
            if self.finalize_run is not None:
                self.finalize_run()
            self.call_from_thread(self._refresh_shutdown_status, "closing database connection")
            if self.close_resources is not None:
                self.close_resources()
            self.call_from_thread(self._refresh_shutdown_status, "shutdown complete, exiting ui")
            time.sleep(0.25)
        except Exception as exc:  # pragma: no cover
            self.call_from_thread(self._apply_error, f"shutdown failed: {exc}")
            time.sleep(0.5)
        finally:
            self.call_from_thread(self.exit)

    def _apply_error(self, message: str) -> None:
        error_text = Text()
        error_text.append_text(build_status_line("run", self.run_id, style="bold white"))
        error_text.append("\n")
        error_text.append_text(build_status_line("status", "error", style="bold red"))
        error_text.append("\n")
        error_text.append_text(build_status_line("message", message, style="yellow"))
        error_text.append("\n")
        error_text.append_text(build_status_line("at", utc_now(), style="grey70"))
        self.query_one("#summary", Static).update(error_text)

    def _apply_snapshot(self, snapshot: Dict[str, object]) -> None:
        self.latest_snapshot = snapshot
        sample = snapshot.get("sample", {})
        sensor_samples: List[Dict[str, object]] = snapshot.get("sensor_samples", [])
        sensor_status: List[str] = snapshot.get("sensor_status", [])
        preferred_temperature: Optional[Dict[str, object]] = snapshot.get("preferred_temperature")
        sample_id = snapshot.get("sample_id", "-")

        busy_cpu = float(sample.get("cpu_user_pct") or 0.0) + float(sample.get("cpu_sys_pct") or 0.0)
        load_1 = float(sample.get("load_1") or 0.0)
        self.busy_cpu_history.append(busy_cpu)
        self.load_history.append(load_1)
        temp = float(preferred_temperature["value"]) if preferred_temperature is not None else None
        if temp is not None:
            self.temp_history.append(temp)
        if self.db_summary_provider is not None:
            self.latest_db_summary = self.db_summary_provider()
        if self.analysis_provider is not None:
            self.latest_analysis = self.analysis_provider()

        summary_text = Text()
        header = Text()
        header.append_text(label_text("run", width=4))
        header.append(f" {self.run_id}   ", style="bold white")
        header.append_text(label_text("sample", width=7))
        header.append(f" {sample_id}   ", style="bold white")
        header.append_text(label_text("samples", width=8))
        header.append(f" {self.sample_count}   ", style="bold white")
        header.append_text(label_text("interval", width=9))
        header.append(f" {self.interval_sec}s", style="grey70")
        summary_text.append_text(header)
        summary_text.append("\n")
        summary_text.append_text(build_status_line("load avg", f"{sample.get('load_1')} / {sample.get('load_5')} / {sample.get('load_15')}", style=classify_load_style(load_1)))
        summary_text.append("\n")
        cpu_split = Text()
        cpu_split.append_text(label_text("cpu split"))
        cpu_split.append(" ")
        cpu_split.append(f"{sample.get('cpu_user_pct')} user", style=classify_cpu_style(float(sample.get("cpu_user_pct") or 0.0)))
        cpu_split.append("   ")
        cpu_split.append(f"{sample.get('cpu_sys_pct')} sys", style="bold yellow")
        cpu_split.append("   ")
        cpu_split.append(f"{sample.get('cpu_idle_pct')} idle", style="bold cyan")
        summary_text.append_text(cpu_split)
        summary_text.append("\n")
        temp_line = Text()
        temp_line.append_text(label_text("temp"))
        temp_line.append(" ")
        if preferred_temperature is None:
            temp_line.append("unknown", style="grey58")
        else:
            temp_value = float(preferred_temperature["value"])
            temp_line.append(f"{temp_value:.1f}C", style=classify_temp_style(temp_value))
            temp_line.append("  ", style="dim")
            temp_line.append(str(preferred_temperature.get("sensor_name") or "unknown"), style="white")
        summary_text.append_text(temp_line)
        summary_text.append("\n")
        summary_text.append_text(
            build_status_line(
                "thermal",
                summarize_thermal_status(sample.get("thermal_warning") or "-"),
            )
        )
        summary_text.append("\n")
        perf_power = Text()
        perf_power.append_text(label_text("perf/power"))
        perf_power.append(" ")
        perf_value = summarize_thermal_status(sample.get("performance_warning") or "-")
        power_value = summarize_thermal_status(sample.get("cpu_power_status") or "-")
        perf_power.append(str(perf_value), style=classify_status_style(str(perf_value)))
        perf_power.append("   ")
        perf_power.append(str(power_value), style=classify_status_style(str(power_value)))
        summary_text.append_text(perf_power)
        summary_text.append("\n")
        summary_text.append_text(build_status_line("memory", sample.get("physmem_raw") or "-", style="white"))
        summary_text.append("\n")
        summary_text.append_text(build_status_line("updated", utc_now(), style="grey70"))
        self.query_one("#summary", Static).update(summary_text)

        chart_text = Text()
        chart_text.append_text(render_bar("busy cpu", busy_cpu, 100.0))
        chart_text.append("\n")
        chart_text.append_text(render_bar("load 1", load_1, 12.0))
        chart_text.append("\n")
        chart_text.append_text(render_bar("temp", temp if temp is not None else (self.temp_history[-1] if self.temp_history else None), 100.0))
        chart_text.append("\n\n")
        chart_text.append_text(render_line_chart("cpu %", self.busy_cpu_history, width=34, height=5, max_value=100.0))
        chart_text.append("\n\n")
        chart_text.append_text(render_line_chart("temp C", self.temp_history, width=34, height=5, max_value=110.0))
        self.query_one("#charts", Static).update(chart_text)
        self.query_one("#dbstats", Static).update(style_summary_block(self.latest_db_summary))
        self.query_one("#suspects", Static).update(style_analysis_block(self.latest_analysis))

        sensor_text = Text()
        sensor_text.append_text(preferred_temperature_text(preferred_temperature))
        sensor_text.append("\n")
        sensor_text.append_text(build_sensor_summary(sensor_samples, sensor_status))
        self.query_one("#sensors", Static).update(sensor_text)
        self._refresh_filter()
        self._refresh_processes()

    def _refresh_filter(self) -> None:
        mode = "FILTER MODE" if self.filter_mode else "NAV MODE"
        hints = "q quit  ctrl+c quit  / filter  esc clear  c/m/p sort"
        value = self.filter_text or "-"
        filter_text = Text()
        filter_text.append(mode, style="bold yellow" if self.filter_mode else "bold green")
        filter_text.append("   ")
        filter_text.append("sort", style="bold bright_cyan")
        filter_text.append("=")
        filter_text.append(self.sort_key, style="bold white")
        filter_text.append("   ")
        filter_text.append("filter", style="bold bright_cyan")
        filter_text.append("=")
        filter_text.append(value, style="bold white" if value != "-" else "grey58")
        filter_text.append("\n")
        filter_text.append(hints, style="grey62")
        self.query_one("#filter", Static).update(filter_text)

    def _refresh_processes(self) -> None:
        table = self.query_one("#processes", DataTable)
        table.clear(columns=False)
        processes: List[Dict[str, object]] = self.latest_snapshot.get("processes", [])
        selected = select_processes(processes, self.sort_key, self.filter_text, limit=25)
        for proc in selected:
            emphasis = classify_process_emphasis(proc)
            cpu_pct = float(proc["cpu_pct"])
            mem_pct = float(proc["mem_pct"])
            table.add_row(
                styled_process_pid(proc["pid"], emphasis),
                styled_process_user(proc["user_name"], emphasis),
                Text(f"{cpu_pct:.1f}", style=classify_cpu_style(cpu_pct)),
                Text(f"{mem_pct:.1f}", style=classify_mem_style(mem_pct)),
                styled_process_state(proc["state"], emphasis),
                styled_process_command(proc),
            )


def run_collect_tui(
    collect_step: Callable[[], Dict[str, object]],
    interval_sec: int,
    db_path: str,
    run_id: int,
    duration_sec: int,
    db_summary_provider: Optional[Callable[[], str]] = None,
    analysis_provider: Optional[Callable[[], str]] = None,
    finalize_run: Optional[Callable[[], None]] = None,
    close_resources: Optional[Callable[[], None]] = None,
) -> None:
    app = ThermTraceApp(
        collect_step=collect_step,
        interval_sec=interval_sec,
        db_path=db_path,
        run_id=run_id,
        duration_sec=duration_sec,
        db_summary_provider=db_summary_provider,
        analysis_provider=analysis_provider,
        finalize_run=finalize_run,
        close_resources=close_resources,
    )
    app.run()
