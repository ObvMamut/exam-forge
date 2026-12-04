"""Exam spec model: ``spec.yaml`` as written by the exam skill."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

if TYPE_CHECKING:
    from collections.abc import Sequence

    from forge.blueprint import Pattern


class _Strict(BaseModel):
    """Unknown keys are errors, so a typo like ``nummeric: true`` fails loudly."""

    model_config = ConfigDict(extra="forbid")


class Check(_Strict):
    """Assert ``eval(expr)`` against ``expect`` (both evaluated by ``forge verify``)."""

    expr: str
    expect: str
    rel: float = Field(default=1e-6, ge=0, le=0.5, allow_inf_nan=False)
    abs: float = Field(default=1e-9, ge=0, allow_inf_nan=False)
    timeout: float = Field(default=10.0, gt=0, le=600)  # seconds


class Mark(_Strict):
    """One line of an item's marking scheme: ``points`` for ``for`` (what a marker ticks)."""

    points: float = Field(gt=0)
    for_: str = Field(alias="for")


class NamedAnswer(_Strict):
    """One of several values a Question asks for: its name as the prompt words it, and its key."""

    label: str
    expr: str


# Typographic forms of a prime and a minus, read as ' and -.
_SAME_SIGN = str.maketrans({"\u2019": "'", "\u2032": "'", "\u2212": "-", "\u2010": "-", "\u2011": "-",
                            "\u2013": "-"})
_SENTENCE_MARKS = frozenset(".,;:!?()\"'«»“”„‘`")


def same_label(label: str) -> str:
    """A label as compared: case, accents, spacing and sentence punctuation (``. , ; : ! ? ( )``
    and quotes) ignored, as the solver may vary them (« ecart-type corrige. » is « Écart-type
    corrigé »). Every other sign counts: ``T`` and ``T'`` (a quote right after a letter is a
    prime), ``n-1`` and ``n+1``, ``x`` and ``-x``, ``s_1`` and ``s1`` are different labels."""
    text = "".join(c for c in unicodedata.normalize("NFKD", label) if not unicodedata.combining(c))
    text = text.translate(_SAME_SIGN).casefold()
    kept = []
    for i, c in enumerate(text):
        prime = c == "'" and i > 0 and (text[i - 1].isalpha() or text[i - 1] == "'")
        if prime or not (c.isspace() or c in _SENTENCE_MARKS):
            kept.append(c)
    return "".join(kept)


class Question(_Strict):
    """``answer`` is a Python expression over the build values (as in a check) giving the
    last value the question asks the student to give; a question asking for several
    values names each in ``answers`` instead. ``answer_unit`` says in which form the key
    gives a proportion: ``fraction`` (0.125, the default), ``percent`` (12.5) or
    ``either``. ``forge exam sit`` scores the solver against every key."""

    kind: Literal["question"]
    points: float = Field(gt=0)
    pattern: str
    prompt: str
    solution: str
    numeric: bool = False
    checks: list[Check] = Field(default_factory=list)
    ref: str
    trap: str | None = None
    space: Literal["S", "M", "L"] = "M"
    marking: list[Mark] = Field(default_factory=list)
    hint: str | None = None
    answer: str | None = None
    answers: list[NamedAnswer] = Field(default_factory=list)
    answer_unit: Literal["fraction", "percent", "either"] = "fraction"

    @model_validator(mode="after")
    def _numeric_needs_checks(self) -> Question:
        if self.numeric and not self.checks:
            raise ValueError("a numeric question requires non-empty checks")
        return self

    @model_validator(mode="after")
    def _one_kind_of_answer(self) -> Question:
        if self.answer is not None and self.answers:
            raise ValueError("give answer or answers, not both (answers: one per value asked)")
        if len(self.answers) == 1:
            raise ValueError("answers lists the values of a question asking for several; one value: use answer")
        seen: dict[str, str] = {}
        for a in self.answers:
            label = same_label(a.label)
            if not label:
                raise ValueError("every answers entry needs a label: the value's name, as the prompt words it")
            if label in seen:
                raise ValueError(
                    f"answers labels must differ (case, accents, spacing and sentence punctuation aside): "
                    f"`{seen[label]}` and `{a.label}` are one label"
                )
            seen[label] = a.label
        return self

    def keys(self) -> list[tuple[str | None, str]]:
        """(label, expression) of each value scored: ``(None, answer)`` for a one-value question."""
        if self.answer is not None:
            return [(None, self.answer)]
        return [(a.label, a.expr) for a in self.answers]


class Code(_Strict):
    """``data_checks`` check build values without the code (run by ``forge verify`` only,
    never with a solver's code); ``values`` names build values the item prints whose
    check is elsewhere in the exam."""

    kind: Literal["code"]
    points: float = Field(gt=0)
    pattern: str
    prompt: str
    solution: str
    code: str
    checks: list[Check] = Field(min_length=1)
    ref: str
    trap: str | None = None
    space: Literal["S", "M", "L"] = "M"
    marking: list[Mark] = Field(default_factory=list)
    hint: str | None = None
    data_checks: list[Check] = Field(default_factory=list)
    values: list[str] = Field(default_factory=list)


class Text(_Strict):
    """``keep_with_next``: never a page break between this item and the next one."""

    kind: Literal["text"]
    body: str
    keep_with_next: bool = False


class Figure(_Strict):
    """``keep_with_next``: never a page break between this item and the next one."""

    kind: Literal["figure"]
    path: str
    caption: str
    width: float = 0.9
    keep_with_next: bool = False


