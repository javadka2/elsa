# App Intelligence acceptance

This checklist distinguishes implementation, simulated checks and actual macOS
behavior. No earlier implementation commit is proof that a live task works.

## A. Offline first (no live model comparison)

From ELSA, using the existing virtualenv:

    .venv/bin/python run_app_acceptance.py --report app-acceptance.json

The isolated runner copies tracked Python and JSONL files from the current
working tree, without .env or databases, and creates a temporary HOME for each
test. It checks syntax and runs 16 regression scripts plus the benchmark
fixture check. Python-level outbound sockets and subprocess launches are
blocked inside the test scripts. These checks are guardrails, not a complete OS
sandbox. No package installations, live model calls or UI mutations are intended.
A timeout or nonzero exit is a failure. The JSON report records status, elapsed
time and revision (working tree content may differ from that revision).
Do not reset or discard local changes. If an import is missing, report it;
do not install dependencies automatically. The original run_tests.py remains
the broader legacy regression runner, not an isolated sandbox.

First user-run result: 16/18 offline checks passed on revision 18122e4.
All app-specific contract scripts passed. The Groq provider script was blocked
by its missing explicit entry point; a contextual file-listing regression
was also detected. Both are addressed in source; rerun the suite before
claiming either fix passed. No live Mac/API acceptance yet.

## B. Real Mac acceptance (manual, after A is green)

Use throwaway documents and non-sensitive windows. For external actions stop
at the confirmation screen unless the user specifically approves that action.

| Case | Expected observation |
| --- | --- |
| Installed vs running | Known installed closed app, hidden running app, foreground app all distinguished |
| Open/activate/hide/quit | Exact bundle identity; observed process state; no success on failed readback |
| Freshly installed app | Rescan detects new bundle without changing code |
| Spotify/Music/IINA/QuickTime/Podcasts/TV | Check current real playback title/state; simple playback only on explicit target; no substitution |
| Browser playback | Report unknown when interfaces cannot verify state |
| Notes/Pages | Create disposable document, type Persian and English, save, reopen and compare actual content |
| GUI ambiguity | Duplicate/disabled control does not receive guessed click |
| Vision | Opt-in only; non-sensitive window; moved/stale frame refuses input; scroll/drag stays in same window |
| Multi-app | Open a disposable file in another app, retain target and verify actual output |
| App Store | Search and identify intended app; stop at install approval or user authentication |
| Homebrew | Probe and inspect package metadata; stop at approval unless explicitly authorized |
| Recovery | Interruption does not replay a mutation; inspection-only confirmation reads current state |
| API usage | Several consecutive chat/agent requests; record input/output tokens, latency, HTTP 429s, retry outcome |
| Router | Simple unambiguous commands need no unnecessary model call; complex requests retain original task |
| Voice | Verify the existing login item, listening, wake word, STT and TTS separately; no startup changes |
| Search | Check real OCR, fresh/stale files, BGE-M3 retrieval, pagination and resource use separately |

For test reports record expected and observed behavior, app/version, pass/fail/
blocked, and sanitized diagnostics. Do not include API keys, private messages or
window captures. No claim of all-app compatibility from a sample; include
unseen apps from the supplied inventory. Do not move to live tests when the
offline gate fails. No destructive operation or purchase is required.

## C. Exit criteria

All offline checks pass; live cases either pass or have explicit documented
limitations; no regression to Voice, Deep Search, VPN or chat; measured token
usage and rate-limit behavior acceptable. No benchmark is rerun merely because
an implementation was committed. Rename to ALEXA and Web Search remain separate
work; no offline chat model is introduced.

## Live feedback follow-up
The user confirmed 18/18 offline checks before the live HUD run. Live tests exposed incorrect app activation, bundle naming, media status routing, oversized TPM requests and missing message copy. A generic routing/identity/sizing patch and copy controls were implemented; revised offline and live checks remain pending. Voice changes remove a redundant preflight and record Fish first-audio latency; playback speed was not altered. Next live cases should vary app names and phrasing instead of repeating only the original cases.

## Live latency regression follow-up

User HUD run: local lifecycle commands took approximately 12–25 seconds; a foreground request visibly succeeded but verification failed. Replace per-process Apple Events with NSWorkspace snapshots (PyObjC or bounded JXA). Record dispatch and verification timing separately. Media-wide status must route locally without selecting the previous app; flat printed tool directives must not be shown or replayed. Explicit UI-only playback status reports observed window titles separately from unknown playback state, without cloud planning. Actual live latency, AppKit/JXA behavior, and IINA playback-state support remain unverified.

Additional timing logs distinguish user-save, routing, tool execution, assistant-save, command dispatch, verification, first text and turn total. These measurements do not log conversation content. Use them to identify any remaining delay before changing TTS.

User live timing: open 325ms, show 156ms, quit 224ms, Notes open 477ms, media-wide status 82ms. Copy size accepted; basic lifecycle accepted. Playback requests failed before routing completed (local budget error). The compact domain-scoped router replaces the oversized all-tools prompt, preserves current user input, and limits route completion to 768 tokens. Simple media transport has a generic local path; named/genre media still requires planning. Natural lifecycle replies remain based on verified state, without a model round trip. Actual playback, unsupported player interfaces and real cloud routing remain pending.

## Live HUD follow-up — OS query and in-app search

Reported totals: open Spotify 420 ms; search playlist 16.634 s; OS version 43.890 s (including 28.7 s budget wait) and 5.654 s; app status 106 ms; foreground query 80 ms. The two OS requests and explicit in-app search fell through to ordinary chat; no relevant tool execution was recorded. Do not treat the chat reply as evidence of search. The status report said Spotify was not running; the cause of the negative live observation is not established. The foreground question is distinct from listing all running apps; Electron may be the development HUD.

Changes: narrow OS-version reads use system_profile/os_version locally; explicit in-app search or named playback with a uniquely verified installed destination dispatches to app_do with the entire original request. The app planner still interprets and executes the task using existing safety and observation gates. Invalid router JSON no longer falls back to chat; repeated tool-call format errors in router/app-agent requests are bounded. Named running-state responses are concise, recheck a negative observation once, and do not guess across conflicting bundle identities. Only the exact observed local HUD bundle path is relabeled ELSA, not other Electron apps. Existing lifecycle and direct media execution are unchanged.

Re-run all isolated checks and then live tests with app status before and after a verified launch, list vs foreground, OS questions in both languages and a conceptual OS question, search without playback, and named playback. Record actual observed search/playback state, per-role Groq usage and timing. Neither live Mac acceptance nor the full offline suite has been verified for this revision; keep Web Search phase gated.
