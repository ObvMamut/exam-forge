"""Command-line entry point for ``forge``.

Each feature module exposes ``register(sub)``, which adds its subcommand(s) to
the argparse subparsers and binds a handler with
``parser.set_defaults(func=handler)``. A handler takes the parsed
``argparse.Namespace`` and returns an exit code.

Only the invoked command's module is imported: a module that fails to import (a
missing optional dependency of the video pipeline, say) never blocks another
command. ``forge --help`` lists every command from ``COMMANDS`` without importing any.
"""

from __future__ import annotations

import argparse
import importlib
import sys

from forge import __version__

# (command, the module whose ``register(sub)`` adds it, the help ``forge --help`` lists:
# the one that module gives it). Later tasks append here.
COMMANDS: tuple[tuple[str, str, str], ...] = (
    ("pages", "forge.sources.pdfsplit", "extract a PDF page by page with an index"),
    ("split", "forge.sources.pdfsplit", "split course sources per sources/manifest.yaml"),
    ("nb2txt", "forge.sources.notebooks", "convert a notebook to text (outputs dropped)"),
    ("sources", "forge.sources.scan", "the course's input folders by role: what is new or changed"),
    ("course", "forge.blueprint", "course configuration commands"),
    ("blueprint", "forge.blueprint", "blueprint commands"),
    ("verify", "forge.exam.verify", "run every check of an exam and write verify.log (exit 1 on errors)"),
    ("video", "forge.video.pipeline", "narrated video pipeline"),
    (
        "setup-video",
        "forge.video.setup",
        "check the video toolchain, install the voice engine and the transcriber, "
        "download the voice and the models",
    ),
    ("lecture", "forge.lecture.build", "lecture commands"),
    (
        "render",
        "forge.exam.render",
        "compile sujet.pdf, corrige.pdf and indices.pdf (hints) of an exam with XeLaTeX",
    ),
    ("history", "forge.exam.history", "record generated exams and list the recent ones"),
    ("run", "forge.run", "run the exam or ingest skill headless with claude -p (e.g. forge run exam final -d 3)"),
    ("exam", "forge.exam.commands", "helpers of the exam skill: brief, stats of the real papers, selfcheck, sit"),
    ("index", "forge.index", "build the course pack's search index (for forge search)"),
    ("search", "forge.index", "search the course pack's text (BM25 over the index of forge index build)"),
    ("tui", "forge.tui", "open the terminal app in this folder: sources, exams, history (needs the tui extra)"),
)


def _invoked(argv: list[str]) -> str | None:
    """The command ``argv`` names: its first argument that is not an option (none take a value)."""
    return next((arg for arg in argv if not arg.startswith("-")), None)


def build_parser(command: str | None = None) -> argparse.ArgumentParser:
    """The parser, with ``command``'s module registered and every other command listed only."""
    parser = argparse.ArgumentParser(
        prog="forge",
        description="Forge exams, lectures and videos from course material.",
    )
    parser.add_argument(
        "--version", action="store_true", help="print the version and exit"
    )
    sub = parser.add_subparsers(dest="command", metavar="<command>")
    module = next((m for name, m, _ in COMMANDS if name == command), None)
    for name, owner, help_ in COMMANDS:
        if owner != module:
            sub.add_parser(name, help=help_)
        elif name not in sub.choices:  # the module registers all its commands at once
            importlib.import_module(owner).register(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser = build_parser(_invoked(argv))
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
