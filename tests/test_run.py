import fnmatch
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from forge import run
from forge.cli import main
from forge.exam import history
from forge.run import ALLOWED_TOOLS, DISALLOWED_TOOLS, Progress, run_skill, summary_line

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE = FIXTURES / "stream_sample.jsonl"
SKILLS = Path(__file__).parents[1] / "skills"
EXAM = "exams/2026-12-04_final_d8"  # the folder the sample stream reserves
RESERVED = 7  # the sample's lines up to the result of its forge history reserve


def init(model="claude-sonnet-4-5"):
    return {"type": "system", "subtype": "init", "model": model, "session_id": "s"}


def result(is_error=False, **fields):
    return {"type": "result", "subtype": "success", "is_error": is_error, "duration_ms": 1500, "num_turns": 1,
            "result": "done", "usage": {"input_tokens": 10, "output_tokens": 5}, **fields}


@pytest.fixture
def claude(tmp_path, monkeypatch):
    """A fake ``claude`` first on PATH (``fixtures/fake_claude.py``); ``claude.calls()``
    lists what each run received (argv, cwd, env); ``claude.stream(*events)`` sets what it prints."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "claude"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FIXTURES / "fake_claude.py"}" "$@"\n', encoding="utf-8")
    exe.chmod(0o755)
    log = tmp_path / "claude-calls.jsonl"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(log))
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)

    class Claude:
        dir = work

        @staticmethod
        def calls():
            return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]

        @staticmethod
        def stream(*events):
            path = tmp_path / "stream.jsonl"
            path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
            monkeypatch.setenv("FAKE_CLAUDE_STREAM", str(path))

    return Claude


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def _wait_for(path: Path, timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    while not path.exists():
        assert time.monotonic() < deadline, f"{path} never appeared"
        time.sleep(0.05)


# --- the claude command ---------------------------------------------------------------------


def test_run_builds_claude_command(claude, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "token-test")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://proxy.invalid")
    for name in (
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX",
        "CLAUDE_CODE_USE_ANTHROPIC_AWS",
        "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD",
        "CLAUDE_CODE_USE_MANTLE",
        "CLAUDE_CODE_USE_GATEWAY",
        "CLAUDE_CODE_API_KEY_HELPER_TTL_MS",
    ):
        monkeypatch.setenv(name, "1")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "subscription")
    monkeypatch.setenv("FORGE_TEST_KEEP", "kept")
    claude.stream(init(), result())

    assert run_skill("exam", ["final", "-d", "3"], claude.dir) == 0

    [call] = claude.calls()
    argv = call["argv"]
    assert argv[0] == "-p"
    assert argv[1].startswith("/exam-forge:exam final -d 3")
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    assert "--verbose" in argv
    assert argv[argv.index("--permission-mode") + 1] == "acceptEdits"
    allowed = argv[argv.index("--allowedTools") + 1 : argv.index("--disallowedTools")]
    assert {"Bash(forge *)", "Read", "Write", "Edit"} <= set(allowed)
    assert not [t for t in allowed if t.startswith("Bash(uv")]
    denied = argv[argv.index("--disallowedTools") + 1 :]
    assert {"Bash(forge run *)", "Bash(forge render *--n*)"} <= set(denied)
    env = call["env"]
    assert "ANTHROPIC_API_KEY" not in env
    assert "ANTHROPIC_AUTH_TOKEN" not in env
    assert "ANTHROPIC_BASE_URL" not in env
    assert not [k for k in env if k.startswith(("ANTHROPIC_", "CLAUDE_CODE_USE_", "CLAUDE_CODE_API_KEY_"))]
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "subscription"
    assert env["FORGE_TEST_KEEP"] == "kept"
    assert call["cwd"] == str(claude.dir)


def test_run_without_args_has_bare_prompt(claude):
    claude.stream(init(), result())
    run_skill("exam", [], claude.dir)
    assert claude.calls()[0]["argv"][1] == "/exam-forge:exam"


def test_cli_run_passes_options_through(claude):
    claude.stream(init(), result())

    assert main(["run", "exam", "final", "-d", "5", "--seed", "12"]) == 0

    [call] = claude.calls()
    assert call["argv"][1] == "/exam-forge:exam final -d 5 --seed 12"
    assert call["cwd"] == str(claude.dir)


def test_model_flag_passed_only_when_given(claude):
    claude.stream(init(), result())

    assert main(["run", "exam", "final"]) == 0
    assert main(["run", "--model", "opus", "exam", "final", "-d", "4"]) == 0

    default, chosen = (call["argv"] for call in claude.calls())
    assert "--model" not in default
    assert chosen[chosen.index("--model") + 1] == "opus"
    assert chosen.count("--model") == 1
    assert chosen[1] == "/exam-forge:exam final -d 4"


def test_cli_run_without_claude_fails(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("PATH", str(tmp_path))  # no claude there
    monkeypatch.chdir(tmp_path)

    assert main(["run", "exam", "final"]) == 127
    assert "claude" in capsys.readouterr().err


@pytest.mark.parametrize("skill", ["lecture", "video", "exma"])
def test_cli_run_accepts_only_exam_and_ingest(claude, capsys, skill):
    """The headless allow-lists fit the exam and ingest skills only: the others' checks would not run."""
    with pytest.raises(SystemExit) as exc:
        main(["run", skill, "2"])
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "forge run takes exam or ingest" in err
    assert "run lecture and video inside Claude Code" in err
    assert not (claude.dir.parent / "claude-calls.jsonl").exists()


