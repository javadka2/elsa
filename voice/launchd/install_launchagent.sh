#!/bin/bash
# Makes the voice service start at login and stay alive in the background
# (no Terminal needed). Run once:   bash voice/launchd/install_launchagent.sh
set -e
VOICE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(dirname "$VOICE_DIR")"
PY=""
for v in venv .venv; do [ -x "$VOICE_DIR/$v/bin/python3" ] && PY="$VOICE_DIR/$v/bin/python3" && break; done
[ -z "$PY" ] && echo "venv not found in $VOICE_DIR" && exit 1

LABEL="com.elsa.voice"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
mkdir -p "$VOICE_DIR/logs" "$HOME/Library/LaunchAgents"

cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>$PY</string><string>-m</string><string>voice.server</string>
  </array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin</string>
    <key>PYTHONUNBUFFERED</key><string>1</string>
  </dict>
  <key>StandardOutPath</key><string>$VOICE_DIR/logs/voice.out.log</string>
  <key>StandardErrorPath</key><string>$VOICE_DIR/logs/voice.err.log</string>
</dict></plist>
PL

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Installed. ELSA voice now runs in the background and starts at login."
echo "Logs: $VOICE_DIR/logs/   Stop: bash $VOICE_DIR/launchd/uninstall_launchagent.sh"
