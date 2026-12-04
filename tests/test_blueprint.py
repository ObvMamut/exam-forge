import shutil
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from forge.blueprint import (
    Blueprint,
    Occurrence,
    Pattern,
    frequency,
    render_markdown,
    validate_blueprint,
)
from forge.cli import main
from forge.course import (
    DEFAULT_DIFFICULTY,
    DEFAULT_LABELS,
    Course,
    SourceDoc,
    check_course,
    course_warnings,
    exam_labels,
    level_text,
    load_course,
)

FIXTURE = Path(__file__).parent / "fixtures" / "course_min"


@pytest.fixture
def course_dir(tmp_path: Path) -> Path:
    dest = tmp_path / "course"
    shutil.copytree(FIXTURE, dest)
    return dest


def _with_blueprint(course: Course, **changes) -> tuple[Blueprint, Course]:
    bp = course.blueprint.model_copy(update=changes)
    return bp, course.model_copy(update={"blueprint": bp})


def test_load_course_min():
    course = load_course(FIXTURE)
    assert course.config.code == "TEST101"
    assert course.config.language == "fr"
    assert course.config.difficulty[2] == "Raisonnement en plusieurs étapes"
    final = course.config.formats["final"]
    assert final.kind == "final"
    assert final.total_points == 20
    assert final.header["year_label"] == "Année {year}"
    assert [d.id for d in course.manifest.docs][:2] == ["ch1", "ch2"]
    assert course.manifest.docs[2].meta == {"exam_kind": "final", "year": "2022"}
    assert course.blueprint is not None
    assert {p.id for p in course.blueprint.patterns} == {
        "histogram-code",
        "mean-variance",
        "confidence-interval",
    }
    assert validate_blueprint(course.blueprint, course) == []
    assert check_course(course) == []


def test_blueprint_slides_fields_default_to_an_exams_only_blueprint():
    bp = load_course(FIXTURE).blueprint
    assert all(p.source == "exams" and p.in_slides and not p.out_of_scope for p in bp.patterns)
    assert all(c.notation == [] and c.out_of_scope == [] for c in bp.chapters)


def test_load_course_without_blueprint(course_dir):
    (course_dir / "blueprint.json").unlink()
    course = load_course(course_dir)
    assert course.blueprint is None
    assert any("blueprint" in e for e in check_course(course))


def test_validate_flags_unknown_doc():
    course = load_course(FIXTURE)
    patterns = list(course.blueprint.patterns)
    patterns[1] = patterns[1].model_copy(
        update={"occurrences": [*patterns[1].occurrences, Occurrence(doc="nope", item="9.9", points=1)]}
    )
    bp, course = _with_blueprint(course, patterns=patterns)
    errors = validate_blueprint(bp, course)
    assert any("nope" in e and "mean-variance" in e for e in errors)


def test_validate_flags_non_correction_doc_and_theme_doc():
    course = load_course(FIXTURE)
    patterns = list(course.blueprint.patterns)
    patterns[0] = patterns[0].model_copy(
        update={"occurrences": [Occurrence(doc="ch1", item="1", points=1)]}
    )
    themes = [course.blueprint.exercise_themes[0].model_copy(update={"occurrences": ["ghost"]})]
    bp, course = _with_blueprint(course, patterns=patterns, exercise_themes=themes)
    errors = validate_blueprint(bp, course)
    assert any("ch1" in e and "exam_correction" in e for e in errors)
    assert any("ghost" in e for e in errors)


def test_validate_flags_duplicate_pattern():
    course = load_course(FIXTURE)
    patterns = [*course.blueprint.patterns, course.blueprint.patterns[0]]
    bp, course = _with_blueprint(course, patterns=patterns)
    errors = validate_blueprint(bp, course)
    assert any("duplicate" in e and "histogram-code" in e for e in errors)


