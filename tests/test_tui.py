"""The terminal app (``forge.tui``), driven with Textual's ``run_test()`` pilot.

Every action of the app is a real ``forge`` subprocess; ``claude`` is the fake of
``fixtures/fake_claude.py``, first on PATH: no test calls the real one. Tests that need
Textual are skipped without it; the one that checks the message for a missing Textual is not.
"""

import asyncio
import importlib.util
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from forge import run as forge_run
from forge.course import level_text, load_course
from forge.exam import history
from forge.tui import INSTALL_HINT

FIXTURES = Path(__file__).parent / "fixtures"
TOY = Path(__file__).parents[1] / "examples" / "toy-course"
EXAM = "exams/2026-12-04_final_d8"  # the folder the sample stream reserves
RESERVED = 7  # the sample's lines up to the result of its forge history reserve

needs_textual = pytest.mark.skipif(importlib.util.find_spec("textual") is None,
                                   reason="Textual (the tui extra) is not installed")


# --- helpers ----------------------------------------------------------------------------------


@pytest.fixture
def ws(tmp_path, monkeypatch):
    """A workspace holding the toy course (its PDFs and its pack), with a fake claude first on PATH."""
    root = tmp_path / "ws"
    shutil.copytree(TOY, root, ignore=shutil.ignore_patterns("src", "index"))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "claude"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FIXTURES / "fake_claude.py"}" "$@"\n', encoding="utf-8")
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(tmp_path / "claude-calls.jsonl"))
    return root


def claude_calls(ws: Path) -> list[dict]:
    log = ws.parent / "claude-calls.jsonl"
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def make_app(root: Path):
    from forge.tui.app import ExamForgeApp
    from forge.tui.workspace import Workspace

    return ExamForgeApp(Workspace.load(root))


async def until(pilot, check, timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "timed out"
        await pilot.pause(0.05)


async def settle(app) -> None:
    """Let the workers end (a rescan, say) before the app closes."""
    await app.workers.wait_for_complete()


async def click(pilot, selector: str) -> None:
    """Click, then wait out the button's press effect (Textual ignores a click during it)."""
    await pilot.click(selector)
    await pilot.pause(0.25)


def text_of(widget) -> str:
    return str(widget.render())


@pytest.fixture
def opened(monkeypatch):
    """What the app asked the desktop to open (``runner.open_path`` replaced)."""
    from forge.tui import runner

    paths: list[Path] = []
    monkeypatch.setattr(runner, "open_path", paths.append)
    return paths


# --- without Textual --------------------------------------------------------------------------


@pytest.mark.parametrize("call", ["from forge.tui import main; raise SystemExit(main())",
                                  "from forge.cli import main; raise SystemExit(main(['tui']))"],
                         ids=["exam-forge", "forge tui"])
def test_missing_textual_message(call, tmp_path):
    code = f"import sys; sys.modules['textual'] = None; {call}"
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=tmp_path, check=False)
    assert (proc.returncode, proc.stdout) == (1, "")
    assert proc.stderr.splitlines() == [INSTALL_HINT]
    assert not list(tmp_path.iterdir())  # no workspace file written


@pytest.mark.parametrize("argv", [["-h"], ["--help"]])
@pytest.mark.parametrize("call", ["from forge.tui import main; raise SystemExit(main({argv}))",
                                  "from forge.cli import main; raise SystemExit(main(['tui'] + {argv}))"],
                         ids=["exam-forge", "forge tui"])
def test_help_prints_the_usage_and_never_opens_the_app(call, argv, tmp_path):
    """Run with Textual present: the app must not start (it would hang or draw on stdout)."""
    proc = subprocess.run([sys.executable, "-c", call.format(argv=argv)], capture_output=True, text=True,
                          cwd=tmp_path, check=False, timeout=60, stdin=subprocess.DEVNULL)
    assert (proc.returncode, proc.stderr) == (0, "")
    assert "current folder" in proc.stdout and "forge tui" in proc.stdout and "exam-forge[tui]" in proc.stdout
    assert not list(tmp_path.iterdir())  # no workspace file written


@pytest.mark.parametrize("call", ["from forge.tui import main; raise SystemExit(main(['anything']))",
                                  "from forge.cli import main; raise SystemExit(main(['tui', 'anything']))"],
                         ids=["exam-forge", "forge tui"])
