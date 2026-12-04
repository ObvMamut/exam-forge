"""``forge exam brief``: the list (planning) and the details (``--patterns``) in place of
course.yaml, blueprint.md and blueprint.json for the exam skill; the scope, the level text, the
stats' structure section, independence from the search index. Fixtures: the toy course and
invented additions."""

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
    lines = out.split("patterns in scope", 1)[1].split("\ndocs to read", 1)[0].splitlines()
    return [line.split()[1] for line in lines if line.startswith("  ch")]


def test_brief_scope_lists_only_scoped_patterns(toy, capsys):
    code, out, err = run(capsys, toy, "--chapters", "1")
    assert (code, err) == (0, "")
    lines = out.splitlines()
    assert "scope: chapters 1" in lines
    assert ids(out) == ["sample-mean", "code-groupby-statistics", "code-numpy-mean-variance",
                        "sample-variance-sd", "scale-change-effect", "trimmed-mean"]  # by chapter, then frequency in finals
    # One line each: its frequency in every kind of paper, or its source.
    assert "  ch1 sample-mean (question) Mean of a small series · final 1/2, midterm 1/1 · 2 items ~3 pt · TD: 1" in lines
    assert "  ch1 trimmed-mean (question) Trimmed mean · slides" in lines
    # Themes and chapters of the scope only; no out-of-scope pattern.
    assert "describe-a-sample" in out and "regression-bike-share" not in out
    assert lines[lines.index("chapters in scope:") + 1:][:2] == ["  ch1 Mean and variance", ""]
    assert "  ch2 " not in out and "geometric-mean" not in out
    assert "  labs by variant (code style from solution and student; statement: task wording only): " \
           "solution: lab-means" in lines

    _, out, _ = run(capsys, toy, "--sources", "slides")
    assert ids(out) == ["trimmed-mean"] and "scope: sources: slides" in out
    _, out, _ = run(capsys, toy, "--sources", "td")  # what the toy's sheets practise, asked by a paper or not
    assert ids(out) == ["sample-mean", "code-groupby-statistics", "sample-variance-sd", "scale-change-effect",
                        "r-squared", "code-linear-fit", "least-squares-coefficients", "line-through-mean-point",
                        "proportion-confidence-interval", "proportion-estimate-se", "sample-size-margin",
                        "margin-level-and-n"]
    _, out, _ = run(capsys, toy)  # unscoped: the chapters of the final's themes, every pattern but the dropped one
    assert "scope: the whole course" in out and len(ids(out)) == 16 and "geometric-mean" not in out


def test_brief_list_has_no_details(toy, capsys):
    """The list is for planning: no description, pitfall, ref, example or notation of any pattern
    or chapter, and it stays short (the toy course's is about 2,700 characters)."""
    _, out, _ = run(capsys, toy, "-d", "5")
    bp = json.loads((toy / "blueprint.json").read_text(encoding="utf-8"))
    texts = [t for p in bp["patterns"] for t in [p["description"], *p.get("pitfalls", []), *p.get("refs", []),
                                                *p.get("examples", [])] if len(t) > 12]
    texts += [t for c in bp["chapters"] for t in [*c.get("notation", []), *c.get("out_of_scope", [])]]
    assert len(texts) > 40
    assert [t for t in texts if t in out] == []
    assert "description:" not in out and "pitfalls:" not in out and "notation" not in out
    assert len(out) < 5000
    assert all(len(line) < 160 for line in out.splitlines() if line.startswith("  ch") and " · " in line)


def test_brief_details_print_only_the_named_patterns(toy, capsys):
    code, out, err = run(capsys, toy, "--patterns", "sample-variance-sd,trimmed-mean,r-squared,trimmed-mean")
    assert (code, err) == (0, "")
    lines = out.splitlines()
    assert lines[0] == "course STAT101 (Basic Statistics), language en"
    heads = [line for line in lines if line.startswith("  ch") and "(" in line]
    assert heads == ["  ch1 sample-variance-sd (question): Sample variance and standard deviation",
                     "  ch1 trimmed-mean (question): Trimmed mean",
                     "  ch2 r-squared (question): Coefficient of determination"]  # the order given, once each
    i = lines.index("  ch1 trimmed-mean (question): Trimmed mean")
    assert lines[i + 1:i + 3] == ["    description: Drop the extremes, then average.", "    refs: ch01 p. 2"]
    [pitfalls] = [line for line in lines if "Third pitfall" in line]
    assert "Fourth" not in pitfalls and pitfalls.count(" | ") == 2  # the first three
    assert "sample-mean (" not in out and "code-linear-fit" not in out  # no other pattern
    # Each chapter of those patterns once, with its notation and out-of-scope list.
    assert out.count("  ch1 Mean and variance") == 1 and out.count("      - x̄ the sample mean") == 1
    assert lines[lines.index("  ch1 Mean and variance") + 1:][:4] == [
        "    notation:", "      - x̄ the sample mean", "      - s² the sample variance",
        "    out of scope: the harmonic mean; pattern geometric-mean"]
    assert lines[-1] == "  ch2 Simple linear regression" and "  ch3 " not in out


