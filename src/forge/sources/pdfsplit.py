"""Page-indexed PDF text extraction and manifest-driven document split."""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader, PdfWriter

from forge.course import SourceDoc, SourceManifest, load_manifest
from forge.sources.notebooks import nb_to_text

HEAD_LINES = 4
# A page needs transcription when its text, header and footer lines aside, has fewer
# than TRANSCRIBE_MAX_CHARS non-blank characters and one embedded image covers at
# least TRANSCRIBE_MIN_IMAGE of the page: a proof pasted as a picture.
TRANSCRIBE_MAX_CHARS = 200
TRANSCRIBE_MIN_IMAGE = 0.40
# A line is a running header or footer when, digits aside, it is on more than half of
# the pages and on at least RUNNING_MIN_PAGES of them.
RUNNING_MIN_PAGES = 3
TRANSCRIPT_HEADING = "[transcribed from the image on this page]"


@dataclass(frozen=True)
class PageInfo:
    """One page of ``forge pages``.

    ``overlay_of`` is the next page's number when this page is an earlier build of it
    (a slide shown again with more on it); ``needs_transcription`` flags a page whose
    content is an image that ``pdftotext`` cannot read. A page that needs transcription
    is never an overlay: its text says nothing of its picture.
    """

    page: int
    path: Path
    head: list[str]
    overlay_of: int | None = None
    needs_transcription: bool = False


def _tool(name: str) -> str:
    exe = shutil.which(name)
    if exe is None:
        raise RuntimeError(f"{name} not found on PATH (install poppler-utils)")
    return exe


def _run(*args: str) -> str:
    return subprocess.run(list(args), capture_output=True, check=True).stdout.decode("utf-8")


def _pdftotext(pdf: Path, first: int, last: int) -> str:
    out = _run(_tool("pdftotext"), "-layout", "-f", str(first), "-l", str(last), str(pdf), "-")
    return out.replace("\f", "")


def page_texts(pdf: Path) -> list[str]:
    """The text of each page of ``pdf`` (``pdftotext -layout``), in order."""
    return [_pdftotext(pdf, page, page) for page in range(1, len(PdfReader(pdf).pages) + 1)]


def _page_areas(pdf: Path, n_pages: int) -> dict[int, float]:
    """Page number -> page area in pt², from ``pdfinfo``."""
    out = _run(_tool("pdfinfo"), "-f", "1", "-l", str(n_pages), str(pdf))
    sizes = re.findall(r"^Page\s+(\d+) size:\s+([\d.]+) x ([\d.]+) pts", out, re.MULTILINE)
    return {int(page): float(w) * float(h) for page, w, h in sizes}


def _largest_images(pdf: Path) -> dict[int, float]:
    """Page number -> area in pt² of its largest drawn image, from ``pdfimages -list``.

    The drawn size is the pixel size over the resolution the page draws it at
    (``x-ppi``, ``y-ppi``). Soft masks and stencils are not pictures and are skipped.
    """
    largest: dict[int, float] = {}
    for row in _run(_tool("pdfimages"), "-list", str(pdf)).splitlines()[2:]:
        # page num type width height color comp bpc enc interp object ID x-ppi y-ppi size
        # ratio, where an inline image prints "[inline]" in place of the two-column ID.
        cols = row.split()
        if len(cols) < 15 or cols[2] != "image":
            continue
        width, height = int(cols[3]), int(cols[4])
        xppi, yppi = float(cols[-4]), float(cols[-3])
        if xppi <= 0 or yppi <= 0:
            continue
        area = (width / xppi * 72) * (height / yppi * 72)
        page = int(cols[0])
        largest[page] = max(largest.get(page, 0.0), area)
    return largest


def _content_lines(texts: list[str]) -> list[list[str]]:
    """Each page's non-empty lines, whitespace collapsed, without running headers and footers."""
    pages = [[" ".join(ln.split()) for ln in text.splitlines() if ln.strip()] for text in texts]

    def key(line: str) -> str:
        return re.sub(r"\d+", "#", line)  # "3 / 40" and "4 / 40" are one footer

    seen = Counter(k for lines in pages for k in {key(ln) for ln in lines})
    running = {k for k, n in seen.items() if n >= RUNNING_MIN_PAGES and n > len(pages) / 2}
    return [[ln for ln in lines if key(ln) not in running] for lines in pages]


