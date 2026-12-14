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

- Fish Audio uses the same voice ID for both languages. English keeps the
  configured model (currently `s2.1-pro`); Persian uses the free `s3-pro-free` tier with
  `language=fa`. Both paths add the same private emotion-direction tag and
  apply the subtle Emotion Engine speed adjustment.
- The macOS `say` fallback applies only the speed adjustment. It does not
  provide Fish-level emotional intonation.
- Voice-originated replies and replies typed in the HUD use the same profile.
- Speech recognition, wake-word detection and microphone capture are unchanged.

Install/update the current SDK after pulling the branch:

```bash
voice/venv/bin/python -m pip install -r voice/requirements.txt
```



## Shared English and Persian Fish voice

The Fish voice ID is shared by both languages:
`ca3cbbf1948741f5a5b1eccf6acc28ce` (Invisisble Woman).

- English continues using the existing `tts.fish.model` setting (`s2.1-pro`
  by default), with the previous automatic language handling unchanged.
- Persian text is detected from the first complete spoken sentence and routed
  to `tts.fish.model_fa: s3-pro-free` with `language_fa: fa`.
- Both routes use the same Fish voice ID and the same Emotion Engine profile.
  Emotion direction and subtle speech-speed changes therefore apply to both.
- The language decision uses the first sentence already primed by the TTS
  manager; it does not buffer the whole reply or make an extra LLM request.
- Persian defaults to `s3-pro-free`; the adapter omits the `latency` option
  required by the free tier. This tier has usage/availability limits and is not
  a guarantee of unlimited free service.

To change the Persian model or language code, edit only the `fish` section in
`voice/config.yaml`. The English model and voice ID are not replaced.

## Live Fish emotion smoke test

Run from the repository root:

```bash
voice/venv/bin/python -m voice.fish_emotion_smoke --language both
```

The script uses the existing Fish voice ID and sample rate from
`voice/config.yaml`. It defaults to `s3-pro-free` and Persian (`fa`), and
generates six short samples: an untagged baseline plus upbeat, gentle,
affectionate, sulking and firm delivery. Use `--model s3-pro` only if you
intentionally want the paid endpoint, `--model s2.1-pro` for comparison, or `--language both`
to generate English control samples too. The text stays identical within each
language so the emotional delivery can be compared.
It writes timestamped WAV files and a `manifest.json` under
`voice/emotion_samples/`; generated audio is git-ignored.

Use `--language fa` or `--language en` for six requests only. The script asks
for confirmation before sending requests to Fish Audio. Add `--yes` only when
you intentionally want to skip that prompt. This is a live API test, separate
from the mocked integration tests in CI.
