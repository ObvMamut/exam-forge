"""A contact sheet per rendered scene: one tile per sentence of its narration.

``frames/<id>.png`` tiles, left to right and top to bottom, one frame per
sentence: the frame one frame before the next sentence starts (what the viewer
sees as the sentence closes), and for the last sentence the scene's last frame.
With ``full`` each tile is also written at full resolution as
``frames/<id>/NN.png``, NN the sentence's index from 00, as ``Lesson`` cues count.
"""

from __future__ import annotations

import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from forge.video.render import scenes_timed
from forge.video.spec import SceneTiming, load_spec, read_timings
from forge.video.util import _ffmpeg, _fresh, _partial, _probe

COLUMNS = 3
TILE_WIDTH = 960
GAP = 4  # px of grey between tiles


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
            # ffmpeg returns the first frame at or after the seek time: half a
            # frame early lands on the frame at ``t``.
            _ffmpeg("-ss", f"{max(0.0, t - 0.5 / fps):.6f}", "-i", str(video),
                    "-frames:v", "1", str(png))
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


def frames(project: Path, only: str | None = None, full: bool = False) -> int:
    """Write the contact sheet of each rendered scene (or of ``only``) that is older
    than its render; with ``full``, its full-resolution frames too. A sheet rewritten
    without ``full`` deletes the full-resolution frames of the earlier render."""
    project = project.resolve()
    spec = load_spec(project)
    scenes = [s for s in spec.scenes if only in (None, s.id)]
    if only and not scenes:
        print(f"no scene {only!r} in video.yaml", file=sys.stderr)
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