def _is_build_of(lines: list[str], following: list[str]) -> bool:
    """``lines`` is an earlier build of ``following``: same first line, every line kept.

    A prefix of ``following`` is the usual case (a ``\\pause`` appends); lines revealed
    in the middle (``\\uncover``) keep the earlier ones too.
    """
    if not lines or not following:
        return False
    return lines[0] == following[0] and set(lines) <= set(following)


def _page_flags(pdf: Path, texts: list[str]) -> list[tuple[int | None, bool]]:
    """``(overlay_of, needs_transcription)`` per page of ``pdf``; see ``PageInfo``."""
    lines = _content_lines(texts)
    areas = _page_areas(pdf, len(texts))
    images = _largest_images(pdf)
    flags: list[tuple[int | None, bool]] = []
    for page, own in enumerate(lines, start=1):
        chars = sum(len("".join(ln.split())) for ln in own)
        covered = images.get(page, 0.0) / areas[page]
        needs = chars < TRANSCRIBE_MAX_CHARS and covered >= TRANSCRIBE_MIN_IMAGE
        # Two picture slides under one title have the same text and different pictures.
        following = lines[page] if page < len(lines) else []
        overlay_of = page + 1 if not needs and _is_build_of(own, following) else None
        flags.append((overlay_of, needs))
    return flags


def pdf_pages(pdf: Path, outdir: Path) -> list[PageInfo]:
    """Write ``pNNN.txt`` per page plus ``index.md`` into ``outdir``.

    An ``index.md`` line is ``pNNN | <first lines>``, followed by ``| overlay_of: pMMM``
    and ``| needs_transcription`` when they apply.
    """
    pdf, outdir = Path(pdf), Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    texts = page_texts(pdf)
    infos: list[PageInfo] = []
    flags = _page_flags(pdf, texts)
    for page, (text, (overlay_of, needs)) in enumerate(zip(texts, flags), start=1):
        path = outdir / f"p{page:03d}.txt"
        path.write_text(text, encoding="utf-8")
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        infos.append(
            PageInfo(
                page=page,
                path=path,
                head=lines[:HEAD_LINES],
                overlay_of=overlay_of,
                needs_transcription=needs,
            )
        )
    (outdir / "index.md").write_text("".join(_index_line(i) for i in infos), encoding="utf-8")
    return infos


def _index_line(info: PageInfo) -> str:
    line = f"p{info.page:03d} | {' / '.join(info.head)}"
    if info.overlay_of is not None:
        line += f" | overlay_of: p{info.overlay_of:03d}"
    if info.needs_transcription:
        line += " | needs_transcription"
    return line + "\n"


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


def _slides_text(course_dir: Path, doc_id: str, pdf: Path, first: int, last: int) -> str:
    """A deck's text: each kept page under ``--- page N ---``, overlay builds left out.

    A page that is an earlier build of the next one is dropped, the next page repeating
    it, unless that next page is outside the doc's range. When ``sources/transcripts/<doc_id>/pNNN.tex`` exists, it follows the page's
    own text under ``TRANSCRIPT_HEADING``.
    """
    texts = page_texts(pdf)
    flags = _page_flags(pdf, texts)
    transcripts = course_dir / "sources" / "transcripts" / doc_id
    blocks: list[str] = []
    for page in range(first, last + 1):
        overlay_of, _ = flags[page - 1]
        if overlay_of is not None and overlay_of <= last:
            continue
        parts = [f"--- page {page} ---"]
        if texts[page - 1].strip():
            parts.append(texts[page - 1].rstrip())
        transcript = transcripts / f"p{page:03d}.tex"
        if transcript.is_file():
            parts += [TRANSCRIPT_HEADING, transcript.read_text(encoding="utf-8").rstrip()]
        blocks.append("\n".join(parts) + "\n")
    return "\n".join(blocks)


def split(manifest: SourceManifest) -> list[Path]:
    """Write ``sources/docs/<id>.txt`` per doc, and ``refcard.pdf`` for a refcard.

    A ``slides`` doc is written page by page (see ``_slides_text``). Only files under
    ``sources/docs/`` and ``refcard.pdf`` are written. Returns the written paths.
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
            if doc.kind == "slides":
                text = _slides_text(manifest.course_dir, doc.id, pdf, first, last)
            else:
                text = _pdftotext(pdf, first, last)
            target.write_text(text, encoding="utf-8")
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
