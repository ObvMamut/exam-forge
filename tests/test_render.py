import shutil
import subprocess
from datetime import date
from pathlib import Path

import matplotlib
import pytest
import yaml

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages
from pypdf import PdfReader

from forge.cli import main
from forge.course import check_course, load_course
from forge.exam.render import RenderError, academic_year, build_tex, render_exam

FIXTURES = Path(__file__).parent / "fixtures"

needs_latex = pytest.mark.skipif(
    shutil.which("latexmk") is None
    or shutil.which("xelatex") is None
    or shutil.which("pdftotext") is None,
    reason="needs latexmk, xelatex and pdftotext",
)


@pytest.fixture
def course_dir(tmp_path: Path) -> Path:
    dest = tmp_path / "course"
    shutil.copytree(FIXTURES / "course_min", dest)
    return dest


@pytest.fixture
def course(course_dir):
    return load_course(course_dir)


@pytest.fixture
def exam(tmp_path: Path) -> Path:
    dest = tmp_path / "exam"
    shutil.copytree(FIXTURES / "exam_ok", dest)
    return dest


def pdf_text(path: Path) -> str:
    return subprocess.run(
        ["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True
    ).stdout


def flat(text: str) -> str:
    """Collapse whitespace, so layout line breaks do not matter."""
    return " ".join(text.split())


def edit_spec(exam_dir: Path, change) -> None:
    path = exam_dir / "spec.yaml"
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(spec)
    path.write_text(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False), encoding="utf-8")


def edit_course(course_dir: Path, change) -> None:
    path = course_dir / "course.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def fake_refcard(path: Path, pages: int = 2) -> None:
    """A card made by matplotlib: xdvipdfmx rejects the bare pages pypdf can write."""
    with PdfPages(path) as pdf:
        for i in range(pages):
            fig = plt.figure(figsize=(8.27, 11.69))
            fig.text(0.5, 0.5, f"fake card page {i + 1}")
            pdf.savefig(fig)
            plt.close(fig)


def test_academic_year_starts_in_september():
    assert academic_year(date(2026, 12, 2)) == "2026-2027"
    assert academic_year(date(2027, 2, 1)) == "2026-2027"
    assert academic_year(date(2026, 8, 31)) == "2025-2026"
    assert academic_year(date(2026, 9, 1)) == "2026-2027"


@needs_latex
def test_render_sujet_compiles(exam, course):
    out = render_exam(exam, course, "sujet", today=date(2026, 12, 2))
    assert out == exam / "sujet.pdf" and out.is_file()
    text = flat(pdf_text(out))
    assert "Exercice 1" in text
    assert "Question 1.1 (1 pt.)" in text
    assert "Code 1.2" in text
    assert "Exercice 2" in text and "Question 2.1 (10 pt.)" in text
    assert "TEST101 - Statistique de base" in text
    assert "Année 2026-2027" in text
    assert "Examen final" in text
    assert "Durée : 2h" in text
    assert "Ce sujet comporte" in text
    assert "Calculatrice autorisée" in text
    assert "Numéro d" not in text  # no id_line configured
    # solutions never leak into the blank paper
    assert "En divisant par" not in text and "Diviser par" not in text
    assert "Oublier les étiquettes" not in text
    assert "TEST101 ch1" not in text


@needs_latex
def test_render_corrige_has_solution_ref_trap(exam, course):
    out = render_exam(exam, course, "corrige")
    assert out == exam / "corrige.pdf"
    text = flat(pdf_text(out))
    assert "Solution" in text
    assert "en divisant par" in text
    assert "Référence : TEST101 ch1" in text
    assert "⚠ Diviser par n au lieu de n − 1." in text or "(!) Diviser par n au lieu de n − 1." in text
    assert "Oublier les étiquettes d’axes" in text
    assert "def centrer(x):" in text  # the Code item's code listing
    assert "Corrigé" in text


def test_answer_space_only_in_the_blank_paper(exam, course):
    sujet, corrige = (build_tex(exam, course, w) for w in ("sujet", "corrige"))
    for cm in (3, 10, 6):  # fixture items use spaces S, L and M
        assert rf"\vspace{{{cm}cm}}" in sujet
        assert rf"\vspace{{{cm}cm}}" not in corrige
    assert "Solution" not in sujet and r"\begin{solutionbox}" in corrige