def test_an_unknown_argument_prints_the_usage_and_exits_2(call, tmp_path):
    proc = subprocess.run([sys.executable, "-c", call], capture_output=True, text=True, cwd=tmp_path,
                          check=False, timeout=60, stdin=subprocess.DEVNULL)
    assert (proc.returncode, proc.stdout) == (2, "")
    assert "anything" in proc.stderr and "exam-forge[tui]" in proc.stderr
    assert not list(tmp_path.iterdir())


def test_python_m_forge_is_the_cli():
    proc = subprocess.run([sys.executable, "-m", "forge", "--version"], capture_output=True, text=True, check=False)
    assert (proc.returncode, proc.stdout.strip()) == (0, "0.1.0")


# --- the exam command -------------------------------------------------------------------------


def _form(**fields):
    from forge.tui.exams import ExamForm

    return ExamForm(**{"kind": "final", **fields})


@needs_textual
@pytest.mark.parametrize("fields, command", [
    ({}, "forge run exam final -d 5"),
    ({"difficulty": 10, "model": "opus"}, "forge run --model=opus exam final -d 10"),
    ({"kind": "midterm", "difficulty": 1, "course": "pack"}, "forge run exam midterm -d 1 --course pack"),
    ({"chapters": [2, 1, 2]}, "forge run exam final -d 5 --chapters 1,2"),
    ({"sources": ["slides", "td", "exams"]}, "forge run exam final -d 5 --sources exams,td,slides"),
    ({"sources": ["td"], "sit": False}, "forge run exam final -d 5 --sources td --no-sit"),
    ({"seed": 0}, "forge run exam final -d 5 --seed 0"),
    ({"instructions": "  \n "}, "forge run exam final -d 5"),
    ({"model": "sonnet", "difficulty": 8, "chapters": [3], "sources": ["exams"], "instructions": "more code",
      "seed": 4242, "sit": False, "course": "my course"},
     ("forge run --model=sonnet exam final -d 8 --course 'my course' --chapters 3 --sources exams "
      "--instructions 'more code' --seed 4242 --no-sit")),
])
def test_exam_command_builder(fields, command):
    from forge.tui.exams import exam_command

    assert exam_command(_form(**fields)) == shlex.split(command)


@needs_textual
def test_exam_command_keeps_instructions_one_argument():
    """Quotes, semicolons and lines stay one argument, to the skill's prompt too."""
    from forge.tui.exams import exam_command

    text = 'only chapters 1 and 2;\n  say "why" -- it\'s $HOME `x`'
    command = exam_command(_form(instructions=text))
    flat = 'only chapters 1 and 2; say "why" -- it\'s $HOME `x`'
    assert command[-2:] == ["--instructions", flat]
    skill_args = command[command.index("exam") + 1:]
    prompt = forge_run.claude_command("exam", skill_args)[2]
    assert shlex.split(prompt) == ["/exam-forge:exam", *skill_args]
    with pytest.raises(ValueError):
        exam_command(_form(difficulty=11))


# --- the workspace ----------------------------------------------------------------------------