def test_validate_flags_bad_pattern_id():
    course = load_course(FIXTURE)
    patterns = [course.blueprint.patterns[0].model_copy(update={"id": "Not_Kebab"})]
    bp, course = _with_blueprint(course, patterns=patterns)
    assert any("Not_Kebab" in e and "kebab" in e for e in validate_blueprint(bp, course))


def test_validate_flags_undefined_chapter():
    course = load_course(FIXTURE)
    patterns = [course.blueprint.patterns[0].model_copy(update={"chapter": 7})]
    themes = [course.blueprint.exercise_themes[0].model_copy(update={"chapters": [8]})]
    bp, course = _with_blueprint(course, patterns=patterns, exercise_themes=themes)
    errors = validate_blueprint(bp, course)
    assert any("chapter 7" in e for e in errors)
    assert any("chapter 8" in e for e in errors)


def test_validate_flags_correction_without_occurrence():
    course = load_course(FIXTURE)
    patterns = [p for p in course.blueprint.patterns if p.id != "mean-variance"]
    # midterm-2023-corr is only referenced by mean-variance and by the theme.
    themes = [
        t.model_copy(update={"occurrences": ["final-2022-corr", "final-2023-corr"]})
        for t in course.blueprint.exercise_themes
    ]
    bp, course = _with_blueprint(course, patterns=patterns, exercise_themes=themes)
    errors = validate_blueprint(bp, course)
    assert any("midterm-2023-corr" in e and "no occurrence" in e for e in errors)
    assert not any("final-2022-corr" in e for e in errors)


def test_validate_flags_correction_without_exam_kind():
    course = load_course(FIXTURE)
    docs = [*course.manifest.docs, SourceDoc(id="orphan-corr", kind="exam_correction", pdf="x.pdf")]
    course = course.model_copy(update={"manifest": course.manifest.model_copy(update={"docs": docs})})
    errors = validate_blueprint(course.blueprint, course)
    assert any("orphan-corr" in e and "exam_kind" in e for e in errors)


def test_frequency_counts_exams_not_occurrences():
    course = load_course(FIXTURE)
    patterns = list(course.blueprint.patterns)
    mv = patterns[1]
    assert mv.id == "mean-variance"
    twice = mv.model_copy(
        update={
            "occurrences": [
                Occurrence(doc="final-2022-corr", item="1.1", points=2),
                Occurrence(doc="final-2022-corr", item="1.3", points=1),
            ]
        }
    )
    patterns[1] = twice
    bp, course = _with_blueprint(course, patterns=patterns)
    assert frequency(bp, course, "mean-variance", "final") == (1, 2)
    assert frequency(bp, course, "mean-variance", "midterm") == (0, 1)


def test_frequency_fixture_and_unknown_pattern():
    course = load_course(FIXTURE)
    bp = course.blueprint
    assert frequency(bp, course, "mean-variance", "final") == (2, 2)
    assert frequency(bp, course, "mean-variance", "midterm") == (1, 1)
    assert frequency(bp, course, "confidence-interval", "final") == (1, 2)
    assert frequency(bp, course, "confidence-interval", "unknown-kind") == (0, 0)
    with pytest.raises(ValueError, match="nope"):
        frequency(bp, course, "nope", "final")


def test_markdown_sorted_by_final_frequency():
    course = load_course(FIXTURE)
    md = render_markdown(course.blueprint, course)
    lines = md.splitlines()
    mean = "- **Moyenne et variance** (Question) final 2/2 · midterm 1/1 · ~2.3 pt — diviser par n au lieu de n-1"
    hist = "- **Tracer un histogramme** (Code) final 1/2 · midterm 0/1 · ~4 pt — oublier les étiquettes d'axes"
    assert mean in lines
    assert hist in lines
    assert lines.index(mean) < lines.index(hist)
    assert any("Statistiques descriptives" in ln and ln.startswith("#") for ln in lines)
    assert lines.index(hist) < next(i for i, ln in enumerate(lines) if "Estimation" in ln)
    # No pitfalls: no trailing dash.
    assert "- **Intervalle de confiance** (Question) final 1/2 · midterm 0/1 · ~4 pt" in lines


