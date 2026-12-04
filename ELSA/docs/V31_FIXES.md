# v31 — audit fixes (conversation quality, speed, stability)

## Answer quality
- One system message instead of 4. Gemma (via Ollama) renders extra system messages as extra user turns, which diluted the personality prompt. Memories, language rule and clock are now merged into the single system message; the clock is last so Ollama keeps its prompt cache.
- History is cleaned before each call: consecutive same-role messages are merged and a failed turn no longer leaves a dangling user message.
- Personality prompt: no markdown in normal chat (the UI shows plain text and TTS had to strip it), shorter sentences, no filler openers, two extra style examples.
- `<think>` stripping also handles a reply cut off mid-thought.

## Speed
- Explicit `num_ctx` for every call (`CHAT_NUM_CTX=6144`, `ROUTER_NUM_CTX=4096`, `EXPERT_NUM_CTX=8192`). Before, Ollama's default window (usually 4096) silently dropped old history once personality prompt + memories + 12 turns grew. The three Gemma callers (chat, expert-rewrite, STT resolver) share one value so Ollama never reloads the model between them.
- Router false positives: ordinary sentences ("write me a poem", "make it shorter", «کرم ضد آفتاب», «فرمول انرژی», «حافظه انسان…») used to wake the routing model. They now go straight to Gemma. Real tool requests still route (see `conversation/test_router_patterns.py`).
- `ROUTER_KEEP_ALIVE=10m` (was 0): the small routing model stays warm, so a tool request no longer pays a model load. Set it back to `0` in `.env` if RAM gets tight.

## Voice / pronunciation (removed later, see below)
- `36%` is spoken as «۳۶ درصد» / "36 percent"; `|`, `—`, `→` become pauses instead of being read out; `10:30` keeps its colon (it used to become "10، 30"); numeric ranges say «تا» / "to".
- `Javad`/`ELSA` replacement only matches whole Latin words (`Javadoc` is left alone).

## Stability
- Ollama errors are readable: server down → "Can't reach Ollama…", missing model → "ollama pull <model>" (before: a bare HTTP status).
- `reminder_loop` survives a database/notification error (it used to die silently, so no reminder fired until restart) and marks a reminder done before notifying.
- «مک رو قفل کن» now reaches `power_control` (only «قفل کن مک» did).

## Housekeeping
- 32 Finder duplicates (`* 2.py`, `* 2.md`) moved to `_old_copies/` (3 of the .py ones differed from the originals: `voice/service 2.py`, `cache_moss_model 2.py`, `test_normalizer 2.py`).
- `.env` and `_old_copies/` added to `.gitignore`.

## Tests
```
PYTHONPATH=. python voice/test_normalizer.py
PYTHONPATH=. python conversation/test_router_patterns.py
```

## v32 — voice removed, shutdown, memory
- The whole voice stack is gone: `voice/` (MOSS, OmniVoice, Whisper STT, hands-free, mic, wake words, text normalizer), the Sentinel wake-word app, `runtime_state.py`, their config/.env blocks, docs and `mlx-whisper`/`sounddevice` from requirements. The Gemma "STT resolver" that only served hands-free input was removed from the engine too. Source size: 916 KB -> 416 KB.
- Saying «خاموش شو» / "shut down" now sends a `shutdown` frame: the HUD window closes and the engine unloads the Ollama models (Ctrl+C still keeps them warm).
- Lower RAM defaults: `ROUTER_KEEP_ALIVE=60s`, `CHAT_NUM_CTX=4096`, `EXPERT_NUM_CTX=6144`. `ollama_low_memory.sh` sets Flash Attention, a q8 KV cache and a single parallel slot on the Ollama server.
