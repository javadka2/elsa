#!/usr/bin/env python3
"""Remove everything the OLD EDITH voice stack left on this Mac (stdlib only).

    python3 remove_voice_leftovers.py            # dry run: shows what it finds
    python3 remove_voice_leftovers.py --apply    # stops daemons + wake-word agent, removes sockets/pids
    python3 remove_voice_leftovers.py --apply --heavy
                                                  # ...and deletes the voice venvs and model caches
                                                  # (asks first; backs up your reference voice .wav)

It never touches Ollama models, the EDITH project folder or the database.
"""
from __future__ import annotations

import argparse
import glob
import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

HOME = Path.home()
LABEL = "com.edith.sentinel"
PLIST = HOME / "Library" / "LaunchAgents" / f"{LABEL}.plist"
SENTINEL_APP = HOME / "Applications" / "EDITH Sentinel.app"
SUPPORT = HOME / "Library" / "Application Support" / "EDITH"

PROCESS_MARKERS = (
    "moss_daemon", "omnivoice_daemon", "omnivoice_worker", "persian_stt_daemon",
    "persian_stt_worker", "handsfree_service", "mic_source", "sentinel.py",
    "EDITHSentinel", "chatterbox",
)
SOCKET_MARKERS = ("moss", "omnivoice", "stt", "sentinel", "mic", "chatterbox")
VENVS = [HOME / "EDITH-OmniVoiceLab", HOME / "EDITH-STTLab", HOME / "EDITH-VoiceLab"]
HF_PATTERNS = [
    "models--*MOSS*", "models--*OmniVoice*", "models--*omnivoice*", "models--*whisper*",
    "models--*chatterbox*", "models--ResembleAI--*",
]
HF_DIRS = [HOME / ".cache" / "huggingface" / "hub"]


def size_of(path: Path) -> int:
    if path.is_symlink() or path.is_file():
        try:
            return path.lstat().st_size
        except OSError:
            return 0
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} GB"


def find_processes() -> list[tuple[int, str]]:
    try:
        out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, check=False).stdout
    except OSError:
        return []
    found = []
    for line in out.splitlines():
        pid_text, _, command = line.strip().partition(" ")
        if not pid_text.isdigit() or int(pid_text) == os.getpid():
            continue
        if "remove_voice_leftovers" in command:
            continue
        if any(marker in command for marker in PROCESS_MARKERS):
            found.append((int(pid_text), command.strip()[:110]))
    return found


def find_small_leftovers() -> list[Path]:
    items: list[Path] = []
    for base in {Path("/tmp"), Path(tempfile.gettempdir())}:
        for path in glob.glob(str(base / "edith*")):
            if any(marker in Path(path).name.lower() for marker in SOCKET_MARKERS):
                items.append(Path(path))
    for name in ("edith-sentinel.pid", "edith-main.pid"):
        if (SUPPORT / name).exists():
            items.append(SUPPORT / name)
    for extra in (PLIST, SENTINEL_APP):
        if extra.exists():
            items.append(extra)
    return items


def find_heavy() -> list[Path]:
    items = [venv for venv in VENVS if venv.exists()]
    for hub in HF_DIRS:
        for pattern in HF_PATTERNS:
            items.extend(Path(p) for p in glob.glob(str(hub / pattern)))
    seen, unique = set(), []
    for item in items:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


def stop_processes(processes: list[tuple[int, str]]) -> None:
    for pid, _ in processes:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    time.sleep(2)
    for pid, _ in processes:
        try:
            os.kill(pid, 0)
        except OSError:
            continue
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def backup_reference_voices() -> Path | None:
    wavs = []
    for venv in VENVS:
        voices = venv / "voices"
        if voices.exists():
            wavs.extend(voices.glob("*.wav"))
    if not wavs:
        return None
    target = HOME / "Documents" / "EDITH-voice-backup"
    target.mkdir(parents=True, exist_ok=True)
    for wav in wavs:
        shutil.copy2(wav, target / wav.name)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="actually stop/remove (default is a dry run)")
    parser.add_argument("--heavy", action="store_true", help="with --apply: also delete voice venvs and model caches")
    args = parser.parse_args()

    processes = find_processes()
    small = find_small_leftovers()
    heavy = find_heavy()

    print("Running voice/wake-word processes:")
    print("\n".join(f"  {pid:>7}  {cmd}" for pid, cmd in processes) or "  none")
    print("\nSmall leftovers (LaunchAgent, app, sockets, pid files):")
    print("\n".join(f"  {human(size_of(p)):>10}  {p}" for p in small) or "  none")
    print("\nHeavy leftovers (virtualenvs, downloaded voice models):")
    print("\n".join(f"  {human(size_of(p)):>10}  {p}" for p in heavy) or "  none")
    print(f"\n  heavy total: {human(sum(size_of(p) for p in heavy))}")

    if not args.apply:
        print("\nDry run only. Re-run with --apply (add --heavy to also free the disk space).")
        return

    domain = f"gui/{os.getuid()}"
    if PLIST.exists():
        try:
            subprocess.run(["launchctl", "bootout", domain, str(PLIST)], capture_output=True, check=False)
        except OSError:
            pass  # not macOS
    stop_processes(find_processes())
    for path in find_small_leftovers():
        shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)
    print("\n✅ Voice processes stopped, wake-word agent and sockets removed.")

    if args.heavy and heavy:
        backup = backup_reference_voices()
        if backup:
            print(f"Reference voice .wav files copied to: {backup}")
        if input(f"\nDelete {len(heavy)} heavy items ({human(sum(size_of(p) for p in heavy))})? type yes: ").strip() == "yes":
            for path in heavy:
                shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)
                print(f"  removed {path}")
        else:
            print("Skipped heavy deletion.")
    print("\nAlso free the Python packages of the old voice stack:  pip uninstall -y mlx-whisper sounddevice")


if __name__ == "__main__":
    main()
