"""``forge exam brief``: one printout in place of course.yaml, blueprint.md and blueprint.json for
the exam skill; the scope, the level text, the stats' structure section, independence from the
search index. Fixtures: the toy course and invented additions."""

import json
import shutil
from pathlib import Path

import pytest

from forge.cli import main
from forge.course import load_course
from forge.exam.brief import brief
from forge.exam.history import HistoryEntry
from forge.index import build

ROOT = Path(__file__).parent.parent
TOY = ROOT / "examples" / "toy-course" / "course"


def run(capsys, course: Path, *extra: str) -> tuple[int, str, str]:
    code = main(["exam", "brief", "final", "--course", str(course), "--history", "/nonexistent/history.json", *extra])
    out = capsys.readouterr()
    return code, out.out, out.err


@pytest.fixture
def toy(tmp_path: Path) -> Path:
    """The toy course plus a midterm paper asking two patterns, a slides-only pattern and an
    out-of-scope pattern in chapter 1, chapter 1's notation and out-of-scope topic, a lab."""
    root = tmp_path / "toy"
    shutil.copytree(TOY.parent, root)
    course = root / "course"
    manifest = course / "sources" / "manifest.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8") + (
        "  - id: 2024-midterm-correction\n    kind: exam_correction\n    pdf: ../annales.pdf\n"
        "    pages: [3, 4]\n    meta: {exam_kind: midterm, year: \"2023-2024\"}\n"
        "  - id: lab-means\n    kind: lab\n    pdf: ../course.pdf\n    pages: [2, 2]\n"
        "    meta: {chapter: 1, variant: solution}\n"), encoding="utf-8")
    path = course / "blueprint.json"
    bp = json.loads(path.read_text(encoding="utf-8"))
    for p in bp["patterns"]:
        if p["id"] in ("r-squared", "sample-mean"):
            p["occurrences"].append({"doc": "2024-midterm-correction", "item": "1.1", "points": 4})
        if p["id"] == "sample-variance-sd":
            p["pitfalls"] += ["Third pitfall", "Fourth pitfall, never printed"]
    bp["patterns"] += [
        {"id": "trimmed-mean", "kind": "question", "chapter": 1, "title": "Trimmed mean",
         "description": "Drop the extremes, then average.", "source": "slides", "refs": ["ch01 p. 2"]},
        {"id": "geometric-mean", "kind": "question", "chapter": 1, "title": "Geometric mean",
         "description": "No longer taught.", "source": "slides", "out_of_scope": True},
    ]
    bp["chapters"][0]["notation"] = ["x̄ the sample mean", "s² the sample variance"]
    bp["chapters"][0]["out_of_scope"] = ["the harmonic mean"]
    path.write_text(json.dumps(bp), encoding="utf-8")
    return course


def ids(out: str) -> list[str]:
    """The pattern ids of the brief's candidate list, in order."""
    lines = out.split("patterns in scope", 1)[1].split("\nchapters in scope", 1)[0].splitlines()
    return [line.split()[1] for line in lines if line.startswith("  ch")]


def test_brief_scope_lists_only_scoped_patterns(toy, capsys):
    code, out, err = run(capsys, toy, "--chapters", "1")
    assert (code, err) == (0, "")
    lines = out.splitlines()
    assert "scope: chapters 1" in lines
    assert ids(out) == ["sample-mean", "code-groupby-statistics", "code-numpy-mean-variance",
                        "sample-variance-sd", "trimmed-mean"]  # by chapter, then frequency in finals
    assert "  ch1 sample-mean (question): Mean of a small series" in lines
    assert "    final 1/2, midterm 1/1 · 2 items ~3 pt" in lines  # its frequency in every kind of paper
    assert "  ch1 trimmed-mean (question): Trimmed mean" in lines
    i = lines.index("  ch1 trimmed-mean (question): Trimmed mean")
    assert lines[i + 1:i + 4] == ["    slides", "    description: Drop the extremes, then average.",
                                  "    refs: ch01 p. 2"]
    [pitfalls] = [line for line in lines if "Third pitfall" in line]
    assert "Fourth" not in pitfalls and pitfalls.count(" | ") == 2  # the first three
    # Themes and chapters of the scope only; the out-of-scope pattern listed with its chapter.
    assert "describe-a-sample" in out and "regression-bike-share" not in out
    assert "  ch2 " not in out and "geometric-mean (question)" not in out
    assert lines[lines.index("  ch1 Mean and variance") + 1:][:4] == [
        "    notation:", "      - x̄ the sample mean", "      - s² the sample variance",
        "    out of scope: the harmonic mean; pattern geometric-mean"]
    assert "  labs by variant (code style from solution and student; statement: task wording only): " \
           "solution: lab-means" in lines

    _, out, _ = run(capsys, toy, "--sources", "slides")
    assert ids(out) == ["trimmed-mean"] and "scope: sources: slides" in out
    _, out, _ = run(capsys, toy)  # unscoped: the chapters of the final's themes, every pattern but the dropped one
    assert "scope: the whole course" in out and len(ids(out)) == 13 and "geometric-mean (question)" not in out


