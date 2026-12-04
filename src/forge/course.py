"""Course models: source manifest, course configuration, and the loaded course."""

from __future__ import annotations

import datetime
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

from forge.blueprint import TD_KINDS, Blueprint, validate_blueprint

DocKind = Literal[
    "exam_subject", "exam_correction", "chapter", "slides", "refcard", "lab", "td", "td_correction", "other"
]

_DOC_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
HEADER_KEYS = ("course_line", "year_label", "title", "rules")

# Words printed on the exam, per course language (``en`` is the fallback, as for the
# lecture player and widgets); ``labels`` in course.yaml is merged over them.
# ``pages_line`` (the paper's own page count) and ``corrige_pages_line`` (the
# correction stating the paper's count) take ``{n}``, ``duration_line`` takes ``{d}``.
# ``correction`` titles the corrected paper.
DEFAULT_LABELS: dict[str, dict[str, str]] = {
    "fr": {
        "question": "Question",
        "code": "Code",
        "exercise": "Exercice",
        "points": "pt.",
        "solution": "Solution",
        "reference": "Référence",
        "correction": "Corrigé",
        "marking": "Barème",
        "hints": "Indices",
        "pages_line": "Ce sujet comporte {n} pages.",
        "corrige_pages_line": "Le sujet comporte {n} pages.",
        "duration_line": "Durée : {d}",
    },
    "en": {
        "question": "Question",
        "code": "Code",
        "exercise": "Exercise",
        "points": "pts",
        "solution": "Solution",
        "reference": "Reference",
        "correction": "Solutions",
        "marking": "Marking scheme",
        "hints": "Hints",
        "pages_line": "This paper has {n} pages.",
        "corrige_pages_line": "The exam paper has {n} pages.",
        "duration_line": "Duration: {d}",
    },
}


# The ten levels of the difficulty scale, in English; the skills write a course's own in its
# language. ``level_text`` falls back on these.
DEFAULT_DIFFICULTY: dict[int, str] = {
    1: "Everything given: one formula per question, results given (\"show that\"), code signature and skeleton given.",
    2: "Direct application, heavy guidance, results given.",
    3: "Direct application, light guidance, most intermediate results given.",
    4: "Slightly easier than the real papers.",
    5: "Like the real papers.",
    6: "Slightly harder than the real papers: one multi-step question, fewer results given.",
    7: "Several multi-step questions, results not given, less scaffolding, code with a loop or an edge case.",
    8: "Multi-step derivations, results not given (\"compute\"), little scaffolding, harder code, one question from an adjacent chapter.",
    9: "No guidance at all: derivations and code without signatures, one question mixing two of the tested chapters.",
    10: "Challenge: longer chained problems, a short proof not done in class, edge-case code.",
}

# A course.yaml still on the old 1-5 map read on the 1-10 scale: level -> old level.
_OLD_FROM_NEW = {1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3, 7: 4, 8: 5, 9: 5, 10: 5}
# An exam on the old 1-5 scale read from a 1-10 map: old level -> the level that stands for it.
_NEW_FROM_OLD = {1: 1, 2: 3, 3: 5, 4: 7, 5: 8}


