"""Base class for narrated manim scenes.

The pipeline renders every scene with ``FORGE_SCENE_DURATION`` set to the length
of its narration audio. A scene calls ``self.finish()`` at the end of
``construct`` to hold the last frame until that budget is spent.
"""

from __future__ import annotations

import os

from manim import Scene


class NarratedScene(Scene):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.budget = float(os.environ.get("FORGE_SCENE_DURATION", "0") or 0)

    def finish(self) -> None:
        """Hold the final frame until the scene lasts as long as its budget."""
        remaining = max(0.0, self.budget - self.renderer.time)
        # manim cannot wait for less than one frame.
        if remaining >= 1 / self.camera.frame_rate:
            self.wait(remaining)