@needs_textual
def test_workspace_created_and_reloaded(tmp_path):
    from forge.tui.workspace import FILE, Workspace

    root = tmp_path / "ws"
    for name in ("slides/ch1.pdf", "notes.pdf", "papers.pdf"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(name.encode())

    async def first():
        app = make_app(root)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            assert not (root / FILE).exists()  # nothing saved yet
            field = app.query_one("#in-lectures")
            field.focus()
            field.value = "slides;  notes.pdf ;"
            await pilot.press("enter")
            await until(pilot, lambda: app.query_one("#scan-table").row_count == 2)
            app.query_one("#in-exams").value = "papers.pdf"
            app.query_one("#in-exams").focus()
            await pilot.press("enter")
            await until(pilot, lambda: app.query_one("#scan-table").row_count == 3)
            app.query_one("#exam-model").value = "opus"
            await pilot.pause()
            assert app.query_one("#sources-model").value == "opus"  # one setting, both tabs
            await settle(app)

    asyncio.run(first())
    saved = Workspace.load(root)
    assert (saved.lectures, saved.exams, saved.td, saved.course, saved.model) == (
        ["slides", "notes.pdf"], ["papers.pdf"], [], "course", "opus")

    async def again():
        app = make_app(root)
        async with app.run_test(size=(120, 40)) as pilot:
            await until(pilot, lambda: app.query_one("#scan-table").row_count == 3)
            assert app.query_one("#in-lectures").value == "slides; notes.pdf"
            assert app.query_one("#exam-model").value == "opus"
            rows = [app.query_one("#scan-table").get_row_at(i) for i in range(3)]
            assert rows == [["new", "Lectures", "notes.pdf"], ["new", "Lectures", "slides/ch1.pdf"],
                            ["new", "Past exams", "papers.pdf"]]
            await settle(app)

    asyncio.run(again())


@needs_textual
def test_role_paths_are_passed_as_one_argument(tmp_path, monkeypatch, capsys):
    """A path starting with '-' is never read as an option: --role=PATH."""
    from forge.cli import main
    from forge.tui.workspace import Workspace

    (tmp_path / "-slides").mkdir()
    (tmp_path / "-slides" / "ch1.pdf").write_bytes(b"%PDF-1.4 x")
    monkeypatch.chdir(tmp_path)  # the app runs forge in the workspace
    ws = Workspace(tmp_path, lectures=["-slides"], exams=["papers"])
    assert ws.role_args() == ["--lectures=-slides", "--exams=papers"]
    assert main(["sources", "scan", "--course", "course", *ws.role_args()[:1]]) == 0
    assert "-slides/ch1.pdf" in capsys.readouterr().out


@needs_textual
@pytest.mark.parametrize("text, message", [
    ("lectures: {a: 1}", "lectures must be a path or a list of paths"),
    ("model: [opus, sonnet]", "model must be one name (sonnet, opus or a full model name), not ['opus', 'sonnet']"),
    ("model: claude opus", "model must be one name (sonnet, opus or a full model name), not 'claude opus'"),
    ("model: -x", "model must be one name (sonnet, opus or a full model name), not '-x'"),
])
def test_a_workspace_file_that_is_not_one_is_refused(tmp_path, capsys, text, message):
    from forge.tui.app import run
    from forge.tui.workspace import FILE

    (tmp_path / FILE).write_text(f"{text}\n", encoding="utf-8")
    before = (tmp_path / FILE).read_bytes()
    assert run(tmp_path) == 1
    assert capsys.readouterr().err == f"error: {FILE}: {message}\n"
    assert (tmp_path / FILE).read_bytes() == before


@needs_textual
def test_a_full_model_name_from_the_file_is_kept(ws, monkeypatch):
    """forge run --model takes any model name: one written by hand is shown and passed on."""
    from forge.tui.workspace import FILE

    (ws / FILE).write_text("model: claude-opus-4-5\n", encoding="utf-8")

    async def main():
        app = make_app(ws)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            for select in ("#exam-model", "#sources-model"):
                assert app.query_one(select).value == "claude-opus-4-5"
            assert text_of(app.query_one("#command")) == "$ forge run --model=claude-opus-4-5 exam final -d 5"
            await pilot.press("ctrl+g")
            await until(pilot, lambda: app.query_one("#result-card").display)

    asyncio.run(main())
    [call] = claude_calls(ws)
    assert call["argv"][call["argv"].index("--model") + 1] == "claude-opus-4-5"


# --- the Exams tab ----------------------------------------------------------------------------


@needs_textual
def test_exams_tab_lists_toy_chapters(ws):
    blueprint = json.loads((ws / "course" / "blueprint.json").read_text(encoding="utf-8"))
    blueprint["patterns"][0]["source"] = "slides"
    (ws / "course" / "blueprint.json").write_text(json.dumps(blueprint), encoding="utf-8")

    async def main():
        app = make_app(ws)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            assert app.query_one("#tabs").active == "exams"  # the pack is ready
            assert app.query_one("#kind").value == "final"
            checks = list(app.query("#chapters Checkbox"))
            assert [str(c.label) for c in checks] == [
                "1. Mean and variance", "2. Simple linear regression", "3. Estimating a proportion"]
            sources = list(app.query("#sources Checkbox"))
            assert [str(c.label) for c in sources] == [  # the toy pack has TD sheets
                "Past exams", "TD sheets: patterns practised in the TD sheets", "Lectures"]
            assert text_of(app.query_one("#command")) == "$ forge run exam final -d 5"
            checks[1].value = True
            sources[0].value = True
            await pilot.pause()
            assert text_of(app.query_one("#command")) == "$ forge run exam final -d 5 --chapters 2 --sources exams"

    asyncio.run(main())


@needs_textual
def test_a_scope_too_thin_is_refused_in_the_log(ws):
    """Chapter 3's TD-practised patterns have no code one: forge run refuses before claude starts."""

    async def main():
        app = make_app(ws)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            for box in app.query("#chapters Checkbox"):
                box.value = box.name == "3"
            for box in app.query("#sources Checkbox"):
                box.value = box.name == "td"
            await pilot.pause()
            assert text_of(app.query_one("#command")) == "$ forge run exam final -d 5 --chapters 3 --sources td"
            await pilot.press("ctrl+g")
            await until(pilot, lambda: not app.running and len(app.query_one("#exam-log").output) > 1)
            assert app.query_one("#exam-log").output[1].startswith("error: scope too thin for a final: 0 code patterns")
            assert text_of(app.query_one("#run-title")).startswith("The run failed: scope too thin for a final: ")
            assert not app.query_one("#result-card").display

    asyncio.run(main())
    assert not (ws.parent / "claude-calls.jsonl").exists()


@needs_textual
def test_a_run_that_wrote_no_exam_says_so(ws, monkeypatch, tmp_path):
    """claude ended well (exit 0) but reserved nothing (the skill stopped): not "failed (exit 0)"."""
    stream = tmp_path / "stopped.jsonl"
    stream.write_text(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 2,
                                  "result": "Stopped: the course pack has no final paper.", "usage": {}}) + "\n",
                      encoding="utf-8")
    monkeypatch.setenv("FAKE_CLAUDE_STREAM", str(stream))

    async def main():
        app = make_app(ws)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+g")
            title = app.query_one("#run-title")
            await until(pilot, lambda: text_of(title).strip() and not text_of(title).startswith("Writing"))
            assert text_of(title) == "No exam was written: the skill's report above says why."
            assert "Stopped: the course pack has no final paper." in app.query_one("#exam-log").output

    asyncio.run(main())


