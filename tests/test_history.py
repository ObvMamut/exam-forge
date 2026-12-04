import json
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import yaml

from forge.cli import main
from forge.course import load_course
from forge.exam import history, sit
from forge.exam.history import HistoryEntry, recent, record
from forge.exam.spec import load_spec
from forge.exam.verify import verify_exam

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def spec():
    return load_spec(FIXTURES / "exam_ok" / "spec.yaml")


def test_record_creates_file(tmp_path, spec):
    history = tmp_path / "exams" / "history.json"
    exam_dir = tmp_path / "exams" / "2026-12-02_final_d3"
    exam_dir.mkdir(parents=True)

    record(history, spec, exam_dir)

    data = json.loads(history.read_text(encoding="utf-8"))
    assert len(data) == 1
    entry = HistoryEntry.model_validate(data[0])
    assert entry.dir == "2026-12-02_final_d3"
    assert (entry.kind, entry.difficulty, entry.seed) == ("final", 3, 7)
    assert entry.context_summary == spec.context_summary
    assert entry.patterns == ["mean-variance", "histogram-code", "confidence-interval"]
    assert entry.created.startswith("20")


def test_history_recent_contexts(tmp_path, spec):
    history = tmp_path / "history.json"
    for k in range(1, 4):
        exam_dir = tmp_path / f"exam{k}"
        exam_dir.mkdir()
        record(history, spec.model_copy(update={"context_summary": f"context {k}", "seed": k}), exam_dir)

    last_two = recent(history, n=2)

    assert [e.context_summary for e in last_two] == ["context 3", "context 2"]
    assert [e.seed for e in last_two] == [3, 2]


def test_recent_without_history_is_empty(tmp_path):
    assert recent(tmp_path / "history.json") == []


def test_record_same_dir_replaces_entry(tmp_path, spec):
    history = tmp_path / "history.json"
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    record(history, spec, first)
    record(history, spec, second)

    record(history, spec.model_copy(update={"context_summary": "fixed"}), first)

    entries = recent(history, n=10)
    assert [e.dir for e in entries] == ["a", "b"]
    assert entries[0].context_summary == "fixed"


def test_record_is_atomic(tmp_path, spec, monkeypatch):
    history_path = tmp_path / "history.json"
    exam_dir = tmp_path / "a"
    exam_dir.mkdir()
    record(history_path, spec, exam_dir)
    before = history_path.read_text(encoding="utf-8")

    def broken_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(history.os, "replace", broken_replace)
    with pytest.raises(OSError, match="disk full"):
        record(history_path, spec.model_copy(update={"context_summary": "new"}), exam_dir)

    assert history_path.read_text(encoding="utf-8") == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a", "history.json"]


def verified_exam(dest: Path) -> Path:
    shutil.copytree(FIXTURES / "exam_ok", dest)
    assert verify_exam(dest, load_course(FIXTURES / "course_min")).ok
    return dest


def test_cli_history_add_requires_verify_log(tmp_path, capsys):
    exam_dir = tmp_path / "exams" / "x"
    shutil.copytree(FIXTURES / "exam_ok", exam_dir)

    assert main(["history", "add", str(exam_dir)]) == 1
    assert "run forge verify first" in capsys.readouterr().err
    assert not (tmp_path / "exams" / "history.json").exists()


def test_cli_history_add_refuses_stale_verify_log(tmp_path, capsys):
    exam_dir = verified_exam(tmp_path / "exams" / "x")
    with (exam_dir / "spec.yaml").open("a", encoding="utf-8") as f:
        f.write("\n# edited after verify\n")

    assert main(["history", "add", str(exam_dir)]) == 1
    assert "changed after verify.log" in capsys.readouterr().err
    assert not (tmp_path / "exams" / "history.json").exists()


