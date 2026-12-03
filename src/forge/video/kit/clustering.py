"""k-means on points of the plane, one assignment or update step at a time."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from manim import (
    DL, DR, UL, UR, Animation, AnimationGroup, Dot, Line, ShowPassingFlash, UpdateFromAlphaFunc,
    VGroup, VMobject, config,
)

from forge.video.kit.data import _Appear, _axes, _digits, _group_colours, _opacities, _readout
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


def _seen(marker: VGroup) -> float:
    """How much of a centre's cross shows, 0 (hidden) to 1, in the frame drawn."""
    return min(1.0, max(float(m.get_stroke_opacity()) for m in marker.family_members_with_points()))


class _Flash(ShowPassingFlash):
    """A line flashing out of a centre, as much as the centre shows in that frame: none
    out of a hidden centre, coming in with one that fades in during the same beat."""

    def __init__(self, line: Line, marker: VGroup, **kwargs):
        self._marker = marker
        super().__init__(line, **kwargs)

    def interpolate_mobject(self, alpha: float) -> None:
        super().interpolate_mobject(alpha)
        self.mobject.set_stroke(opacity=_seen(self._marker))


def _trail(start: np.ndarray, end: np.ndarray, marker: VGroup) -> Animation:
    """A muted line drawn behind a centre moving from ``start`` to ``end`` (at the
    same pace), fading as the centre arrives and gone after the step; as much as the
    centre shows."""
    line = VMobject(stroke_color=ROLES["muted"], stroke_width=2)
    line.set_points_as_corners([start, start])

    def follow(m: VMobject, a: float) -> None:
        m.set_points_as_corners([start, start + a * (end - start)])
        m.set_stroke(opacity=min(1.0, (1 - a) / 0.35) * _seen(marker))

    return UpdateFromAlphaFunc(line, follow, remover=True)


