# ELSA Deep Search v4

ELSA v24 adds a read-first local search layer for your Mac.

## Search modes

### 1. File / folder search
Uses macOS Spotlight first and a filesystem fallback after that.

Examples:
- `اون PDF درباره Docker رو پیدا کن`
- `فایل‌های py که این هفته تغییر کردم رو پیدا کن`
- `find the ELSA folder on my Desktop`

### 2. Exact content search
Searches source code and text with `ripgrep` when available, then extracts text from office/PDF documents.

Supported document extraction:
- PDF (`pypdf`)
- DOCX (`python-docx`)
- XLSX (`openpyxl`)
- PPTX (`python-pptx`)
- RTF (`textutil` on macOS)
- common code/text formats

Examples:
- `کجا تو پروژه‌هام async_sessionmaker نوشتم؟`
- `داخل فایل‌هام عبارت JWT access token رو پیدا کن`

### 3. Semantic search
Uses a local Ollama embedding model and a private SQLite vector index.
Files stay on your Mac.

One-time model setup:

```bash
ollama pull bge-m3
```

You can ask ELSA to build/update the index:

```text
السا، برای Documents ایندکس مفهومی بساز.
```

Then queries like these work:

```text
یه فایل داشتم درباره احراز هویت API ولی اسمش یادم نیست، پیداش کن.
```

The semantic index is stored in:

```text
data/search_index.db
```

It only re-embeds files whose size or modification time changed.

## Safety / privacy

- Search is local.
- Hidden folders, caches, `.git`, `.venv`, `node_modules`, and similar noisy folders are skipped by default.
- Semantic search sends text only to your local Ollama server, not to a web API.
- Read/search/open/reveal are non-destructive.
- Destructive file operations require explicit confirmation.

## Notes

### Optional local PDF OCR

Install the tools on macOS with `brew install poppler tesseract tesseract-lang`.
Check that `tesseract --list-langs` includes eng and fas, then add
`SEARCH_PDF_OCR=1` to the existing ELSA/.env (do not replace other settings).
Restart ELSA. Defaults: `SEARCH_PDF_OCR_LANGUAGES=eng+fas`,
`SEARCH_PDF_OCR_MAX_PAGES=20` (OCR pages per file),
`SEARCH_PDF_OCR_TIMEOUT_SECONDS=120` (per OCR session). OCR is disabled by default.
Native text is preferred per page; only text-empty pages are rendered locally.
Image regions on pages already containing text, handwriting, and standalone
images are not covered. Blank OCR output is not proof of a blank page.
The original PDFs remain untouched; temporary page images are cleaned up.
Existing PDF rows are refreshed at the next index build when OCR is enabled,
without invalidating non-PDF rows. Changing language/budget settings requires a
targeted force rebuild if a PDF was already indexed successfully. OCR errors
are reported as partial builds and do not downgrade the embedding engine.
Raw keyword scans do not OCR on every request; use the hybrid index for OCR text.
Cloud file-content upload permissions are unchanged.
Run `python test_pdf_ocr.py` for regression tests and
`python test_pdf_ocr.py --live` for a real local raster PDF smoke test.
No live Mac test is implied by these instructions.

## v4 — hybrid index, per-request planning, honest results

**Index engine (`search/semantic.py`)**
- Hybrid retrieval: embeddings (dense) + BM25 keyword index (SQLite FTS5) fused with
  Reciprocal Rank Fusion. No model-specific score thresholds.
- Works without Ollama: files are indexed for keyword search and upgraded with vectors later.
- Every file records the embedding model and schema that produced its vectors. Changing
  `SEARCH_SEMANTIC_MODEL` re-embeds instead of silently matching nothing.
- Model-correct prefixes (nomic `search_document:`/`search_query:`, e5 `passage:`/`query:`);
  each chunk is embedded together with its file name + folder.
- A scan that is cut short (file limit, protected folders) indexes the newest files first and
  never prunes; one bad file no longer discards a whole run; a dying embedding service
  finishes the run in keyword mode. Deleted files are filtered out of results immediately.
