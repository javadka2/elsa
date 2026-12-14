"""Opt-in local OCR for PDF pages lacking usable native text.

External tools: Poppler pdftoppm and Tesseract. No shell, API or source-file writes.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path


class PDFOCRError(RuntimeError):
    """OCR was requested but could not be completed."""


def enabled() -> bool:
    return os.getenv("SEARCH_PDF_OCR", "0").strip().lower() in {"1", "true", "yes", "on"}


def _integer(name: str, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(int(os.getenv(name, str(default))), high))
    except ValueError:
        return default


def _binary(name: str) -> str:
    # Finder/launcher PATH may not include Homebrew on macOS.
    found = shutil.which(name)
    if found:
        return found
    for parent in (Path("/opt/homebrew/bin"), Path("/usr/local/bin")):
        path = parent / name
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    raise PDFOCRError(f"Local PDF OCR needs {name}; install poppler and tesseract.")


class PDFOCR:
    """One bounded OCR session per PDF, initialized only on the first blank page."""

    def __init__(self):
        self.renderer = _binary("pdftoppm")
        self.recognizer = _binary("tesseract")
        self.languages = os.getenv("SEARCH_PDF_OCR_LANGUAGES", "eng+fas").strip()
        if not re.fullmatch(r"[a-zA-Z0-9_]+(?:\+[a-zA-Z0-9_]+)*", self.languages):
            raise PDFOCRError("Invalid SEARCH_PDF_OCR_LANGUAGES; use language codes joined by +.")
        self.max_pages = _integer("SEARCH_PDF_OCR_MAX_PAGES", 20, 1, 200)
        self.deadline = time.monotonic() + _integer("SEARCH_PDF_OCR_TIMEOUT_SECONDS", 120, 10, 600)
        self.pages = 0
        langs = self._run([self.recognizer, "--list-langs"], "language check")
        available = set(langs.splitlines())
        missing = sorted(set(self.languages.split("+")) - available)
        if missing:
            raise PDFOCRError("Missing OCR language data: " + ", ".join(missing) + "; install tesseract-lang.")

    def _run(self, argv: list[str], stage: str) -> str:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise PDFOCRError("PDF OCR time budget exceeded.")
        try:
            result = subprocess.run(
                argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=min(remaining, 45), check=False,
                env={**os.environ, "OMP_THREAD_LIMIT": "2"},
            )
        except subprocess.TimeoutExpired as exc:
            raise PDFOCRError(f"PDF OCR {stage} timed out.") from exc
        except OSError as exc:
            raise PDFOCRError(f"PDF OCR {stage} could not start.") from exc
        if result.returncode:
            raise PDFOCRError(f"PDF OCR {stage} failed (exit {result.returncode}).")
        return result.stdout

    def page_text(self, path: Path, page_number: int) -> str:
        if self.pages >= self.max_pages:
            raise PDFOCRError(
                f"PDF OCR page budget exceeded ({self.max_pages}); raise SEARCH_PDF_OCR_MAX_PAGES if needed."
            )
        self.pages += 1
        # A private temporary directory and a single bounded bitmap per page.
        with tempfile.TemporaryDirectory(prefix="elsa-pdf-ocr-") as tmp:
            prefix = Path(tmp) / "page"
            image = prefix.with_suffix(".png")
            self._run([
                self.renderer, "-f", str(page_number), "-l", str(page_number),
                "-scale-to", "3500", "-gray", "-png", "-singlefile",
                str(path.resolve()), str(prefix),
            ], "render")
            if not image.is_file():
                raise PDFOCRError("PDF OCR render produced no image.")
            return self._run([
                self.recognizer, str(image), "stdout", "-l", self.languages,
                "--psm", "3",
            ], "recognition").strip()
