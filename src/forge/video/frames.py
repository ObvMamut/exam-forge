"""A contact sheet per rendered scene: the frame that ends each sentence, then the last.

``frames/<id>.png`` tiles, left to right and top to bottom, the frame 0.1 s
before each sentence of the narration ends (what the viewer sees as the
sentence closes) and the scene's last frame.
"""

from __future__ import annotations

import math
import tempfile
from pathlib import Path

from forge.video.render import scenes_timed
from forge.video.spec import SceneTiming, load_spec, read_timings
from forge.video.util import _ffmpeg, _fresh, _partial, _probe

COLUMNS = 4
TILE_WIDTH = 640
GAP = 4  # px of grey between tiles
_BEFORE_END = 0.1


def frame_times(timing: SceneTiming, length: float) -> list[float]:
    """Seek times: 0.1 s before each sentence end, then the last frame.

    Clamped to the render's ``length``, which can be shorter than the narration.
    """
    last = max(0.0, length - _BEFORE_END)
    return [min(max(0.0, s.end - _BEFORE_END), last) for s in timing.sentences] + [last]


def contact_sheet(video: Path, times: list[float], out: Path) -> None:
    """Tile the frames of ``video`` at ``times`` into ``out`` (PNG)."""
    columns = min(COLUMNS, len(times))
    rows = math.ceil(len(times) / columns)
    with tempfile.TemporaryDirectory() as tmp:
        for i, t in enumerate(times):
            _ffmpeg("-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
                    "-vf", f"scale={TILE_WIDTH}:-2", str(Path(tmp) / f"{i:03d}.png"))
        part = _partial(out)
        _ffmpeg("-framerate", "1", "-i", str(Path(tmp) / "%03d.png"),
                "-vf", f"tile={columns}x{rows}:padding={GAP}:color=0x808080",
                "-frames:v", "1", str(part))
        part.replace(out)


def frames(project: Path) -> int:
    project = project.resolve()
    spec = load_spec(project)
    timings = scenes_timed(project, spec.scenes, read_timings(project))
    if timings is None:
        return 1
    out_dir = project / "frames"
    out_dir.mkdir(exist_ok=True)
    for scene in spec.scenes:
        video = project / "render" / f"{scene.id}.mp4"
        sheet = out_dir / f"{scene.id}.png"
        if not _fresh(sheet, video):
            contact_sheet(video, frame_times(timings[scene.id], _probe(video)), sheet)
    return 0
