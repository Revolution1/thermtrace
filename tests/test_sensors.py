from thermtrace.sensors import (
    build_powermetrics_command,
    build_temperature_alerts,
    build_temperature_status,
    can_run_powermetrics_with_sudo,
    collect_sensor_snapshot,
    parse_ismc_temperatures,
    parse_powermetrics_temperature,
    select_preferred_temperature,
)


def test_collect_sensor_snapshot_reports_status(monkeypatch):
    can_run_powermetrics_with_sudo.cache_clear()
    monkeypatch.setattr("thermtrace.sensors.os.geteuid", lambda: 1000)
    monkeypatch.setattr("thermtrace.sensors.shutil.which", lambda name: "/usr/bin/powermetrics" if name == "powermetrics" else None)

    class Result:
        def __init__(self, returncode, stdout=""):
            self.returncode = returncode
            self.stdout = stdout

    monkeypatch.setattr(
        "thermtrace.sensors.subprocess.run",
        lambda *args, **kwargs: Result(1, "sudo: a password is required"),
    )

    snapshot = collect_sensor_snapshot()

    assert snapshot["sensor_samples"] == []
    assert "osx-cpu-temp not installed" in snapshot["sensor_status"]
    assert "powermetrics available but needs sudo password" in snapshot["sensor_status"]


def test_build_powermetrics_command_prefers_root(monkeypatch):
    monkeypatch.setattr("thermtrace.sensors.shutil.which", lambda name: "/usr/bin/powermetrics" if name == "powermetrics" else None)
    monkeypatch.setattr("thermtrace.sensors.os.geteuid", lambda: 0)

    assert build_powermetrics_command() == ["powermetrics", "-n", "1", "--samplers", "thermal"]


def test_build_powermetrics_command_uses_passwordless_sudo(monkeypatch):
    monkeypatch.setattr("thermtrace.sensors.shutil.which", lambda name: "/usr/bin/powermetrics" if name == "powermetrics" else None)
    monkeypatch.setattr("thermtrace.sensors.os.geteuid", lambda: 1000)
    monkeypatch.setattr("thermtrace.sensors.can_run_powermetrics_with_sudo", lambda: True)

    assert build_powermetrics_command() == ["sudo", "-n", "powermetrics", "-n", "1", "--samplers", "thermal"]


def test_collect_sensor_snapshot_checks_sudo_once_per_snapshot(monkeypatch):
    can_run_powermetrics_with_sudo.cache_clear()
    calls = {"sudo_probe": 0, "powermetrics": 0}

    monkeypatch.setattr("thermtrace.sensors.os.geteuid", lambda: 1000)
    monkeypatch.setattr("thermtrace.sensors.shutil.which", lambda name: "/usr/bin/powermetrics" if name == "powermetrics" else None)

    class Result:
        def __init__(self, returncode, stdout=""):
            self.returncode = returncode
            self.stdout = stdout

    def fake_run(args, **kwargs):
        if args == ["sudo", "-n", "true"]:
            calls["sudo_probe"] += 1
            return Result(0, "")
        if args == ["sudo", "-n", "powermetrics", "-n", "1", "--samplers", "thermal"]:
            calls["powermetrics"] += 1
            return Result(0, "CPU die temperature: 91.2 C")
        raise AssertionError(args)

    monkeypatch.setattr("thermtrace.sensors.subprocess.run", fake_run)

    snapshot = collect_sensor_snapshot()

    assert calls["sudo_probe"] == 1
    assert calls["powermetrics"] == 1
    assert snapshot["preferred_temperature"]["source"] == "powermetrics"


def test_select_preferred_temperature_prefers_powermetrics():
    preferred = select_preferred_temperature(
        [
            {"sensor_name": "CPU", "metric_name": "temperature", "value": 17.0, "unit": "C", "source": "osx-cpu-temp"},
            {"sensor_name": "CPU", "metric_name": "temperature", "value": 93.0, "unit": "C", "source": "powermetrics"},
        ]
    )

    assert preferred is not None
    assert preferred["source"] == "powermetrics"
    assert preferred["value"] == 93.0


