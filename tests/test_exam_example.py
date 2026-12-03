"""The exam skill's worked example (skills/exam/example) passes every gate it teaches."""

import json
import shutil
from pathlib import Path

import pytest

from forge.cli import main
from forge.course import load_course
from forge.exam.selfcheck import selfcheck
from forge.exam.spec import Question, item_numbers, load_spec
from forge.exam.textfmt import render_text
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


def test_every_item_has_marking_and_hint_and_numeric_ones_an_answer():
    spec = load_spec(EXAMPLE / "spec.yaml")
    for _, item in item_numbers(spec):
        assert item.marking and item.hint
        assert sum(m.points for m in item.marking) == item.points
        if isinstance(item, Question) and item.numeric:
            assert item.keys()


@needs_latex
def test_example_renders(exam, capsys):
    assert main(["verify", str(exam), "--course", str(COURSE)]) == 0
    assert main(["render", str(exam), "--course", str(COURSE)]) == 0
    assert (exam / "sujet.pdf").is_file() and (exam / "corrige.pdf").is_file()
    assert (exam / "indices.pdf").is_file()
    # The hints sheet's source: every hint, values filled in, and nothing of the correction.
    hints = (exam / "build" / "indices.tex").read_text(encoding="utf-8")
    spec = load_spec(exam / "spec.yaml")
    values = run_build(exam)
    for _, item in item_numbers(spec):
        assert render_text(item.hint, values) in hints
    for leak in ("Oui : la boîte de B", "return np.mean(t > limite)", "Fiche 2", "Diviser par",
                 "la comparaison stricte", "Pour le coursier A, on a"):
        assert leak not in hints


def test_example_sit_scores_a_correct_reply(exam, tmp_path, capsys):
    assert verify_exam(exam, load_course(COURSE)).ok
    reply = tmp_path / "reply.txt"
    reply.write_text(json.dumps({
        "1.1": {"values": {"Moyenne": 37.38, "écart-type corrigé": 5.72}, "text": "s² ≈ 32,68", "code": None},
        "1.2": {"value": None, "text": "", "code": "def part_retard(t, limite):\n    return (t > limite).sum() / len(t)\n"},
        "1.3": {"value": 1, "text": "oui : la boîte de B est plus large", "code": None},
    }), encoding="utf-8")
    assert main(["exam", "sit", str(exam), "--course", str(COURSE), "--reply", str(reply)]) == 0
    assert "3 items: 3 match, 0 mismatch, 0 review" in capsys.readouterr().out
