"""A contact sheet per rendered scene: one tile per sentence of its narration.

``frames/<id>.png`` tiles, left to right and top to bottom, one frame per
sentence: the frame one frame before the next sentence starts (what the viewer
sees as the sentence closes), and for the last sentence the scene's last frame.
With ``full`` each tile is also written at full resolution as
``frames/<id>/NN.png``, NN the sentence's index from 00, as ``Lesson`` cues count.

``cuts`` looks at the cuts instead: ``frames/cuts.png`` shows, for each pair of
consecutive scenes, the last frame of the first beside the first frame of the
second, with their difference, and the cuts that differ most are printed. A
scene that continues the previous picture should score about 0; one that starts
a new picture is meant to differ, which only the storyboard knows.
"""

from __future__ import annotations

import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from forge.video.render import scenes_timed
from forge.video.spec import SceneTiming, load_spec, pick_scenes, read_timings
from forge.video.util import _ffmpeg, _fresh, _partial, _probe

COLUMNS = 3
TILE_WIDTH = 960
GAP = 4  # px of grey between tiles
CUT_TILE = 480  # px wide, each frame of a cut
CUT_LABEL = 30  # px high, the line above each cut
# Grey levels (0-255) by which a thumbnail pixel must change to count as
# changed: video compression moves an unchanged pixel by up to about 15.
CUT_LEVEL = 32
# Share of pixels changed above which a cut is printed: a picture continued
# exactly scores 0, a label that vanishes or a block that moves a few
# thousandths, a new picture far more.
CUT_THRESHOLD = 0.001


def _frame_rate(video: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=r_frame_rate", "-of", "csv=p=0", str(video)],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    num, _, den = out.partition("/")
    return float(num) / float(den or 1)


def frame_times(timing: SceneTiming, length: float, fps: float) -> list[float]:
    """Times of the tiles' frames, one per sentence.

    Sentence k's frame is the one at ``sentences[k + 1].start`` minus one
    frame; the last sentence's is the render's last frame. Clamped to the
    render's ``length``, which can be shorter than the narration.
    """
    last = max(0, round(length * fps) - 1)
    frames = [
        min(last, max(0, math.floor(s.start * fps - 1 + 1e-6))) for s in timing.sentences[1:]
    ]
    return [i / fps for i in [*frames, last]]


def _grab(video: Path, t: float, fps: float, png: Path) -> None:
    """Write the frame of ``video`` at ``t`` to ``png``."""
    # ffmpeg returns the first frame at or after the seek time: half a frame
    # early lands on the frame at ``t``.
    _ffmpeg("-ss", f"{max(0.0, t - 0.5 / fps):.6f}", "-i", str(video), "-frames:v", "1", str(png))


def _thumbnail(png: Path) -> bytes:
    """``png`` as 320 x 180 grey levels, one byte each."""
    return subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", str(png), "-vf", "scale=320:180",
         "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        check=True, capture_output=True,
    ).stdout


def cut_score(a: bytes, b: bytes) -> float:
    """The share of two thumbnails' pixels whose grey level differs by more than
    ``CUT_LEVEL``: 0 for the same picture, 1 when every pixel changed."""
    return sum(abs(x - y) > CUT_LEVEL for x, y in zip(a, b)) / len(a)