def test_cli_run_help_names_exam_and_ingest(capsys):
    with pytest.raises(SystemExit):
        main(["run", "--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert "{exam,ingest}" in out
    assert "--model NAME" in out
    assert "run lecture and video inside Claude Code" in out


@pytest.mark.parametrize("args", [["exam", "--help"], ["exam", "final", "-h"], ["ingest", "--lectures", "x", "-h"]])
def test_help_after_the_skill_prints_runs_help_and_starts_no_session(claude, capsys, args):
    """A help flag after the skill is the user asking for help, never a prompt for claude."""
    assert main(["run", *args]) == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "{exam,ingest}" in out and "--model NAME" in out
    assert not (claude.dir.parent / "claude-calls.jsonl").exists()


@pytest.mark.parametrize("args", [["exam", "final", "-d", "3", "--model", "opus"], ["exam", "final", "--model=opus"],
                                  ["ingest", "notes.pdf", "--model", "sonnet"]])
def test_model_after_the_skill_is_refused(claude, capsys, args):
    """``--model`` after the skill would reach the skill's prompt and leave claude on its default."""
    assert main(["run", *args]) == 1
    assert capsys.readouterr().err == (
        f"error: --model goes before the skill: forge run --model NAME {args[0]} ...\n")
    assert not (claude.dir.parent / "claude-calls.jsonl").exists()


def test_a_model_name_starting_with_a_dash_is_refused(claude, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["run", "--model=-x", "exam", "final"])
    assert exc.value.code == 2
    assert "model name" in capsys.readouterr().err
    assert not (claude.dir.parent / "claude-calls.jsonl").exists()


TOY = Path(__file__).parents[1] / "examples" / "toy-course"


@pytest.mark.parametrize("course", ["course", "pack"])
def test_a_scope_too_thin_is_refused_before_claude_starts(claude, capsys, course):
    """The brief's capacity check, run before the session: a scope that cannot fill the kind's
    paper costs nothing (chapter 3's TD-practised patterns: no code one)."""
    shutil.copytree(TOY / "course", claude.dir / course)
    extra = ["--course", course] if course != "course" else []
    assert main(["run", "exam", "final", "-d", "5", *extra, "--chapters", "3", "--sources", "td"]) == 1
    assert capsys.readouterr().err == (
        "error: scope too thin for a final: 0 code patterns fill at most 0 Code items, it needs 2: "
        "widen the scope (more chapters or sources)\n")
    assert not (claude.dir.parent / "claude-calls.jsonl").exists()


@pytest.mark.parametrize("args", [
    ["final", "-d", "5", "--chapters", "1", "--sources", "td"],  # enough: 4 patterns, 1 code
    ["final", "--chapters", "one"],  # cannot be parsed: the skill decides
    ["final", "--chapters", "9"],  # not the capacity check's to refuse
    ["midterm"],  # no paper of the kind
    ["--seed", "3", "--instructions", "more code", "final", "--no-sit"],
])
def test_the_capacity_check_lets_the_rest_through(claude, args):
    shutil.copytree(TOY / "course", claude.dir / "course")
    claude.stream(init(), result())
    main(["run", "exam", *args])
    [call] = claude.calls()
    assert call["argv"][1] == "/exam-forge:exam " + shlex.join(args)


def _matches(rule: str, command: str) -> bool:
    """Whether a ``Bash(...)`` rule covers ``command`` (``*`` matches any text)."""
    m = re.fullmatch(r"Bash\((.*)\)", rule)
    return m is not None and fnmatch.fnmatchcase(command, m.group(1))


def test_headless_lists_let_the_exam_skill_sit_its_paper():
    """``forge exam sit`` runs under the unchanged lists; the denials still hold."""
    assert ALLOWED_TOOLS["exam"] == ("Bash(forge *)", "Bash(pdftoppm *)", "Read", "Write", "Edit", "Glob", "Grep")
    assert DISALLOWED_TOOLS == ("Bash(forge run *)", "Bash(forge render *--n*)")
    for command in ("forge exam sit exams/2026-12-03_final_d3 --course course", "forge exam sit exams/x"):
        assert any(_matches(rule, command) for rule in ALLOWED_TOOLS["exam"])
        assert not any(_matches(rule, command) for rule in DISALLOWED_TOOLS)
    assert any(_matches(rule, "forge run exam final") for rule in DISALLOWED_TOOLS)
    assert any(_matches(rule, "forge render exams/x --no-verify") for rule in DISALLOWED_TOOLS)


def skill_commands(text: str) -> list[str]:
    """Every shell command a SKILL.md gives: the lines of its bash blocks (continuations
    joined, comments left out) and its inline `forge ...` spans but `forge run`, which
    starts the headless run itself."""
    commands = []
    for lang, body in re.findall(r"^[ \t]*```(\w*)\n(.*?)^[ \t]*```", text, re.S | re.M):
        assert lang in ("", "bash", "yaml", "json", "tex", "latex"), f"a {lang} block: the headless run cannot run it"
        if lang == "bash":
            lines = body.replace("\\\n", " ").splitlines()
            commands += [line.strip() for line in lines if line.strip() and not line.strip().startswith("#")]
    return commands + [span for span in re.findall(r"`(forge [^`]+)`", text) if not span.startswith("forge run ")]


def test_ingest_allowlist_is_minimal():
    """The ingest list allows every command skills/ingest/SKILL.md runs, and nothing it does not."""
    commands = skill_commands((SKILLS / "ingest" / "SKILL.md").read_text(encoding="utf-8"))
    rules = [rule for rule in ALLOWED_TOOLS["ingest"] if rule.startswith("Bash(")]
    assert set(ALLOWED_TOOLS["ingest"]) - set(rules) == {"Read", "Write", "Edit", "Glob", "Grep"}
    assert commands
    for command in commands:
        shell = re.sub(r"<[\w.-]+>", "x", command)  # placeholders such as <course> are not redirections
        assert not re.search(r"[|;&<>`]|\$\(", shell), f"a compound command a rule cannot allow: {command}"
        # a bare mention (`forge split`) is the command with its arguments to come
        assert any(_matches(rule, command) or _matches(rule, f"{command} x") for rule in rules), (
            f"not allowed headless: {command}")
        assert not any(_matches(rule, command) for rule in DISALLOWED_TOOLS)
    for rule in rules:
        assert any(_matches(rule, command) for command in commands), f"{rule} allows what the skill never runs"
    for program in ("python3", "jupyter", "find", "grep", "perl", "sort", "ls", "pdftotext"):
        assert not any(_matches(rule, f"{program} x") for rule in rules)


# --- the stream -----------------------------------------------------------------------------


def test_stream_progress_lines():
    progress = Progress(Path("/home/student/toy-course"))
    lines = [out for line in SAMPLE.read_text(encoding="utf-8").splitlines() for out in progress.feed(line)]
    assert lines == [
        "→ forge exam stats final --course course",
        "  ✓",
        "→ forge history reserve exams/2026-12-04_final_d8 --kind final -d 8 --seed 4242 --patterns mean-varia…",
        "  ✓",
        "→ Write exam.py",
        "  ✓",
        "→ Write spec.yaml",
        "  ✓",
        "→ forge exam selfcheck exams/2026-12-04_final_d8 --course course",
        "  ✗ error: 2.1: pattern 'histogram-cod' is not in the blueprint",
        "→ Edit spec.yaml",
        "  ✓",
        "→ forge verify exams/2026-12-04_final_d8",
        "  ✓",
        "→ Glob exams/2026-12-04_final_d8/build/*.png",
        "→ Read build/sujet-1.png",
        "  ✓ Glob exams/2026-12-04_final_d8/build/*.png",
        "  ✗ Read build/sujet-1.png: File does not exist.",
        "→ TodoWrite",
        "  ✓",
        "→ forge history add exams/2026-12-04_final_d8",
        "  ✓",
    ]
    assert progress.exam_dir == EXAM
    assert progress.model == "claude-sonnet-4-5"
    assert progress.result["num_turns"] == 31


def test_stream_skips_what_it_does_not_know():
    progress = Progress(Path("/w"))
    for line in ("", "[1, 2]", '{"type": "stream_event", "event": {}}', '{"type": "assistant", "message": "x"}',
                 '{"type": "user", "message": {"content": "plain text"}}',
                 '{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "nope"}]}}',
                 '{"type": "assistant", "message": {"content": [{"type": "server_tool_use", "id": "s"}, 7]}}'):
        assert progress.feed(line) == []
    assert progress.feed('{"type": "assistant", "new": 1, "message": {"content": [{"type": "tool_use", "id": "t", '
                         '"name": "Bash", "input": {"command": "forge exam stats final"}, "extra": 1}]}}') == [
        "→ forge exam stats final"]
    assert progress.feed("Error: not logged in") == ["Error: not logged in"]
    assert progress.result is None and progress.exam_dir is None


def test_a_cancelled_or_refused_reservation_is_not_the_exam_folder():
    def call(n, command):
        return json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": f"t{n}", "name": "Bash", "input": {"command": command}}]}})

    def done(n, is_error=False):
        return json.dumps({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"t{n}", "is_error": is_error, "content": "x"}]}})

    progress = Progress(Path("/w"))
    for line in (call(1, "forge history reserve exams/a --kind final -d 3 --seed 1 --patterns p"), done(1, True)):
        progress.feed(line)
    assert progress.exam_dir is None
    for line in (call(2, "forge history reserve exams/b --kind final -d 3 --seed 1 --patterns p --history h.json"),
                 done(2)):
        progress.feed(line)
    assert (progress.exam_dir, progress.history) == ("exams/b", "h.json")
    for line in (call(3, "forge history cancel exams/b/"), done(3)):
        progress.feed(line)
    assert progress.exam_dir is None


