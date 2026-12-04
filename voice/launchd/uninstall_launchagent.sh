#!/bin/bash
LABEL="com.elsa.voice"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
echo "ELSA voice background service removed."
