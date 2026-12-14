# Alexa Voice (separate from ELSA/ and ui/)

Setup:   bash voice/setup.sh   then put FISH_API_KEY in voice/.env
Test:    voice/venv/bin/python3 -m voice.cli say "Hello"      (from the ELSA-full folder)
         voice/venv/bin/python3 -m voice.cli wake
Run:     double-click "Start ELSA Voice.command"
Always-on in the background: bash voice/launchd/install_launchagent.sh

Flow: wake word -> start Alexa + HUD if needed -> "Yes?" -> listen -> STT (faster-whisper)
      -> Alexa WebSocket (same one the HUD uses) -> reply streamed to Fish Audio TTS
      (offline: macOS `say`, English only).

Voice HTTP API (localhost, port 8766):
  POST /speak {"text": "..."} | POST /stop | GET /status

Wake word "Alexa" is already configured with openWakeWord. To replace it, train a custom model and set wake.model to its .onnx path.
Offline Persian TTS: add a Piper engine in tts/ (next step).


## Emotion-aware voice expression

The ELSA bridge attaches a turn-correlated `voice_expression` profile to the
first streamed chunk and final frame. The voice service applies it without
changing the emotional state or the visible chat text.

- Fish Audio uses the existing voice ID and the configured `s2.1-pro` model,
  adding one private natural-language direction tag to the spoken stream and
  applying a small speed adjustment.
- The macOS `say` fallback applies only the speed adjustment. It does not
  provide Fish-level emotional intonation.
- Voice-originated replies and replies typed in the HUD use the same profile.
- Speech recognition, wake-word detection and microphone capture are unchanged.

Install/update the current SDK after pulling the branch:

```bash
voice/venv/bin/python -m pip install -r voice/requirements.txt
```


## Live Fish emotion smoke test

Run from the repository root:

```bash
voice/venv/bin/python -m voice.fish_emotion_smoke --language both
```

The script uses the existing Fish voice ID, model and latency settings from
`voice/config.yaml`. It generates six short samples per language: an untagged
baseline plus upbeat, gentle, affectionate, sulking and firm delivery. The text
stays identical within each language so the emotional delivery can be compared.
It writes timestamped WAV files and a `manifest.json` under
`voice/emotion_samples/`; generated audio is git-ignored.

Use `--language fa` or `--language en` for six requests only. The script asks
for confirmation before sending requests to Fish Audio. Add `--yes` only when
you intentionally want to skip that prompt. This is a live API test, separate
from the mocked integration tests in CI.
