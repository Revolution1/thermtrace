# thermtrace Design Document

## 1. Overview

`thermtrace` is a local macOS resource monitor focused on structured capture and post-hoc analysis of intermittent system load, thermal pressure, suspicious process behavior, and optional sensor temperature readings.

The primary goal is to collect snapshots into a queryable store so the user can answer questions such as:

- Which processes were consistently hottest during an overheating window?
- Did `WindowServer`, browser renderers, Electron apps, or virtualization processes spike together?
- Was Spotlight active during the same interval?
- Which commands or process identities recur across runs?
- Which time windows had the highest aggregate CPU load?

The current implementation uses Python plus a dedicated TUI library for the interactive terminal experience, and stores data in SQLite. SQLite is the default because it is universally available on macOS, easy to inspect, and more than sufficient for snapshot-oriented local workloads.

When running in an interactive terminal, the default user experience should be a lightweight TUI that shows current system state while continuing to write every sample into SQLite. When `--non-interactive` is passed, or when stdout is not a terminal, the collector should run without the interactive terminal UI.

DuckDB remains a valid future option for heavier analytical workloads, but it is not the default in phase 1.

## 2. Goals

### 2.1 Primary Goals

- Capture process snapshots in a structured format.
- Capture coarse-grained system load and thermal state alongside process data.
- Show a real-time terminal view by default during foreground use.
- Support repeated monitoring runs with durable storage.
- Make query patterns simple enough to use from CLI and SQL.
- Avoid verbose raw text logs as the primary storage format.

### 2.2 Secondary Goals

- Support later enrichment with `powermetrics` when running with `sudo`.
- Support anomaly-oriented querying, not just raw capture.
- Keep runtime dependencies minimal.

### 2.3 Non-Goals

- Real-time GUI dashboard.
- Full observability system.
- Per-thread tracing.
- Kernel-level instrumentation.
- Cross-platform support.

## 3. User Scenarios

### 3.1 Intermittent Overheating

The user starts collection before reproducing an issue, waits until temperature rises, then queries the hottest commands and busiest samples.

### 3.2 Suspicious Background Activity

The user runs collection during idle time and later checks for recurring or unexpected processes.

### 3.3 Comparative Runs

The user records multiple runs:

- baseline after reboot
- normal work session
- after opening Chrome or Slack
- while external monitor is attached

The store should make these runs easy to compare.

## 4. High-Level Architecture

The system has five logical layers:

1. Collection layer
   - Runs macOS commands such as `top`, `ps`, and `pmset`.
   - Normalizes output into structured Python objects.

2. Sensor enrichment layer
   - Probes optional temperature sources such as `osx-cpu-temp`, `istats`, or later `powermetrics`.
   - Emits structured sensor readings when available.

3. Persistence layer
   - Writes structured samples into SQLite.
   - Deduplicates command text into a separate table.
   - Stores optional sensor readings in a dedicated table.

4. Query layer
   - Aggregates by command, run, and time window.
   - Provides CLI subcommands and direct SQL access.

5. Presentation layer
   - Runs a terminal UI by default in interactive sessions.
   - Reuses the same collector and database writes as non-interactive mode.

## 5. Data Collection Strategy

### 5.1 Current Inputs

The current collector uses:

- `top -l 1`
  - For global load averages and CPU usage summary.
- `ps -Ao pid,ppid,user,%cpu,%mem,state,time,command -r`
  - For process-level snapshot data.
- `pmset -g therm`
  - For coarse thermal state and power warning status.
- optional sensor tools if installed
  - For actual temperature readings.

### 5.2 Why These Commands

- `top` is available on all macOS systems and exposes summary CPU and memory information.
- `ps` is easier to parse deterministically than `top` for per-process snapshots.
- `pmset` gives a system-supported thermal status path, even if it is coarse.

### 5.3 Known Limitations

- `pmset -g therm` does not expose an actual temperature reading.
- `powermetrics` requires superuser privileges.
- third-party temperature tools may not be installed.
- `ps` snapshots are point-in-time and miss transient sub-second spikes.
- `%CPU` in `ps` reflects recent behavior, not an infinite lifetime average, but still is not as precise as profiler-grade sampling.

## 6. Storage Design

### 6.1 Why SQLite

SQLite is the right default for phase 1 because:

- built into Python and macOS
- no dependency installation
- easy to inspect using `sqlite3` or GUI tools
- good enough for local time-series snapshots
- supports indexes and joins well for this scale

DuckDB is attractive later for:

- heavier analytical queries
- export to Parquet
- embedded columnar analysis

But for now, SQLite is the lower-friction choice.

### 6.2 Schema Overview

#### `runs`

Represents one continuous collection session.

Fields:

