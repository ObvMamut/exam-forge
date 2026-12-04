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


USAGE = """usage: exam-forge [-h]

The exam-forge terminal app: Sources, Exams and History tabs for the course in the current folder
(it opens there and keeps its settings in exam-forge.yaml). It takes no arguments.

It needs Textual, the tui extra: uv sync --extra tui, or pip install 'exam-forge[tui]'.
`forge tui` is the same thing."""


def main(argv: list[str] | None = None) -> int:
    """Open the app in the current folder; 1 with one line on stderr without Textual.

    ``-h``/``--help`` prints the usage and exits 0, any other argument prints it on stderr and exits 2;
    the app never starts in those cases.
    """
    argv = sys.argv[1:] if argv is None else argv
    if argv in (["-h"], ["--help"]):
        print(USAGE)
        return 0
    if argv:
        print(f"exam-forge: unexpected argument: {argv[0]}\n{USAGE}", file=sys.stderr)
        return 2
    try:
        import textual  # noqa: F401
    except ImportError:
        print(INSTALL_HINT, file=sys.stderr)
        return 1
    from forge.tui.app import run

    return run(Path.cwd())


def _cmd_tui(args: argparse.Namespace) -> int:
    return main(args.extra)


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("tui", help=HELP, usage="forge tui [-h]", description=USAGE.split("\n", 2)[2],
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("extra", nargs="*", help=argparse.SUPPRESS)  # main() refuses it with the usage
    p.set_defaults(func=_cmd_tui)
