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
