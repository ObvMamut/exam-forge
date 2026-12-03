import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
import yaml
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from pypdf import PdfReader

from forge.cli import main
from forge.course import SourceDoc, SourceManifest, load_manifest
from forge.sources.notebooks import nb_to_text
from forge.sources.pdfsplit import TRANSCRIPT_HEADING, pdf_pages, split

FIXTURES = Path(__file__).parent / "fixtures"

needs_tools = pytest.mark.skipif(
    shutil.which("xelatex") is None or shutil.which("pdftotext") is None,
    reason="xelatex and pdftotext are required",
)


@pytest.fixture(scope="session")
def annales_pdf(tmp_path_factory) -> Path:
    if shutil.which("xelatex") is None:
        pytest.skip("xelatex is not installed")
    build = tmp_path_factory.mktemp("annales")
    shutil.copy(FIXTURES / "mini-annales.tex", build / "mini-annales.tex")
    subprocess.run(
        ["xelatex", "-interaction=nonstopmode", "-halt-on-error", "mini-annales.tex"],
        cwd=build,
        check=True,
        capture_output=True,
    )
    return build / "mini-annales.pdf"


def _course(tmp_path: Path, pdf: Path, docs: list[dict]) -> Path:
    course = tmp_path / "course"
    (course / "sources").mkdir(parents=True)
    shutil.copy(pdf, course / "sources" / "annales.pdf")
    (course / "sources" / "manifest.yaml").write_text(
        yaml.safe_dump({"docs": docs}), encoding="utf-8"
    )
    return course


@needs_tools
def test_pdf_pages_count_and_index(annales_pdf, tmp_path):
    out = tmp_path / "pages"
    infos = pdf_pages(annales_pdf, out)
    assert [i.page for i in infos] == [1, 2, 3]
    assert (out / "p001.txt").is_file()
    assert any("Évaluation finale" in line for line in infos[0].head)
    lines = (out / "index.md").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3
    assert lines[0].startswith("p001 | ")
    assert " / " in lines[0]


@needs_tools
def test_split_writes_docs_and_refcard(annales_pdf, tmp_path):
    course = _course(
        tmp_path,
        annales_pdf,
        [
            {"id": "sujet", "kind": "exam_subject", "pdf": "sources/annales.pdf", "pages": [1, 1]},
            {"id": "corrige", "kind": "exam_correction", "pdf": "sources/annales.pdf", "pages": [2, 2]},
            {"id": "fiche", "kind": "refcard", "pdf": "sources/annales.pdf", "pages": [3, 3]},
        ],
    )
    manifest = load_manifest(course)
    assert manifest.course_dir == course
    assert manifest.docs[0].pages == (1, 1)
    written = split(manifest)
    docs_dir = course / "sources" / "docs"
    for doc_id in ("sujet", "corrige", "fiche"):
        assert (docs_dir / f"{doc_id}.txt").is_file()
    assert "Évaluation finale" in (docs_dir / "sujet.txt").read_text(encoding="utf-8")
    assert "Corrigé" in (docs_dir / "corrige.txt").read_text(encoding="utf-8")
    assert "Évaluation finale" not in (docs_dir / "fiche.txt").read_text(encoding="utf-8")
    assert len(PdfReader(course / "refcard.pdf").pages) == 1
    assert course / "refcard.pdf" in written


@needs_tools
def test_split_rejects_overlapping_page_ranges(annales_pdf, tmp_path):
    course = _course(
        tmp_path,
        annales_pdf,
        [
            {"id": "a", "kind": "exam_subject", "pdf": "sources/annales.pdf", "pages": [1, 2]},
            {"id": "b", "kind": "exam_correction", "pdf": "sources/annales.pdf", "pages": [2, 3]},
        ],
    )
    with pytest.raises(ValueError, match=r"a.*b|b.*a"):
        split(load_manifest(course))
    assert not (course / "sources" / "docs").exists()


@needs_tools
def test_split_rejects_page_beyond_pdf(annales_pdf, tmp_path):
    course = _course(
        tmp_path,
        annales_pdf,
        [{"id": "a", "kind": "chapter", "pdf": "sources/annales.pdf", "pages": [2, 9]}],
    )
    with pytest.raises(ValueError, match="a"):
        split(load_manifest(course))


def test_split_notebook_doc(tmp_path):
    course = tmp_path / "course"
    (course / "sources").mkdir(parents=True)
    shutil.copy(FIXTURES / "mini.ipynb", course / "sources" / "tp1.ipynb")
    (course / "sources" / "manifest.yaml").write_text(
        yaml.safe_dump({"docs": [{"id": "tp1", "kind": "lab", "notebook": "sources/tp1.ipynb"}]}),
        encoding="utf-8",
    )
    split(load_manifest(course))
    text = (course / "sources" / "docs" / "tp1.txt").read_text(encoding="utf-8")
    assert "```python" in text
    assert "SECRET_OUTPUT" in text  # appears in the source line, not as an output


def test_source_doc_requires_a_source():
    with pytest.raises(ValueError):
        SourceDoc(id="x", kind="other")
    with pytest.raises(ValueError):
        SourceDoc(id="x", kind="chapter", pdf=Path("a.pdf"), pages=(3, 1))


