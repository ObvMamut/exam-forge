"""Narrated video pipeline: a TTS engine worker (narration) + manim (visuals) +
ffmpeg (assembly).

A video project is a directory holding ``video.yaml`` and ``scenes.py`` (or
several scene files, each scene naming its own as ``file``). Each
step writes next to them and is idempotent: an output newer than its inputs is
left alone.

    audio/<id>.wav      narration            (tts)
    timings.json        sentence times       (tts)
    render/<id>.mp4     silent manim render  (render)
    build/<id>.mp4      muxed, padded scene  (assemble)
    lecture.mp4/.srt    final output         (assemble)
    frames/<id>.png     sentence frames      (frames)
"""

from __future__ import annotations

import argparse
from pathlib import Path

from forge.video import kitdoc
from forge.video.assemble import assemble, srt_cues
from forge.video.check import check
from forge.video.frames import cuts, frames
from forge.video.render import render, render_scene
from forge.video.spec import VideoScene, VideoSpec, load_spec, split_sentences
from forge.video.tts import tts
from forge.video.voicetest import register as register_voice_test

__all__ = [
    "VideoScene", "VideoSpec", "assemble", "build", "check", "frames", "load_spec",
    "register", "render", "render_scene", "split_sentences", "srt_cues", "tts",
]


def build(project: Path) -> int:
    project = project.resolve()
    for step in (tts, render, assemble, frames):
        if (code := step(project)) != 0:
            return code
    return 0


def _jobs(text: str) -> int:
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return n


def register(sub: argparse._SubParsersAction) -> None:
    video = sub.add_parser("video", help="narrated video pipeline")
    steps = video.add_subparsers(dest="video_command", metavar="<step>", required=True)

    def add(name: str, help_: str, handler) -> argparse.ArgumentParser:
        p = steps.add_parser(name, help=help_)
        p.add_argument("dir", type=Path, help="video project directory")
        p.set_defaults(func=handler)
        return p

    t = add("tts", "synthesize the narration, one checked clip per sentence",
            lambda a: tts(a.dir, qc=not a.no_qc))
    t.add_argument("--no-qc", action="store_true",
                   help="skip the transcript check of new clips")
    r = add("render", "render scenes with manim",
            lambda a: render(a.dir, a.scene, a.jobs, a.force))
    r.add_argument("--scene", action="append",
                   help="render only this scene id (repeat for several)")
    r.add_argument("--force", action="store_true",
                   help="render even the scenes whose render is up to date")
    r.add_argument("--jobs", type=_jobs,
                   help="scenes rendered at once (default: half the CPUs, at most 8)")
    add("assemble", "mux, pad and concatenate into lecture.mp4/.srt",
        lambda a: assemble(a.dir))
    f = add("frames", "contact sheet of each scene: one frame per sentence, before the next starts",
            lambda a: cuts(a.dir) if a.cuts else frames(a.dir, a.scene, a.full))
    f.add_argument("--scene", action="append", help="only this scene id (repeat for several)")
    f.add_argument("--full", action="store_true",
                   help="also write each frame at full resolution as frames/<id>/NN.png")
    f.add_argument("--cuts", action="store_true",
                   help="instead, frames/cuts.png: each scene's last frame beside the next "
                        "one's first, the most different cuts printed")
    c = add("check", "list static scenes, play counts and the total duration",
            lambda a: check(a.dir, a.scene))
    c.add_argument("--scene", action="append", help="only this scene id (repeat for several)")
    add("build", "run tts, render, assemble and frames", lambda a: build(a.dir))
    kitdoc.register(steps)
    register_voice_test(steps)