def test_cli_history_add_then_recent(tmp_path, monkeypatch, capsys):
    exams = tmp_path / "exams"
    exam_dir = verified_exam(exams / "2026-12-02_final_d3")
    monkeypatch.chdir(tmp_path)

    assert main(["history", "add", str(exam_dir)]) == 0
    assert (exams / "history.json").is_file()
    capsys.readouterr()

    assert main(["history", "recent", "-n", "1"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert [e["dir"] for e in printed] == ["2026-12-02_final_d3"]
    assert printed[0]["patterns"] == ["mean-variance", "histogram-code", "confidence-interval"]


def test_cli_history_add_bad_spec_fails(tmp_path, capsys):
    exam_dir = tmp_path / "exams" / "broken"
    exam_dir.mkdir(parents=True)
    (exam_dir / "spec.yaml").write_text("course: X\n", encoding="utf-8")

    assert main(["history", "add", str(exam_dir)]) == 1
    assert "error" in capsys.readouterr().err
    assert not (tmp_path / "exams" / "history.json").exists()


def test_old_entries_load_unsat(tmp_path):
    history = tmp_path / "history.json"
    old = {"dir": "a", "kind": "final", "difficulty": 3, "seed": 1, "context_summary": "c",
           "patterns": ["p"], "created": "2026-01-01T10:00:00+01:00"}
    history.write_text(json.dumps([old]), encoding="utf-8")
    assert recent(history)[0].sat is False


def sat_exam(tmp_path, monkeypatch, exam_dir: Path | None = None):
    """A verified exam (``exam_dir``, else the fixture's) the solver (a fake claude) sat;
    ``sat()`` records it and says whether it was sat."""
    exam_dir = exam_dir or verified_exam(tmp_path / "exams" / "x")
    course = FIXTURES / "course_min"
    history_file = tmp_path / "exams" / "history.json"
    answers = json.dumps({"1.1": {"value": 4.92, "text": "", "code": None}})
    real_run = subprocess.run

    def fake_claude(argv, **kwargs):  # the solver, answering without a real claude
        if argv[0] != "claude":
            return real_run(argv, **kwargs)
        return subprocess.CompletedProcess(argv, 0, stdout=answers, stderr="")

    monkeypatch.setattr(sit.subprocess, "run", fake_claude)
    assert main(["exam", "sit", str(exam_dir), "--course", str(course)]) == 0

    def sat() -> bool:
        assert main(["history", "add", str(exam_dir)]) == 0
        return json.loads(history_file.read_text(encoding="utf-8"))[-1]["sat"]

    return exam_dir, course, sat


def edit_and_verify(exam_dir: Path, course: Path, change) -> None:
    path = exam_dir / "spec.yaml"
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(spec)
    path.write_text(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False), encoding="utf-8")
    report = verify_exam(exam_dir, load_course(course))
    assert report.ok, report.text()


def test_cli_history_add_records_whether_the_verified_exam_was_sat(tmp_path, monkeypatch, capsys):
    exam_dir = verified_exam(tmp_path / "exams" / "x")
    course = FIXTURES / "course_min"
    history_file = tmp_path / "exams" / "history.json"
    assert main(["history", "add", str(exam_dir)]) == 0
    assert json.loads(history_file.read_text(encoding="utf-8"))[-1]["sat"] is False  # no sit.json
    reply = tmp_path / "reply.txt"
    reply.write_text(json.dumps({"1.1": {"value": 4.92, "text": "", "code": None}}), encoding="utf-8")
    assert main(["exam", "sit", str(exam_dir), "--course", str(course), "--reply", str(reply)]) == 0
    assert main(["history", "add", str(exam_dir)]) == 0
    assert json.loads(history_file.read_text(encoding="utf-8"))[-1]["sat"] is False  # not the solver's sit

    exam_dir, course, sat = sat_exam(tmp_path / "second", monkeypatch)
    assert sat() is True
    capsys.readouterr()


def item(spec, ex: int, pos: int) -> dict:
    return spec["exercises"][ex]["body"][pos]


def layout_and_correction_edits(spec) -> None:
    """Nothing the solver reads or is scored on: layout, solution, marking, hint, ref, trap."""
    spec["exercises"][1]["body"].insert(0, {"kind": "text", "body": "\\newpage"})
    spec["exercises"][1]["body"][1]["keep_with_next"] = True
    q = item(spec, 0, 1)
    q["prompt"] += "\\vspace{1cm}"
    q["space"] = "L"
    q["solution"] += " (fin)"
    q["hint"] += " Puis la racine."
    q["marking"][0]["for"] += ", avec l'unité"
    q["ref"] += ", éq. (2)"
    q["trap"] += " Ou oublier la racine."
    item(spec, 0, 0)["width"] = 0.5
    item(spec, 0, 2)["pattern"] = "mean-variance"


def scoring_rewrites(spec) -> None:
    """Edits scoring cannot tell: a comment in a reference code's body, an answer key
    written another way for the same value, a data check (verify's alone)."""
    code = item(spec, 0, 2)
    code["code"] = code["code"].replace("    return x - np.mean(x)\n", "    # les écarts\n    return x - np.mean(x)\n")
    code["data_checks"] = [{"expr": "moyenne", "expect": "np.sum(duree) / len(duree)"}]
    item(spec, 0, 1)["answer"] = "(ecart_type)"


@pytest.mark.parametrize("edits", [layout_and_correction_edits, scoring_rewrites], ids=["layout-correction", "scoring"])
def test_a_sit_survives_edits_the_solver_could_not_see(tmp_path, monkeypatch, edits):
    exam_dir, course, sat = sat_exam(tmp_path, monkeypatch)
    edit_and_verify(exam_dir, course, edits)
    assert sat() is True


def test_a_sit_survives_an_edit_of_the_authors_own_layout_macro(tmp_path, monkeypatch):
    def macro(cm: str):
        def change(spec):
            q = item(spec, 0, 1)
            q["prompt"] = q["prompt"].split("\\corrNeed")[0] + f"\\corrNeed{{{cm}}}"
        return change

    exam_dir = verified_exam(tmp_path / "exams" / "x")
    edit_and_verify(exam_dir, FIXTURES / "course_min", macro("11.5cm"))
    exam_dir, course, sat = sat_exam(tmp_path, monkeypatch, exam_dir)
    edit_and_verify(exam_dir, course, macro("12cm"))
    assert sat() is True
    edit_and_verify(exam_dir, course, lambda spec: item(spec, 0, 1).update(prompt=item(spec, 0, 1)["prompt"] + " Arrondir."))
    assert sat() is False


@pytest.mark.parametrize(
    "change",
    [
        lambda spec: item(spec, 1, 1).update(prompt=item(spec, 1, 1)["prompt"].replace("<< v.niveau | int >>",
                                                                                      "<< (v.niveau - 5) | int >>")),
        lambda spec: item(spec, 0, 1).update(answer="round(ecart_type, 2)"),
        lambda spec: item(spec, 0, 1)["checks"][2].update(expect="df.shape[0]"),
        lambda spec: item(spec, 0, 2)["checks"][2].update(expect="[-2.0, -1.0, 3.0000001]", rel=1e-3),
        lambda spec: spec["exercises"][0].update(intro=spec["exercises"][0]["intro"] + " Bonne chance."),
    ],
    ids=["number-in-a-question", "answer-key", "question-check", "code-check", "intro-text"],
)
def test_a_sit_goes_stale_when_what_the_solver_saw_or_was_scored_on_changes(tmp_path, monkeypatch, change):
    exam_dir, course, sat = sat_exam(tmp_path, monkeypatch)
    edit_and_verify(exam_dir, course, change)
    assert sat() is False


# --- forge history reserve -----------------------------------------------------------


def reserve_cli(exams: Path, name: str, patterns: list[str], functions: list[str], seed: int = 11) -> int:
    return main(["history", "reserve", str(exams / name), "--kind", "final", "-d", "3", "--seed", str(seed),
                 "--patterns", *patterns, "--functions", *functions, "--context", f"plan {name}"])


def test_reserve_records_a_planned_entry_that_add_replaces(tmp_path, capsys):
    exams = tmp_path / "exams"
    assert reserve_cli(exams, "x", ["mean-variance", "histogram-code", "confidence-interval"], ["centrer"]) == 0
    assert (exams / "x").is_dir()
    [entry] = history.load_entries(exams / "history.json")
    assert (entry.dir, entry.planned, entry.functions, entry.sat) == ("x", True, ["centrer"], False)
    assert entry.patterns == ["mean-variance", "histogram-code", "confidence-interval"]

    shutil.rmtree(exams / "x")
    verified_exam(exams / "x")  # the exam is written, then verified
    assert main(["history", "add", str(exams / "x")]) == 0
    [entry] = history.load_entries(exams / "history.json")
    assert (entry.dir, entry.planned, entry.functions) == ("x", False, ["centrer"])
    capsys.readouterr()


def test_add_warns_when_the_spec_scale_is_not_the_plans(tmp_path, capsys):
    """A spec that forgot ``scale: 10`` would be recorded on the old 1-5 scale (d3/5): add warns."""
    exams = tmp_path / "exams"
    assert reserve_cli(exams, "x", ["mean-variance"], []) == 0  # planned on scale 10, d3
    shutil.rmtree(exams / "x")
    verified_exam(exams / "x")  # its spec.yaml has no scale: 5
    capsys.readouterr()
    assert main(["history", "add", str(exams / "x")]) == 0
    err = capsys.readouterr().err
    assert err == (f"warning: {exams / 'x' / 'spec.yaml'} is on scale 5, its plan on scale 10: "
                   "the exam is recorded as d3/5; if it was meant on 10, write `scale: 10` in spec.yaml, then "
                   "forge verify and forge history add again\n")
    [entry] = history.load_entries(exams / "history.json")
    assert (entry.planned, entry.difficulty, entry.scale) == (False, 3, 5)
    # same scale, or no plan before: no warning
    assert main(["history", "add", str(exams / "x")]) == 0
    assert capsys.readouterr().err == ""
    assert reserve_cli(exams, "y", ["mean-variance"], []) == 0
    shutil.rmtree(exams / "y")
    verified_exam(exams / "y")
    spec = exams / "y" / "spec.yaml"
    spec.write_text(spec.read_text(encoding="utf-8").replace("difficulty: 3", "difficulty: 3\nscale: 10"),
                    encoding="utf-8")
    assert verify_exam(exams / "y", load_course(FIXTURES / "course_min")).ok
    capsys.readouterr()
    assert main(["history", "add", str(exams / "y")]) == 0
    assert capsys.readouterr().err == ""


def test_reserve_refuses_a_directory_another_run_took(tmp_path, capsys):
    exams = tmp_path / "exams"
    (exams / "taken").mkdir(parents=True)
    assert reserve_cli(exams, "taken", ["mean-variance"], []) == 1
    assert "exists: choose another directory" in capsys.readouterr().err
    assert history.load_entries(exams / "history.json") == []
    assert reserve_cli(exams, "mine", ["mean-variance"], []) == 0
    assert reserve_cli(exams, "mine", ["histogram-code"], []) == 0  # the same run plans again
    assert [e.patterns for e in history.load_entries(exams / "history.json")] == [["histogram-code"]]


def test_reserve_prints_what_the_plan_shares_with_the_last_exams(tmp_path, capsys):
    exams = tmp_path / "exams"
    assert reserve_cli(exams, "a", ["mean-variance", "histogram-code"], ["centrer"], seed=5) == 0
    capsys.readouterr()
    assert reserve_cli(exams, "b", ["histogram-code", "confidence-interval"], ["centrer", "reduire"], seed=5) == 0
    out = capsys.readouterr().out
    assert "patterns also in a (planned): histogram-code" in out
    assert "functions also in a (planned): centrer" in out
    assert "seed also in a (planned): 5" in out


def test_stats_marks_the_patterns_of_the_last_exams_planned_ones_included(tmp_path, capsys):
    toy = Path(__file__).parent.parent / "examples" / "toy-course" / "course"
    exams = tmp_path / "exams"
    assert reserve_cli(exams, "a", ["sample-mean", "least-squares-coefficients"], []) == 0
    capsys.readouterr()
    assert main(["exam", "stats", "final", "--course", str(toy), "--history", str(exams / "history.json")]) == 0
    out = capsys.readouterr().out
    assert re.search(r"least-squares-coefficients .* used: a \(planned\)$", out, re.M)
    assert re.search(r"sample-mean .* used: a \(planned\)$", out, re.M)
    assert "last exams (newest first): a (planned)" in out
    assert main(["exam", "stats", "final", "--course", str(toy), "--history", str(tmp_path / "none.json")]) == 0
    assert "used:" not in capsys.readouterr().out


def test_selfcheck_warns_about_a_function_name_of_another_exam(tmp_path, capsys):
    exams = tmp_path / "exams"
    assert reserve_cli(exams, "other", ["mean-variance"], ["centrer"]) == 0
    exam_dir = verified_exam(exams / "x")
    capsys.readouterr()
    assert main(["exam", "selfcheck", str(exam_dir)]) == 0
    assert "warning: Code 1.2: function centrer is also in other (planned) (history): name it differently" in (
        capsys.readouterr().out)
    assert reserve_cli(exams, "other", ["mean-variance"], ["moyenne_glissante"]) == 0
    capsys.readouterr()
    assert main(["exam", "selfcheck", str(exam_dir)]) == 0
    assert "centrer" not in capsys.readouterr().out


# --- forge history cancel, plans in recent, abandoned plans ------------------------------


def age(history_file: Path, name: str, hours: float) -> None:
    """Make the entry of ``name`` ``hours`` old."""
    data = json.loads(history_file.read_text(encoding="utf-8"))
    created = (datetime.now().astimezone() - timedelta(hours=hours)).isoformat(timespec="seconds")
    for entry in data:
        if entry["dir"] == name:
            entry["created"] = created
    history_file.write_text(json.dumps(data), encoding="utf-8")


def test_cancel_removes_a_plan_and_its_empty_directory(tmp_path, capsys):
    exams = tmp_path / "exams"
    assert reserve_cli(exams, "a", ["mean-variance"], ["centrer"]) == 0
    assert reserve_cli(exams, "b", ["mean-variance"], []) == 0
    (exams / "b" / "spec.yaml").write_text("kind: final\n", encoding="utf-8")
    capsys.readouterr()
    assert main(["history", "cancel", str(exams / "a")]) == 0
    assert "its plan and its empty directory are removed" in capsys.readouterr().out
    assert not (exams / "a").exists()
    assert main(["history", "cancel", str(exams / "b")]) == 0
    assert "the directory is not empty: kept" in capsys.readouterr().out
    assert (exams / "b" / "spec.yaml").is_file()
    assert history.load_entries(exams / "history.json") == []

    verified_exam(exams / "x")
    assert main(["history", "add", str(exams / "x")]) == 0
    capsys.readouterr()
    assert main(["history", "cancel", str(exams / "x")]) == 1
    assert "is a written exam, not a plan" in capsys.readouterr().err
    assert main(["history", "cancel", str(exams / "nowhere")]) == 1
    assert "is not in" in capsys.readouterr().err
    assert [e.dir for e in history.load_entries(exams / "history.json")] == ["x"]


def test_recent_marks_plans_and_leaves_abandoned_ones_out(tmp_path, capsys):
    exams = tmp_path / "exams"
    for name in ("old", "fresh"):
        assert reserve_cli(exams, name, ["mean-variance"], ["centrer"]) == 0
    age(exams / "history.json", "old", 25)
    capsys.readouterr()
    assert main(["history", "recent", "--history", str(exams / "history.json")]) == 0
    out, err = capsys.readouterr()
    assert [(e["dir"], e["planned"]) for e in json.loads(out)] == [("fresh", True)]
    assert "planned: fresh (reserved, not written yet)" in err
    assert "ignored: old: planned more than 24 hours ago and never written (abandoned)" in err

    assert reserve_cli(exams, "new", ["mean-variance"], ["centrer"]) == 0
    out = capsys.readouterr().out
    assert "also in fresh (planned)" in out and "also in old" not in out
    assert "ignored: old: planned more than 24 hours ago" in out


def test_an_abandoned_plan_marks_no_pattern_and_no_function_name(tmp_path, capsys):
    toy = Path(__file__).parent.parent / "examples" / "toy-course" / "course"
    exams = tmp_path / "exams"
    assert reserve_cli(exams, "old", ["sample-mean"], ["centrer"]) == 0
    age(exams / "history.json", "old", 30)
    exam_dir = verified_exam(exams / "x")
    capsys.readouterr()
    assert main(["exam", "stats", "final", "--course", str(toy), "--history", str(exams / "history.json")]) == 0
    out = capsys.readouterr().out
    assert "used:" not in out
    assert "ignored: old: planned more than 24 hours ago" in out
    assert main(["exam", "selfcheck", str(exam_dir)]) == 0
    assert "centrer" not in capsys.readouterr().out
    age(exams / "history.json", "old", 23)
    assert main(["exam", "selfcheck", str(exam_dir)]) == 0
    assert "function centrer is also in old (planned) (history)" in capsys.readouterr().out


def test_history_entry_without_scale_loads_as_5(tmp_path):
    path = tmp_path / "history.json"
    old = {"dir": "a", "kind": "final", "difficulty": 3, "seed": 1, "context_summary": "c",
           "patterns": ["p"], "created": "2026-01-01T10:00:00+01:00"}
    path.write_text(json.dumps([old]), encoding="utf-8")
    assert recent(path)[0].scale == 5


def test_record_copies_scale(tmp_path, spec):
    path = tmp_path / "history.json"
    for name, scale, level in (("a", 5, 3), ("b", 10, 8)):
        exam_dir = tmp_path / name
        exam_dir.mkdir()
        record(path, spec.model_copy(update={"scale": scale, "difficulty": level}), exam_dir)
    assert [(e.dir, e.difficulty, e.scale) for e in history.load_entries(path)] == [("a", 3, 5), ("b", 8, 10)]


def test_reserve_scale_defaults_to_10_and_is_checked(tmp_path, capsys):
    exams = tmp_path / "exams"
    assert main(["history", "reserve", str(exams / "x"), "--kind", "final", "-d", "8", "--seed", "1",
                 "--patterns", "p"]) == 0
    assert main(["history", "reserve", str(exams / "y"), "--kind", "final", "-d", "3", "--scale", "5",
                 "--seed", "2", "--patterns", "p"]) == 0
    assert [(e.dir, e.difficulty, e.scale) for e in history.load_entries(exams / "history.json")] == [
        ("x", 8, 10), ("y", 3, 5)]
    capsys.readouterr()
    assert main(["history", "reserve", str(exams / "z"), "--kind", "final", "-d", "8", "--scale", "5",
                 "--seed", "3", "--patterns", "p"]) == 1
    assert "not a level of scale 5" in capsys.readouterr().err
    assert not (exams / "z").exists()
    assert main(["history", "recent", "--history", str(exams / "history.json"), "-n", "1"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["scale"] == 5
