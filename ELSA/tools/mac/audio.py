from __future__ import annotations

import re

from tools.mac.common import apple_script, msg


def audio_control(action: str, value: int | None = None, language: str = "fa") -> str:
    action = action.strip().lower()
    if action == "get":
        raw = apple_script("get volume settings")
        volume_match = re.search(r"output volume:(\d+)", raw)
        muted_match = re.search(r"output muted:(true|false)", raw)
        volume = int(volume_match.group(1)) if volume_match else -1
        muted = muted_match.group(1) == "true" if muted_match else False
        return msg(language, f"ولوم الان {volume} درصده، mute={muted}.", f"Volume is {volume}%, muted={muted}.")
    if action == "set":
        if value is None:
            raise ValueError(msg(language, "درصد ولوم لازمه.", "Volume percentage is required."))
        value = max(0, min(100, int(value)))
        apple_script(f"set volume output volume {value}")
        return msg(language, f"ولوم رو گذاشتم روی {value} درصد.", f"I set the volume to {value}%.")
    if action == "mute":
        apple_script("set volume with output muted")
        return msg(language, "صدا mute شد.", "Muted.")
    if action == "unmute":
        apple_script("set volume without output muted")
        return msg(language, "صدا از mute دراومد.", "Unmuted.")
    raise ValueError(msg(language, "عملیات صدا معتبر نیست.", "Unknown audio action."))
