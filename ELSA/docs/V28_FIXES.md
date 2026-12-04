# ELSA v28 — live voice + grounded filesystem search

## What changed

- Ordinary Gemma replies now feed completed sentences into TTS while Ollama is still streaming the rest of the answer to the terminal.
- MOSS playback keeps one audio stream open for the whole live reply, so sentence boundaries do not repeatedly reopen CoreAudio.
- Code fences are skipped by live speech and replaced by one short spoken note.
- MOSS now resolves the Hugging Face repository to a local snapshot before loading, disables Xet/CAS downloads, performs a real reference-voice warm-up, and falls back to OmniVoice if the streaming model is unavailable.
- Signed CDN/CAS errors are no longer dumped into the terminal. Full diagnostics go to `~/Library/Logs/ELSA/voice-errors.log`.
- Exact existence questions inside Desktop/Downloads/Documents use a direct filesystem check instead of Spotlight/fuzzy search.
- Directory listings and normal file-search results display names instead of `/Users/...` paths. Exact paths remain private runtime context for follow-up actions.
- Bare technical filenames are made more pronounceable for TTS by reading `_`, `-`, and `.` separators as spaces. Screen text is unchanged.

## Intentionally unchanged

Sentinel, wake word, voice input/STT, system info, volume controls, screenshots, reminders, memory, Trash confirmation, and the stable typed-chat behavior remain unchanged.
