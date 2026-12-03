import json
import shutil
import subprocess
from pathlib import Path

import pytest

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


def test_cli_history_add_records_whether_the_verified_exam_was_sat(tmp_path, monkeypatch, capsys):
    exam_dir = verified_exam(tmp_path / "exams" / "x")
    course = FIXTURES / "course_min"
    history_file = tmp_path / "exams" / "history.json"
    answers = json.dumps({"1.1": {"value": 4.92, "text": "", "code": None}})

    def sat() -> bool:
        assert main(["history", "add", str(exam_dir)]) == 0
        return json.loads(history_file.read_text(encoding="utf-8"))[-1]["sat"]

    assert sat() is False  # no sit.json
    reply = tmp_path / "reply.txt"
    reply.write_text(answers, encoding="utf-8")
    assert main(["exam", "sit", str(exam_dir), "--course", str(course), "--reply", str(reply)]) == 0
    assert sat() is False  # a reply file is not the solver's sit

    real_run = subprocess.run

    def fake_claude(argv, **kwargs):  # the solver, answering without a real claude
        if argv[0] != "claude":
            return real_run(argv, **kwargs)
        return subprocess.CompletedProcess(argv, 0, stdout=answers, stderr="")

    monkeypatch.setattr(sit.subprocess, "run", fake_claude)
    assert main(["exam", "sit", str(exam_dir), "--course", str(course)]) == 0
    assert sat() is True

    # Edited and verified again: the sit was of another spec.
    path = exam_dir / "spec.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("Durées de trajet", "Durées des trajets"), encoding="utf-8")
    assert verify_exam(exam_dir, load_course(course)).ok
    assert sat() is False
    capsys.readouterr()