@pytest.mark.parametrize("tokens, seconds, line", [
    ({"input": 2150, "output": 6100, "cache_read": 35000, "cache_creation": 4050}, 767.0,
     "tokens: 41.2k input (35.0k cached), 6.1k output · 12 min 47 s"),
    ({"input": 12, "output": 999, "cache_read": 0, "cache_creation": 0}, 47.4, "tokens: 12 input (0 cached), 999 output · 47 s"),
    ({"input": 900, "output": 52_000, "cache_read": 3_400_000, "cache_creation": 99_100}, 3725.0,
     "tokens: 3.5M input (3.4M cached), 52.0k output · 1 h 2 min"),
    ({}, None, "tokens: 0 input (0 cached), 0 output"),
])
def test_summary_line(tokens, seconds, line):
    assert summary_line(tokens, seconds) == line


# --- a whole run ----------------------------------------------------------------------------


def test_run_json_and_history_tokens(claude, capsys):
    assert main(["run", "exam", "final", "-d", "8"]) == 0

    out = capsys.readouterr().out.splitlines()
    assert out[0] == "→ forge exam stats final --course course"
    assert "  ✗ error: 2.1: pattern 'histogram-cod' is not in the blueprint" in out
    assert out[-3].startswith("Exam written: exams/2026-12-04_final_d8/sujet.pdf")
    assert out[-2] == "tokens: 41.2k input (35.0k cached), 6.1k output · 12 min 47 s"
    assert out[-1] == f"run: {claude.dir / EXAM / 'run.json'}"  # what the app reads the result from
    record = json.loads((claude.dir / EXAM / "run.json").read_text(encoding="utf-8"))
    started = record.pop("started")
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d", started)
    assert record == {
        "skill": "exam", "args": ["final", "-d", "8"], "model": "claude-sonnet-4-5", "seconds": 767.0, "turns": 31,
        "tokens": {"input": 2150, "output": 6100, "cache_read": 35000, "cache_creation": 4050}, "is_error": False,
    }
    [entry] = history.load_entries(claude.dir / "exams" / "history.json")
    assert (entry.dir, entry.planned) == ("2026-12-04_final_d8", False)
    assert (entry.tokens, entry.seconds, entry.model) == (record["tokens"], 767.0, "claude-sonnet-4-5")
    assert not list((claude.dir / "exams").glob(".*.tmp"))


