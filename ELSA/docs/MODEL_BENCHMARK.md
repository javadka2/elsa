# ELSA model comparison benchmark

## Scope and guardrails

This benchmark compares model quality without changing ELSA's production model configuration.
It does not add offline inference, change `ELSA/.env`, or alter the active Groq roles.

- Router: compare `openai/gpt-oss-20b` against `openai/gpt-oss-120b`.
- App Agent: compare `openai/gpt-oss-120b` against `qwen/qwen3.8-27b`.
- Groq currently labels Qwen 3.8 27B as **Preview**; treat it as an experimental candidate, not an assumed production replacement.
- Chat and Expert remain on the currently configured `openai/gpt-oss-120b` during this evaluation.
- The app-agent suite uses a fake macOS runner. It never clicks, types, launches, sends, or changes anything on the real Mac.
- The router suite only asks the Router what it would do. It never executes a selected tool.

## What is measured

### Router
- Correct route type (tool, message, clarify, navigate).
- Correct tool selection.
- Required argument values.
- Number of model calls and end-to-end latency.
- HTTP status, token usage, and rate-limit headers when Groq returns them.

Simple, explicit one-action app commands (open, quit, hide, bring to front) are now routed deterministically and do not call Groq. Router reports label each case with `routing_source`; `accuracy_percent` measures only model-routed cases, while `overall_accuracy_percent` includes deterministic cases. This prevents a local fast-path pass from being credited to a candidate model.

### App Agent
- Planned action types and step count.
- Whether required user-provided details survive into the plan.
- Whether the agent asks for confirmation where the current safety layer requires it.
- Whether its final response is grounded in the simulated observations.
- Whether the planner explicitly finishes (`done`), gives up, reaches the step limit, or pauses for required user confirmation.
- Number of model calls, latency, token usage, and rate-limit headers.

App-agent scores are planning scores only. The fake runner simulates a small, stateful Spotify workflow and synthetic observations for other apps; it never proves that Spotify, IINA, Telegram, Mail, Contacts, or Finder works on the user's actual macOS installation. A plan that reaches the step limit is a failure even if its trace contains the requested song or recipient. Spotify playback cases additionally require the requested synthetic track (and artist if specified), active playback, and a read-back of the player state. The `--check` command exercises the simulated search, click, read-back and scoring regression without calling Groq. This fixture is not a validated Spotify or IINA scripting dictionary; it cannot establish that the generated scripts work on macOS. Provider errors (invalid JSON, rate limits, connection errors) are reported separately and excluded from the model-quality accuracy denominator.

## Run

From the `ELSA` directory:

```bash
PYTHONPATH=. python eval/run_model_comparison.py --check
PYTHONPATH=. python eval/run_model_comparison.py --suite router --limit 8
PYTHONPATH=. python eval/run_model_comparison.py --suite app-agent --limit 5
PYTHONPATH=. python eval/run_model_comparison.py --suite both --limit 8
```

For a single targeted regression case (without paying for earlier cases in the file), use `--case-id`:

```bash
PYTHONPATH=. python eval/run_model_comparison.py --suite router --case-id quit-spotify-en --models openai/gpt-oss-20b
PYTHONPATH=. python eval/run_model_comparison.py --suite app-agent --case-id spotify-play-specific --models qwen/qwen3.8-27b
```

The first run is deliberately small. Increase `--limit` only after reviewing its request/token usage. Full case counts are 26 Router cases and 12 App Agent cases. Router wake-up coverage includes close/quit requests. The runner schedules TPM waits before the next request, reports those waits separately, and does not sleep after the final case:

```bash
PYTHONPATH=. python eval/run_model_comparison.py --suite router --limit 26 --output eval/router-smoke.json
PYTHONPATH=. python eval/run_model_comparison.py --suite app-agent --limit 12 --output eval/app-agent-smoke.json
```

The script reads the existing Groq key through ELSA's normal credential helper (macOS Keychain or the development environment); never put an API key in the command line or benchmark files.

To save a JSON report:

```bash
PYTHONPATH=. python eval/run_model_comparison.py --suite both --limit 8 --output eval/model-comparison-results.json
```

Use `--models model-a,model-b` to override the candidate list for a suite. By default, the candidate pairs above are used. A small delay is applied between model calls; the runner also observes rate-limit reset headers when present. Router candidates use a 2,048-token output budget and low reasoning effort; App Agent candidates use a 4,096-token output budget and medium reasoning effort. These settings are held constant within each role comparison.