def test_manifest_rejects_duplicate_ids(tmp_path):
    docs = [
        SourceDoc(id="x", kind="other", notebook=Path("a.ipynb")),
        SourceDoc(id="x", kind="other", notebook=Path("b.ipynb")),
    ]
    with pytest.raises(ValueError, match="x"):
        SourceManifest(course_dir=tmp_path, docs=docs)


def test_nb_to_text_drops_outputs():
    text = nb_to_text(FIXTURES / "mini.ipynb")
    assert "# TP 1 : Statistique de base" in text
    assert "```python\nimport numpy as np\nprint(\"SECRET_OUTPUT\")\n```" in text
    assert text.count("SECRET_OUTPUT") == 1  # only the source line, never the output
    assert "Conclusion." in text
    assert "\n\n" in text


@needs_tools
def test_cli_pages_split_nb2txt(annales_pdf, tmp_path, capsys):
    out = tmp_path / "pages"
    assert main(["pages", str(annales_pdf), str(out)]) == 0
    assert (out / "index.md").is_file()

    course = _course(
        tmp_path,
        annales_pdf,
        [{"id": "sujet", "kind": "exam_subject", "pdf": "sources/annales.pdf", "pages": [1, 1]}],
    )
    assert main(["split", str(course)]) == 0
    assert (course / "sources" / "docs" / "sujet.txt").is_file()

    target = tmp_path / "nb.txt"
    assert main(["nb2txt", str(FIXTURES / "mini.ipynb"), "-o", str(target)]) == 0
    assert "```python" in target.read_text(encoding="utf-8")
    capsys.readouterr()
    assert main(["nb2txt", str(FIXTURES / "mini.ipynb")]) == 0
    assert "Conclusion." in capsys.readouterr().out


# --- slide decks -----------------------------------------------------------------

needs_poppler = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("pdftotext", "pdfinfo", "pdfimages")),
    reason="pdftotext, pdfinfo and pdfimages are required",
)

FOOTER = "STAT101 - Basic Statistics"


def _deck(
    path: Path, pages: list[list[str]], images: dict[int, float] | None = None, numbered: bool = True
) -> Path:
    """A slide-sized PDF: each page's lines from the top and a footer, numbered by default.

    ``images`` maps a page number to the share of the page height filled by a picture
    as wide as 90 % of the page, under the lines (an image page "with a caption"). Each
    page's picture is different.
    """
    images = images or {}
    with PdfPages(path) as pdf:
        for n, lines in enumerate(pages, start=1):
            fig = Figure(figsize=(5.04, 3.78))
            if n in images:
                ax = fig.add_axes((0.05, 0.06, 0.9, images[n]))
                ax.axis("off")
                ax.imshow(np.random.default_rng(n).random((60, 80)), aspect="auto")
            for i, line in enumerate(lines):
                fig.text(0.05, 0.92 - 0.07 * i, line, fontsize=7)
            fig.text(0.05, 0.01, f"{FOOTER}   {n} / {len(pages)}" if numbered else FOOTER, fontsize=6)
            pdf.savefig(fig)
    return path


DEFINITION = "The mean of x1, ..., xn is their sum divided by n."
EXAMPLE = "Example: the mean of 2, 4 and 9 is 5."
CAPTION = "Proof: the sample variance is unbiased"


@pytest.fixture
def deck(tmp_path: Path) -> Path:
    """Page 1 is an earlier build of page 2; page 4 is one big image with a caption."""
    return _deck(
        tmp_path / "deck.pdf",
        [
            ["Sample mean", DEFINITION],
            ["Sample mean", DEFINITION, EXAMPLE],
            ["Sample variance", "Divide the squared deviations by n - 1."],
            [CAPTION],
        ],
        images={4: 0.6},
    )


@needs_poppler
def test_pages_flags_overlays_and_image_pages(deck, tmp_path):
    out = tmp_path / "pages"
    infos = pdf_pages(deck, out)
    assert [(i.page, i.overlay_of, i.needs_transcription) for i in infos] == [
        (1, 2, False),
        (2, None, False),
        (3, None, False),
        (4, None, True),
    ]
    lines = (out / "index.md").read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("p001 | Sample mean / ") and lines[0].endswith(" | overlay_of: p002")
    assert lines[3].startswith(f"p004 | {CAPTION} / ") and lines[3].endswith(" | needs_transcription")
    assert "overlay_of" not in lines[1] + lines[2] and "needs_transcription" not in lines[2]


@needs_poppler
def test_pages_overlay_and_transcription_boundaries(tmp_path):
    filler = "Each residual is y minus its fitted value"  # 34 characters besides spaces
    infos = pdf_pages(
        _deck(
            tmp_path / "deck.pdf",
            [
                ["Least squares", "Step 2: solve for the slope."],  # revealed in the middle
                ["Least squares", "Step 1: centre x and y.", "Step 2: solve for the slope."],
                ["Residuals", "A residual is y minus its fitted value."],  # same title, not kept
                ["Residuals", "Residuals sum to zero."],
                [*[filler] * 5, "x" * 29],  # 199 characters
                [*[filler] * 5, "x" * 30],  # 200 characters
                ["A residual plot"],  # an image covering 27 % of the page
            ],
            images={5: 0.5, 6: 0.5, 7: 0.3},
        ),
        tmp_path / "pages",
    )
    assert [i.overlay_of for i in infos] == [2, None, None, None, None, None, None]
    # The footer (26 more characters) is left out of the count.
    assert [i.needs_transcription for i in infos] == [False] * 4 + [True, False, False]