def test_ingest_run_writes_run_ingest_json_in_the_course(claude, capsys):
    (claude.dir / "pack").mkdir()
    claude.stream(init("claude-opus-4-5"), result())

    assert main(["run", "--model", "opus", "ingest", "notes.pdf", "--course", "pack"]) == 0

    [call] = claude.calls()
    assert call["argv"][1] == "/exam-forge:ingest notes.pdf --course pack"
    allowed = call["argv"][call["argv"].index("--allowedTools") + 1 : call["argv"].index("--disallowedTools")]
    assert tuple(allowed) == ALLOWED_TOOLS["ingest"]
    record = json.loads((claude.dir / "pack" / "run-ingest.json").read_text(encoding="utf-8"))
    assert (record["skill"], record["args"], record["model"]) == ("ingest", ["notes.pdf", "--course", "pack"],
                                                                   "claude-opus-4-5")
    assert (record["seconds"], record["turns"], record["is_error"]) == (1.5, 1, False)
    assert capsys.readouterr().out.splitlines()[-3:] == [
        "done", "tokens: 10 input (0 cached), 5 output · 2 s", f"run: {claude.dir / 'pack' / 'run-ingest.json'}"]


def test_is_error_exit_1(claude, capsys):
    claude.stream(init(), result(is_error=True, subtype="error_during_execution", result="API Error: overloaded"))

    assert main(["run", "exam", "final"]) == 1

    captured = capsys.readouterr()
    # no exam folder reserved: no run.json, so no run: line
    assert captured.out.splitlines()[-2:] == ["API Error: overloaded", "tokens: 10 input (0 cached), 5 output · 2 s"]
    assert "error_during_execution" in captured.err


