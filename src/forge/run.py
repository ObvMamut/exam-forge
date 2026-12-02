"""``forge run``: run an exam-forge skill headless, with ``claude -p``.

``forge run exam final -d 3`` runs ``/exam-forge:exam final -d 3`` in the
current directory (the course workspace) and returns claude's exit code.

The child always runs on the Claude subscription login: every ``ANTHROPIC_*``
variable (API keys, auth tokens, gateway URLs) and the cloud-provider switches
are removed from its environment, so a run can never be billed to a metered API.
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
# Rule syntax as documented by ``claude --help`` (2.1.334): ``"Bash(git *)"``.
# pdftoppm rasterises the PDFs for the exam skill's layout check; Glob and Grep are
# listed so the read-only searches the skills use never depend on defaults.
ALLOWED_TOOLS = (
    "Bash(forge *)",
    "Bash(uv *)",
    "Bash(pdftoppm *)",
    "Read",
    "Write",
    "Edit",
    "Glob",
    "Grep",
)
_PROVIDER_SWITCHES = ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY")


def child_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """``environ`` (default ``os.environ``) without anything that switches billing."""
    env = dict(os.environ if environ is None else environ)
    return {
        name: value
        for name, value in env.items()
        if not name.startswith("ANTHROPIC_") and name not in _PROVIDER_SWITCHES
    }


def claude_command(skill: str, args: list[str]) -> list[str]:
    prompt = f"/{PLUGIN}:{skill}" + (f" {shlex.join(args)}" if args else "")
    # --allowedTools takes a variadic list: it must stay last.
    return ["claude", "-p", prompt, "--permission-mode", "acceptEdits", "--allowedTools", *ALLOWED_TOOLS]


def run_skill(skill: str, args: list[str], cwd: Path) -> int:
    """Run ``/exam-forge:<skill> <args>`` with ``claude -p`` in ``cwd``; its exit code."""
    return subprocess.call(claude_command(skill, args), cwd=cwd, env=child_env())


def _cmd_run(args: argparse.Namespace) -> int:
    try:
        return run_skill(args.skill, args.args, Path.cwd())
    except FileNotFoundError:
        print("error: claude not found on PATH (install Claude Code and log in)", file=sys.stderr)
        return 127


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser(
        "run",
        help="run an exam-forge skill headless with claude -p (e.g. forge run exam final -d 3)",
    )
    p.add_argument("skill", help="skill name, e.g. exam, ingest, lecture")
    p.add_argument("args", nargs=argparse.REMAINDER, help="arguments passed to the skill")
    p.set_defaults(func=_cmd_run)
