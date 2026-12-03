import argparse
import importlib
import sys

import pytest

from forge import cli
from forge.cli import main


def test_version_flag(capsys):
    assert main(["--version"]) == 0
    assert "0.1.0" in capsys.readouterr().out


def test_unknown_command_exits_2():
    with pytest.raises(SystemExit) as exc:
        main(["no-such-command"])
    assert exc.value.code == 2


def broken(monkeypatch, *modules: str) -> None:
    """Importing any of ``modules`` raises, as a module with a broken import would."""
    for name in modules:
        monkeypatch.delitem(sys.modules, name, raising=False)
        monkeypatch.setitem(sys.modules, name, None)  # import of <name> halted: ImportError


def test_a_broken_module_of_another_group_does_not_block_exam(monkeypatch, capsys):
    broken(monkeypatch, "forge.video.pipeline", "forge.video.setup", "forge.lecture.build")
    with pytest.raises(SystemExit) as exc:
        main(["exam", "--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "selfcheck" in out and "sit" in out


def test_help_lists_every_command_without_importing_any(monkeypatch, capsys):
    broken(monkeypatch, *{module for _, module, _ in cli.COMMANDS})
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for name, _, help_ in cli.COMMANDS:
        assert name in out
        assert " ".join(help_.split()[:4]) in " ".join(out.split())


def test_the_listing_says_what_each_module_registers():
    """``forge --help`` lists, for each command, the help its module gives it."""
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    for module in dict.fromkeys(module for _, module, _ in cli.COMMANDS):
        importlib.import_module(module).register(sub)
    registered = {action.dest: action.help for action in sub._choices_actions}
    assert registered == {name: help_ for name, _, help_ in cli.COMMANDS}


def test_the_invoked_command_runs_from_its_own_module(monkeypatch, tmp_path, capsys):
    broken(monkeypatch, "forge.video.pipeline", "forge.exam.render")
    assert main(["verify", str(tmp_path / "missing")]) == 1
    assert "is not a directory" in capsys.readouterr().err