@needs_latex
def test_refcard_appended(exam, course_dir):
    fake_refcard(course_dir / "refcard.pdf", pages=2)
    course = load_course(course_dir)
    plain = render_exam(exam, load_course(FIXTURES / "course_min"), "sujet")
    body_pages = len(PdfReader(plain).pages)
    out = render_exam(exam, course, "sujet")
    assert len(PdfReader(out).pages) == body_pages + 2
    assert f"Ce sujet comporte {body_pages} pages." in flat(pdf_text(out))
    corrige = render_exam(exam, course, "corrige")
    assert len(PdfReader(corrige).pages) >= 3


@needs_latex
def test_render_special_chars(exam, course):
    def change(spec):
        spec["exercises"][1]["body"].insert(
            0, {"kind": "text", "body": "Taux : 50\\% — coût 5\\,€, 30 °C, l’été"}
        )
        spec["exercises"][1]["body"].insert(
            1, {"kind": "text", "body": "Variable << v.name | tex >>."}
        )

    edit_spec(exam, change)
    # a data string rendered through | tex: write a build that returns it
    code = (exam / "exam.py").read_text(encoding="utf-8")
    (exam / "exam.py").write_text(
        code.replace('"n": n,', '"n": n,\n        "name": "d_x & #",'), encoding="utf-8"
    )
    out = render_exam(exam, course, "sujet")
    text = flat(pdf_text(out))
    assert "Taux : 50% — coût 5 €, 30 °C, l’été" in text
    assert "Variable d_x & #." in text


@needs_latex
def test_render_error_surfaces_log(exam, course):
    def change(spec):
        spec["exercises"][1]["body"].insert(0, {"kind": "text", "body": "\\nosuchcommand"})

    edit_spec(exam, change)
    with pytest.raises(RenderError) as err:
        render_exam(exam, course, "sujet")
    assert "Undefined control sequence" in str(err.value)
    assert not (exam / "sujet.pdf").exists()


def test_year_label_uses_injected_today(exam, course):
    tex = build_tex(exam, course, "sujet", today=date(2027, 3, 4))
    assert "Année 2026-2027" in tex
    tex = build_tex(exam, course, "sujet", today=date(2027, 10, 4))
    assert "Année 2027-2028" in tex


@needs_latex
def test_id_line_renders_box_when_configured(exam, course_dir):
    edit_course(
        course_dir,
        lambda d: d["formats"]["final"]["header"].update({"id_line": "Numéro d’anonymat :"}),
    )
    out = render_exam(exam, load_course(course_dir), "sujet")
    assert "Numéro d’anonymat :" in flat(pdf_text(out))


@needs_latex
def test_english_labels_from_course_yaml(exam, course_dir):
    edit_course(
        course_dir,
        lambda d: d.update(
            language="en",
            labels={
                "question": "Question",
                "code": "Code",
                "exercise": "Exercise",
                "points": "pts",
                "solution": "Solution",
                "reference": "Reference",
                "pages_line": "This paper has {n} pages.",
                "duration_line": "Duration: {d}",
            },
        ),
    )
    course = load_course(course_dir)
    sujet = flat(pdf_text(render_exam(exam, course, "sujet")))
    assert "Question 1.1 (1 pts)" in sujet
    assert "Exercise 1" in sujet
    assert "Duration: 2h" in sujet
    assert "pages." in sujet and "This paper has" in sujet
    assert "Ce sujet comporte" not in sujet
    corrige = flat(pdf_text(render_exam(exam, course, "corrige")))
    assert "Reference : TEST101 ch1" in corrige or "Reference: TEST101 ch1" in corrige


def test_unknown_label_key_is_a_course_error(course_dir):
    edit_course(course_dir, lambda d: d.update(labels={"questoin": "Q"}))
    errors = check_course(load_course(course_dir))
    assert any("questoin" in e for e in errors)


def test_unknown_kind_is_a_render_error(exam, course):
    edit_spec(exam, lambda s: s.update(kind="oral"))
    with pytest.raises(RenderError, match="oral"):
        render_exam(exam, course, "sujet")


@needs_latex
def test_cli_render_writes_both(exam, course_dir):
    assert main(["render", str(exam), "--course", str(course_dir)]) == 0
    assert (exam / "sujet.pdf").is_file() and (exam / "corrige.pdf").is_file()


@needs_latex
def test_cli_render_reports_failure(exam, course_dir, capsys):
    edit_spec(exam, lambda s: s["exercises"][1]["body"].insert(0, {"kind": "text", "body": "\\nope"}))
    assert main(["render", str(exam), "--course", str(course_dir)]) == 1
    assert "Undefined control sequence" in capsys.readouterr().err
