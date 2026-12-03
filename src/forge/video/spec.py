"""The video spec (``video.yaml``), sentence splitting and the timings file."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

from forge.video.setup import DEFAULT_VOICE


class VideoScene(BaseModel):
    id: str
    cls: str
    narration: str
    chapter: str | None = None
    # The Python file of the project folder that defines ``cls``: scenes can be shared
    # out over several files, for several authors at once.
    file: str = "scenes.py"

    @field_validator("file")
    @classmethod
    def _file_of_the_project(cls, name: str) -> str:
        if "/" in name or "\\" in name or not name.endswith(".py") or name.startswith("."):
            raise ValueError(f"file is a .py file name of the project folder, without a path: {name!r}")
        return name


class QcAccept(BaseModel):
    """A transcript the check accepts for one sentence: ``heard`` is how the transcriber
    wrote a correct reading of ``text``, the sentence as written."""

    text: str
    heard: str


class VideoSpec(BaseModel):
    title: str
    engine: str = "piper"
    voice: str = DEFAULT_VOICE
    # The narration's language for the transcript check (e.g. "fr", or "fr-FR"); when unset it
    # comes from a piper-style voice name such as fr_FR-siwis-medium.
    lang: str | None = None
    seed: int = 1234
    # Speaking pace: higher is faster. Old files give piper's ``length_scale``
    # (higher is slower); it is converted to ``speed = 1 / length_scale``.
    speed: float = Field(default=1.0, gt=0)
    quality: Literal["l", "m", "h"] = "m"
    pause_sentence: float = 0.4
    pause_scene: float = 1.0
    qc_max_wer: float = 0.2
    # Transcripts accepted for a sentence that the check rejects although it is said right.
    qc_accept: list[QcAccept] = Field(default_factory=list)
    pronunciation: dict[str, str] = Field(default_factory=dict)
    scenes: list[VideoScene] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _convert_length_scale(cls, data: Any) -> Any:
        if not isinstance(data, dict) or "length_scale" not in data:
            return data
        if "speed" in data:
            raise ValueError("give either speed or length_scale, not both")
        data = dict(data)
        length_scale = data.pop("length_scale")
        if length_scale is None:
            return data
        if not isinstance(length_scale, (int, float)) or length_scale <= 0:
            raise ValueError("length_scale must be a number > 0")
        data["speed"] = 1 / length_scale
        return data


def load_spec(project: Path) -> VideoSpec:
    data = yaml.safe_load((project / "video.yaml").read_text(encoding="utf-8"))
    return VideoSpec.model_validate(data)


# --- text --------------------------------------------------------------------

# A sentence ends at . ! ? or … followed by whitespace; a decimal "1,5" or
# "3.14" has no whitespace after the mark, so it never splits.
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def split_sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE_END.split(text.strip()) if s]


# --- timings -----------------------------------------------------------------


class SentenceTiming(BaseModel):
    text: str
    start: float
    end: float


class SceneTiming(BaseModel):
    # Includes the trailing ``pause_scene``.
    duration: float
    sentences: list[SentenceTiming]


class Timings(BaseModel):
    scenes: dict[str, SceneTiming] = Field(default_factory=dict)


def read_timings(project: Path) -> Timings:
    path = project / "timings.json"
    if not path.exists():
        raise SystemExit(f"{path} missing: run `forge video tts {project}` first")
    return Timings.model_validate_json(path.read_text(encoding="utf-8"))


def write_timings(project: Path, timings: Timings) -> None:
    """Write ``timings.json``, leaving the file (and its mtime) alone if unchanged."""
    path = project / "timings.json"
    text = json.dumps(timings.model_dump(), indent=2) + "\n"
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")