def test_the_exit_code_is_claudes(claude, monkeypatch, capsys):
    claude.stream(init(), result())
    monkeypatch.setenv("FAKE_CLAUDE_EXIT", "3")
    assert main(["run", "exam", "final"]) == 3
    claude.stream(init())  # no result event: an error, nothing recorded
    monkeypatch.setenv("FAKE_CLAUDE_EXIT", "0")
    assert main(["run", "exam", "final"]) == 1
    assert "claude ended without a result" in capsys.readouterr().err


def _default_signals() -> None:
    """In a child: SIGINT and SIGHUP back to their defaults, whatever the test run ignores."""
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGHUP, signal.SIG_DFL)


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP], ids=["SIGTERM", "SIGHUP"])
def test_cancel_terminates_child_and_cancels_reservation(claude, tmp_path, sig):
    """SIGTERM mid-run (the TUI's Cancel) or SIGHUP (the terminal closed): claude stopped,
    the plan cancelled, nothing written, 130."""
    pidfile = tmp_path / "claude.pid"
    env = {**os.environ, "FAKE_CLAUDE_STOP_AFTER": str(RESERVED), "FAKE_CLAUDE_PIDFILE": str(pidfile)}
    proc = subprocess.Popen([sys.executable, "-m", "forge.cli", "run", "exam", "final", "-d", "8"], cwd=claude.dir,
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            preexec_fn=_default_signals)
    try:
        _wait_for(pidfile)
        [entry] = history.load_entries(claude.dir / "exams" / "history.json")
        assert entry.planned and (claude.dir / EXAM).is_dir()
        proc.send_signal(sig)
        out, err = proc.communicate(timeout=60)
    finally:
        proc.kill()
    assert proc.returncode == 130
    assert _gone(int(pidfile.read_text(encoding="utf-8")))
    assert f"cancelled {EXAM}: its plan and its empty directory are removed" in out
    assert not [line for line in out.splitlines() if line.startswith("run: ")]
    assert "cancelled" in err
    assert history.load_entries(claude.dir / "exams" / "history.json") == []
    assert not (claude.dir / EXAM).exists()
    assert not list(claude.dir.rglob("run*.json"))


