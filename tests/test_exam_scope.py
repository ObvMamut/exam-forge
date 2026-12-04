"""Scoped exams: chapters, sources and instructions (``spec.scope``, ``forge exam stats
--chapters/--sources``, the history's record of the scope)."""

import json
import shlex
import shutil
from pathlib import Path

import pytest
import yaml

from forge import run
from forge.cli import main
from forge.course import load_course
from forge.exam.history import load_entries, record
from forge.exam.selfcheck import selfcheck
from forge.exam.spec import load_spec
from forge.exam.verify import verify_exam

ROOT = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / "fixtures"
COURSE = FIXTURES / "course_min"
TOY = ROOT / "examples" / "toy-course" / "course"


@pytest.fixture
def exam(tmp_path: Path) -> Path:
    dest = tmp_path / "exam"
    shutil.copytree(FIXTURES / "exam_ok", dest)
    return dest


def set_scope(exam_dir: Path, scope: dict | None) -> None:
    path = exam_dir / "spec.yaml"
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    spec["scope"] = scope
    path.write_text(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False), encoding="utf-8")


# --- the spec and selfcheck -----------------------------------------------------------


def test_spec_without_scope_loads(exam):
    spec = load_spec(exam / "spec.yaml")
    assert spec.scope is None
    assert selfcheck(exam, COURSE) == []


def test_spec_scope_defaults_mean_no_restriction(exam):
    set_scope(exam, {})
    scope = load_spec(exam / "spec.yaml").scope
    assert (scope.chapters, scope.sources, scope.instructions) == ([], [], "")
    assert selfcheck(exam, COURSE) == []


def test_spec_scope_rejects_unknown_keys_and_sources(exam):
    set_scope(exam, {"chapter": [1]})
    with pytest.raises(ValueError):
        load_spec(exam / "spec.yaml")
    set_scope(exam, {"sources": ["video"]})
    with pytest.raises(ValueError):
        load_spec(exam / "spec.yaml")


def test_selfcheck_refuses_pattern_outside_chapters(exam):
    set_scope(exam, {"chapters": [1]})
    assert selfcheck(exam, COURSE) == [
        "Question 2.1: pattern 'confidence-interval' is from chapter 2, outside the scope (chapters 1)"
    ]
    set_scope(exam, {"chapters": [1, 2]})
    assert selfcheck(exam, COURSE) == []
    set_scope(exam, {"chapters": [2]})
    assert selfcheck(exam, COURSE) == [
        "Question 1.1: pattern 'mean-variance' is from chapter 1, outside the scope (chapters 2)",
        "Code 1.2: pattern 'histogram-code' is from chapter 1, outside the scope (chapters 2)",
    ]


def test_selfcheck_refuses_source_outside_sources(exam):
    set_scope(exam, {"sources": ["slides", "td"]})
    problems = selfcheck(exam, COURSE)
    assert problems[0] == (
        "Question 1.1: pattern 'mean-variance' is from source exams, which no TD sheet practises, outside the scope "
        "(sources slides, td)"
    )
    assert len(problems) == 3
    set_scope(exam, {"sources": ["exams", "td"]})  # td is a valid scope even where no pattern is a TD one
    assert selfcheck(exam, COURSE) == []


def test_selfcheck_unknown_scope_chapter(exam):
    set_scope(exam, {"chapters": [1, 2, 7]})
    assert selfcheck(exam, COURSE) == ["scope: chapter 7 is not in the blueprint (chapters: 1, 2)"]


def test_verify_applies_the_scope_rules_too(exam):
    set_scope(exam, {"chapters": [1]})
    report = verify_exam(exam, load_course(COURSE))
    assert report.errors == [
        "selfcheck: Question 2.1: pattern 'confidence-interval' is from chapter 2, outside the scope (chapters 1)"
    ]


# --- forge exam stats --------------------------------------------------------------------


def stats(capsys, course: Path, *extra: str) -> tuple[int, str, str]:
    """(exit code, stdout, stderr) of ``forge exam stats final`` on ``course``, without history."""
    code = main(["exam", "stats", "final", "--course", str(course), "--history", "/nonexistent/history.json",
                 *extra])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_stats_without_scope_unchanged(capsys):
    """The toy course's output, captured before the scope options existed."""
    code, out, _ = stats(capsys, TOY)
    assert code == 0
    assert out == (FIXTURES / "golden" / "stats_toy_final.txt").read_text(encoding="utf-8")


@pytest.fixture
def toy_with_midterm(tmp_path: Path) -> Path:
    """The toy course plus one midterm paper that asks the regression and a slides-only topic."""
    root = tmp_path / "toy"
    shutil.copytree(TOY.parent, root)
    course = root / "course"
    manifest = course / "sources" / "manifest.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8") + (
        "  - id: 2024-midterm-correction\n    kind: exam_correction\n    pdf: ../annales.pdf\n"
        "    pages: [3, 4]\n    meta: {exam_kind: midterm, year: \"2023-2024\"}\n"), encoding="utf-8")
    path = course / "blueprint.json"
    bp = json.loads(path.read_text(encoding="utf-8"))
    for p in bp["patterns"]:
        if p["id"] in ("r-squared", "sample-mean"):
            p["occurrences"].append({"doc": "2024-midterm-correction", "item": "1.1", "points": 4})
    bp["patterns"].append({"id": "trimmed-mean", "kind": "question", "chapter": 1, "title": "T",
                           "description": "D", "source": "slides"})
    path.write_text(json.dumps(bp), encoding="utf-8")
    return course


