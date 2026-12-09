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

Runtime state

- `app_action(action="status", app_name=...)` refreshes the installed-app catalog and checks live macOS process state separately.
- It reports installed-catalog membership, running, foreground, and visible as distinct facts; one is never inferred from another.
- `app_action(action="foreground")` reports the current frontmost application.
- `app_action(action="list")` lists visible GUI apps and marks the foreground app. Hidden apps can still be running and are reported by `status`.
- Runtime facts come from System Events at request time, not from the 24-hour installed-app cache or conversation history.

Media discovery (implementation; real Mac acceptance pending)

- Simple playback commands use the same live catalog and process snapshot for every app.
- A generic scripting-dictionary parser discovers declared application-level playback commands and properties. Commands requiring a document or another parameter go to the generic planner instead.
- No silent substitution of Music or Spotify for a different app. An explicit UI-only target goes to app_do, not another player.
- Automatic selection requires a single observed playing target and no known unresolved media candidate. Automatic status is scoped to readable scripting interfaces; it is not system-wide Now Playing.
- Direct mutations read back playback state or changed track metadata; an uncertain result is not retried. The generic agent still needs stronger observation verification.
- Named titles and multi-action media tasks retain the full request in app_do.
- The app inventory supplied by the user is a test/reference corpus only, not a runtime dependency.

Universal GUI automation (implementation; acceptance pending)

- UI calls bind to one live process by bundle identifier, check foreground state before input, and never retry a mutation using another process name.
- Read window names, exposed top-level menus, focus role, labels, AX roles, enabled flags and bounded values. Read additional controls with an offset; inspect menu items separately when exposed.
- Press/focus require a unique canonical label (optional observed role and front-window name). Missing, duplicate, disabled and secure controls fail closed. Focus is checked after setting AXFocused.
- Keyboard scrolling uses bounded Page Up/Down in the currently focused view, not a global wheel or arbitrary coordinates.
- Text paste requires non-secure editable focus. Text clipboard restoration is best effort and does not preserve rich formats.
- After UI input, read the current window without reactivation. Unavailable readback and mutating exceptions stop the task rather than automatically retrying. Dispatch is not proof of task completion. Keyboard input refuses a focused secure field when Accessibility identifies it.
- Accessibility may omit controls; no claim of full application coverage or semantic success verification. Vision/coordinate actions and robust multi-app workflow acceptance remain future work.

Permissions (macOS 27)
- Accessibility and Screen Recording: Terminal (System Settings > Privacy & Security).
- Automation: macOS asks once per app. To answer all questions now:
  `cd ELSA && .venv/bin/python -m tools.mac.grant_automation` (running apps) or add `--launch`.
- Check what is missing: `.venv/bin/python apps_report.py`.
