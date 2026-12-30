"""Where does the RAM go? Groups running processes into ELSA's parts and prints their size.

    python3 ram_report.py

Nothing is changed or sent anywhere. Numbers are resident memory (RSS) as macOS reports it.
"""
from __future__ import annotations

import os
import sys

NAME_ONLY = {"Ollama (local embeddings)", "VPN (xray)"}      # a path or editor mentioning the word is not the process

GROUPS = (
    ("Ollama (local embeddings)", ("ollama",)),
    ("HUD (Electron)", ("electron", "elsa hud", "alexa hud")),
    ("ELSA engine (python)", ("elsa/main.py", "elsa-full/elsa/main.py")),
    ("Voice service (python)", ("voice.server", "voice/server.py", "-m voice", "voice.cli")),
    ("VPN (xray)", ("xray",)),
    ("Browser / Chrome", ("google chrome", "chrome helper", "safari", "firefox")),
)


def classify(name: str, cmdline: str) -> str:
    for label, needles in GROUPS:
        text = (name if label in NAME_ONLY else f"{name} {cmdline}").lower()
        if any(needle in text for needle in needles):
            return label
    return "Other"


def summarize(processes: list[tuple[str, str, int]]) -> dict[str, dict]:
    """processes: (name, cmdline, rss_bytes) -> {group: {"bytes": n, "count": k, "top": [(name, bytes)]}}"""
    groups: dict[str, dict] = {}
    for name, cmdline, rss in processes:
        entry = groups.setdefault(classify(name, cmdline), {"bytes": 0, "count": 0, "top": []})
        entry["bytes"] += rss
        entry["count"] += 1
        entry["top"].append((name, rss))
    for entry in groups.values():
        entry["top"] = sorted(entry["top"], key=lambda item: -item[1])[:3]
    return groups


def gib(value: float) -> str:
    return f"{value / 1024 ** 3:5.2f} GB"


def main() -> int:
    try:
        import psutil
    except ImportError:
        print("Install psutil first:  pip install psutil")
        return 1
    rows = []
    for process in psutil.process_iter(["name", "cmdline", "memory_info"]):
        try:
            info = process.info
            rows.append((info["name"] or "?", " ".join(info["cmdline"] or []), info["memory_info"].rss))
        except (psutil.Error, AttributeError, TypeError):
            continue
    groups = summarize(rows)
    memory, swap = psutil.virtual_memory(), psutil.swap_memory()
    print(f"RAM {gib(memory.total).strip()} total | used {memory.percent:.0f}% | available {gib(memory.available).strip()} | swap used {gib(swap.used).strip()}\n")
    print(f"{'part':28s} {'memory':>10s}  processes")
    for label, entry in sorted(groups.items(), key=lambda item: -item[1]["bytes"]):
        top = ", ".join(f"{n} {gib(b).strip()}" for n, b in entry["top"])
        print(f"{label:28s} {gib(entry['bytes']):>10s}  {entry['count']:>3d}  ({top})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
