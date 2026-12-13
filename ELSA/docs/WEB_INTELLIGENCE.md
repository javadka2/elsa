# Web Intelligence — first implementation / acceptance pending

## Architecture

The root-level `web_search/` package is a separate, on-demand Python worker. The existing engine starts it only for a web request, using the existing interpreter in isolated mode, a restricted environment, and newline-delimited JSON over stdin/stdout. It does not expose a listening port, load a model, read user files, or receive conversation history. It exits after each retrieval. The core retains bounded short-lived evidence and calls the existing Groq provider once for synthesis when possible. It never uses an offline chat model.

`ELSA/tools/web_tools.py` is the adapter; `Router` distinguishes current public information, conceptual chat, local tools and explicit website/browser actions. The HUD uses the existing localhost WebSocket, with actual starting/searching/reading/analyzing/done/error/cancelled events. The upper-left panel is an independent component and style sheet. The original lower chassis, orb, monitor, voice and chat layouts are unchanged. The upper-right area remains reserved for future simulated affect display.

## Setup

No new Python dependency is required for public HTML/text retrieval. No extra browser/driver or Docker instance is installed. For general search, choose ONE provider in your existing local (untracked) `ELSA/.env`:

```dotenv
WEB_SEARCH_ENABLED=true
WEB_SEARCH_PROVIDER=brave
BRAVE_SEARCH_API_KEY=your-own-key
```

Obtain the key and check the provider's current quota/pricing at https://brave.com/search/api/. This is a separate service from Groq; the user's key must never be committed or pasted into chat. Do not replace the rest of the .env file.

Alternatively, configure a trusted HTTPS SearXNG instance with JSON search enabled:

```dotenv
WEB_SEARCH_ENABLED=true
WEB_SEARCH_PROVIDER=searxng
SEARXNG_URL=https://your-instance.example.org
```

The URL above is a placeholder, not a real configured provider. In this revision SearXNG must be a public HTTPS endpoint. Public anonymous instances may disable JSON, impose limits or have privacy policies that do not suit the user. No random public instance is chosen automatically. `WEB_SEARCH_PROVIDER=auto` chooses Brave if its key exists, otherwise the explicitly configured SearXNG endpoint. Direct public HTML/text links can be retrieved without either search provider. Restart ELSA after editing .env.

Set `WEB_SEARCH_ENABLED=false` to disable backend retrieval, and optionally `VITE_ELSA_WEB_PANEL=0` in the UI build environment to hide the extra panel. Rebuild the UI after changing a Vite setting. No VPN/Xray settings are changed.

## Modes and limits

- Quick: up to 4 search snippets.
- Smart (default): up to 5 results, attempts to read up to 3 pages.
- Deep: up to 8 results, attempts to read up to 5 pages. This is broader retrieval, not yet iterative multi-query Deep Research.
- Fetcher: at most 3 redirects, bounded bytes and request timeout; worker deadline 25 seconds; synthesis deadline 25 seconds. Provider/routing and end-to-end times still require live measurement.
- Synthesis: at most 7,600 UTF-8 bytes of selected excerpts plus bounded metadata and the current question; 1,536 completion-token cap for the dedicated web_search purpose, shared Groq rate admission, low reasoning effort. One logical synthesis call; bounded retries may create additional HTTP requests. If model synthesis is unavailable or cites nonexistent source IDs, return labeled excerpts with actual URLs rather than fabricated analysis.
- Exact repeated retrievals may reuse a per-engine 6-entry cache for 90 seconds; explicit refresh wording bypasses it. Follow-ups reuse recent evidence for up to 15 minutes. No page cache is persisted on disk. Existing normal conversation history can retain the final answer and its source URLs.

## Query routing, synthesis and speech

