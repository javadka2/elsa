# ELSA v25 — focused stability fixes

This version intentionally keeps the v24 features that already tested well (system info, volume, screenshots, typed chat, streaming voice backend, etc.) and changes only the problem areas reported after v24 testing.

## Fixed

### Persian / long-form voice
- Added pronunciation-only Persian diacritics for ambiguous words such as `صفحه -> صَفحِه`, `جواد -> جَواد`, `نتیجه -> نَتیجِه`.
- Raw POSIX paths, filenames full of underscores, and path metadata remain visible on screen but are not read literally by TTS.
- Multi-result path lists are spoken as one short summary instead of slash/underscore/date noise.
- Long MOSS replies are split at natural sentence/clause boundaries and each segment gets a fresh Persian context. Screen text is unchanged. This is specifically to reduce long-reply language drift.

### Rename
- Short follow-ups such as `اسمش رو بکن foo.txt` are deterministically routed to the previous concrete file path instead of falling through to normal chat.

### Trash confirmation and execution
- Trash is now protected by a hard two-turn confirmation gate in the conversation engine. The router cannot bypass it even if it emits `confirm=true`.
- After the explicit confirmation, ELSA moves the item directly to `~/.Trash`, avoiding Finder Automation permission problems.
- An unrelated next message cancels the pending destructive action, so a later casual `آره` cannot trigger an old request.

### Local search grounding
- Questions about whether a file/folder/project exists are routed to local search instead of being answered from model guesses.
- File-name search is filename-grounded; natural Spotlight content matches are no longer treated as evidence that a same-named file/folder exists.
- Persian search aliases such as `پایتون -> python` are supported for names.
- Python project discovery now recognizes directories containing `.py` files, not only directories with `pyproject.toml` / `requirements.txt`.
- Exact content search now has a pure-Python fallback for source code/text when `ripgrep` is not installed. v24's fallback only covered document formats.

## Deliberately unchanged
- system info
- volume / mute
- screenshots
- clipboard
- media controls
- normal typed main loop
- current MOSS streaming backend / fallback model selection
- Sentinel / wake / STT remain paused as before