@needs_textual
def test_level_text_updates_with_difficulty(ws):
    config = load_course(ws / "course").config

    async def main():
        app = make_app(ws)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()

            def shown():
                return text_of(app.query_one("#d-value")), text_of(app.query_one("#d-text"))

            assert shown() == ("5/10", level_text(config, 5))
            await click(pilot, "#d-plus")
            assert shown() == ("6/10", level_text(config, 6))
            await click(pilot, "#d-minus")
            await click(pilot, "#d-minus")
            assert shown() == ("4/10", level_text(config, 4))
            for _ in range(6):
                await click(pilot, "#d-plus")
            assert shown() == ("10/10", level_text(config, 10))
            assert app.query_one("#d-plus").disabled
            assert text_of(app.query_one("#command")) == "$ forge run exam final -d 10"

    asyncio.run(main())


@needs_textual
def test_an_old_difficulty_map_still_works(ws):
    """A pack whose course.yaml has the old 1-5 map: the tab warns and shows the mapped level."""
    import yaml

    path = ws / "course" / "course.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["difficulty"] = {n: f"old level {n}" for n in range(1, 6)}
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    config = load_course(ws / "course").config

    async def main():
        app = make_app(ws)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            notice = app.query_one("#exam-notice")
            assert notice.display and "old 1\u20135 scale" in text_of(notice)
            assert text_of(app.query_one("#d-text")) == level_text(config, 5) == "old level 3"
            assert not app.query_one("#generate").disabled

    asyncio.run(main())


