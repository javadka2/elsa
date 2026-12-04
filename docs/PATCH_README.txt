ELSA ROUTER RECOVERY PATCH

Based on the original ELSA-full.zip provided by the user (after the earlier rollback).

Fixed:
- Running applications: app_action list/status, Persian and English routing.
- Nested project directory analysis: full path is passed to analyze_project.
- Directory follow-up counts: exact directory and type, with no stale Home fallback.
- Exact search totals: use structured tool count, not displayed result cards.
- Raw JSON tool instructions are never shown as a conversational response.
- Literal \n line separators in count tool replies.
- Regression tests exercise routing, registry, and the conversation engine offline.

NOT MODIFIED: main.py, config.py, network/, llm/, .env, .venv, .tools/, database/, data/, UI.

INSTALL (from your Mac Terminal):
  1. Quit ELSA.
  2. Make a backup of your current ELSA-full folder.
  3. unzip -o "$HOME/Downloads/ELSA-Router-Recovery-Patch.zip" -d "$HOME/Downloads/ELSA-full"
  4. cd "$HOME/Downloads/ELSA-full/ELSA"
  5. ./.venv/bin/python test_live_routing_regressions.py
  6. ./.venv/bin/python run_tests.py
  7. Start ELSA normally and test the three original user cases on macOS.

REVERT:
  Quit ELSA, then unzip ELSA-Router-Recovery-Revert.zip onto ELSA-full.
  The optional new regression test file can be removed afterwards.

Offline tests are NOT proof of actual macOS Automation permissions or a live Groq session.
