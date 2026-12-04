# ELSA — Stage 2 Stability Audit

This stage is based on the user-approved `ELSA-Persian-font-tune.zip`.

## Scope boundaries
- No Groq integration.
- No Web Search or Voice implementation.
- No Router redesign or new tools.
- No change to the UI layout or Persian font work.
- Deep Search behavior/ranking is not being redesigned. The only Deep Search changes
  here protect the existing semantic index from data loss and stale empty-file content.

## Confirmed issues fixed
1. Recursive file traversal now skips symlink entries, preventing symlink cycles from
   making indexing/search hang indefinitely.
2. ZIP extraction resolves each archive member through existing symlinks and verifies
   real path containment inside the extraction folder. String-prefix containment was
   insufficient.
3. Invalid numeric `.env` values now fall back to safe defaults instead of crashing
   ELSA during configuration import.
4. Forced semantic-index rebuilds are staged and swapped only after a successful scan.
   An embedding failure no longer deletes the last known-good index.
5. Semantic index freshness is recorded per completed root scan, rather than inferred
   from the newest individual file timestamp.
6. If a previously indexed file becomes empty, its old semantic chunks are removed.
7. Tool invocation errors now emit an `error` status instead of a false `done` status.
8. A failed or cancelled conversation turn removes its persisted unanswered user row,
   keeping the SQLite history aligned with the in-memory history.
9. Conversation summary tasks are cancelled before the Ollama client is closed.
10. Bridge shutdown cancels and awaits active chat/tool tasks before the engine closes.
11. Electron global shortcuts now target the current BrowserWindow after macOS app
    reactivation, rather than retaining a destroyed window reference.
12. The launcher verifies all declared Python document dependencies and reads the
    Ollama URL/bridge port from the same `.env`-backed config as the engine.
13. Added `run_tests.py` to execute the legacy offline regression scripts in separate
    processes; those scripts install test doubles in `sys.modules` and should not be
    collected together in one pytest process.

## New regression coverage
`test_stability_fixes.py` covers symlink loops, ZIP extraction through symlinks,
invalid numeric configuration, failed/successful forced index rebuilds, empty-file
index cleanup, completed-scan timestamps, tool failure status, failed-turn history
cleanup, and summary-task shutdown.

## Remaining validation
- Runtime behavior still needs to be checked on the target macOS machine.
- The full Vite/Electron production build was not run here because `ui/node_modules`
  was not included in the supplied archive and dependency installation did not finish
  in this environment.
- The current test runner does not exercise real macOS permissions, Finder, AppleScript,
  Screen Recording, Ollama model execution, or actual Electron window reactivation.


## macOS portability follow-up
The first macOS run exposed a test-fixture portability issue: temporary paths can be
reported under `/var/...` while `Path.resolve()` canonicalizes them to `/private/var/...`.
The successful-rebuild and scan-age fixtures now canonicalize their temporary roots
before seeding SQLite, matching the production `resolve_root()` behavior. This was a
test-fixture correction; no production semantic-index code was changed for this finding.


## macOS follow-up: canonical root aliases
A target-macOS run exposed a real cleanup bug: the same temporary directory was
stored in SQLite once as `/var/...` and once as `/private/var/...`. Forced rebuild
previously deleted old rows using raw SQL string equality, so the old file remained.
The rebuild now canonicalizes persisted roots with `Path.resolve()` before selecting
stale rows, removes associated chunks/files by exact paths, and replaces scan timestamps
for equivalent aliases. The cleanup uses a temporary SQLite table to avoid host-parameter
limits for larger indexes.

The successful-rebuild regression now creates a symlink alias to the same directory,
so this macOS path-equivalence behavior is tested deterministically on all platforms.
