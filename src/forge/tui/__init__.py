"""The terminal app (``exam-forge``, or ``forge tui``): needs Textual, the ``tui`` extra.

Nothing here imports Textual until the app opens, so ``forge`` starts as fast as ever and a
missing extra is one line saying how to install it.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HELP = "open the terminal app in this folder: sources, exams, history (needs the tui extra)"
INSTALL_HINT = ("error: the terminal app needs Textual: install the tui extra "
                "(uv sync --extra tui, or pip install 'exam-forge[tui]')")


def main() -> int:
    """Open the app in the current folder; 1 with one line on stderr without Textual."""
    try:
        import textual  # noqa: F401
    except ImportError:
        print(INSTALL_HINT, file=sys.stderr)
        return 1
    from forge.tui.app import run

    return run(Path.cwd())


def _cmd_tui(args: argparse.Namespace) -> int:
    return main()


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("tui", help=HELP, description=f"{HELP[0].upper()}{HELP[1:]}.")
    p.set_defaults(func=_cmd_tui)
