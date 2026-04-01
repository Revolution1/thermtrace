# thermtrace

`thermtrace` is a local macOS monitor for one specific workflow:

1. capture process, load, thermal, and sensor data into SQLite
2. inspect the hot windows quickly from the CLI or TUI
3. hand the database to Codex or another agent for deeper analysis

It is optimized for "my Mac got hot / slow, what actually caused it?" rather than for generic uptime monitoring.

## What It Looks Like

### Live collection UI

![Live collection UI](docs/assets/collect-ui.svg)

### CLI analysis output

![CLI analysis output](docs/assets/analysis-terminal.svg)

### Agent handoff prompt

![Agent handoff prompt](docs/assets/agent-prompt.svg)

## Install

Requirements:

- macOS
- Python 3.9+
- `uv` recommended

Setup:

```bash
uv sync
```

Run from source:

```bash
uv run thermtrace --help
```

The default database path is:

```text
~/Library/Application Support/thermtrace/thermtrace.sqlite3
```

You can override it with `--db /path/to/thermtrace.sqlite3`.

## Tutorial

### 1. Start collecting

Interactive mode is the default when you are in a terminal:

```bash
uv run thermtrace collect -i 2 --note "external monitor + VS Code + Chrome"
```

![Live collection UI](docs/assets/collect-ui.svg)

Useful flags:

- `-i, --interval`: sample interval in seconds
- `-d, --duration`: stop automatically after N seconds
- `--process-limit`: number of per-sample processes to keep
- `--non-interactive`: collect without launching the TUI

Example for a fixed 10-minute capture:

```bash
uv run thermtrace collect -i 2 -d 600 --note "battery drain repro"
```

### 2. Find the interesting run

```bash
uv run thermtrace runs
uv run thermtrace db-summary
```

If you recorded several sessions, inspect a specific one:

```bash
uv run thermtrace db-summary --run-id 7
```

### 3. Identify hot processes and time windows

Start with the built-in summaries:

```bash
uv run thermtrace top --run-id 7
uv run thermtrace hot-samples --run-id 7
uv run thermtrace analyze --run-id 7
```

![CLI analysis output](docs/assets/analysis-terminal.svg)

Useful drill-down commands:

```bash
uv run thermtrace sample 31
uv run thermtrace timeline --run-id 7
uv run thermtrace sensors --run-id 7 --metric temperature
uv run thermtrace vscode --run-id 7
```

Recommended reading order:

1. `db-summary` for overall shape
2. `analyze` for likely culprits
3. `hot-samples` and `sample` for evidence
4. `sensors` if the run involved heat or throttling

### 4. Hand the run to an agent

Generate a prompt with schema, goals, and starter SQL:

```bash
uv run thermtrace agent-prompt --run-id 7
```

![Agent handoff prompt](docs/assets/agent-prompt.svg)

Then paste that prompt into Codex, together with a short task such as:

```text
Use the SQLite database at the path above. Focus on run 7. Tell me which processes most likely caused the heat spike, cite sample ids and timestamps, and separate steady background load from short spikes.
```

If you want the agent to inspect the DB directly with `sqlite3`, tell it explicitly. The generated prompt already includes the database path, run id, schema, and suggested SQL starting points.

## Sensor Notes

`thermtrace` always records process and load data. Temperature data is best-effort and depends on what is available on the machine.

Potential sources include:

- the bundled Apple Silicon HID helper
- `powermetrics`
- `ismc`
- `istats`
- `osx-cpu-temp`

To inspect what your machine can provide:

```bash
uv run thermtrace diagnose-sensors
```

## Repo Structure

- [`thermtrace/cli.py`](thermtrace/cli.py): command-line entrypoints
- [`thermtrace/collector.py`](thermtrace/collector.py): data collection
- [`thermtrace/storage.py`](thermtrace/storage.py): SQLite schema and writes
- [`thermtrace/queries.py`](thermtrace/queries.py): analysis and reporting
- [`thermtrace/textual_ui.py`](thermtrace/textual_ui.py): interactive TUI
- [`DESIGN.md`](DESIGN.md): design notes and architecture

## Regenerating README Assets

The screenshots in this README are generated, not hand-captured:

```bash
./.venv/bin/python scripts/generate_readme_assets.py
```

That script rebuilds the SVG assets in `docs/assets/`.
