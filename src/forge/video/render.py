"""Scene rendering with manim, several scenes at a time.

A scene's render is ``render/<id>.mp4``; ``render/<id>.json`` holds the
quality, the scene timing, the file and the shared modules it was rendered
with. A scene is rendered again when its file (``scenes.py``, or the scene's
``file`` in ``video.yaml``) or the course's ``video_style.yaml`` is newer than
its render, or when its timing, the quality or its file changed, so a
narration edit re-renders only the scenes it touches, and an edit to one file
only that file's scenes. Every other ``.py`` file of the project folder
(``common.py``) is a module the scene files share: one edited, added or gone
renders every scene again. ``force`` renders regardless.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from pydantic import BaseModel, ValidationError

from forge.video.spec import (
    SceneTiming, Timings, VideoScene, VideoSpec, load_spec, pick_scenes, read_timings,
)
from forge.video.util import _fresh, _partial

# Lines a Lesson prints to stderr at the end of a scene (see scene_base); old
# template scenes print LAYOUT lines to stdout.
_FINDING = re.compile(r"^(LAYOUT|LATE|WORDS) ")
# Lines of manim's output shown when a scene fails.
_TAIL = 25


class RenderFailed(Exception):
    """manim failed on one scene; ``detail`` is the end of its output."""

    def __init__(self, scene_id: str, detail: str):
        super().__init__(scene_id, detail)
        self.scene_id = scene_id
        self.detail = detail

    def __str__(self) -> str:
        return f"{self.scene_id}: {self.detail}"


def default_jobs() -> int:
    """Half the CPUs (manim and ffmpeg each use more than one), at most 8."""
    return max(1, min(8, (os.cpu_count() or 1) // 2))


def scenes_timed(
    project: Path, scenes: list[VideoScene], timings: Timings
) -> dict[str, SceneTiming] | None:
    """Each scene's timing; None, after naming the tts step, when one has none."""
    untimed = [s.id for s in scenes if s.id not in timings.scenes]
    if untimed:
        print(f"no timing for {', '.join(untimed)} in timings.json: "
              f"run `forge video tts {project}`", file=sys.stderr)
        return None
    return {s.id: timings.scenes[s.id] for s in scenes}


class RenderRecord(BaseModel):
    """What a render was made with: ``render/<id>.json``."""

    quality: str
    timing: SceneTiming
    file: str  # the scene's file: moved to another one, it renders again
    shared: dict[str, str]  # the shared modules, as shared_modules() gives them


def shared_modules(project: Path, spec: VideoSpec) -> dict[str, str]:
    """The modules the scene files share: every ``.py`` file of the project folder
    that no scene names as its ``file`` (``common.py``), with a hash of its bytes."""
    files = {s.file for s in spec.scenes}
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(project.glob("*.py")) if p.is_file() and p.name not in files}


def _recorded(project: Path, timing: SceneTiming, file: str, shared: dict[str, str]) -> SceneTiming:
    """``timing`` as a render record keeps it: without the word times unless the scene's
    file or a shared module cues on a word (``word=``), so that timing the words
    renders again only the scenes that can use them."""
    sources = [project / file, *(project / name for name in shared)]
    if any(p.exists() and "word=" in p.read_text(encoding="utf-8") for p in sources):
        return timing
    return timing.model_copy(update={"sentences": [
        s.model_copy(update={"words": None}) for s in timing.sentences]})


def is_stale(project: Path, scene_id: str, timing: SceneTiming, quality: str,
             file: str = "scenes.py", shared: dict[str, str] | None = None) -> bool:
    """Whether scene ``scene_id``, defined in ``file``, needs rendering again; ``shared``
    is ``shared_modules()`` of the project now."""
    render_dir = project / "render"
    out = render_dir / f"{scene_id}.mp4"
    dump = render_dir / f"{scene_id}.json"
    if not dump.exists():
        return True
    if not _fresh(out, project / file, project.resolve().parent / "video_style.yaml"):
        return True
    try:
        record = RenderRecord.model_validate_json(dump.read_text(encoding="utf-8"))
    except ValidationError:  # from before the quality, the file or the shared modules were kept
        return True
    shared = shared or {}
    return record != RenderRecord(quality=quality, timing=_recorded(project, timing, file, shared),
                                  file=file, shared=shared)


