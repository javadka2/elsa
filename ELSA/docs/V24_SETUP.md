# ELSA v24 setup

This version keeps the stable v23 interaction/voice path and adds Deep Search v2 + Advanced Mac Tools.

## 1. Install the new Python dependencies

Use the same Python that runs ELSA:

```bash
/usr/local/bin/python3 -m pip install -r ~/Desktop/ELSA/requirements.txt
```

## 2. Semantic search model

Only needed for conceptual/semantic file search:

```bash
ollama pull nomic-embed-text
```

If you skip this, filename/content/metadata search still works.

## 3. Optional tools

`ripgrep` is optional. ELSA has a fallback, but `rg` makes exact code/text search faster.

```bash
brew install ripgrep
```

Brightness control is optional:

```bash
brew install brightness
```

## 4. Start ELSA normally

```bash
/usr/local/bin/python3 ~/Desktop/ELSA/main.py
```

Wake/Sentinel/STT experiments remain paused. This version intentionally does not touch them.
