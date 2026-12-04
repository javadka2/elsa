from __future__ import annotations

import subprocess

from tools.mac.common import apple_script, msg


def power_control(action: str, confirm: bool = False, language: str = "fa") -> str:
    action = action.strip().lower()
    if action == "lock":
        # Ctrl+Cmd+Q. This can require Accessibility depending on macOS settings.
        try:
            apple_script('tell application "System Events" to keystroke "q" using {control down, command down}')
        except Exception:
            subprocess.run(["/usr/bin/pmset", "displaysleepnow"], check=False)
        return msg(language, "مک رو قفل کردم.", "Locked the Mac.")
    if action == "sleep":
        if not confirm:
            return msg(language, "برای Sleep کردن خود مک تأیید می‌خوام.", "I need confirmation before putting the Mac to sleep.")
        apple_script('tell application "System Events" to sleep')
        return msg(language, "مک می‌ره Sleep.", "Putting the Mac to sleep.")
    if action in {"shutdown", "restart"}:
        if not confirm:
            return msg(language, f"برای {action} کردن مک تأیید صریح می‌خوام.", f"I need explicit confirmation before {action}.")
        command = "shut down" if action == "shutdown" else "restart"
        apple_script(f'tell application "System Events" to {command}')
        return msg(language, "انجامش می‌دم.", "Doing it now.")
    raise ValueError(msg(language, "عملیات پاور معتبر نیست.", "Unknown power action."))
