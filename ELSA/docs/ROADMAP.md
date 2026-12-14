# ELSA Roadmap

This is the agreed implementation order. Later phases must not be started early
just because an individual feature is convenient to add.

## 0. Reliability foundation — current prerequisite

- Keep existing file, system, VPN/Xray, Groq, and HUD behavior stable.
- Separate conversational intent from tool execution.
- Keep navigation, listing, counting, search, and app control as distinct semantic actions.
- Resolve paths from verified filesystem state; never use a fixed catalog of user folder names.
- Preserve session context without turning a folder mention into an implicit listing.
- Return natural model-generated acknowledgements for successful actions.
- Classify Groq throttling separately from account quota exhaustion.
- Do not silently switch chat to a local model or increase local RAM use.

## 1. Deep Search v4 — implemented, acceptance pending

The index, BGE-M3 configuration, hybrid retrieval and query planner already exist.
Do not rebuild them. Complete measured acceptance before expanding the app agent.
See DEEP_SEARCH.md for the local quality/resource benchmark.

- Finish and harden the index engine: incremental updates, safe rebuilds, correct root membership, and incomplete-scan handling.
- Add BGE-M3 as the selected local embedding model for Deep Search, while keeping search and memory embedding configuration independent.
- Build a hybrid retrieval pipeline combining lexical/exact search and semantic retrieval.
- Add ranking/reranking and query understanding where measurable evaluations show a benefit.
- Improve Persian/English natural-language search, typo tolerance, and follow-up questions.
- Preserve source paths, snippets, and evidence so answers can be traced to actual files.
- Keep indexing bounded and incremental; do not load a large local chat model for routine search.
- Measure RAM, CPU, latency, index size, and retrieval quality on the user's Apple M4 / 16 GB Mac before enabling heavier options by default.
- Maintain regression/evaluation sets for precision, recall, stale results, missing files, and ambiguous queries.

**Exit criteria:** the full offline suite passes, real-Mac tests pass, representative search evaluations meet agreed quality targets, and resource use is measured and acceptable.

## 2. Desktop & App Intelligence

Only after Deep Search v4 is complete. Its acceptance gate remains open while the final integrated tests and real-Mac measurements are deferred as requested.

Implementation progress:
- [x] Dynamic installed-app catalog (existing).
- [x] Live running / foreground / visible process-state detection, kept separate from installed state.
- [x] Dynamic media capability discovery and verified direct playback controls implemented; live acceptance pending.
- [x] Bundle-bound GUI inspection, unique controls, menu inspection, focus, bounded keyboard scrolling and post-action readback implemented; live acceptance pending.
- [x] Central per-model Groq admission, bounded temporary rate-limit retries, measured usage counters, low-priority summaries and compact app planning context implemented; live acceptance pending.
- [ ] Measure real router/chat/agent token usage and refine routing/context without reducing correctness.
- [x] Opt-in window-only visual observation and guarded coordinate click, wheel scroll and same-window drag implemented; live acceptance pending.
- [x] Multi-app workflow trace, exact target switching, approved document handoff and single-use expiring approvals implemented; live acceptance pending.
- [x] Approved Homebrew install plans, bounded terminal probes and App Store GUI installation path with installed-bundle readback implemented; live acceptance pending.
- [x] Evidence-reference validation, per-app post-action evidence, file-metadata checks and signed inspection-only recovery implemented; live acceptance pending.
- [ ] Verify UI-only media and browser playback via the universal agent; measure semantic task success.
- [ ] App-specific capabilities through documented, permission-aware interfaces.

- Reliably identify running apps and distinguish running, foreground, and installed apps.
- Read real per-app media state: playing/paused, current track/title, artist, and playback source when the app exposes it.
- Support app-specific actions through documented macOS interfaces and permission-aware automation.
- Use the actual installed-app inventory as acceptance coverage (including IINA, Spotify, Music, QuickTime, Podcasts, TV and Chrome), not an app whitelist. Extend the same agent to Finder, Notes, Pages, Terminal and App Store.
- Separate generic app discovery from app-specific capabilities; never claim an action succeeded without verifying the result.
- Use Accessibility, AppleScript, Shortcuts, or supported APIs only where appropriate and permissioned.

### Integrated acceptance — offline baseline passed, live regressions open

User-run offline baseline: 18/18 checks passed before the subsequent live-HUD corrections. The newer revision must be revalidated. Live testing found launch/foreground, app identity, media routing and request-size problems. Use `python run_app_acceptance.py --report app-acceptance.json` for the isolated app/provider suite. See APP_ACCEPTANCE.md for real Mac verification and stop conditions. Do not claim completion until actual results are recorded. The broader legacy suite and real Deep Search/OCR/Voice checks remain pending.

## 3. Web Search

Desktop/App live acceptance remains explicitly deferred by the user; the Web Search feature branch starts from the latest isolated-test revision and must not be merged as a completed release until both acceptance gates are run. See WEB_INTELLIGENCE.md.

