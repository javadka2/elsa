import os
from pathlib import Path

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env", override=True)


def env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)).strip())
    except (TypeError, ValueError):
        return default


def env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)).strip())
    except ValueError:
        return default


def resolve_path(value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = BASE_DIR / path
    return path


# ---------------------------------------------------------------------------
# Optional app-scoped Xray transport for Groq. Disabled until the user imports
# V2Box nodes into macOS Keychain and completes the local route-isolation test.
# ---------------------------------------------------------------------------
ELSA_NETWORK_ENABLED = env_bool("ELSA_NETWORK_ENABLED", False)
ELSA_NETWORK_SOCKS_HOST = os.getenv("ELSA_NETWORK_SOCKS_HOST", "127.0.0.1").strip()
ELSA_NETWORK_SOCKS_PORT = max(1024, min(env_int("ELSA_NETWORK_SOCKS_PORT", 10980), 65535))
ELSA_NETWORK_INTERFACE = os.getenv("ELSA_NETWORK_INTERFACE", "auto").strip() or "auto"
ELSA_NETWORK_HEALTH_INTERVAL_SECONDS = max(
    10, min(env_int("ELSA_NETWORK_HEALTH_INTERVAL_SECONDS", 60), 300)
)
ELSA_NETWORK_FAILURE_THRESHOLD = max(
    2, min(env_int("ELSA_NETWORK_FAILURE_THRESHOLD", 3), 10)
)
ELSA_NETWORK_PROBE_TIMEOUT_SECONDS = max(
    2, min(env_int("ELSA_NETWORK_PROBE_TIMEOUT_SECONDS", 6), 20)
)
ELSA_NETWORK_XRAY_PATH = resolve_path(
    os.getenv("ELSA_NETWORK_XRAY_PATH", ".tools/xray/xray")
)
if os.getenv("ELSA_NETWORK_STATE_PATH", "").strip():
    ELSA_NETWORK_STATE_PATH = Path(os.environ["ELSA_NETWORK_STATE_PATH"]).expanduser()
elif os.name == "posix" and os.uname().sysname == "Darwin":
    ELSA_NETWORK_STATE_PATH = Path.home() / "Library" / "Application Support" / "ELSA" / "network" / "state.json"
else:
    ELSA_NETWORK_STATE_PATH = Path.home() / ".local" / "share" / "ELSA" / "network" / "state.json"


# ---------------------------------------------------------------------------
# Primary language model: Groq Cloud. No automatic Ollama fallback is allowed.
# Ollama remains an optional local embedding service for semantic file search.
# ---------------------------------------------------------------------------
# Shadow-only model routing: local classification/logging only; never changes the active provider.
MODEL_ROUTER_SHADOW_ENABLED = env_bool("MODEL_ROUTER_SHADOW_ENABLED", True)

LLM_PROVIDER = "groq"
GROQ_API_BASE_URL = os.getenv(
    "GROQ_API_BASE_URL", "https://api.groq.com/openai/v1"
).rstrip("/")
GROQ_TIMEOUT_SECONDS = max(10.0, min(env_float("GROQ_TIMEOUT_SECONDS", 90.0), 300.0))

GROQ_CHAT_MODEL = os.getenv("GROQ_CHAT_MODEL", "openai/gpt-oss-120b").strip()
GROQ_ROUTER_MODEL = os.getenv("GROQ_ROUTER_MODEL", "openai/gpt-oss-20b").strip()
GROQ_EXPERT_MODEL = os.getenv("GROQ_EXPERT_MODEL", "openai/gpt-oss-120b").strip()
GROQ_VISION_MODEL = os.getenv("GROQ_VISION_MODEL", "qwen/qwen3.8-27b").strip()

GROQ_CHAT_MAX_COMPLETION_TOKENS = max(
    256, min(env_int("GROQ_CHAT_MAX_COMPLETION_TOKENS", 2048), 32768)
)
GROQ_ROUTER_MAX_COMPLETION_TOKENS = max(
    256, min(env_int("GROQ_ROUTER_MAX_COMPLETION_TOKENS", 2048), 8192)
)
GROQ_EXPERT_MAX_COMPLETION_TOKENS = max(
    256, min(env_int("GROQ_EXPERT_MAX_COMPLETION_TOKENS", 3072), 32768)
)
GROQ_VISION_MAX_COMPLETION_TOKENS = max(
    256, min(env_int("GROQ_VISION_MAX_COMPLETION_TOKENS", 4096), 16384)
)

# Bounded admission/retry policy. No hardcoded account TPM/RPD.
GROQ_INITIAL_REQUEST_BUDGET = max(2048, min(env_int("GROQ_INITIAL_REQUEST_BUDGET", 8000), 131072))
GROQ_BACKGROUND_SUMMARY = env_bool("GROQ_BACKGROUND_SUMMARY", False)
GROQ_RATE_MAX_WAIT_SECONDS = max(0.0, min(env_float("GROQ_RATE_MAX_WAIT_SECONDS", 65.0), 120.0))
GROQ_APP_MAX_COMPLETION_TOKENS = max(512, min(env_int("GROQ_APP_MAX_COMPLETION_TOKENS", 2048), 8192))
GROQ_SUMMARY_MAX_COMPLETION_TOKENS = max(256, min(env_int("GROQ_SUMMARY_MAX_COMPLETION_TOKENS", 768), 2048))

# Private local content is not uploaded unless the user explicitly opts in.
GROQ_ALLOW_IMAGE_UPLOAD = env_bool("GROQ_ALLOW_IMAGE_UPLOAD", False)
GROQ_ALLOW_FILE_CONTENT_UPLOAD = env_bool("GROQ_ALLOW_FILE_CONTENT_UPLOAD", False)
GROQ_SEND_DEVICE_PROFILE = env_bool("GROQ_SEND_DEVICE_PROFILE", False)

# Existing call sites use these role names. They now resolve to Groq model IDs.
CHAT_MODEL = GROQ_CHAT_MODEL
ROUTER_MODEL = GROQ_ROUTER_MODEL
EXPERT_MODEL = GROQ_EXPERT_MODEL
VISION_MODEL = GROQ_VISION_MODEL

# Retained as compatibility parameters for the existing engine/provider interface.
# Groq manages context remotely and does not use Ollama keep-alive or num_ctx.
CHAT_KEEP_ALIVE = 0
ROUTER_KEEP_ALIVE = 0
EXPERT_KEEP_ALIVE = 0
CHAT_NUM_CTX = 131072
ROUTER_NUM_CTX = 131072
EXPERT_NUM_CTX = 131072
EXPERT_REWRITE_ENABLED = env_bool("EXPERT_REWRITE_ENABLED", True)

# ---------------------------------------------------------------------------
# Ollama is retained only for local semantic embeddings, not chat or routing.
# ---------------------------------------------------------------------------
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
SEARCH_SEMANTIC_REFRESH_HOURS = max(
    0.0, env_float("SEARCH_SEMANTIC_REFRESH_HOURS", 12.0)
)

HOME_CITY = os.getenv("HOME_CITY", "").strip()
MORNING_BRIEF_TIME = os.getenv("MORNING_BRIEF_TIME", "").strip()

SEARCH_DEFAULT_LIMIT = max(1, min(env_int("SEARCH_DEFAULT_LIMIT", 20), 50))
# bge-m3 is multilingual (Persian included). If it is not installed, search falls
# back to the best installed embedding model automatically (see search.semantic).
SEARCH_SEMANTIC_MODEL = os.getenv(
    "SEARCH_SEMANTIC_MODEL", "bge-m3"
).strip() or "bge-m3"
# Keep memory embeddings independent from file-search model upgrades.
# Default remains the historical model so existing memory vectors stay compatible.
MEMORY_EMBEDDING_MODEL = os.getenv("MEMORY_EMBEDDING_MODEL", "nomic-embed-text").strip() or "nomic-embed-text"
SEARCH_SEMANTIC_AUTO_INDEX = env_bool("SEARCH_SEMANTIC_AUTO_INDEX", True)
SEARCH_SEMANTIC_AUTO_INDEX_MAX_FILES = max(
    1, min(env_int("SEARCH_SEMANTIC_AUTO_INDEX_MAX_FILES", 350), 5000)
)
