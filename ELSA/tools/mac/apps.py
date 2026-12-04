from __future__ import annotations

import subprocess

from tools.mac.common import apple_script, esc_applescript, msg


def app_action(action: str, app_name: str = "", language: str = "fa") -> str:
    action = action.strip().lower()
    app_name = app_name.strip()

    if action in {"list", "status"}:
        # Read the same verified foreground-app list for both operations.
        # Do not infer running status from installed applications or chat history.
        output = apple_script('tell application "System Events" to get name of every process whose background only is false')
        apps = [part.strip() for part in output.split(",") if part.strip()]
        if action == "list":
            return msg(language, "برنامه‌های باز:\n", "Running apps:\n") + (
                "\n".join(f"- {name}" for name in apps) or msg(language, "موردی پیدا نشد.", "None found.")
            )
        if not app_name:
            raise ValueError(msg(language, "اسم برنامه لازمه.", "App name is required."))
        found = any(name.casefold() == app_name.casefold() for name in apps)
        if language == "en":
            return f"{app_name} is {'running' if found else 'not running'} among visible apps."
        return f"{'بله' if found else 'نه'}، {app_name} {'بین برنامه‌های باز دیده می‌شه' if found else 'بین برنامه‌های باز دیده نمی‌شه'}."

    if not app_name:
        raise ValueError(msg(language, "اسم برنامه لازمه.", "App name is required."))

    safe = esc_applescript(app_name)
    if action == "open":
        subprocess.run(["/usr/bin/open", "-a", app_name], check=True)
        return msg(language, f"آره، {app_name} رو باز کردم.", f"Yep, I opened {app_name}.")
    if action == "activate":
        apple_script(f'tell application "{safe}" to activate')
        return msg(language, f"{app_name} رو آوردم جلو.", f"I brought {app_name} to the front.")
    if action == "hide":
        apple_script(f'tell application "System Events" to set visible of process "{safe}" to false')
        return msg(language, f"{app_name} رو مخفی کردم.", f"I hid {app_name}.")
    if action == "quit":
        apple_script(f'tell application "{safe}" to quit')
        return msg(language, f"{app_name} رو بستم.", f"I quit {app_name}.")

    raise ValueError(msg(language, "عملیات برنامه معتبر نیست.", "Unknown app action."))
