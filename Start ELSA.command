#!/bin/bash
# Start ALEXA: double-click this file in Finder (or run:  ./"Start ELSA.command").
# It checks Groq credentials, optionally starts Ollama for local embeddings, then starts Alexa and the HUD:
# close the HUD window, press Ctrl+C here, or say «خاموش شو» / "shut down".

cd "$(dirname "$0")" || exit 1
ROOT="$(pwd)"
ENGINE_DIR="$ROOT/ELSA"
UI_DIR="$ROOT/ui"
PORT="${ELSA_BRIDGE_PORT:-${EDITH_BRIDGE_PORT:-8765}}"
OLLAMA_API="${OLLAMA_URL:-http://localhost:11434}"
LOG_DIR="$ROOT/logs"
mkdir -p "$LOG_DIR"

G=$'\033[32m'; Y=$'\033[33m'; R=$'\033[31m'; O=$'\033[0m'
say()  { printf '%s\n' "$*"; }
ok()   { say "${G}✓${O} $*"; }
warn() { say "${Y}!${O} $*"; }
die()  { say "${R}✗ $*${O}"; say; read -r -p "Press Enter to close..." _ </dev/tty 2>/dev/null; exit 1; }

# ---- tools -----------------------------------------------------------------
command -v node >/dev/null && command -v npm >/dev/null || die "Node.js is missing. Install it with:  brew install node"

# ---- Python ----------------------------------------------------------------
deps_ok() { "$1" -c "import aiohttp, httpx, socksio, sqlalchemy, aiosqlite, dotenv, psutil, numpy, pypdf, docx, openpyxl, pptx, keyring" >/dev/null 2>&1; }

PY=""
if [ -n "${ELSA_PYTHON:-${EDITH_PYTHON:-}}" ]; then PY="${ELSA_PYTHON:-$EDITH_PYTHON}"
elif [ -x "$ENGINE_DIR/.venv/bin/python" ]; then PY="$ENGINE_DIR/.venv/bin/python"
elif command -v python3 >/dev/null && deps_ok python3; then PY="$(command -v python3)"
fi

if [ -z "$PY" ]; then
  warn "First run: creating a Python environment (ELSA/.venv). This takes a minute."
  command -v python3 >/dev/null || die "python3 not found. Install it with:  brew install python"
  python3 -m venv "$ENGINE_DIR/.venv" || die "Could not create the Python environment."
  PY="$ENGINE_DIR/.venv/bin/python"
fi
if ! deps_ok "$PY"; then
  warn "Installing the Python packages ALEXA needs ..."
  "$PY" -m pip install --quiet -r "$ENGINE_DIR/requirements.txt" || die "pip install failed (are you online?)."
fi
ok "Python ready ($PY)"

# Read runtime endpoints from the same .env-backed config as the Python engine.
# Do not `source` .env in the shell: it is data, not a shell script.
CONFIG_VALUES="$(PYTHONPATH="$ENGINE_DIR" "$PY" -c '
from config import OLLAMA_URL, SEARCH_SEMANTIC_MODEL, env_int
port = env_int("ELSA_BRIDGE_PORT", env_int("EDITH_BRIDGE_PORT", 8765))
if not 1 <= port <= 65535:
    port = 8765
print(OLLAMA_URL)
print(port)
print(SEARCH_SEMANTIC_MODEL)
' 2>/dev/null)"
if [ -n "$CONFIG_VALUES" ]; then
  OLLAMA_API="$(printf '%s\n' "$CONFIG_VALUES" | sed -n '1p')"
  PORT="$(printf '%s\n' "$CONFIG_VALUES" | sed -n '2p')"
  SEMANTIC_MODEL="$(printf '%s\n' "$CONFIG_VALUES" | sed -n '3p')"
fi

# ---- HUD dependencies ------------------------------------------------------
if [ ! -d "$UI_DIR/node_modules" ] || [ ! -d "$UI_DIR/node_modules/@fontsource/vazirmatn" ]; then
  warn "Installing or updating the HUD packages (npm install) ..."
  (cd "$UI_DIR" && npm install --no-audit --no-fund) || die "npm install failed (are you online?)."
fi
ok "HUD ready"

# ---- Groq credentials -------------------------------------------------------
if ! "$PY" "$ENGINE_DIR/setup_groq.py" --check >/dev/null 2>&1; then
  warn "Groq API key is not configured in macOS Keychain."
  read -r -p "Configure the Groq API key now? [Y/n] " ANSWER </dev/tty 2>/dev/null || ANSWER="y"
  case "$ANSWER" in
    [nN]*) die "Groq API key is required. Run: python3 setup_groq.py" ;;
    *) "$PY" "$ENGINE_DIR/setup_groq.py" || die "Could not configure the Groq API key." ;;
  esac
fi
ok "Groq API key ready (macOS Keychain)"

# ---- Optional local embeddings (Ollama; not used for chat or routing) -------
ollama_up() { curl -fsS --max-time 2 "$OLLAMA_API/api/tags" >/dev/null 2>&1; }
OLLAMA_AVAILABLE=0
if [ -d "/Applications/Ollama.app" ] || command -v ollama >/dev/null 2>&1; then
  if ! ollama_up; then
    warn "Starting Ollama for local semantic embeddings only ..."
    if [ -d "/Applications/Ollama.app" ]; then open -a Ollama
    else (ollama serve >"$LOG_DIR/ollama.log" 2>&1 &)
    fi
    for _ in $(seq 1 25); do ollama_up && break; sleep 1; done
  fi
  if ollama_up; then
    OLLAMA_AVAILABLE=1
    MISSING="$(curl -fsS "$OLLAMA_API/api/tags" | ELSA_SEMANTIC_MODEL="$SEMANTIC_MODEL" "$PY" -c '
