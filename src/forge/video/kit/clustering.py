"""k-means on points of the plane, one assignment or update step at a time."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from manim import (
    DL, DR, UL, UR, Animation, AnimationGroup, Create, Dot, Line, ShowPassingFlash,
    UpdateFromAlphaFunc, VGroup,
)

from forge.video.kit.data import _axes, _digits, _group_colours, _readout
from forge.video.style import ROLES

__all__ = ["KMeans"]


def _nearest(points: np.ndarray, centres: np.ndarray) -> np.ndarray:
    return np.argmin(((points[:, None, :] - centres[None, :, :]) ** 2).sum(-1), axis=1)


def _means(points: np.ndarray, labels: np.ndarray, centres: np.ndarray) -> np.ndarray:
    """Group means; a group left empty keeps its centre."""
    return np.array([
        points[labels == j].mean(axis=0) if np.any(labels == j) else centres[j]
        for j in range(len(centres))
    ])


class KMeans(VGroup):
    r"""Points of the plane and k centres, run through Lloyd's k-means step by step.

    The points start in the ``data`` colour. ``assign()`` gives each point
    the colour of its nearest centre while a line flashes from the centre to
    it; ``move()`` slides each centre to the mean of its group and leaves a
    muted trail. The plot has the same scale on both axes, so that "nearest"
    looks nearest; there are no visible axes.

    Arguments: ``points`` (n x 2), ``k`` (1 to 5 groups, coloured ``class0``,
    ``class1``, then ``class2``.. when the course defines them), ``init`` (k x 2
    starting centres; by default k distinct points drawn with ``seed``),
    ``seed=0``, ``width=9``, ``height=4.5``.

    Attributes: ``axes`` (invisible, for ``c2p``), ``dots``, ``markers`` (the
    centres), ``trails``, ``colours`` (of the groups), ``centers`` (k x 2), ``labels`` (group of each
    point, None before the first ``assign``), ``converged`` (True when another
    ``assign`` and ``move`` would change nothing).

    Methods: ``assign()`` and ``move()`` return the animation of the step and
    update the state; ``wss(label="W")`` returns a readout mobject of the
    within-group sum of squares, following the centres as they move and the
    groups once an assignment has played.

    Usage, inside a ``Lesson``::

        km = KMeans(points, 3, seed=1); self.add(km, km.wss().to_corner(UR))
        while not km.converged:
            self.play(km.assign()); self.play(km.move())
    """

    def __init__(
        self, points: Sequence[Sequence[float]], k: int, init: Sequence[Sequence[float]] | None = None,
        *, seed: int = 0, width: float = 9.0, height: float = 4.5,
    ):
        super().__init__()
        self.points = np.asarray(points, dtype=float)
        if self.points.ndim != 2 or self.points.shape[1] != 2 or len(self.points) < k:
            raise ValueError(f"points must be n x 2 with n >= k = {k}")
        self.colours = _group_colours(k)
        if init is None:
            init = self.points[np.random.default_rng(seed).choice(len(self.points), k, replace=False)]
        self.centers = np.asarray(init, dtype=float).copy()
        if self.centers.shape != (k, 2):
            raise ValueError(f"init must be {k} x 2")
        self.labels: np.ndarray | None = None
        self._shown_labels: np.ndarray | None = None

        everything = np.vstack([self.points, self.centers])
        lo, hi = everything.min(axis=0), everything.max(axis=0)
        pad = 0.06 * max(hi - lo)
        lo, hi = lo - pad, hi + pad
        unit = min(width / (hi[0] - lo[0]), height / (hi[1] - lo[1]))
        self.axes = _axes(
            [lo[0], hi[0], hi[0] - lo[0]], [lo[1], hi[1], hi[1] - lo[1]],
            (hi[0] - lo[0]) * unit, (hi[1] - lo[1]) * unit, numbers=False,
        ).set_stroke(opacity=0)
        self.dots = VGroup(*(
            Dot(self.axes.c2p(*p), radius=0.07, color=ROLES["data"]) for p in self.points
        ))
        self.markers = VGroup(*(
            self._marker(c, colour) for c, colour in zip(self.centers, self.colours)
        ))
        self.trails = VGroup()
        self.add(self.axes, self.trails, self.dots, self.markers)

    def _marker(self, centre: np.ndarray, colour: str) -> VGroup:
        """A cross, read as "centre" against the round dots."""
        r = 0.17
        return VGroup(
            Line(r * DL, r * UR), Line(r * UL, r * DR),
        ).set_stroke(colour, width=8).set_color(colour).move_to(self.axes.c2p(*centre))

    @property
    def converged(self) -> bool:
        if self.labels is None:
            return False
        return bool(
            (_nearest(self.points, self.centers) == self.labels).all()
            and np.allclose(_means(self.points, self.labels, self.centers), self.centers)
        )

    def assign(self) -> Animation:
        labels = _nearest(self.points, self.centers)
        self.labels = labels

        def show(_, alpha: float) -> None:
            if alpha >= 1:
                self._shown_labels = labels

        flashes, recolour = [], []
        for dot, j in zip(self.dots, labels):
            colour = self.colours[j]
            line = Line(self.markers[j].get_center(), dot.get_center(), color=colour, stroke_width=2.5)
            flashes.append(ShowPassingFlash(line, time_width=0.6))
            recolour.append(dot.animate.set_color(colour))
        return AnimationGroup(*flashes, *recolour, UpdateFromAlphaFunc(self.markers, show))

    def move(self) -> Animation:
        if self.labels is None:
            raise RuntimeError("assign() the points before moving the centres")
        new = _means(self.points, self.labels, self.centers)
        anims = []
        for marker, c in zip(self.markers, new):
            target = self.axes.c2p(*c)
            if np.linalg.norm(target - marker.get_center()) > 1e-6:
                trail = Line(marker.get_center(), target, color=ROLES["muted"], stroke_width=2)
                self.trails.add(trail)
                anims.append(Create(trail))
            anims.append(marker.animate.move_to(target))
        self.centers = new
        return AnimationGroup(*anims)

    def _wss(self) -> float:
        """Within-group sum of squares for the centres where they are drawn."""
        centres = np.array([self.axes.p2c(m.get_center()) for m in self.markers])
        labels = self._shown_labels
        if labels is None:  # before the first assignment: each point with its nearest centre
            labels = _nearest(self.points, centres)
        return float(((self.points - centres[labels]) ** 2).sum())

    def wss(self, label: str = "W") -> VGroup:
        return _readout(label, self._wss, _digits(self._wss() / 4), ROLES["error"])
