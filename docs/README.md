# ELSA 2.8.2 — Groq Stage 1

ELSA 2.8.2 moves conversational language processing from local Ollama chat
models to Groq Cloud while keeping macOS tools, SQLite memory, the HUD, and
file operations local.

## Configure Groq
1. Extract this folder.
2. Open Terminal in `ELSA-full/ELSA`.
3. Run `python3 -m pip install -r requirements.txt` if dependencies are not installed.
4. Run `python3 setup_groq.py` and paste your Groq API key when prompted.
   The key is stored in macOS Keychain; it is not written to `.env` or the ZIP.
5. Run `python3 setup_groq.py --check` to verify configuration.
6. Double-click `Start ELSA.command`.

## Model roles
- Chat: `openai/gpt-oss-120b`
- Router: `openai/gpt-oss-20b`
- Expert rewrite: `openai/gpt-oss-120b`
- Vision: `qwen/qwen3.8-27b` (separate multimodal model)

Model IDs can be changed in `ELSA/.env`. The default API base is
`https://api.groq.com/openai/v1`.

## Local vs cloud
- Groq handles chat, routing, expert rewrite, and enabled vision requests.
- macOS tools, Finder actions, file operations, and SQLite remain local.
- Ollama is optional and used only for local semantic embeddings (`nomic-embed-text`).
  ELSA no longer downloads or loads local chat/router/expert models.
- There is no automatic fallback to Ollama if Groq fails. The actual error is shown.

## Privacy defaults
- Conversation messages and the relevant context required to answer are sent to Groq.
- Full local paths are reduced to basenames in router-side filesystem context.
- Local file excerpts are not sent to Groq unless `GROQ_ALLOW_FILE_CONTENT_UPLOAD=true`.
- Images/screenshots are not sent to Groq unless `GROQ_ALLOW_IMAGE_UPLOAD=true`.
- Device hardware profile is not added to the cloud prompt unless
  `GROQ_SEND_DEVICE_PROFILE=true`.
- The `.env` file and API key are not included in the release ZIP.

To opt in to file excerpt upload or image upload, copy `ELSA/.env.example` to
`ELSA/.env` and explicitly change the relevant setting to `true`.

## Semantic file search
Ollama may still be started for local embeddings. It is not used for chat,
routing, or normal text generation. If Ollama is not installed/running, ordinary
Groq chat and local macOS tools remain available, while semantic embedding
features may be unavailable.

## Tests
From `ELSA/`:
```bash
python3 run_tests.py
```
The Groq provider tests use mocked HTTP responses and do not require an API key
or network. A real Groq smoke test requires a configured key and internet access.

## Optional ELSA Network Manager (Stage 1)

ELSA 2.8.3 can route Groq requests through a project-local Xray SOCKS proxy.
This is disabled by default. See `ELSA/docs/NETWORK_MANAGER_STAGE1.md` for the
Keychain import, Xray installation, route-isolation checks, and activation steps.
