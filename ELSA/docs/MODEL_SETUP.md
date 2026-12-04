# Model setup — ELSA 2.8.2

ELSA uses Groq Cloud for chat, routing, and expert language processing.

## 1. Configure the API key
From the `ELSA` directory:

```bash
python3 -m pip install -r requirements.txt
python3 setup_groq.py
python3 setup_groq.py --check
```

The setup helper stores the key in macOS Keychain. Do not paste the key into
source files, `.env`, screenshots, or chat messages.

## 2. Model roles
Defaults in `.env.example`:
- Chat: `openai/gpt-oss-120b`
- Router: `openai/gpt-oss-20b`
- Expert rewrite: `openai/gpt-oss-120b`
- Vision: `qwen/qwen3.8-27b`

Change model IDs in `ELSA/.env` only if the model is available to your Groq
account and supports the features ELSA uses.

## 3. Local Ollama
Ollama is no longer used for language generation. It is retained only for local
semantic embeddings (`nomic-embed-text`). The launcher does not download local
chat/router/expert models.

## 4. Privacy controls
Image upload and local file excerpt upload are disabled by default:
- `GROQ_ALLOW_IMAGE_UPLOAD=true`
- `GROQ_ALLOW_FILE_CONTENT_UPLOAD=true`

Only enable these after deciding that selected images or file excerpts may be
sent to Groq. Recent conversation text and relevant memory context are sent to
Groq because it is the configured language model provider.

## 5. Provider failure behavior
There is no automatic Ollama fallback. Authentication errors, internet
failures, context errors, and Groq rate limits are surfaced to the user.