@pytest.mark.parametrize(
    "option, message",
    [
        (["--chapters", "1,9"], "error: chapter 9 is not in the blueprint (chapters: 1, 2, 3)"),
        (["--chapters", "one"], "error: chapters: 'one' is not a chapter number"),
        (["--sources", "video"], "error: unknown source 'video' (sources: exams, slides, td)"),
        (["-d", "11"], "error: difficulty 11 is not a level of scale 10"),
    ],
)
def test_brief_errors_like_stats(capsys, option, message):
    code, out, err = run(capsys, TOY, *option)
    assert (code, out) == (1, "")
    assert err.startswith(message) and len(err.splitlines()) == 1


def test_brief_prints_level_text(toy, capsys):
    code, out, _ = run(capsys, toy, "-d", "3")
    assert code == 0
    lines = out.splitlines()
    assert lines[:2] == ["course STAT101 (Basic Statistics), language en",
                         "difficulty 3/10: Direct application, light guidance, most intermediate results given."]
    # The structure section is the one forge exam stats prints, to the character.
    main(["exam", "stats", "final", "--course", str(toy), "--history", "/nonexistent/history.json"])
    stats = capsys.readouterr().out
    assert "\n" + stats[:stats.index("themes (")] + "scope: the whole course\n" in out
    assert out.endswith("docs to read (sources/docs/<id>.txt):\n"
                        "  style example, the latest final paper: 2025-final-subject, 2025-final-correction\n"
                        "  reference card: refcard\n"
                        "  labs by variant (code style from solution and student; statement: task wording only): "
                        "solution: lab-means\n")
    # A course.yaml still on the old 1-5 map: read, not refused.
    path = toy / "course.yaml"
    text = path.read_text(encoding="utf-8")
    start = text.index("difficulty:")
    path.write_text(text[:start] + "difficulty:\n" + "".join(f"  {n}: \"Old level {n}.\"\n" for n in range(1, 6))
                    + text[text.index("sources:", start):], encoding="utf-8")
    code, out, _ = run(capsys, toy, "-d", "9")
    assert code == 0 and out.splitlines()[1].startswith("difficulty 9/10: Old level 5. Beyond that: ")


def test_brief_marks_patterns_used_by_the_last_exams(toy):
    entry = HistoryEntry(dir="2026-12-01_final_d5", kind="final", difficulty=5, scale=10, seed=1,
                         context_summary="c", patterns=["r-squared"], created="2026-12-01T10:00:00+01:00")
    out = brief(load_course(toy), "final", recent=[entry])
    lines = out.splitlines()
    i = lines.index("  ch2 r-squared (question): Coefficient of determination")
    assert lines[i + 1].endswith(" · used: 2026-12-01_final_d5")
    assert "  last exams (newest first): 2026-12-01_final_d5" in lines


def test_brief_needs_no_index(toy, capsys):
    """The brief reads course.yaml, the manifest and the blueprint: no index, or a stale one,
    changes nothing (forge search is what refuses a stale index)."""
    code, before, _ = run(capsys, toy)
    assert code == 0 and not (toy / "index").exists()
    build(toy)
    (toy / "sources" / "docs" / "ch01.txt").write_text("Changed.\n", encoding="utf-8")
    assert run(capsys, toy) == (0, before, "")
    assert main(["search", "variance", "--course", str(toy)]) == 1
