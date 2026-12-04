# Working with any Mac app

`app_do` operates any installed app from a plain request ("play jazz on Spotify", "write this in Notes",
"what is on screen in Pages", "export this as PDF"). Nothing is written per app.

How it works
1. ELSA finds the app in `data/app_catalog.json` (links, AppleScript dictionary, how readable its UI is).
2. The model plans ONE step at a time with generic primitives: open a link, AppleScript, menu item,
   press a control, type, key, read the window.
3. Every step is checked BEFORE it runs (`tools/mac/app_control.py`):
   - runs: reading, playback, creating notes/documents, navigation;
   - asks you first: send, delete, pay, post, quit, close, overwrite, run commands, calls, Return in
     messaging apps, anything that invites other people;
   - refused: shell commands, raw UI scripting inside scripts, links that run code, and the Passwords /
     Keychain apps (never read, never driven).
4. A risky step pauses with the exact action; say «تأیید»/“confirm” to continue or anything else to cancel.
   The approval is signed, so the model cannot approve for you.
5. After each step the model sees what really happened, and its answer must come only from that.

Permissions (macOS 27)
- Accessibility and Screen Recording: Terminal (System Settings > Privacy & Security).
- Automation: macOS asks once per app. To answer all questions now:
  `cd ELSA && .venv/bin/python -m tools.mac.grant_automation` (running apps) or add `--launch`.
- Check what is missing: `.venv/bin/python apps_report.py`.
