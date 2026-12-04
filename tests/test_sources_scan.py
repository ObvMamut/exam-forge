"""``forge sources scan`` and ``record``: the course's input folders by role, against
``<course>/sources/inputs.json``."""

import json
from pathlib import Path

import pytest

from forge.cli import main


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    """A workspace with one folder per role and a course directory next to them."""
    for name, content in {
        "lectures/ch1.pdf": b"slides one",
        "lectures/ch2.PDF": b"slides two",
        "exams/final.pdf": b"final",
        "td/td1.pdf": b"td one",
        "td/labs/lab1.ipynb": b'{"cells": []}',
        "td/labs/.ipynb_checkpoints/lab1-checkpoint.ipynb": b"{}",
        "td/notes.txt": b"not a source",
    }.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return tmp_path


def run(capsys, ws: Path, command: str, *extra: str) -> tuple[int, str, str]:
    code = main(["sources", command, "--course", str(ws / "course"), *extra])
    out = capsys.readouterr()
    return code, out.out, out.err


def folders(ws: Path, *roles: str) -> list[str]:
    return [arg for role in roles for arg in (f"--{role}", str(ws / role))]


def scan_json(capsys, ws: Path, *roles: str) -> dict[str, tuple[str, str]]:
    """{path: (role, status)} of ``forge sources scan --json``."""
    code, out, err = run(capsys, ws, "scan", *folders(ws, *roles), "--json")
    assert (code, err) == (0, "")
    return {e["path"]: (e["role"], e["status"]) for e in json.loads(out)}


def test_sources_scan_statuses(ws, capsys):
    roles = ("lectures", "exams", "td")
    first = scan_json(capsys, ws, *roles)
    assert first == {  # PDFs and notebooks only, checkpoints left out, paths relative to the workspace
        "lectures/ch1.pdf": ("lectures", "new"),
        "lectures/ch2.PDF": ("lectures", "new"),
        "exams/final.pdf": ("exams", "new"),
        "td/td1.pdf": ("td", "new"),
        "td/labs/lab1.ipynb": ("td", "new"),
    }
    assert run(capsys, ws, "record", *folders(ws, *roles))[0] == 0
    assert set(scan_json(capsys, ws, *roles).values()) == {("lectures", "unchanged"), ("exams", "unchanged"),
                                                           ("td", "unchanged")}
    (ws / "td" / "td1.pdf").write_bytes(b"td one, corrected")  # changed
    (ws / "exams" / "midterm.pdf").write_bytes(b"midterm")  # new
    (ws / "lectures" / "ch2.PDF").unlink()  # removed
    assert scan_json(capsys, ws, *roles) == {
        "lectures/ch1.pdf": ("lectures", "unchanged"),
        "lectures/ch2.PDF": ("lectures", "removed"),
        "exams/final.pdf": ("exams", "unchanged"),
        "exams/midterm.pdf": ("exams", "new"),
        "td/td1.pdf": ("td", "changed"),
        "td/labs/lab1.ipynb": ("td", "unchanged"),
    }


def test_scan_only_judges_the_roles_it_is_given(ws, capsys):
    run(capsys, ws, "record", *folders(ws, "lectures", "exams", "td"))
    (ws / "exams" / "final.pdf").unlink()
    got = scan_json(capsys, ws, "lectures")  # exams not given: its file is neither listed nor removed
    assert set(got) == {"lectures/ch1.pdf", "lectures/ch2.PDF"}


def test_a_file_changing_role_is_changed(ws, capsys):
    run(capsys, ws, "record", *folders(ws, "lectures", "td"))
    got = scan_json(capsys, ws, "exams")
    assert got["exams/final.pdf"] == ("exams", "new")
    code, out, _ = run(capsys, ws, "scan", "--td", str(ws / "lectures"), "--json")
    assert {e["path"]: e["status"] for e in json.loads(out)}["lectures/ch1.pdf"] == "changed"


def test_nested_folders_the_deepest_role_wins(ws, capsys):
    code, out, err = run(capsys, ws, "scan", "--lectures", str(ws), "--td", str(ws / "td"), "--json")
    assert (code, err) == (0, "")
    roles = {e["path"]: e["role"] for e in json.loads(out)}
    assert roles["td/td1.pdf"] == "td" and roles["lectures/ch1.pdf"] == "lectures"
    assert roles["exams/final.pdf"] == "lectures"


