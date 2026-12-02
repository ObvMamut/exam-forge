"""Command-line entry point for ``forge``.

Each feature module exposes ``register(sub)``, which adds its subcommand(s) to
the argparse subparsers and binds a handler with
``parser.set_defaults(func=handler)``. A handler takes the parsed
``argparse.Namespace`` and returns an exit code.
"""

from __future__ import annotations

import argparse
import importlib
import sys

from forge import __version__

# Dotted names of modules exposing ``register(sub)``. Later tasks append here.
COMMAND_MODULES: tuple[str, ...] = (
    "forge.sources.pdfsplit",
    "forge.sources.notebooks",
    "forge.blueprint",
    "forge.exam.verify",
    "forge.video.pipeline",
    "forge.video.setup",
    "forge.lecture.build",
    "forge.exam.render",
    "forge.exam.history",
    "forge.run",
    "forge.exam.commands",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="forge",
        description="Forge exams, lectures and videos from course material.",
    )
    parser.add_argument(
        "--version", action="store_true", help="print the version and exit"
    )
    sub = parser.add_subparsers(dest="command", metavar="<command>")
    for name in COMMAND_MODULES:
        importlib.import_module(name).register(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version:
        print(__version__)
        return 0
    if args.command is None:
        parser.print_help(sys.stderr)
        return 2
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
