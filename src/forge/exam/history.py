"""Exam history: one entry per generated exam, so the next one does not repeat it.

The exam skill runs ``forge history recent`` before planning an exam and
``forge history add <exam_dir>`` once the exam is verified and rendered (``add``
refuses an exam whose ``verify.log`` is missing, failing or stale). The
history is a JSON list in file order, oldest first; it normally lives at
``exams/history.json``, next to the exam directories. ``sat`` says whether the
solver (``claude -p``) sat the exam as verified: the last ``sit.json`` is the solver's
(not one scored from a ``--reply`` file) and its fingerprint is the exam's now, the
paper the solver read and the keys and checks it was scored on (``sit.fingerprint``):
an edit it could not see, a solution or a page break, keeps the sit.

``forge history reserve <exam_dir>`` runs right after the plan, before the exam is
written: it creates the exam directory (refusing one that exists, so two runs never
share one) and records a ``planned`` entry with the planned patterns and Code function
names, so that exams written at the same time see each other's choices; it prints
what the plan shares with the last 3 other entries. ``forge history add`` replaces it.
Each change to the file holds a lock on its directory while it reads and writes.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

from forge.exam.spec import ExamSpec, item_numbers, load_spec

DEFAULT_HISTORY = Path("exams") / "history.json"


class HistoryEntry(BaseModel):
    """``dir`` is the exam directory relative to the history file's directory."""

    dir: str
    kind: str
    difficulty: int
    seed: int
    context_summary: str
    patterns: list[str]  # one pattern id per gradable item, in exam order
    created: str  # local time, ISO 8601 with offset
    sat: bool = False  # the solver's sit.json bound to the recorded spec existed (older entries: false)
    planned: bool = False  # reserved by ``reserve``, not written yet
    functions: list[str] = []  # the functions the Code items define (older entries: none)


