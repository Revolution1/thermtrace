import os
import json
import re
from functools import lru_cache
from shlex import quote as shlex_quote
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional


TEMPERATURE_SOURCE_PRIORITY = {
    "ismc": -2,
    "apple-hid": -1,
    "powermetrics": 0,
    "istats": 1,
    "osx-cpu-temp": 2,
}

HELPER_SOURCE = Path(__file__).with_name("apple_silicon_temp.m")
HELPER_BINARY = Path(__file__).with_name("apple_silicon_temp_helper")


def run_command(args: List[str]) -> str:
    proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    return proc.stdout


def shell_quote(args: List[str]) -> str:
    return " ".join(shlex_quote(arg) for arg in args)


def build_ismc_command() -> Optional[List[str]]:
    for binary in ("ismc", "iSMC"):
        if shutil.which(binary):
            return [binary, "temp", "--output", "json"]
    return None


def build_apple_hid_helper() -> Optional[List[str]]:
    if sys.platform != "darwin" or not HELPER_SOURCE.exists():
        return None
    if HELPER_BINARY.exists() and HELPER_BINARY.stat().st_mtime >= HELPER_SOURCE.stat().st_mtime:
        return [str(HELPER_BINARY)]

    compile_command = [
        "clang",
        "-fobjc-arc",
        "-framework",
        "Foundation",
        "-framework",
        "IOKit",
        str(HELPER_SOURCE),
        "-o",
        str(HELPER_BINARY),
    ]
    proc = subprocess.run(compile_command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    if proc.returncode != 0:
        return None
    return [str(HELPER_BINARY)]


def parse_temperature_output(raw: str) -> Optional[float]:
    match = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:°|deg(?:rees)?)?\s*[CF]?\b", raw, re.IGNORECASE)
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def parse_temperature_line(line: str) -> Optional[float]:
    if not re.search(r"\btemp(?:erature)?\b", line, re.IGNORECASE):
        return None
    return parse_temperature_output(line)


def parse_powermetrics_temperature(raw: str) -> Optional[float]:
    candidates: List[float] = []
    for line in raw.splitlines():
        value = parse_temperature_line(line)
        if value is not None:
            candidates.append(value)
    if not candidates:
        return None
    return max(candidates)


def parse_ismc_temperatures(raw: str) -> List[Dict[str, object]]:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        payload = None

    if isinstance(payload, dict):
        samples: List[Dict[str, object]] = []
        for sensor_name, meta in payload.items():
            if not isinstance(meta, dict):
                continue
            quantity = meta.get("quantity")
            value = float(quantity) if isinstance(quantity, (int, float)) else parse_temperature_output(str(meta.get("value", "")))
            if value is None:
                continue
            samples.append(
                {
                    "sensor_name": str(sensor_name),
                    "metric_name": "temperature",
                    "value": value,
                    "unit": "C",
                    "source": "ismc",
                }
            )
        if samples:
            return samples

    samples: List[Dict[str, object]] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith(("key", "sensor", "temperature", "description")):
            continue
        match = re.match(r"^(?P<name>.+?)\s{2,}(?P<key>\S+)\s+(?P<value>-?\d+(?:\.\d+)?)\s*°C", stripped)
        if not match:
            continue
        value = parse_temperature_output(match.group("value"))
        if value is None:
            continue
        sensor_name = " ".join(match.group("name").split()) or "CPU"
        samples.append(
            {
                "sensor_name": sensor_name,
                "metric_name": "temperature",
                "value": value,
                "unit": "C",
                "source": "ismc",
            }
        )
    return samples


def select_cpu_temperature(sensor_samples: List[Dict[str, object]]) -> Optional[Dict[str, object]]:
    temperature_samples = [
        sample
        for sample in sensor_samples
        if sample.get("metric_name") == "temperature" and sample.get("value") is not None
    ]
    if not temperature_samples:
        return None

    cpu_like = []
    for sample in temperature_samples:
        name = str(sample.get("sensor_name", "")).lower()
        if any(token in name for token in ("cpu", "die", "tdie", "tdev", "e-core", "p-core", "efficiency", "performance")):
            cpu_like.append(sample)
    target = cpu_like or temperature_samples
    return max(target, key=lambda sample: float(sample["value"]))


