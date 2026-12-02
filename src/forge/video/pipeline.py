"""Narrated video pipeline: piper (TTS) + manim (visuals) + ffmpeg (assembly).

A video project is a directory holding ``video.yaml`` and ``scenes.py``. Each
step writes next to them and is idempotent: an output newer than its inputs is
left alone.

    audio/<id>.wav      narration            (tts)
    durations.json      seconds per scene    (tts)
    render/<id>.mp4     silent manim render  (render)
    build/<id>.mp4      muxed, padded scene  (assemble)
    lecture.mp4/.srt    final output         (assemble)
    frames/<id>_*.png   mid / end stills     (frames)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from forge.video.setup import DEFAULT_VOICE, voice_paths


class VideoScene(BaseModel):
    id: str
    cls: str
    narration: str


class VideoSpec(BaseModel):
    title: str
    voice: str = DEFAULT_VOICE
    quality: Literal["l", "m", "h"] = "m"
    # piper speaking pace: > 1 is slower; None keeps the voice's own default.
    length_scale: float | None = Field(default=None, gt=0)
    scenes: list[VideoScene] = Field(default_factory=list)


def load_spec(project: Path) -> VideoSpec:
    data = yaml.safe_load((project / "video.yaml").read_text(encoding="utf-8"))
    return VideoSpec.model_validate(data)


# --- text and subtitles ------------------------------------------------------

# A sentence ends at . ! ? or … followed by whitespace; a decimal "1,5" or
# "3.14" has no whitespace after the mark, so it never splits.
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def split_sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE_END.split(text.strip()) if s]


def _timestamp(seconds: float) -> str:
    ms = round(seconds * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def srt_cues(scenes: list[tuple[str, float]]) -> str:
    """SRT text for ``(narration, duration)`` scenes played back to back.

    Each sentence is one cue; a scene's duration is shared between its
    sentences in proportion to their length in characters.
    """
    cues: list[tuple[float, float, str]] = []
    offset = 0.0
    for narration, duration in scenes:
        sentences = split_sentences(narration)
        total = sum(len(s) for s in sentences)
        done = 0
        for s in sentences:
            start = offset + duration * done / total
            done += len(s)
            cues.append((start, offset + duration * done / total, s))
        offset += duration
    return "".join(
        f"{i}\n{_timestamp(a)} --> {_timestamp(b)}\n{text}\n\n"
        for i, (a, b, text) in enumerate(cues, 1)
    )


# --- helpers -----------------------------------------------------------------


def _fresh(output: Path, *inputs: Path) -> bool:
    """True when ``output`` exists and is at least as new as every input."""
    if not output.exists():
        return False
    mtime = output.stat().st_mtime_ns
    return all(mtime >= i.stat().st_mtime_ns for i in inputs if i.exists())


def _run(cmd: list[str], **kwargs) -> None:
    subprocess.run(cmd, check=True, **kwargs)


def _ffmpeg(*args: str) -> None:
    _run(["ffmpeg", "-y", "-loglevel", "error", "-nostdin", *args])


def _partial(path: Path) -> Path:
    """Sibling temp name keeping the extension, so ffmpeg still picks the format.

    Outputs are written there and renamed, so a killed run cannot leave a
    partial file that looks fresh.
    """
    return path.with_name(f"{path.stem}.part{path.suffix}")


def _probe(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout
    return float(out.strip())


def _read_durations(project: Path) -> dict[str, float]:
    path = project / "durations.json"
    if not path.exists():
        raise SystemExit(f"{path} missing: run `forge video tts {project}` first")
    return json.loads(path.read_text(encoding="utf-8"))


# --- tts ---------------------------------------------------------------------


def tts(project: Path) -> int:
    project = project.resolve()
    spec = load_spec(project)
    onnx, config = voice_paths(spec.voice)
    if not (onnx.exists() and config.exists()):
        print(f"voice {spec.voice} not found: run `forge setup-video --voice {spec.voice}`", file=sys.stderr)
        return 1
    from piper import PiperVoice, SynthesisConfig

    syn_config = SynthesisConfig(length_scale=spec.length_scale)
    voice = None
    (project / "audio").mkdir(exist_ok=True)
    durations: dict[str, float] = {}
    for scene in spec.scenes:
        wav = project / "audio" / f"{scene.id}.wav"
        if not _fresh(wav, project / "video.yaml"):
            voice = voice or PiperVoice.load(onnx, config_path=config)
            print(f"tts: {scene.id}")
            tmp = _partial(wav)
            with wave.open(str(tmp), "wb") as out:
                voice.synthesize_wav(scene.narration, out, syn_config=syn_config)
            tmp.replace(wav)
        with wave.open(str(wav), "rb") as w:
            durations[scene.id] = round(w.getnframes() / w.getframerate(), 3)
    path = project / "durations.json"
    text = json.dumps(durations, indent=2) + "\n"
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")
    return 0


# --- render ------------------------------------------------------------------


def render_scene(
    project: Path, spec: VideoSpec, scene: VideoScene, duration: float
) -> Path:
    """Render one scene with manim into ``render/<id>.mp4`` (always)."""
    project = project.resolve()  # manim runs with cwd=project
    media = project / "render" / "_media"
    env = {**os.environ, "FORGE_SCENE_DURATION": str(duration)}
    _run(
        [sys.executable, "-m", "manim", f"-q{spec.quality}", "--disable_caching",
         "--media_dir", str(media), "-o", scene.id, "scenes.py", scene.cls],
        cwd=project, env=env,
    )
    produced = list(media.glob(f"videos/scenes/*/{scene.id}.mp4"))
    if not produced:
        raise RuntimeError(f"manim produced no {scene.id}.mp4 under {media}")
    # Several quality dirs can coexist; take the newest.
    newest = max(produced, key=lambda p: p.stat().st_mtime_ns)
    dest = project / "render" / f"{scene.id}.mp4"
    tmp = _partial(dest)
    shutil.copyfile(newest, tmp)
    tmp.replace(dest)
    return dest


def render(project: Path, only: str | None = None) -> int:
    project = project.resolve()
    spec = load_spec(project)
    durations = _read_durations(project)
    scenes = [s for s in spec.scenes if only in (None, s.id)]
    if only and not scenes:
        print(f"no scene {only!r} in video.yaml", file=sys.stderr)
        return 1
    (project / "render").mkdir(exist_ok=True)
    for scene in scenes:
        out = project / "render" / f"{scene.id}.mp4"
        wav = project / "audio" / f"{scene.id}.wav"
        if _fresh(out, project / "scenes.py", wav):
            continue
        print(f"render: {scene.id}")
        render_scene(project, spec, scene, durations[scene.id])
    return 0


# --- assemble ----------------------------------------------------------------


def _mux_scene(video: Path, audio: Path, out: Path) -> float:
    """Mux one scene; return its length (the longer of video and audio)."""
    vdur, adur = _probe(video), _probe(audio)
    tmp = _partial(out)
    length = max(vdur, adur)
    _ffmpeg(
        "-i", str(video), "-i", str(audio),
        "-filter_complex",
        f"[0:v]tpad=stop_mode=clone:stop_duration={max(0.0, length - vdur):.3f}[v];"
        "[1:a]apad[a]",
        "-map", "[v]", "-map", "[a]", "-t", f"{length:.3f}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-ar", "44100", "-ac", "1", str(tmp),
    )
    tmp.replace(out)
    return length


def assemble(project: Path) -> int:
    project = project.resolve()
    spec = load_spec(project)
    build = project / "build"
    build.mkdir(exist_ok=True)
    lengths: list[tuple[str, float]] = []
    parts: list[Path] = []
    for scene in spec.scenes:
        video = project / "render" / f"{scene.id}.mp4"
        audio = project / "audio" / f"{scene.id}.wav"
        part = build / f"{scene.id}.mp4"
        if not _fresh(part, video, audio):
            print(f"assemble: {scene.id}")
            _mux_scene(video, audio, part)
        lengths.append((scene.narration, _probe(part)))
        parts.append(part)
    lecture = project / "lecture.mp4"
    if not _fresh(lecture, *parts):
        listing = build / "concat.txt"
        listing.write_text(
            "".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8"
        )
        tmp = _partial(lecture)
        _ffmpeg("-f", "concat", "-safe", "0", "-i", str(listing),
                "-c", "copy", str(tmp))
        tmp.replace(lecture)
    srt = project / "lecture.srt"
    if not _fresh(srt, lecture, project / "video.yaml"):
        srt.write_text(srt_cues(lengths), encoding="utf-8")
    return 0


# --- frames ------------------------------------------------------------------


def frames(project: Path) -> int:
    project = project.resolve()
    spec = load_spec(project)
    out_dir = project / "frames"
    out_dir.mkdir(exist_ok=True)
    for scene in spec.scenes:
        video = project / "render" / f"{scene.id}.mp4"
        for tag, seek in (("mid", ["-ss", f"{_probe(video) / 2:.3f}"]),
                          ("end", ["-sseof", "-0.1"])):
            png = out_dir / f"{scene.id}_{tag}.png"
            if not _fresh(png, video):
                tmp = _partial(png)
                _ffmpeg(*seek, "-i", str(video), "-frames:v", "1", str(tmp))
                tmp.replace(png)
    return 0


# --- cli ---------------------------------------------------------------------


def build(project: Path) -> int:
    project = project.resolve()
    for step in (tts, render, assemble, frames):
        if (code := step(project)) != 0:
            return code
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    video = sub.add_parser("video", help="narrated video pipeline")
    steps = video.add_subparsers(dest="video_command", metavar="<step>", required=True)

    def add(name: str, help_: str, handler) -> argparse.ArgumentParser:
        p = steps.add_parser(name, help=help_)
        p.add_argument("dir", type=Path, help="video project directory")
        p.set_defaults(func=handler)
        return p

    add("tts", "synthesize narration with piper", lambda a: tts(a.dir))
    r = add("render", "render scenes with manim", lambda a: render(a.dir, a.scene))
    r.add_argument("--scene", help="render only this scene id")
    add("assemble", "mux, pad and concatenate into lecture.mp4/.srt",
        lambda a: assemble(a.dir))
    add("frames", "extract mid and end stills", lambda a: frames(a.dir))
    add("build", "run tts, render, assemble and frames", lambda a: build(a.dir))
