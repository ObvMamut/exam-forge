import subprocess

import pytest

from forge.cli import main
from forge.run import run_skill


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
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    monkeypatch.setenv("FORGE_TEST_KEEP", "kept")

    code = run_skill("exam", ["final", "-d", "3"], tmp_path)

    assert code == 3
    [(argv, kwargs)] = calls
    assert argv[0] == "claude"
    assert "-p" in argv
    prompt = argv[argv.index("-p") + 1]
    assert prompt.startswith("/exam-forge:exam final -d 3")
    assert argv[argv.index("--permission-mode") + 1] == "acceptEdits"
    tools = argv[argv.index("--allowedTools") + 1 :]
    assert {"Bash(forge *)", "Bash(uv *)", "Read", "Write", "Edit"} <= set(tools)
    env = kwargs["env"]
    assert "ANTHROPIC_API_KEY" not in env
    assert "ANTHROPIC_AUTH_TOKEN" not in env
    assert "ANTHROPIC_BASE_URL" not in env
    assert "CLAUDE_CODE_USE_BEDROCK" not in env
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
