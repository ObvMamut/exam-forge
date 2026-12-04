"""TD exercise sheets as a source: the ``td`` and ``td_correction`` docs, ``Pattern.td_refs``,
``source: td`` patterns, and where they show (``blueprint md``, ``forge exam stats``)."""

import json
import shutil
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from forge.blueprint import Occurrence, frequency, render_markdown, validate_blueprint
from forge.cli import main
from forge.course import SourceDoc, SourceManifest, check_course, load_course, load_manifest

ROOT = Path(__file__).parent.parent
TOY = ROOT / "examples" / "toy-course" / "course"

TD_DOCS = """\
  - id: td-02
    kind: td
    pdf: ../course.pdf
    pages: [3, 3]
    meta: {chapter: 2}
  - id: td-02-corr
    kind: td_correction
    pdf: ../course.pdf
    pages: [3, 3]
    meta: {chapter: 2, sheet: td-02}
"""


def without_td(root: Path, extra_docs: list[dict] = ()) -> Path:
    """``root`` (a copy of the toy course) as it was before it had TD sheets: no sheet, no
    ``td_ref``, no ``td`` pattern, plus ``extra_docs``. Returns its pack folder."""
    course = root / "course"
    manifest = course / "sources" / "manifest.yaml"
    data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    data["docs"] = [d for d in data["docs"] if d["kind"] not in ("td", "td_correction")] + list(extra_docs)
    manifest.write_text(yaml.safe_dump(data, sort_keys=False, default_flow_style=None), encoding="utf-8")
    config = course / "course.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace("  - ../td.pdf\n", ""), encoding="utf-8")
    path = course / "blueprint.json"
    bp = json.loads(path.read_text(encoding="utf-8"))
    bp["patterns"] = [p for p in bp["patterns"] if p.get("source") != "td"]
    for p in bp["patterns"]:
        p.pop("td_refs", None)
    path.write_text(json.dumps(bp), encoding="utf-8")
    return course


@pytest.fixture
def toy(tmp_path: Path) -> Path:
    """A copy of the toy course without its own TD sheets, given a sheet (and its correction) on
    chapter 2, a TD-only pattern, and a TD exercise mapped to an existing exam pattern."""
    root = tmp_path / "toy"
    shutil.copytree(TOY.parent, root)
    course = without_td(root, yaml.safe_load("docs:\n" + TD_DOCS)["docs"])
    path = course / "blueprint.json"
    bp = json.loads(path.read_text(encoding="utf-8"))
    for p in bp["patterns"]:
        if p["id"] == "r-squared":
            p["td_refs"] = ["td-02#1", "td-02-corr#1"]
    bp["patterns"].append({
        "id": "residual-plot", "kind": "question", "chapter": 2, "title": "Read a residual plot",
        "description": "D", "source": "td", "td_refs": ["td-02#2"],
    })
    path.write_text(json.dumps(bp), encoding="utf-8")
    return course


def _doc(**fields) -> dict:
    return {"id": "td-01", "kind": "td", "pdf": "td1.pdf", **fields}


def test_manifest_td_needs_chapter():
    assert SourceDoc(**_doc(meta={"chapter": 3})).meta == {"chapter": "3"}
    for meta in ({}, {"chapter": "three"}, {"chapter": ""}):
        with pytest.raises(ValidationError, match="td-01.*chapter"):
            SourceDoc(**_doc(meta=meta))
    with pytest.raises(ValidationError, match="chapter"):
        SourceDoc(**_doc(kind="td_correction", meta={"sheet": "td-01"}))


def _manifest(*docs: dict) -> dict:
    return {"course_dir": Path("."), "docs": list(docs)}