Implementation progress (feature/web-search):
- [x] Independent on-demand public web worker, Brave/SearXNG adapters and direct HTML/text page retrieval.
- [x] Semantic web routing plus narrow explicit read-only dispatches, bounded shared Groq synthesis and programmatically attached source URLs.
- [x] Short-lived per-engine source context/cache and top-left HUD module, source opening and cancellation events.
- [x] Offline worker contracts; integrated router/adapter and HUD build/live acceptance pending.
- [ ] Dedicated verified browser automation for JavaScript-only pages and playback; existing named-browser App Agent remains available.
- [x] Bounded multi-query research planning, cross-query URL deduplication, relevance ranking and domain-diverse source selection.
- [x] Sentence-level lexical/numeric evidence checks, unsupported-sentence omission and possible cross-source release-year conflict flags.
- [x] Model-assisted sentence/claim verification with exact retrieved-excerpt quote validation and lexical/numeric fallback when the verifier is unavailable.
- [x] Cross-domain factual disagreement detection using paired verbatim excerpts, exact shared-proposition and competing-value validation, affected-answer-claim suppression and same-publisher filtering.
- [x] Transparent domain-based source authority profiles and a small institutional-domain relevance tie-breaker; no universal credibility score is inferred.
- [x] Cross-domain near-duplicate/syndication signals in retrieval and evidence auditing; avoid counting same-publisher or near-identical copies as independent corroboration.
- [x] Topic-aware source-role fit signals for health, law/policy, science, finance, technology, sports and entertainment; small relevance tie-breaker only, no source-quality verdict.
- [x] Broader semantic contradiction detection across differently worded source claims, with canonical relation/value matching, shared subject and comparable-scope checks, exact quote validation and affected-claim suppression.
- [x] Explicit dual-scope Hybrid Search orchestration: local Deep Search and public Web Search run as separate evidence lanes with provenance retained.
- [x] Privacy boundary: only the user-authored topic reaches Web Search; local file contents, paths, names and index records stay local.
- [x] Content-level comparison of selected local excerpts with remote evidence, behind a separate explicit consent step and the existing global file-upload opt-in.

- Add live web search and page retrieval.
- Cite sources and distinguish retrieved facts from inference.
- Support follow-up questions over retrieved pages.
- [x] Combine local Deep Search and Web Search only when the user explicitly requests both, while keeping local and remote sources distinguishable.
- [x] Respect privacy boundaries: no local file content is sent to remote services by Hybrid Search.

## 4. Voice

After Web Search is stable.

- Reintroduce and complete speech-to-text and text-to-speech.
- Restore the custom ELSA voice and natural Persian/English turn-taking.
- Add wake-word / hands-free behavior only after the core voice path is reliable.
- Add barge-in, interruption handling, and clear microphone/listening state.
- Measure latency and resource use on the target Mac.

## 5. Product identity — ALEXA

Rename ELSA to ALEXA consistently across HUD, launchers, prompts, documentation
and public interfaces. Preserve existing sessions, configuration, local data
and Keychain compatibility through explicit non-destructive migration.
No offline chat model is introduced.

## 6. Affective simulation & personality — final phase

Only after all preceding phases are stable and measured. Experimental,
optional, and transparently simulated: not evidence of consciousness or
subjective feelings. The goal is a consistent, expressive assistant rather
than a claim of real emotion.

- A small local, bounded affect state (e.g. calm, curiosity, enthusiasm,
  concern, confidence) that responds to conversational context and decays
  naturally toward a neutral baseline.
- Stable personality and expressive style across turns, with contextual
  variation rather than fixed responses or per-sentence emotion scripts.
- Optional emotional memory/continuity with user control, clear retention,
  reset and opt-out; do not infer sensitive traits or fabricate shared history.
- Adapt wording and permitted voice expressiveness; do not change the
  existing speaking rate or voice settings without user approval.
- Keep affect separate from factual reasoning, tool authority, safety,
  confirmation policy, and truthfulness. Never manufacture distress,
  dependency, jealousy, guilt, or a claim that the user owes the assistant.
- Prefer deterministic state updates and short model context rather than a
  separate LLM call every turn. Measure added tokens, latency, consistency,
  user comfort and ability to disable the feature.
- No claims of actual subjective experience or consciousness; explain the
  simulation honestly when asked.

## Global constraints

- Do not hardcode user-specific folder names, app names, or utterance-to-action mappings as the primary understanding mechanism.
- The semantic router decides intent; Python validates paths, permissions, arguments, and tool results.
- No destructive action without explicit confirmation.
- No silent Groq-to-local-chat fallback.
- Keep Ollama focused on selected local embedding tasks unless a later measured decision changes that.
- Do not modify the working VPN/Xray configuration during unrelated feature work.
- Every phase requires unit/regression tests, real-Mac acceptance tests, and a rollback package before moving forward.
