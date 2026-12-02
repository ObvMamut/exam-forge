"""The exam skill's worked example (skills/exam/example) passes every gate it teaches."""

import shutil
from pathlib import Path

import pytest

from forge.cli import main
from forge.course import load_course
from forge.exam.selfcheck import selfcheck
from forge.exam.verify import run_build, verify_exam

EXAMPLE = Path(__file__).parent.parent / "skills" / "exam" / "example"
COURSE = EXAMPLE / "course"

needs_latex = pytest.mark.skipif(
    shutil.which("latexmk") is None or shutil.which("xelatex") is None,
    reason="needs latexmk and xelatex",
)


@pytest.fixture
def exam(tmp_path: Path) -> Path:
    dest = tmp_path / "exams" / "2026-12-02_final_d3"
    dest.mkdir(parents=True)
    for name in ("exam.py", "spec.yaml"):
        shutil.copyfile(EXAMPLE / name, dest / name)
    return dest


def test_example_passes_selfcheck(exam):
    assert selfcheck(exam) == []


def test_example_verifies_without_warnings(exam):
    report = verify_exam(exam, load_course(COURSE))
    assert report.ok, report.errors
    assert report.warnings == []


def test_example_with_a_number_typed_in_a_template_fails_verify(exam):
    """The final review's probe: << 21.63 | num(2) >> in place of << v.sd_a | num(2) >>."""
    spec = exam / "spec.yaml"
    text = spec.read_text(encoding="utf-8")
    spec.write_text(text.replace("\\approx << v.sd_a | num(2) >>", "\\approx << 21.63 | num(2) >>"), encoding="utf-8")
    report = verify_exam(exam, load_course(COURSE))
    assert not report.ok
    assert any("<< 21.63 | num(2) >> types the number 21.63" in e for e in report.errors), report.errors


def test_example_solution_steps_reproduce_printed_values(exam):
    """Each printed intermediate, rounded as printed, gives the next printed value."""
    values = run_build(exam)
    n, total, squares = values["n_a"], values["sum_a"], values["sumsq_a"]
    assert f"{total / n:.2f}" == f"{values['mean_a']:.2f}"
    assert f"{(squares - total**2 / n) / (n - 1):.2f}" == f"{values['var_a']:.2f}"
    assert f"{round(values['var_a'], 2) ** 0.5:.2f}" == f"{values['sd_a']:.2f}"
    a, limit = values["a"], values["limit"]
    assert (a == limit).sum() >= 2  # the planted ties separate > from >=


@needs_latex
def test_example_renders(exam, capsys):
    assert main(["verify", str(exam), "--course", str(COURSE)]) == 0
    assert main(["render", str(exam), "--course", str(COURSE)]) == 0
    assert (exam / "sujet.pdf").is_file() and (exam / "corrige.pdf").is_file()
