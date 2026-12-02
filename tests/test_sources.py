import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from pypdf import PdfReader

from forge.cli import main
from forge.course import SourceDoc, SourceManifest, load_manifest
from forge.sources.notebooks import nb_to_text
from forge.sources.pdfsplit import pdf_pages, split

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
