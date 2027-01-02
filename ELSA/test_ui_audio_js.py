"""Runs the HUD microphone helper tests with node (skipped when node is not installed)."""
import shutil
import subprocess
import sys
from pathlib import Path

TEST = Path(__file__).resolve().parents[1] / "ui" / "src" / "lib" / "audioWav.test.mjs"


def main() -> int:
    node = shutil.which("node")
    if not node:
        print("node not found: HUD audio helper test skipped")
        return 0
    result = subprocess.run([node, str(TEST)], capture_output=True, text=True, timeout=60)
    print(result.stdout.strip() or result.stderr.strip())
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