def render_scene(
    project: Path, spec: VideoSpec, scene: VideoScene, timing: SceneTiming
) -> list[str]:
    """Render one scene into ``render/<id>.mp4`` (always); return its findings.

    Each scene gets its own media directory: manim processes sharing one
    corrupt each other's LaTeX files.
    """
    project = project.resolve()  # manim runs with cwd=project
    media = project / "render" / "_media" / scene.id
    shared = shared_modules(project, spec)  # as they are when manim reads them
    env = {**os.environ, "FORGE_SCENE_ID": scene.id}
    proc = subprocess.run(
        [sys.executable, "-m", "manim", f"-q{spec.quality}", "--disable_caching",
         "--progress_bar", "none", "--media_dir", str(media), "-o", scene.id,
         scene.file, scene.cls],
        cwd=project, env=env, capture_output=True, text=True,
    )
    if proc.returncode != 0:
        lines = (proc.stderr.strip() or proc.stdout.strip()).splitlines()
        raise RenderFailed(scene.id, "\n".join(lines[-_TAIL:]))
    # manim writes under videos/<file stem>/<quality>/: the scene's own file only, not a
    # video of the same id left by an earlier file.
    produced = list(media.glob(f"videos/{Path(scene.file).stem}/*/{scene.id}.mp4"))
    if not produced:
        raise RenderFailed(scene.id, f"manim produced no {scene.id}.mp4 under {media}")
    # Several quality dirs can coexist; take the newest.
    newest = max(produced, key=lambda p: p.stat().st_mtime_ns)
    dest = project / "render" / f"{scene.id}.mp4"
    tmp = _partial(dest)
    shutil.copyfile(newest, tmp)
    tmp.replace(dest)
    # Written last: a run killed before this point leaves the scene stale.
    dump = project / "render" / f"{scene.id}.json"
    tmp = _partial(dump)
    tmp.write_text(RenderRecord(quality=spec.quality, timing=_recorded(project, timing, scene.file, shared),
                                file=scene.file, shared=shared).model_dump_json(), encoding="utf-8")
    tmp.replace(dump)
    output = proc.stdout.splitlines() + proc.stderr.splitlines()
    return [line for line in output if _FINDING.match(line)]


def render(
    project: Path, only: str | list[str] | None = None, jobs: int | None = None,
    force: bool = False,
) -> int:
    """Render the stale scenes (with ``force``, every scene), ``jobs`` at a time; 1 when
    any scene failed.

    Layout and timing findings are printed under each scene; they are for the
    author and do not fail the step.
    """
    project = project.resolve()
    spec = load_spec(project)
    scenes = pick_scenes(spec, only)
    if scenes is None:
        return 1
    timed = scenes_timed(project, scenes, read_timings(project))
    if timed is None:
        return 1
    shared = shared_modules(project, spec)
    stale = [s for s in scenes
             if force or is_stale(project, s.id, timed[s.id], spec.quality, s.file, shared)]
    if not stale:
        return 0
    missing = {}
    for s in stale:
        if not (project / s.file).exists():
            missing.setdefault(s.file, []).append(s.id)
    for file, ids in missing.items():
        print(f"no {file} in {project} (scene{'s' * (len(ids) > 1)} {', '.join(ids)}): "
              f"write the scenes before rendering them", file=sys.stderr)
    if missing:
        return 1
    (project / "render").mkdir(exist_ok=True)
    failed: list[str] = []
    with ProcessPoolExecutor(max_workers=min(jobs or default_jobs(), len(stale))) as pool:
        futures = {
            pool.submit(render_scene, project, spec, s, timed[s.id]): s.id
            for s in stale
        }
        for future in as_completed(futures):
            scene_id = futures[future]
            try:
                findings = future.result()
            except RenderFailed as e:
                failed.append(scene_id)
                print(f"render: {scene_id} FAILED\n{e.detail}", file=sys.stderr, flush=True)
                continue
            print("\n".join([f"render: {scene_id}", *(f"  {f}" for f in findings)]), flush=True)
    if failed:
        print(f"render: {len(failed)} scene(s) failed: {', '.join(failed)}", file=sys.stderr)
        return 1
    return 0
