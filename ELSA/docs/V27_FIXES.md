# ELSA v27 — Voice flow, code-switching, and exact folder follow-ups

This release deliberately keeps the stable v26 core, tools, search, text streaming,
Trash confirmation, system info, volume, screenshot, memory, reminders, and paused
Sentinel/STT architecture unchanged.

## Voice

- MOSS-TTS keeps ordinary Persian text ordinary instead of hard-coding vowel marks
  word by word. Manual over-diacritization was causing artifacts such as duplicated
  final vowels.
- ELSA/Javad keep deterministic speech-only pronunciation overrides.
- English technical words are no longer rewritten into Persian spellings. Mixed
  Persian/Latin speech omits the MOSS language tag so MOSS v1.5 can use its native
  code-switching behavior.
- Pure Persian and pure English still receive explicit language tags for stability.
- Long MOSS requests are larger (fewer request boundaries), while true streaming is
  preserved.
- Playback now starts with a small audio prebuffer and uses the stable CoreAudio
  latency profile. This gives the generator a lead and reduces micro-pauses between
  streamed audio chunks.
- Raw filesystem paths remain exact on screen but are still removed from speech.

## Persian vs English reply language

Persian commands that contain long English filenames or app names now remain Persian.
The sentence language is detected from conversational structure instead of blindly
counting every Latin character in a filename.

## Folder follow-ups

Explicit folder names now override pronouns and previous search paths. For example:

- `فایل و فولدرهای درون پوشه پایتون رو بخون`
- `نه نه فولدر python منظورمه`

will resolve the real `python` directory instead of silently reusing a previous
`py` result or allowing the chat model to invent directory contents.

## Project layout

All project documentation Markdown files now live under `docs/` so the ELSA root
stays focused on runtime code and configuration.