def test_td_correction_needs_existing_sheet():
    sheet = _doc(meta={"chapter": 1})
    corr = _doc(id="td-01-corr", kind="td_correction", pdf="c.pdf", meta={"chapter": 1, "sheet": "td-01"})
    assert [d.id for d in SourceManifest(**_manifest(sheet, corr)).docs] == ["td-01", "td-01-corr"]
    with pytest.raises(ValidationError, match="td-01-corr.*sheet"):  # no sheet at all
        SourceDoc(**{**corr, "meta": {"chapter": 1}})
    with pytest.raises(ValidationError, match="td-01-corr.*'td-09'"):  # a sheet the manifest lacks
        SourceManifest(**_manifest(sheet, {**corr, "meta": {"chapter": 1, "sheet": "td-09"}}))
    chapter = {"id": "ch1", "kind": "chapter", "pdf": "n.pdf", "meta": {"chapter": 1}}
    with pytest.raises(ValidationError, match="td-01-corr.*'ch1'.*not a td"):  # a sheet that is no td doc
        SourceManifest(**_manifest(chapter, {**corr, "meta": {"chapter": 1, "sheet": "ch1"}}))


def test_old_manifest_and_blueprint_still_load(tmp_path):
    shutil.copytree(TOY.parent, tmp_path / "old")
    old = without_td(tmp_path / "old")
    course = load_course(old)
    assert check_course(course) == []
    assert all(p.td_refs == [] and p.source == "exams" for p in course.blueprint.patterns)
    assert "### Taught, never asked" not in render_markdown(course.blueprint, course)


def test_toy_course_has_td_sheets_and_patterns():
    course = load_course(TOY)
    assert check_course(course) == []
    docs = {d.id: d for d in course.manifest.docs}
    sheets = [d for d in docs.values() if d.kind == "td"]
    assert [d.meta["chapter"] for d in sheets] == ["1", "2", "3"]
    for d in docs.values():
        if d.kind == "td_correction":
            assert docs[d.meta["sheet"]].meta["chapter"] == d.meta["chapter"]
    by_id = {p.id: p for p in course.blueprint.patterns}
    assert by_id["least-squares-coefficients"].td_refs == ["td-02#1"]
    td_only = [p.id for p in course.blueprint.patterns if p.source == "td"]
    assert td_only == ["scale-change-effect", "line-through-mean-point", "margin-level-and-n"]
    assert all(by_id[i].occurrences == [] and by_id[i].td_refs for i in td_only)
    assert (TOY / "blueprint.md").read_text(encoding="utf-8") == render_markdown(course.blueprint, course)


def test_td_course_loads_and_checks_clean(toy):
    course = load_course(toy)
    assert [d.kind for d in course.manifest.docs][-2:] == ["td", "td_correction"]
    assert check_course(course) == []
    assert load_manifest(toy).docs[-1].meta == {"chapter": "2", "sheet": "td-02"}


def _errors(toy: Path, **pattern) -> list[str]:
    """validate_blueprint's errors once ``residual-plot`` has ``pattern``'s fields changed."""
    course = load_course(toy)
    bp = course.blueprint
    patterns = [p.model_copy(update=pattern) if p.id == "residual-plot" else p for p in bp.patterns]
    return validate_blueprint(bp.model_copy(update={"patterns": patterns}), course)


def test_td_pattern_needs_td_ref_and_no_occurrence(toy):
    assert _errors(toy) == []
    [error] = _errors(toy, td_refs=[])
    assert "residual-plot" in error and "td_ref" in error
    occurrence = Occurrence(doc="2024-final-correction", item="1.1", points=2)
    [error] = _errors(toy, occurrences=[occurrence])
    assert "residual-plot" in error and "'td'" in error and "occurrences" in error


@pytest.mark.parametrize("ref, message", [
    ("td-09#1", "unknown doc id 'td-09'"),
    ("ch01#1", "doc 'ch01' is a 'chapter', expected a td or td_correction"),
    ("td-02", "'#'"),
    ("td-02#", "label"),
    ("td-02#1 a", "label"),
    ("#1", "doc id"),
])
def test_td_ref_must_name_td_doc(toy, ref, message):
    [error] = _errors(toy, td_refs=[ref])
    assert "residual-plot" in error and message in error


def test_td_ref_may_name_the_correction_and_an_exam_pattern_may_carry_one(toy):
    course = load_course(toy)
    by_id = {p.id: p for p in course.blueprint.patterns}
    assert by_id["r-squared"].td_refs == ["td-02#1", "td-02-corr#1"]
    assert validate_blueprint(course.blueprint, course) == []
    bad = by_id["sample-mean"].model_copy(update={"td_refs": ["2024-final-correction#1"]})
    [error] = validate_blueprint(course.blueprint.model_copy(update={"patterns": [bad]}), course)
    assert "sample-mean" in error and "exam_correction" in error


