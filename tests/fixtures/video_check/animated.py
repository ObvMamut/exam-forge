"""An animated scene file: each scene moves something in a different way."""

from manim import *

import forge.video.kit as kit
from forge.video.kit.regression import FitLine
from forge.video.scene_base import Lesson
from forge.video.style import tex


def sliding_dot(axes, tracker):
    return always_redraw(lambda: Dot(axes.c2p(tracker.get_value(), 0)))


class Morph(Lesson):
    def construct(self):
        a = tex("a + b")
        b = tex("b + a")
        self.play(Write(a))
        self.beat(1, TransformMatchingTex(a, b))
        self.finish()


class Slide(Lesson):
    def construct(self):
        axes = Axes()
        t = ValueTracker(0)
        self.add(axes, sliding_dot(axes, t))
        self.play(t.animate.set_value(3))
        self.finish()


class Zoom(Lesson):
    def construct(self):
        self.play(self.camera.frame.animate.scale(0.5))
        self.finish()


class Fit(Lesson):
    def construct(self):
        line = FitLine([1, 2], [2, 4])
        self.play(line.to_least_squares())
        self.play(kit.data.Histogram([1, 2, 2]).grow())
        self.finish()


class Base(Lesson):
    def spin(self, m):
        m.add_updater(lambda m, dt: m.rotate(dt))


class Spin(Base):
    def construct(self):
        s = Square()
        self.spin(s)
        self.add(s)
        self.wait(1)
        self.finish()
