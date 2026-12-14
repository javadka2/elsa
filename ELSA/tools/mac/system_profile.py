"""What ELSA knows about THIS Mac: model, chip, RAM, macOS, storage, battery,
displays and installed apps. Also a one-line summary that goes into the prompt,
so «اطلاعات سیستم منو داری؟» never gets «نه»."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from functools import lru_cache
from pathlib import Path

from tools.mac.common import msg

_APP_DIRS = [Path("/Applications"), Path.home() / "Applications", Path("/System/Applications")]


def _out(command: list[str], timeout: int = 20) -> str:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def parse_hardware(json_text: str) -> dict:
    """Pick the useful fields from `system_profiler SPHardwareDataType -json`.
    Serial number and hardware UUID are deliberately NOT read."""
    try:
        item = json.loads(json_text)["SPHardwareDataType"][0]
    except (ValueError, KeyError, IndexError, TypeError):
        return {}
    return {
        "name": item.get("machine_name", ""),
        "model": item.get("machine_model", ""),
        "chip": item.get("chip_type") or item.get("cpu_type", ""),
        "cores": item.get("number_processors", ""),
        "memory": item.get("physical_memory", ""),
    }


def _hardware() -> dict:
    return parse_hardware(_out(["/usr/sbin/system_profiler", "SPHardwareDataType", "-json"], 30))


def _macos() -> str:
    name = _out(["/usr/bin/sw_vers", "-productName"]) or "macOS"
    version = _out(["/usr/bin/sw_vers", "-productVersion"])
    return f"{name} {version}".strip() if version else ""


def _uptime() -> str:
    match = re.search(r"sec = (\d+)", _out(["/usr/sbin/sysctl", "-n", "kern.boottime"]))
    if not match:
        return ""
    seconds = max(0, int(time.time()) - int(match.group(1)))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    return f"{days}d {hours}h {rest // 60}m" if days else f"{hours}h {rest // 60}m"


@lru_cache(maxsize=1)
def device_summary() -> str:
    """One short line for the system prompt (computed once, ~1 s)."""
    hw = _hardware()
    parts = [p for p in (hw.get("name"), hw.get("chip"), f"{hw['memory']} RAM" if hw.get("memory") else "", _macos()) if p]
    return ", ".join(parts)


def _storage() -> str:
    usage = shutil.disk_usage(Path.home())
    return f"{usage.used / 1024**3:.0f} GB used of {usage.total / 1024**3:.0f} GB, {usage.free / 1024**3:.0f} GB free"


def _battery() -> str:
    lines = [_out(["/usr/bin/pmset", "-g", "batt"])]
    try:
        power = json.loads(_out(["/usr/sbin/system_profiler", "SPPowerDataType", "-json"], 30))["SPPowerDataType"]
        for item in power:
            info = item.get("sppower_battery_health_info")
            if info:
                lines.append(
                    f"Cycle count: {info.get('sppower_battery_cycle_count', '?')}, "
                    f"condition: {info.get('sppower_battery_health', '?')}, "
                    f"max capacity: {info.get('sppower_battery_health_maximum_capacity', '?')}"
                )
    except Exception:
        pass
    return "\n".join(line for line in lines if line)


def _displays() -> str:
    try:
        data = json.loads(_out(["/usr/sbin/system_profiler", "SPDisplaysDataType", "-json"], 30))["SPDisplaysDataType"]
        rows = []
        for gpu in data:
            for display in gpu.get("spdisplays_ndrvs", []):
                rows.append(f"{display.get('_name', 'Display')}: {display.get('_spdisplays_resolution', display.get('spdisplays_resolution', '?'))}")
        return "\n".join(rows)
    except Exception:
        return ""


def installed_apps() -> list[str]:
    names: set[str] = set()
    for base in _APP_DIRS:
        try:
            for entry in base.iterdir():
                if entry.suffix == ".app":
                    names.add(entry.stem)
        except OSError:
            continue
    return sorted(names, key=str.lower)


def system_profile(section: str = "all", language: str = "fa") -> str:
    section = (section or "all").strip().lower()
    valid = {"all", "hardware", "software", "os_version", "storage", "battery", "displays"}
    if section not in valid:
        raise ValueError(msg(language, "بخش اطلاعات سیستم معتبر نیست.", "Unknown system profile section."))
    if section == "os_version":
        version = _macos()
        if not version:
            return msg(language, "نتونستم نسخهٔ macOS رو تأیید کنم.", "I couldn't verify the macOS version.")
        return msg(language, f"نسخهٔ سیستم‌عامل مک‌ات {version} هست.", f"You're running {version}.")
    parts: list[str] = []
    if section in {"all", "hardware"}:
        hw = _hardware()
        parts.append(
            "Hardware:\n"
            f"Model: {hw.get('name', '?')} ({hw.get('model', '?')})\n"
            f"Chip: {hw.get('chip', '?')}\nCores: {hw.get('cores', '?')}\nMemory: {hw.get('memory', '?')}"
        )
    if section in {"all", "software"}:
        version = _macos()
        if not version:
            version = msg(language, "نسخهٔ macOS قابل تأیید نیست.", "Couldn't verify the macOS version.")
        parts.append(f"Software:\n{version}\nUptime: {_uptime() or '?'}")
    if section in {"all", "storage"}:
        parts.append(f"Storage:\n{_storage()}")
    if section in {"all", "battery"}:
        battery = _battery()
        if battery:
            parts.append(f"Battery:\n{battery}")
    if section in {"all", "displays"}:
        displays = _displays()
        if displays:
            parts.append(f"Displays:\n{displays}")
    return "\n\n".join(parts)


def list_installed_apps(query: str = "", limit: int = 80, language: str = "fa") -> str:
    apps = installed_apps()
    if query.strip():
        apps = [a for a in apps if query.strip().lower() in a.lower()]
    if not apps:
        return msg(language, "برنامه‌ای با این مشخصات پیدا نکردم.", "I couldn't find a matching app.")
    limit = max(1, min(int(limit), 300))
    shown = apps[:limit]
    heading = msg(language, f"{len(apps)} برنامه پیدا شد:", f"Found {len(apps)} apps:")
    more = "" if len(apps) <= limit else msg(language, f"\n… و {len(apps) - limit} مورد دیگر", f"\n… and {len(apps) - limit} more")
    return heading + "\n" + "\n".join(f"- {name}" for name in shown) + more