def test_select_preferred_temperature_prefers_ismc_cpu_like_sensor():
    preferred = select_preferred_temperature(
        [
            {"sensor_name": "CPU", "metric_name": "temperature", "value": 70.0, "unit": "C", "source": "powermetrics"},
            {"sensor_name": "PMU tdie4", "metric_name": "temperature", "value": 93.0, "unit": "C", "source": "ismc"},
            {"sensor_name": "NAND CH0 temp", "metric_name": "temperature", "value": 55.0, "unit": "C", "source": "ismc"},
        ]
    )

    assert preferred is not None
    assert preferred["source"] == "ismc"
    assert preferred["sensor_name"] == "PMU tdie4"
    assert preferred["value"] == 93.0


def test_select_preferred_temperature_keeps_cpu_temp_unless_other_is_much_hotter():
    preferred = select_preferred_temperature(
        [
            {"sensor_name": "CPU Performance Core 1", "metric_name": "temperature", "value": 96.0, "unit": "C", "source": "ismc"},
            {"sensor_name": "GPU 1", "metric_name": "temperature", "value": 101.0, "unit": "C", "source": "ismc"},
        ]
    )

    assert preferred is not None
    assert preferred["sensor_name"] == "CPU Performance Core 1"


def test_select_preferred_temperature_allows_non_cpu_override_when_much_hotter():
    preferred = select_preferred_temperature(
        [
            {"sensor_name": "CPU Performance Core 1", "metric_name": "temperature", "value": 90.0, "unit": "C", "source": "ismc"},
            {"sensor_name": "GPU 1", "metric_name": "temperature", "value": 103.5, "unit": "C", "source": "ismc"},
        ]
    )

    assert preferred is not None
    assert preferred["sensor_name"] == "GPU 1"


def test_build_temperature_status_reports_large_disagreement():
    status = build_temperature_status(
        [
            {"sensor_name": "CPU", "metric_name": "temperature", "value": 17.0, "unit": "C", "source": "osx-cpu-temp"},
            {"sensor_name": "CPU", "metric_name": "temperature", "value": 93.0, "unit": "C", "source": "powermetrics"},
        ]
    )

    assert status is not None
    assert "disagree" in status
    assert "osx-cpu-temp=17.0C" in status
    assert "powermetrics=93.0C" in status


def test_build_temperature_alerts_reports_implausible_temperature():
    alerts = build_temperature_alerts(
        [
            {"sensor_name": "CPU Performance Core 1", "metric_name": "temperature", "value": 121.0, "unit": "C", "source": "ismc"},
            {"sensor_name": "GPU 1", "metric_name": "temperature", "value": 82.0, "unit": "C", "source": "ismc"},
        ]
    )

    assert any("out of plausible range" in alert for alert in alerts)
    assert any("critical temperature" in alert for alert in alerts)


def test_parse_powermetrics_temperature_ignores_unrelated_numbers():
    raw = """
    *** Sampled system activity (2026-04-01 12:00:17 +0800) (5001.23ms elapsed) ***
    CPU Power notify
      thermal warning level: 0
      performance warning level: 0
    """

    assert parse_powermetrics_temperature(raw) is None


def test_parse_ismc_temperatures_extracts_sensor_lines():
    raw = """
    PMU tdie4                    tdie4    93.1 °C   hid
    PMU tdev3                    tdev3    88.5 °C   hid
    NAND CH0 temp                temp     55.0 °C   hid
    """

    parsed = parse_ismc_temperatures(raw)

    assert len(parsed) == 3
    assert parsed[0]["source"] == "ismc"
    assert parsed[0]["sensor_name"] == "PMU tdie4"
    assert parsed[0]["value"] == 93.1


def test_parse_ismc_temperatures_extracts_json_payload():
    raw = '{"CPU Performance Core 1":{"key":"Tp0O","type":"flt","value":"95.6 °C","quantity":95.6,"unit":"°C"},"PMU tdie4":{"key":"tdie4","type":"hid","value":"71.2 °C","quantity":71.2,"unit":"°C"}}'

    parsed = parse_ismc_temperatures(raw)

    assert len(parsed) == 2
    assert parsed[0]["source"] == "ismc"
    assert parsed[0]["value"] == 95.6