def test_cancel_kills_a_child_that_ignores_sigterm(claude, tmp_path, monkeypatch, capsys):
    """Ctrl-C in the terminal; claude ignores SIGTERM, so it is killed ``KILL_AFTER`` later."""
    pidfile = tmp_path / "claude.pid"
    monkeypatch.setenv("FAKE_CLAUDE_STOP_AFTER", str(RESERVED))
    monkeypatch.setenv("FAKE_CLAUDE_PIDFILE", str(pidfile))
    monkeypatch.setenv("FAKE_CLAUDE_IGNORE_TERM", "1")
    monkeypatch.setattr(run, "KILL_AFTER", 0.5)
    finished = threading.Event()

    def interrupt():
        while not pidfile.exists():
            if finished.wait(0.05):
                return
        os.kill(os.getpid(), signal.SIGINT)

    threading.Thread(target=interrupt, daemon=True).start()
    # SIGINT as in a terminal, whatever the test run inherited (a background job ignores it)
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        assert main(["run", "exam", "final"]) == 130
        assert signal.getsignal(signal.SIGINT) is signal.default_int_handler  # put back
    finally:
        finished.set()
        signal.signal(signal.SIGINT, previous)
    assert _gone(int(pidfile.read_text(encoding="utf-8")))
    assert f"cancelled {EXAM}" in capsys.readouterr().out
    assert history.load_entries(claude.dir / "exams" / "history.json") == []
    assert not list(claude.dir.rglob("run*.json"))


def test_an_error_while_reading_stops_claude_and_cancels_the_reservation(claude, tmp_path, monkeypatch):
    """The reader's stdout closed (the TUI quit): claude stopped, the plan cancelled, the error raised."""
    pidfile = tmp_path / "claude.pid"
    monkeypatch.setenv("FAKE_CLAUDE_STOP_AFTER", str(RESERVED))
    monkeypatch.setenv("FAKE_CLAUDE_PIDFILE", str(pidfile))
    feed = Progress.feed

    def broken_pipe(self, line):
        out = feed(self, line)
        if self.exam_dir is not None:  # the reservation seen, claude asleep after it
            _wait_for(pidfile)
            raise BrokenPipeError("the reader went away")
        return out

    monkeypatch.setattr(Progress, "feed", broken_pipe)
    with pytest.raises(BrokenPipeError):
        run_skill("exam", ["final"], claude.dir)
    assert _gone(int(pidfile.read_text(encoding="utf-8")))
    assert history.load_entries(claude.dir / "exams" / "history.json") == []
    assert not (claude.dir / EXAM).exists()
    assert not list(claude.dir.rglob("run*.json"))


def _reserved_then(*events):
    """The sample's lines up to its reservation (done), then ``events``."""
    head = [json.loads(line) for line in SAMPLE.read_text(encoding="utf-8").splitlines()[:RESERVED]]
    return [*head, *events]


