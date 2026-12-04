# ELSA Stage 2.7.1 — File Intelligence Hotfix

## Scope
Focused correction for three issues observed in real Mac testing:
1. Pronoun-based follow-ups losing the currently opened directory.
2. Incorrect image counts from mixed file listings.
3. ELSA claiming a file was written without verifying the saved contents.

No model, provider, temperature, context-window, UI, voice, or network settings
were changed.

## Changes

### A. Session-grounded path continuity
- Router now recovers a current path from the latest successfully completed
  file/directory tool activity when the private search result cache is absent.
- Supported context sources include `list_directory`, `file_action` open/reveal,
  `path_exists`, `preview_file`, `get_file_info`, `create_folder`, `create_file`,
  and `write_file`.
- The user's current session activity is preferred over process-global search
  cache, preventing stale paths from another action from taking precedence.
- A newly created file is represented as a file path, not incorrectly as its
  containing folder.
- Follow-up questions such as «درونش فایلی وجود داره؟» are resolved against the
  last verified opened/listed directory. They do not default to Home.

### B. Deterministic file/image counting
- Added read-only `count_directory_items(path, kind)` and registered it.
- `kind=image` counts only immediate regular files with known image extensions
  (PNG, JPEG/JPG, WEBP, GIF, BMP, TIFF, HEIC/HEIF, AVIF, SVG, JFIF/JIF, JP2/J2K,
  ICO/ICNS, RAW/DNG/CR2/NEF/ARW).
- PDF, XLSX and directories are not counted as images.
- `kind=file` counts immediate files only; folders are excluded.
- Router handles image-count follow-ups using the last verified directory or
  an explicit Desktop/Downloads/Documents/Home root.

### C. Verified file writes
- `write_file` reads the saved UTF-8 file back after writing and compares it
  byte-for-text with the requested content.
- It reports success only after the read-back matches exactly.
- A failed read-back raises an error, which the engine records as a failed tool
  operation rather than a completed one.
- Existing non-empty files remain protected from overwrite unless explicitly
  authorized.
- The router now treats «درونش کد بنویس» / “write code inside it” as a tool
  candidate and receives the last successful `create_file` name and location.
  The model still generates the requested content; no fixed code answer is
  hard-coded.

## Tests
Ten focused regression tests cover:
- image extension classification and exact counts;
- file count excludes directories;
- exact write/read-back verification;
- no overwrite without explicit permission;
- path continuity after opening a directory;
- image counting from the last listed directory;
- code-writing follow-up candidate detection;
- semantic routing to write_file using the created filename/location;
- a created file is never mistaken for a directory;
- failed read-back is never reported as success.

The full project runner includes the new Stage 2.7.1 test script.

## Performance and safety
- All new operations are local filesystem reads/writes already performed by
  ELSA; no network request or additional model call was added.
- Directory counts are non-recursive and inspect only immediate children.
- The image counter is read-only.
- `write_file` retains existing Home-directory restrictions and overwrite guard.
- The LLM router still chooses whether a write operation is appropriate; the
  file-writing function independently verifies the actual result.

## Validation boundary
Offline tests verify the deterministic functions, router contract, and tool
result checks. They cannot prove the target Mac's permission state or the
quality of every model-generated code block. A real-Mac test is still required:
create a new file, ask ELSA to write code into it, then independently inspect
and execute the file. The tool should only claim success after read-back passes.
