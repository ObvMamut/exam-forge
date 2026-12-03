"""Muxing, concatenation and subtitles."""

from __future__ import annotations

from pathlib import Path

from forge.video.spec import load_spec, split_sentences
from forge.video.util import _ffmpeg, _fresh, _partial, _probe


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
