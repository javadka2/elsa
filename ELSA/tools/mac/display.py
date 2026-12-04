from __future__ import annotations

import shutil
import subprocess

from tools.mac.common import msg


def display_control(action: str, value: int | None = None, language: str = "fa") -> str:
    action = action.strip().lower()
    if action == "sleep":
        subprocess.run(["/usr/bin/pmset", "displaysleepnow"], check=True)
        return msg(language, "نمایشگر رو خواب کردم.", "I put the display to sleep.")

    if action in {"brightness_get", "brightness_set"}:
        binary = shutil.which("brightness") or "/opt/homebrew/bin/brightness"
        if not shutil.which("brightness") and not __import__("pathlib").Path(binary).exists():
            return msg(
                language,
                "کنترل مستقیم روشنایی هنوز ابزار `brightness` رو پیدا نکرد. اگه خواستی بعداً با Homebrew نصبش می‌کنیم.",
                "Direct brightness control needs the `brightness` utility, which isn't installed yet.",
            )
        if action == "brightness_get":
            result = subprocess.run([binary, "-l"], capture_output=True, text=True, check=False)
            return result.stdout.strip() or result.stderr.strip()
        if value is None:
            raise ValueError(msg(language, "درصد روشنایی لازمه.", "Brightness percentage is required."))
        percent = max(0, min(100, int(value)))
        subprocess.run([binary, f"{percent / 100:.2f}"], check=True)
        return msg(language, f"روشنایی رو گذاشتم روی حدود {percent} درصد.", f"I set brightness to about {percent}%.")

    raise ValueError(msg(language, "عملیات نمایشگر معتبر نیست.", "Unknown display action."))
