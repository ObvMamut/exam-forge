"""``forge sources``: the folders a course is ingested from, by role, and what changed in them.

A course is made of three roles: the lectures (notes, slides, labs), the past exams and the TD
exercise sheets. Each role is given as one or more folders or files (an option repeated:
``--lectures slides --lectures notes.pdf --exams papers.pdf``), so roles can share a folder.
``scan`` lists every PDF and notebook under what it is given with its role and a status against
``<course>/sources/inputs.json``, the record the ingest skill leaves as its last step
(``record``):

- ``new``: not in the record; ``changed``: its content (or its role) differs from the record;
  ``unchanged``; ``removed``: in the record, under a role scanned now, but no longer on disk.

``inputs.json`` maps a path to ``{"role", "sha256"}``. Paths are relative to the course
directory's parent (the workspace) with ``/`` separators, so a workspace can be moved; a file
outside the workspace is written ``../...``. A role not given to a command is left alone:
``scan`` neither lists nor removes its files, ``record`` keeps its entries. A file under two
given folders takes the role of the deeper one; a file given by name takes its own role. The
same folder or file given under two roles is an error.

exam-forge's own output is never a source (``generated``): under a folder given, the course
pack, the generated exams (a folder holding ``history.json``) and any exam folder (``spec.yaml``
and ``exam.py``) are left out; given as a role itself, one of them is an error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from collections.abc import Mapping, Sequence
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


def _is_file(path: Path) -> bool:
    """``Path.is_file()``, but a path under a folder that cannot be read is no file (it raises
    PermissionError otherwise): such a folder is skipped, as the walk always did."""
    try:
        return path.is_file()
    except OSError:
        return False


def generated(folder: Path, course_dir: Path) -> str | None:
    """What exam-forge wrote ``folder`` as, if it did: the course pack (``course_dir``), the
    generated exams (a folder holding ``history.json``) or one generated exam (``spec.yaml`` and
    ``exam.py``); None for any other folder."""
    folder = Path(folder).resolve()
    if folder == Path(course_dir).resolve():
        return "the course pack"
    if _is_file(folder / "history.json"):
        return "the generated exams (it holds history.json)"
    if _is_file(folder / "spec.yaml") and _is_file(folder / "exam.py"):
        return "a generated exam (spec.yaml and exam.py)"
    return None


def _sources(folder: Path, course_dir: Path) -> list[Path]:
    """The PDFs and notebooks under ``folder``, hidden folders (``.ipynb_checkpoints``) and
    exam-forge's own output (``generated``) left out."""
    found = []
    for top, dirs, files in os.walk(folder):
        here = Path(top)
        dirs[:] = [d for d in dirs if not d.startswith(".") and generated(here / d, course_dir) is None]
        found += [here / name for name in files if Path(name).suffix.lower() in SUFFIXES and _is_file(here / name)]
    return sorted(found)


Inputs = Mapping[str, Sequence[Path]]  # role: the folders and files given for it


def _given(role: str, path: Path, course_dir: Path) -> list[Path]:
    """The sources ``path`` stands for: the PDFs and notebooks under a folder, or the file
    itself; ValueError for a path that is neither, a file of another type, or exam-forge's
    own output. A folder or file that cannot be read is a ValueError too; only the subfolders
    met during the walk are skipped when unreadable."""
    root = Path(path).resolve()
    if root.is_dir():
        if not os.access(root, os.R_OK | os.X_OK):  # the walk would find nothing: not "all deleted"
            raise ValueError(f"cannot read {path}: permission denied")
        what = generated(root, course_dir)
        if what:
            raise ValueError(f"--{role} {path} is {what}, exam-forge's output, not a source")
        return _sources(root, course_dir)
    if not root.is_file():
        raise ValueError(f"--{role} {path}: no such folder or file")
    if root.suffix.lower() not in SUFFIXES:
        raise ValueError(f"--{role} {path} is not a PDF or a notebook")
    if not os.access(root, os.R_OK):
        raise ValueError(f"cannot read {path}: permission denied")
    return [root]


def _current(course_dir: Path, inputs: Inputs) -> dict[str, tuple[str, str]]:
    """{path: (role, sha256)} of the files ``inputs`` give; ValueError for a path that is
    not a folder or a source file, or one given under two roles. A file under several
    folders belongs to the deepest, a file given by name to its own role."""
    workspace = _workspace(course_dir)
    owner: dict[Path, tuple[int, str]] = {}
    roles: dict[Path, str] = {}
    for role, paths in inputs.items():
        if role not in ROLES:
            raise ValueError(f"unknown role {role!r} (roles: {', '.join(ROLES)})")
        for path in paths:
            root = Path(path).resolve()
            if roles.setdefault(root, role) != role:
                raise ValueError(f"{path} is given as both --{roles[root]} and --{role}")
            depth = len(root.parts)
            for file in _given(role, Path(path), course_dir):
                if file not in owner or depth > owner[file][0]:
                    owner[file] = (depth, role)
    return {_relative(file, workspace): (role, _sha256(file)) for file, (_, role) in owner.items()}


def _order(entry: Entry) -> tuple[int, str]:
    return ROLES.index(entry.role), entry.path


def scan(course_dir: Path, inputs: Inputs) -> list[Entry]:
    """Every source ``inputs`` give with its status against the record, then the recorded
    files of the given roles that are gone (``removed``), by role then path."""
    current = _current(course_dir, inputs)
    recorded = load_inputs(course_dir)
    entries = []
    for path, (role, digest) in current.items():
        old = recorded.get(path)
        status = "new" if old is None else "unchanged" if old == {"role": role, "sha256": digest} else "changed"
        entries.append(Entry(path, role, digest, status))
    entries += [
        Entry(path, old["role"], old["sha256"], "removed")
        for path, old in recorded.items()
        if old["role"] in inputs and path not in current
    ]
    return sorted(entries, key=_order)


def record(course_dir: Path, inputs: Inputs) -> Path:
    """Write ``inputs.json``: the files ``inputs`` give replace the recorded ones of their
    roles, the other roles' entries stay. The file is written whole or not at all."""
    current = _current(course_dir, inputs)
    data = {path: old for path, old in load_inputs(course_dir).items() if old["role"] not in inputs}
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


def _inputs(args: argparse.Namespace) -> dict[str, list[Path]]:
    inputs = {role: [Path(p) for p in getattr(args, role)] for role in ROLES if getattr(args, role)}
    if not inputs:
        raise ValueError("give at least one of --lectures, --exams, --td")
    return inputs


def _cmd_scan(args: argparse.Namespace) -> int:
    try:
        entries = scan(Path(args.course), _inputs(args))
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
        print(record(Path(args.course), _inputs(args)))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def _add_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("--course", default="course", metavar="DIR", help="course directory (default: ./course)")
    for role, what in (("lectures", "the lectures: notes, slides, labs"),
                       ("exams", "the past exams and their corrections"),
                       ("td", "the TD exercise sheets and their corrections")):
        p.add_argument(f"--{role}", action="append", metavar="PATH",
                       help=f"a folder or a file of {what}; repeat for several")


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
