"""The workspace file, ``exam-forge.yaml``, in the folder the app opens in.

It says where the course's inputs are, by role (``lectures``, ``exams``, ``td``: each a list
of folders or files, relative to the workspace when inside it), where the course pack is
(``course``, default ``course``) and which model ``forge run`` asks for (``model``: ``""`` for
the Claude Code default, ``sonnet``, ``opus``, or any model name ``claude --model`` takes, such
as a full one written by hand; one word, not starting with ``-``). The app creates it on its
first save. A hand-written file may give a role as one path or null.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import yaml

FILE = "exam-forge.yaml"
EXAMS = "exams"  # where the exam skill writes the exams it generates, in the workspace
ROLES = ("lectures", "exams", "td")  # as forge sources scan names them
MODELS = ("", "sonnet", "opus")  # the presets of the model selects; "" is Claude Code's default
DEFAULT_COURSE = "course"


def model_options(model: str) -> list[tuple[str, str]]:
    """The model select's (label, value) pairs: the presets, then ``model`` itself when it is
    another name (a full model name from the file), so the select can show it."""
    names = [*MODELS, *([model] if model not in MODELS else [])]
    return [(name or "default", name) for name in names]


def _paths(value: object, key: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return [v for v in value if v.strip()]
    raise ValueError(f"{FILE}: {key} must be a path or a list of paths")


@dataclass
class Workspace:
    root: Path
    lectures: list[str] = field(default_factory=list)
    exams: list[str] = field(default_factory=list)
    td: list[str] = field(default_factory=list)
    course: str = DEFAULT_COURSE
    model: str = ""

    @property
    def file(self) -> Path:
        return self.root / FILE

    @property
    def course_dir(self) -> Path:
        return self.root / self.course

    @classmethod
    def load(cls, root: Path) -> Workspace:
        """The workspace of ``root``: its file's values, the defaults when it has none;
        ValueError (one line) for a file that is not a workspace."""
        root = Path(root).resolve()
        path = root / FILE
        if not path.is_file():
            return cls(root)
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            raise ValueError(f"{FILE}: not valid YAML ({' '.join(str(exc).split())})") from None
        if not isinstance(data, dict):
            raise ValueError(f"{FILE}: expected a mapping of lectures, exams, td, course, model")
        course = data.get("course") or DEFAULT_COURSE
        model = data.get("model") or ""
        if not isinstance(course, str):
            raise ValueError(f"{FILE}: course must be a folder name")
        if not isinstance(model, str) or any(c.isspace() for c in model) or model.startswith("-"):
            raise ValueError(f"{FILE}: model must be one name (sonnet, opus or a full model name), not {model!r}")
        return cls(root, *(_paths(data.get(role), role) for role in ROLES), course=course, model=model)

    def save(self) -> Path:
        """Write the file, whole or not at all."""
        data = {role: list(getattr(self, role)) for role in ROLES}
        data |= {"course": self.course, "model": self.model}
        text = ("# exam-forge workspace: the folders or files of each role, the course pack, the model\n"
                + yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
        fd, tmp = tempfile.mkstemp(dir=self.root, prefix=f".{FILE}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(tmp, self.file)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return self.file

    def roles(self) -> dict[str, list[str]]:
        """The roles that have paths, with them."""
        return {role: list(getattr(self, role)) for role in ROLES if getattr(self, role)}

    def refusal(self, path: str) -> str | None:
        """Why ``path`` (relative to the workspace, or absolute) cannot be a role's folder, or None:
        the workspace itself, the course pack, the generated exams folder (``exams/``, written or
        not yet) or any other output of exam-forge (``scan.generated``): a Build would read the
        generated exams as sources."""
        from forge.sources.scan import generated

        target = (self.root / path).resolve()
        if target == self.root:
            return (f"{path} is the workspace itself, which holds the course pack and the generated exams: "
                    "give the folders of your lectures, past exams and TD sheets")
        if target == (self.root / EXAMS).resolve():
            return (f"{EXAMS}/ is where exam-forge writes the exams it generates: keep your past papers "
                    "in another folder")
        what = generated(target, self.course_dir)
        return f"{path} is {what}, exam-forge's output, not a source" if what else None

    def role_args(self) -> list[str]:
        """``--lectures=A --lectures=B --exams=C ...``, as forge sources and forge run ingest take
        them (one argument each: a path starting with ``-`` is never read as an option)."""
        return [f"--{role}={path}" for role, paths in self.roles().items() for path in paths]

    def course_args(self) -> list[str]:
        """``--course DIR`` when the pack is not the default one."""
        return [] if self.course == DEFAULT_COURSE else ["--course", self.course]

    def shown(self, path: Path | str) -> str:
        """``path`` as the workspace stores it: relative when inside the workspace."""
        path = Path(path)
        if not path.is_absolute():
            return path.as_posix()
        try:
            return path.resolve().relative_to(self.root).as_posix() or "."
        except ValueError:
            return str(path)
