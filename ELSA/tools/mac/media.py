from __future__ import annotations

from tools.mac.common import apple_script, msg


def _is_running(name: str) -> bool:
    try:
        return apple_script(f'tell application "System Events" to (name of processes) contains "{name}"').lower() == "true"
    except Exception:
        return False


def _target(target: str) -> str:
    target = target.strip().lower()
    if target in {"music", "spotify"}:
        return "Music" if target == "music" else "Spotify"
    if _is_running("Spotify"):
        return "Spotify"
    return "Music"


def media_control(action: str, target: str = "auto", language: str = "fa") -> str:
    app = _target(target)
    action = action.strip().lower()
    if action in {"play_pause", "toggle"}:
        apple_script(f'tell application "{app}" to playpause')
        return msg(language, f"پخش {app} رو toggle کردم.", f"Toggled {app} playback.")
    if action == "play":
        apple_script(f'tell application "{app}" to play')
        return msg(language, "پخش شد.", "Playing.")
    if action == "pause":
        apple_script(f'tell application "{app}" to pause')
        return msg(language, "Pause شد.", "Paused.")
    if action == "next":
        apple_script(f'tell application "{app}" to next track')
        return msg(language, "رفتم ترک بعدی.", "Skipped to the next track.")
    if action == "previous":
        apple_script(f'tell application "{app}" to previous track')
        return msg(language, "برگشتم ترک قبلی.", "Went back to the previous track.")
    if action == "status":
        script = f'tell application "{app}" to if player state is not stopped then return (name of current track) & " — " & (artist of current track)'
        try:
            status = apple_script(script)
        except Exception:
            status = ""
        return msg(language, f"الان روی {app}: {status or 'چیزی درحال پخش نیست.'}", f"On {app}: {status or 'nothing is playing.'}")
    raise ValueError(msg(language, "عملیات مدیا معتبر نیست.", "Unknown media action."))
