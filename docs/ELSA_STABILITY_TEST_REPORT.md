# ELSA Stage 2 — Test Report

## Result
The final isolated regression runner completed successfully: **8/8 test scripts passed**.

## Existing regression scripts
- `test_identity.py`
- `test_bridge.py`
- `test_tools_v33.py`
- `test_engine_v33.py`
- `conversation/test_router_patterns.py`
- `conversation/test_router_followups.py`
- `conversation/test_language.py`

## New Stage 2 coverage
`test_stability_fixes.py` contains 10 focused regression cases, including:
- Symlink recursion loop is skipped.
- ZIP extraction through an existing symlink is rejected.
- Invalid numeric configuration falls back safely.
- Failed forced rebuild preserves the previous semantic index.
- Successful forced rebuild swaps the staged index.
- Empty changed files do not keep stale indexed content.
- Index freshness uses the completed scan timestamp.
- Tool errors are emitted as `error`, not `done`.
- Failed turns remove their persisted unanswered user row.
- Background summary tasks are cancelled before provider shutdown.

## Static checks
- Python AST parse: no syntax errors across the engine source.
- Launcher: `bash -n` passed.
- Electron main/preload and WebSocket hook: `node --check` passed.
- HUD CSS: 145 rules parsed with no CSS parse errors.
- Relative UI import references: no missing files.

## Not run
- Full Vite/Electron production build: `node_modules` was not present and dependency installation
  was not completed in this environment.
- macOS-only runtime checks (Finder, AppleScript, Screen Recording, real Ollama model calls,
  and app reactivation) must be performed on the target Mac.


## macOS path portability follow-up
The temporary test roots are now normalized with `Path.resolve()` before their SQLite
fixtures are seeded. This prevents `/var` versus `/private/var` aliases from making the
test fixture disagree with production root normalization.


## macOS path-alias follow-up
The forced-rebuild test now simulates two path spellings for the same directory using
a symlink alias. The implementation canonicalizes stored roots before deleting old
index rows. Focused stability tests and the full 8-script regression runner pass after
this fix.