def test_markdown_columns_are_the_manifest_exam_kinds(course_dir):
    """Exam kinds are the papers' own words: columns and ranking follow them."""
    manifest = course_dir / "sources" / "manifest.yaml"
    text = manifest.read_text(encoding="utf-8")
    manifest.write_text(
        text.replace("exam_kind: final", "exam_kind: examen").replace("exam_kind: midterm", "exam_kind: partiel"),
        encoding="utf-8",
    )
    course = load_course(course_dir)
    md = render_markdown(course.blueprint, course)
    lines = md.splitlines()
    mean = "- **Moyenne et variance** (Question) examen 2/2 · partiel 1/1 · ~2.3 pt — diviser par n au lieu de n-1"
    hist = "- **Tracer un histogramme** (Code) examen 1/2 · partiel 0/1 · ~4 pt — oublier les étiquettes d'axes"
    assert mean in lines and hist in lines
    assert lines.index(mean) < lines.index(hist)  # ranked by the kind with the most papers
    assert "final" not in md and "midterm" not in md


def test_markdown_shows_only_the_kinds_present():
    toy = Path(__file__).parent.parent / "examples" / "toy-course" / "course"
    course = load_course(toy)
    md = render_markdown(course.blueprint, course)
    assert "final 2/2" in md and "midterm" not in md


def test_header_check_reports_missing_keys_and_year_placeholder(course_dir):
    path = course_dir / "course.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    del data["formats"]["final"]["header"]["rules"]
    data["formats"]["midterm"]["header"]["year_label"] = "Année"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    errors = check_course(load_course(course_dir))
    assert any("final" in e and "rules" in e for e in errors)
    assert any("midterm" in e and "{year}" in e for e in errors)


def test_cli_course_check_ok_and_failing(course_dir, capsys):
    assert main(["course", "check", str(course_dir)]) == 0
    bp = course_dir / "blueprint.json"
    bp.write_text(bp.read_text(encoding="utf-8").replace('"final-2023-corr", "item": "2.1"', '"ghost", "item": "2.1"'), encoding="utf-8")
    capsys.readouterr()
    assert main(["course", "check", str(course_dir)]) == 1
    assert "ghost" in capsys.readouterr().err


def _set_course(course_dir: Path, **changes) -> None:
    path = course_dir / "course.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data.update(changes)
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


def test_exam_labels_fall_back_to_english(course_dir):
    _set_course(course_dir, language="de", labels={"exercise": "Aufgabe"})
    labels = exam_labels(load_course(course_dir).config)
    assert labels["exercise"] == "Aufgabe" and labels["question"] == "Question"
    assert labels["duration_line"] == "Duration: {d}"


def test_course_check_warns_about_missing_labels_for_another_language(course_dir, capsys):
    _set_course(course_dir, language="de", labels={"exercise": "Aufgabe"})
    course = load_course(course_dir)
    [warning] = course_warnings(course)
    assert "'de'" in warning and "question" in warning and "English" in warning
    assert main(["course", "check", str(course_dir)]) == 0
    captured = capsys.readouterr()
    assert captured.err.startswith("warning: language 'de'") and "course OK" in captured.out


def test_course_check_no_warning_for_fr_en_or_complete_labels(course_dir):
    assert course_warnings(load_course(course_dir)) == []  # fr, no labels
    _set_course(course_dir, language="en")
    assert course_warnings(load_course(course_dir)) == []
    full = {key: key.upper() for key in DEFAULT_LABELS["en"]}
    _set_course(course_dir, language="de", labels=full)
    assert course_warnings(load_course(course_dir)) == []


def test_cli_course_check_missing_config(tmp_path, capsys):
    assert main(["course", "check", str(tmp_path)]) == 1
    assert "course.yaml" in capsys.readouterr().err