import json, sys, os
model = os.environ.get("ELSA_SEMANTIC_MODEL", "nomic-embed-text")
norm = lambda name: name if ":" in name else name + ":latest"
have = {norm(m["name"]) for m in json.load(sys.stdin).get("models", [])}
print("" if norm(model) in have else model)
' 2>/dev/null)" 
    if [ -n "$MISSING" ]; then
      warn "Local semantic embedding model is missing: $MISSING"
      read -r -p "Download it now? [Y/n] " ANSWER </dev/tty 2>/dev/null || ANSWER="y"
      case "$ANSWER" in
        [nN]*) warn "Semantic file Q&A may be unavailable until the embedding model is installed." ;;
        *) command -v ollama >/dev/null && ollama pull "$MISSING" || warn "Could not download $MISSING; Groq chat will still work." ;;
      esac
    fi
    ok "Ollama available for local semantic embeddings only"
  else
    warn "Ollama did not start. Groq chat and macOS tools remain available; semantic embeddings may be unavailable."
  fi
else
  warn "Ollama is not installed. Groq chat and macOS tools remain available; semantic embeddings are unavailable."
fi

# ---- Optional voice: wake word + speech (separate service in ./voice) ----------
# It must run inside a live Terminal window: macOS gives the microphone to Terminal and to
# programs running in it, but only silence to a background Python process. So it gets its
# own (self-minimizing) window. Skipped when voice/ is not set up. Disable: ELSA_VOICE=0
VOICE_PY="$ROOT/voice/venv/bin/python3"
VOICE_PORT="${ELSA_VOICE_PORT:-8766}"
voice_status() { curl -fsS --max-time 1 "http://127.0.0.1:$VOICE_PORT/status" 2>/dev/null || true; }
voice_up() { [ -n "$(voice_status)" ]; }
voice_version() {
  voice_status | "$PY" -c 'import json,sys; print(json.load(sys.stdin).get("voice_api_version", 0))' 2>/dev/null
}
if [ "${ELSA_VOICE:-auto}" != "0" ] && [ -x "$VOICE_PY" ]; then
  if voice_up && [ "$(voice_version)" != "2" ]; then
    warn "Restarting the older voice service to load the latest speech cleanup ..."
    VOICE_PIDS="$(lsof -tiTCP:"$VOICE_PORT" -sTCP:LISTEN 2>/dev/null || true)"
    if [ -n "$VOICE_PIDS" ]; then
      # The dedicated voice API port belongs to this project.
      # shellcheck disable=SC2086
      kill $VOICE_PIDS 2>/dev/null || true
      for _ in $(seq 1 10); do voice_up || break; sleep 1; done
    fi
  fi
  if voice_up && [ "$(voice_version)" = "2" ]; then
    ok "Voice service already running (current speech cleanup loaded)"
  else
    warn "Starting the voice service in its own Terminal window (keep it open; it minimizes itself) ..."
    open -a Terminal "$ROOT/Start ELSA Voice.command"
    for _ in $(seq 1 15); do
      voice_up && [ "$(voice_version)" = "2" ] && break
      sleep 1
    done
    if voice_up && [ "$(voice_version)" = "2" ]; then
      ok "Voice service started"
    else
      warn "The voice service did not start with the expected version. Check its Terminal window, or $ROOT/voice/logs/voice.log"
    fi
  fi
fi

# ---- engine + HUD ----------------------------------------------------------
set -m   # every background job gets its own process group, so it can be stopped as a unit
ENGINE_PID=""
HUD_PID=""

bridge_up() { curl -fsS --max-time 1 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; }

cleanup() {
  trap - EXIT INT TERM HUP
  [ -n "$HUD_PID" ] && kill -TERM -- "-$HUD_PID" 2>/dev/null
  if [ -n "$ENGINE_PID" ] && kill -0 "$ENGINE_PID" 2>/dev/null; then
    kill -INT "$ENGINE_PID" 2>/dev/null          # graceful stop; models stay warm for a quick relaunch
    for _ in $(seq 1 10); do kill -0 "$ENGINE_PID" 2>/dev/null || break; sleep 1; done
    kill -TERM "$ENGINE_PID" 2>/dev/null
  fi
  say "ALEXA stopped. Bye."
}
trap cleanup EXIT
trap 'exit 0' INT TERM HUP

if bridge_up; then
  ok "The ALEXA engine is already running; attaching the HUD to it"
else
  say "Starting the ALEXA engine ..."
  (cd "$ENGINE_DIR" && exec "$PY" main.py --ui) &
  ENGINE_PID=$!
  for _ in $(seq 1 120); do
    bridge_up && break
    kill -0 "$ENGINE_PID" 2>/dev/null || die "The engine stopped while starting. The error is printed above."
    sleep 1
  done
  bridge_up || die "The engine was not ready after 2 minutes."
fi
ok "Engine ready"

(cd "$UI_DIR" && exec npm run electron:dev >"$LOG_DIR/hud.log" 2>&1) &
HUD_PID=$!
ok "HUD started (log: logs/hud.log). Close its window, press Ctrl+C or say «خاموش شو» to quit."

while true; do
  if ! kill -0 "$HUD_PID" 2>/dev/null; then say "HUD closed."; break; fi
  if [ -n "$ENGINE_PID" ] && ! kill -0 "$ENGINE_PID" 2>/dev/null; then
    say "Engine stopped."
    for _ in $(seq 1 8); do kill -0 "$HUD_PID" 2>/dev/null || break; sleep 1; done   # let the HUD close itself first
    break
  fi
  sleep 1
done
