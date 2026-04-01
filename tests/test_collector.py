from thermtrace import collector


def test_collect_snapshot_preserves_preferred_temperature(monkeypatch):
    monkeypatch.setattr("thermtrace.collector.collect_top_summary", lambda: {"cpu_user_pct": 12.0})
    monkeypatch.setattr("thermtrace.collector.collect_thermal", lambda: {"thermal_warning": "Note: none"})
    monkeypatch.setattr("thermtrace.collector.collect_ps_snapshot", lambda limit: [{"pid": 1, "cpu_pct": 12.0, "mem_pct": 1.0}])
    monkeypatch.setattr(
        "thermtrace.collector.collect_sensor_snapshot",
        lambda: {
            "sensor_samples": [
                {
                    "sensor_name": "CPU Performance Core 1",
                    "metric_name": "temperature",
                    "value": 96.2,
                    "unit": "C",
                    "source": "ismc",
                }
            ],
            "sensor_status": [],
            "preferred_temperature": {
                "sensor_name": "CPU Performance Core 1",
                "metric_name": "temperature",
                "value": 96.2,
                "unit": "C",
                "source": "ismc",
            },
        },
    )

    snapshot = collector.collect_snapshot(process_limit=5)

    assert snapshot["preferred_temperature"] is not None
    assert snapshot["preferred_temperature"]["sensor_name"] == "CPU Performance Core 1"
    assert snapshot["preferred_temperature"]["value"] == 96.2


def test_collect_ps_snapshot_uses_psutil_and_sorts(monkeypatch):
    class FakeCpuTimes:
        def __init__(self, user, system):
            self.user = user
            self.system = system

    class FakeProcess:
        def __init__(self, info, cpu_pct):
            self.info = info
            self._cpu_pct = cpu_pct

        def cpu_percent(self, interval=None):
            assert interval is None
            return self._cpu_pct

    monkeypatch.setattr("thermtrace.collector._CPU_TRACKING_PRIMED", True)
    monkeypatch.setattr(
        "thermtrace.collector.psutil.process_iter",
        lambda attrs: iter(
            [
                FakeProcess(
                    {
                        "pid": 20,
                        "ppid": 1,
                        "username": "alice",
                        "memory_percent": 4.5,
                        "status": "sleeping",
                        "cpu_times": FakeCpuTimes(4.0, 1.0),
                        "cmdline": ["/Applications/Slack.app/Contents/MacOS/Slack", "--type=renderer"],
                        "name": "Slack",
                        "exe": "/Applications/Slack.app/Contents/MacOS/Slack",
                    },
                    18.2,
                ),
                FakeProcess(
                    {
                        "pid": 10,
                        "ppid": 1,
                        "username": "root",
                        "memory_percent": 2.0,
                        "status": "running",
                        "cpu_times": FakeCpuTimes(9.0, 3.0),
                        "cmdline": [],
                        "name": "kernel_task",
                        "exe": None,
                    },
                    72.6,
                ),
            ]
        ),
    )

    rows = collector.collect_ps_snapshot(limit=2)

    assert [row["pid"] for row in rows] == [10, 20]
    assert rows[0]["state"] == "R"
    assert rows[0]["command_text"] == "kernel_task"
    assert rows[0]["cpu_time_seconds"] == 12.0
    assert rows[1]["command_text"] == "/Applications/Slack.app/Contents/MacOS/Slack --type=renderer"
