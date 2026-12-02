"""``forge run``: run the exam skill headless, with ``claude -p``.

``forge run exam final -d 3`` runs ``/exam-forge:exam final -d 3`` in the
current directory (the course workspace) and returns claude's exit code.
Only ``exam`` is accepted: the allow-list below has what the exam skill needs,
and the ingest, lecture and video skills run checks (python3, node, ffmpeg) that
it would block, so they run inside Claude Code.

The child is meant to run on the Claude subscription login: its environment
loses every ``ANTHROPIC_*`` variable (API keys, auth tokens, gateway URLs), every
``CLAUDE_CODE_USE_*`` provider switch and every ``CLAUDE_CODE_API_KEY_*``
setting known to claude 2.1.334. Settings files (an ``apiKeyHelper``, say) are
outside this module's reach.
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

PLUGIN = "exam-forge"
SKILLS = ("exam",)  # the skills whose every command ALLOWED_TOOLS permits
_ELSEWHERE = "run ingest, lecture and video inside Claude Code (/exam-forge:<skill>)"
# Rule syntax as documented by ``claude --help`` (2.1.334): ``"Bash(git *)"``; a
# ``*`` matches any text and may sit anywhere in the rule.
# pdftoppm rasterises the PDFs for the exam skill's layout check; Glob and Grep are
# listed so the read-only searches the skills use never depend on defaults.
ALLOWED_TOOLS = (
    "Bash(forge *)",
    "Bash(pdftoppm *)",
    "Read",
    "Write",
    "Edit",
    "Glob",
    "Grep",
)
# Deny wins over allow. No recursive run. ``forge render`` has no option that skips the
# verify gate any more; the second rule stays as defence in depth should one return
# (``*--n*`` also catches the abbreviations argparse accepts, ``--no-verify``, ``--n``).
DISALLOWED_TOOLS = ("Bash(forge run *)", "Bash(forge render *--n*)")
_BILLING_PREFIXES = ("ANTHROPIC_", "CLAUDE_CODE_USE_", "CLAUDE_CODE_API_KEY_")


def child_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """``environ`` (default ``os.environ``) without the variables that switch billing."""
    env = dict(os.environ if environ is None else environ)
    return {name: value for name, value in env.items() if not name.startswith(_BILLING_PREFIXES)}


def claude_command(skill: str, args: list[str]) -> list[str]:
    prompt = f"/{PLUGIN}:{skill}" + (f" {shlex.join(args)}" if args else "")
    # Both tool flags take variadic lists: they stay last, after the prompt.
    return [
        "claude", "-p", prompt, "--permission-mode", "acceptEdits",
        "--allowedTools", *ALLOWED_TOOLS,
        "--disallowedTools", *DISALLOWED_TOOLS,
    ]


def run_skill(skill: str, args: list[str], cwd: Path) -> int:
    """Run ``/exam-forge:<skill> <args>`` with ``claude -p`` in ``cwd``; its exit code."""
    return subprocess.call(claude_command(skill, args), cwd=cwd, env=child_env())


def _skill(name: str) -> str:
    if name not in SKILLS:
        raise argparse.ArgumentTypeError(f"forge run takes only exam, not {name!r}: {_ELSEWHERE}")
    return name


def _cmd_run(args: argparse.Namespace) -> int:
    try:
        return run_skill(args.skill, args.args, Path.cwd())
    except FileNotFoundError:
        print("error: claude not found on PATH (install Claude Code and log in)", file=sys.stderr)
        return 127


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser(
        "run",
        help="run the exam skill headless with claude -p (e.g. forge run exam final -d 3)",
        description=f"Run the exam skill headless with claude -p; {_ELSEWHERE}.",
    )
    p.add_argument("skill", type=_skill, choices=SKILLS, help=f"exam only; {_ELSEWHERE}")
    p.add_argument("args", nargs=argparse.REMAINDER, help="arguments passed to the skill")
    p.set_defaults(func=_cmd_run)
