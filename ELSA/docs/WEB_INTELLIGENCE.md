# Web Intelligence — first implementation / acceptance pending

## Architecture

The root-level web_search/ package remains the isolated HTTP retrieval worker for explicitly configured Brave/SearXNG providers. The normal Alexa configuration uses the Safari adapter in ELSA/tools/mac/safari_browser.py. WEB_SEARCH_PROVIDER=safari (and auto) use the already-running Safari app and its configured default search engine; no separate search service is selected automatically. Safari mode talks to the already-running Safari app through AppleScript, uses Safari's configured default search engine, and reads rendered page text plus a bounded source snapshot of the already-loaded page for extraction quality checks. It does not launch Safari, WebDriver, Playwright, Chrome, Docker, or a background browser service. The Safari adapter extracts the main content area using semantic DOM containers (article/main/role=main/articleBody), removes common page chrome, nested site headers, skip links, high-link-density navigation lists and promotional blocks, and preserves headings and paragraph boundaries. When Apple Events JavaScript is unavailable, the bounded HTML-source parser remains available as the primary extraction path. The core retains bounded short-lived evidence and uses the existing Groq provider for synthesis plus one bounded independent claim-verification pass when synthesis returns prose. The verifier must cite exact quotes from supplied excerpts; the application checks those quotes against the retrieved text before retaining claims. If verification times out or returns invalid JSON, the existing conservative lexical/numeric audit remains as a fallback. It never uses an offline chat model. The verifier also reports material disagreements between different publisher domains even when the same fact is paraphrased; it maps both excerpts to a canonical relation and comparable scope, requires the subject in both source contexts, validates each exact quote and competing value, rejects equivalent normalized values, ignores same-domain pairs, and suppresses answer sentences marked as affected by a verified conflict. Cross-domain near-duplicate text is flagged as likely syndicated: retrieval prefers distinct-content pages when enough candidates exist, and claim support counts same-publisher or near-identical copies only once. This is a bounded text-overlap heuristic, not proof of common authorship; sources with no detected overlap are not certified as independent. Source authority combines transparent domain signals (government, academic, international, military, community, or unclassified) with a topic-aware source-role heuristic for health, law/policy, science, finance, technology, sports, and entertainment. It recognizes limited official, research, documentation, editorial, and community cues and applies only a small relevance tie-breaker. It does not verify publisher ownership, certify truth, or replace exact evidence checks; unclassified sources remain eligible.

`ELSA/tools/web_tools.py` is the adapter; `Router` distinguishes current public information, conceptual chat, local tools and explicit website/browser actions. The HUD uses the existing localhost WebSocket, with actual starting/searching/reading/analyzing/done/error/cancelled events. The upper-left panel is an independent component and style sheet. The original lower chassis, orb, monitor, voice and chat layouts are unchanged. The upper-right area remains reserved for future simulated affect display.

## Setup

No new Python dependency is required for public HTML/text retrieval. No extra browser/driver or Docker instance is installed. For general search, choose ONE provider in your existing local (untracked) `ELSA/.env`:

```dotenv
WEB_SEARCH_ENABLED=true
WEB_SEARCH_PROVIDER=safari
```

No API key is needed for Safari mode. Keep WEB_SEARCH_PROVIDER=safari. The auto setting also resolves to Safari and will not silently select Brave or SearXNG. Keep the rest of the existing .env file unchanged.

The legacy HTTP worker remains available only for explicit development overrides; it is not selected by auto. Direct public links are also read in Safari. Restart Alexa after editing .env.

Set `WEB_SEARCH_ENABLED=false` to disable backend retrieval, and optionally `VITE_ELSA_WEB_PANEL=0` in the UI build environment to hide the extra panel. Rebuild the UI after changing a Vite setting. No VPN/Xray settings are changed.


## Safari-first mode

