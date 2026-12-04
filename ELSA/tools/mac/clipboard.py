from __future__ import annotations

import subprocess

from tools.mac.common import msg


def clipboard_action(action: str, text: str = "", language: str = "fa") -> str:
    action = action.strip().lower()
    if action == "get":
        result = subprocess.run(["/usr/bin/pbpaste"], capture_output=True, text=True, check=False)
        content = result.stdout
        if not content:
            return msg(language, "Clipboard خالیه.", "The clipboard is empty.")
        return msg(language, "محتوای Clipboard:\n", "Clipboard contents:\n") + content[:8000]
    if action == "set":
        subprocess.run(["/usr/bin/pbcopy"], input=text, text=True, check=True)
        return msg(language, "متن رو توی Clipboard گذاشتم.", "I copied the text to the clipboard.")
    if action == "clear":
        subprocess.run(["/usr/bin/pbcopy"], input="", text=True, check=True)
        return msg(language, "Clipboard پاک شد.", "Clipboard cleared.")
    raise ValueError(msg(language, "عملیات Clipboard معتبر نیست.", "Unknown clipboard action."))
