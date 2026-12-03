"""Exam history: one entry per generated exam, so the next one does not repeat it.

The exam skill runs ``forge history recent`` before planning an exam and
``forge history add <exam_dir>`` once the exam is verified and rendered (``add``
refuses an exam whose ``verify.log`` is missing, failing or stale). The
history is a JSON list in file order, oldest first; it normally lives at
``exams/history.json``, next to the exam directories. ``sat`` says whether the
solver (``claude -p``) sat the exam as verified: its ``sit.json``, not one scored from
a ``--reply`` file.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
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


def _load(history_path: Path) -> list[HistoryEntry]:
    if not history_path.exists():
        return []
    data = json.loads(history_path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{history_path}: expected a JSON list of entries")
    return [HistoryEntry.model_validate(entry) for entry in data]


def record(history_path: Path, spec: ExamSpec, exam_dir: Path, *, sat: bool = False) -> None:
    """Append ``spec``'s entry; an entry for the same directory is replaced and moves last."""
    history_path = Path(history_path)
    where = os.path.relpath(Path(exam_dir).resolve(), history_path.parent.resolve())
    entry = HistoryEntry(
        dir=where,
        kind=spec.kind,
        difficulty=spec.difficulty,
        seed=spec.seed,
        context_summary=spec.context_summary,
        patterns=[item.pattern for _, item in item_numbers(spec)],
        created=datetime.now().astimezone().isoformat(timespec="seconds"),
        sat=sat,
    )
    entries = [e for e in _load(history_path) if e.dir != where] + [entry]
    history_path.parent.mkdir(parents=True, exist_ok=True)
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
    return _load(Path(history_path))[::-1][: max(n, 0)]


# --- CLI ------------------------------------------------------------------------


def _cmd_add(args: argparse.Namespace) -> int:
    import yaml

    from forge.exam.render import RenderError, check_verified
    from forge.exam.sit import sit_matches

    exam_dir = Path(args.exam_dir)
    history = Path(args.history) if args.history else exam_dir.resolve().parent / "history.json"
    try:
        state = check_verified(exam_dir)  # only verified exams enter the history
        sat = sit_matches(exam_dir, state["hashes"])
        record(history, load_spec(exam_dir / "spec.yaml"), exam_dir, sat=sat)
    except (OSError, ValueError, yaml.YAMLError, RenderError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(history)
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

    rec = hsub.add_parser("recent", help="print the most recent exams as JSON, newest first")
    rec.add_argument("-n", type=int, default=5, help="number of entries (default: 5)")
    rec.add_argument(
        "--history", default=str(DEFAULT_HISTORY), help=f"history file (default: {DEFAULT_HISTORY})"
    )
    rec.set_defaults(func=_cmd_recent)
