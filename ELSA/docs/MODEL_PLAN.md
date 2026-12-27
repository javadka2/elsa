# Per-role model plan (free tiers, with failover)

Free tiers are small, and each pool is counted separately, so ELSA can give every
job its own model and fall back to a different pool when one runs dry.

**Off by default.** With no `ELSA_CHAIN_*` variable set, `build_llm()` returns the
plain `GroqProvider` and nothing changes. Nothing here has been run against the live
Cloudflare API; run `eval/run_cloudflare_benchmark.py` first (it has Persian cases).

## Roles and variables

| Role | Variable | What uses it |
|---|---|---|
| router | `ELSA_CHAIN_ROUTER` | tool routing, search planner |
| chat | `ELSA_CHAIN_CHAT` | normal answers, app agent, knowledge |
| expert | `ELSA_CHAIN_EXPERT` | explicit "think harder" rewrites |
| vision | `ELSA_CHAIN_VISION` | screenshots, images, OCR |
| summary | `ELSA_CHAIN_SUMMARY` | rolling conversation summary |
| web | `ELSA_CHAIN_WEB` | web-answer synthesis and verification |
| emotion | `ELSA_CHAIN_EMOTION` | background emotion appraisal. Unset = same model as chat, which shares its token-per-minute pool and made chat wait ~14 s in a real log. Recommended: `groq:openai/gpt-oss-20b,cloudflare:@cf/google/gemma-4-26b-a4b-it` |

Syntax: `provider:model,provider:model,…` (providers: `groq`, `cloudflare`; a bare
name means Groq). Copy the suggested lines from `.env.example`.

## Failover rules
- Rate limit, quota, auth, connection and 5xx errors move to the next entry; invalid
  JSON or empty replies do too. Image-upload privacy refusals and programming errors never do.
- A failing entry is skipped for a while (its `retry-after`, 30 s for outages, 1 h for
  auth/quota, until 00:00 UTC for Cloudflare's daily neuron limit). The last entry is always tried.
- Streaming fails over only before the first word reaches you; a half-sent answer is never spliced.
- Missing Cloudflare credentials simply fall through to the next entry.

## Budget sketch (estimates, not measurements)
Cloudflare free = 10,000 neurons/day shared by all models. A router call is ~3.5k input
tokens, i.e. ~36 neurons on Gemma 4 26B A4B (~7 on Granite 4.0 H Micro). Router + web +
summary + vision at ~100 messages/day is roughly 4–5k neurons. Groq free is per model:
8k tokens/min and 200k tokens/day each for gpt-oss-120b, gpt-oss-20b and qwen3.8-27b, so
spreading roles over them multiplies the allowance. Chat and expert share gpt-oss-120b's
bucket unless expert is moved (see the suggested line above).

## Persian caveat
Granite 4.0 H Micro does not list Persian among its supported languages. Use it for
chat/summary only if the `chat-fa-*` benchmark cases pass.