BodyItem = Annotated[Question | Code | Text | Figure, Field(discriminator="kind")]


class Exercise(_Strict):
    title: str
    points: float = Field(gt=0)
    intro: str
    body: list[BodyItem]


SOURCES = ("exams", "slides", "td")  # where a pattern comes from (``Pattern.source``)


def in_sources(pattern: Pattern, sources: Sequence[str] | None) -> bool:
    """Whether ``pattern`` is in a scope's ``sources`` (none or empty: no restriction). ``exams``
    and ``slides`` take the patterns of that source; ``td`` takes the patterns the TD sheets
    practise: the ``td`` ones and any other with ``td_refs`` (an exercise students trained on)."""
    if not sources:
        return True
    return pattern.source in sources or ("td" in sources and bool(pattern.td_refs))


def outside_sources(pattern: Pattern, sources: Sequence[str]) -> str:
    """Why ``pattern`` is not in ``sources``: ``from source exams, outside the scope (sources td)``."""
    which = ", which no TD sheet practises" if "td" in sources else ""
    return f"from source {pattern.source}{which}, outside the scope (sources {', '.join(sources)})"


class Scope(_Strict):
    """What the exam is restricted to: the chapters and the kinds of source its patterns
    come from, and the user's free-text instructions. An empty list means no restriction."""

    chapters: list[int] = Field(default_factory=list)
    sources: list[Literal["exams", "slides", "td"]] = Field(default_factory=list)
    instructions: str = ""


def parse_chapters(text: str) -> list[int]:
    """``"1,2"`` -> ``[1, 2]``, order kept, duplicates dropped; ValueError naming the bad entry."""
    out: list[int] = []
    for part in text.split(","):
        part = part.strip()
        if not part.isdecimal():
            raise ValueError(f"chapters: {part!r} is not a chapter number (write them like 1,2)")
        if int(part) not in out:
            out.append(int(part))
    return out


def parse_sources(text: str) -> list[str]:
    """``"exams,slides"`` -> ``["exams", "slides"]``, order kept, duplicates dropped; ValueError
    naming the unknown source."""
    out: list[str] = []
    for part in text.split(","):
        part = part.strip()
        if part not in SOURCES:
            raise ValueError(f"unknown source {part!r} (sources: {', '.join(SOURCES)})")
        if part not in out:
            out.append(part)
    return out


class ExamSpec(_Strict):
    course: str
    kind: str
    difficulty: int = Field(ge=1, le=10)
    scale: Literal[5, 10] = 5  # absent: the old 1-5 scale
    seed: int
    context_summary: str
    exercises: list[Exercise]
    scope: Scope | None = None  # absent: the whole course

    @model_validator(mode="after")
    def _difficulty_fits_scale(self) -> ExamSpec:
        if self.scale == 5 and self.difficulty > 5:
            raise ValueError(
                f"difficulty {self.difficulty} is above 5 but scale is 5 (the old 1-5 scale): "
                "write `scale: 10` to use levels up to 10"
            )
        return self


def load_spec(path: Path) -> ExamSpec:
    """The spec in ``path``; ValueError (``yaml.YAMLError`` for other YAML errors) if it is not one.

    An unquoted value holding " : " (« Interlude : ... ») gets an error naming its key
    and line, with the fix.
    """
    text = Path(path).read_text(encoding="utf-8")
    try:
        data = yaml.safe_load(text)
    except yaml.MarkedYAMLError as exc:
        hint = _colon_hint(text, exc)
        if hint is None:
            raise
        raise ValueError(hint) from None
    return ExamSpec.model_validate(data)


_KEY_LINE = re.compile(r"^(\s*)(?:-\s+)?([A-Za-z_][\w-]*)\s*:(?:\s|$)")


def _colon_hint(text: str, exc: yaml.MarkedYAMLError) -> str | None:
    """For YAML's "mapping values are not allowed here": the key whose plain value holds the colon."""
    mark = exc.problem_mark
    if mark is None or exc.problem != "mapping values are not allowed here":
        return None
    lines = text.splitlines()
    if not 0 <= mark.line < len(lines):
        return None
    # The key is on the error line, or on the first line above it indented less (a plain
    # value continued on the following lines).
    indent = len(lines[mark.line]) - len(lines[mark.line].lstrip())
    for n in range(mark.line, -1, -1):
        found = _KEY_LINE.match(lines[n])
        if found and (n == mark.line or len(found.group(1)) < indent):
            where = "" if n == mark.line else f" (continued on line {mark.line + 1})"
            return (
                f"line {n + 1}{where}: the value of `{found.group(2)}` holds an unquoted ' : ', which "
                "YAML reads as a new key: quote this value ('...', each ' inside doubled) or write it "
                "as a folded block (>-)"
            )
        if lines[n].strip() and len(lines[n]) - len(lines[n].lstrip()) < indent and n != mark.line:
            break
    return None


def item_numbers(spec: ExamSpec) -> list[tuple[str, Question | Code]]:
    """Number the gradable items ``"<exercise>.<k>"``; text and figures are skipped."""
    out: list[tuple[str, Question | Code]] = []
    for i, ex in enumerate(spec.exercises, start=1):
        k = 0
        for item in ex.body:
            if isinstance(item, (Question, Code)):
                k += 1
                out.append((f"{i}.{k}", item))
    return out
