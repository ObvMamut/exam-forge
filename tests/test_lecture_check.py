"""forge lecture check: widgets, sources, refs, links, page."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from pypdf import PdfWriter

from forge.cli import main
from forge.lecture.build import build_lecture
from forge.lecture.check import (
    check_links,
    check_page,
    check_refs,
    check_sources,
    check_widgets,
    find_browser,
    run_checks,
)

needs_browser = pytest.mark.skipif(
    find_browser() is None or shutil.which("node") is None, reason="needs node and Chromium"
)


def make_course(root: Path) -> Path:
    """A pack with a 6-page deck (page 3 an overlay build of page 4) and a recap deck."""
    course = root / "course"
    docs = course / "sources" / "docs"
    docs.mkdir(parents=True)
    (course / "course.yaml").write_text("name: Sample\nlanguage: en\n", encoding="utf-8")
    for name, pages in (("deck.pdf", 6), ("recap.pdf", 3)):
        writer = PdfWriter()
        for _ in range(pages):
            writer.add_blank_page(width=200, height=150)
        with open(course / name, "wb") as fh:
            writer.write(fh)
    (course / "sources" / "manifest.yaml").write_text(
        "docs:\n"
        "  - {id: ch01-slides, kind: slides, pdf: deck.pdf, meta: {chapter: 1}}\n"
        "  - {id: recap-slides, kind: slides, pdf: recap.pdf, meta: {recap: \"true\"}}\n",
        encoding="utf-8",
    )
    kept = "\n".join(f"--- page {p} ---\n{'Lecture 1: sample statistics' if p == 1 else 'slide text'}\n" for p in (1, 2, 4, 5, 6))
    (docs / "ch01-slides.txt").write_text(kept, encoding="utf-8")
    recap = "\n".join(f"--- page {p} ---\n{'Review of the course' if p == 1 else 'recap'}\n" for p in (1, 2, 3))
    (docs / "recap-slides.txt").write_text(recap, encoding="utf-8")
    blueprint = {
        "course": "Sample",
        "chapters": [{"n": 1, "title": "Statistics", "doc_ids": ["ch01-slides"]}],
        "patterns": [
            {"id": "mean", "kind": "question", "chapter": 1, "title": "Mean", "description": "d",
             "refs": ["Lecture 1, slide p. 2 (Mean)", "Review, slide p. 2 (Recap)", "Sheet 1, eq. (3)"]},
        ],
    }
    (course / "blueprint.json").write_text(json.dumps(blueprint), encoding="utf-8")
    return course


def lecture(steps: list[dict], **over) -> dict:
    data = {"chapter": 1, "slug": "01-stats", "title": "Statistics", "lang": "en",
            "source_note": "Built from ch01-slides.", "steps": steps}
    data.update(over)
    return data


def text(md: str, title: str = "Step") -> dict:
    return {"type": "text", "kind": "property", "title": title, "md": md}


def write(root: Path, data: dict, build: bool = False) -> Path:
    d = root / "lectures" / "01-stats"
    d.mkdir(parents=True, exist_ok=True)
    (d / "lecture.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    if build:
        build_lecture(d)
    return d


# ------------------------------------------------------------------- refs


def test_refs_resolve_every_prescribed_form(tmp_path):
    course = make_course(tmp_path)
    data = lecture([
        {"type": "title", "title": "Statistics", "subtitle": "s"},
        text("The mean (slide p. 2), the spread (Lecture 1, slides pp. 4-5, 6).", "Mean · Lecture 1, slide p. 2"),
        text("Also ch01-slides p. 5 and the recap: Review, slide p. 3."),
        text("| Rule | Lecture 1, slides |\n|---|---|\n| mean | 2 |\n| spread | 4-5 |\n| gap | — |"),
        {"type": "exam", "source": "Lecture 1, slide p. 6 — taught this year, not asked yet",
         "prompt_md": "Q", "steps_md": ["A"]},
    ])
    out = check_refs(data, course)
    assert out.lines() == ["refs OK"]


def test_refs_report_bad_pages_overlays_and_unknown_decks_by_step(tmp_path):
    course = make_course(tmp_path)
    data = lecture([
        {"type": "title", "title": "Statistics", "subtitle": "s"},
        text("See Lecture 1, slide p. 3 and slide p. 9."),
        text("Then Lecture 7, slide p. 2, and slides pp. 6-4."),
        text("| Rule | Slides |\n|---|---|\n| mean | 12 |"),
        {"type": "exam", "source": "Review, slide p. 4", "prompt_md": "Q", "steps_md": ["A"]},
    ])
    problems = check_refs(data, course).problems
    assert "step 2: Lecture 1, slide p. 3: page 3 of ch01-slides is an overlay build, left out of the deck: cite p. 4, the full slide" in problems
    assert "step 2: slide p. 9: ch01-slides has no page 9 (pages 1-6)" in problems
    assert any(p.startswith("step 3: Lecture 7, slide p. 2…: unknown deck 'Lecture 7'") for p in problems)
    assert "step 3: slides pp. 6-4: range 6-4 is reversed" in problems
    assert "step 4: Slides column: 12: ch01-slides has no page 12 (pages 1-6)" in problems
    assert "step 5: Review, slide p. 4: recap-slides has no page 4 (pages 1-3)" in problems
    assert len(problems) == 6


def test_refs_need_a_course_pack(tmp_path):
    assert check_refs(lecture([text("x")]), None).problems == ["no course pack (give --course <dir>)"]


# ---------------------------------------------------------------- sources


def test_sources_find_people_and_require_the_list(tmp_path):
    people = tmp_path / "people.txt"
    people.write_text("Jane Example\n\n# a comment\nJo Sample\n", encoding="utf-8")
    data = lecture([text("As jane example says."), {"type": "viz", "title": "v", "widget": "histogram",
                                                     "params": {"data": [1, 2], "xLabel": "Jo Sample's data"}}])
    assert check_sources(data, people).problems == [
        "step 1: names a person: Jane Example", "step 2: names a person: Jo Sample",
    ]
    assert check_sources(lecture([text("Jo Samplesson")]), people).lines() == ["sources OK"]
    assert check_sources(data, None).problems == ["no people list (give --people <file>: one name per line)"]


# ------------------------------------------------------------------ links


def test_links_catch_http_stale_page_and_display_maths_in_a_paragraph(tmp_path):
    data = lecture([text("ok"), text("Inline then $$x^2$$ in a paragraph."), text("see http://example.invalid")])
    d = write(tmp_path, data, build=True)
    problems = check_links(d, data).problems
    assert problems == [
        "step 3: contains 'http' (a lecture has no links)",
        "step 2: $$ inside a paragraph (a blank line before and after it)",
    ]
    os.utime(d / "index.html", (1, 1))
    assert "index.html is older than lecture.json (run forge lecture build)" in check_links(d, data).problems
    (d / "index.html").unlink()
    assert "no index.html (run forge lecture build)" in check_links(d, data).problems


def test_links_ok_on_a_clean_page(tmp_path):
    data = lecture([text("Fine.\n\n$$x^2$$\n\nDone.")])
    assert check_links(write(tmp_path, data, build=True), data).lines() == ["links OK"]


# ---------------------------------------------------------------- widgets


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_widgets_report_validate_errors_with_page_step_numbers(tmp_path):
    data = lecture([
        text("a"),
        {"type": "viz", "title": "h", "widget": "histogram", "params": {"data": [1, 2, 3], "bins": 500}},
        {"type": "viz", "title": "n", "widget": "nope", "params": {}},
    ])
    assert check_widgets(write(tmp_path, data)).problems == [
        "step 2 (histogram): histogram: bins must be an integer between 1 and 100",
        "step 3 (nope): unknown widget",
    ]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_widgets_report_a_param_the_widget_does_not_take(tmp_path):
    data = lecture([
        {"type": "viz", "title": "cv", "widget": "cross-validation", "params": {"fold": 3}},
        {"type": "viz", "title": "h", "widget": "histogram", "params": {"data": [1, 2], "xLabel": "x", "labels": {"yLabel": "y"}}},
    ])
    problems = check_widgets(write(tmp_path, data)).problems
    assert len(problems) == 1 and problems[0].startswith(
        "step 1 (cross-validation): unknown param(s) fold; valid params: decimal, folds, k, labels, lang, mode, n, p, reps, seed"
    )


# --------------------------------------------------------------- page, cli


PARAGRAPH = "A paragraph long enough to fill a line of the page and then some more words."


@needs_browser
def test_cli_check_prints_one_line_per_check_then_notes_then_warnings(tmp_path, capsys):
    make_course(tmp_path)  # found at ../../course from the lecture
    people = tmp_path / "people.txt"
    people.write_text("Jane Example\n", encoding="utf-8")
    data = lecture([
        {"type": "title", "title": "Statistics", "subtitle": "s"},
        text("\n\n".join([PARAGRAPH] * 40), "Long · Lecture 1, slide p. 2"),  # over two screens
        text("\n\n".join([PARAGRAPH] * 18), "Longish"),  # between one and two
    ])
    d = write(tmp_path, data)
    assert main(["lecture", "build", str(d)]) == 0
    assert capsys.readouterr().out == f"built {d / 'index.html'}\n"
    shots = tmp_path / "shots"
    code = main(["lecture", "check", str(d), "--people", str(people), "--shots", str(shots), "--size", "1280x900"])
    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert lines[:7] == [
        "widgets OK", "sources OK", "refs OK", "links OK", "page OK",  # course found at ../../course
        "NOTE: measured at 1280×900",
        "NOTE: at 1280×900, 1 step between one and two screens tall scrolls with the ↓ cue: 3",
    ]
    assert len(lines) == 8 and lines[7].startswith("WARNING: step 2: content ")
    assert lines[7].endswith(" px below the fold at 1280×900 (paragraph 13 of 40), more than two screens: split it")
    # every state, a scrolled one included, one folder per size
    assert {"s1.png", "s2.png", "s2-down1.png", "s3.png", "s3-down1.png"} <= {f.name for f in (shots / "1280x900").iterdir()}


@needs_browser
@pytest.mark.browser
def test_page_check_measures_both_sizes_by_default(tmp_path):
    d = write(tmp_path, lecture([text("\n\n".join([PARAGRAPH] * 11))]), build=True)
    out = check_page(d, play=False)
    assert out.problems == []
    assert out.notes[0] == "measured at 1280×900 and 1024×700"
    # eleven paragraphs fit at 1280×900 and scroll at 1024×700
    assert out.notes[1:] == ["at 1024×700, 1 step between one and two screens tall scrolls with the ↓ cue: 1"]
    assert out.warnings == []


@needs_browser
@pytest.mark.browser
def test_page_check_does_not_repeat_a_widget_error_and_prints_no_stack(tmp_path):
    data = lecture([{"type": "viz", "title": "h", "widget": "histogram", "params": {"data": [1, 2, 3], "bins": 500}}])
    d = write(tmp_path, data, build=True)
    widgets, *_, page = run_checks(d, sizes=("1024x700",))
    assert widgets.problems == ["step 1 (histogram): histogram: bins must be an integer between 1 and 100"]
    # said once, by the widgets check: not again by the page, nor by the console's copy of
    # it, stack and all
    assert page.problems == []
    assert check_page(d, size="1024x700", play=False).problems == [
        "step 1: widget error: histogram: bins must be an integer between 1 and 100"
    ]
    lines = [line for o in (widgets, page) for line in o.lines()]
    assert not any(str(tmp_path) in line or "file://" in line or "\n" in line for line in lines)


def presses(d: Path, size: str, *keys: str) -> list[dict]:
    """The stage after each key press: hash, scroll top, ↓ cue, step counter."""
    script = Path(__file__).parent / "fixtures" / "page_presses.mjs"
    out = subprocess.run(
        ["node", str(script), str(d / "index.html"), size, *keys],
        capture_output=True, text=True, check=True, env={**os.environ, "CHROME": find_browser()},
    )
    return json.loads(out.stdout.strip().splitlines()[-1])


@needs_browser
@pytest.mark.browser
def test_a_step_taller_than_the_screen_scrolls_before_the_next_step(tmp_path):
    d = write(tmp_path, lecture([text("\n\n".join([PARAGRAPH] * 18), "Tall"), text("Short.", "Next")]), build=True)
    s = presses(d, "1280x900", "right", "right", "left", "next-button", "left", "left", "space")
    # more below: the fade's ↓ and the step counter say so
    assert (s[0]["hash"], s[0]["top"], s[0]["cue"], s[0]["counter"]) == ("#1", 0, True, "1 of 2 · ↓")
    # → scrolls to the end first: the cue goes
    assert (s[1]["hash"], s[1]["cue"], s[1]["counter"]) == ("#1", False, "1 of 2") and s[1]["top"] > 300
    # the second press moves on
    assert s[2]["hash"] == "#2"
    # ← from the next step: the previous step, at its top
    assert (s[3]["hash"], s[3]["top"], s[3]["cue"]) == ("#1", 0, True)
    # the next button scrolls as → does; ← scrolls back up before leaving the step
    assert s[4]["hash"] == "#1" and s[4]["top"] > 300
    assert (s[5]["hash"], s[5]["top"], s[5]["cue"]) == ("#1", 0, True)
    assert (s[6]["hash"], s[6]["top"]) == ("#1", 0)  # the first step: nothing before it
    # Space as →
    assert s[7]["hash"] == "#1" and s[7]["top"] > 300


@needs_browser
@pytest.mark.browser
def test_the_gallery_forge_writes_builds_and_passes_the_check(tmp_path, capsys):
    make_course(tmp_path)
    people = tmp_path / "people.txt"
    people.write_text("Jane Example\n", encoding="utf-8")
    d = tmp_path / "lectures" / "00-widgets"
    assert main(["lecture", "gallery", str(d), "--lang", "fr"]) == 0
    assert main(["lecture", "build", str(d)]) == 0  # its lecture.json rebuilds as it is
    capsys.readouterr()
    code = main(["lecture", "check", str(d), "--people", str(people)])
    lines = capsys.readouterr().out.splitlines()
    assert lines[:5] == ["widgets OK", "sources OK", "refs OK", "links OK", "page OK"]
    assert [line for line in lines if line.startswith("WARNING")] == []
    assert code == 0


@needs_browser
@pytest.mark.browser
def test_cli_check_fails_on_a_problem(tmp_path, capsys):
    make_course(tmp_path)
    people = tmp_path / "people.txt"
    people.write_text("Jane Example\n", encoding="utf-8")
    d = write(tmp_path, lecture([text("Jane Example, slide p. 40.")]), build=True)
    assert main(["lecture", "check", str(d), "--people", str(people)]) == 1
    out = capsys.readouterr().out.splitlines()
    assert "sources: step 1: names a person: Jane Example" in out
    assert "refs: step 1: slide p. 40: ch01-slides has no page 40 (pages 1-6)" in out


# a long caption: about four lines across the step at 1280 px, six at 1024 px
LONG_CAPTION = " ".join(["Press → to grow the bars, then compare the two groups."] * 6)

HEAVY_VIZ = [
    {"type": "viz", "title": "Two groups and the pooled rate", "widget": "contingency-simpson",
     "params": {"strata": [{"label": "S1", "a": {"success": 8, "total": 10}, "b": {"success": 30, "total": 40}},
                           {"label": "S2", "a": {"success": 20, "total": 40}, "b": {"success": 4, "total": 10}},
                           {"label": "S3", "a": {"success": 5, "total": 9}, "b": {"success": 6, "total": 12}}]}},
    {"type": "viz", "title": "Boxplots", "widget": "boxplot",
     "params": {"groups": [{"label": "A", "values": [1, 2, 3, 4, 5]}, {"label": "B", "values": [2, 3, 4, 5, 6]},
                           {"label": "C", "values": [1, 3, 3, 4, 9]}, {"label": "D", "values": [2, 2, 3, 4, 5]}]}},
    {"type": "viz", "title": "A density, its distribution function and a quantile", "widget": "pdf-cdf-quantile",
     "params": {"dist": "normal"}},
    {"type": "viz", "title": "Repeated splits: the test error varies", "widget": "cross-validation",
     "params": {"mode": "holdout", "reps": 20, "n": 101, "p": 0.8}},
]


@needs_browser
@pytest.mark.browser
@pytest.mark.parametrize("size", ["1280x900", "1024x700"])
def test_viz_steps_with_a_long_caption_keep_their_text_readable(tmp_path, size):
    steps = [{**step, "caption_md": LONG_CAPTION} for step in HEAVY_VIZ]
    d = write(tmp_path, lecture(steps, lang="fr"), build=True)
    out = check_page(d, size=size, play=False)
    # no content below the stage without the ↓ cue (a problem), no widget text under 10 px
    assert out.problems == []
    assert out.warnings == []
    if size == "1280x900":
        assert out.notes == ["measured at 1280×900"]  # every step fits: nothing scrolls
