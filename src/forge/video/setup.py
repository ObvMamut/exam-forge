"""``forge setup-video``: check the toolchain, install the voice engine and the
transcriber in their own venvs, and fetch the piper voice."""

from __future__ import annotations

import argparse
import importlib
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from forge.video.engines import (
    TRANSCRIBER, EngineInfo, cache_dir, engine_info, path_engines, prepare_transcriber,
)
from forge.video.util import _run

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


def _ensure_venv(info: EngineInfo) -> bool:
    """Create ``cache_dir()/<name>/venv`` with ``info.packages``; True when it is ready.

    A marker file lists the packages installed, so an interrupted install, or a
    registry that now asks for other packages, installs again.
    """
    venv = cache_dir() / info.name / "venv"
    python = venv / "bin" / "python"
    marker = venv / ".forge-packages"
    wanted = "\n".join(info.packages) + "\n"
    if python.exists() and marker.exists() and marker.read_text(encoding="utf-8") == wanted:
        print(f"ok       {info.name} ({venv})")
        return True
    uv = shutil.which("uv")
    if uv is None:
        print(f"MISSING  uv, to install {info.name}")
        print("         install uv: https://docs.astral.sh/uv/getting-started/installation/")
        return False
    print(f"install  {info.name} into {venv}")
    try:
        if not python.exists():
            _run([uv, "venv", "--quiet", "-p", info.python, str(venv)])
        _run([uv, "pip", "install", "--quiet", "--python", str(python), *info.packages])
    except subprocess.CalledProcessError as exc:
        print(f"MISSING  {info.name} (`{' '.join(exc.cmd)}` failed with exit {exc.returncode})")
        return False
    marker.write_text(wanted, encoding="utf-8")
    print(f"ok       {info.name} ({venv})")
    return True


def setup_video(engine: str = "piper", voice: str = DEFAULT_VOICE) -> int:
    missing = False
    for tool in _TOOLS:
        if shutil.which(tool):
            print(f"ok       {tool}")
            continue
        missing = True
        print(f"MISSING  {tool}")
        print(f"         {_TOOL_HINTS[tool]}")
    try:
        _import_check("manim")
        print("ok       python module manim")
    except ImportError as exc:
        missing = True
        print(f"MISSING  python module manim ({exc})")
        print(f"         {_VIDEO_EXTRA}")
    given = path_engines()
    for info in (engine_info(engine), TRANSCRIBER):
        if info.name in given:
            print(f"ok       {info.name} (FORGE_TTS_ENGINE_PATH)")
        elif not _ensure_venv(info):
            missing = True
        elif info is TRANSCRIBER:
            # Fetched now, so that `forge video tts` needs no network.
            print("loading  the transcriber's model (the first time downloads about 1.5 GB)")
            try:
                prepare_transcriber()
            except SystemExit as exc:
                missing = True
                print(f"MISSING  the transcriber's model ({exc})")
            else:
                print("ok       the transcriber's model")
    if engine != "piper":
        return 1 if missing else 0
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
        "setup-video",
        help="check the video toolchain, install the voice engine and the transcriber, "
        "download the piper voice",
    )
    p.add_argument("--engine", default="piper", help="TTS engine (default: piper)")
    p.add_argument("--voice", default=DEFAULT_VOICE, help="piper voice to download")
    p.set_defaults(func=lambda a: setup_video(a.engine, a.voice))
