from __future__ import annotations

import shutil
import socket
import subprocess
from pathlib import Path

from tools.mac.common import msg


def _battery() -> str:
    result = subprocess.run(["/usr/bin/pmset", "-g", "batt"], capture_output=True, text=True, check=False)
    return result.stdout.strip()


def _network() -> str:
    hostname = socket.gethostname()
    ip = "unknown"
    for iface in ["en0", "en1"]:
        result = subprocess.run(["/usr/sbin/ipconfig", "getifaddr", iface], capture_output=True, text=True, check=False)
        if result.stdout.strip():
            ip = result.stdout.strip()
            break
    return f"Host: {hostname}\nLocal IP: {ip}"


def _memory_cpu() -> str:
    try:
        import psutil
        memory = psutil.virtual_memory()
        cpu = psutil.cpu_percent(interval=0.25)
        return f"CPU: {cpu:.1f}%\nMemory: {memory.percent:.1f}% used ({memory.used / 1024**3:.1f} GB / {memory.total / 1024**3:.1f} GB)"
    except Exception:
        vm = subprocess.run(["/usr/bin/vm_stat"], capture_output=True, text=True, check=False).stdout.strip()
        return vm[:2000]


def system_info(category: str = "all", language: str = "fa") -> str:
    category = category.strip().lower()
    parts: list[str] = []
    if category in {"all", "battery"}:
        parts.append("Battery:\n" + _battery())
    if category in {"all", "disk"}:
        usage = shutil.disk_usage(Path.home())
        parts.append(f"Disk:\nUsed {usage.used / 1024**3:.1f} GB / {usage.total / 1024**3:.1f} GB, free {usage.free / 1024**3:.1f} GB")
    if category in {"all", "memory", "cpu"}:
        parts.append(_memory_cpu())
    if category in {"all", "network"}:
        parts.append("Network:\n" + _network())
    if not parts:
        raise ValueError(msg(language, "دسته اطلاعات سیستم معتبر نیست.", "Unknown system info category."))
    return "\n\n".join(parts)
