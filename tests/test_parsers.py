from thermtrace.parsers import parse_elapsed_to_seconds, parse_ps_snapshot, parse_thermal, parse_top_summary
from thermtrace.sensors import parse_temperature_output


TOP_OUTPUT = """
Processes: 612 total, 4 running, 608 sleeping, 3323 threads
Load Avg: 3.03, 2.78, 2.41
CPU usage: 11.24% user, 7.85% sys, 80.90% idle
SharedLibs: 458M resident, 96M data, 55M linkedit.
MemRegions: 126750 total, 4303M resident, 125M private, 1539M shared.
PhysMem: 16G used (2345M wired, 1522M compressor), 188M unused.
"""

PMSET_OUTPUT = """
2026-03-31 23:00:00 +0800
CPU Power notify
  CPU power status: 0
  thermal warning level: 0
  performance warning level: 0
"""

PS_OUTPUT = """
  PID  PPID USER          %CPU %MEM STATE      TIME COMMAND
  901     1 revol         54.2  5.1 R      01:23.45 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome --type=renderer
  777     1 root          19.7  1.8 S      00:45.00 /System/Library/CoreServices/WindowServer
"""


def test_parse_top_summary():
    parsed = parse_top_summary(TOP_OUTPUT)
    assert parsed["load_1"] == 3.03
    assert parsed["cpu_sys_pct"] == 7.85
    assert parsed["physmem_raw"] == "16G used (2345M wired, 1522M compressor), 188M unused."


def test_parse_thermal():
    parsed = parse_thermal(PMSET_OUTPUT)
    assert parsed["cpu_power_status"] == "CPU power status: 0"
    assert parsed["thermal_warning"] == "thermal warning level: 0"
    assert parsed["performance_warning"] == "performance warning level: 0"


def test_parse_ps_snapshot():
    rows = list(parse_ps_snapshot(PS_OUTPUT))
    assert len(rows) == 2
    assert rows[0]["pid"] == 901
    assert rows[0]["cpu_pct"] == 54.2
    assert rows[0]["cpu_time_seconds"] == 83.45
    assert rows[1]["command_text"] == "/System/Library/CoreServices/WindowServer"


def test_parse_elapsed_to_seconds():
    assert parse_elapsed_to_seconds("01:23.45") == 83.45
    assert parse_elapsed_to_seconds("02:01:03") == 7263.0
    assert parse_elapsed_to_seconds("bad") is None


def test_parse_temperature_output():
    assert parse_temperature_output("65.2 C\n") == 65.2
    assert parse_temperature_output("CPU Temp: 71.8°C") == 71.8
    assert parse_temperature_output("n/a") is None