@needs_textual
def test_generate_streams_log_and_shows_result_card(ws, monkeypatch, tmp_path, opened):
    files = {
        f"{EXAM}/verify.log": "OK: 0 errors, 0 warnings\ntolerances other than the default: none\n",
        f"{EXAM}/sit.log": f"forge exam sit {EXAM} (run 1)\nspec.yaml sha256 0 (the spec verify checked)\n"
                           "8 items: 7 match, 1 mismatch, 0 review\n",
        f"{EXAM}/sujet.pdf": "%PDF-1.4 fake",
    }
    spec = tmp_path / "files.json"
    spec.write_text(json.dumps(files), encoding="utf-8")
    monkeypatch.setenv("FAKE_CLAUDE_FILES", str(spec))
    folder = ws / EXAM

    async def main():
        app = make_app(ws)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await pilot.click("#d-plus")
            await pilot.click("#generate")
            await until(pilot, lambda: app.query_one("#result-card").display)
            log = app.query_one("#exam-log").output
            assert log[0] == "$ forge run exam final -d 6"
            assert "→ forge exam stats final --course course" in log
            assert "tokens: 41.2k input (35.0k cached), 6.1k output · 12 min 47 s" in log
            assert log[-1] == f"run: {folder / 'run.json'}"
            assert text_of(app.query_one("#result-text")).splitlines() == [
                f"Exam folder: {EXAM} (claude-sonnet-4-5)",
                "verify: OK: 0 errors, 0 warnings",
                "blind sit: 8 items: 7 match, 1 mismatch, 0 review",
                ("tokens: 41.2k input (35.0k cached), 6.1k output · 12 min 47 s (writing; the blind sit is not "
                 "counted)"),
            ]
            assert not app.query_one("#open-sujet").disabled
            assert app.query_one("#open-corrige").disabled  # not written by this fake run
            await click(pilot, "#open-sujet")
            await click(pilot, "#open-folder")
            assert opened == [folder / "sujet.pdf", folder]
            assert not app.running and not app.query_one("#generate").disabled
            app.save_screenshot("exam-result.svg", str(tmp_path))
            await pilot.press("f3")
            await pilot.pause()
            assert app.query_one("#history-table").row_count == 1

    asyncio.run(main())
    [call] = claude_calls(ws)
    assert call["argv"][1] == "/exam-forge:exam final -d 6"
    assert (tmp_path / "exam-result.svg").read_text(encoding="utf-8").startswith("<svg")


