"""``forge sources``: the folders a course is ingested from, by role, and what changed in them.

A course is made of three kinds of folder: the lectures (notes, slides, labs), the past exams
and the TD exercise sheets. ``scan`` lists every PDF and notebook under the folders it is given
with its role and a status against ``<course>/sources/inputs.json``, the record the ingest skill
leaves as its last step (``record``):

- ``new``: not in the record; ``changed``: its content (or its role) differs from the record;
  ``unchanged``; ``removed``: in the record, under a role scanned now, but no longer on disk.

``inputs.json`` maps a path to ``{"role", "sha256"}``. Paths are relative to the course
directory's parent (the workspace) with ``/`` separators, so a workspace can be moved; a file
outside the workspace is written ``../...``. A role not given to a command is left alone:
``scan`` neither lists nor removes its files, ``record`` keeps its entries. A file under two
given folders takes the role of the deeper one.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

ROLES = ("lectures", "exams", "td")
SUFFIXES = (".pdf", ".ipynb")
STATUSES = ("new", "changed", "unchanged", "removed")


class Entry(NamedTuple):
    path: str  # relative to the workspace, '/' separators
    role: str
    sha256: str
    status: str


def inputs_file(course_dir: Path) -> Path:
    return Path(course_dir) / "sources" / "inputs.json"


def load_inputs(course_dir: Path) -> dict[str, dict[str, str]]:
    """The recorded inputs (none yet: empty); ValueError when the file is not a path map."""
    path = inputs_file(course_dir)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: {exc}") from None
    if not isinstance(data, dict) or not all(
        isinstance(v, dict) and isinstance(v.get("role"), str) and isinstance(v.get("sha256"), str)
        for v in data.values()
    ):
        raise ValueError(f"{path}: expected a mapping of path to {{role, sha256}}")
    return data


def _workspace(course_dir: Path) -> Path:
    return Path(course_dir).resolve().parent


def _relative(file: Path, workspace: Path) -> str:
    return Path(os.path.relpath(file, workspace)).as_posix()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _sources(folder: Path) -> list[Path]:
    """The PDFs and notebooks under ``folder``, hidden folders (``.ipynb_checkpoints``) left out."""
    return [
        path
        for path in sorted(folder.rglob("*"))
        if path.suffix.lower() in SUFFIXES
        and path.is_file()
        and not any(part.startswith(".") for part in path.relative_to(folder).parts[:-1])
    ]


def _current(course_dir: Path, folders: Mapping[str, Path]) -> dict[str, tuple[str, str]]:
    """{path: (role, sha256)} of the files under ``folders``; ValueError for a folder that is
    not one. A file under several folders belongs to the deepest."""
    workspace = _workspace(course_dir)
    owner: dict[Path, tuple[int, str]] = {}
    for role, folder in folders.items():
        if role not in ROLES:
            raise ValueError(f"unknown role {role!r} (roles: {', '.join(ROLES)})")
        root = Path(folder).resolve()
        if not root.is_dir():
            raise ValueError(f"--{role} {folder} is not a folder")
        for file in _sources(root):
            depth = len(root.parts)
            if file not in owner or depth > owner[file][0]:
                owner[file] = (depth, role)
    return {_relative(file, workspace): (role, _sha256(file)) for file, (_, role) in owner.items()}


def _order(entry: Entry) -> tuple[int, str]:
    return ROLES.index(entry.role), entry.path


def scan(course_dir: Path, folders: Mapping[str, Path]) -> list[Entry]:
    """Every source under ``folders`` with its status against the record, then the recorded
    files of the given roles that are gone (``removed``), by role then path."""
    current = _current(course_dir, folders)
    recorded = load_inputs(course_dir)
    entries = []
    for path, (role, digest) in current.items():
        old = recorded.get(path)
        status = "new" if old is None else "unchanged" if old == {"role": role, "sha256": digest} else "changed"
        entries.append(Entry(path, role, digest, status))
    entries += [
        Entry(path, old["role"], old["sha256"], "removed")
        for path, old in recorded.items()
        if old["role"] in folders and path not in current
    ]
    return sorted(entries, key=_order)


def record(course_dir: Path, folders: Mapping[str, Path]) -> Path:
    """Write ``inputs.json``: the files under ``folders`` replace the recorded ones of their
    roles, the other roles' entries stay. The file is written whole or not at all."""
    current = _current(course_dir, folders)
    data = {path: old for path, old in load_inputs(course_dir).items() if old["role"] not in folders}
    data.update({path: {"role": role, "sha256": digest} for path, (role, digest) in current.items()})
    target = inputs_file(course_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".inputs.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(sorted(data.items())), ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return target


# --- CLI ------------------------------------------------------------------------------


def _folders(args: argparse.Namespace) -> dict[str, Path]:
    folders = {role: Path(getattr(args, role)) for role in ROLES if getattr(args, role)}
    if not folders:
        raise ValueError("give at least one of --lectures, --exams, --td")
    return folders


def _cmd_scan(args: argparse.Namespace) -> int:
    try:
        entries = scan(Path(args.course), _folders(args))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps([e._asdict() for e in entries], ensure_ascii=False, indent=2))
        return 0
    for e in entries:
        print(f"{e.status:<9} {e.role:<9} {e.path}")
    counts = [sum(1 for e in entries if e.status == s) for s in STATUSES]
    print(", ".join(f"{n} {s}" for n, s in zip(counts, STATUSES)))
    return 0


def _cmd_record(args: argparse.Namespace) -> int:
    try:
        print(record(Path(args.course), _folders(args)))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def _add_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("--course", default="course", metavar="DIR", help="course directory (default: ./course)")
    p.add_argument("--lectures", metavar="DIR", help="folder of the lectures: notes, slides, labs")
    p.add_argument("--exams", metavar="DIR", help="folder of the past exams and their corrections")
    p.add_argument("--td", metavar="DIR", help="folder of the TD exercise sheets and their corrections")


def register(sub: argparse._SubParsersAction) -> None:
    sources = sub.add_parser("sources", help="the course's input folders by role: what is new or changed")
    ssub = sources.add_subparsers(dest="sources_command", metavar="<subcommand>", required=True)
    p = ssub.add_parser(
        "scan",
        help="list the PDFs and notebooks under the folders with their role and status "
        "(new, changed, unchanged, removed) against sources/inputs.json",
    )
    _add_options(p)
    p.add_argument("--json", action="store_true", help="print a JSON list of {path, role, sha256, status}")
    p.set_defaults(func=_cmd_scan)
    p = ssub.add_parser(
        "record", help="write sources/inputs.json from the folders (the ingest skill's last step)"
    )
    _add_options(p)
    p.set_defaults(func=_cmd_record)