def is_cpu_sensor_name(sensor_name: str) -> bool:
    name = sensor_name.lower()
    return any(
        token in name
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


def select_non_cpu_peak_temperature(sensor_samples: List[Dict[str, object]]) -> Optional[Dict[str, object]]:
    non_cpu = [
        sample
        for sample in sensor_samples
        if sample.get("metric_name") == "temperature"
        and sample.get("value") is not None
        and not is_cpu_sensor_name(str(sample.get("sensor_name", "")))
    ]
    if not non_cpu:
        return None
    return max(non_cpu, key=lambda sample: float(sample["value"]))


@lru_cache(maxsize=1)
def can_run_powermetrics_with_sudo() -> bool:
    proc = subprocess.run(["sudo", "-n", "true"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    return proc.returncode == 0


def build_powermetrics_command(sudo_available: Optional[bool] = None) -> Optional[List[str]]:
    if not shutil.which("powermetrics"):
        return None
    if os.geteuid() == 0:
        return ["powermetrics", "-n", "1", "--samplers", "thermal"]
    if sudo_available is None:
        sudo_available = can_run_powermetrics_with_sudo()
    if sudo_available:
        return ["sudo", "-n", "powermetrics", "-n", "1", "--samplers", "thermal"]
    return None


def select_preferred_temperature(sensor_samples: List[Dict[str, object]]) -> Optional[Dict[str, object]]:
    cpu_temperature = select_cpu_temperature(sensor_samples)
    non_cpu_peak = select_non_cpu_peak_temperature(sensor_samples)
    if cpu_temperature is not None:
        if non_cpu_peak is not None:
            cpu_value = float(cpu_temperature["value"])
            non_cpu_value = float(non_cpu_peak["value"])
            if non_cpu_value >= cpu_value + 12.0:
                return non_cpu_peak
        return cpu_temperature
    temperature_samples = [
        sample
        for sample in sensor_samples
        if sample.get("metric_name") == "temperature" and sample.get("value") is not None
    ]
    if not temperature_samples:
        return None
    return min(
        temperature_samples,
        key=lambda sample: (
            TEMPERATURE_SOURCE_PRIORITY.get(str(sample.get("source")), 99),
            -float(sample.get("value", 0.0)),
        ),
    )


def build_temperature_status(sensor_samples: List[Dict[str, object]]) -> Optional[str]:
    temperature_samples = [
        sample
        for sample in sensor_samples
        if sample.get("metric_name") == "temperature" and sample.get("value") is not None
    ]
    if len(temperature_samples) < 2:
        return None

    values = [float(sample["value"]) for sample in temperature_samples]
    hottest = max(temperature_samples, key=lambda sample: float(sample["value"]))
    coolest = min(temperature_samples, key=lambda sample: float(sample["value"]))
    delta = max(values) - min(values)
    if delta < 15.0:
        return None
    return (
        f"temperature sources disagree by {delta:.1f}C "
        f"({coolest['source']}={float(coolest['value']):.1f}C, {hottest['source']}={float(hottest['value']):.1f}C)"
    )


def build_temperature_alerts(sensor_samples: List[Dict[str, object]]) -> List[str]:
    alerts: List[str] = []
    temperature_samples = [
        sample
        for sample in sensor_samples
        if sample.get("metric_name") == "temperature" and sample.get("value") is not None
    ]
    if not temperature_samples:
        return alerts

    cpu_peak = select_cpu_temperature(sensor_samples)
    non_cpu_peak = select_non_cpu_peak_temperature(sensor_samples)
    preferred = select_preferred_temperature(sensor_samples)

    if cpu_peak is not None and non_cpu_peak is not None:
        cpu_value = float(cpu_peak["value"])
        other_value = float(non_cpu_peak["value"])
        if other_value >= cpu_value + 12.0:
            alerts.append(
                f"non-cpu hotspot overrides cpu temp: {non_cpu_peak['sensor_name']}={other_value:.1f}C vs cpu={cpu_value:.1f}C"
            )

    for sample in temperature_samples:
        value = float(sample["value"])
        if value < 5.0 or value > 115.0:
            alerts.append(f"temperature out of plausible range: {sample['sensor_name']}={value:.1f}C source={sample['source']}")

    if preferred is not None and float(preferred["value"]) >= 100.0:
        alerts.append(
            f"critical temperature: {preferred['sensor_name']}={float(preferred['value']):.1f}C source={preferred['source']}"
        )

    disagreement = build_temperature_status(sensor_samples)
    if disagreement:
        alerts.append(disagreement)
    return alerts


def probe_sensor_status() -> List[str]:
    status: List[str] = []
    if shutil.which("ismc"):
        status.append("ismc available")
    else:
        status.append("ismc not installed")

    if shutil.which("osx-cpu-temp"):
        status.append("osx-cpu-temp available")
    else:
        status.append("osx-cpu-temp not installed")

    if shutil.which("istats"):
        status.append("istats available")
    else:
        status.append("istats not installed")

    if shutil.which("powermetrics"):
        if os.geteuid() == 0:
            status.append("powermetrics available via root process")
        elif can_run_powermetrics_with_sudo():
            status.append("powermetrics available with passwordless sudo")
        else:
            status.append("powermetrics available but needs sudo password")
    else:
        status.append("powermetrics not found")

    return status


def preview_output(raw: str, max_lines: int = 12) -> str:
    lines = raw.splitlines()
    if not lines:
        return "(no output)"
    preview = lines[:max_lines]
    suffix = "\n... output truncated ..." if len(lines) > max_lines else ""
    return "\n".join(preview) + suffix


def diagnose_sensor_sources() -> List[Dict[str, object]]:
    diagnostics: List[Dict[str, object]] = []

    ismc_command = build_ismc_command()
    if ismc_command is not None:
        raw = run_command(ismc_command)
        parsed = parse_ismc_temperatures(raw)
        cpu_temperature = select_cpu_temperature(parsed)
        diagnostics.append(
            {
                "source": "ismc",
                "available": True,
                "command": shell_quote(ismc_command),
                "raw_output": raw,
                "parsed_temperature": float(cpu_temperature["value"]) if cpu_temperature else None,
            }
        )
    else:
        diagnostics.append(
            {
                "source": "ismc",
                "available": False,
                "command": "ismc temp",
                "raw_output": "command not found",
                "parsed_temperature": None,
            }
        )

    if shutil.which("osx-cpu-temp"):
        command = ["osx-cpu-temp"]
        raw = run_command(command)
        diagnostics.append(
            {
                "source": "osx-cpu-temp",
                "available": True,
                "command": shell_quote(command),
                "raw_output": raw,
                "parsed_temperature": parse_temperature_output(raw),
            }
        )
    else:
        diagnostics.append(
            {
                "source": "osx-cpu-temp",
                "available": False,
                "command": "osx-cpu-temp",
                "raw_output": "command not found",
                "parsed_temperature": None,
            }
        )

    if shutil.which("istats"):
        command = ["istats", "cpu", "temp", "--value-only"]
        raw = run_command(command)
        diagnostics.append(
            {
                "source": "istats",
                "available": True,
                "command": shell_quote(command),
                "raw_output": raw,
                "parsed_temperature": parse_temperature_output(raw),
            }
        )
    else:
        diagnostics.append(
            {
                "source": "istats",
                "available": False,
                "command": "istats cpu temp --value-only",
                "raw_output": "command not found",
                "parsed_temperature": None,
            }
        )

    powermetrics_path = shutil.which("powermetrics")
    if powermetrics_path:
        direct_command = ["powermetrics", "-n", "1", "--samplers", "thermal"]
        direct_raw = run_command(direct_command)
        diagnostics.append(
            {
                "source": "powermetrics-direct",
                "available": True,
                "command": shell_quote(direct_command),
                "raw_output": direct_raw,
                "parsed_temperature": parse_powermetrics_temperature(direct_raw),
            }
        )

        sudo_command = ["sudo", "-n", "powermetrics", "-n", "1", "--samplers", "thermal"]
        sudo_raw = run_command(sudo_command)
        diagnostics.append(
            {
                "source": "powermetrics-sudo",
                "available": True,
                "command": shell_quote(sudo_command),
                "raw_output": sudo_raw,
                "parsed_temperature": parse_powermetrics_temperature(sudo_raw),
            }
        )
    else:
        diagnostics.append(
            {
                "source": "powermetrics-direct",
                "available": False,
                "command": "powermetrics -n 1 --samplers thermal",
                "raw_output": "command not found",
                "parsed_temperature": None,
            }
        )

    hidutil_path = shutil.which("hidutil")
    if hidutil_path:
        hid_list_command = ["hidutil", "list", "--matching", '{"PrimaryUsagePage":65280,"PrimaryUsage":5}']
        diagnostics.append(
            {
                "source": "hidutil-pmu-list",
                "available": True,
                "command": shell_quote(hid_list_command),
                "raw_output": run_command(hid_list_command),
                "parsed_temperature": None,
            }
        )
    else:
        diagnostics.append(
            {
                "source": "hidutil-pmu-list",
                "available": False,
                "command": "hidutil list --matching '{\"PrimaryUsagePage\":65280,\"PrimaryUsage\":5}'",
                "raw_output": "command not found",
                "parsed_temperature": None,
            }
        )

    pmset_command = ["pmset", "-g", "therm"]
    diagnostics.append(
        {
            "source": "pmset-therm",
            "available": True,
            "command": shell_quote(pmset_command),
            "raw_output": run_command(pmset_command),
            "parsed_temperature": None,
        }
    )

    return diagnostics


def print_sensor_diagnostics() -> None:
    print(f"python={sys.executable}")
    for item in diagnose_sensor_sources():
        source = str(item["source"])
        available = bool(item["available"])
        parsed_temperature = item.get("parsed_temperature")
        print(f"[{source}] available={'yes' if available else 'no'}")
        print(f"command: {item['command']}")
        print(
            f"parsed_temperature: {parsed_temperature:.1f}C"
            if isinstance(parsed_temperature, (int, float))
            else "parsed_temperature: none"
        )
        print("raw_output:")
        print(preview_output(str(item["raw_output"])))
        print()


def collect_sensor_snapshot() -> Dict[str, object]:
    samples: List[Dict[str, object]] = []
    status = probe_sensor_status()

    ismc_command = build_ismc_command()
    if ismc_command is not None:
        raw = run_command(ismc_command)
        ismc_samples = parse_ismc_temperatures(raw)
        if ismc_samples:
            samples.extend(ismc_samples)
        else:
            status.append("ismc ran but no temperature value was parsed")

    if shutil.which("osx-cpu-temp"):
        raw = run_command(["osx-cpu-temp"])
        value = parse_temperature_output(raw)
        if value is not None:
            samples.append(
                {
                    "sensor_name": "CPU",
                    "metric_name": "temperature",
                    "value": value,
                    "unit": "C",
                    "source": "osx-cpu-temp",
                }
            )

    if shutil.which("istats"):
        raw = run_command(["istats", "cpu", "temp", "--value-only"])
        value = parse_temperature_output(raw)
        if value is not None:
            samples.append(
                {
                    "sensor_name": "CPU",
                    "metric_name": "temperature",
                    "value": value,
                    "unit": "C",
                    "source": "istats",
                }
            )

    sudo_available = can_run_powermetrics_with_sudo() if shutil.which("powermetrics") and os.geteuid() != 0 else None
    powermetrics_command = build_powermetrics_command(sudo_available=sudo_available)
    if powermetrics_command is not None:
        raw = run_command(powermetrics_command)
        value = parse_powermetrics_temperature(raw)
        if value is not None:
            samples.append(
                {
                    "sensor_name": "CPU",
                    "metric_name": "temperature",
                    "value": value,
                    "unit": "C",
                    "source": "powermetrics",
                }
            )
        else:
            status.append("powermetrics ran but no temperature value was parsed")

    deduped: List[Dict[str, object]] = []
    seen = set()
    for sample in samples:
        key = (sample["sensor_name"], sample["metric_name"], sample["source"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(sample)
    preferred_temperature = select_preferred_temperature(deduped)
    status.extend(build_temperature_alerts(deduped))
    return {
        "sensor_samples": deduped,
        "sensor_status": status,
        "preferred_temperature": preferred_temperature,
    }
