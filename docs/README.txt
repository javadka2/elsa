ELSA 2.8.4 — Directory Listing Hotfix

This hotfix replaces exactly one source file:
  ELSA/search/service.py

It fixes the regression where list_directory applied the global recursive-search
exclusion policy to immediate children of a user-selected directory. On macOS,
temporary directories under /private/var were therefore incorrectly listed as
empty. Hidden entries and symlinks remain excluded.

Apply:
1. Quit ELSA completely.
2. Back up your current ELSA-full folder.
3. Extract this ZIP into the ELSA-full folder, merging folders and replacing
   ELSA/search/service.py.
4. From ELSA-full/ELSA run:
     ./.venv/bin/python search/test_nlquery_regressions.py
     ./.venv/bin/python run_tests.py
5. If all tests pass, start ELSA normally.

No .env, database, .venv, Xray binary, or UI dependencies are included.
