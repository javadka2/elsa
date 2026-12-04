# ELSA Deep Search v2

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
ollama pull nomic-embed-text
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

Scanned-image PDFs are not OCR'd yet. Text PDFs are searchable. OCR can be added later as a dedicated extension if needed.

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