def test_sources_record_roundtrip(ws, capsys):
    code, out, _ = run(capsys, ws, "record", *folders(ws, "lectures", "exams", "td"))
    target = ws / "course" / "sources" / "inputs.json"
    assert code == 0 and out.strip() == str(target)
    data = json.loads(target.read_text(encoding="utf-8"))
    assert set(data) == {"lectures/ch1.pdf", "lectures/ch2.PDF", "exams/final.pdf", "td/td1.pdf", "td/labs/lab1.ipynb"}
    assert data["exams/final.pdf"]["role"] == "exams"
    import hashlib
    assert data["exams/final.pdf"]["sha256"] == hashlib.sha256(b"final").hexdigest()
    # recording only one role keeps the other roles' entries and replaces its own
    (ws / "td" / "td2.pdf").write_bytes(b"td two")
    (ws / "td" / "td1.pdf").unlink()
    run(capsys, ws, "record", "--td", str(ws / "td"))
    again = json.loads(target.read_text(encoding="utf-8"))
    assert "td/td2.pdf" in again and "td/td1.pdf" not in again and "exams/final.pdf" in again
    # the workspace can move: nothing absolute is stored
    assert not any(Path(key).is_absolute() for key in again)
    moved = ws.parent / "moved"
    ws.rename(moved)
    assert set(scan_json(capsys, moved, "lectures", "exams", "td").values()) == {
        ("lectures", "unchanged"), ("exams", "unchanged"), ("td", "unchanged")}


def test_scan_text_output_and_summary(ws, capsys):
    run(capsys, ws, "record", *folders(ws, "exams"))
    (ws / "exams" / "midterm.pdf").write_bytes(b"x")
    code, out, _ = run(capsys, ws, "scan", *folders(ws, "exams", "td"))
    assert code == 0
    assert out.splitlines() == [
        "unchanged exams     exams/final.pdf",
        "new       exams     exams/midterm.pdf",
        "new       td        td/labs/lab1.ipynb",
        "new       td        td/td1.pdf",
        "3 new, 0 changed, 1 unchanged, 0 removed",
    ]


@pytest.fixture
def mixed(tmp_path: Path) -> Path:
    """A workspace whose roles share a folder: the slides in a folder, the notes and the
    past papers side by side."""
    for name in ("pdfs/slides/ch1.pdf", "pdfs/slides/ch2.pdf", "pdfs/notes.pdf", "pdfs/papers.pdf",
                 "pdfs/readme.txt"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
    return tmp_path


MIXED = ["--lectures", "pdfs/slides", "--lectures", "pdfs/notes.pdf", "--exams", "pdfs/papers.pdf"]


def test_roles_repeat_and_take_files(mixed, capsys, monkeypatch):
    monkeypatch.chdir(mixed)
    code, out, err = run(capsys, mixed, "scan", *MIXED, "--json")
    assert (code, err) == (0, "")
    assert {e["path"]: (e["role"], e["status"]) for e in json.loads(out)} == {
        "pdfs/slides/ch1.pdf": ("lectures", "new"),
        "pdfs/slides/ch2.pdf": ("lectures", "new"),
        "pdfs/notes.pdf": ("lectures", "new"),
        "pdfs/papers.pdf": ("exams", "new"),
    }
    assert run(capsys, mixed, "record", *MIXED)[0] == 0
    assert set(scan_json_args(capsys, mixed, *MIXED).values()) == {("lectures", "unchanged"), ("exams", "unchanged")}
    # the lectures given without the notes file: it was recorded as a lecture, so it is removed
    got = scan_json_args(capsys, mixed, "--lectures", "pdfs/slides", "--exams", "pdfs/papers.pdf")
    assert got["pdfs/notes.pdf"] == ("lectures", "removed")


def scan_json_args(capsys, ws: Path, *args: str) -> dict[str, tuple[str, str]]:
    code, out, err = run(capsys, ws, "scan", *args, "--json")
    assert (code, err) == (0, "")
    return {e["path"]: (e["role"], e["status"]) for e in json.loads(out)}


def test_a_file_given_wins_over_the_folder_holding_it(mixed, capsys, monkeypatch):
    monkeypatch.chdir(mixed)
    got = scan_json_args(capsys, mixed, "--lectures", "pdfs", "--exams", "pdfs/papers.pdf")
    assert got["pdfs/papers.pdf"] == ("exams", "new")
    assert got["pdfs/notes.pdf"] == got["pdfs/slides/ch1.pdf"] == ("lectures", "new")


@pytest.mark.parametrize("args, message", [
    ([], "give at least one of --lectures, --exams, --td"),
    (["--td", "nowhere"], "error: --td nowhere: no such folder or file"),
    (["--exams", "td/notes.txt"], "error: --exams td/notes.txt is not a PDF or a notebook"),
    (["--lectures", "td", "--td", "td"], "error: td is given as both --lectures and --td"),
])
def test_scan_errors_are_one_line(ws, capsys, monkeypatch, args, message):
    monkeypatch.chdir(ws)
    code, out, err = run(capsys, ws, "scan", *args)
    assert (code, out) == (1, "")
    assert err.startswith(message if message.startswith("error") else f"error: {message}")
    assert len(err.splitlines()) == 1


def test_record_refused_leaves_inputs_untouched(ws, capsys):
    run(capsys, ws, "record", *folders(ws, "td"))
    target = ws / "course" / "sources" / "inputs.json"
    before = target.read_bytes()
    code, _, _ = run(capsys, ws, "record", "--exams", str(ws / "nowhere"))
    assert code == 1 and target.read_bytes() == before
