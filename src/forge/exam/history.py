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
what the plan shares with the last 3 other entries. ``forge history add`` replaces it (and
warns when the spec's ``scale`` is not the plan's: a forgotten ``scale: 10``);
``forge history cancel <exam_dir>`` removes it (and the directory, when still empty).
A planned entry older than ``ABANDONED`` was never written: ``recent``, ``reserve``,
``forge exam stats`` and selfcheck's function names ignore it, and say so.
At the end of a ``forge run exam``, ``set_run`` copies the run's tokens, seconds and
model (its ``run.json``) into the entry.
Each change to the file holds a lock on its directory while it reads and writes.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from forge.exam.spec import ExamSpec, item_numbers, load_spec, parse_chapters, parse_sources

DEFAULT_HISTORY = Path("exams") / "history.json"
ABANDONED = timedelta(hours=24)  # a plan older than this was never written


class HistoryEntry(BaseModel):
    """``dir`` is the exam directory relative to the history file's directory."""

    dir: str
    kind: str
    difficulty: int
    scale: int = 5  # the scale ``difficulty`` is on, 5 or 10 (older entries: 5)
    chapters: list[int] = []  # the scope's chapters (older entries: none = the whole course)
    sources: list[str] = []  # the scope's sources, among exams, slides, td (older entries: none)
    instructions: str = ""  # the user's instructions to the exam skill (older entries: none)
    seed: int
    context_summary: str
    patterns: list[str]  # one pattern id per gradable item, in exam order
    created: str  # local time, ISO 8601 with offset
    sat: bool = False  # the solver's sit.json bound to the recorded spec existed (older entries: false)
    planned: bool = False  # reserved by ``reserve``, not written yet
    functions: list[str] = []  # the functions the Code items define (older entries: none)
    # What the ``forge run`` that wrote it used (``set_run``; written inside Claude Code,
    # or older: none): input, output, cache_read, cache_creation tokens; wall time; model.
    tokens: dict[str, int] = {}
    seconds: float | None = None
    model: str = ""


