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

Window-only visual fallback (implementation; real Mac acceptance pending)

- Uses existing VISION_MODEL and GROQ_ALLOW_IMAGE_UPLOAD. Disabled by default.
- Optional PyObjC Quartz/Cocoa and Pillow bridge in requirements.txt; imported
  lazily. Requires Screen Recording and Accessibility for visual input.
- Captures a normal on-screen window of the frontmost exact bundle via its
  Quartz window ID (no desktop screenshot fallback). Downscale to 1280 pixels.
  Vision sees the entire captured window, so enable only if comfortable with
  that window's contents being sent to Groq. Protected and terminal apps excluded.
- Model describes visible controls on a normalized 0..1000 grid. Max two vision
  observations per task; metadata only is retained in the signed local trace.
- Coordinate click, wheel scroll (1..5 lines), and drag within one window are
  bounded and always require signed approval. Use an immediately preceding
  frame; check app PID, window ID, geometry, image digest and point visibility
  again before dispatch. Frame expires after 180 seconds and is consumed once
  even if dispatch fails. A focused AXSecureTextField is refused when it can
  be identified; this is not comprehensive secret detection.
- Exact image comparison may reject animated windows; do not relax silently.
  Obstruction checks use Quartz window bounds, not perfect pixel hit testing.
  Input remains subject to macOS focus races; no promise of complete coverage.
- Input dispatch and pixel change are not proof of goal completion. Inspect
  fresh state; if the window closes or readback fails, stop without retrying.
- Cross-window drag, screen-wide menus, vision-only secure controls, and
  unattended pointer execution are intentionally not supported.

Multi-app workflow (implementation; real Mac acceptance pending)

- One original request and a local numbered trace with app name, exact bundle
  ID and observation status per step. Later steps retain the current target.
- Discover additional installed destinations by name/category without launching
  them. Explicit agent targets require a unique exact name or bundle ID.
- Default six steps; up to twelve for a multi-app task. Explicit evaluation
  limits remain bounded. Compact old observations using the existing planner.
- Open-document handoff accepts an absolute existing non-executable regular
  file from the original request or an exact line of an earlier script result.
  The user approves the destination and file. Check file identity, size and
  modification time again; dispatch through open -b to the exact bundle and
  inspect foreground/UI. This does not prove document content is loaded/saved.
- Signed approval is tied to exact target, task, trace and file fingerprint;
  expires after five minutes and cannot be consumed twice within the process.
- Report partial trace on model failure after steps; never replay the workflow
  automatically. Script semantics and final goal verification still require
  stronger validation. No arbitrary cross-window drag or clipboard capture.

Installation and Terminal intelligence (implementation; real Mac acceptance pending)

- Use actual installed app inventory for post-install checks. App Store uses
  the generic visible GUI; its menu/click/key inputs require approval. Account
  sign-in, payment, password dialogs and other authentication remain manual.
  No claim of completed install from an App Store button alone.
- Homebrew uses standard local executable paths and exact official core/cask
  metadata. package_info returns version, source, artifacts and installed state.
  package_install requires an earlier matching observation plus single-use
  signed approval of the concrete command. Recheck metadata before dispatch.
- Execute fixed argument vectors without a shell or inherited ELSA API keys.
  Noninteractive, bounded timeouts, no sudo/bootstrap/custom taps or automatic
  replay. Check Homebrew status and rescan bundles afterwards. Package installed
  does not necessarily mean a GUI application is installed.
- Read-only probes: macOS, architecture, root disk, developer tools, git,
  Homebrew. No arbitrary generated shell commands, package upgrades or
  uninstallation. Dependency changes may occur as part of approved installation.
- Homebrew commands execute as subprocesses, not in the user's existing
  Terminal tab. Raw terminal output and package metadata are untrusted data.
  Existing Homebrew configuration, network, OS permissions and package
  behavior can still prevent installation; actual Mac acceptance remains open.

Task verification and recovery (implementation; real Mac acceptance pending)

- done requires exact quotes from numbered eligible observations. Every
  modified app must have cited state evidence at/after its latest mutation.
  Dispatch alone, missing steps, fabricated quotes and refused/error records
  cannot establish completion. File metadata verification uses exact paths
  from the request or earlier script observation; it does not read contents.
- Evidence provenance is checked locally; semantic correctness is not proven.
  App-agent done results use verification=evidence_backed, and the engine
  records observed rather than completed. Existing tool APIs remain intact.
- Pending approvals are recorded separately rather than as finished work.
- Direct open/activate/hide/quit use resolved bundle identity and poll live runtime
  postconditions without retrying the command. Open/show send one LaunchServices
  reopen request even if already running or foreground; hide uses the same
  unambiguous aliases. Quit retains exact identity matching. Foreground and
  app visibility are verified, not individual document-window visibility. Unknown process flags are not
  treated as false; hidden running GUI apps remain in the listing.
- Model interruption, uncertain mutation, step limit and give_up can return
  a signed, expiring, single-use inspection-only recovery. Confirmation reads
  live foreground state (or package metadata), without repeating any input,
  activating an app, calling a model or resuming mutations. Full goal remains
  unverified. A new task is needed to continue editing/installing.
- No persistence across engine restarts, no universal rollback, no guarantee
  that quoted observations prove the user's intended semantic goal.

Permissions (macOS 27)
- Accessibility and Screen Recording: Terminal (System Settings > Privacy & Security).
- Automation: macOS asks once per app. To answer all questions now:
  `cd ELSA && .venv/bin/python -m tools.mac.grant_automation` (running apps) or add `--launch`.
- Check what is missing: `.venv/bin/python apps_report.py`.

Runtime latency follow-up: use native NSWorkspace process observations rather than serial System Events property calls. App catalog entries are cached briefly and rescanned on misses. Explicit UI-only media status may return window titles, not verified playback. Do not present an unsupported status as a playing track.
