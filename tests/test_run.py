import fnmatch
import re
import subprocess

import pytest

from forge.cli import main
from forge.run import ALLOWED_TOOLS, DISALLOWED_TOOLS, run_skill


@pytest.fixture
def calls(monkeypatch):
    """Record every ``subprocess.call`` instead of starting ``claude``."""
    seen = []

    def fake_call(argv, **kwargs):
        seen.append((argv, kwargs))
        return 3

    monkeypatch.setattr(subprocess, "call", fake_call)
    return seen


def test_run_builds_claude_command(calls, monkeypatch, tmp_path):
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

    code = run_skill("exam", ["final", "-d", "3"], tmp_path)

    assert code == 3
    [(argv, kwargs)] = calls
    assert argv[0] == "claude"
    assert "-p" in argv
    prompt = argv[argv.index("-p") + 1]
    assert prompt.startswith("/exam-forge:exam final -d 3")
    assert argv[argv.index("--permission-mode") + 1] == "acceptEdits"
    allowed = argv[argv.index("--allowedTools") + 1 : argv.index("--disallowedTools")]
    assert {"Bash(forge *)", "Read", "Write", "Edit"} <= set(allowed)
    assert not [t for t in allowed if t.startswith("Bash(uv")]
    denied = argv[argv.index("--disallowedTools") + 1 :]
    assert {"Bash(forge run *)", "Bash(forge render *--n*)"} <= set(denied)
    env = kwargs["env"]
    assert "ANTHROPIC_API_KEY" not in env
    assert "ANTHROPIC_AUTH_TOKEN" not in env
    assert "ANTHROPIC_BASE_URL" not in env
    assert not [k for k in env if k.startswith(("ANTHROPIC_", "CLAUDE_CODE_USE_", "CLAUDE_CODE_API_KEY_"))]
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "subscription"
    assert env["FORGE_TEST_KEEP"] == "kept"
    assert kwargs["cwd"] == tmp_path


def test_run_without_args_has_bare_prompt(calls, tmp_path):
    run_skill("exam", [], tmp_path)
    [(argv, _)] = calls
    assert argv[argv.index("-p") + 1] == "/exam-forge:exam"


def test_cli_run_passes_options_through(calls, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)

    assert main(["run", "exam", "final", "-d", "5", "--seed", "12"]) == 3

    [(argv, kwargs)] = calls
    assert argv[argv.index("-p") + 1] == "/exam-forge:exam final -d 5 --seed 12"
    assert kwargs["cwd"] == tmp_path


def test_cli_run_without_claude_fails(monkeypatch, tmp_path, capsys):
    def missing(argv, **kwargs):
        raise FileNotFoundError(argv[0])

    monkeypatch.setattr(subprocess, "call", missing)
    monkeypatch.chdir(tmp_path)

    assert main(["run", "exam", "final"]) == 127
    assert "claude" in capsys.readouterr().err


@pytest.mark.parametrize("skill", ["ingest", "lecture", "video", "exma"])
def test_cli_run_accepts_only_exam(calls, capsys, skill):
    """The headless allow-list fits the exam skill only: the others' checks would not run."""
    with pytest.raises(SystemExit) as exc:
        main(["run", skill, "2"])
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "forge run takes only exam" in err
    assert "run ingest, lecture and video inside Claude Code" in err
    assert calls == []


def test_cli_run_help_names_only_exam(capsys):
    with pytest.raises(SystemExit):
        main(["run", "--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert "{exam}" in out
    assert "run ingest, lecture and video inside Claude Code" in out


def _matches(rule: str, command: str) -> bool:
    """Whether a ``Bash(...)`` rule covers ``command`` (``*`` matches any text)."""
    m = re.fullmatch(r"Bash\((.*)\)", rule)
    return m is not None and fnmatch.fnmatchcase(command, m.group(1))


def test_headless_lists_let_the_exam_skill_sit_its_paper():
    """``forge exam sit`` runs under the unchanged lists; the denials still hold."""
    assert ALLOWED_TOOLS == ("Bash(forge *)", "Bash(pdftoppm *)", "Read", "Write", "Edit", "Glob", "Grep")
    assert DISALLOWED_TOOLS == ("Bash(forge run *)", "Bash(forge render *--n*)")
    for command in ("forge exam sit exams/2026-12-03_final_d3 --course course", "forge exam sit exams/x"):
        assert any(_matches(rule, command) for rule in ALLOWED_TOOLS)
        assert not any(_matches(rule, command) for rule in DISALLOWED_TOOLS)
    assert any(_matches(rule, "forge run exam final") for rule in DISALLOWED_TOOLS)
    assert any(_matches(rule, "forge render exams/x --no-verify") for rule in DISALLOWED_TOOLS)
