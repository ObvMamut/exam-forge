"""Page-indexed PDF text extraction and manifest-driven document split."""

from __future__ import annotations

import argparse
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader, PdfWriter

from forge.course import SourceDoc, SourceManifest, load_manifest
from forge.sources.notebooks import nb_to_text

HEAD_LINES = 4


@dataclass(frozen=True)
class PageInfo:
    page: int
    path: Path
    head: list[str]


def _pdftotext(pdf: Path, first: int, last: int) -> str:
    exe = shutil.which("pdftotext")
    if exe is None:
        raise RuntimeError("pdftotext not found on PATH (install poppler-utils)")
    proc = subprocess.run(
        [exe, "-layout", "-f", str(first), "-l", str(last), str(pdf), "-"],
        capture_output=True,
        check=True,
    )
    return proc.stdout.decode("utf-8").replace("\f", "")


def pdf_pages(pdf: Path, outdir: Path) -> list[PageInfo]:
    """Write ``pNNN.txt`` per page plus ``index.md`` into ``outdir``."""
    pdf, outdir = Path(pdf), Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    infos: list[PageInfo] = []
    for page in range(1, len(PdfReader(pdf).pages) + 1):
        text = _pdftotext(pdf, page, page)
        path = outdir / f"p{page:03d}.txt"
        path.write_text(text, encoding="utf-8")
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        infos.append(PageInfo(page=page, path=path, head=lines[:HEAD_LINES]))
    (outdir / "index.md").write_text(
        "".join(f"p{i.page:03d} | {' / '.join(i.head)}\n" for i in infos),
        encoding="utf-8",
    )
    return infos


def _span(doc: SourceDoc, n_pages: int) -> tuple[int, int]:
    first, last = doc.pages if doc.pages is not None else (1, n_pages)
    if last > n_pages:
        raise ValueError(
            f"doc {doc.id!r}: pages {first}-{last} exceed the {n_pages} pages of {doc.pdf}"
        )
    return first, last


def _plan(manifest: SourceManifest) -> dict[str, tuple[int, int]]:
    """Validate every PDF doc up front; return each doc's resolved page span."""
    spans: dict[str, tuple[int, int]] = {}
    by_pdf: dict[Path, list[SourceDoc]] = {}
    counts: dict[Path, int] = {}
    for doc in manifest.docs:
        if doc.pdf is None:
            continue
        pdf = manifest.course_dir / doc.pdf
        if pdf not in counts:
            counts[pdf] = len(PdfReader(pdf).pages)
        spans[doc.id] = _span(doc, counts[pdf])
        by_pdf.setdefault(pdf, []).append(doc)
    for docs in by_pdf.values():
        for i, a in enumerate(docs):
            for b in docs[i + 1 :]:
                (a1, a2), (b1, b2) = spans[a.id], spans[b.id]
                if a1 <= b2 and b1 <= a2:
                    raise ValueError(
                        f"docs {a.id!r} (pages {a1}-{a2}) and {b.id!r} "
                        f"(pages {b1}-{b2}) overlap in {a.pdf}"
                    )
    refcards = [d.id for d in manifest.docs if d.kind == "refcard" and d.pdf is not None]
    if len(refcards) > 1:
        raise ValueError(f"at most one refcard doc is allowed, got {refcards}")
    return spans


def split(manifest: SourceManifest) -> list[Path]:
    """Write ``sources/docs/<id>.txt`` per doc, and ``refcard.pdf`` for a refcard.

    Only files under ``sources/docs/`` and ``refcard.pdf`` are written. Returns
    the written paths.
    """
    spans = _plan(manifest)
    docs_dir = manifest.course_dir / "sources" / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for doc in manifest.docs:
        target = docs_dir / f"{doc.id}.txt"
        if doc.pdf is not None:
            pdf = manifest.course_dir / doc.pdf
            first, last = spans[doc.id]
            target.write_text(_pdftotext(pdf, first, last), encoding="utf-8")
            if doc.kind == "refcard":
                writer = PdfWriter()
                reader = PdfReader(pdf)
                for index in range(first - 1, last):
                    writer.add_page(reader.pages[index])
                refcard = manifest.course_dir / "refcard.pdf"
                with refcard.open("wb") as fh:
                    writer.write(fh)
                written.append(refcard)
        else:
            assert doc.notebook is not None
            target.write_text(nb_to_text(manifest.course_dir / doc.notebook), encoding="utf-8")
        written.append(target)
    return written


def _cmd_pages(args: argparse.Namespace) -> int:
    infos = pdf_pages(args.pdf, args.outdir)
    print(f"{len(infos)} pages written to {args.outdir}")
    return 0


def _cmd_split(args: argparse.Namespace) -> int:
    written = split(load_manifest(args.course_dir))
    for path in written:
        print(path)
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("pages", help="extract a PDF page by page with an index")
    p.add_argument("pdf", type=Path)
    p.add_argument("outdir", type=Path)
    p.set_defaults(func=_cmd_pages)

    p = sub.add_parser("split", help="split course sources per sources/manifest.yaml")
    p.add_argument("course_dir", type=Path)
    p.set_defaults(func=_cmd_split)