def test_cli_blueprint_md_writes_file(course_dir):
    assert main(["blueprint", "md", str(course_dir)]) == 0
    text = (course_dir / "blueprint.md").read_text(encoding="utf-8")
    assert "**Moyenne et variance**" in text


def test_cli_blueprint_md_without_blueprint(course_dir, capsys):
    (course_dir / "blueprint.json").unlink()
    assert main(["blueprint", "md", str(course_dir)]) == 1
    assert "blueprint.json" in capsys.readouterr().err


def test_source_doc_meta_coerces_scalars():
    doc = SourceDoc(
        id="d", kind="chapter", pdf="a.pdf", meta={"chapter": 3, "year": 2024, "x": 1.5, "s": "t"}
    )
    assert doc.meta == {"chapter": "3", "year": "2024", "x": "1.5", "s": "t"}
    with pytest.raises(ValidationError):
        SourceDoc(id="d", kind="chapter", pdf="a.pdf", meta={"bad": [1, 2]})


@pytest.mark.parametrize("bad", ["a/b", ".hidden", "..", "", "-x", "a b", "a\\b"])
def test_source_doc_rejects_bad_ids(bad):
    with pytest.raises(ValidationError) as exc:
        SourceDoc(id=bad, kind="chapter", pdf="a.pdf")
    assert repr(bad) in str(exc.value) or bad in str(exc.value)


@pytest.mark.parametrize("good", ["ch1", "final-2022-corr", "a.b_c-1", "7zip"])
def test_source_doc_accepts_good_ids(good):
    assert SourceDoc(id=good, kind="chapter", pdf="a.pdf").id == good


# --- slides in the blueprint ------------------------------------------------------

TRIMMED = Pattern(
    id="trimmed-mean",
    kind="question",
    chapter=1,
    title="Moyenne tronquée",
    description="Calculer la moyenne après avoir retiré les valeurs extrêmes.",
    refs=["ch1-slides p. 12"],
    source="slides",
)


def _with_slides(course: Course, *extra: Pattern) -> tuple[Blueprint, Course]:
    """The fixture once the slides are read: chapter 1 gets notation, an out-of-scope
    topic and a taught-never-asked pattern; the histogram code is no longer taught
    (out of scope, not in the slides); the confidence interval is not in the slides."""
    ch1, ch2 = course.blueprint.chapters
    ch1 = ch1.model_copy(update={"notation": ["$\\bar x$ : moyenne empirique"], "out_of_scope": ["Moyenne pondérée"]})
    hist, mean, ci = course.blueprint.patterns
    hist = hist.model_copy(update={"out_of_scope": True, "in_slides": False})
    ci = ci.model_copy(update={"in_slides": False})
    return _with_blueprint(course, chapters=[ch1, ch2], patterns=[hist, mean, ci, TRIMMED, *extra])


def test_slides_pattern_without_occurrence_and_out_of_scope_pattern_validate():
    bp, course = _with_slides(load_course(FIXTURE))
    assert validate_blueprint(bp, course) == []
    assert check_course(course) == []


def test_slides_pattern_with_an_occurrence_is_refused():
    asked = TRIMMED.model_copy(
        update={"occurrences": [Occurrence(doc="final-2022-corr", item="1.1", points=2)]}
    )
    bp, course = _with_slides(load_course(FIXTURE))
    bp, course = _with_blueprint(course, patterns=[*bp.patterns[:3], asked])
    [error] = validate_blueprint(bp, course)
    assert "trimmed-mean" in error and "slides" in error and "occurrences" in error


def test_exams_pattern_still_needs_its_correction_docs():
    ghost = Occurrence(doc="ghost-corr", item="1.1", points=2)
    bp, course = _with_slides(load_course(FIXTURE))
    mean = bp.patterns[1].model_copy(update={"occurrences": [*bp.patterns[1].occurrences, ghost]})
    bp, course = _with_blueprint(course, patterns=[bp.patterns[0], mean, *bp.patterns[2:]])
    assert any("ghost-corr" in e and "mean-variance" in e for e in validate_blueprint(bp, course))