@needs_textual
def test_cancel_sends_sigterm(ws, monkeypatch, tmp_path):
    from forge.tui import runner

    pidfile = tmp_path / "claude.pid"
    monkeypatch.setenv("FAKE_CLAUDE_STOP_AFTER", str(RESERVED))
    monkeypatch.setenv("FAKE_CLAUDE_PIDFILE", str(pidfile))
    sent: list[int] = []
    original = runner.Run._signal

    def spy(self, sig):
        sent.append(sig)
        original(self, sig)

    monkeypatch.setattr(runner.Run, "_signal", spy)
    history_file = ws / "exams" / "history.json"

    async def main():
        app = make_app(ws)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+g")  # Generate, from anywhere
            await until(pilot, pidfile.exists)
            [entry] = history.load_entries(history_file)
            assert entry.planned and (ws / EXAM).is_dir()
            assert app.running and app.query_one("#generate").disabled and app.query_one("#build").disabled
            await pilot.press("ctrl+g")  # one run at a time: nothing happens
            assert len(claude_calls(ws)) == 1
            await pilot.click("#exam-cancel")
            assert ("Cancelling: forge run stops claude and cancels the exam's plan; its folder goes if nothing was "
                    "written in it yet (a few seconds)…") in app.query_one("#exam-log").output
            await until(pilot, lambda: not app.running)
            assert text_of(app.query_one("#run-title")).startswith("Cancelled: claude was stopped")
            assert f"cancelled {EXAM}: its plan and its empty directory are removed" in app.query_one("#exam-log").output
            assert not app.query_one("#result-card").display

    asyncio.run(main())
    assert sent == [signal.SIGTERM]  # forge run stopped claude itself: no SIGKILL from the app
    pid = int(pidfile.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert history.load_entries(history_file) == []
    assert not (ws / EXAM).exists()
    assert not list(ws.rglob("run*.json"))


@needs_textual
def test_a_run_ending_in_error_shows_failed_and_leaves_no_plan(ws, monkeypatch, tmp_path):
    """The usage limit mid-run: forge run cancels the plan; the app says the run failed."""
    lines = (FIXTURES / "stream_sample.jsonl").read_text(encoding="utf-8").splitlines()[:RESERVED]
    error = {"type": "result", "subtype": "error_during_execution", "is_error": True, "duration_ms": 1500,
             "num_turns": 3, "result": "API Error: usage limit reached", "usage": {"input_tokens": 10}}
    stream = tmp_path / "error.jsonl"
    stream.write_text("\n".join([*lines, json.dumps(error)]) + "\n", encoding="utf-8")
    monkeypatch.setenv("FAKE_CLAUDE_STREAM", str(stream))

    async def main():
        app = make_app(ws)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+g")
            title = app.query_one("#run-title")
            await until(pilot, lambda: text_of(title).strip() and not text_of(title).startswith("Writing"))
            assert text_of(title) == (  # the reason, from forge run's error line
                "The run failed: claude ended the run with an error (error_during_execution): the exam was not "
                "recorded, its plan is cancelled and no run.json is written")
            assert not app.query_one("#result-card").display
            await pilot.press("f3")
            await pilot.pause()
            assert app.query_one("#history-table").row_count == 0

    asyncio.run(main())
    assert history.load_entries(ws / "exams" / "history.json") == []
    assert not (ws / EXAM).exists() and not list(ws.rglob("run*.json"))


@needs_textual
def test_a_verified_exam_cut_off_says_how_to_record_it(ws, monkeypatch, tmp_path):
    """The usage limit during the blind sit: the failure title carries forge run's recovery line."""
    from forge.exam.verify import verify_exam

    exam = tmp_path / "verified"
    shutil.copytree(FIXTURES / "exam_ok", exam)
    assert verify_exam(exam, load_course(FIXTURES / "course_min")).ok
    monkeypatch.setenv("FAKE_CLAUDE_COPY", f"{exam}:{EXAM}")
    lines = (FIXTURES / "stream_sample.jsonl").read_text(encoding="utf-8").splitlines()[:RESERVED]
    error = {"type": "result", "subtype": "error_during_execution", "is_error": True, "duration_ms": 1500,
             "num_turns": 3, "result": "API Error: usage limit reached", "usage": {"input_tokens": 10}}
    stream = tmp_path / "error.jsonl"
    stream.write_text("\n".join([*lines, json.dumps(error)]) + "\n", encoding="utf-8")
    monkeypatch.setenv("FAKE_CLAUDE_STREAM", str(stream))

    async def main():
        app = make_app(ws)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+g")
            title = app.query_one("#run-title")
            await until(pilot, lambda: text_of(title).strip() and not text_of(title).startswith("Writing"))
            shown = text_of(title)
            assert shown.startswith("The run failed: claude ended the run with an error")
            assert shown.endswith(f"the exam in {EXAM} is verified: forge history add {EXAM} records it "
                                  "(local, free)")

    asyncio.run(main())
    assert history.load_entries(ws / "exams" / "history.json") == []  # the plan is cancelled all the same


def test_failed_title_adds_the_recovery_line_when_the_log_has_one():
    from forge.tui.exams import failed_title

    log = ["error: x: why", "the exam in e is verified: forge history add e records it (local, free)"]
    assert failed_title(1, log) == f"The run failed: x: why\n{log[1]}"
    assert failed_title(1, log[:1]) == "The run failed: x: why"


@needs_textual
def test_quitting_during_a_run_cancels_it_first(ws, monkeypatch, tmp_path):
    from forge.tui.widgets import ConfirmScreen

    pidfile = tmp_path / "claude.pid"
    monkeypatch.setenv("FAKE_CLAUDE_STOP_AFTER", str(RESERVED))
    monkeypatch.setenv("FAKE_CLAUDE_PIDFILE", str(pidfile))
    history_file = ws / "exams" / "history.json"

    async def main():
        app = make_app(ws)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+g")
            await until(pilot, pidfile.exists)
            await pilot.press("ctrl+q")
            await pilot.pause()
            assert isinstance(app.screen, ConfirmScreen)
            await pilot.click("#no")  # keep running
            await pilot.pause()
            assert app.running
            await pilot.press("ctrl+q")
            await pilot.pause()
            await pilot.click("#yes")
            await until(pilot, lambda: not app.is_running)

    asyncio.run(main())
    with pytest.raises(ProcessLookupError):
        os.kill(int(pidfile.read_text(encoding="utf-8")), 0)
    assert history.load_entries(history_file) == []
    assert not (ws / EXAM).exists()


# --- the History tab --------------------------------------------------------------------------


@needs_textual
def test_history_tab_rows(tmp_path, opened):
    base = {"seed": 1, "context_summary": "c", "patterns": ["p"]}
    entries = [
        {**base, "dir": "2026-12-01_final_d3", "kind": "final", "difficulty": 3, "created": "2026-12-01T09:05:00+01:00",
         "sat": True},  # an old entry: no scale, no scope, no tokens
        {**base, "dir": "2026-12-04_midterm_d8", "kind": "midterm", "difficulty": 8, "scale": 10,
         "chapters": [1, 2], "sources": ["exams"], "created": "2026-12-04T14:30:00+01:00",
         "tokens": {"input": 2150, "output": 6100, "cache_read": 35000, "cache_creation": 4050}, "seconds": 767.0,
         "model": "claude-sonnet-4-5"},
        {**base, "dir": "2026-12-04_final_d5", "kind": "final", "difficulty": 5, "scale": 10,
         "created": "2026-12-04T15:00:00+01:00", "planned": True},
    ]
    for entry in entries:
        (tmp_path / "exams" / entry["dir"]).mkdir(parents=True)
    (tmp_path / "exams" / "history.json").write_text(json.dumps(entries), encoding="utf-8")

    async def main():
        app = make_app(tmp_path)
        async with app.run_test(size=(100, 30)) as pilot:
            assert app.query_one("#tabs").active == "sources"  # no course pack yet
            assert app.query_one("#generate").disabled and app.query_one("#exam-notice").display
            await pilot.press("f3")
            await pilot.pause()
            table = app.query_one("#history-table")
            assert [table.get_row_at(i) for i in range(table.row_count)] == [
                ["2026-12-04 15:00", "final", "d5/10", "all", "planned", "", ""],
                ["2026-12-04 14:30", "midterm", "d8/10", "1,2", "no", "41.2k / 6.1k", "12.8"],
                ["2026-12-01 09:05", "final", "d3/5", "all", "yes", "", ""],
            ]
            table.focus()
            await pilot.press("down", "enter")
            assert opened == [tmp_path / "exams" / "2026-12-04_midterm_d8"]

    asyncio.run(main())


# --- the Sources tab --------------------------------------------------------------------------


def _roles(ws: Path, **roles) -> None:
    from forge.tui.workspace import Workspace

    workspace = Workspace.load(ws)
    for role, paths in roles.items():
        setattr(workspace, role, paths)
    workspace.save()


@needs_textual
def test_a_pack_without_its_inputs_offers_mark_not_build(ws):
    """The toy pack has a blueprint and no inputs.json: its files scan as new; marking them
    indexed (forge sources record) makes them unchanged, with nothing sent to claude."""
    _roles(ws, lectures=["course.pdf"], exams=["annales.pdf"])

    async def main():
        app = make_app(ws)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("f1")
            table = app.query_one("#scan-table")
            await until(pilot, lambda: table.row_count == 2)
            assert [table.get_row_at(i)[0] for i in range(2)] == ["new", "new"]
            assert "built before exam-forge recorded its files" in text_of(app.query_one("#scan-status"))
            mark, build = app.query_one("#mark"), app.query_one("#build")
            assert mark.display and mark.variant == "primary" and build.variant == "default"
            app.query_one("#rescan").focus()  # once hidden, it must not hand the focus to a neighbour
            await pilot.press("f3")  # (which would bring its tab back)
            await pilot.pause()
            assert app.query_one("#tabs").active == "history"
            await pilot.press("f1")
            await pilot.pause()
            await pilot.click("#mark")
            await pilot.click("#yes")
            await until(pilot, lambda: table.row_count == 2 and table.get_row_at(0)[0] == "unchanged")
            assert not mark.display and build.disabled
            assert text_of(app.query_one("#scan-status")).startswith("Up to date")
            await settle(app)

    asyncio.run(main())
    inputs = json.loads((ws / "course" / "sources" / "inputs.json").read_text(encoding="utf-8"))
    assert {path: entry["role"] for path, entry in inputs.items()} == {"course.pdf": "lectures",
                                                                       "annales.pdf": "exams"}
    assert not (ws.parent / "claude-calls.jsonl").exists()


@needs_textual
@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any folder")
def test_an_unreadable_role_folder_is_a_message_not_a_table_of_removals(ws):
    (ws / "notes").mkdir()
    (ws / "notes" / "a.pdf").write_bytes(b"x")
    _roles(ws, lectures=["notes"])
    (ws / "notes").chmod(0)

    async def main():
        app = make_app(ws)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("f1")
            status = app.query_one("#scan-status")
            await until(pilot, lambda: "permission denied" in text_of(status))
            assert text_of(status) == "error: cannot read notes: permission denied"
            assert app.query_one("#scan-table").row_count == 0
            await settle(app)

    try:
        asyncio.run(main())
    finally:
        (ws / "notes").chmod(0o755)


@needs_textual
def test_workspace_refuses_its_own_output_as_a_role(ws):
    from forge.tui.workspace import Workspace

    workspace = Workspace.load(ws)
    (ws / "papers").mkdir()
    for path in (".", "./", str(ws), "course", "exams", "exams/"):
        assert workspace.refusal(path), path  # the root, the pack, the exams folder (even before one is written)
    (ws / "old" / "x_d3").mkdir(parents=True)
    for name in ("spec.yaml", "exam.py"):
        (ws / "old" / "x_d3" / name).write_text("", encoding="utf-8")
    assert "a generated exam" in workspace.refusal("old/x_d3")
    assert [workspace.refusal(p) for p in ("papers", "annales.pdf", "old", "..")] == [None] * 4


@needs_textual
def test_the_app_refuses_the_root_and_its_output_as_a_role(ws):
    """Typing . or exams (or picking the root in Browse) leaves the role as it was, with a notice;
    Browse opens on the root's children, never the root itself."""
    from forge.tui.widgets import BrowseScreen, SourceTree

    _roles(ws, exams=["annales.pdf"])

    async def main():
        app = make_app(ws)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("f1")
            await until(pilot, lambda: app.query_one("#scan-table").row_count == 1)
            for typed in (".", "exams", "course"):
                field = app.query_one("#in-lectures")
                field.focus()
                field.value = f"{typed}; course.pdf"
                await pilot.press("enter")
                await pilot.pause()
                assert field.value == "course.pdf"
            assert app.workspace.lectures == ["course.pdf"]
            notices = [n.message for n in app._notifications]
            assert any("workspace itself" in n for n in notices) and any("exams/" in n for n in notices)
            await until(pilot, lambda: app.query_one("#scan-table").row_count == 2)
            await click(pilot, "#browse-td")
            assert isinstance(app.screen, BrowseScreen)
            tree = app.screen.query_one(SourceTree)
            await until(pilot, lambda: tree.cursor_node is not None)
            assert not tree.show_root and tree.cursor_node.data.path == ws / "course"  # the first child
            await click(pilot, "#browse-add")
            assert app.workspace.td == [] and "course pack" in list(app._notifications)[-1].message
            await settle(app)

    asyncio.run(main())


@needs_textual
def test_build_runs_ingest_then_the_index(ws, tmp_path, monkeypatch):
    _roles(ws, lectures=["course.pdf"], exams=["annales.pdf"])
    stream = tmp_path / "ingest.jsonl"
    events = [{"type": "system", "subtype": "init", "model": "claude-opus-4-5"},
              {"type": "result", "subtype": "success", "is_error": False, "duration_ms": 1500, "num_turns": 1,
               "result": "Course pack updated.", "usage": {"input_tokens": 10, "output_tokens": 5}}]
    stream.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    monkeypatch.setenv("FAKE_CLAUDE_STREAM", str(stream))

    async def main():
        app = make_app(ws)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("f1")
            await until(pilot, lambda: app.query_one("#scan-table").row_count == 2)
            await pilot.click("#build")
            await pilot.click("#yes")
            summary = app.query_one("#build-summary")
            await until(pilot, lambda: text_of(summary) != "" and not app.running)
            log = app.query_one("#build-log").output
            assert log[0] == "$ forge run ingest --lectures=course.pdf --exams=annales.pdf"
            assert "$ forge index build --course course" in log
            assert any(line.startswith("course/index: ") and "chunks" in line for line in log)
            assert text_of(summary).splitlines() == [
                "Course index built: 3 chapters, 15 patterns (12 from past exams, 3 from TD sheets)",
                "   1. Mean and variance (5 patterns)",
                "   2. Simple linear regression (5 patterns)",
                "   3. Estimating a proportion (5 patterns)",
                "tokens: 10 input (0 cached), 5 output · 2 s",
            ]
            await settle(app)

    asyncio.run(main())
    [call] = claude_calls(ws)
    assert call["argv"][1] == "/exam-forge:ingest --lectures=course.pdf --exams=annales.pdf"
    assert (ws / "course" / "run-ingest.json").is_file()
    assert (ws / "course" / "index" / "chunks.jsonl").is_file()


# --- checkboxes -------------------------------------------------------------------------------


@needs_textual
def test_a_ticked_checkbox_reads_differently_from_an_unticked_one(ws):
    """Textual draws an "X" in both states: unticked it must vanish into the box, ticked it must show."""
    from textual.widgets import Checkbox

    async def main():
        app = make_app(ws)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            box = app.query("#chapters Checkbox").first(Checkbox)
            off = box.get_component_styles("toggle--button")
            assert not box.value
            assert off.color.rgb == off.background.rgb  # the mark is invisible
            box.value = True
            await pilot.pause()
            on = box.get_component_styles("toggle--button")
            assert on.color.rgb != on.background.rgb and on.text_style.bold
            assert on.color.rgb != off.color.rgb

    asyncio.run(main())
