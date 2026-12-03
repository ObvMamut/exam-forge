"""Muxing, concatenation, loudness, subtitles and chapter markers."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from forge.video.engines import engine_info
from forge.video.spec import SceneTiming, VideoSpec, load_spec, read_timings
from forge.video.util import _ffmpeg, _fresh, _partial, _probe, _write_if_changed
from forge.video.voices import VOICES

# EBU R128 target for spoken content online; applied in two passes.
_LOUDNORM = "loudnorm=I=-16:TP=-1.5:LRA=11"


def _timestamp(seconds: float) -> str:
    ms = round(seconds * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def srt_cues(scenes: list[tuple[SceneTiming, float]]) -> str:
    """SRT text for ``(timing, offset)`` scenes: one cue per sentence, at its measured
    start and end plus the offset of its scene in the lecture."""
    cues = [
        (offset + s.start, offset + s.end, s.text)
        for timing, offset in scenes
        for s in timing.sentences
    ]
    return "".join(
        f"{i}\n{_timestamp(a)} --> {_timestamp(b)}\n{text}\n\n"
        for i, (a, b, text) in enumerate(cues, 1)
    )


def _escape(value: str) -> str:
    """Escape an FFMETADATA1 value: = ; # \\ and newlines take a backslash."""
    out = value.replace("\\", "\\\\")
    for c in "=;#\n":
        out = out.replace(c, "\\" + c)
    return out


def chapter_metadata(chapters: list[tuple[str, float, float]]) -> str:
    """An ffmpeg FFMETADATA1 file with one chapter per ``(title, start, end)`` in seconds."""
    return ";FFMETADATA1\n" + "".join(
        f"\n[CHAPTER]\nTIMEBASE=1/1000\nSTART={round(start * 1000)}\n"
        f"END={round(end * 1000)}\ntitle={_escape(title)}\n"
        for title, start, end in chapters
    )


def _chapters(spec: VideoSpec, offsets: list[float], total: float) -> list[tuple[str, float, float]]:
    """A chapter starts at each scene with a ``chapter`` key and runs to the next one."""
    starts = [(scene.chapter, offset) for scene, offset in zip(spec.scenes, offsets) if scene.chapter]
    ends = [start for _, start in starts[1:]] + [total]
    return [(title, start, end) for (title, start), end in zip(starts, ends)]


_GENERATED_CREDITS = "\nSpeech synthesis: "  # in every CREDITS.txt that assemble writes


def credits_text(spec: VideoSpec) -> str | None:
    """``CREDITS.txt``: the voice's credit line, its licence, and the engine with its
    weights' licence; None when the voice asks for no credit."""
    voice = VOICES.get(spec.voice)
    if voice is None or not voice.credit:
        return None
    return (
        f"{voice.credit}\n"
        f"Voice licence: {voice.licence}\n"
        f"Speech synthesis: {spec.engine} ({engine_info(spec.engine).licence})\n"
    )


def _loudness(path: Path) -> dict[str, str]:
    """First loudnorm pass: the measured loudness of ``path``'s audio."""
    err = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-i", str(path), "-map", "0:a",
         "-af", f"{_LOUDNORM}:print_format=json", "-f", "null", "-"],
        check=True, capture_output=True, text=True,
    ).stderr
    return json.loads(err[err.rindex("{"): err.rindex("}") + 1])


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
        "-ar", "48000", "-ac", "1", str(tmp),
    )
    tmp.replace(out)
    return length


def assemble(project: Path) -> int:
    project = project.resolve()
    spec = load_spec(project)
    timings = read_timings(project)
    missing = [s.id for s in spec.scenes if s.id not in timings.scenes]
    if missing:
        raise SystemExit(
            f"timings.json has no {', '.join(missing)}: run `forge video tts {project}` first"
        )
    build = project / "build"
    build.mkdir(exist_ok=True)
    lengths: list[float] = []
    parts: list[Path] = []
    for scene in spec.scenes:
        video = project / "render" / f"{scene.id}.mp4"
        audio = project / "audio" / f"{scene.id}.wav"
        part = build / f"{scene.id}.mp4"
        if not _fresh(part, video, audio):
            print(f"assemble: {scene.id}")
            _mux_scene(video, audio, part)
        lengths.append(_probe(part))
        parts.append(part)
    offsets = [sum(lengths[:i]) for i in range(len(lengths))]
    chapters = build / "chapters.txt"
    _write_if_changed(chapters, chapter_metadata(_chapters(spec, offsets, sum(lengths))))
    lecture = project / "lecture.mp4"
    if not _fresh(lecture, *parts, chapters):
        listing = build / "concat.txt"
        listing.write_text(
            "".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8"
        )
        joined = build / "concat.mp4"
        _ffmpeg("-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(joined))
        m = _loudness(joined)
        loudnorm = (
            f"{_LOUDNORM}:measured_I={m['input_i']}:measured_TP={m['input_tp']}"
            f":measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}"
            f":offset={m['target_offset']}:linear=true"
        )
        tmp = _partial(lecture)
        _ffmpeg("-i", str(joined), "-i", str(chapters),
                "-map", "0:v", "-map", "0:a", "-map_chapters", "1",
                "-c:v", "copy", "-af", loudnorm, "-c:a", "aac", "-ar", "48000", "-ac", "1",
                str(tmp))
        tmp.replace(lecture)
        joined.unlink()
    _write_if_changed(project / "lecture.srt", srt_cues(
        [(timings.scenes[s.id], offset) for s, offset in zip(spec.scenes, offsets)]
    ))
    credits, credits_file = credits_text(spec), project / "CREDITS.txt"
    if credits is not None:
        _write_if_changed(credits_file, credits)
    elif credits_file.exists() and _GENERATED_CREDITS in credits_file.read_text(encoding="utf-8"):
        credits_file.unlink()  # written for an earlier voice; a file of the user's stays
    return 0
