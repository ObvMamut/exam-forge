"""``forge exam``: the exam skill's helpers, ``brief``, ``stats``, ``selfcheck`` and ``sit``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _cmd_stats(args: argparse.Namespace) -> int:
    import yaml

    from forge.course import level_text, load_course
    from forge.exam.history import abandoned_line, live_entries, recent
    from forge.exam.spec import parse_chapters, parse_sources
    from forge.exam.stats import RECENT, report

    try:
        chapters = parse_chapters(args.chapters) if args.chapters is not None else None
        sources = parse_sources(args.sources) if args.sources is not None else None
        course = load_course(Path(args.course))
        text = report(course, args.kind, recent(Path(args.history), RECENT), chapters, sources)
        if args.d is not None:
            text = f"difficulty {args.d}/10: {level_text(course.config, args.d)}\n" + text
        line = abandoned_line(live_entries(Path(args.history))[1])
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(text, end="")
    if line:
        print(line)
    return 0


def _cmd_brief(args: argparse.Namespace) -> int:
    import yaml

    from forge.course import load_course
    from forge.exam.brief import brief, details, parse_patterns
    from forge.exam.history import abandoned_line, live_entries, recent
    from forge.exam.spec import parse_chapters, parse_sources
    from forge.exam.stats import RECENT, scope_capacity

    short = None
    try:
        chapters = parse_chapters(args.chapters) if args.chapters is not None else None
        sources = parse_sources(args.sources) if args.sources is not None else None
        patterns = parse_patterns(args.patterns) if args.patterns is not None else None
        course = load_course(Path(args.course))
        if patterns is not None:
            text, line = details(course, args.kind, patterns, args.d, chapters, sources), None
        else:
            text = brief(course, args.kind, args.d, recent(Path(args.history), RECENT), chapters, sources)
            line = abandoned_line(live_entries(Path(args.history))[1])
            short = scope_capacity(course, args.kind, chapters, sources).short()
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(text, end="")
    if line:
        print(line)
    if short:  # the list is printed, so the report can say what the scope holds
        print(f"error: {short}", file=sys.stderr)
        return 1
    return 0


def _cmd_selfcheck(args: argparse.Namespace) -> int:
    from forge.exam.selfcheck import selfcheck, selfcheck_warnings

    course = Path(args.course) if args.course else None
    problems = selfcheck(Path(args.exam_dir), course)
    warnings = selfcheck_warnings(Path(args.exam_dir), course)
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
    p = sub.add_parser("exam", help="helpers of the exam skill: brief, stats of the real papers, selfcheck, sit")
    esub = p.add_subparsers(dest="exam_command", metavar="<subcommand>", required=True)

    stats = esub.add_parser(
        "stats", help="structure, Question/Code mix, themes and pattern frequencies of the real papers"
    )
    stats.add_argument("kind", help="exam kind, a key of formats in course.yaml (e.g. final)")
    stats.add_argument("--course", default="course", help="course directory (default: ./course)")
    stats.add_argument(
        "--history",
        default=str(Path("exams") / "history.json"),
        help="history file whose last 3 exams, planned ones included, mark patterns as used "
        "(default: exams/history.json; none: no marks)",
    )
    stats.add_argument(
        "-d", type=int, metavar="N",
        help="difficulty 1..10: first print the course's definition of that level (default: not printed)",
    )
    stats.add_argument(
        "--chapters", metavar="N,N",
        help="restrict to these chapters, e.g. 1,2: their themes and their patterns from the papers "
        "of every kind, with the frequency per kind (default: all chapters)",
    )
    stats.add_argument(
        "--sources", metavar="S,S",
        help="restrict the patterns to these sources among exams, slides, td (td: every pattern the TD "
        "sheets practise) (default: all)",
    )
    stats.set_defaults(func=_cmd_stats)

    br = esub.add_parser(
        "brief",
        help="what the exam skill plans from: the course's language, the level's definition, the kind's "
        "structure, the scope, the themes, one line per candidate pattern, their capacity, the docs to read "
        "(exit 1 when the candidates cannot fill an exam of the kind); with --patterns, the details of those "
        "patterns (description, pitfalls, refs) and their chapters' notation and out-of-scope topics",
    )
    br.add_argument("kind", help="exam kind, a key of formats in course.yaml (e.g. final)")
    br.add_argument("--course", default="course", help="course directory (default: ./course)")
    br.add_argument(
        "--history",
        default=str(Path("exams") / "history.json"),
        help="history file whose last 3 exams, planned ones included, mark patterns as used "
        "(default: exams/history.json; none: no marks)",
    )
    br.add_argument("-d", type=int, metavar="N", help="difficulty 1..10: print the course's definition of it")
    br.add_argument(
        "--chapters", metavar="N,N",
        help="only these chapters, e.g. 1,2: their themes, their patterns from the papers of every "
        "kind and the slides and TDs, their notation (default: the chapters of the kind's themes)",
    )
    br.add_argument(
        "--sources", metavar="S,S",
        help="only the patterns from these sources among exams, slides, td (td: every pattern the TD "
        "sheets practise) (default: all)",
    )
    br.add_argument(
        "--patterns", metavar="ID,ID",
        help="print the details of these patterns (the plan's) instead of the list; with --chapters or "
        "--sources, a pattern outside them is an error",
    )
    br.set_defaults(func=_cmd_brief)

    check = esub.add_parser(
        "selfcheck", help="static checks of an exam's spec.yaml and exam.py, before forge verify"
    )
    check.add_argument("exam_dir", help="exam directory holding exam.py and spec.yaml")
    check.add_argument(
        "--course",
        help="course directory: also refuse the patterns its blueprint marks out of scope "
        "(forge verify always checks them) and warn about wording or function names of its past "
        "papers and library functions its docs never name (default: none of these)",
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
