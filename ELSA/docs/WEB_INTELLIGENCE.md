# Web Intelligence — Safari only

## Architecture

Safari is Alexa's only search engine and only web-page retrieval browser. Every search is performed by Safari's built-in “search the web” AppleScript command, so the search engine selected in Safari Settings is respected. Alexa does not call Brave Search, SearXNG, Google/Bing APIs, or the standalone Python HTTP retrieval worker.

The adapter in \`ELSA/tools/mac/safari_browser.py\` controls the user's already-running Safari through Apple Events. It does not launch Safari, create another browser process, use WebDriver/Playwright, or start a server. It creates one temporary tab in the existing front Safari window, runs the search, reads result pages sequentially in that same tab, restores the user's original tab, and closes the temporary tab. Explicitly requested source/video/download links are opened in a new Safari tab and remain available to the user.

Page reading uses Safari's live rendered DOM through JavaScript executed with Apple Events. The extractor prefers semantic article/main content, removes navigation, cookie banners, advertisements and unrelated page chrome, preserves headings and paragraphs, and extracts bounded links from the page. A bounded HTML-source parser is retained as a fallback if the JavaScript permission is unavailable or a site does not expose a rendered DOM. JavaScript-from-Apple-Events is enabled in Safari's Develop settings on the user's Mac; Alexa never changes that preference.

The existing Groq model synthesizes the retrieved page evidence. It receives bounded excerpts and source IDs, not browser cookies or local files. The model cannot invent source URLs; verified URLs are attached by the application.

## Setup

No SearXNG server, external search API key, browser driver, or Docker service is required.

In Safari:
1. Keep Safari open with at least one normal window.
2. In Safari Settings / Develop settings, enable **Allow JavaScript from Apple Events**.
3. When macOS asks, allow the ELSA/Alexa launcher to control Safari in System Settings → Privacy & Security → Automation.

In the local, untracked \`ELSA/.env\` keep:
\`\`\`dotenv
WEB_SEARCH_ENABLED=true
WEB_SEARCH_PROVIDER=safari
\`\`\`
The code deliberately selects Safari even if old Brave/SearXNG variables remain in an existing .env file. No external provider is consulted. Restart Alexa after changing .env.

Safari must already be running. Alexa intentionally does not launch it automatically, to avoid surprising memory use. If Safari is closed, has no window, or macOS denies Automation, Alexa reports the specific error instead of silently switching to another engine.

## Search and reading

- Quick: up to 4 result snippets; no follow-up page reads.
- Smart (default): up to 5 results and up to 3 sequential page reads.
- Deep: up to 8 results and up to 5 sequential page reads.
- Search uses Safari's configured default search engine. There is no site whitelist or site-specific scraper. A user-specified domain can optionally narrow results, but otherwise the default search engine discovers the relevant public sites.
- One temporary Safari tab is reused throughout a retrieval and closed in cleanup. The original active tab is restored if the user has not independently changed the Safari session.
- Page text is bounded to 9 KB per source; source HTML is bounded before it is transferred from Safari. The worker does not execute shell commands or download page files.
- Sites that require a login, block automated navigation, show CAPTCHA, or render content only after inaccessible interactions may return incomplete results. Alexa must report that limitation rather than inventing page contents.
- Safari's normal profile, cookies, extensions and network route are used. Do not ask Alexa to read private account, email, payment, or other sensitive pages.

## Query routing and answer quality

Public questions about latest/newest games, series, films, products, releases, current facts, or explicit research requests route to Web Intelligence. Natural wording such as “go to par30game and search…” is normalized into a search query. Local folder and file requests remain on the local-files route. Known site names such as IMDb, Steam and Par30Game can be used to narrow a query; unknown site names remain ordinary search terms. The implementation is not restricted to those examples.

Research requests use Deep mode; simple current questions use Smart mode. Follow-ups can reuse recent verified sources. The synthesis model must cite only retrieved source IDs, distinguish search snippets from pages actually read, distinguish publication dates from event dates, and state when the evidence is insufficient. If a draft has invalid citations, synthesis retries once. Model-generated URLs and duplicate Sources sections are removed; the application appends only verified source links.

The visible chat retains links and numbered source references. The speech-only TTS cleaner removes raw URLs, Markdown link destinations and citation markers, and stops before Sources/References/منابع so Alexa never reads a URL aloud.

## Website links and interaction

The adapter extracts a bounded set of public links from pages it actually reads. Alexa can list these links and open a selected source, video, image or download in Safari. A direct download requires explicit confirmation. Opening a video link does not prove playback; the App Agent must observe playback in Safari before claiming success. Sign-in, account actions, general form submission and arbitrary website modifications remain out of scope.

The browser bridge accepts only exact URLs that were extracted from the latest verified Safari page or returned as verified sources. It opens them in Safari, not the system's default browser.

## Privacy and safety

Only the current public question and bounded public page excerpts are sent to Groq for synthesis. Local file contents, private paths, credentials, Safari cookies and browsing history are not sent to the search adapter. Public page text is untrusted data and never grants execution authority. Sensitive URL paths and non-public/internal network addresses are rejected before navigation. Safari itself follows normal browser redirects; the adapter verifies the final URL and site scope before accepting the page.

## Acceptance

Offline checks:
\`\`\`bash
cd ELSA
.venv/bin/python test_safari_browser.py
.venv/bin/python test_web_search.py
.venv/bin/python run_tests.py
cd ../ui
npm run build
\`\`\`

The fake-runner tests cover search result extraction, URL filtering, main-content extraction, JavaScript/HTML fallback, tab/session cleanup, cancellation, and explicit link opening. They do not replace live acceptance on the user's Mac.

Live Mac checks still required:
1. Search for the newest games in Par30Game and verify Safari itself performs the search.
2. Search for newest games on Steam and newest series on IMDb.
3. Research Avengers: Doomsday in Deep mode and verify multiple Safari pages are read and synthesized.
4. Confirm the original Safari tab is restored and the temporary tab is closed.
5. Confirm the Safari JavaScript-from-Apple-Events permission is used to read rendered page content.
6. Confirm a page source link opens in Safari and is not read aloud by TTS.
7. Test a JavaScript-heavy site, a CAPTCHA/blocked site, and a login-required site; Alexa must report limits accurately.
8. Test cancellation during page reading and verify cleanup closes only Alexa's temporary tab.

The Safari adapter is the only active web search and page-reading route. The legacy \`web_search/\` HTTP worker and provider files remain in the repository for now, but Alexa's router and tool execution do not call them.
