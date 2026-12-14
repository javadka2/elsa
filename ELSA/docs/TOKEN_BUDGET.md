# Groq token and rate budget

The existing Groq provider now coordinates requests per model in the engine
process. It does not change model IDs, provider, API key, network or Ollama.
Other clients or projects can consume the same organization limits.

- Read actual TPM and RPD response headers (see https://console.groq.com/docs/rate-limits).
- Serialize calls to the same model, defer when a known remaining-token window
  is insufficient for a rough UTF-8 estimate, and honor Retry-After.
- Retry an eligible temporary 429 at most twice, within a cumulative admission
  wait budget (default 65 seconds). Unknown waits, daily limits, billing,
  authentication errors and partially delivered streams are not blindly retried.
  Network/queue/inference time is additional. No promise of zero latency or 429s.
- Background conversation summaries require observed surplus headroom; defer
  rather than queue or retry. This is best effort, not preemption of an
  already-running HTTP request. Recent conversation history remains available.
- App planner uses its existing model with a separate configurable completion
  cap (2048 default) and low reasoning effort for GPT-OSS. Keep original
  request and last two actions/observations; condense older records in prompts.
  The original local trace remains intact. Quality and latency need live evaluation.
- Summaries have a 768-token default cap. Router and general chat/expert limits
  are unchanged. No new local model.
- Provider usage_snapshot() and [groq-usage] log report API-measured input/output
  counts when available; missing usage is not invented. Router, expert, app
  agent and summary are explicitly tagged; other calls are inferred by model.
  Counters are process
  lifetime and cover HTTP responses (not all failed network attempts or costs).
  Do not log prompts, credentials, response text or images.

Settings (existing .env may override):
GROQ_RATE_MAX_WAIT_SECONDS=65
GROQ_APP_MAX_COMPLETION_TOKENS=2048
GROQ_SUMMARY_MAX_COMPLETION_TOKENS=768

Acceptance pending: offline test_rate_budget.py in run_tests.py; real sequential
chat and app tasks, actual measured usage, throttle/reset timing, background
summary behavior, and no repeated OS actions on provider failure.

## Live HUD follow-up
The reported 8856-token request exceeded the 8000 TPM allowance, not the conversation context window. Chat completion defaults to 2048, expert to 3072; role-specific sizing applies even if both use the same model. Fit estimated input plus reserved output to the learned limit, with a configurable initial request budget (GROQ_INITIAL_REQUEST_BUDGET=8000). On an explicit oversized TPM rejection, shrink once, preserving system rules and active task. Old chat turns may be omitted from the cloud payload; stored history is not deleted. Background Groq summaries are opt-in (GROQ_BACKGROUND_SUMMARY=true). Token estimates and latency improvements require real validation.

Live-regression follow-up: Router uses compact registry-derived schemas and domain rules, a 768-token output ceiling, and bounded previous user/tool context. The current task is unchanged. Before admission, compute the fitted request and its output reservation rather than counting untrimmed history. Local estimated-size refusal is distinct from a server rejection; do not lower the learned model limit on a local estimate. Actual model limits and measured usage remain provider-dependent. Compact-router regression cases include arbitrary app names and mocked HTTP routing; live cloud acceptance is still required.
