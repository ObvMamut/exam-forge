"""``forge sources scan`` and ``record``: the course's input folders by role, against
``<course>/sources/inputs.json``."""

import json
import os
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


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any folder")
def test_a_locked_subfolder_is_skipped_not_fatal(ws, capsys):
    """A folder the user cannot read (generated() stats inside it) must not break the scan."""
    locked = ws / "td" / "locked"
    (locked / "inner").mkdir(parents=True)
    (locked / "inner" / "hidden.pdf").write_bytes(b"unreadable")
    locked.chmod(0)
    try:
        assert scan_json(capsys, ws, "td") == {
            "td/td1.pdf": ("td", "new"), "td/labs/lab1.ipynb": ("td", "new")}
    finally:
        locked.chmod(0o755)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any folder")
def test_a_subfolder_that_is_listable_but_not_searchable_is_skipped(ws, capsys):
    """chmod 400: the names can be read but nothing inside can be stat-ed or opened."""
    locked = ws / "td" / "listable"
    locked.mkdir()
    (locked / "a.pdf").write_bytes(b"cannot be opened")
    locked.chmod(0o400)
    try:
        assert scan_json(capsys, ws, "td") == {
            "td/td1.pdf": ("td", "new"), "td/labs/lab1.ipynb": ("td", "new")}
    finally:
        locked.chmod(0o755)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any folder")
@pytest.mark.parametrize("mode", [0, 0o400], ids=["chmod 000", "chmod 400"])
@pytest.mark.parametrize("command", ["scan", "record"])
def test_a_role_folder_that_cannot_be_read_is_an_error_not_a_removal(ws, capsys, command, mode):
    """A folder the user named must never read as 'all its files were deleted'."""
    assert run(capsys, ws, "record", *folders(ws, "td"))[0] == 0
    recorded = (ws / "course" / "sources" / "inputs.json").read_text(encoding="utf-8")
    (ws / "td").chmod(mode)
    try:
        code, out, err = run(capsys, ws, command, *folders(ws, "td"))
    finally:
        (ws / "td").chmod(0o755)
    assert code == 1 and out == ""
    assert err == f"error: cannot read {ws / 'td'}: permission denied\n"
    assert (ws / "course" / "sources" / "inputs.json").read_text(encoding="utf-8") == recorded


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_a_source_file_that_cannot_be_read_is_an_error(ws, capsys):
    (ws / "td" / "td1.pdf").chmod(0)
    try:
        code, out, err = run(capsys, ws, "scan", "--td", str(ws / "td" / "td1.pdf"))
    finally:
        (ws / "td" / "td1.pdf").chmod(0o644)
    assert (code, out) == (1, "")
    assert err == f"error: cannot read {ws / 'td' / 'td1.pdf'}: permission denied\n"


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


TOY = Path(__file__).parents[1] / "examples" / "toy-course"
EXAM_DIR = "exams/2026-12-04_final_d8"


@pytest.fixture
def toy_ws(tmp_path: Path, monkeypatch) -> Path:
    """A copy of the toy course with what exam-forge writes in it: the course pack (refcard.pdf),
    exams/history.json and a generated exam (spec.yaml, exam.py, its PDFs, build/), and a stray
    exam folder elsewhere; the current directory is the workspace."""
    import shutil

    root = tmp_path / "toy"
    shutil.copytree(TOY, root, ignore=shutil.ignore_patterns("src", "index"))
    (root / "exams").mkdir()
    (root / "exams" / "history.json").write_text("[]\n", encoding="utf-8")
    for folder in (EXAM_DIR, "old/copy_d3"):
        for name in ("spec.yaml", "exam.py", "sujet.pdf", "corrige.pdf", "indices.pdf", "build/sujet.pdf"):
            (root / folder / name).parent.mkdir(parents=True, exist_ok=True)
            (root / folder / name).write_bytes(b"%PDF-1.4 generated")
    (root / "old" / "notes.pdf").write_bytes(b"%PDF-1.4 a lecture")
    monkeypatch.chdir(root)
    return root


def test_scan_skips_what_exam_forge_generated(toy_ws, capsys):
    """The workspace root as a role: the course pack, the generated exams and any exam folder are
    left out, so a Build never reads them as sources."""
    assert main(["sources", "scan", "--lectures", ".", "--json"]) == 0
    paths = [e["path"] for e in json.loads(capsys.readouterr().out)]
    assert paths == ["annales.pdf", "course.pdf", "old/notes.pdf", "td.pdf"]


@pytest.mark.parametrize("given, what", [
    ("exams", "the generated exams (it holds history.json)"),
    ("course", "the course pack"),
    (EXAM_DIR, "a generated exam (spec.yaml and exam.py)"),
])
def test_scan_refuses_generated_output_given_as_a_role(toy_ws, capsys, given, what):
    for command in ("scan", "record"):
        assert main(["sources", command, "--exams", given]) == 1
        assert capsys.readouterr().err == f"error: --exams {given} is {what}, exam-forge's output, not a source\n"
    assert not (toy_ws / "course" / "sources" / "inputs.json").exists()
