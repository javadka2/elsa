# ELSA v23 stability checklist

1. Run `python3 main.py` and confirm `ELSA is running` + `You:` appear.
2. Type a normal message. The text reply must appear immediately when ready.
3. The next `You:` prompt must appear without waiting for speech playback.
4. On the first MOSS run, allow time for the one-time model download/load.
5. On later replies, speech should begin from the first streamed audio chunk
   instead of waiting for a complete WAV generation.
6. Type another message while ELSA is speaking; the previous speech should be
   interrupted and the new text interaction should take priority.
7. Persian and English should both use the same cloned ELSA reference voice.
8. Wake word / microphone input are intentionally out of scope for this build.
