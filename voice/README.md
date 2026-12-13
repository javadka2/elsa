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