- Public questions about latest/newest games, series, films, releases, or an explicit research request can route directly to web search. Wording such as "go to BRAND and search ..." is normalized into a query that keeps BRAND as an ordinary search term. Explicit local folder navigation and file searches remain on the local-files route.
- A bare brand name such as "par30game", "Steam" or "IMDb" is not treated as a DNS hostname. It stays in the query so the general search provider can discover the correct public site. A site restriction is applied only when the user supplies a full hostname (for example, `imdb.com` or `site:imdb.com`). No website-specific scraper or brand whitelist is used.
- Synthesis retries once when the first model draft has missing or invalid source citations. Alternate numeric citation brackets are normalized, model-authored URLs and duplicate source lists are removed, and only source IDs returned by retrieval are accepted. If the model or provider is unavailable, the adapter remains explicit that it could not complete a reliable synthesis rather than inventing an answer.
- The visible chat may keep verified source links. The speech-only TTS cleaner removes raw URLs, markdown-link destinations and citation markers, and stops before appended Sources/References/منابع sections. This does not remove links from the chat UI.
- Retrieval is site-agnostic, not guaranteed for every page: the worker reads public HTTP(S) HTML/text without executing JavaScript or signing in. Search snippets may still be available when a page is a JavaScript app, blocks automated requests, or requires an account/paywall.

## Security scope

Public HTTP(S), standard ports, no URL credentials, block private/internal IPs (including mixed DNS answers), pin a validated IP for the actual HTTP/TLS connection, revalidate redirects, refuse cross-domain redirects for a site-restricted search, enforce byte/type bounds. No cookies, JS execution, automatic file download, shell execution or file content upload in the worker. Search provider credentials never follow redirects. Query checks are conservative and not comprehensive data-loss prevention. Use public information only; never send private documents or credentials. Public page text is untrusted data and never grants execution authority. Model source IDs are checked for existence, not independently proven to support every claim. A clicked source opens in the user's normal browser; that browser's own navigation/security policy applies outside the worker.

## Browser interaction and future work

Public sites are not whitelisted by brand. Access still depends on the site's HTTP responses, JavaScript, robots/rate limits, logins, paywalls and index freshness. The worker does not bypass access restrictions. A source click opens its actual URL, not a model-invented URL. Website operations in an explicitly named installed browser may use the existing App Agent subject to its existing safety/verification checks; successful YouTube playback or interactive website control has NOT been verified. A separate generic browser-control adapter with isolated browsing, observed controls and verified media state is still pending. Do not claim that a video played merely because a link was opened.

Iterative query planning, source ranking by relevance/authority, dynamic browser extraction, PDF retrieval, and consented local/web hybrid comparison are future increments. No affect state or emotional UI has been implemented in this phase.

## Acceptance

From the repository root:

```bash
ELSA/.venv/bin/python -B -m web_search.test_service
cd ELSA
.venv/bin/python run_app_acceptance.py --report app-acceptance.json
cd ../ui
npm run build
```

The first command uses fixtures only. The integrated acceptance script includes the web adapter/router test and a tracked-source copy of the worker; it continues blocking real sockets/subprocesses in test children. Expected integrated count is 20 checks if all previous and new scripts pass. The previous branch's post-fix 19/19 and real-Mac gates remain unverified.

Live cases (run after configuring a provider):
1. Read https://www.python.org/ — direct retrieval, source citation.
2. Search the web: latest Python release — actual sources and shared Groq usage.
3. What are the latest movies on IMDb? — site scope, current date, distinguish release vs trending.
4. What are newest games in par30game? — bare brand stays in query; discover the correct public domain without a hard-coded site filter.
5. Research about Avengers: Doomsday — deep retrieval, coherent synthesis and speech-safe source handling.
6. Tell me more about the first source — reuse evidence without new provider search.
7. Search for public information from a different site — no hardcoded brand list.
8. Search and cancel from the HUD — no lingering worker.
9. Click a source in the HUD — opens that exact URL, no page injected into HUD.
10. Try a blocked local/private address — fail without accessing it.
11. Existing open Spotify, pause, OS version, file listing, chat and voice — no regressions.
12. Inspect HUD at different window sizes and check the existing lower chassis.
13. Browser tasks: test the existing named-browser App Agent separately, verifying actual playback on the website. Do not mark generic browser automation accepted.

The standalone worker's eight mock-transport/security tests passed in a Linux environment on SHA-matched copies of the committed package. Full integrated suite, live provider, macOS, HUD build and real browser acceptance have not been run here. The feature branch is a development branch, not a merged release.
