"""Leak guard: the repository is public, so no tracked file may hold course material.

The forbidden terms name one real course, so they are not written here: they live in
``.leak-terms`` at the repository root, one per line, untracked and gitignored. Without
that file the term check skips. The PDF placement check always runs.
"""

from __future__ import annotations

import subprocess
import unicodedata
from pathlib import Path

import pytest
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
TERMS_FILE = ROOT / ".leak-terms"


def _fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _tracked() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
    ).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def _searchable(path: str) -> str:
    """The path, the raw bytes read as UTF-8 and as Latin-1, and a PDF's extracted text."""
    data = (ROOT / path).read_bytes()
    parts = [path, data.decode("utf-8", errors="ignore"), data.decode("latin-1")]
    if path.lower().endswith(".pdf"):
        # Page text sits in compressed streams that the raw bytes do not show.
        parts += [page.extract_text() or "" for page in PdfReader(ROOT / path).pages]
    return _fold("\n".join(parts))


def test_no_course_material_tracked():
    if not TERMS_FILE.is_file():
        pytest.skip(".leak-terms is absent: no forbidden terms to check (it is never tracked)")
    terms = [line.strip() for line in TERMS_FILE.read_text("utf-8").splitlines() if line.strip()]
    assert terms, ".leak-terms holds no term"

    hits = []
    for path in _tracked():
        text = _searchable(path)
        hits += [f"{path}: {term}" for term in terms if _fold(term) in text]
    assert not hits, "course material is tracked:\n" + "\n".join(hits)


def test_no_pdf_outside_examples():
    stray = [
        p for p in _tracked()
        if p.lower().endswith(".pdf") and not p.startswith("examples/")
    ]
    assert not stray, f"tracked PDFs outside examples/: {stray}"
