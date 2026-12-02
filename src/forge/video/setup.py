"""``forge setup-video``: check the toolchain and fetch the piper voice."""

from __future__ import annotations

import argparse
import importlib
import shutil
import sys
import urllib.request
from pathlib import Path

DEFAULT_VOICE = "fr_FR-siwis-medium"
_HF_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
_TOOLS = ("ffmpeg", "ffprobe", "latex", "dvisvgm")
_TOOL_HINTS = {
    "ffmpeg": "install ffmpeg with your package manager",
    "ffprobe": "install ffmpeg (it brings ffprobe) with your package manager",
    "latex": "install a TeX distribution such as TeX Live",
    "dvisvgm": "install dvisvgm with your TeX distribution (TeX Live: tlmgr install dvisvgm) "
    "or your package manager",
}
# The README's install line: it works outside a checkout of the repository too.
_VIDEO_EXTRA = "uv tool install --force 'exam-forge[video] @ git+https://github.com/ObvMamut/exam-forge'"


def voice_dir() -> Path:
    return Path.home() / ".cache" / "exam-forge" / "voices"


def voice_paths(voice: str) -> tuple[Path, Path]:
    """Local ``(.onnx, .onnx.json)`` paths for a piper voice name."""
    d = voice_dir()
    return d / f"{voice}.onnx", d / f"{voice}.onnx.json"


def voice_url(voice: str, suffix: str) -> str:
    """URL in ``rhasspy/piper-voices`` for e.g. ``fr_FR-siwis-medium``."""
    try:
        locale, name, quality = voice.split("-")
    except ValueError:
        raise ValueError(f"unexpected voice name: {voice!r}") from None
    lang = locale.split("_")[0]
    return f"{_HF_BASE}/{lang}/{locale}/{name}/{quality}/{voice}{suffix}"


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    with urllib.request.urlopen(url, timeout=60) as resp, tmp.open("wb") as out:
        shutil.copyfileobj(resp, out)
    tmp.replace(dest)


def _import_check(module: str) -> None:
    importlib.import_module(module)


def setup_video(voice: str = DEFAULT_VOICE) -> int:
    missing = False
    for tool in _TOOLS:
        if shutil.which(tool):
            print(f"ok       {tool}")
            continue
        missing = True
        print(f"MISSING  {tool}")
        print(f"         {_TOOL_HINTS[tool]}")
    for mod in ("manim", "piper"):
        try:
            _import_check(mod)
            print(f"ok       python module {mod}")
        except ImportError as exc:
            missing = True
            print(f"MISSING  python module {mod} ({exc})")
            print(f"         {_VIDEO_EXTRA}")
    for path, suffix in zip(voice_paths(voice), (".onnx", ".onnx.json")):
        if path.exists():
            print(f"ok       {path}")
            continue
        url = voice_url(voice, suffix)
        print(f"fetching {url}")
        try:
            _download(url, path)
        except OSError as exc:
            missing = True
            print(f"MISSING  {path} ({exc})", file=sys.stderr)
        else:
            print(f"ok       {path}")
    return 1 if missing else 0


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser(
        "setup-video", help="check the video toolchain and download the piper voice"
    )
    p.add_argument("--voice", default=DEFAULT_VOICE)
    p.set_defaults(func=lambda a: setup_video(a.voice))
