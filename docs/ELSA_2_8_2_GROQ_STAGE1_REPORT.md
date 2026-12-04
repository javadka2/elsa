# ELSA 2.8.2 — Groq Stage 1 Integration Report

## Scope
This release integrates Groq as ELSA's primary language-model provider. It does
not move the local macOS agent, file operations, SQLite database, or Electron HUD
to a server. There is no automatic fallback to Ollama.

## Provider roles
- Chat: `openai/gpt-oss-120b`
- Router: `openai/gpt-oss-20b`
- Expert rewrite: `openai/gpt-oss-120b`
- Vision: `qwen/qwen3.8-27b` (image upload is disabled by default)

The Groq Chat Completions API is called through its OpenAI-compatible HTTPS
endpoint. `httpx` was already a project dependency, so no Groq SDK is required.
The provider preserves the existing `chat`, `chat_stream`, `unload`, and `close`
interface used by the ELSA engine and tools.

## Local responsibilities retained
- macOS tool execution and permission checks
- Finder, file creation/read/write, and other local actions
- SQLite conversation history and memory
- Electron HUD and loopback WebSocket bridge
- Semantic file embeddings through optional local Ollama `nomic-embed-text`

Ollama chat, router, and expert models are no longer required or downloaded by
the launcher. Ollama is only an optional embedding service.

## Security and privacy
- API key lookup is lazy and supports macOS Keychain via `keyring`.
- `setup_groq.py` stores and verifies the key without printing it.
- Environment variable `GROQ_API_KEY` remains available for CI/development.
- The local `.env` and API key are not included in the release archive.
- No automatic provider fallback or automatic retry on quota errors.
- Full local paths are reduced to basenames in router-side filesystem context.
- Device hardware profile is omitted from cloud prompts by default.
- File excerpts and images are blocked from upload unless explicitly enabled
  with `GROQ_ALLOW_FILE_CONTENT_UPLOAD=true` and `GROQ_ALLOW_IMAGE_UPLOAD=true`.
- User messages and the relevant recent conversation/memory context needed to
  answer are sent to Groq. This is inherent to cloud language processing.

## Known limitations / next stages
- Groq does not unload models from the Mac because those models are cloud-hosted.
- Vision uses the separate `qwen/qwen3.8-27b` model. The model is currently
  listed as a preview model by Groq; availability and limits may change.
- Image upload is disabled by default; enable it only after accepting that
  selected screenshots/images are transmitted to Groq.
- File-content Q&A is disabled by default for the same privacy reason.
- Semantic embeddings still use local Ollama when enabled; this does not run
  the chat/router/expert language models.
- Context budgeting and long-session memory improvements remain a later stage.
  Groq's larger context window reduces the former 6,144-token local limit, but
  ELSA still needs bounded prompt construction and output-token budgets.
- Real API key, account quota, latency, and actual model quality must be tested
  on the user's Mac.

## Validation
- Python source syntax and launcher syntax are checked in the release build.
- Groq provider tests use mocked HTTP responses and cover authentication errors,
  rate limits, context errors, JSON mode, streaming, image conversion, and the
  default image-upload privacy block.
- All 12 offline regression scripts (the 11 existing scripts plus the new
  Groq provider suite) exited successfully when run individually in isolated
  processes. The Groq provider suite passed 9 focused checks.
- The full `python3 run_tests.py` command must still be run on the target Mac
  before accepting the release there.
- A real Groq smoke test cannot be claimed until the user configures a key and
  runs it on their own account.