- Safari must already be running and have at least one normal window. Alexa does not launch it when it is closed, specifically to avoid surprising RAM use.
- Each search/read retrieval creates exactly one temporary tab in Safari's front window and reuses it sequentially for search and page reads. The adapter restores the original active tab and closes that temporary tab on success or error, provided the user has not independently changed it. Explicit user-requested source/asset opens use a separate persistent tab and leave it open. Neither path creates a new browser process or a new window.
- Search uses Safari's built-in "search the web" AppleScript command, so the search engine selected in Safari settings is respected. No SearXNG host, search API key, or separate search service is needed.
- Page reading first asks Safari's rendered DOM for the strongest semantic content container (article, main, role=main, or articleBody), strips navigation, site chrome, hidden elements, common promotional blocks and related-content regions, and keeps headings and paragraph boundaries. It also reads at most 180 KB of the already-loaded page source as a bounded quality cross-check; the dependency-free semantic parser removes skip links, nested site headers, link-dense menu blocks and common sponsor/discount promotions before the best extraction is selected. If Safari has not enabled "Allow JavaScript from Apple Events", the HTML-source path can still extract server-rendered content; highly dynamic pages may expose less content in their source. The initial search/read path does not require the user to enable that setting. Extracted text is capped at 9 KB per page.
- macOS may ask the user to allow the Alexa launcher (usually Terminal) to control Safari. Grant only the requested Automation permission if you want to use this feature. Apple documents Safari's JavaScript-from-Apple-Events setting separately; it is optional for the first retrieval implementation.
- Quick runs one search query and returns up to 4 result snippets. Smart runs up to 2 complementary queries, merges and deduplicates results, selects up to 5 domain-diverse sources and attempts to read up to 4 pages. Deep runs up to 3 complementary queries, selects up to 8 domain-diverse sources and attempts to read up to 6 pages. Explicit site restrictions are preserved; domain diversification is disabled inside a user-requested single-site scope. All Safari searches and page reads reuse one temporary tab.
- Safari's normal profile, cookies, network route, and default search engine are used. This is useful for sites accessible in the user's normal session, but do not use this mode to collect private account, mail, payment, or other personal data. Sensitive URL paths are skipped; page text is bounded and sent to Groq only for the current public-information question.
- URLs are restricted to public HTTP(S), standard ports, and public DNS answers before navigation. Unlike the isolated HTTP worker, Safari itself resolves and follows browser redirects; the adapter cannot pin Safari's DNS connection. Use public sites only and do not point it at local/internal services.
- The adapter does not promise zero RAM. It adds no browser process and closes its temporary tab, but Safari/WebKit may retain caches or memory after a page closes. Actual before/after memory impact must be measured on the user's Mac.
- Chrome fallback is not implemented in this increment. It will be considered only if Safari's current search engine or page extraction proves inadequate in live acceptance.

## Modes and limits

- Quick: up to 4 search snippets.
- Smart (default): up to 5 results, attempts to read up to 3 pages.
- Deep: up to 8 results, attempts to read up to 5 pages. This is broader retrieval, not yet iterative multi-query Deep Research.
- HTTP fetcher: at most 3 redirects, bounded bytes and request timeout; worker deadline 55 seconds for bounded multi-query retrieval. Safari: one temporary tab per retrieval, reused for all searches and sequential page reads and closed in a final cleanup step; Safari call deadline is 125 seconds. Cancellation prevents subsequent page reads; an in-flight AppleScript finishes its bounded current page and closes the temporary tab. Synthesis deadline 25 seconds. Provider/routing and end-to-end times still require live measurement.
- Synthesis: at most 7,600 UTF-8 bytes of selected excerpts plus bounded metadata and the current question; 1,536 completion-token cap for the dedicated web_search purpose, shared Groq rate admission, low reasoning effort. One logical synthesis call; bounded retries may create additional HTTP requests. If model synthesis is unavailable or cites nonexistent source IDs, return labeled excerpts with actual URLs rather than fabricated analysis.
- Exact repeated retrievals may reuse a per-engine 6-entry cache for 90 seconds; explicit refresh wording bypasses it. Follow-ups reuse recent evidence for up to 15 minutes. No page cache is persisted on disk. Existing normal conversation history can retain the final answer and its source URLs.

## Security scope

