"""Muxing, concatenation, loudness, subtitles and chapter markers."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from forge.video.engines import engine_info
from forge.video.spec import SceneTiming, VideoSpec, load_spec, read_timings
from forge.video.util import _ffmpeg, _fresh, _partial, _probe, _write_if_changed
from forge.video.voices import voice_credit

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


# forge's block in CREDITS.txt: assemble replaces, adds or removes these lines only.
CREDITS_BEGIN = "# forge: voice and engine"
CREDITS_END = "# forge: end"


def credits_block(spec: VideoSpec) -> str | None:
    """forge's block of ``CREDITS.txt``: the credit lines the voice and the engine's weights
    ask for, and the engine with its licences; None when neither asks for one."""
    engine = engine_info(spec.engine)
    lines = [line for line in (voice_credit(spec.engine, spec.voice), engine.credit) if line]
    if not lines:
        return None
    if not engine.credit:
        lines.append(f"Speech synthesis: {spec.engine} (code {engine.code_licence}; weights "
                     f"{engine.weights_licence}).")
    return "\n".join([CREDITS_BEGIN, *lines, CREDITS_END]) + "\n"


def _marks(line: str, marker: str) -> bool:
    """Whether ``line`` is the delimiter ``marker``, whatever its line ending, trailing
    whitespace or leading byte-order mark."""
    return line.lstrip("\ufeff").rstrip() == marker


def merge_credits(text: str | None, block: str | None) -> str | None:
    """``CREDITS.txt`` as ``text`` with forge's block replaced by ``block``, added at the end
    or (``block`` None) taken out. Every other line stays as it was, and the file keeps its
    line endings and whether it ends with one. None: no file is needed."""
    original, text = text, text or ""
    eol = "\r\n" if "\r\n" in text else "\n"
    new = None if block is None else block.replace("\n", eol)
    lines = text.splitlines(keepends=True)
    begin = next((i for i, line in enumerate(lines) if _marks(line, CREDITS_BEGIN)), None)
    if begin is None:
        if new is None:
            return original
        if not text:
            return new
        if text.endswith(eol):
            return text + eol + new  # after a blank line
        return text + eol + eol + new.removesuffix(eol)  # still without a final line ending
    end = next((i for i in range(begin + 1, len(lines)) if _marks(lines[i], CREDITS_END)), None)
    if end is None:
        raise SystemExit(f"CREDITS.txt: the line {CREDITS_BEGIN!r} has no {CREDITS_END!r} "
                         f"line after it, so forge cannot tell where its block ends: add a "
                         f"{CREDITS_END!r} line after forge's lines")
    before, after = "".join(lines[:begin]), "".join(lines[end + 1:])
    bom = "\ufeff" if lines[begin].startswith("\ufeff") else ""
    ended = lines[end].endswith(("\n", "\r"))
    if new is not None:
        return before + bom + (new if ended or after else new.removesuffix(eol)) + after
    if after:
        if (not before or before.endswith(eol + eol)) and after.startswith(eol):
            after = after[len(eol):]  # one blank line between the user's lines, not two
    else:
        before = before.removesuffix(eol) if before.endswith(eol + eol) else before
        if not ended:
            before = before.removesuffix(eol)  # the file ended without a line ending
    rest = bom + before + after
    return rest if rest.lstrip("\ufeff").strip() else None


def _read_exactly(path: Path) -> str | None:
    """``path``'s text with its line endings as they are; None when there is no file."""
    if not path.exists():
        return None
    with path.open(encoding="utf-8", newline="") as f:
        return f.read()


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
    credits_file = project / "CREDITS.txt"
    old = _read_exactly(credits_file)
    credits = merge_credits(old, credits_block(spec))
    if credits is None:
        if old is not None:
            credits_file.unlink()  # it held forge's block alone
    elif credits != old:
        with credits_file.open("w", encoding="utf-8", newline="") as f:
            f.write(credits)
    return 0