@pytest.mark.parametrize("scope, numbers", [
    ([], (15, 4, 6, 2)),
    (["--chapters", "1"], (5, 2, 6, 2)),
    (["--chapters", "1", "--sources", "td"], (4, 1, 6, 2)),
    (["--chapters", "3", "--sources", "td"], (4, 0, 6, 2)),  # enough items, no code
    (["--chapters", "2", "--sources", "slides"], (0, 0, 6, 2)),  # the toy has no slides pattern
])
def test_scope_capacity_on_the_toy_final(scope, numbers):
    """Candidates (and code ones) against the fewest items (and Code items) a final takes: the
    real papers' mean - 2 = 6 items, and the code share's lower bound, 0.23 x 6 -> 2."""
    from forge.exam.spec import parse_chapters, parse_sources
    from forge.exam.stats import scope_capacity

    opts = dict(zip(scope[::2], scope[1::2]))
    chapters = parse_chapters(opts["--chapters"]) if "--chapters" in opts else None
    sources = parse_sources(opts["--sources"]) if "--sources" in opts else None
    cap = scope_capacity(load_course(TOY), "final", chapters, sources)
    assert (cap.candidates, cap.code, cap.items, cap.code_items) == numbers
    assert (cap.short() is None) == (numbers[0] * 2 >= numbers[2] and numbers[1] * 2 >= numbers[3])


def test_brief_prints_its_capacity(capsys):
    code, out, err = run(capsys, TOY, "--chapters", "1", "--sources", "td")
    assert (code, err) == (0, "")
    assert ("capacity: 4 candidate patterns (1 code) fill at most 8 items (2 Code); a final needs at least "
            "6 items (2 Code)") in out.splitlines()


@pytest.mark.parametrize("scope, reason", [
    (["--chapters", "3", "--sources", "td"],
     "error: scope too thin for a final: 0 code patterns fill at most 0 Code items, it needs 2: "
     "widen the scope (more chapters or sources)"),
    (["--chapters", "2", "--sources", "slides"],
     "error: scope too thin for a final: 0 candidate patterns fill at most 0 items, it needs 6; 0 code patterns "
     "fill at most 0 Code items, it needs 2: widen the scope (more chapters or sources)"),
])
def test_brief_refuses_a_scope_too_thin(capsys, scope, reason):
    """A scope whose candidates cannot fill the kind's paper (a pattern fills at most two items):
    the list is printed, then one line on stderr, exit 1; the skill stops before reserving."""
    code, out, err = run(capsys, TOY, *scope)
    assert code == 1
    assert err == reason + "\n"
    assert any(line.startswith("capacity: ") for line in out.splitlines())


@pytest.mark.parametrize("sources_given, hint", [
    (True, "widen the scope (more chapters or sources)"),
    (False, "widen the scope (more chapters)"),  # adding sources cannot help when none narrowed it
])
def test_a_scope_too_thin_suggests_sources_only_when_some_were_given(sources_given, hint):
    from forge.exam.stats import Capacity, scope_capacity

    cap = Capacity("final", 1, 0, 6, 2, sources_given)
    assert cap.short() == ("scope too thin for a final: 1 candidate pattern fill at most 2 items, it needs 6; "
                           f"0 code patterns fill at most 0 Code items, it needs 2: {hint}")
    course = load_course(TOY)
    assert scope_capacity(course, "final", [3], None).sources_given is False
    assert scope_capacity(course, "final", [3], ["td"]).sources_given is True


@pytest.mark.parametrize(
    "option, message",
    [
        (["--patterns", "sample-mean,no-such"], "error: unknown pattern 'no-such' (not in the blueprint)"),
        (["--patterns", "geometric-mean"], "error: pattern 'geometric-mean' is marked out_of_scope"),
        (["--patterns", "sample-mean,r-squared", "--chapters", "1"],
         "error: pattern 'r-squared' is from chapter 2, outside the scope (chapters 1)"),
        (["--patterns", "code-numpy-mean-variance", "--sources", "slides,td"],
         "error: pattern 'code-numpy-mean-variance' is from source exams, which no TD sheet practises, outside the "
         "scope (sources slides, td)"),
        (["--patterns", "sample-mean,"], "error: patterns: an empty id"),
        (["--patterns", "sample-mean", "--chapters", "7"], "error: chapter 7 is not in the blueprint"),
    ],
)
def test_brief_details_errors(toy, capsys, option, message):
    code, out, err = run(capsys, toy, *option)
    assert (code, out) == (1, "")
    assert err.startswith(message) and len(err.splitlines()) == 1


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
    assert "  ch2 r-squared (question) Coefficient of determination · final 2/2, midterm 1/1 · 3 items ~2.66667 pt" \
           " · TD: 1 · used: 2026-12-01_final_d5" in lines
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
