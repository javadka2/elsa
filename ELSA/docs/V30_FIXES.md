# ELSA v30 — Persian Voice Recovery & Smooth Prosody

- Persian no longer silently falls back to OmniVoice when MOSS fails.
- Fixed startup readiness reporting: `Voice: ready` is printed only for a healthy backend.
- MOSS cache bootstrap now downloads both the main checkpoint and `MOSS-Audio-Tokenizer-v2`, then runs a real Persian clone smoke test.
- Conversation-time MOSS is strictly offline after local resolution.
- Reduced MOSS streaming interval and prebuffer for faster first audio.
- Later live prose is grouped more aggressively so commas/full stops stay inside one TTS generation instead of creating multi-second generation gaps.
- OmniVoice chunks are larger as a last-resort English fallback, reducing synthesis gaps.
- Added `voice/diagnose_moss.py` for offline cache diagnostics.

Before testing v30, run once:

```bash
~/ELSA-OmniVoiceLab/.venv/bin/python voice/cache_moss_model.py
```

Expected startup afterwards:

```text
🔊 Voice: ready (moss)
```

If startup says Voice unavailable, do **not** judge Persian quality yet; run the cache bootstrap/diagnostic first.