def load_entries(history_path: Path) -> list[HistoryEntry]:
    """The entries of ``history_path``, oldest first; none when it does not exist."""
    history_path = Path(history_path)
    if not history_path.exists():
        return []
    data = json.loads(history_path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{history_path}: expected a JSON list of entries")
    return [HistoryEntry.model_validate(entry) for entry in data]


@contextmanager
def _locked(history_path: Path) -> Iterator[None]:
    """Hold an exclusive ``flock`` on the history's directory while the history is read and
    rewritten (no lock file left behind; none where ``fcntl`` is missing)."""
    history_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import fcntl
    except ImportError:  # not POSIX: no lock
        yield
        return
    fd = os.open(history_path.parent, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)  # releases the lock


def _where(history_path: Path, exam_dir: Path) -> str:
    return os.path.relpath(Path(exam_dir).resolve(), Path(history_path).parent.resolve())


def record(history_path: Path, spec: ExamSpec, exam_dir: Path, *, sat: bool = False) -> None:
    """Append ``spec``'s entry; an entry for the same directory (a planned one too) is
    replaced and moves last."""
    from forge.exam.selfcheck import code_functions

    history_path = Path(history_path)
    entry = HistoryEntry(
        dir=_where(history_path, exam_dir),
        kind=spec.kind,
        difficulty=spec.difficulty,
        seed=spec.seed,
        context_summary=spec.context_summary,
        patterns=[item.pattern for _, item in item_numbers(spec)],
        created=_now(),
        sat=sat,
        functions=sorted(code_functions(spec)),
    )
    with _locked(history_path):
        _write(history_path, [e for e in load_entries(history_path) if e.dir != entry.dir] + [entry])


def reserve(
    history_path: Path,
    exam_dir: Path,
    *,
    kind: str,
    difficulty: int,
    seed: int,
    patterns: list[str],
    functions: list[str],
    context: str = "",
) -> list[str]:
    """Create ``exam_dir`` and record its planned entry; what the plan shares with the last
    3 other entries, one line each.

    ValueError when ``exam_dir`` exists and is not already reserved in this history (two
    runs choosing the same directory: the second picks the next suffix).
    """
    history_path = Path(history_path)
    exam_dir = Path(exam_dir)
    entry = HistoryEntry(
        dir=_where(history_path, exam_dir),
        kind=kind,
        difficulty=difficulty,
        seed=seed,
        context_summary=context,
        patterns=patterns,
        created=_now(),
        planned=True,
        functions=sorted(set(functions)),
    )
    with _locked(history_path):
        entries = load_entries(history_path)
        mine = [e for e in entries if e.dir == entry.dir]
        if mine and not mine[0].planned:
            raise ValueError(f"{exam_dir} is already in {history_path}: choose another directory")
        try:
            exam_dir.mkdir(parents=True, exist_ok=bool(mine))
        except FileExistsError:
            raise ValueError(f"{exam_dir} exists: choose another directory (_2, _3...)") from None
        others = [e for e in entries if e.dir != entry.dir]
        _write(history_path, others + [entry])
    shared = []
    for other in others[::-1][:3]:
        label = other.dir + (" (planned)" if other.planned else "")
        common = [p for p in dict.fromkeys(patterns) if p in other.patterns]
        if common:
            shared.append(f"patterns also in {label}: {', '.join(common)}")
        names = sorted(set(functions) & set(other.functions))
        if names:
            shared.append(f"functions also in {label}: {', '.join(names)}")
        if other.seed == seed:
            shared.append(f"seed also in {label}: {seed}")
    return shared


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _write(history_path: Path, entries: list[HistoryEntry]) -> None:
    text = json.dumps([e.model_dump() for e in entries], ensure_ascii=False, indent=2) + "\n"
    # Write a temporary file next to it, then rename: a crash never leaves half a history.
    fd, tmp = tempfile.mkstemp(dir=history_path.parent, prefix=f".{history_path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, history_path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def recent(history_path: Path, n: int = 5) -> list[HistoryEntry]:
    """The last ``n`` entries recorded, newest first."""
    return load_entries(Path(history_path))[::-1][: max(n, 0)]


# --- CLI ------------------------------------------------------------------------


def _cmd_add(args: argparse.Namespace) -> int:
    import yaml

    from forge.exam.render import RenderError, check_verified
    from forge.exam.sit import SitError, sit_matches
    from forge.exam.verify import BuildError

    exam_dir = Path(args.exam_dir)
    history = Path(args.history) if args.history else exam_dir.resolve().parent / "history.json"
    try:
        state = check_verified(exam_dir)  # only verified exams enter the history
        sat = sit_matches(exam_dir, Path(state["course_dir"]))
        record(history, load_spec(exam_dir / "spec.yaml"), exam_dir, sat=sat)
    except (OSError, ValueError, yaml.YAMLError, RenderError, BuildError, SitError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(history)
    return 0


def _cmd_reserve(args: argparse.Namespace) -> int:
    exam_dir = Path(args.exam_dir)
    history = Path(args.history) if args.history else exam_dir.resolve().parent / "history.json"
    try:
        shared = reserve(
            history, exam_dir, kind=args.kind, difficulty=args.d, seed=args.seed,
            patterns=args.patterns, functions=args.functions, context=args.context,
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"reserved {exam_dir} in {history}")
    for line in shared:
        print(line)
    return 0


def _cmd_recent(args: argparse.Namespace) -> int:
    try:
        entries = recent(Path(args.history), args.n)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps([e.model_dump() for e in entries], ensure_ascii=False, indent=2))
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("history", help="record generated exams and list the recent ones")
    hsub = p.add_subparsers(dest="history_command", metavar="<subcommand>", required=True)

    add = hsub.add_parser(
        "add", help="record a verified exam directory (its spec.yaml) in the history"
    )
    add.add_argument("exam_dir", help="exam directory holding spec.yaml")
    add.add_argument(
        "--history", help="history file (default: history.json next to the exam directory)"
    )
    add.set_defaults(func=_cmd_add)

    res = hsub.add_parser(
        "reserve",
        help="create the directory of an exam being written and record its planned patterns and "
        "Code function names (forge history add replaces the entry)",
    )
    res.add_argument("exam_dir", help="exam directory to create (refused if it exists)")
    res.add_argument("--kind", required=True, help="exam kind")
    res.add_argument("-d", type=int, required=True, help="difficulty")
    res.add_argument("--seed", type=int, required=True, help="the exam's seed")
    res.add_argument("--patterns", nargs="+", required=True, metavar="ID", help="planned pattern ids, in exam order")
    res.add_argument("--functions", nargs="*", default=[], metavar="NAME", help="planned Code function names")
    res.add_argument("--context", default="", help="one line: the planned contexts")
    res.add_argument(
        "--history", help="history file (default: history.json next to the exam directory)"
    )
    res.set_defaults(func=_cmd_reserve)

    rec = hsub.add_parser("recent", help="print the most recent exams as JSON, newest first")
    rec.add_argument("-n", type=int, default=5, help="number of entries (default: 5)")
    rec.add_argument(
        "--history", default=str(DEFAULT_HISTORY), help=f"history file (default: {DEFAULT_HISTORY})"
    )
    rec.set_defaults(func=_cmd_recent)
