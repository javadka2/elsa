# ELSA v24 stable mode

This release deliberately keeps the interaction path that was stable before the Sentinel experiments:

- `main.py` always shows status and `You:`
- typed chat is the primary input
- voice output stays asynchronous/streaming
- Wake Word / Sentinel / microphone STT remain paused
- v24 only adds local search and macOS tools around the stable core

The next major phase is UI. Wake/Sentinel will be revisited after UI/Web Search when the core is frozen again.
