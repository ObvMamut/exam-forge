"""``forge exam``: the exam skill's helpers, ``stats`` and ``selfcheck``."""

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
    from forge.exam.selfcheck import selfcheck

    problems = selfcheck(Path(args.exam_dir))
    for p in problems:
        print(p)
    if problems:
        print(f"selfcheck: {len(problems)} problem{'s' if len(problems) != 1 else ''}")
        return 1
    print("selfcheck OK")
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("exam", help="helpers of the exam skill: stats of the real papers, selfcheck")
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
    check.set_defaults(func=_cmd_selfcheck)
