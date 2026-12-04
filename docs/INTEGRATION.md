# ELSA + HUD (text-only)

```
ELSA-full/
├── ELSA/                       Python engine (text only) + bridge.py
├── ui/                          HUD (Electron + React)
├── Start ELSA.command          starts everything (double-click)
├── remove_legacy_voice_leftovers.py    cleans leftovers from the previous EDITH voice installation
└── ollama_low_memory.sh         one-time: lower Ollama's RAM use
```

## Run (one file)
Double-click **`Start ELSA.command`** (or `./"Start ELSA.command"` in a terminal).
It checks Python (creates `ELSA/.venv` and installs packages on the first run), runs `npm install` for the HUD
on the first run, starts Ollama if it is not running, offers to download missing models, starts the engine,
waits until it is ready and opens the HUD. Everything stops together: close the HUD window, press Ctrl+C
in the launcher window, or say «خاموش شو» / "shut down".

The first time macOS may refuse to open a downloaded `.command` file. Fix once:
```bash
cd ELSA-full
chmod +x "Start ELSA.command"
xattr -d com.apple.quarantine "Start ELSA.command"
```
Logs: HUD in `logs/hud.log`; the engine prints in the launcher window.
Use another Python: `ELSA_PYTHON=/path/to/python ./"Start ELSA.command"`.
Without the HUD (terminal chat): `cd ELSA && python main.py`.

## Existing local memory
On first startup, ELSA looks for the previous `edith.db` in the old engine folder
beside this project, or in a sibling `EDITH-full/EDITH/data/` folder. It copies
the database to `ELSA/data/elsa.db` using SQLite's backup API and leaves the
original file untouched. If your old project is elsewhere, set
`ELSA_LEGACY_DATABASE_PATH=/absolute/path/to/edith.db` before launching.

## Features
See `ELSA/docs/V33_TOOLS.md` (system info, screen/image vision, answers from your files, smarter memory,
Calendar/Notes/Reminders/Shortcuts, weather, timers, recurring reminders, folder organising, daily brief).
Permissions you will be asked for once: Automation (Calendar, Notes, Reminders), Screen Recording (screen vision).

## Voice
Voice (TTS, speech input, wake word) was removed on purpose and will be rebuilt from scratch.
`conversation/turn.py` is the single place a speech stream has to be attached to.
Run `python3 remove_legacy_voice_leftovers.py` only if you need to clear remnants of the previous EDITH voice installation.

## Security
The bridge listens on 127.0.0.1 only and rejects browser connections whose Origin is not the HUD
(`http://127.0.0.1:5173`, `http://localhost:5173`, `file://`). Extra origins: `ELSA_BRIDGE_ORIGINS`.
Port: `ELSA_BRIDGE_PORT` (default 8765).

## Tests
```bash
cd ELSA && for t in test_bridge.py test_tools_v33.py test_engine_v33.py conversation/test_router_patterns.py; do PYTHONPATH=. python $t; done
```


## Run the offline regression suite

From the engine directory:

```bash
cd ELSA
python run_tests.py
```

The runner starts each legacy test script in its own process so their offline
`sys.modules` test doubles cannot interfere with each other.


## Stage 2.6 — test the router without executing tools

From the engine directory:

```bash
python3 evaluate_router.py
```

This is a dry run: enter arbitrary Persian or English phrasing and inspect the
route ELSA proposes. It does not execute tools or change files.


## Stage 2.7 — conversation context

The engine keeps a bounded session history of up to 60 messages, sends only
the newest 12 verbatim messages to the answer model, and summarizes older
context in the background after 24 messages while idle. The summary prompt
follows the latest conversation language. This is session context; it is not
a persistent summary database.


## Stage 2.7.1 — file intelligence

- `count_directory_items` performs a non-recursive, local filesystem count by
  actual file/folder type and a fixed image-extension allowlist.
- Router follow-ups can use the last successful path from per-session tool
  activity when a private search result cache is unavailable.
- `write_file` verifies the exact UTF-8 content by reading the saved file back
  before returning a success message.