- `id`
- `started_at`
- `ended_at`
- `hostname`
- `user_name`
- `interval_sec`
- `note`

#### `samples`

Represents one system snapshot within a run.

Fields:

- `id`
- `run_id`
- `collected_at`
- `load_1`
- `load_5`
- `load_15`
- `cpu_user_pct`
- `cpu_sys_pct`
- `cpu_idle_pct`
- `physmem_raw`
- `thermal_raw`
- `thermal_warning`
- `performance_warning`
- `cpu_power_status`

#### `commands`

Deduplicates full command text and gives a stable command identity.

Fields:

- `id`
- `command_hash`
- `short_name`
- `command_text`

Rationale:

- The same binary or renderer can appear under different PIDs across samples.
- Querying by full command text is often too verbose.
- `short_name` makes quick aggregation readable.

#### `process_samples`

Represents the process-level snapshot for one process at one sample.

Fields:

- `id`
- `sample_id`
- `pid`
- `ppid`
- `user_name`
- `cpu_pct`
- `mem_pct`
- `state`
- `cpu_time_seconds`
- `command_id`

#### `sensor_samples`

Represents one sensor reading captured alongside a sample.

Fields:

- `id`
- `sample_id`
- `sensor_name`
- `metric_name`
- `value`
- `unit`
- `source`

### 6.3 Normalization Tradeoff

The design intentionally stores process state per sample and command text separately.

This is a good compromise:

- enough normalization for repeated queries
- not so much normalization that ingestion becomes fragile

## 7. Query Design

### 7.1 Current CLI Queries

The current CLI supports:

- `collect`
  - starts interactive TUI mode by default when attached to a terminal
  - `--non-interactive` disables interactive rendering
- `runs`
  - list recent monitoring sessions
- `top`
  - aggregate hottest commands across a run or time window
- `hot-samples`
  - identify the busiest system samples
- `sample`
  - inspect one sample with its top processes and captured sensors
- `timeline`
  - print summarized CPU trends by minute
- `sensors`
  - inspect recorded sensor history with run and metric filters

### 7.2 Target Analytical Questions

The schema is intended to support these SQL patterns:

1. Top CPU consumers in the last N minutes
2. Peak CPU by command across a run
3. Samples where system busy CPU exceeded a threshold
4. Processes that recur across many samples
5. Correlation between `WindowServer` and specific renderers
6. Pre/post reboot comparisons across runs

### 7.3 Recommended Future Query Commands

Planned subcommands:

- `sample`
  - inspect one sample with its top processes
- `command`
  - inspect one command identity over time
- `timeline`
  - print summarized CPU trends by minute
- `export`
  - dump to CSV or Parquet
- `suspect`
  - surface commands that are high CPU but rare or unexpected

## 8. Process Identity Model

Process identity is one of the hardest parts of this project.

### 8.1 Current Approach

Identity is derived from the full command line, hashed to `command_hash`.

Pros:

- stable across samples
- captures renderer subtype and launch arguments
- easy to implement

Cons:

- command lines may be too granular
- some apps include dynamic arguments, causing identity fragmentation

### 8.2 Future Improvements

We will likely need multiple identity levels:

- executable path identity
- full command identity
- normalized command identity
- display name identity

For example, Chrome renderer processes may need normalization so random flags or varying renderer ids do not split one conceptual process family into dozens of records.

Proposed future fields:

- `executable_path`
- `normalized_command_hash`
- `process_family`
- `bundle_id`
- `signing_team_id`

## 9. Thermal and Sensor Data Strategy

### 9.1 Current State

Current phase always stores `pmset -g therm` output and may additionally store optional sensor readings from tools detected on the local machine.

This gives:

- presence or absence of thermal warnings
- performance warning state
- CPU power status warning state
- zero or more explicit sensor temperature readings

### 9.2 Problem

This is not enough for real temperature analysis.

### 9.3 Planned Enhancements

Phase 2 should optionally support:

- `sudo powermetrics`
  - process energy
  - power limits
  - CPU/GPU power-related indicators
- external sensor tools if present
  - e.g. `istats`, `stats`, `TG Pro`, or SMC-backed tools

### 9.4 Design Requirement

Thermal enrichments must be optional.

The collector should detect capability instead of assuming:

- no sudo available
- no third-party tool installed
- Apple Silicon sensor naming differences

## 10. Collection Runtime Design

### 10.1 Current Runtime Model

`collect` creates a run, loops at fixed interval, stores samples, and closes the run on exit.

If standard input and output are attached to a terminal and the user did not pass `--non-interactive`, `collect` launches a Textual-based terminal UI.

The TUI:

- renders latest system summary
- renders optional sensor temperatures
- renders hottest processes from the latest snapshot
- supports in-session sorting by CPU, memory, or PID
- supports substring filtering by command, user, or PID
- continues writing all captured samples into SQLite
- exits on `q`, `Ctrl-C`, `SIGTERM`, or configured duration expiry

### 10.2 Stop Semantics

The collector should exit cleanly on:

- `Ctrl-C`
- `SIGTERM`

The run row should always be closed with `ended_at` when possible.

### 10.3 Failure Semantics

If one command fails:

- the collector should prefer partial sample capture over total failure
- command failure should be recorded as structured metadata in a future revision

### 10.4 Future Runtime Improvements

- monotonic scheduler to reduce drift
- partial retries for transient command failures
- configurable backoff
- optional daemon mode
- `launchd` integration
- split capture cadence from TUI refresh cadence
- interactive sort and filter controls inside the TUI

## 11. Performance Considerations

### 11.1 Expected Scale

At 5-second intervals and 40 processes per sample:

- 720 samples/hour
- 28,800 process rows/day

SQLite handles this comfortably on a single-user machine.

### 11.2 Write Pattern

The workload is append-heavy:

- one `samples` insert per interval
- N `process_samples` inserts per interval
- occasional `commands` insert for new command identities

### 11.3 Current Optimizations

- WAL mode
- indexes on sample time, pid, CPU
- command deduplication

### 11.4 Future Optimizations

- batched inserts
- explicit transactions around each sample
- pruning policy
- time-partitioned exports

## 12. Security and Privacy Considerations

Process command lines can include sensitive information:

- file paths
- tokens in arguments
- URLs
- workspace names

This means:

- database should remain local by default
- exports should be opt-in
- later versions may need redaction rules

Potential future redactions:

- strip query strings from URLs
- truncate known secret-looking flags
- optionally hash full command while storing only executable path

## 13. Developer Experience

### 13.1 Project Layout

Current layout:

- `thermtrace.py`
- `DESIGN.md`
- `pyproject.toml`
- `uv.lock`
- `thermtrace/`
  - `__init__.py`
  - `cli.py`
  - `collector.py`
  - `parsers.py`
  - `queries.py`
  - `sensors.py`
  - `storage.py`
  - `textual_ui.py`
- `tests/`

Recommended next layout:

- `thermtrace/`
  - `models.py`
- `tests/fixtures/`
- `README.md`

### 13.2 Why Refactor into Modules

Current single-file implementation is acceptable for bootstrapping but will not scale once:

- more collectors are added
- normalization logic grows
- export/query commands multiply

## 14. Testing Strategy

### 14.1 Immediate Tests Needed

- parser tests for `top`
- parser tests for `ps`
- parser tests for `pmset`
- storage tests for schema initialization
- integration test for one short collection run

### 14.2 Fixture Strategy

Use recorded command outputs as fixtures.

This avoids flaky tests caused by changing live system state.

### 14.3 Manual Test Matrix

- Intel Mac
- Apple Silicon Mac
- no sudo
- sudo available
- low load
- heavy browser/Electron load

## 15. Planned Roadmap

### Phase 1

- SQLite-backed collector
- basic query CLI
- design document

### Phase 2

- modular refactor
- richer query commands
- `powermetrics` integration
- better process normalization

### Phase 3

- anomaly heuristics
- export to CSV/Parquet
- optional DuckDB mirror
- `launchd` background service

### Phase 4

- lightweight web UI beyond the terminal TUI
- event tagging
- correlation helpers for external monitor state, app launches, and user actions

## 16. Why SQLite First, DuckDB Later

The likely end state is not “SQLite or DuckDB”, but “SQLite first, DuckDB optional”.

Recommended strategy:

- keep SQLite as ingestion store
- optionally add DuckDB as an analytical projection layer

That gives:

- stable writes
- trivial local deployment
- better future analytics without overcomplicating capture

## 17. Open Questions

These should be resolved in the next development pass:

- Should command identity be full command, executable path, or normalized family by default?
- Should the collector record every process or only top-N by CPU?
- Should per-sample memory be parsed into structured byte fields?
- Should `powermetrics` write into separate tables?
- Should the database rotate automatically by age or size?
- Should we support tagging samples when the user notices “temperature started rising”?

## 18. Recommended Next Steps in VS Code

1. Split `thermtrace.py` into modules.
2. Add parser fixture tests.
3. Add a `sample` inspection command.
4. Add a normalized process family strategy.
5. Add optional `sudo powermetrics` ingestion.
6. Add a pruning/export policy.

## 19. Current State Summary

The current phase has already corrected the main flaw of the original shell logger:

- raw text logs were difficult to analyze
- the new design uses structured storage first

That is the correct foundation for the next iteration.