def test_td_never_counts_in_the_frequency(toy):
    course = load_course(toy)
    assert frequency(course.blueprint, course, "residual-plot", "final") == (0, 2)
    assert frequency(course.blueprint, course, "r-squared", "final") == (2, 2)  # its td_refs add nothing


def test_markdown_marks_td_patterns_and_td_practice(toy):
    course = load_course(toy)
    lines = render_markdown(course.blueprint, course).splitlines()
    [r2] = [line for line in lines if "coefficient of determination" in line.lower()]
    assert "· ~2 pt · TD: 2 — Giving r instead of R^2" in r2
    taught = lines.index("### Taught, never asked")
    assert lines[taught + 2] == "- **Read a residual plot** (Question) · td · TD: 1"


def stats(capsys, course: Path, *extra: str) -> tuple[int, str, str]:
    code = main(["exam", "stats", "final", "--course", str(course), "--history", "/nonexistent/history.json", *extra])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_stats_shows_td_practice(toy, capsys):
    code, out, _ = stats(capsys, toy)
    assert code == 0
    [row] = [line for line in out.splitlines() if " r-squared " in line]
    assert row.rstrip().endswith("TD: 2")
    assert "residual-plot" not in out.split("slides, per chapter")[0]  # no paper asks it
    assert "only in the TDs: residual-plot" in out
    # scoped to the TD source: what the sheets practise, the TD-only pattern (marked td) and the
    # paper pattern a sheet exercise practises (with its frequency); no pattern no sheet practises
    code, out, _ = stats(capsys, toy, "--sources", "td")
    assert code == 0
    assert "scope: sources: td" in out
    [row] = [line for line in out.splitlines() if " residual-plot " in line]
    assert " td " in row and row.rstrip().endswith("TD: 1")
    [row] = [line for line in out.splitlines() if " r-squared " in line]
    assert "final 2/2" in row and row.rstrip().endswith("TD: 2")
    assert "least-squares-coefficients" not in out
    # exams and td together: the exam pattern shows its frequency and its TD practice
    _, out, _ = stats(capsys, toy, "--chapters", "2", "--sources", "exams,td")
    [row] = [line for line in out.splitlines() if " r-squared " in line]
    assert "final 2/2" in row and row.rstrip().endswith("TD: 2")
    assert " residual-plot " in out


def test_selfcheck_scope_sees_td_patterns(toy):
    from forge.exam.selfcheck import _scope_problems
    from forge.exam.spec import Scope

    course = load_course(toy)

    class Spec:  # only .scope is read
        scope = Scope(sources=["exams"])

    class Item:
        pattern = "residual-plot"

    [problem] = _scope_problems(Spec, course.blueprint, [("2.1", None, Item)])
    assert "from source td, outside the scope (sources exams)" in problem
    Spec.scope = Scope(sources=["td"])
    assert _scope_problems(Spec, course.blueprint, [("2.1", None, Item)]) == []

    class Practised:  # a paper pattern a sheet exercise practises: in a td scope
        pattern = "r-squared"

    class Unpractised:  # a paper pattern no sheet practises: outside it
        pattern = "least-squares-coefficients"

    [problem] = _scope_problems(Spec, course.blueprint, [("1.1", None, Practised), ("1.2", None, Unpractised)])
    assert problem == ("1.2: pattern 'least-squares-coefficients' is from source exams, which no TD sheet "
                       "practises, outside the scope (sources td)")


def test_in_sources_td_means_practised_in_the_sheets(toy):
    from forge.exam.spec import in_sources

    by_id = {p.id: p for p in load_course(toy).blueprint.patterns}
    assert in_sources(by_id["residual-plot"], ["td"]) and in_sources(by_id["r-squared"], ["td"])
    assert not in_sources(by_id["least-squares-coefficients"], ["td"])
    assert in_sources(by_id["r-squared"], ["exams"]) and not in_sources(by_id["residual-plot"], ["exams", "slides"])
    assert all(in_sources(p, []) and in_sources(p, None) for p in by_id.values())  # no restriction
