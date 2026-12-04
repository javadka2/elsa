ELSA Deep Search v4 — Phase 1 Index Engine patch

Base: uploaded ELSA-full.zip plus the previously applied Router Recovery patch.

Install only after fully quitting ELSA and making a complete backup of ELSA-full.
Extract this archive into the parent folder containing ELSA-full, allowing files to merge/overwrite.

Files changed: config.py, .env.example, memory/recall.py, search/semantic.py,
search/service.py, run_tests.py, test_stability_fixes.py; adds test_search_index_engine.py.

Safety: no VPN, Xray, Groq provider, .env, .venv, database contents, or UI files are included.
No model is downloaded or changed. SEARCH_SEMANTIC_MODEL remains nomic-embed-text.
Memory embeddings are pinned to nomic-embed-text by default, independently of future search-model changes.

Index correctness: scans are published only when the full requested scope completes. If the scan
reaches max_files or encounters unreadable/denied paths, the current index remains unchanged and
the result reports incomplete status. A complete scan prunes deleted files only inside the scanned
root/scope. Overlapping roots are serialized, symlinks are not followed, and full-computer scans
are restricted to user-visible roots (Home, Applications, Library, Volumes), not protected OS internals.

RAM: files are processed sequentially, embedding batches are capped at 4 chunks, and the embedder
HTTP client is closed at the end. No local chat model is loaded.

Validation in isolated workspace: all 18 scripts listed in run_tests.py passed individually with
project root on PYTHONPATH; all 6 new phase-1 tests passed. This is not a live macOS permissions test.