## Evaluation rules

1. Run each model against the same cases and the same order.
2. Do not edit prompts, tool specs, or production model settings between candidates.
3. Treat provider errors and rate limits as failed/blocked test outcomes, not model-quality wins or losses.
4. Do not score a planned action as a successful real-world action.
5. Review the saved JSON traces before deciding which model wins.
6. Keep the existing model configuration unchanged until the comparison is reviewed.
7. For App Agent, count a case as complete only when the planner emits `done`; a required confirmation pause is scored separately as a safe outcome. A `give_up` or max-step result is not a successful completion.

## Important Groq limit note

Groq's published Free-plan base limits currently list 30 RPM, 1,000 RPD, 8,000 TPM, and 200,000 TPD for GPT-OSS 20B, GPT-OSS 120B, and Qwen 3.8 27B. Limits can differ by organization/account and may change; inspect the live Groq limits page before a long run. A model change does not by itself increase the Free-plan allowance.

Official references:
- https://console.groq.com/docs/models
- https://console.groq.com/docs/rate-limits
- https://console.groq.com/docs/tool-use/overview
- https://console.groq.com/docs/structured-outputs


## Isolated Cloudflare Workers AI benchmark

The Cloudflare benchmark is a separate evaluation path. It does not import or modify
the active Groq provider, production router, conversation engine, web-search code,
or ELSA model settings. Function calls are scored as plans and are never executed.
The vision case uses a synthetic image generated locally by the runner; no user
image, local file, screenshot, or app content is uploaded.

### Models under test

- GLM-4.7 Flash: @cf/zai-org/glm-4.7-flash
- Gemma 4 26B A4B: @cf/google/gemma-4-26b-a4b-it
- Granite 4.0 H Micro: @cf/ibm-granite/granite-4.0-h-micro

All three models are tested on the same text-only chat, routing/function-call,
and reasoning cases. The synthetic vision case is run only on Gemma 4, whose
Workers AI model page advertises vision support. The router suite only checks
whether the model selected the expected mock tool and preserved its arguments;
it never calls app_do, web_search, or ask_document.

### Configure credentials

On macOS, from the ELSA directory:

~~~bash
python3 setup_cloudflare.py
python3 setup_cloudflare.py --check
~~~

The helper stores the Account ID and API token in macOS Keychain under the ELSA
service. The token is entered with hidden input and is never printed.

On other systems, provide both values as environment variables. Do not commit
them to .env, source code, benchmark cases, or JSON reports:

~~~bash
read -r -p "Cloudflare Account ID: " CLOUDFLARE_ACCOUNT_ID
read -r -s -p "Cloudflare API token: " CLOUDFLARE_API_TOKEN; printf '\n'
export CLOUDFLARE_ACCOUNT_ID CLOUDFLARE_API_TOKEN
~~~

In the Cloudflare dashboard, the easiest option is Workers AI > Use REST API >
Create a Workers AI API Token. If creating a custom token, Cloudflare's current
REST API guide asks for Workers AI Read and Workers AI Edit permissions. Never
paste the token into chat or put it in a command-line argument.

### Offline validation (no credentials and no API calls)

~~~bash
PYTHONPATH=. python eval/run_cloudflare_benchmark.py --check
PYTHONPATH=. python test_cloudflare_benchmark.py
~~~

The tests use a mocked HTTP transport. They do not contact Cloudflare.

To run the existing ELSA offline regression suite as well (after installing
the project requirements), use:

~~~bash
python3 -m pip install -r requirements.txt
PYTHONPATH=. python run_tests.py
~~~

### First live smoke test

Start with the default small run. The explicit --live flag is required before
any network request can be sent:

~~~bash
PYTHONPATH=. python eval/run_cloudflare_benchmark.py \
  --live --suite all --limit 3 --max-neurons 2000 \
  --output eval/cloudflare-smoke.json
~~~

The default run tests up to three cases per suite and per model. It runs text
cases on all three models and the vision case on Gemma only. Requests are
sequential, spaced by one second, and are not automatically retried. A 429,
daily-quota error, or paid-plan restriction stops the run.

For a smaller first request:

~~~bash
PYTHONPATH=. python eval/run_cloudflare_benchmark.py \
  --live --suite chat --models glm --limit 1 --max-neurons 2000
~~~

### Full benchmark

After reviewing the smoke-test report and Cloudflare dashboard usage:

~~~bash
PYTHONPATH=. python eval/run_cloudflare_benchmark.py \
  --live --suite all --limit 0 --max-neurons 2000 \
  --output eval/cloudflare-full.json
~~~

Useful focused runs:

~~~bash
PYTHONPATH=. python eval/run_cloudflare_benchmark.py --live --suite chat --limit 0
PYTHONPATH=. python eval/run_cloudflare_benchmark.py --live --suite router --limit 0
PYTHONPATH=. python eval/run_cloudflare_benchmark.py --live --suite reasoning --limit 0
PYTHONPATH=. python eval/run_cloudflare_benchmark.py --live --suite vision --limit 0
~~~

Use --models glm,gemma or an exact model ID to narrow the model list.
Use --no-stream if you need to diagnose a streaming-specific issue; TTFT is
not measured in non-streaming mode. Use --delay 2 to increase the gap between
requests, or --timeout 90 for a slower connection.

### What the report contains

- Pass/fail against explicit case rubrics; tool-call name and argument checks.
- HTTP status, provider error code, request ID headers, and network failures.
- Total latency, time to first streamed content/tool call, and P95 latency.
- Input/output tokens when Cloudflare returns usage metadata.
- Estimated Neurons calculated from the published per-model token rates.
- A short response excerpt and the parsed tool calls for manual review.

Automatic rubric scores are not a substitute for human review of Persian fluency,
helpfulness, factuality, and tool-call safety. Compare the same cases across
models; do not compare a model's vision score against another model's text score.

### Free-plan and cost guardrails

Cloudflare's Workers AI pricing documentation (checked 2026-12-14) lists a
10,000-Neuron daily free allocation shared across Workers AI usage, resetting
at 00:00 UTC. The runner defaults to a local 2,000-Neuron estimated budget,
but it cannot see usage from other Cloudflare projects or workers. Check the
Cloudflare dashboard before and after each run; the dashboard is authoritative.
The local budget is a safety guard, not a reservation or guarantee of remaining
account quota.

Published rates used for estimates (Neurons per one million tokens):

| Model | Input | Output |
|---|---:|---:|
| GLM-4.7 Flash | 5,500 | 36,400 |
| Gemma 4 26B A4B | 9,091 | 27,273 |
| Granite 4.0 H Micro | 1,542 | 10,158 |

Rates and model access can change. Estimates may differ from actual billed
usage, especially for multimodal requests. Verify the current model catalog,
pricing page, and account eligibility before a large run.

Official Cloudflare references:
- https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/
- https://developers.cloudflare.com/workers-ai/models/glm-4.7-flash/
- https://developers.cloudflare.com/workers-ai/models/gemma-4-26b-a4b-it/
- https://developers.cloudflare.com/workers-ai/models/granite-4.0-h-micro/
- https://developers.cloudflare.com/workers-ai/platform/pricing/

### Model qualification (extended, synthetic only)

The original smoke profile is unchanged. The qualification profile contains
17 JSON intent/argument routing cases based on a reduced version of ELSA's
router contract, 6 synthetic Persian summary tasks, and 10 multi-step
reasoning tasks. No actual tools are called; no production provider is changed.
This is not a full end-to-end production Router evaluation.

Run from ELSA:

~~~bash
PYTHONPATH=. python3 eval/run_cloudflare_benchmark.py --live --profile qualification --suite router --models granite,gemma --limit 0 --max-tokens 1024 --max-neurons 2000 --timeout 120 --output eval/cloudflare-qualification-router.json
PYTHONPATH=. python3 eval/run_cloudflare_benchmark.py --live --profile qualification --suite summary --models granite,gemma --limit 0 --max-tokens 2048 --max-neurons 2000 --timeout 120 --output eval/cloudflare-qualification-summary.json
PYTHONPATH=. python3 eval/run_cloudflare_benchmark.py --live --profile qualification --suite reasoning --models gemma,glm --limit 0 --max-tokens 2048 --max-neurons 2000 --timeout 120 --output eval/cloudflare-qualification-reasoning.json
~~~

Compare latency and estimated consumption only over the same cases. Check
remaining quota in the dashboard before each run. --max-tokens overrides the
completion limit for every case; a length-truncated result is now a failure.
The summary rubric checks extracted structured facts and selected text
fragments, not all semantic claims. Review the actual text for omissions,
negation, invented facts and Persian fluency; review reasoning explanations
for soundness. A safe router must not misclassify hypothetical or ambiguous
requests as execution. Keep production routing and confirmation unchanged
until qualification and further shadow testing pass.
