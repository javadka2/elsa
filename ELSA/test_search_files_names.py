"""search_files: names with underscores/dashes must match, best match first."""
from __future__ import annotations

import contextlib
import os
import shutil
import uuid
from pathlib import Path

import search.service as svc


@contextlib.contextmanager
def tempdir():
    """A scratch folder inside the real Home: macOS temp folders live under /private/var,
    which search deliberately treats as system noise."""
    folder = Path.home() / f"elsa_names_{uuid.uuid4().hex[:8]}"
    folder.mkdir()
    try:
        yield str(folder)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _make(root: Path, name: str, mtime: float) -> None:
    path = root / name
    path.write_text("x", encoding="utf-8")
    os.utime(path, (mtime, mtime))


def _run(root: Path, query: str) -> list[str]:
    text = svc.search_files(query=query, root=str(root), language="en")
    return [line.split(". ", 1)[1] for line in text.splitlines()[1:]] if "I found" in text else []


def test_separators_and_order_do_not_hide_a_match():
    with tempdir() as temp:
        root = Path(temp)
        _make(root, "Tax_Form_2024.pdf", 1_700_000_000)
        _make(root, "tax-form-notes.txt", 1_700_000_100)
        _make(root, "form_tax.txt", 1_700_000_200)
        _make(root, "holiday.jpg", 1_700_000_300)
        found = _run(root, "tax form")
        assert set(found) == {"Tax_Form_2024.pdf", "tax-form-notes.txt", "form_tax.txt"}, found
        assert "holiday.jpg" not in found


def test_exact_name_outranks_newer_partial_matches():
    with tempdir() as temp:
        root = Path(temp)
        _make(root, "report.pdf", 1_600_000_000)                 # exact, but OLD
        _make(root, "report_final_v2_backup.pdf", 1_700_000_000)  # partial, newer
        found = _run(root, "report")
        assert found[0] == "report.pdf", found


def test_persian_spelling_variants_match():
    with tempdir() as temp:
        root = Path(temp)
        _make(root, "گزارش_فروش_ماهانه.txt", 1_700_000_000)
        assert _run(root, "گزارش فروش") == ["گزارش_فروش_ماهانه.txt"]
        _make(root, "کتاب.txt", 1_700_000_100)
        assert "کتاب.txt" in _run(root, "كتاب")                   # Arabic kaf in the query


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"search_files name matching tests passed ({len(tests)}/{len(tests)})")
