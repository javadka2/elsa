"""PDF OCR regression tests; --live additionally uses installed local binaries."""
from __future__ import annotations

import argparse
import asyncio
import os
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter
from search import documents, pdf_ocr
from search.documents import extract_text


class Page:
    def __init__(self, text):
        self.text = text

    def extract_text(self):
        return self.text


def test_native_and_mixed():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "arbitrary.pdf"
        path.touch()
        with patch("pypdf.PdfReader") as reader, patch.object(pdf_ocr, "PDFOCR") as backend:
            reader.return_value.pages = [Page("Native page"), Page("  "), Page("Second native page")]
            backend.return_value.page_text.return_value = "recognized scan"
            assert extract_text(path, ocr=False).split() == ["Native", "page", "Second", "native", "page"]
            backend.assert_not_called()
            assert extract_text(path, ocr=True) == "Native page\nrecognized scan\nSecond native page"
            backend.return_value.page_text.assert_called_once_with(path, 2)
            backend.reset_mock()
            reader.return_value.pages = [Page("Native only")]
            assert extract_text(path, ocr=True) == "Native only"
            backend.assert_not_called()
            reader.return_value.pages = [Page("")]
            backend.side_effect = pdf_ocr.PDFOCRError("missing language")
            try:
                extract_text(path, ocr=True)
            except pdf_ocr.PDFOCRError:
                pass
            else:
                raise AssertionError("OCR failures must not be reported as empty success")


def test_budget_and_disabled():
    with patch.dict(os.environ, {"SEARCH_PDF_OCR": "0"}):
        assert not pdf_ocr.enabled()
    with patch.dict(os.environ, {"SEARCH_PDF_OCR": "1", "SEARCH_PDF_OCR_MAX_PAGES": "1",
                                 "SEARCH_PDF_OCR_LANGUAGES": "eng+fas"}):
        assert pdf_ocr.enabled()
        with patch.object(pdf_ocr, "_binary", side_effect=lambda name: name), \
             patch.object(pdf_ocr.PDFOCR, "_run", return_value="eng\nfas\n"):
            session = pdf_ocr.PDFOCR()
            session.pages = 1
            try:
                session.page_text(Path("anything.pdf"), 2)
            except pdf_ocr.PDFOCRError as exc:
                assert "budget" in str(exc)
            else:
                raise AssertionError("OCR page budget ignored")


def test_index_extraction_failure():
    import numpy as np
    import search.semantic as semantic

    class Embedder:
        def __init__(self, model):
            pass

        async def embed(self, texts):
            return [np.array([1.0, 0.0], dtype=np.float32) for _ in texts]

        async def close(self):
            pass

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "files"
        root.mkdir()
        for i in range(6):
            (root / f"scan-{i}.pdf").touch()
        good = root / "plain.txt"
        good.write_text("arbitrary searchable text")
        db = Path(tmp) / "index.sqlite"

        def fake_extract(path, **kwargs):
            if path.suffix == ".pdf":
                raise pdf_ocr.PDFOCRError("test OCR failure")
            return good.read_text()

        with patch.object(semantic, "DB_PATH", db), \
             patch.object(semantic, "OllamaEmbedder", Embedder), \
             patch.object(semantic, "extract_text", fake_extract):
            stats = asyncio.run(semantic.build_index(root=str(root), model="test-model"))
        assert stats["partial"] and stats["indexed_files"] == 1, stats
        assert stats["mode"] == "hybrid", stats
        with sqlite3.connect(db) as conn:
            assert conn.execute("SELECT COUNT(*) FROM semantic_files").fetchone()[0] == 1


def live_test():
    from PIL import Image, ImageDraw, ImageFont
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "raster.pdf"
        image = Image.new("RGB", (1800, 900), "white")
        try:
            font = ImageFont.load_default(size=64)
        except TypeError:
            font = ImageFont.load_default()
            image = Image.new("RGB", (450, 225), "white")
        ImageDraw.Draw(image).text((40, 60), "SEARCHABLE ORCHARD", fill="black", font=font)
        if image.width < 1000:
            image = image.resize((1800, 900))
        image.save(path, "PDF", resolution=150)
        assert not extract_text(path, ocr=False).strip(), "Fixture must contain only an image"
        text = extract_text(path, ocr=True)
        assert "ORCHARD" in text.upper(), repr(text)
        print("PASS: real raster PDF OCR")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    test_native_and_mixed()
    test_budget_and_disabled()
    test_index_extraction_failure()
    print("PDF OCR regression tests passed (3/3)")
    if args.live:
        live_test()
