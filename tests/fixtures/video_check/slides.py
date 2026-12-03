"""A slide-style scene file: every scene only writes and fades text."""

from manim import *

from forge.video.scene_base import Lesson
from forge.video.style import text


def bullet(s):
    return text(s).to_edge(LEFT)


class Intro(Lesson):
    def construct(self):
        title = text("Estimation")
        self.beat(1, Write(title))
        self.at(1)
        self.play(FadeIn(bullet("Un estimateur")))
        self.play(FadeOut(title))
        self.finish()


class Summary(Lesson):
    def construct(self):
        self.play(Write(text("Bilan")))
        self.finish()