class SourceDoc(BaseModel):
    """One logical document cut out of the course sources.

    ``pdf`` and ``notebook`` are relative to the manifest's ``course_dir``
    (absolute paths are allowed). ``pages`` is an inclusive 1-based range; when
    omitted, a PDF doc spans the whole file.
    """

    id: str
    kind: DocKind
    pdf: Path | None = None
    pages: tuple[int, int] | None = None
    notebook: Path | None = None
    meta: dict[str, str] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        if not _DOC_ID.match(value):
            raise ValueError(
                f"invalid doc id {value!r}: use letters, digits, '.', '_' or '-', "
                "starting with a letter or digit (no path separators)"
            )
        return value

    @field_validator("meta", mode="before")
    @classmethod
    def _coerce_meta(cls, value: Any) -> Any:
        """YAML parses ``chapter: 3`` as an int; keep meta values as strings."""
        if not isinstance(value, dict):
            return value
        coerced: dict[Any, Any] = {}
        for key, item in value.items():
            if isinstance(item, bool):
                item = str(item).lower()
            elif isinstance(item, int | float | datetime.date):
                item = str(item)
            coerced[key] = item
        return coerced

    @model_validator(mode="after")
    def _check_source(self) -> SourceDoc:
        if (self.pdf is None) == (self.notebook is None):
            raise ValueError(f"doc {self.id!r}: set exactly one of 'pdf' or 'notebook'")
        if self.pages is not None:
            if self.pdf is None:
                raise ValueError(f"doc {self.id!r}: 'pages' only applies to a pdf")
            first, last = self.pages
            if first < 1 or last < first:
                raise ValueError(
                    f"doc {self.id!r}: invalid page range {first}-{last} "
                    "(inclusive, 1-based, first <= last)"
                )
        if self.kind in TD_KINDS:
            if not re.fullmatch(r"\d+", self.meta.get("chapter", "")):
                raise ValueError(f"doc {self.id!r}: a {self.kind} needs meta 'chapter' (its chapter number)")
            if self.kind == "td_correction" and not self.meta.get("sheet", "").strip():
                raise ValueError(f"doc {self.id!r}: a td_correction needs meta 'sheet' (the id of its td doc)")
        return self


class SourceManifest(BaseModel):
    course_dir: Path
    docs: list[SourceDoc]

    @model_validator(mode="after")
    def _check_unique_ids(self) -> SourceManifest:
        seen: set[str] = set()
        for doc in self.docs:
            if doc.id in seen:
                raise ValueError(f"duplicate doc id {doc.id!r} in manifest")
            seen.add(doc.id)
        kinds = {doc.id: doc.kind for doc in self.docs}
        for doc in self.docs:
            if doc.kind != "td_correction":
                continue
            sheet = doc.meta["sheet"]
            if sheet not in kinds:
                raise ValueError(f"doc {doc.id!r}: meta sheet {sheet!r} is not a doc of the manifest")
            if kinds[sheet] != "td":
                raise ValueError(f"doc {doc.id!r}: meta sheet {sheet!r} is a {kinds[sheet]!r}, not a td doc")
        return self


def load_manifest(course_dir: Path) -> SourceManifest:
    """Load ``course_dir/sources/manifest.yaml`` (top-level ``docs:`` list)."""
    course_dir = Path(course_dir)
    path = course_dir / "sources" / "manifest.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a mapping with a top-level 'docs' list")
    data["course_dir"] = course_dir
    return SourceManifest.model_validate(data)


class ExamFormat(BaseModel):
    """Layout of one kind of exam (``final``, ``midterm``, ...).

    ``header`` holds ``course_line``, ``year_label`` (a format string containing
    ``{year}``), ``title`` and ``rules`` (the verbatim rules paragraph), plus an
    optional ``id_line`` (e.g. "Numéro d'anonymat :") that prints an id box.
    """

    kind: str
    duration: str
    total_points: float
    exercises: int
    header: dict[str, str]


class CourseConfig(BaseModel):
    name: str
    code: str
    language: str
    formats: dict[str, ExamFormat]
    labels: dict[str, str] = Field(default_factory=dict)
    difficulty: dict[int, str] = Field(default_factory=dict)
    sources: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _default_format_kind(cls, data: Any) -> Any:
        """In course.yaml formats are keyed by kind, so ``kind`` may be omitted."""
        if isinstance(data, dict) and isinstance(data.get("formats"), dict):
            formats = {
                key: {"kind": key, **val} if isinstance(val, dict) else val
                for key, val in data["formats"].items()
            }
            data = {**data, "formats": formats}
        return data


class Course(BaseModel):
    dir: Path
    config: CourseConfig
    manifest: SourceManifest
    blueprint: Blueprint | None = None


def load_course(course_dir: Path) -> Course:
    """Load ``course.yaml``, ``sources/manifest.yaml`` and, if present, ``blueprint.json``."""
    course_dir = Path(course_dir)
    config_path = course_dir / "course.yaml"
    data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{config_path}: expected a mapping")
    blueprint_path = course_dir / "blueprint.json"
    blueprint = (
        Blueprint.model_validate_json(blueprint_path.read_text(encoding="utf-8"))
        if blueprint_path.exists()
        else None
    )
    return Course(
        dir=course_dir,
        config=CourseConfig.model_validate(data),
        manifest=load_manifest(course_dir),
        blueprint=blueprint,
    )


