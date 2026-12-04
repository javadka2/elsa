# ELSA v26 — targeted stability fixes

This version intentionally changes only the issues reported after v25:

- Real token streaming in Terminal for ordinary Gemma chat replies.
- Smoother MOSS playback using concurrent generation + playback instead of serial generate/play cycles.
- Fewer TTS request boundaries on long Persian replies.
- Gentler Persian pronunciation hints (especially final ه words such as صفحه).
- Early cleanup of macOS `Malloc*` debug environment variables to stop noisy child-Python warnings.
- Deterministic, confirmation-gated Trash/delete handling.
- A real `list_directory` tool that lists immediate files AND folders.
- Deterministic follow-up for “داخلش/درونش چی هست” and Desktop contents.

Sentinel, STT, system info, volume, screenshot, reminders, memory and the rest of the stable v25 behavior are intentionally unchanged.