def test_stats_chapters_lists_other_kinds_patterns(toy_with_midterm, capsys):
    code, plain, _ = stats(capsys, toy_with_midterm)
    assert code == 0
    code, out, _ = stats(capsys, toy_with_midterm, "--chapters", "1,2", "--sources", "exams,slides")
    assert code == 0
    lines = out.splitlines()
    # The kind's structure is the unscoped one, up to its last line.
    cut = plain.index("themes (")
    assert out.startswith(plain[:cut])
    assert "scope: chapters 1, 2; sources: exams, slides" in lines
    # themes: only those sharing a chapter with the scope (the proportion theme is chapter 3).
    assert any(line.startswith("  regression-bike-share") for line in lines)
    assert any(line.startswith("  describe-a-sample") for line in lines)
    assert not any("estimate-a-proportion" in line for line in lines)

    def row(pattern_id: str) -> str:
        [found] = [line for line in lines if f" {pattern_id} " in line]
        return found

    assert "final 2/2, midterm 1/1" in row("r-squared")  # a midterm paper counts, not only the final ones
    assert "final 1/2, midterm 1/1" in row("sample-mean")
    assert "final 2/2  2 items" in row("least-squares-coefficients")  # no midterm paper asks it
    assert "midterm" not in row("least-squares-coefficients")
    assert row("trimmed-mean").rstrip().endswith("slides")  # the slides-only pattern of a scoped chapter
    assert not any("proportion-estimate-se" in line for line in lines)  # chapter 3, out of scope


def test_stats_sources_filter_patterns(toy_with_midterm, capsys):
    _, out, _ = stats(capsys, toy_with_midterm, "--sources", "slides")
    assert "scope: sources: slides" in out
    assert "trimmed-mean" in out and "least-squares-coefficients" not in out
    _, out, _ = stats(capsys, toy_with_midterm, "--chapters", "2", "--sources", "exams")
    assert "r-squared" in out and "trimmed-mean" not in out and "sample-mean" not in out
    _, out, _ = stats(capsys, toy_with_midterm, "--sources", "td")  # what the toy's sheets practise
    assert "scope: sources: td" in out and "least-squares-coefficients" in out
    assert "slope-interpretation-prediction" not in out  # no sheet practises it


@pytest.mark.parametrize(
    "option, message",
    [
        (["--chapters", "1,9"], "error: chapter 9 is not in the blueprint (chapters: 1, 2, 3)"),
        (["--chapters", "one"], "error: chapters: 'one' is not a chapter number"),
        (["--sources", "video"], "error: unknown source 'video' (sources: exams, slides, td)"),
    ],
)
def test_stats_unknown_chapter_errors(option, message, capsys):
    code, out, err = stats(capsys, TOY, *option)
    assert (code, out) == (1, "")
    assert err.startswith(message) and len(err.splitlines()) == 1


# --- the history ---------------------------------------------------------------------------


def test_history_records_scope(exam, tmp_path):
    history = tmp_path / "history.json"
    spec = load_spec(exam / "spec.yaml")
    record(history, spec, exam)
    [entry] = load_entries(history)
    assert (entry.chapters, entry.sources, entry.instructions) == ([], [], "")

    set_scope(exam, {"chapters": [1, 2], "sources": ["exams", "td"], "instructions": "plus de code, pas de figure"})
    record(history, load_spec(exam / "spec.yaml"), exam)
    [entry] = load_entries(history)
    assert (entry.chapters, entry.sources, entry.instructions) == (
        [1, 2], ["exams", "td"], "plus de code, pas de figure")


def test_old_history_entry_loads_without_scope(tmp_path):
    history = tmp_path / "history.json"
    history.write_text(json.dumps([{
        "dir": "a", "kind": "final", "difficulty": 3, "seed": 1, "context_summary": "c",
        "patterns": ["x"], "created": "2026-01-01T00:00:00+00:00"}]), encoding="utf-8")
    [entry] = load_entries(history)
    assert (entry.chapters, entry.sources, entry.instructions) == ([], [], "")


def test_history_reserve_records_the_scope(tmp_path, capsys):
    exams = tmp_path / "exams"
    def argv(name: str, sources: str) -> list[str]:
        return ["history", "reserve", str(exams / name), "--kind", "final", "-d", "7", "--seed", "3",
                "--patterns", "mean-variance", "--chapters", "1,2", "--sources", sources]

    assert main(argv("x", "exams,td")) == 0
    [entry] = load_entries(exams / "history.json")
    assert (entry.chapters, entry.sources, entry.planned) == ([1, 2], ["exams", "td"], True)
    capsys.readouterr()
    assert main(argv("y", "exams,video")) == 1
    assert capsys.readouterr().err.startswith("error: unknown source 'video'")
    assert not (exams / "y").exists()  # nothing written
    assert [e.dir for e in load_entries(exams / "history.json")] == ["x"]


# --- the run command -----------------------------------------------------------------------


def test_run_command_quotes_instructions():
    instructions = "pas de code, l'exercice 2 sur \"la régression\" ; très long, c'est à voir"
    argv = run.claude_command("exam", ["final", "-d", "8", "--chapters", "1,2", "--instructions", instructions])
    prompt = argv[argv.index("-p") + 1]
    head, _, rest = prompt.partition(" ")
    assert head == "/exam-forge:exam"
    assert shlex.split(rest) == ["final", "-d", "8", "--chapters", "1,2", "--instructions", instructions]
