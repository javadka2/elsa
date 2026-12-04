"""Find a physical macOS network interface for Xray's socket binding."""
from __future__ import annotations

import os
import re
import subprocess
import sys


class NetworkInterfaceError(RuntimeError):
    pass


def detect_physical_interface(override: str | None = None) -> str:
    requested = (override or os.getenv("ELSA_NETWORK_INTERFACE", "auto")).strip()
    if requested and requested.lower() != "auto":
        if requested.startswith(("utun", "lo", "bridge", "awdl", "llw", "gif", "stf")):
            raise NetworkInterfaceError("A VPN/virtual interface cannot be used for ELSA's direct uplink")
        return requested

    if sys.platform != "darwin":
        raise NetworkInterfaceError("Automatic physical-interface detection is supported on macOS only")

    command = "/usr/sbin/networksetup"
    try:
        result = subprocess.run(
            [command, "-listallhardwareports"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except Exception as error:
        raise NetworkInterfaceError("Could not inspect macOS hardware network interfaces") from error

    blocks = re.split(r"(?=Hardware Port:)", result.stdout)
    candidates: list[tuple[int, str]] = []
    for block in blocks:
        port_match = re.search(r"Hardware Port:\s*(.+)", block)
        device_match = re.search(r"Device:\s*([A-Za-z0-9_.-]+)", block)
        if not port_match or not device_match:
            continue
        port_name = port_match.group(1).strip().lower()
        device = device_match.group(1).strip()
        if device.startswith(("utun", "lo", "bridge", "awdl", "llw", "gif", "stf", "anpi")):
            continue
        priority = 0 if "wi-fi" in port_name or "wifi" in port_name else 1 if "ethernet" in port_name else 2
        try:
            address = subprocess.run(
                ["/usr/sbin/ipconfig", "getifaddr", device],
                capture_output=True,
                text=True,
                timeout=3,
                check=True,
            ).stdout.strip()
        except Exception:
            address = ""
        if address:
            candidates.append((priority, device))

    if not candidates:
        raise NetworkInterfaceError(
            "No active physical Wi-Fi/Ethernet interface was found. ELSA will not fall back to the system VPN route."
        )
    candidates.sort()
    return candidates[0][1]