class KMeans(VGroup):
    r"""Points of the plane and k centres, run through Lloyd's k-means step by step.

    The points start in the ``data`` colour. ``assign()`` gives each point
    the colour of its nearest centre while a line flashes from the centre to
    it; ``move()`` slides each centre to the mean of its group, a muted trail
    following it and fading as it arrives. Centres are crosses, outlined in
    the background colour so that they stand out in their own group. The plot
    has the same scale on both axes, so that "nearest" looks nearest; it fills
    ``width`` x ``height`` as far as that allows, and has no visible axes.

    Arguments: ``points`` (n x 2), ``k`` (1 to 5 groups, coloured ``class0``,
    ``class1``, then ``class2``.. when the course defines them), ``init`` (k x 2
    starting centres; by default k distinct points drawn with ``seed``),
    ``seed=0``, ``width=9``, ``height=6.2``, ``show_centres=True`` (False:
    start without the centres, which still move with the steps, unseen: no
    line flashes from a hidden centre and no trail follows one; the flashes
    and trails show as much as their centre does, frame by frame, so in the
    beat that plays ``reveal_centres()`` they come in with the centres, in
    whichever order the beat lists them).

    Attributes: ``data`` (the points, n x 2), ``axes`` (invisible, for
    ``c2p``), ``dots``, ``markers`` (the centres), ``colours`` (of the
    groups), ``centers`` (k x 2), ``labels`` (group of each point, None before
    the first ``assign``), ``converged`` (True when another ``assign`` and
    ``move`` would change nothing).

    Methods: ``assign()`` and ``move()`` return the animation of the step and
    update the state; ``reveal_centres()`` the animation fading the centres in
    where they are; ``wss(label="W")`` returns a readout mobject of the
    within-group sum of squares, following the centres as they move and the
    groups once an assignment has played.

    Usage, inside a ``Lesson``::

        km = KMeans(points, 3, seed=1); self.add(km, km.wss().to_corner(UR))
        while not km.converged:
            self.play(km.assign()); self.play(km.move())
    """

    def __init__(
        self, points: Sequence[Sequence[float]], k: int, init: Sequence[Sequence[float]] | None = None,
        *, seed: int = 0, width: float = 9.0, height: float = 6.2, show_centres: bool = True,
    ):
        super().__init__()
        # Not "points": a mobject's points are its own array of anchors.
        self.data = np.asarray(points, dtype=float)
        if self.data.ndim != 2 or self.data.shape[1] != 2 or len(self.data) < k:
            raise ValueError(f"points must be n x 2 with n >= k = {k}")
        self.colours = _group_colours(k)
        if init is None:
            init = self.data[np.random.default_rng(seed).choice(len(self.data), k, replace=False)]
        self.centers = np.asarray(init, dtype=float).copy()
        if self.centers.shape != (k, 2):
            raise ValueError(f"init must be {k} x 2")
        self.labels: np.ndarray | None = None
        self._shown_labels: np.ndarray | None = None

        everything = np.vstack([self.data, self.centers])
        lo, hi = everything.min(axis=0), everything.max(axis=0)
        pad = 0.06 * max(hi - lo)
        lo, hi = lo - pad, hi + pad
        unit = min(width / (hi[0] - lo[0]), height / (hi[1] - lo[1]))
        self.axes = _axes(
            [lo[0], hi[0], hi[0] - lo[0]], [lo[1], hi[1], hi[1] - lo[1]],
            (hi[0] - lo[0]) * unit, (hi[1] - lo[1]) * unit, numbers=False,
        ).set_stroke(opacity=0)
        self.dots = VGroup(*(
            Dot(self.axes.c2p(*p), radius=0.07, color=ROLES["data"]) for p in self.data
        ))
        self.markers = VGroup(*(
            self._marker(c, colour) for c, colour in zip(self.centers, self.colours)
        ))
        self._centre_opacity = _opacities(self.markers)
        if not show_centres:
            self.markers.set_opacity(0)
        self.add(self.axes, self.dots, self.markers)

    def _marker(self, centre: np.ndarray, colour: str) -> VGroup:
        """A cross, read as "centre" against the round dots: the cross over a wider one
        in the background colour, which keeps it clear of the dots of its own group."""
        r = 0.24

        def cross() -> VGroup:
            return VGroup(Line(r * DL, r * UR), Line(r * UL, r * DR))

        outline = cross().set_stroke(config.background_color, width=20)
        return VGroup(outline, cross().set_stroke(colour, width=10)).move_to(self.axes.c2p(*centre))

    @property
    def converged(self) -> bool:
        if self.labels is None:
            return False
        return bool(
            (_nearest(self.data, self.centers) == self.labels).all()
            and np.allclose(_means(self.data, self.labels, self.centers), self.centers)
        )

    def assign(self) -> Animation:
        labels = _nearest(self.data, self.centers)
        self.labels = labels

        def show(_, alpha: float) -> None:
            if alpha >= 1:
                self._shown_labels = labels

        flashes, recolour = [], []
        for dot, j in zip(self.dots, labels):
            colour = self.colours[j]
            line = Line(self.markers[j].get_center(), dot.get_center(), color=colour,
                        stroke_width=2.5)
            flashes.append(_Flash(line, self.markers[j], time_width=0.6))
            recolour.append(dot.animate.set_color(colour))
        return AnimationGroup(*flashes, *recolour, UpdateFromAlphaFunc(self.markers, show))

    def move(self) -> Animation:
        if self.labels is None:
            raise RuntimeError("assign() the points before moving the centres")
        new = _means(self.data, self.labels, self.centers)
        trails, moves = [], []
        for marker, c in zip(self.markers, new):
            start, target = marker.get_center(), self.axes.c2p(*c)
            if np.linalg.norm(target - start) > 1e-6:
                trails.append(_trail(start, target, marker))
            # Its place only, not its colour: the beat that reveals it fades it in.
            moves.append(UpdateFromAlphaFunc(
                marker, lambda m, a, s=start, t=target: m.move_to(s + a * (t - s))))
        self.centers = new
        return AnimationGroup(*trails, *moves)

    def reveal_centres(self) -> Animation:
        """Fade the centres in where they are (nothing changes if they show)."""
        return _Appear(self.markers, self._centre_opacity)

    def _wss(self) -> float:
        """Within-group sum of squares for the centres where they are drawn."""
        centres = np.array([self.axes.p2c(m.get_center()) for m in self.markers])
        labels = self._shown_labels
        if labels is None:  # before the first assignment: each point with its nearest centre
            labels = _nearest(self.data, centres)
        return float(((self.data - centres[labels]) ** 2).sum())

    def wss(self, label: str = "W") -> VGroup:
        return _readout(label, self._wss, _digits(self._wss() / 4), ROLES["error"])
