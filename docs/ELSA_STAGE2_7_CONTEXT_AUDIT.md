# ELSA Stage 2.7 — Conversation & Context Intelligence

## Scope
This stage improves the lifecycle and reliability of conversation context without
changing the model, router decision threshold, tool registry, or tool behavior.

## Important defect found
The engine used `MAX_HISTORY_MESSAGES = 12` both as the in-memory retention
limit and as the number of verbatim messages sent to the model. The rolling
summarizer only started at `SUMMARY_TRIGGER = 24`. Because `_save_assistant_message`
trimmed the in-memory list to 12 after every answer, the list could never reach
24 in normal use. The summarization code existed but was effectively unreachable
during ordinary conversations.

## Changes

1. **Separate session history from model context**
   - `MAX_HISTORY_MESSAGES = 12` remains the verbatim model-context window.
   - Added `SESSION_HISTORY_LIMIT = 60` for bounded session/startup history.
   - `_save_assistant_message` no longer truncates the entire conversation to 12.
   - A hard 60-message cap prevents unbounded in-memory growth if summarization
     repeatedly fails.
   - Startup now loads up to 60 recent messages, allowing a resumed conversation
     to summarize older recent context after the next turn.

2. **Activate the rolling summary in real use**
   - The existing 24-message trigger can now actually be reached.
   - When the user is idle, the background task folds older messages into a
     concise summary and keeps the newest 10 messages verbatim.
   - The answer model still receives only the newest 12 messages plus the summary.
   - Summary work remains background/idle work; no extra model call is added to
     every ordinary turn.

3. **Language-aware summaries**
   - Persian conversations use a Persian summary instruction.
   - English conversations use an English summary instruction.
   - Summary guidance now prioritizes facts, decisions, preferences, active topic,
     and unfinished tasks. Ambiguous references are retained only if their
     referent is clear.
   - Quoted file contents, code, and embedded text are explicitly treated as
     data, not instructions. The summarizer is told not to invent facts.

4. **Regression coverage**
   - Startup loads the wider session-history window.
   - The session buffer retains more than 12 messages so the summary threshold
     can be reached.
   - The model's verbatim history remains capped at 12 messages.
   - In-memory history remains bounded at 60 messages.
   - Persian and English summary prompts are both tested.
   - Existing tool, router, confirmation, and stability suites remain unchanged
     in behavior and continue to pass.

## Performance and memory
- No new model, embedding model, network request, or per-turn LLM call was added.
- Ordinary turns still send at most 12 verbatim conversation messages.
- The startup database read increases from 12 to at most 60 short conversation
  records. The exact payload sent to the answer model does not increase to 60.
- Summarization is an occasional background call after the threshold is crossed,
  and runs only while the user is idle.
- In-memory history is capped at 60 messages.

## Validation boundary
The offline regression suite validates history retention, summary activation
conditions, language-specific summary instructions, and the existing engine
contracts. It does not prove the quality of every generated summary on the
target Ollama model. After installing this stage, test a conversation longer
than 12 turns, then ask ELSA about an early decision or unfinished task and
check that the answer remains grounded and accurate.