@pytest.mark.parametrize("ending, exit_code, why", [
    ([result(is_error=True, subtype="error_during_execution", result="API Error: usage limit reached")], 0,
     "claude ended the run with an error (error_during_execution)"),
    ([], 1, "claude ended without a result (exit code 1)"),
    ([result()], 0, "claude stopped before forge history add"),
])
def test_a_run_that_ends_before_its_exam_is_recorded_cancels_its_plan(claude, monkeypatch, capsys, ending,
                                                                      exit_code, why):
    """The usage limit mid-run, a crash, or claude stopping early: the plan is not left planned
    (it would block its patterns for 24 h), no run.json, nothing in the history, exit non-zero."""
    claude.stream(*_reserved_then(*ending))
    monkeypatch.setenv("FAKE_CLAUDE_EXIT", str(exit_code))

    assert main(["run", "exam", "final", "-d", "8"]) == 1

    captured = capsys.readouterr()
    assert f"cancelled {EXAM}: its plan and its empty directory are removed" in captured.out
    assert not [line for line in captured.out.splitlines() if line.startswith("run: ")]
    assert captured.err.splitlines()[-1] == (
        f"error: {why}: the exam was not recorded, its plan is cancelled and no run.json is written")
    assert history.load_entries(claude.dir / "exams" / "history.json") == []
    assert not (claude.dir / EXAM).exists()
    assert not list(claude.dir.rglob("run*.json"))


def test_a_failed_run_keeps_what_it_wrote_but_not_its_plan(claude, monkeypatch, tmp_path, capsys):
    """Files already written stay (the student may look at them); the plan goes, no run.json."""
    files = tmp_path / "files.json"
    files.write_text(json.dumps({f"{EXAM}/exam.py": "SEED = 1\n"}), encoding="utf-8")
    monkeypatch.setenv("FAKE_CLAUDE_FILES", str(files))
    claude.stream(*_reserved_then(result(is_error=True, subtype="error_max_turns", result="")))

    assert main(["run", "exam", "final"]) == 1

    out = capsys.readouterr().out
    assert f"cancelled {EXAM}: its plan is removed (the directory is not empty: kept)" in out
    assert "tokens: 10 input (0 cached), 5 output · 2 s" in out.splitlines()  # what it cost, all the same
    assert history.load_entries(claude.dir / "exams" / "history.json") == []
    assert sorted(p.name for p in (claude.dir / EXAM).iterdir()) == ["exam.py"]


def _verified_exam(tmp_path: Path, monkeypatch) -> Path:
    """An exam whose verify.log is current, which the fake claude copies into the sample's exam folder
    just before the run ends (verify.state is binary; the folder must not exist when it is reserved)."""
    from forge.course import load_course
    from forge.exam.verify import verify_exam

    exam = tmp_path / "verified"
    shutil.copytree(FIXTURES / "exam_ok", exam)
    assert verify_exam(exam, load_course(FIXTURES / "course_min")).ok
    assert (exam / "verify.log").is_file()
    monkeypatch.setenv("FAKE_CLAUDE_COPY", f"{exam}:{EXAM}")
    return exam


def _cut_off(claude):
    claude.stream(*_reserved_then(result(is_error=True, subtype="error_during_execution", result="usage limit")))
    return main(["run", "exam", "final", "-d", "8"])


def test_a_verified_exam_cut_off_before_it_is_recorded_says_how_to_record_it(claude, tmp_path, monkeypatch, capsys):
    """The usage limit hit during the blind sit: the plan goes, the verified exam stays and the run says so."""
    _verified_exam(tmp_path, monkeypatch)

    assert _cut_off(claude) == 1

    captured = capsys.readouterr()
    assert (f"the exam in {EXAM} is verified: forge history add {EXAM} records it (local, free)"
            in captured.out.splitlines())
    assert captured.err.splitlines()[-1].startswith("error: claude ended the run with an error")
    assert history.load_entries(claude.dir / "exams" / "history.json") == []  # the plan is cancelled all the same
    assert (claude.dir / EXAM / "spec.yaml").is_file()


@pytest.mark.parametrize("change", ["never verified", "edited after verify"])
def test_an_exam_that_is_not_verified_gets_no_recovery_line(claude, tmp_path, monkeypatch, capsys, change):
    exam = _verified_exam(tmp_path, monkeypatch)
    if change == "never verified":
        (exam / "verify.log").unlink()
    else:
        with (exam / "spec.yaml").open("a", encoding="utf-8") as f:
            f.write("\n# edited after verify\n")

    assert _cut_off(claude) == 1

    assert "is verified" not in capsys.readouterr().out


