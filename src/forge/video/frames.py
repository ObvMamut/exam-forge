"""Mid and end stills of every rendered scene."""

from __future__ import annotations

from pathlib import Path

from forge.video.spec import load_spec
from forge.video.util import _ffmpeg, _fresh, _partial, _probe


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
