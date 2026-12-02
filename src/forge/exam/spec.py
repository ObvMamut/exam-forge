"""Exam spec model: ``spec.yaml`` as written by the exam skill."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, Field, model_validator


class Check(BaseModel):
    """Assert ``eval(expr)`` against ``expect`` (both evaluated by ``forge verify``)."""

    expr: str
    expect: str
    rel: float = 1e-6
    abs: float = 1e-9
    timeout: float = 10.0


class Question(BaseModel):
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

    @model_validator(mode="after")
    def _numeric_needs_checks(self) -> Question:
        if self.numeric and not self.checks:
            raise ValueError("a numeric question requires non-empty checks")
        return self


class Code(BaseModel):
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


class Text(BaseModel):
    kind: Literal["text"]
    body: str


class Figure(BaseModel):
    kind: Literal["figure"]
    path: str
    caption: str
    width: float = 0.9


BodyItem = Annotated[Question | Code | Text | Figure, Field(discriminator="kind")]


class Exercise(BaseModel):
    title: str
    points: float = Field(gt=0)
    intro: str
    body: list[BodyItem]


class ExamSpec(BaseModel):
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
