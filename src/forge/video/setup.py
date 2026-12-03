"""``forge setup-video``: check the toolchain, install the voice engine and the
transcriber in their own venvs, fetch the voice and load each model once, so that every
download happens here and ``forge video tts`` runs offline."""

from __future__ import annotations

import argparse
import datetime
import importlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

from forge.video.engines import (
    ENGINES, TRANSCRIBER, EngineInfo, cache_dir, engine_info, path_engines, prepare_engine,
    prepare_transcriber,
)
from forge.video.util import _download, _run
from forge.video.voices import NAMED_VOICES, VOICES, fetch_voice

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
# Weights whose licence the user accepts before forge installs them: engine -> (licence,
# its address, the variable by which the user may have accepted it already).
_TO_ACCEPT = {
    "xtts": ("Coqui Public Model License 1.0.0", "https://coqui.ai/cpml", "COQUI_TOS_AGREED"),
}
# In cache_dir()/<engine>/, next to the venv: the worker reads it.
ACCEPTED = "licence-accepted"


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


def licence_line(info: EngineInfo) -> str:
    return f"{info.name}: code {info.code_licence}; weights {info.weights_licence}"


def _check_voice(info: EngineInfo, voice: str | None) -> None:
    """Refuse, in one line and before anything is installed, a voice the engine cannot
    read. Only the voices forge registers are known: another named voice of an engine
    that has its own (pocket) is left to the engine."""
    if voice is None:
        return
    cloning = [name for name, engine in ENGINES.items() if engine.needs_reference]
    if info.needs_reference and voice not in VOICES:
        raise SystemExit(
            f"setup-video: unknown reference voice {voice!r}; known: {', '.join(VOICES)}"
        )
    if not info.needs_reference and voice in VOICES:
        raise SystemExit(
            f"setup-video: {voice} is a reference voice, read by an engine that clones it: "
            f"add --engine {' or '.join(cloning)}"
        )
    if info.name == "piper":
        try:
            voice_url(voice, ".onnx")
        except ValueError as exc:
            raise SystemExit(f"setup-video: {exc}; a piper voice is named like "
                             f"{DEFAULT_VOICE}") from None


def _accept_licence(info: EngineInfo, accept: bool) -> bool:
    """For weights whose licence must be accepted: whether it is, recording it in the
    engine's cache folder when the user accepts it now."""
    if info.name not in _TO_ACCEPT:
        return True
    licence, url, variable = _TO_ACCEPT[info.name]
    record = cache_dir() / info.name / ACCEPTED
    if record.exists():
        print(f"ok       {licence} accepted ({record})")
        return True
    if accept:
        how = "--accept-licence"
    elif os.environ.get(variable) == "1":
        how = f"{variable}=1"
    else:
        print(f"MISSING  acceptance of the {licence} ({url}): read it, then run "
              f"`forge setup-video --engine {info.name} --accept-licence`")
        return False
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(f"{licence} ({url}) accepted on {datetime.date.today().isoformat()} "
                      f"with {how}\n", encoding="utf-8")
    print(f"ok       {licence} ({url}) accepted with {how}; recorded in {record}")
    return True


def _reference_voices(voice: str | None) -> list[Path] | None:
    """Fetch ``voice`` (every registered one when None); None, after saying why, on failure."""
    paths = []
    for name in [voice] if voice else list(VOICES):
        try:
            paths.append(fetch_voice(name))
        except (OSError, SystemExit) as exc:
            print(f"MISSING  voice {name} ({exc})")
            return None
        print(f"ok       voice {name} ({paths[-1]})")
    return paths


def _prepare(info: EngineInfo, voice: str) -> bool:
    print(f"loading  the {info.name} model (the first time downloads its weights)")
    try:
        prepare_engine(info.name, voice)
    except SystemExit as exc:
        print(f"MISSING  the {info.name} model ({exc})")
        return False
    print(f"ok       the {info.name} model")
    return True


def _piper_voice(voice: str) -> bool:
    ok = True
    for path, suffix in zip(voice_paths(voice), (".onnx", ".onnx.json")):
        if path.exists():
            print(f"ok       {path}")
            continue
        url = voice_url(voice, suffix)
        print(f"fetching {url}")
        try:
            _download(url, path)
        except OSError as exc:
            ok = False
            print(f"MISSING  {path} ({exc})", file=sys.stderr)
        else:
            print(f"ok       {path}")
    return ok


def setup_video(engine: str = "piper", voice: str | None = None,
                accept_licence: bool = False) -> int:
    """Check the tools, install ``engine`` and the transcriber, fetch ``voice`` (piper:
    the French voice by default; a cloning engine: every reference voice by default) and
    load the models once. The engine's licence is printed first; weights whose licence
    must be accepted (xtts) are installed only with ``accept_licence``."""
    given = path_engines()
    info = engine_info(engine)
    if engine not in given:
        _check_voice(info, voice)
        print(f"licence  {licence_line(info)}")
        if not _accept_licence(info, accept_licence):
            return 1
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
    installed = False
    for each in (info, TRANSCRIBER):
        if each.name in given:
            print(f"ok       {each.name} (FORGE_TTS_ENGINE_PATH)")
        elif not _ensure_venv(each):
            missing = True
        elif each is info:
            installed = True
        else:
            # Fetched now, so that `forge video tts` needs no network.
            print("loading  the transcriber's model (the first time downloads about 1.5 GB)")
            try:
                prepare_transcriber()
            except SystemExit as exc:
                missing = True
                print(f"MISSING  the transcriber's model ({exc})")
            else:
                print("ok       the transcriber's model")
    if engine in given:
        return 1 if missing else 0
    if engine == "piper":
        return 0 if _piper_voice(voice or DEFAULT_VOICE) and not missing else 1
    if info.needs_reference:
        paths = _reference_voices(voice)
        if paths is None:
            return 1
        model_voice = str(paths[0])
    else:
        model_voice = voice or NAMED_VOICES.get(engine, {}).get("fr", "")
    if installed and not _prepare(info, model_voice):
        missing = True
    return 1 if missing else 0


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser(
        "setup-video",
        help="check the video toolchain, install the voice engine and the transcriber, "
        "download the voice and the models",
    )
    p.add_argument(
        "--engine", default="piper",
        help="TTS engine (default: piper), with its licences: "
        + " | ".join(licence_line(info) for info in ENGINES.values()),
    )
    p.add_argument(
        "--voice",
        help=f"voice to download: a piper voice (default {DEFAULT_VOICE}) or, for a cloning "
        "engine, a reference voice (default: all of them)",
    )
    p.add_argument(
        "--accept-licence", action="store_true",
        help="accept the weights' licence where one must be accepted first (xtts: the "
        "Coqui Public Model License, https://coqui.ai/cpml)",
    )
    p.set_defaults(func=lambda a: setup_video(a.engine, a.voice, a.accept_licence))
