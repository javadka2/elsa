#!/bin/bash
# Alexa voice service (wake word + speech). It runs in THIS Terminal window on purpose:
# macOS gives the microphone to the Terminal app and to programs running inside it, but gives only
# silence to a bare background Python process. Keep this window open (it minimizes itself);
# closing it stops the voice.
cd "$(dirname "$0")" || exit 1
PY=voice/venv/bin/python3
[ -x "$PY" ] || { echo "Run first:  bash voice/setup.sh"; read -r -p "Press Enter..." _; exit 1; }

if curl -fsS --max-time 1 "http://127.0.0.1:${ELSA_VOICE_PORT:-8766}/status" >/dev/null 2>&1; then
  echo "The voice service is already running. Nothing to do."; sleep 3; exit 0
fi

# Tuck this window away (matched by its own tty, so no other Terminal window is touched).
if [ "${ELSA_VOICE_MINIMIZE:-1}" != "0" ]; then
  MYTTY="$(tty)"
  ( sleep 2; osascript >/dev/null 2>&1 <<OSA
tell application "Terminal"
  repeat with w in windows
    try
      if (tty of selected tab of w) is "$MYTTY" then set miniaturized of w to true
    end try
  end repeat
end tell
OSA
  ) &
fi

export PYTHONUNBUFFERED=1
exec "$PY" -u -m voice.server
