"""Scene rendering with manim."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from forge.video.spec import VideoScene, VideoSpec, load_spec
from forge.video.util import _fresh, _partial, _read_durations, _run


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
