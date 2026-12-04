# ELSA rename-only verification report

## Scope
Identity rename only. No Groq provider, stability fixes, Router redesign, Deep Search,
Web Search, Voice, or new system capabilities were added.

## Passed
- `test_identity.py` — ELSA name/personality, Persian and English shutdown phrases,
  and non-destructive SQLite database copy.
- `test_bridge.py`
- `test_tools_v33.py`
- `test_engine_v33.py`
- `conversation/test_router_patterns.py`
- `conversation/test_router_followups.py`
- `conversation/test_language.py`
- Python source compilation (`compileall`, exit code 0).
- Launcher shell syntax (`bash -n`).
- Electron main/preload JavaScript syntax (`node --check`).
- Relative UI import/file references.

## Not run
- Full Vite/Electron production build: `ui/node_modules` was not present in the supplied
  ZIP, so the UI build was not run. The normal launcher installs UI dependencies on
  first launch. The JS import paths and Electron entrypoint syntax were checked.

## Data preservation
The old SQLite database is copied, not moved or deleted. ELSA checks the old engine
folder and a sibling `EDITH-full/EDITH/data/` location. If the old project is elsewhere,
set `ELSA_LEGACY_DATABASE_PATH` to its `edith.db` path before first launch.