def load_entries(history_path: Path) -> list[HistoryEntry]:
    """The entries of ``history_path``, oldest first; none when it does not exist."""
    history_path = Path(history_path)
    if not history_path.exists():
        return []
    data = json.loads(history_path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{history_path}: expected a JSON list of entries")
    return [HistoryEntry.model_validate(entry) for entry in data]


def is_abandoned(entry: HistoryEntry, now: datetime | None = None) -> bool:
    """A planned entry created more than ``ABANDONED`` ago (``now``: the current time)."""
    if not entry.planned:
        return False
    try:
        created = datetime.fromisoformat(entry.created)
    except ValueError:
        return False
    now = now or datetime.now().astimezone()
    if created.tzinfo is None:
        created = created.astimezone()
    return now - created > ABANDONED


def abandoned_line(entries: list[HistoryEntry]) -> str | None:
    """The line saying which plans are ignored as abandoned, if any."""
    if not entries:
        return None
    dirs = ", ".join(e.dir for e in entries)
    return (f"ignored: {dirs}: planned more than {ABANDONED.total_seconds() / 3600:g} hours ago and never "
            "written (abandoned); forge history cancel <exam_dir> removes a plan")


def live_entries(history_path: Path, now: datetime | None = None) -> tuple[list[HistoryEntry], list[HistoryEntry]]:
    """(the entries, abandoned plans left out; the abandoned plans), oldest first."""
    entries = load_entries(history_path)
    gone = [e for e in entries if is_abandoned(e, now)]
    return [e for e in entries if e not in gone], gone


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
    scope = spec.scope
    entry = HistoryEntry(
        dir=_where(history_path, exam_dir),
        kind=spec.kind,
        difficulty=spec.difficulty,
        scale=spec.scale,
        chapters=list(scope.chapters) if scope else [],
        sources=list(scope.sources) if scope else [],
        instructions=scope.instructions if scope else "",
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
    scale: int = 10,
    chapters: list[int] | None = None,
    sources: list[str] | None = None,
) -> list[str]:
    """Create ``exam_dir`` and record its planned entry; what the plan shares with the last
    3 other entries, one line each.

    ValueError when ``exam_dir`` exists and is not already reserved in this history (two
    runs choosing the same directory: the second picks the next suffix).
    """
    if scale not in (5, 10) or not 1 <= difficulty <= scale:
        raise ValueError(f"difficulty {difficulty} is not a level of scale {scale} (scales: 5, 10)")
    history_path = Path(history_path)
    exam_dir = Path(exam_dir)
    entry = HistoryEntry(
        dir=_where(history_path, exam_dir),
        kind=kind,
        difficulty=difficulty,
        scale=scale,
        chapters=list(chapters or []),
        sources=list(sources or []),
        seed=seed,
        context_summary=context,
        patterns=patterns,
        created=_now(),
        planned=True,
        functions=sorted(set(functions)),
    )
    with _locked(history_path):
        entries = load_entries(history_path)
        gone = [e for e in entries if e.dir != entry.dir and is_abandoned(e)]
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
    for other in [e for e in others if e not in gone][::-1][:3]:
        label = other.dir + (" (planned)" if other.planned else "")
        common = [p for p in dict.fromkeys(patterns) if p in other.patterns]
        if common:
            shared.append(f"patterns also in {label}: {', '.join(common)}")
        names = sorted(set(functions) & set(other.functions))
        if names:
            shared.append(f"functions also in {label}: {', '.join(names)}")
        if other.seed == seed:
            shared.append(f"seed also in {label}: {seed}")
    line = abandoned_line(gone)
    return shared + ([line] if line else [])


def cancel(history_path: Path, exam_dir: Path) -> str:
    """Remove the planned entry of ``exam_dir`` and the directory when it is empty; what
    was done, one line. ValueError when ``exam_dir`` has no planned entry."""
    history_path = Path(history_path)
    exam_dir = Path(exam_dir)
    where = _where(history_path, exam_dir)
    with _locked(history_path):
        entries = load_entries(history_path)
        mine = [e for e in entries if e.dir == where]
        if not mine:
            raise ValueError(f"{exam_dir} is not in {history_path}")
        if not mine[0].planned:
            raise ValueError(f"{exam_dir} is a written exam, not a plan: edit {history_path} to remove it")
        _write(history_path, [e for e in entries if e.dir != where])
        if exam_dir.is_dir() and not any(exam_dir.iterdir()):
            exam_dir.rmdir()
            return f"cancelled {exam_dir}: its plan and its empty directory are removed"
    kept = " (the directory is not empty: kept)" if exam_dir.is_dir() else ""
    return f"cancelled {exam_dir}: its plan is removed{kept}"


def find_entry(history_path: Path, exam_dir: Path) -> HistoryEntry | None:
    """The entry of ``exam_dir`` in ``history_path``, if it has one."""
    where = _where(Path(history_path), Path(exam_dir))
    return next((e for e in load_entries(history_path) if e.dir == where), None)


def set_run(history_path: Path, exam_dir: Path, run: Mapping[str, Any]) -> None:
    """Copy ``tokens``, ``seconds`` and ``model`` of a ``forge run`` (its ``run.json``) into
    the entry of ``exam_dir``. ValueError when ``exam_dir`` has no entry."""
    history_path = Path(history_path)
    where = _where(history_path, Path(exam_dir))
    fields = {"tokens": run.get("tokens") or {}, "seconds": run.get("seconds"), "model": run.get("model") or ""}
    with _locked(history_path):
        entries = load_entries(history_path)
        if not any(e.dir == where for e in entries):
            raise ValueError(f"{exam_dir} is not in {history_path}")
        _write(history_path, [
            HistoryEntry.model_validate(e.model_dump() | fields) if e.dir == where else e for e in entries
        ])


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


def recent(history_path: Path, n: int = 5, now: datetime | None = None) -> list[HistoryEntry]:
    """The last ``n`` entries recorded, newest first, abandoned plans left out."""
    return live_entries(Path(history_path), now)[0][::-1][: max(n, 0)]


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
        spec = load_spec(exam_dir / "spec.yaml")
        plan = find_entry(history, exam_dir)
        record(history, spec, exam_dir, sat=sat)
    except (OSError, ValueError, yaml.YAMLError, RenderError, BuildError, SitError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(history)
    if plan is not None and plan.planned and plan.scale != spec.scale:  # a forgotten `scale: 10`, say
        print(f"warning: {exam_dir / 'spec.yaml'} is on scale {spec.scale}, its plan on scale {plan.scale}: the "
              f"exam is recorded as d{spec.difficulty}/{spec.scale}; if it was meant on {plan.scale}, write "
              f"`scale: {plan.scale}` in spec.yaml, then forge verify and forge history add again", file=sys.stderr)
    return 0


def _cmd_reserve(args: argparse.Namespace) -> int:
    exam_dir = Path(args.exam_dir)
    history = Path(args.history) if args.history else exam_dir.resolve().parent / "history.json"
    try:
        shared = reserve(
            history, exam_dir, kind=args.kind, difficulty=args.d, scale=args.scale, seed=args.seed,
            patterns=args.patterns, functions=args.functions, context=args.context,
            chapters=parse_chapters(args.chapters) if args.chapters is not None else None,
            sources=parse_sources(args.sources) if args.sources is not None else None,
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"reserved {exam_dir} in {history}")
    for line in shared:
        print(line)
    return 0


def _cmd_cancel(args: argparse.Namespace) -> int:
    exam_dir = Path(args.exam_dir)
    history = Path(args.history) if args.history else exam_dir.resolve().parent / "history.json"
    try:
        print(cancel(history, exam_dir))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def _cmd_recent(args: argparse.Namespace) -> int:
    try:
        entries = recent(Path(args.history), args.n)
        gone = live_entries(Path(args.history))[1]
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps([e.model_dump() for e in entries], ensure_ascii=False, indent=2))
    for e in entries:  # the JSON says it too ("planned": true)
        if e.planned:
            print(f"planned: {e.dir} (reserved, not written yet)", file=sys.stderr)
    line = abandoned_line(gone)
    if line:
        print(line, file=sys.stderr)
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
    res.add_argument("-d", type=int, required=True, help="difficulty (1..10 on scale 10, 1..5 on scale 5)")
    res.add_argument("--scale", type=int, choices=(5, 10), default=10, help="the difficulty scale (default: 10)")
    res.add_argument("--seed", type=int, required=True, help="the exam's seed")
    res.add_argument("--patterns", nargs="+", required=True, metavar="ID", help="planned pattern ids, in exam order")
    res.add_argument("--functions", nargs="*", default=[], metavar="NAME", help="planned Code function names")
    res.add_argument("--context", default="", help="one line: the planned contexts")
    res.add_argument("--chapters", metavar="N,N", help="the scope's chapters, e.g. 1,2 (default: the whole course)")
    res.add_argument(
        "--sources", metavar="S,S", help="the scope's sources among exams, slides, td (default: all)"
    )
    res.add_argument(
        "--history", help="history file (default: history.json next to the exam directory)"
    )
    res.set_defaults(func=_cmd_reserve)

    can = hsub.add_parser("cancel", help="remove the plan of an exam that will not be written (and its empty directory)")
    can.add_argument("exam_dir", help="the reserved exam directory")
    can.add_argument(
        "--history", help="history file (default: history.json next to the exam directory)"
    )
    can.set_defaults(func=_cmd_cancel)

    rec = hsub.add_parser(
        "recent", help="print the most recent exams as JSON, newest first (plans marked, abandoned plans left out)"
    )
    rec.add_argument("-n", type=int, default=5, help="number of entries (default: 5)")
    rec.add_argument(
        "--history", default=str(DEFAULT_HISTORY), help=f"history file (default: {DEFAULT_HISTORY})"
    )
    rec.set_defaults(func=_cmd_recent)