def test_a_signal_before_the_reserve_result_still_cancels_the_plan(claude, tmp_path):
    """The reserve ran (its tool_use was issued) but its result had not streamed when SIGTERM
    came: the pending reserve names the folder, and its plan is cancelled."""
    pidfile = tmp_path / "claude.pid"
    env = {**os.environ, "FAKE_CLAUDE_STOP_AFTER": str(RESERVED - 1), "FAKE_CLAUDE_PIDFILE": str(pidfile)}
    proc = subprocess.Popen([sys.executable, "-m", "forge.cli", "run", "exam", "final", "-d", "8"], cwd=claude.dir,
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            preexec_fn=_default_signals)
    try:
        _wait_for(pidfile)
        [entry] = history.load_entries(claude.dir / "exams" / "history.json")
        assert entry.planned
        proc.send_signal(signal.SIGTERM)
        out, _ = proc.communicate(timeout=60)
    finally:
        proc.kill()
    assert proc.returncode == 130
    assert f"cancelled {EXAM}: its plan and its empty directory are removed" in out
    assert history.load_entries(claude.dir / "exams" / "history.json") == []
    assert not (claude.dir / EXAM).exists()


def test_signals_the_launcher_ignores_stay_ignored():
    """A background job's SIGINT and nohup's SIGHUP stay ignored; SIGTERM is always handled."""
    previous = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM)}
    try:
        for ignored in (signal.SIG_IGN, signal.SIG_DFL):
            signal.signal(signal.SIGINT, ignored)
            signal.signal(signal.SIGHUP, ignored)
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
            with run._Stop().handling() as stop:
                expected = signal.SIG_IGN if ignored is signal.SIG_IGN else stop
                assert signal.getsignal(signal.SIGINT) is expected
                assert signal.getsignal(signal.SIGHUP) is expected
                assert signal.getsignal(signal.SIGTERM) is stop
            assert signal.getsignal(signal.SIGINT) is ignored and signal.getsignal(signal.SIGHUP) is ignored
            assert signal.getsignal(signal.SIGTERM) is signal.SIG_DFL
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


# --- the history entry --------------------------------------------------------------------


def test_history_entry_without_tokens_loads(tmp_path, capsys):
    path = tmp_path / "exams" / "history.json"
    path.parent.mkdir()
    old = {"dir": "a", "kind": "final", "difficulty": 3, "seed": 1, "context_summary": "c",
           "patterns": ["p"], "created": "2026-01-01T10:00:00+01:00", "sat": True}
    path.write_text(json.dumps([old, {**old, "dir": "b"}]), encoding="utf-8")

    entries = history.load_entries(path)
    assert [(e.tokens, e.seconds, e.model) for e in entries] == [({}, None, "")] * 2
    assert main(["history", "recent", "--history", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)[0]["dir"] == "b"

    history.set_run(path, tmp_path / "exams" / "b", {"tokens": {"input": 1, "output": 2}, "seconds": 3.5,
                                                    "model": "m", "turns": 9})
    a, b = history.load_entries(path)
    assert a == entries[0]
    assert (b.tokens, b.seconds, b.model, b.sat, b.created) == ({"input": 1, "output": 2}, 3.5, "m", True, old["created"])
    with pytest.raises(ValueError, match="is not in"):
        history.set_run(path, tmp_path / "exams" / "c", {})


def test_ingest_takes_folder_arguments_as_one_prompt():
    command = run.claude_command("ingest", ["--lectures", "my notes", "--exams", "annales", "--td", "tds"])
    assert command[2] == "/exam-forge:ingest --lectures 'my notes' --exams annales --td tds"
    for rule in ("Bash(forge sources scan *)", "Bash(forge sources record *)"):
        assert rule in command


def test_ingest_passes_repeated_roles_and_files_through_unchanged(claude, capsys):
    """Roles can share a folder: each option repeated, a file as well as a folder."""
    claude.stream(init(), result())
    args = ["--lectures", "pdfs/slides", "--lectures", "pdfs/notes.pdf", "--exams", "pdfs/papers.pdf",
            "--course", "course"]
    assert main(["run", "ingest", *args]) == 0
    [call] = claude.calls()
    assert call["argv"][1] == "/exam-forge:ingest " + " ".join(args)
