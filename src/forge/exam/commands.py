"""``forge exam``: the exam skill's helpers, ``stats``, ``selfcheck`` and ``sit``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _cmd_stats(args: argparse.Namespace) -> int:
    import yaml

    from forge.course import load_course
    from forge.exam.stats import report

    try:
        text = report(load_course(Path(args.course)), args.kind)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(text, end="")
    return 0


def _cmd_selfcheck(args: argparse.Namespace) -> int:
    from forge.exam.selfcheck import selfcheck, selfcheck_warnings

    problems = selfcheck(Path(args.exam_dir), Path(args.course) if args.course else None)
    warnings = selfcheck_warnings(Path(args.exam_dir))
    for p in problems:
        print(p)
    for w in warnings:
        print(f"warning: {w}")
    if problems:
        print(f"selfcheck: {len(problems)} problem{'s' if len(problems) != 1 else ''}")
        return 1
    print("selfcheck OK" + (f" ({len(warnings)} warning{'s' if len(warnings) != 1 else ''})" if warnings else ""))
    return 0


def _cmd_sit(args: argparse.Namespace) -> int:
    from forge.exam.sit import run_sit

    return run_sit(Path(args.exam_dir), Path(args.course), Path(args.reply) if args.reply else None)


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("exam", help="helpers of the exam skill: stats of the real papers, selfcheck, sit")
    esub = p.add_subparsers(dest="exam_command", metavar="<subcommand>", required=True)

    stats = esub.add_parser(
        "stats", help="structure, Question/Code mix, themes and pattern frequencies of the real papers"
    )
    stats.add_argument("kind", help="exam kind, a key of formats in course.yaml (e.g. final)")
    stats.add_argument("--course", default="course", help="course directory (default: ./course)")
    stats.set_defaults(func=_cmd_stats)

    check = esub.add_parser(
        "selfcheck", help="static checks of an exam's spec.yaml and exam.py, before forge verify"
    )
    check.add_argument("exam_dir", help="exam directory holding exam.py and spec.yaml")
    check.add_argument(
        "--course",
        help="course directory: also refuse the patterns its blueprint marks out of scope "
        "(default: not checked here; forge verify always checks them)",
    )
    check.set_defaults(func=_cmd_selfcheck)

    sit = esub.add_parser(
        "sit",
        help="have a fresh claude sit the blank paper of a verified exam, then score its answers "
        "against the verified values (writes sit.json and sit.log)",
    )
    sit.add_argument("exam_dir", help="exam directory, verified by forge verify")
    sit.add_argument("--course", default="course", help="course directory (default: ./course)")
    sit.add_argument(
        "--reply", metavar="FILE", help="score the reply saved in FILE instead of running claude"
    )
    sit.set_defaults(func=_cmd_sit)
