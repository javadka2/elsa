# v33 — what ELSA can do now

## Knows this Mac
| Ask | Tool |
|---|---|
| «اطلاعات سیستم منو داری؟» / "my Mac specs" | `system_profile` (model, chip, RAM, macOS, uptime, storage, battery health, displays). A one-line device summary is also in the prompt, so ELSA never answers «نه ندارم». Serial number/UUID are never read. |
| «چه برنامه‌هایی نصب دارم؟» | `list_installed_apps` |

## Sees the screen and images (Gemma 3 vision, no extra model)
`describe_screen` («روی صفحه‌م چی نوشته؟») and `describe_image` (a path). Images are shrunk to 1280 px first.
Needs **System Settings → Privacy & Security → Screen Recording** for your terminal / Python.

## Answers from your files
- `ask_files` — «توی فایل‌هام درباره X چی نوشتم؟»: retrieves the best chunks from the semantic index, answers only from them and lists the source files.
- `ask_document` — one file (PDF, Word, Excel, PowerPoint, text, code): question or summary.
- Deep search: the semantic index is now refreshed in the background (`SEARCH_SEMANTIC_REFRESH_HOURS`, default 12; 0 = off). Only the first `SEARCH_SEMANTIC_AUTO_INDEX_MAX_FILES` files are scanned; ask «ایندکس فایل‌ها رو بساز» for a bigger run.
- `search_history` — «قبلاً درباره X چی گفتیم؟» searches the whole chat history.

## Memory
- Only memories relevant to the message enter the prompt (embeddings with `nomic-embed-text`, cached in the DB). Up to 12 memories: all of them.
- Long chats: messages older than the last 10 are folded into a short rolling summary in the background, only while you are idle.

## Mac apps (first use shows a macOS "Automation" permission prompt)
`calendar_action` (list/create), `notes_action` (create/search/read), `apple_reminders_action` (add/list — syncs to the iPhone, unlike ELSA's own reminders which only fire while ELSA runs), `shortcuts_action` (list/run, exact name only), `get_weather` (Open-Meteo, no key; set `HOME_CITY` in `.env`).

## Time and automation
`set_timer`, `create_recurring_reminder` (daily / weekdays / iran_workdays Sat–Wed / weekly), `list_recurring_reminders`, `delete_recurring_reminder`, `organize_folder` (moves loose files into Images/Documents/Archives/… subfolders; never deletes; skips files younger than 10 min; always asks for confirmation), `daily_brief` (calendar + reminders + weather; with `MORNING_BRIEF_TIME=08:30` the open HUD receives it once a day).

## HUD
Stop button while ELSA answers, confirm/cancel buttons for risky actions, copyable code blocks, a chip showing which tool is running, and **MODEL RAM** (RAM held by the loaded Ollama models; hover for names) in place of the duplicate FIELD SYNC value.

## Fixed on the way
Typing «تأیید می‌کنم» (with a ZWNJ), exactly what ELSA asks for, was not recognised by the confirmation gate.

## Tests
```
PYTHONPATH=. python test_tools_v33.py
PYTHONPATH=. python test_engine_v33.py
PYTHONPATH=. python test_bridge.py
PYTHONPATH=. python conversation/test_router_patterns.py
PYTHONPATH=. python eval/run_router_eval.py          # real router model, needs Ollama
```
