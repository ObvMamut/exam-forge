"""Exam spec model: ``spec.yaml`` as written by the exam skill."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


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


class Question(_Strict):
    """``answer`` is a Python expression over the build values (as in a check) giving the
    final number the question asks for; ``forge exam sit`` scores the solver against it."""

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

    @model_validator(mode="after")
    def _numeric_needs_checks(self) -> Question:
        if self.numeric and not self.checks:
            raise ValueError("a numeric question requires non-empty checks")
        return self


class Code(_Strict):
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


class Text(_Strict):
    kind: Literal["text"]
    body: str


class Figure(_Strict):
    kind: Literal["figure"]
    path: str
    caption: str
    width: float = 0.9


BodyItem = Annotated[Question | Code | Text | Figure, Field(discriminator="kind")]


class Exercise(_Strict):
    title: str
    points: float = Field(gt=0)
    intro: str
    body: list[BodyItem]


class ExamSpec(_Strict):
    course: str
    kind: str
    difficulty: int = Field(ge=1, le=5)
    seed: int
    context_summary: str
    exercises: list[Exercise]


def load_spec(path: Path) -> ExamSpec:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return ExamSpec.model_validate(data)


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
