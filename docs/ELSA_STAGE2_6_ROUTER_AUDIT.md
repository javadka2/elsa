# ELSA Stage 2.6 — Intent Understanding & Router Audit

## Goal
Improve the distinction between talking about a computer/file capability and
asking ELSA to perform an operation. This is not a phrase-to-answer lookup table.
The router makes an intent decision from the full request and recent user-turn
context; tool execution remains behind deterministic validation.

## Changes made

1. **Speech-act decision contract**
   - Router prompt now distinguishes conversation, explanation, capability,
     status, clarification, and an explicit current execution request.
   - Mentioning words such as file, search, folder, or Mac is not by itself
     permission to execute a tool.
   - A tool action requires `intent=execute` and model confidence >= 0.80.
   - Missing, invalid, boolean, low, or out-of-range confidence fails closed
     to a normal assistant response.

2. **Registered-tool and argument validation**
   - Only tool names present in the actual registry can pass.
   - Required and accepted argument names are checked against the registered
     callable signature before execution.
   - Unknown tool names, missing required arguments, and invented arguments
     fail closed.

3. **Correct separation of file operations**
   - Directory enumeration is explicitly distinguished from semantic search,
     exact filename search, content search, and document Q&A.
   - Generic Persian/English folder and file enumeration forms are routing
     candidates; the folder name itself is not hardcoded.
   - Semantic search is not described as a complete folder scan.

4. **Router context hygiene**
   - Router receives recent user turns, not previous assistant tool output.
     This prevents CSV rows, document snippets, or unrelated result lists from
     biasing the next tool decision.
   - Current user request is kept as the final user message.
   - Private filesystem context and verified tool activity are provided
     separately as internal metadata.

5. **Verified operation history**
   - ELSA records recent tool name, status, and a small allowlist of non-content
     arguments in memory.
   - File contents, document snippets, clipboard text, and search query text
     are not stored in this activity record.
   - The main response model is told not to claim an operation unless it
     appears in this verified activity history.
   - This history is session-local; it is not a persistent audit database.

6. **Read-only live evaluation**
   - Added `ELSA/evaluate_router.py`.
   - It accepts arbitrary Persian or English sentences and prints the route
     ELSA would choose.
   - It never executes tools or modifies files, so new/unseen paraphrases can
     be tested safely without embedding a fixed list of answers in runtime code.

## Performance and resource impact
- No additional LLM call was added for ordinary conversation.
- The existing fast candidate gate remains; only candidate messages invoke
  the router model.
- Router model keep-alive and chat model settings were not changed.
- The prompt has additional instructions and compact operation metadata, so
  router-candidate turns have a small prompt-token increase.
- No new model or embedding model was added.

## Tests
- All 9 scripts in `python3 run_tests.py` pass in the build environment.
- Added 5 router contract tests covering conceptual-vs-action classification
  flow, directory-listing tool selection, confidence fail-closed behavior,
  registered-tool allowlisting, and isolation from previous tool output.
- Python AST parsing passes for all engine Python files.
- Launcher shell syntax passes.

## Important validation boundary
The build environment does not have Ollama or the configured Qwen router model
installed. Therefore offline tests verify the decision contract, safety gates,
context boundaries, and test harness, but they cannot prove how the actual
model will classify every unseen natural-language sentence.

Before calling Stage 2.6 complete, run `python3 evaluate_router.py` on the
target Mac with the real configured router model. Enter your own new phrases;
confirm that conceptual/capability/status questions return `message`, while
clear file actions return the correct registered tool. The dry-run evaluator
never executes those tools.


## Stage 2.6.1 — corrections from the first real-Mac dry run

The first live evaluation on the target Mac showed:
- Conceptual question: stayed on normal chat (correct).
- Telegram folder listing: selected `list_directory` (correct), but the model
  returned the entire pipe-separated root enum as one value (malformed).
- "Did you actually search Downloads?": did not pass the fast candidate gate
  (status question missed).
- General file-opening capability question: stayed on normal chat (correct).

Corrections:
1. Added Persian and English status-question candidate patterns. These route
   operation-status questions to the semantic router, where they are explicitly
   prohibited from triggering a repeat operation.
2. Always supply an explicit verified-activity state to the router, including
   when no tool has run in the current session.
3. For `list_directory`, a malformed optional `root` is dropped only when a
   concrete `path` is present (the path takes precedence in the implementation).
   Without a concrete path, the malformed root fails closed.
4. Clarified the prompt: pipe-separated values are alternatives; select one,
   never pass the whole enum string.
5. Added regression tests for the observed malformed root and missed status
   question, plus the no-activity and fail-closed cases.

The new offline router contract suite has 8 tests. The live Ollama model must
still be re-run through `evaluate_router.py` on the Mac to verify its revised
natural-language classification.


## Stage 2.6.2 — present-progressive status questions

The second real-Mac dry run showed that the past-tense Persian status form
("جستجو کردی؟") reached the semantic router, while the present-progressive
form ("داری جستجو می‌کنی؟") did not pass the fast candidate gate.

Correction:
- Added Persian patterns for "داری/دارید ... جستجو/سرچ/فهرست ... می‌کنی/می‌کنید".
- Added English "Are you ... searching/scanning/listing/opening..." coverage.
- These patterns only make the request eligible for semantic classification.
  They do not execute a tool. The model receives the verified activity state
  and must answer status without initiating or repeating the operation.
- Added a regression test with three unseen-style examples. The router contract
  suite now has 9 tests.

Run the live dry-run again on the target Mac; confirm both past and progressive
status questions stay as `message`, while a direct folder-list request remains
`list_directory`.


## Stage 2.6.3 — Persian auxiliary-before-object word order

The third real-Mac dry run isolated a word-order gap in the progressive
Persian status pattern. The user's natural sentence begins with "الان داری
فایل‌های Downloads..." but the previous regex expected the file/object before
"داری". The English equivalent already passed.

Correction:
- Added a Persian pattern that accepts the natural order:
  time marker -> داری/دارید -> file/folder target -> action -> می‌کنی/می‌کنید.
- Retained the alternate object-before-auxiliary patterns.
- Expanded regression coverage to include both Persian spellings
  "جستجو می‌کنی" and "جست‌وجو می‌کنی".
- These are candidate-gate patterns only. The semantic router must still
  classify the utterance as status; no tool is executed by the evaluator.