def test_frequency_of_a_slides_pattern_is_none_of_the_papers():
    bp, course = _with_slides(load_course(FIXTURE))
    assert frequency(bp, course, "trimmed-mean", "final") == (0, 2)
    assert frequency(bp, course, "trimmed-mean", "midterm") == (0, 1)
    asked = TRIMMED.model_copy(
        update={"id": "asked", "occurrences": [Occurrence(doc="final-2022-corr", item="1.1", points=2)]}
    )
    bp, course = _with_slides(load_course(FIXTURE), asked)
    assert frequency(bp, course, "asked", "final") == (0, 2)


def test_markdown_slides_sections():
    bp, course = _with_slides(load_course(FIXTURE))
    lines = render_markdown(bp, course).splitlines()
    ch1 = lines.index("## Chapter 1 — Statistiques descriptives")
    ch2 = lines.index("## Chapter 2 — Estimation")
    assert lines[ch1:ch2] == [
        "## Chapter 1 — Statistiques descriptives",
        "",
        "- **Moyenne et variance** (Question) final 2/2 · midterm 1/1 · ~2.3 pt — diviser par n au lieu de n-1",
        "",
        "### Notation",
        "",
        "- $\\bar x$ : moyenne empirique",
        "",
        "### Taught, never asked",
        "",
        "- **Moyenne tronquée** (Question)",
        "",
        "### Out of scope",
        "",
        "- Moyenne pondérée",
        "- **Tracer un histogramme** (Code) final 1/2 · midterm 0/1 · ~4 pt · not in this year's slides"
        " — oublier les étiquettes d'axes",
        "",
    ]
    assert lines[ch2:] == [
        "## Chapter 2 — Estimation",
        "",
        "- **Intervalle de confiance** (Question) final 1/2 · midterm 0/1 · ~4 pt · not in this year's slides",
    ]


def test_markdown_unchanged_without_slides():
    toy = Path(__file__).parent.parent / "examples" / "toy-course" / "course"
    course = load_course(toy)
    assert render_markdown(course.blueprint, course) == (toy / "blueprint.md").read_text(encoding="utf-8")


OLD_MAP = {1: "old one", 2: "old two", 3: "old three.", 4: "old four", 5: "old five."}


def test_level_text_on_old_map(course_dir):
    _set_course(course_dir, difficulty=OLD_MAP)
    config = load_course(course_dir).config
    assert [level_text(config, n) for n in range(1, 9)] == [
        "old one", "old one", "old two", "old two", "old three.", "old three.", "old four", "old five."]
    assert level_text(config, 9) == "old five. Beyond that: " + DEFAULT_DIFFICULTY[9]
    assert level_text(config, 10) == "old five. Beyond that: " + DEFAULT_DIFFICULTY[10]
    assert level_text(config, 3, scale=5) == "old three."  # an old exam on an old map


def test_level_text_on_new_map_and_without_map(course_dir):
    config = load_course(course_dir).config  # the fixture has ten levels
    assert level_text(config, 7) == config.difficulty[7]
    assert level_text(config, 3, scale=5) == config.difficulty[5]  # old 3 = like the real papers
    _set_course(course_dir, difficulty={})
    assert level_text(load_course(course_dir).config, 8) == DEFAULT_DIFFICULTY[8]
    with pytest.raises(ValueError, match="not a level of scale 5"):
        level_text(config, 6, scale=5)
    with pytest.raises(ValueError, match="not a level of scale 10"):
        level_text(config, 11)