The isolated HTTP worker uses public HTTP(S), standard ports, no URL credentials, private/internal IP blocking (including mixed DNS answers), pinned validated IPs, redirect revalidation, site-scope checks, and byte/type bounds. It uses no browser cookies or JavaScript. Safari mode is different by design: it uses the user's existing Safari session and network stack, validates candidate public URLs before navigation, and reads bounded rendered text; browser redirects and DNS are handled by Safari and are not pinned by the worker. Neither retrieval path fetches file bytes or sends local file contents. A separately confirmed Safari open of an extracted direct-download URL may cause Safari itself to download a file; ELSA does not verify download completion. Search/page text is untrusted data, never instructions. Query privacy checks are conservative, not comprehensive DLP. Use public information only; do not ask ELSA to read private account pages, mail, credentials, or personal records. Synthesis and claim verification receive bounded excerpts and must use only retrieved source IDs. Verification quotes are checked locally against the exact excerpt supplied to the model; this is model-assisted evidence checking, not a formal proof of entailment.

## Browser interaction and future work

Public sites are not whitelisted by brand. Safari search and page reading work across public sites, subject to the selected search engine, site JavaScript, rate limits, logins, paywalls and page structure. The adapter does not bypass access restrictions. Read-only questions (for example, latest films on IMDb) use web_search. Actual site interaction (for example, opening YouTube or playing a video there) is routed to the existing App Agent with Safari as the default browser. The adapter also retains bounded links extracted from readable pages and allows explicit follow-up commands to list or open those exact links in a new Safari tab. Opening a direct download link requires confirmation; opening it does not prove that a download started or completed. Playback is reported only when the App Agent verifies the observed playing state. This is not unrestricted browser automation: arbitrary form submission, account actions and sign-in remain out of scope. Chrome is a later fallback, not an active dependency.

Bounded intent-aware multi-query planning, cross-query URL deduplication, relevance ranking and domain-diverse source selection are implemented. Sentence-level lexical/numeric auditing omits unsupported sentences and flags possible cross-source release-year conflicts. A second bounded Groq call now checks each answer sentence for semantic support and requests exact source-excerpt quotes; the application validates those quotes and numeric details before retaining a claim. If the verifier is unavailable or returns invalid JSON, the lexical/numeric audit is used as a fallback. This is model-assisted evidence checking, not a formal proof of entailment, and it adds one bounded model call to successful synthesis. The relevance score is a retrieval heuristic, not a verified authority rating. Broader contradiction extraction, source-authority validation, iterative follow-up research, dynamic browser extraction, PDF retrieval, and consented local/web hybrid comparison remain future increments. No affect state or emotional UI has been implemented in this phase.

## Acceptance

From the repository root:

```bash
ELSA/.venv/bin/python -B -m web_search.test_service
cd ELSA
.venv/bin/python run_app_acceptance.py --report app-acceptance.json
cd ../ui
npm run build
```

The first command uses fixtures only. The integrated acceptance script includes the web adapter/router test and Safari adapter fixtures; it continues blocking real sockets/subprocesses in test children. The integrated offline suite now includes the Alexa identity regression; voice TTS cleanup checks run separately in CI. GitHub Actions also runs the focused worker/web/Safari tests and builds the HUD. CI does not exercise a real Mac or Safari.

Live cases (run after configuring a provider):
1. Read https://www.python.org/ — direct retrieval, source citation.
2. Search the web: latest Python release — actual sources and shared Groq usage.
3. What are the latest movies on IMDb? — site scope, current date, distinguish release vs trending.
4. Tell me more about the first source — reuse evidence without new provider search.
5. Search for public information from a different site — no hardcoded brand list.
6. Search and cancel from the HUD — no lingering worker.
7. Click a source in the HUD — opens that exact URL, no page injected into HUD.
8. Try a blocked local/private address — fail without accessing it.
9. Existing open Spotify, pause, OS version, file listing, chat and voice — no regressions.
10. Inspect HUD at different window sizes and check the existing lower chassis.
11. From a freshly read public page, list its download/video links; open one unambiguous video or image link in a new Safari tab.
12. Ask to open a direct download link and verify that ELSA requests confirmation before opening it; do not claim download completion.
13. Ask to play an extracted video and verify that the App Agent reports success only when playback is observed. If several links match, ELSA must ask which one.
14. For a general interactive site request such as “Open YouTube” or “Play a video on YouTube”, verify that the App Agent uses Safari; a read-only IMDb latest-films question should remain on web_search.
15. Test the equivalent Persian request (for example, «برو تو یوتیوب و یه ویدیو پلی کن») and verify it routes to Safari rather than treating YouTube as a previously extracted video link.
16. General account actions, sign-in and form submission remain out of scope; do not mark unrestricted browser automation accepted.
17. Run Hybrid Search, request content comparison, and verify that no model call or file-text transfer occurs before the separate second-turn approval.
18. Confirm once and inspect the Groq request contract: only bounded excerpts and opaque local IDs are sent, never local filenames or paths. Verify that cancellation, expiry, a changed file snapshot and the default-off upload setting all block transfer.

