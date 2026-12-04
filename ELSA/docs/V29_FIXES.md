# ELSA v29 — Voice reliability, low-latency speech, and Mac-wide search

## Voice

- MOSS runtime is local-cache-only. Conversation-time synthesis no longer performs Hugging Face downloads/reconstruction.
- Added `voice/cache_moss_model.py` to download/repair the MOSS cache explicitly before runtime.
- MOSS daemon protocol bumped to v4 so stale v28 daemons are replaced automatically.
- Voice is warmed before the interactive prompt instead of competing with Gemma during the first answer.
- OmniVoice fallback now waits for a genuinely `ready` daemon instead of treating `loading` as ready.
- MOSS streaming interval reduced to 0.22s, playback prebuffer reduced to 0.08s, and CoreAudio latency set to `low`.
- Live speech emits the first complete phrase immediately, then batches later clauses to reduce model restarts and punctuation gaps.
- Existing Persian combining marks (َ ِ ُ ً ٍ ٌ ّ ْ and hamza marks) remain preserved through normalization.

## Search / files

- Unscoped file/content/semantic searches default to `computer` instead of `home`.
- `computer` uses global Spotlight for filename discovery across the indexed Mac.
- Fallback traversal covers Home, Applications, Library, and mounted Volumes while avoiding protected/noisy system internals.
- `preview_file`, `get_file_info`, directory listing, open/reveal/copy-path can read paths outside Home when macOS permissions allow.
- Mutating operations (rename/move/copy/trash/extract destinations) remain Home-restricted for safety.
- Search result presentation still shows friendly basenames while exact paths remain private runtime grounding.

## One-time MOSS cache preparation

Run with the same Python environment used by MOSS:

```bash
~/ELSA-OmniVoiceLab/.venv/bin/python voice/cache_moss_model.py
```

After it reports `MOSS cache ready`, normal ELSA runtime does not need Hugging Face network access for MOSS.