def test_course_check_old_map_warns_new_map_clean_other_errors(course_dir, capsys):
    new = load_course(course_dir)
    assert course_warnings(new) == [] and check_course(new) == []

    _set_course(course_dir, difficulty=OLD_MAP)
    old = load_course(course_dir)
    assert course_warnings(old) == [
        "difficulty: course.yaml uses the old 1\u20135 scale; rewrite it with 10 levels (5 = like the real papers)"]
    assert check_course(old) == []
    capsys.readouterr()
    assert main(["course", "check", str(course_dir)]) == 0
    assert "old 1\u20135 scale" in capsys.readouterr().err

    for keys in ({1: "a", 2: "b", 3: "c"}, {n: "x" for n in range(1, 8)}, {n: "x" for n in range(0, 6)}):
        _set_course(course_dir, difficulty=keys)
        errors = check_course(load_course(course_dir))
        assert any(e.startswith("difficulty: levels") for e in errors), keys


# --- forge blueprint inventory -------------------------------------------------------


def _inventory(tmp_path: Path, *rows: str) -> Path:
    path = tmp_path / "inventory.tsv"
    path.write_text("".join(row.replace(" ", "\t") + "\n" for row in rows), encoding="utf-8")
    return path


def test_inventory_prints_points_and_gaps_per_exercise(tmp_path, capsys):
    inv = _inventory(tmp_path, "final-2023-corr 1.2 2 question", "final-2022-corr 3.1 3 code",
                     "final-2022-corr 1.1 1,5 question", "final-2023-corr 1.4 1 question", "final-2022-corr 10.1 1 code")

    assert main(["blueprint", "inventory", str(inv)]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "final-2022-corr exercise 1: 1 item, 1.5 pt",
        "final-2022-corr exercise 3: 1 item, 3 pt",
        "final-2022-corr exercise 10: 1 item, 1 pt",
        "final-2023-corr exercise 1: 2 items, 3 pt, missing: 1.1, 1.3",
    ]


@pytest.mark.parametrize("rows, message", [
    (["final-2022-corr 1.1 2"], "expected 4 tab-separated fields"),
    (["final-2022-corr 1.1 two question"], "points 'two' is not a number"),
    (["final-2022-corr 1.1 2 essay"], "kind 'essay' is not question or code"),
    (["final-2022-corr 1.1 2 question", "final-2022-corr 1.1 1 question"], "given twice: final-2022-corr 1.1"),
    ([], "no item"),
])
def test_inventory_refuses_a_bad_inventory(tmp_path, capsys, rows, message):
    assert main(["blueprint", "inventory", str(_inventory(tmp_path, *rows))]) == 1
    assert message in capsys.readouterr().err


def test_inventory_coverage_against_the_blueprint(tmp_path, course_dir, capsys):
    full = ["final-2022-corr 1.1 2 question", "final-2022-corr 3.1 3 code", "final-2023-corr 1.2 2 question",
            "final-2023-corr 2.1 2 question", "midterm-2023-corr 1.1 2 question"]
    assert main(["blueprint", "inventory", str(_inventory(tmp_path, *full)), "--course", str(course_dir)]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        "coverage OK: 5 items, each one occurrence of a pattern of its kind")

    bad = ["final-2022-corr 1.1 2 question", "final-2022-corr 3.1 3 question", "final-2023-corr 1.2 2 question",
           "final-2023-corr 2.1 2 question", "final-2023-corr 2.2 1 question"]
    path = course_dir / "blueprint.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"item": "2.1"', '"item": "1.2"'), encoding="utf-8")
    assert main(["blueprint", "inventory", str(_inventory(tmp_path, *bad)), "--course", str(course_dir)]) == 1
    err = capsys.readouterr().err.splitlines()
    assert err == [
        "error: missing from the blueprint: final-2023-corr 2.1, final-2023-corr 2.2",
        "error: not in the inventory: midterm-2023-corr 1.1",
        "error: in more than one occurrence: final-2023-corr 1.2",
        "error: of another kind than in the inventory: final-2022-corr 3.1",
    ]


def test_inventory_without_a_blueprint_fails(tmp_path, capsys):
    inv = _inventory(tmp_path, "final-2022-corr 1.1 2 question")
    assert main(["blueprint", "inventory", str(inv), "--course", str(tmp_path / "nowhere")]) == 1
    assert "blueprint.json" in capsys.readouterr().err