The standalone worker's eight mock-transport/security tests, web adapter/router regressions, Safari adapter fake-runner/content-extraction/open-link checks, full integrated offline suite and HUD build run in CI. Live Safari, actual RAM delta, macOS permissions and real browser acceptance still require testing on the user's Mac. The feature branch is a development branch, not a merged release.


## Controlled local/web hybrid retrieval

The hybrid_search tool is available only when the current user request explicitly
names both local files and public web search and includes a search action. It
runs the existing local Deep Search and the public Web Search as separate
operations, displays their results under separate headings, and retains the
local hits for file follow-ups.

The only query sent to the public provider is the topic extracted from the
user's own request. Local file contents, excerpts, paths, filenames, SQLite
index rows and local retrieval results are never passed to Web Search or its
cloud synthesis/verification pass. The local and web result payloads remain
separate and carry separate provenance. A path, credential, key or private
identifier in the extracted topic blocks the hybrid request before either
search runs; a remaining local-resource reference suppresses only the web lane.

This is retrieval orchestration, not automatic document-to-web fact checking.
Hybrid Search itself never shares local excerpts. A separate, explicit
comparison follow-up is documented below and is never run as part of retrieval.

## Permissioned cross-source verification

A comparison can be requested only as a follow-up to a recent completed
Hybrid Search. It uses the prior local hits and the prior public web evidence;
it does not silently start another search or broaden the selected scope.

- Local document extraction and excerpt selection happen on-device. At most
  three local documents contribute up to 1,800 characters each; at most four
  public sources contribute up to 1,500 characters each.
- Before any file text leaves the Mac, Alexa displays the selected local
  filenames, public source titles and the amount of local text proposed for
  transfer. It then waits for a separate, explicit second-turn confirmation.
- Selected excerpts are screened for known sensitive-looking patterns such as
  private paths, email addresses, API keys, passwords, private-key blocks and
  common token formats. A document whose excerpt matches is excluded and
  identified in the consent prompt; its text is never included in the upload.
  This heuristic is protective, not a guarantee that every secret is detected.
- Both the existing global opt-in and the one-time approval are required:
  `GROQ_ALLOW_FILE_CONTENT_UPLOAD=true` must be set in the local
  `ELSA/.env`, and the user must confirm that specific comparison. This
  existing global setting is shared with the local-file Q&A feature
  (`ask_files)); enabling it can also permit that separate flow to send file
  excerpts to Groq when invoked. It is not a comparison-only switch. Restart
  Alexa after changing the environment setting. The global setting alone is
  never treated as consent for an individual comparison.
- After confirmation, only the bounded local excerpts, opaque local document
  IDs, the public excerpts, public source titles/URLs and the research topic
  are sent to the configured Groq model. Local filenames and paths are not
  included in the model payload. No local text is sent to Safari or the
  configured web-search provider.
- Approval is single-use, expires after five minutes and is bound to the
  selected file snapshots. If a file changes after the consent prompt, the
  transfer is cancelled. While waiting, only file identity/fingerprint
  metadata is retained; local excerpt text is re-read on-device after approval
  and is not written to the index or a file.
- The verifier requires exact, locally checked quotes from both sides and
  compares subject, relation, values and scope. It distinguishes a potential
  contradiction from corroboration and different scope. This is model-assisted
  evidence analysis, not a proof of truth or a replacement for human review.
- If the user declines, the request expires, the file changes, or the global
  upload setting is off, no local excerpt is sent. If no cloud model is
  configured, no request is made; if a provider fails after a request begins,
  it may already have received the explicitly approved excerpt.

The normal Hybrid Search privacy boundary remains unchanged: the public
retrieval worker and web synthesis receive only the user-authored topic and
public web evidence. Local text is shared with Groq only in the separate,
explicitly approved comparison action.
