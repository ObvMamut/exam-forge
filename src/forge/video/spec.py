"""The video spec (``video.yaml``), sentence splitting and the timings file."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator

from forge.video.setup import DEFAULT_VOICE


# The decoding steps a video may ask of an engine that has a step count (``steps:``).
MIN_STEPS, MAX_STEPS = 4, 64

# A scene file's name: manim imports it as a module, from the project folder.
_SCENE_FILE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\.py")


def _hidden_module(stem: str, project: Path) -> str | None:
    """Where the module ``stem`` lives that a scene file ``<stem>.py`` would hide from
    the scenes (manim puts the project folder first on their import path): None when
    there is none, or when it is that very file of the project folder."""
    if stem in sys.stdlib_module_names or stem in sys.builtin_module_names:
        return "the standard library"
    try:
        found = importlib.util.find_spec(stem)
    except (ImportError, ValueError):
        return None
    if found is None:
        return None
    if found.has_location and found.origin:
        if Path(found.origin).resolve() == project / f"{stem}.py":
            return None
        return found.origin
    return next(iter(found.submodule_search_locations or []), stem)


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
    def _file_of_the_project(cls, name: str, info: ValidationInfo) -> str:
        if not _SCENE_FILE.fullmatch(name):
            raise ValueError(f"file is a Python module name ending in .py, of the project "
                             f"folder, without a path: {name!r}")
        project = Path((info.context or {}).get("project") or Path.cwd()).resolve()
        if (clash := _hidden_module(name[:-3], project)) is not None:
            raise ValueError(f"file {name!r} would hide the module {name[:-3]!r} ({clash}) "
                             f"from the scenes that import it: pick another name")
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
    # Decoding steps, for an engine that has a step count (omnivoice); None: its default.
    steps: int | None = Field(default=None, ge=MIN_STEPS, le=MAX_STEPS, strict=True)
    quality: Literal["l", "m", "h"] = "m"
    pause_sentence: float = 0.4
    pause_scene: float = 1.0
    qc_max_wer: float = 0.2
    # Transcripts accepted for a sentence that the check rejects although it is said right.
    qc_accept: list[QcAccept] = Field(default_factory=list)
    pronunciation: dict[str, str] = Field(default_factory=dict)
    # Groups of words a clip must not say for one another, on top of the language's
    # table of opposites: [[survie, décès], [apprentissage, test]].
    opposites: list[list[str]] = Field(default_factory=list)
    scenes: list[VideoScene] = Field(default_factory=list)

    @field_validator("opposites")
    @classmethod
    def _groups_of_words(cls, groups: list[list[str]]) -> list[list[str]]:
        out = []
        for group in groups:
            words = [word.strip() for word in group]
            if len(words) < 2 or not all(words):
                raise ValueError(f"opposites: each group lists two words or more, none empty: "
                                 f"{group!r}")
            if len({word.casefold() for word in words}) < len(words):
                raise ValueError(f"opposites: a group names a word twice: {group!r}")
            out.append(words)
        return out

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
    return VideoSpec.model_validate(data, context={"project": project})


# --- text --------------------------------------------------------------------

# A sentence ends at . ! ? or … followed by whitespace; a decimal "1,5" or
# "3.14" has no whitespace after the mark, so it never splits.
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def pick_scenes(spec: VideoSpec, only: str | list[str] | None) -> list[VideoScene] | None:
    """The scenes ``only`` names (one id or several; None: every scene), in the
    order of ``video.yaml``; None, after naming them, when an id names no scene."""
    if only is None:
        return list(spec.scenes)
    wanted = [only] if isinstance(only, str) else list(only)
    unknown = [i for i in wanted if i not in {s.id for s in spec.scenes}]
    if unknown:
        print(f"no scene {', '.join(map(repr, unknown))} in video.yaml", file=sys.stderr)
        return None
    return [s for s in spec.scenes if s.id in wanted]


def split_sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE_END.split(text.strip()) if s]


# --- timings -----------------------------------------------------------------


class WordTiming(BaseModel):
    """A written word of a sentence and when it starts, from the scene's start;
    ``est`` marks a time estimated from its place in the sentence (the transcriber
    heard nothing there that the alignment could match)."""

    w: str
    start: float
    est: bool | None = None


class SentenceTiming(BaseModel):
    text: str
    start: float
    end: float
    # The sentence's words, from the transcript check; None before it kept them.
    words: list[WordTiming] | None = None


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
    text = json.dumps(timings.model_dump(exclude_none=True), indent=2) + "\n"
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")