def cuts(project: Path) -> int:
    """Write ``frames/cuts.png`` (each cut: the last frame before it beside the first
    after it, with their difference) and print the cuts above ``CUT_THRESHOLD``,
    most different first."""
    from PIL import Image, ImageDraw, ImageFont

    project = project.resolve()
    spec = load_spec(project)
    videos = {s.id: project / "render" / f"{s.id}.mp4" for s in spec.scenes}
    for s in spec.scenes:
        if not videos[s.id].exists():
            print(f"{s.id}: not rendered, its cuts are left out")
    pairs = [(a.id, b.id) for a, b in zip(spec.scenes, spec.scenes[1:])
             if videos[a.id].exists() and videos[b.id].exists()]
    if not pairs:
        print("no two consecutive scenes rendered: no cut to look at", file=sys.stderr)
        return 1
    out_dir = project / "frames"
    out_dir.mkdir(exist_ok=True)
    sheet = out_dir / "cuts.png"
    scores = []
    font = ImageFont.load_default(size=18)
    with tempfile.TemporaryDirectory() as tmp:
        ends, starts = {}, {}
        for a, b in pairs:
            if a not in ends:
                fps = _frame_rate(videos[a])
                ends[a] = Path(tmp) / f"{a}.end.png"
                _grab(videos[a], max(0, round(_probe(videos[a]) * fps) - 1) / fps, fps, ends[a])
            if b not in starts:
                starts[b] = Path(tmp) / f"{b}.start.png"
                _grab(videos[b], 0.0, _frame_rate(videos[b]), starts[b])
            scores.append(cut_score(_thumbnail(ends[a]), _thumbnail(starts[b])))
        tiles = [(Image.open(ends[a]).convert("RGB"), Image.open(starts[b]).convert("RGB"))
                 for a, b in pairs]
        tile_h = round(CUT_TILE * tiles[0][0].height / tiles[0][0].width)
        row_h = CUT_LABEL + tile_h
        page = Image.new("RGB", (2 * CUT_TILE + GAP, len(pairs) * (row_h + GAP) - GAP),
                         (128, 128, 128))
        draw = ImageDraw.Draw(page)
        for i, ((a, b), score, (end, start)) in enumerate(zip(pairs, scores, tiles)):
            y = i * (row_h + GAP)
            draw.rectangle([0, y, page.width, y + CUT_LABEL - 1], fill=(0, 0, 0))
            draw.text((8, y + 5), f"{a} -> {b}    {score:.4f}", font=font,
                      fill=(255, 200, 80) if score > CUT_THRESHOLD else (200, 200, 200))
            page.paste(end.resize((CUT_TILE, tile_h)), (0, y + CUT_LABEL))
            page.paste(start.resize((CUT_TILE, tile_h)), (CUT_TILE + GAP, y + CUT_LABEL))
        part = _partial(sheet)
        page.save(part, format="PNG")
        part.replace(sheet)
    ranked = sorted(zip(scores, pairs), reverse=True)
    for score, (a, b) in ranked:
        if score > CUT_THRESHOLD:
            print(f"{score:.4f}  {a} -> {b}")
    above = sum(score > CUT_THRESHOLD for score in scores)
    print(f"{above} of {len(pairs)} cuts differ by more than {CUT_THRESHOLD:g}: look at {sheet}")
    return 0


def contact_sheet(video: Path, times: list[float], out: Path, full: Path | None = None,
                  fps: float | None = None) -> None:
    """Tile the frames of ``video`` at ``times`` into ``out`` (PNG), ``TILE_WIDTH`` wide
    and at most ``COLUMNS`` to a row; with ``full``, also write each frame at full
    resolution as ``full/NN.png``. ``fps``: the video's frame rate, if already known."""
    fps = fps or _frame_rate(video)
    columns = min(COLUMNS, len(times))
    rows = math.ceil(len(times) / columns)
    with tempfile.TemporaryDirectory() as tmp:
        grabbed = [Path(tmp) / f"{i:03d}.png" for i in range(len(times))]
        for t, png in zip(times, grabbed):
            _grab(video, t, fps, png)
        part = _partial(out)
        _ffmpeg("-framerate", "1", "-i", str(Path(tmp) / "%03d.png"),
                "-vf", f"scale={TILE_WIDTH}:-2,tile={columns}x{rows}:padding={GAP}:color=0x808080",
                "-frames:v", "1", str(part))
        part.replace(out)
        if full is not None:
            full.mkdir(parents=True, exist_ok=True)
            for old in full.glob("*.png"):
                old.unlink()
            for i, png in enumerate(grabbed):
                dest = full / f"{i:02d}.png"
                shutil.copyfile(png, _partial(dest))
                _partial(dest).replace(dest)


def frames(project: Path, only: str | list[str] | None = None, full: bool = False) -> int:
    """Write the contact sheet of each rendered scene (or of ``only``) that is older
    than its render; with ``full``, its full-resolution frames too. A sheet rewritten
    without ``full`` deletes the full-resolution frames of the earlier render."""
    project = project.resolve()
    spec = load_spec(project)
    scenes = pick_scenes(spec, only)
    if scenes is None:
        return 1
    timings = scenes_timed(project, scenes, read_timings(project))
    if timings is None:
        return 1
    out_dir = project / "frames"
    out_dir.mkdir(exist_ok=True)
    for scene in scenes:
        video = project / "render" / f"{scene.id}.mp4"
        if not video.exists():
            print(f"{video} missing: run `forge video render {project}`", file=sys.stderr)
            return 1
        sheet = out_dir / f"{scene.id}.png"
        timing = timings[scene.id]
        tiles = max(1, len(timing.sentences))
        full_dir = out_dir / scene.id if full else None
        stale = not _fresh(sheet, video) or (
            full_dir is not None
            and not all(_fresh(full_dir / f"{i:02d}.png", video) for i in range(tiles))
        )
        if stale:
            fps = _frame_rate(video)
            contact_sheet(video, frame_times(timing, _probe(video), fps), sheet, full_dir, fps)
            if full_dir is None and (out_dir / scene.id).is_dir():
                # Frames of the earlier render: they would no longer match the sheet.
                for old in (out_dir / scene.id).glob("*.png"):
                    old.unlink()
                if not any((out_dir / scene.id).iterdir()):
                    (out_dir / scene.id).rmdir()
    return 0
