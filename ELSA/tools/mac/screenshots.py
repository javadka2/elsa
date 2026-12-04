from __future__ import annotations

import subprocess
from datetime import datetime
from pathlib import Path

from search.common import resolve_user_path
from tools.mac.common import msg


def take_screenshot(mode: str = "screen", path: str = "", language: str = "fa") -> str:
    mode = mode.strip().lower()
    if path.strip():
        raw = Path(path).expanduser()
        if not raw.is_absolute():
            raw = Path.home() / "Desktop" / raw
        output = resolve_user_path(str(raw))
    else:
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        output = Path.home() / "Desktop" / f"ELSA_Screenshot_{stamp}.png"
    output.parent.mkdir(parents=True, exist_ok=True)

    command = ["/usr/sbin/screencapture"]
    if mode == "interactive":
        command.append("-i")
    elif mode == "window":
        command.extend(["-i", "-W"])
    elif mode != "screen":
        raise ValueError(msg(language, "حالت اسکرین‌شات معتبر نیست.", "Unknown screenshot mode."))
    command.append(str(output))
    subprocess.run(command, check=True)
    return msg(language, f"اسکرین‌شات ذخیره شد: {output}", f"Screenshot saved: {output}")
