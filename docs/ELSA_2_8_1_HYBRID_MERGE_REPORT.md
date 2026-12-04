# ELSA 2.8.1 — EDITH + ELSA Hybrid Merge Report

## Outcome
ELSA remains the sole application identity and runtime. EDITH's stronger file
intelligence, natural-language file query layer, structured tool catalogue,
permission-aware error handling, and file-result UI were integrated into the
existing ELSA engine rather than shipped as a second process or second assistant.

ELSA 2.8.1 is a targeted patch release for the explicit-directory image-count
regression discovered during the first macOS acceptance run.

## Integration coverage

### EDITH modules brought into ELSA
- `conversation/normalize.py`: Persian/Arabic normalization, digit normalization,
  conservative typo correction for routing only.
- `conversation/tone.py`: intent mode, tone detection, and response-style hints.
- `conversation/working_memory.py`: bounded, expiring references to recent verified
  file results for follow-ups such as “open the second one”.
- `search/taxonomy.py`: file-type taxonomy.
- `search/fileindex.py`: bounded local file scanning, filtering, sorting, counting,
  and random selection.
- `search/nlquery.py`: natural-language file question parsing and root resolution.
- `search/understand.py`: folder and project understanding.
- `search/deep.py`: combined deep file search.
- `tools/file_query_tools.py`: whole-computer query, random pick, folder description,
  and project analysis tools.
- `tools/specs.py`: structured tool metadata, safety levels, signatures, and
  confirmation policies.
- `tools/capabilities.py`: user-facing capability discovery.
- `tools/permissions.py`: macOS permission checks and remediation hints.
- `tools/recovery.py`: error classification and cautious read-only path recovery.
- `tools/result.py`: structured tool results and file result payloads.

All 52 EDITH registry tools are present in the merged 53-tool ELSA registry.
All 45 tools from the ELSA 2.7.1 baseline are also retained. The additional
53rd tool is ELSA's deterministic `count_directory_items` helper.

### EDITH UI features integrated
- Search result file cards with type-specific icons, file size, date, and folder.
- Open, reveal in Finder, and copy-path actions.
- File-result events flow through the existing ELSA bridge and HUD.

### ELSA behavior deliberately retained
- ELSA identity, existing Electron/HUD shell, bridge, and Mac integrations.
- Persian RTL chat layout and the Vazirmatn font package/imports/styles.
- Existing SQLite memory and conversation history implementation.
- Bounded conversation history and background summarization.
- Non-destructive EDITH-to-ELSA SQLite migration.
- Existing atomic semantic-index rebuild behavior.
- Stage 2.7.1 verified UTF-8 writes and session-grounded path continuity.
- Existing file extraction protections and overwrite confirmation rules.

## 2.8.1 regression fix
The macOS test `test_image_count_uses_real_file_extensions` creates its fixture
under the system temporary directory, which commonly resolves to
`/private/var/folders/...`. The directory-count helper was applying the global
recursive-search exclusion policy (`is_excluded`) to every immediate child.
That policy correctly avoids traversing protected/system temporary locations
during broad searches, but it was incorrect for a directory explicitly passed
by the user (or explicitly selected by the test).

The helper now:
- Counts only immediate children of the explicitly selected directory.
- Does not apply the broad-search `is_excluded` filter to those children.
- Continues to ignore hidden entries and symlinks.
- Does not recurse into subdirectories.

This preserves broad-search exclusions while allowing a direct, explicit folder
count to inspect the folder the user selected.

## Tool catalogue comparison
- EDITH source registry: 52 tools.
- ELSA 2.7.1 source registry: 45 tools.
- ELSA 2.8.1 merged registry: 53 tools.
- Missing EDITH tools after merge: none.
- Missing ELSA baseline tools after merge: none.

## Security and distribution
- The local `.env` file is not included in the release archive. A safe
  `ELSA/.env.example` is provided instead; users can copy it to `.env` and add
  their own local settings.
- The bridge remains loopback-bound and retains Origin checks.
- Broad file queries use bounded traversal and exclude symlinks and common
  sensitive/system locations by design.
- Explicit directory counts are non-recursive and do not follow symlinks.
- Automatic path correction is limited to read-only operations. Writes are not
  silently retried against guessed paths.
- The new file query and project analysis tools are read-only. Existing write,
  move, trash, and overwrite actions retain their separate safety controls.

## Validation status for 2.8.1
- Python syntax parse: all Python source files passed.
- The user's 2.8.0 macOS run reported 10 of 11 test scripts passing; only
  `test_stage271_files.py` failed, at the explicit-directory image-count test.
- After the 2.8.1 fix, `test_stage271_files.py` passed all 10 tests in the
  available build environment (process exit code 0).
- This targeted fix does not modify the other ten test scripts. A fresh full
  `python3 run_tests.py` on the target Mac is still required before calling the
  complete 2.8.1 suite green.
- ZIP integrity and required-file checks are performed on the release archive.

## Not claimed as tested here
- Actual macOS Screen Recording, Accessibility, Full Disk Access, and Apple
  Automation permission prompts.
- Live behavior of Gemma/Qwen through Ollama on the user's Mac.
- Electron/Vite production bundle if UI dependencies are not installed.
- Real-world search completeness across a specific Mac, mounted drives, iCloud,
  or Photos Library. Broad file scanning intentionally has time/file-count limits.
- Voice input, TTS, wake word, and general web search. These are not present as
  complete working features in the supplied EDITH archive and were not invented
  as part of this merge.

## Recommended Mac acceptance tests
1. Run `python3 run_tests.py` from `ELSA/`.
2. Launch using `Start ELSA.command` and verify Ollama, bridge, and HUD startup.
3. Ask for the number of photos on Desktop and Downloads; compare against Finder.
4. Ask for the largest three PDFs and a random image; open/reveal the returned card.
5. Ask ELSA to describe a known folder and analyze a small Python or React project.
6. Create a new file, write code, read it back, and execute it. Confirm the file's
   actual content before accepting ELSA's success message.
7. Test “open the second one” after a file query, then test a new unrelated query
   to ensure working memory does not leak stale paths.
8. Test denied macOS permissions and verify ELSA reports the missing permission
   rather than pretending the operation succeeded.