def exam_labels(config: CourseConfig) -> dict[str, str]:
    """The exam's words: the language's defaults overridden by ``config.labels``."""
    return {**DEFAULT_LABELS.get(config.language, DEFAULT_LABELS["en"]), **config.labels}


def level_text(config: CourseConfig, level: int, scale: int = 10) -> str:
    """The course's definition of difficulty ``level`` on ``scale`` (10, or the old 5).

    A 10-level map gives its entry. A course still on the old 1-5 map gives the old entry
    that stands for ``level`` (``_OLD_FROM_NEW``) and, for 9 and 10, adds what goes beyond
    it. A course with no map falls back on ``DEFAULT_DIFFICULTY``. ValueError for a level
    outside ``scale``.
    """
    if scale not in (5, 10) or not 1 <= level <= scale:
        raise ValueError(f"difficulty {level} is not a level of scale {scale} (scales: 5, 10)")
    levels = config.difficulty
    if scale == 5:
        if set(levels) == set(range(1, 6)):
            return levels[level]
        level = _NEW_FROM_OLD[level]
    if not levels:
        return DEFAULT_DIFFICULTY[level]
    if set(levels) == set(range(1, 11)):
        return levels[level]
    if set(levels) == set(range(1, 6)):
        text = levels[_OLD_FROM_NEW[level]]
        return f"{text} Beyond that: {DEFAULT_DIFFICULTY[level]}" if level >= 9 else text
    raise ValueError(f"course.yaml difficulty has levels {sorted(levels)}: write 1 to 10")


def validate_config(config: CourseConfig) -> list[str]:
    """Errors in the course configuration (format headers above all)."""
    errors: list[str] = []
    unknown = sorted(set(config.labels) - set(DEFAULT_LABELS["fr"]))
    if unknown:
        errors.append(
            f"labels: unknown key(s) {', '.join(unknown)} "
            f"(known: {', '.join(DEFAULT_LABELS['fr'])})"
        )
    for key, fmt in config.formats.items():
        if fmt.kind != key:
            errors.append(f"format {key!r}: kind {fmt.kind!r} does not match its key")
        missing = [k for k in HEADER_KEYS if k not in fmt.header]
        if missing:
            errors.append(f"format {key!r}: header lacks {', '.join(missing)}")
        year_label = fmt.header.get("year_label")
        if year_label is not None and "{year}" not in year_label:
            errors.append(
                f"format {key!r}: header year_label {year_label!r} must contain '{{year}}'"
            )
    levels = set(config.difficulty)
    if levels and levels not in (set(range(1, 6)), set(range(1, 11))):
        errors.append(f"difficulty: levels {sorted(levels)}: write 1 to 10 (the old 1-5 is still read)")
    return errors


def course_warnings(course: Course) -> list[str]:
    """What ``forge course check`` warns about without failing: exam words left in English,
    a difficulty map on the old 1-5 scale."""
    warnings: list[str] = []
    if set(course.config.difficulty) == set(range(1, 6)):
        warnings.append(
            "difficulty: course.yaml uses the old 1\u20135 scale; rewrite it with 10 levels "
            "(5 = like the real papers)"
        )
    language = course.config.language
    missing = [key for key in DEFAULT_LABELS["en"] if key not in course.config.labels]
    if language not in DEFAULT_LABELS and missing:
        warnings.append(
            f"language {language!r} has no built-in exam words: labels lacks "
            f"{', '.join(missing)}, which will print in English"
        )
    return warnings


def check_course(course: Course) -> list[str]:
    """Everything ``forge course check`` reports: config, then blueprint."""
    errors = validate_config(course.config)
    if course.blueprint is None:
        errors.append(
            f"{course.dir / 'blueprint.json'} not found (the ingest step writes it)"
        )
    else:
        errors += validate_blueprint(course.blueprint, course)
        if course.blueprint.course != course.config.code:
            errors.append(
                f"blueprint course {course.blueprint.course!r} does not match "
                f"course code {course.config.code!r}"
            )
    return errors