- `SEARCH_SEMANTIC_MODEL` defaults to `bge-m3` (multilingual). If it is not installed the
  best installed alternative is used. Compare on your own files with `search/bench.py`.

**Planning (`search/planner.py`)**
The router model plans each request: keywords (synonyms, translations, spelling variants),
content rewrites, file types. Falls back to rules if the model is unavailable or rate-limited.

**Results (`search/deep.py`, `tools/file_query_tools.py`)**
Name + content + meaning evidence is fused by rank. Each hit says why it matched
(name / content / meaning) and how confident the evidence is (strong / likely / possible).


## v4 acceptance: local retrieval and M4 resource measurements

The engine is already implemented. Keep its configuration unchanged until the
measurements have been reviewed. Close the HUD/engine and other heavy workloads
for the benchmark; leave local Ollama running. The benchmark requires a loopback
Ollama address and existing model installations (check with ollama list).
From the ELSA directory:

    PYTHONPATH=. .venv/bin/python test_search_bench.py
    PYTHONPATH=. .venv/bin/python test_search_index_engine.py
    PYTHONPATH=. .venv/bin/python test_search_hybrid.py
    PYTHONPATH=. .venv/bin/python test_deep_search_planner.py

Project-document smoke test, using real existing files and bilingual relevance labels:

    PYTHONPATH=. .venv/bin/python -m search.bench --root "$PWD/docs" --cases bench_cases.project_docs.json --models bge-m3 nomic-embed-text --max-files 100 --repeats 2 --output "eval/deep-search-project-$(date +%Y%m%d-%H%M%S).json"

For representative personal files, use a selected real folder, list candidates
with --list-files 30, and create bench_cases.local.json with 10–20 realistic
Persian and English queries. Each relevant_paths list contains exact paths
relative to that root, not guessed filename substrings. Example:

    [{"query":"where is the deployment guide?", "relevant_paths":["project/DEPLOY.md"]}]

Legacy expect labels are supported only for hit rates/MRR; exact labels are
needed for precision, recall and nDCG. Uncovered cases are reported separately
and excluded from quality scoring. A model comparison with different coverage
is not conclusive. Increase max-files or narrow the corpus if labels are absent.
Review relevance labels before using scores as acceptance evidence.

The report measures index build time and size (including SQLite sidecars),
first-query latency after build, median initial/repeat-query latency, hit@1,
hit@5, MRR, precision@5, recall@10 and nDCG@10 (exact labels only), scan coverage,
effective model, actual retrieval modes, and sampled Python/Ollama RSS and CPU.
The BM25-only baseline reuses the first model's disposable index; no live index
is modified. RSS is not total Apple unified/GPU memory; system available memory
is also sampled. CPU 100% is one logical core. No forced cold start or model
unload is performed. Repeat in reverse model order when comparing resource use.
No Groq requests are made by this benchmark. The full Deep Search experience,
including the Groq query planner, requires separate real-HUD acceptance tests.
Do not declare the phase passed until those and representative file/resource
tests have been reviewed.


## Controlled Hybrid Search (local + public web)

When a request explicitly asks to search both local files and the public web,
ELSA runs Deep Search and Web Search as two separate evidence lanes. For example:

- Search my files and the web for Docker migration
- فایل‌های من و اینترنت رو برای Docker migration جست‌وجو کن

The topic is extracted from the user's request and validated before the public
search starts. The local search receives the topic and the selected local root;
the web provider receives only the extracted public topic. Local file contents,
paths, snippets, filenames and index records are not added to the web request
or the web synthesis prompt. The result labels local hits separately from public
sources and retains the local file hits for normal file follow-ups.

A request that contains a local path, credential, key or private identifier is
rejected before either lane runs. If the topic still refers to a private local
resource after extraction, Web Search is skipped. A request that mentions only
local files or only the web does not authorize Hybrid Search.

This phase combines retrieval and preserves provenance; it does not claim that
local documents have been fact-checked against web sources. Content-level
cross-source comparison requires a separate explicit consent step and is not
enabled by this workflow.
