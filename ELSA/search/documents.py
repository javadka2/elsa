from __future__ import annotations

import json
import subprocess
from pathlib import Path

from search.common import TEXT_EXTENSIONS
from search import pdf_ocr

MAX_DEFAULT_BYTES = 8 * 1024 * 1024


def _read_text(path: Path, max_chars: int) -> str:
    text = path.read_text(encoding="utf-8", errors="ignore")
    return text[:max_chars]


def _read_ipynb(path: Path, max_chars: int) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        parts: list[str] = []
        for cell in data.get("cells", []):
            source = cell.get("source", [])
            if isinstance(source, list):
                parts.append("".join(source))
            elif isinstance(source, str):
                parts.append(source)
        return "\n\n".join(parts)[:max_chars]
    except Exception:
        return _read_text(path, max_chars)


def _read_pdf(path: Path, max_chars: int, *, ocr: bool = False) -> str:
    try:
        from pypdf import PdfReader
    except Exception as exc:
        raise RuntimeError("PDF support needs `pypdf` (`python3 -m pip install pypdf`).") from exc

    reader = PdfReader(str(path))
    parts: list[str] = []
    total = 0
    session = None
    for number, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        # Never OCR pages already containing native text. Mixed documents
        # retain native text while scanned pages can contribute OCR text.
        if ocr and not text.strip():
            if session is None:
                session = pdf_ocr.PDFOCR()
            text = session.page_text(path, number)
        parts.append(text)
        total += len(text)
        if total >= max_chars:
            break
    return "\n".join(parts)[:max_chars]


def _read_docx(path: Path, max_chars: int) -> str:
    try:
        from docx import Document
    except Exception as exc:
        raise RuntimeError("DOCX support needs `python-docx`.") from exc

    doc = Document(str(path))
    chunks: list[str] = []
    for paragraph in doc.paragraphs:
        if paragraph.text:
            chunks.append(paragraph.text)
        if sum(map(len, chunks)) >= max_chars:
            break
    return "\n".join(chunks)[:max_chars]


def _read_xlsx(path: Path, max_chars: int) -> str:
    try:
        from openpyxl import load_workbook
    except Exception as exc:
        raise RuntimeError("XLSX support needs `openpyxl`.") from exc

    wb = load_workbook(filename=str(path), read_only=True, data_only=True)
    parts: list[str] = []
    total = 0
    try:
        for sheet in wb.worksheets:
            parts.append(f"[Sheet: {sheet.title}]")
            for row in sheet.iter_rows(values_only=True):
                line = "\t".join("" if value is None else str(value) for value in row)
                if line.strip():
                    parts.append(line)
                    total += len(line)
                if total >= max_chars:
                    return "\n".join(parts)[:max_chars]
    finally:
        wb.close()
    return "\n".join(parts)[:max_chars]


def _read_pptx(path: Path, max_chars: int) -> str:
    try:
        from pptx import Presentation
    except Exception as exc:
        raise RuntimeError("PPTX support needs `python-pptx`.") from exc

    deck = Presentation(str(path))
    parts: list[str] = []
    total = 0
    for index, slide in enumerate(deck.slides, start=1):
        parts.append(f"[Slide {index}]")
        for shape in slide.shapes:
            text = getattr(shape, "text", "")
            if text:
                parts.append(text)
                total += len(text)
            if total >= max_chars:
                return "\n".join(parts)[:max_chars]
    return "\n".join(parts)[:max_chars]


def _read_rtf(path: Path, max_chars: int) -> str:
    try:
        result = subprocess.run(
            ["/usr/bin/textutil", "-convert", "txt", "-stdout", str(path)],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if result.returncode == 0:
            return result.stdout[:max_chars]
    except Exception:
        pass
    return ""


def extract_text(path: Path, *, max_chars: int = 120_000, max_bytes: int = MAX_DEFAULT_BYTES, ocr: bool | None = None) -> str:
    try:
        if path.stat().st_size > max_bytes and path.suffix.lower() not in {".pdf", ".docx", ".xlsx", ".pptx"}:
            return ""
    except OSError:
        return ""

    suffix = path.suffix.lower()
    if path.name == "Dockerfile" or path.name == "Makefile":
        return _read_text(path, max_chars)
    if suffix == ".ipynb":
        return _read_ipynb(path, max_chars)
    if suffix in TEXT_EXTENSIONS:
        return _read_text(path, max_chars)
    if suffix == ".pdf":
        return _read_pdf(path, max_chars, ocr=pdf_ocr.enabled() if ocr is None else ocr)
    if suffix == ".docx":
        return _read_docx(path, max_chars)
    if suffix == ".xlsx":
        return _read_xlsx(path, max_chars)
    if suffix == ".pptx":
        return _read_pptx(path, max_chars)
    if suffix == ".rtf":
        return _read_rtf(path, max_chars)
    return ""