@needs_poppler
def test_picture_pages_with_the_same_text_are_never_overlays(tmp_path):
    """A proof over two picture slides under one title: same text, different pictures."""
    pdf = _deck(tmp_path / "deck.pdf", [[CAPTION], [CAPTION]], images={1: 0.6, 2: 0.6}, numbered=False)
    infos = pdf_pages(pdf, tmp_path / "pages")
    assert infos[0].path.read_text(encoding="utf-8") == infos[1].path.read_text(encoding="utf-8")
    assert [(i.overlay_of, i.needs_transcription) for i in infos] == [(None, True), (None, True)]

    course = _slides_course(tmp_path, pdf)
    _transcript(course, 1, "first half of the proof\n")
    _transcript(course, 2, "second half of the proof\n")
    split(load_manifest(course))
    text = (course / "sources" / "docs" / "deck01.txt").read_text(encoding="utf-8")
    assert [ln for ln in text.splitlines() if ln.startswith("--- page ")] == [
        "--- page 1 ---",
        "--- page 2 ---",
    ]
    assert text.count(TRANSCRIPT_HEADING) == 2
    assert text.index("first half") < text.index("--- page 2 ---") < text.index("second half")


def _slides_course(tmp_path: Path, pdf: Path, kind: str = "slides", pages: list[int] | None = None) -> Path:
    course = tmp_path / "course"
    (course / "sources").mkdir(parents=True)
    doc = {"id": "deck01", "kind": kind, "pdf": str(pdf), "meta": {"chapter": 1}}
    if pages is not None:
        doc["pages"] = pages
    (course / "sources" / "manifest.yaml").write_text(
        yaml.safe_dump({"docs": [doc]}), encoding="utf-8"
    )
    return course


def _transcript(course: Path, page: int, text: str) -> None:
    path = course / "sources" / "transcripts" / "deck01" / f"p{page:03d}.tex"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@needs_poppler
def test_split_slides_skips_overlay_pages(deck, tmp_path):
    course = _slides_course(tmp_path, deck)
    split(load_manifest(course))
    text = (course / "sources" / "docs" / "deck01.txt").read_text(encoding="utf-8")
    assert "--- page 1 ---" not in text
    assert text.count(DEFINITION) == 1 and text.count(EXAMPLE) == 1


@needs_poppler
def test_split_slides_marks_each_kept_page(deck, tmp_path):
    course = _slides_course(tmp_path, deck)
    split(load_manifest(course))
    lines = (course / "sources" / "docs" / "deck01.txt").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "--- page 2 ---" and lines[1] == "Sample mean"
    assert [ln for ln in lines if ln.startswith("--- page ")] == [
        "--- page 2 ---",
        "--- page 3 ---",
        "--- page 4 ---",
    ]
    assert lines[lines.index("--- page 3 ---") + 1] == "Sample variance"


@needs_poppler
def test_split_slides_appends_transcripts(deck, tmp_path):
    course = _slides_course(tmp_path, deck)
    proof = "\\begin{align*}\nE[S^2] &= \\sigma^2\n\\end{align*}\n"
    _transcript(course, 4, proof)
    _transcript(course, 1, "an overlay page: never read\n")
    split(load_manifest(course))
    text = (course / "sources" / "docs" / "deck01.txt").read_text(encoding="utf-8")
    page4 = text[text.index("--- page 4 ---") :]
    assert page4.index(CAPTION) < page4.index(TRANSCRIPT_HEADING)
    assert page4.endswith(f"{TRANSCRIPT_HEADING}\n{proof}")
    assert text.count(TRANSCRIPT_HEADING) == 1
    assert "never read" not in text


@needs_poppler
def test_split_slides_keeps_an_overlay_whose_next_page_is_outside_the_doc(deck, tmp_path):
    course = _slides_course(tmp_path, deck, pages=[1, 1])
    split(load_manifest(course))
    text = (course / "sources" / "docs" / "deck01.txt").read_text(encoding="utf-8")
    assert text.startswith("--- page 1 ---\nSample mean\n") and DEFINITION in text


@needs_poppler
def test_split_other_kinds_unchanged(deck, tmp_path):
    course = _slides_course(tmp_path, deck, kind="chapter")
    _transcript(course, 4, "not for a chapter doc\n")
    split(load_manifest(course))
    text = (course / "sources" / "docs" / "deck01.txt").read_text(encoding="utf-8")
    plain = subprocess.run(
        ["pdftotext", "-layout", str(deck), "-"], capture_output=True, check=True
    ).stdout.decode("utf-8")
    assert text == plain.replace("\f", "")
    assert text.count(DEFINITION) == 2 and "--- page" not in text
