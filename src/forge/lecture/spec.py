"""Lecture model: ``lecture.json`` as written by the lecture skill."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TitleStep(_Model):
    type: Literal["title"]
    title: str
    subtitle: str


class TextStep(_Model):
    type: Literal["text"]
    kind: Literal["intuition", "definition", "property", "example", "summary"]
    title: str | None = None
    md: str


class FormulaStep(_Model):
    """TeX parts, revealed cumulatively: part ``k`` shows with parts ``0..k-1``."""

    type: Literal["formula"]
    title: str
    parts: list[str] = Field(min_length=1)
    caption_md: str = ""


class DerivLine(_Model):
    tex: str
    why_md: str = ""


class DerivationStep(_Model):
    type: Literal["derivation"]
    title: str
    lines: list[DerivLine] = Field(min_length=1)


class VizStep(_Model):
    type: Literal["viz"]
    title: str
    widget: str
    params: dict = Field(default_factory=dict)
    caption_md: str = ""


class TrapStep(_Model):
    type: Literal["trap"]
    md: str


class ExamStep(_Model):
    type: Literal["exam"]
    source: str
    prompt_md: str
    steps_md: list[str] = Field(min_length=1)


Step = Annotated[
    TitleStep | TextStep | FormulaStep | DerivationStep | VizStep | TrapStep | ExamStep,
    Field(discriminator="type"),
]


class Lecture(_Model):
    chapter: int
    slug: str
    title: str
    lang: str
    # the decimal separator of every number a widget prints (the lecture's own text is the author's)
    decimal: Literal[".", ","] = "."
    source_note: str
    steps: list[Step] = Field(min_length=1)
