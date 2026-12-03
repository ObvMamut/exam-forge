"""Classification pictures: two class densities and a threshold, k nearest
neighbours, repeated train/test splits, a confusion table and the logistic curve.

Classes are numbered 0, 1, ...; class c takes the colour of role ``class<c>``
(the course may add ``class2``... in ``video_style.yaml``; without it, classes
from 2 on borrow the ``data``, ``param`` and ``model`` colours)::

    two = TwoDensities(0, 1, 2.5, 1, pi0=0.6)
    self.beat(1, FadeIn(two), two.error())
    self.beat(2, two.to_bayes())
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
from manim import (
    DOWN, LEFT, ORIGIN, RIGHT, UP, Animation, AnimationGroup, Circle, Dot,
    Line, ManimColor, Square, Succession, VGroup, VMobject, ValueTracker, always_redraw,
    interpolate_color,
)

from forge.video.kit.proba import (
    _BELOW, _STRIP, _Arrivals, _Cell, _area, _decimal, _go, _graph, _hline, _Plane,
    _Readout, _strip, _value_label, _vline,
)
from forge.video.style import BODY, ROLES, SMALL, tex

__all__ = ["ConfusionTable", "KnnPlot", "LogisticCurve", "SplitShuffle", "TwoDensities"]

_FALLBACK = ("data", "param", "model")


def _class_colour(c: int) -> str:
    """The colour of class ``c``: role ``class<c>``, else a role the block does not use."""
    return ROLES.get(f"class{c}") or ROLES[_FALLBACK[(c - 2) % len(_FALLBACK)]]


def _mix(a, b, t: float) -> ManimColor:
    return interpolate_color(ManimColor(a), ManimColor(b), t)


def _phi(z: float) -> float:
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


# --- TwoDensities --------------------------------------------------------------------


class TwoDensities(VGroup):
    """Two classes' weighted densities, a threshold between them and its two errors.

    The curves are π0·N(μ0, σ0²) and π1·N(μ1, σ1²) with π1 = 1 − π0. Points
    on the side of μ1 of the threshold are classified 1. The two error areas
    are shaded: class 0 beyond the threshold, class 1 before it, each in its
    class colour mixed toward the error colour; ``error()`` brings in the
    readout of their total, the probability of error. ``to_bayes()`` slides the
    threshold to where the weighted densities cross, the Bayes rule (between the
    means when the variances differ). With ``posterior=True`` a lower plot shows
    P(Y = 1 | x) with its 1/2 line; the threshold crosses it at 1/2 exactly at
    the Bayes point.

    Arguments: ``mu0``, ``s0``, ``mu1``, ``s1`` (means and standard
    deviations), ``pi0`` (prior of class 0), ``threshold`` (start, default the
    middle of the means), ``posterior``, ``x_range`` (default 3.5 σ around
    each mean), ``error_label`` (TeX, default ``P(\\hat Y \\neq Y)``),
    ``posterior_label`` (TeX by the posterior curve, default none),
    ``decimals``, ``width``, ``height``.

    Tracker: ``threshold``. Methods: ``error()``, ``to_bayes()``,
    ``error_probability(t=None)``, ``bayes_threshold()``, ``posterior(x)``.

        two = TwoDensities(0, 1, 2, 1, pi0=0.7, posterior=True)
        self.beat(1, FadeIn(two), two.error())
        self.beat(2, two.to_bayes())
    """

    def __init__(self, mu0: float, s0: float, mu1: float, s1: float, pi0: float = 0.5, *,
                 threshold: float | None = None, posterior: bool = False,
                 x_range: tuple[float, float] | None = None,
                 error_label: str = r"P(\hat Y \neq Y)", posterior_label: str | None = None,
                 decimals: int = 3, width: float = 9.0, height: float = 4.5):
        super().__init__()
        if s0 <= 0 or s1 <= 0:
            raise ValueError("standard deviations are > 0")
        if not 0 < pi0 < 1:
            raise ValueError(f"pi0 is in (0, 1), got {pi0}")
        self.mu0, self.s0, self.mu1, self.s1 = (float(v) for v in (mu0, s0, mu1, s1))
        self.pi0, self.pi1 = float(pi0), 1 - float(pi0)
        self._side = 1.0 if self.mu1 >= self.mu0 else -1.0
        if x_range is None:
            x_range = (min(self.mu0 - 3.5 * self.s0, self.mu1 - 3.5 * self.s1),
                       max(self.mu0 + 3.5 * self.s0, self.mu1 + 3.5 * self.s1))
        x0, x1 = (float(v) for v in x_range)
        c0, c1, param = ROLES["class0"], ROLES["class1"], ROLES["param"]
        top = 1.12 * max(self.f0(self.mu0), self.f1(self.mu1))

        gap = 0.45
        room = height - _STRIP - _BELOW
        dens_h = 0.62 * (room - gap) if posterior else room
        self.plane = plane = _Plane((x0, x1), (0, top), width, dens_h)
        self.threshold = ValueTracker(
            (self.mu0 + self.mu1) / 2 if threshold is None else float(threshold))
        t = self.threshold.get_value

        def errors() -> VGroup:
            # Class 0 wrongly called 1 lies on μ1's side, class 1 wrongly called 0 on μ0's.
            ends = (t(), x1) if self._side > 0 else (x0, t())
            other = (x0, t()) if self._side > 0 else (t(), x1)
            return VGroup(
                _area(plane, self.f0, *ends, _mix(c0, ROLES["error"], 0.5), 0.6),
                _area(plane, self.f1, *other, _mix(c1, ROLES["error"], 0.5), 0.6),
            )

        self.error_areas = always_redraw(errors)
        self.curves = VGroup(_graph(plane, self.f0, x0, x1, c0), _graph(plane, self.f1, x0, x1, c1))
        self.add(self.error_areas, plane, self.curves)
        lowest = plane
        if posterior:
            low = _Plane((x0, x1), (0, 1.08), width, room - gap - dens_h)
            low.next_to(plane, DOWN, buff=gap)
            self.posterior_plane = low
            half = _hline(low, 0.5, ROLES["muted"])
            half_label = tex("1/2", font_size=SMALL, color=ROLES["muted"])
            half_label.next_to(low.c2p(x0, 0.5), LEFT, buff=0.15)
            self.posterior_curve = _graph(low, self.posterior, x0, x1, c1)
            self.posterior_dot = always_redraw(lambda: Dot(
                low.c2p(low.clip_x(t()), self.posterior(low.clip_x(t()))), radius=0.08, color=param))
            self.add(low, half, half_label, self.posterior_curve, self.posterior_dot)
            if posterior_label:
                # In the corner where the posterior is near 0, clear of the curve.
                corner = low.c2p(x0, 1.0) if self._side > 0 else low.c2p(x1, 1.0)
                label = tex(posterior_label, font_size=SMALL, color=c1)
                self.add(label.move_to(corner, aligned_edge=UP + (LEFT if self._side > 0 else RIGHT)))
            lowest = low
        self.marker = always_redraw(lambda: Line(
            lowest.c2p(lowest.clip_x(t()), 0), plane.c2p(plane.clip_x(t()), top),
            color=param, stroke_width=3))
        self.label = _value_label(lowest, t, param)
        self.readout = _Readout(error_label, self.error_probability, ROLES["error"], decimals,
                                shown=False)
        _strip([self.readout], plane)
        self.add(self.marker, self.label, self.readout)

    def f0(self, x: float) -> float:
        """π0 times the density of class 0."""
        return self.pi0 * math.exp(-0.5 * ((x - self.mu0) / self.s0) ** 2) / (self.s0 * math.sqrt(2 * math.pi))

    def f1(self, x: float) -> float:
        """π1 times the density of class 1."""
        return self.pi1 * math.exp(-0.5 * ((x - self.mu1) / self.s1) ** 2) / (self.s1 * math.sqrt(2 * math.pi))

    def posterior(self, x: float) -> float:
        """P(Y = 1 | X = x)."""
        a, b = self.f0(x), self.f1(x)
        return b / (a + b) if a + b > 0 else float(self._side * (x - self.mu0) > 0)

    def error_probability(self, t: float | None = None) -> float:
        """P(class 0 beyond the threshold) + P(class 1 before it), with exact normal tails."""
        t = self.threshold.get_value() if t is None else t
        above0 = 1 - _phi((t - self.mu0) / self.s0)
        above1 = 1 - _phi((t - self.mu1) / self.s1)
        if self._side > 0:
            return self.pi0 * above0 + self.pi1 * (1 - above1)
        return self.pi0 * (1 - above0) + self.pi1 * above1

    def bayes_threshold(self) -> float:
        """Where π0·f0 = π1·f1: the root between the means, else the one nearest their middle."""
        m0, s0, m1, s1 = self.mu0, self.s0, self.mu1, self.s1
        a = 1 / (2 * s1 ** 2) - 1 / (2 * s0 ** 2)
        b = m0 / s0 ** 2 - m1 / s1 ** 2
        c = m1 ** 2 / (2 * s1 ** 2) - m0 ** 2 / (2 * s0 ** 2) + math.log(self.pi0 * s1 / (self.pi1 * s0))
        if abs(a) < 1e-12:
            if abs(b) < 1e-12:
                raise ValueError("the weighted densities never cross: same law, different weights")
            return -c / b
        disc = b * b - 4 * a * c
        if disc < 0:
            raise ValueError("the weighted densities never cross: one is above the other everywhere")
        roots = [(-b - math.sqrt(disc)) / (2 * a), (-b + math.sqrt(disc)) / (2 * a)]
        lo, hi = sorted((m0, m1))
        between = [r for r in roots if lo <= r <= hi]
        middle = (m0 + m1) / 2
        return min(between or roots, key=lambda r: abs(r - middle))

    def error(self) -> Animation:
        """Bring in the readout of the probability of error."""
        return self.readout.reveal()

    def to_bayes(self) -> Animation:
        """Slide the threshold to the Bayes point."""
        return _go(self.threshold, self.bayes_threshold())


# --- KnnPlot -------------------------------------------------------------------------


class KnnPlot(VGroup):
    """Labelled points in the plane, a query point and its k nearest neighbours.

    ``grow(k)`` grows a circle around the query to its k-th nearest neighbour,
    rings the k neighbours, counts their votes per class and colours the query
    with the winning class. A class wins with strictly more votes than every
    other; a tie leaves the query undecided (muted). Distances are Euclidean,
    and both axes share one scale so the circle is round.

    Arguments: ``points`` (N × 2), ``labels`` (N class numbers 0, 1, ...),
    ``query`` (x, y), ``vote_labels`` (TeX per class, default ``n_{0}``,
    ``n_{1}``, ...), ``width``, ``height``.

    Tracker: ``radius`` (of the circle, in data units). Methods: ``grow(k)``,
    ``neighbours(k)`` (indices, nearest first), ``vote(k)`` (the winning
    class, or None on a tie).

        knn = KnnPlot(points, labels, (0.4, 0.6))
        self.beat(1, FadeIn(knn))
        self.beat(2, knn.grow(5))
    """

    def __init__(self, points, labels: Sequence[int], query: Sequence[float], *,
                 vote_labels: Sequence[str] | None = None, width: float = 9.0, height: float = 4.5):
        super().__init__()
        self.xy = pts = np.asarray(points, float)
        self.labels = np.asarray(labels, int)
        self.query = q = np.asarray(query, float)
        if pts.ndim != 2 or pts.shape[1] != 2 or len(pts) != len(self.labels) or q.shape != (2,):
            raise ValueError("points is N × 2, labels has N entries, query is (x, y)")
        if (self.labels < 0).any():
            raise ValueError("class labels are 0, 1, ...")
        self.n_classes = int(self.labels.max()) + 1
        dist = np.hypot(*(pts - q).T)
        self._order = np.argsort(dist, kind="stable")
        self._dist = dist

        allp = np.vstack([pts, q])
        lo, hi = allp.min(axis=0), allp.max(axis=0)
        pad = 0.1 * max(float((hi - lo).max()), 1e-9)
        lo, hi = lo - pad, hi + pad
        scale = min(0.7 * width / (hi[0] - lo[0]), height / (hi[1] - lo[1]))
        self.plane = plane = _Plane((lo[0], hi[0]), (lo[1], hi[1]),
                                    (hi[0] - lo[0]) * scale, (hi[1] - lo[1]) * scale, y_axis=True)
        colours = [_class_colour(c) for c in range(self.n_classes)]
        hl, muted = ROLES["highlight"], ROLES["muted"]

        self.radius = ValueTracker(0.0)
        self._ring = [ValueTracker(0.0) for _ in pts]
        self._q_from = self._q_to = ManimColor(muted)
        self._q_mix = ValueTracker(1.0)

        def circle() -> VMobject:
            r = self.radius.get_value() * np.linalg.norm(plane.c2p(1, 0) - plane.c2p(0, 0))
            if r <= 1e-3:
                return VMobject()
            return Circle(radius=r, color=hl, stroke_width=3).move_to(plane.c2p(*q))

        def rings() -> VGroup:
            return VGroup(*(
                Circle(radius=0.16 * plane.zoom(), color=hl, stroke_width=3,
                       stroke_opacity=ring.get_value()).move_to(plane.c2p(*p))
                for p, ring in zip(pts, self._ring) if ring.get_value() > 0
            ))

        def query_dot() -> VGroup:
            fill = _mix(self._q_from, self._q_to, self._q_mix.get_value())
            centre = plane.c2p(*q)
            return VGroup(Dot(centre, radius=0.13 * plane.zoom(), color=fill),
                          Circle(radius=0.17 * plane.zoom(), color=hl, stroke_width=3).move_to(centre))

        self.dots = VGroup(*(Dot(plane.c2p(*p), radius=0.08, color=colours[c])
                             for p, c in zip(pts, self.labels)))
        self.circle = always_redraw(circle)
        self.rings = always_redraw(rings)
        self.query_dot = always_redraw(query_dot)
        self._votes = [ValueTracker(0.0) for _ in range(self.n_classes)]
        names = list(vote_labels) if vote_labels is not None else [
            f"n_{{{c}}}" for c in range(self.n_classes)]
        if len(names) != self.n_classes:
            raise ValueError(f"{self.n_classes} classes, {len(names)} vote labels")
        self.vote_readouts = VGroup(*(
            _Readout(name, v.get_value, colours[c], 0, shown=False)
            for c, (name, v) in enumerate(zip(names, self._votes))
        )).arrange(DOWN, buff=0.35, aligned_edge=LEFT).next_to(plane, RIGHT, buff=0.6)
        self.add(plane, self.circle, self.dots, self.rings, self.query_dot, self.vote_readouts)

    def neighbours(self, k: int) -> np.ndarray:
        """Indices of the ``k`` nearest points, nearest first (ties in input order)."""
        if not 1 <= k <= len(self.xy):
            raise ValueError(f"k is between 1 and {len(self.xy)}, got {k}")
        return self._order[:k]

    def vote(self, k: int) -> int | None:
        """The class with strictly more of the k neighbours than any other; None on a tie."""
        counts = np.bincount(self.labels[self.neighbours(k)], minlength=self.n_classes)
        best = np.flatnonzero(counts == counts.max())
        return int(best[0]) if len(best) == 1 else None

    def grow(self, k: int) -> Animation:
        """Grow the circle to the k-th neighbour, ring the k, count the votes, colour the query."""
        near = set(self.neighbours(k).tolist())
        counts = np.bincount(self.labels[list(near)], minlength=self.n_classes)
        winner = self.vote(k)
        self._q_from = _mix(self._q_from, self._q_to, self._q_mix.get_value())
        self._q_to = ManimColor(ROLES["muted"] if winner is None else _class_colour(winner))
        self._q_mix.set_value(0.0)
        reach = AnimationGroup(
            _go(self.radius, self._dist[self._order[k - 1]]),
            *(_go(ring, 1.0 if i in near else 0.0) for i, ring in enumerate(self._ring)),
        )
        count = AnimationGroup(
            *(_go(v, c) for v, c in zip(self._votes, counts)),
            *(r.reveal() for r in self.vote_readouts),
            _go(self._q_mix, 1.0),
        )
        return Succession(reach, count)


# --- SplitShuffle --------------------------------------------------------------------


class SplitShuffle(VGroup):
    """n items split at random into train and test, again and again.

    Items sit in a row (a grid past 20); ``reshuffle(rng)`` draws a new test
    set: test items drop a little and take the highlight colour, the others
    stay in the data colour. With ``errors`` (one error rate per split) a chart
    below collects a dot per split and a dashed line at their running mean, the
    picture of repeated random-split cross-validation.

    Arguments: ``n``, ``n_test``, ``errors`` (error rates, the k-th shown at
    the k-th reshuffle), ``error_label`` (TeX of the mean, default ``\\bar e``),
    ``decimals``, ``width``, ``height``.

    State: ``test`` (boolean mask of the current test set). Methods:
    ``reshuffle(rng)`` (test set ``rng.choice(n, n_test, replace=False)``).

        split = SplitShuffle(20, 5, errors=[0.2, 0.25, 0.15])
        self.beat(1, FadeIn(split))
        self.beat(2, split.reshuffle(rng))
    """

    def __init__(self, n: int, n_test: int, *, errors: Sequence[float] | None = None,
                 error_label: str = r"\bar e", decimals: int = 3,
                 width: float = 9.0, height: float = 4.5):
        super().__init__()
        if not 0 < n_test < n:
            raise ValueError(f"0 < n_test < n, got n_test={n_test}, n={n}")
        self.n, self.n_test = n, n_test
        self.test = np.zeros(n, bool)
        self.errors = None if errors is None else np.asarray(errors, float)
        self._splits = 0
        rows = math.ceil(n / 20)
        cols = math.ceil(n / rows)
        grid_h = 0.4 * height if errors is not None else height
        cell = min(width / cols, grid_h / (1.7 * rows))
        data, hl = ROLES["data"], ROLES["highlight"]
        self._t = [ValueTracker(0.0) for _ in range(n)]
        anchor = VGroup(*(Square(side_length=0.72 * cell).move_to(
            (i % cols) * cell * RIGHT + (i // cols) * 1.7 * cell * DOWN) for i in range(n)))
        anchor.set_stroke(opacity=0).set_fill(opacity=0)
        drop = 0.55 * cell

        def items() -> VGroup:
            return VGroup(*(
                Square(side_length=sq.width, stroke_width=0, fill_opacity=0.85,
                       color=_mix(data, hl, t.get_value()))
                .move_to(sq.get_center() + t.get_value() * drop * DOWN * sq.width / (0.72 * cell))
                for sq, t in zip(anchor, self._t)
            ))

        # The invisible anchors hold the item slots and follow the block's moves.
        self.anchors = anchor
        self.items = always_redraw(items)
        self.add(anchor, self.items)
        if self.errors is not None:
            k = len(self.errors)
            top = 1.25 * float(self.errors.max()) or 1.0
            chart_h = height - grid_h - _STRIP - 0.5
            self.plane = plane = _Plane((0.5, k + 0.5), (0, top), min(width, 0.6 * k + 1), chart_h,
                                        y_axis=True)
            plane.next_to(anchor, DOWN, buff=_STRIP + 0.4).align_to(anchor, LEFT)
            self._k = ValueTracker(0.0)
            self._mean = ValueTracker(0.0)

            def chart() -> VGroup:
                shown = self._k.get_value()
                dots = [Dot(plane.c2p(j + 1, e), radius=0.08, color=ROLES["error"],
                            fill_opacity=float(np.clip(shown - j, 0, 1)))
                        for j, e in enumerate(self.errors) if shown > j]
                line = _hline(plane, self._mean.get_value(), hl, width=3) if shown > 0 else VMobject()
                return VGroup(line, *dots)

            self.chart = always_redraw(chart)
            self.readout = _Readout(error_label, self._mean.get_value, hl, decimals, shown=False)
            _strip([self.readout], plane)
            self.add(plane, self.chart, self.readout)
        self.move_to(ORIGIN)

    def reshuffle(self, rng: np.random.Generator) -> Animation:
        """Draw a new test set; with ``errors``, add the next error rate to the chart."""
        if self.errors is not None and self._splits >= len(self.errors):
            raise ValueError(f"all {len(self.errors)} error rates are shown")
        test = np.zeros(self.n, bool)
        test[rng.choice(self.n, self.n_test, replace=False)] = True
        self.test = test
        anims = [_go(t, float(m)) for t, m in zip(self._t, test)]
        if self.errors is not None:
            self._splits += 1
            anims += [_go(self._k, self._splits),
                      _go(self._mean, float(self.errors[:self._splits].mean())),
                      self.readout.reveal()]
        return AnimationGroup(*anims)


# --- ConfusionTable ------------------------------------------------------------------


class ConfusionTable(VGroup):
    """A k × k table of counts: true class by row, predicted class by column.

    ``fill(pairs)`` drops (true, predicted) pairs into their cells: a token in
    the true class's colour leaves the row's label and slides into its cell,
    whose count goes up as it lands; one by one, or many at once with
    ``batch=True``. ``error_rate()`` brings in the readout of the off-diagonal
    share; ``highlight_errors()`` colours the off-diagonal cells.

    Arguments: ``counts`` (k × k starting counts, zeros for an empty table),
    ``row_title`` (TeX, default ``Y``), ``col_title`` (default ``\\hat Y``),
    ``labels`` (TeX per class, default ``0``, ``1``, ...), ``error_label``
    (default ``\\hat e``), ``decimals`` (of the error rate), ``width``,
    ``height``.

    State: ``counts`` (with every pair passed to ``fill`` so far). Methods:
    ``fill(pairs, batch=False)``, ``error_rate()``, ``highlight_errors()``,
    ``shown_counts()`` (as drawn now).

        table = ConfusionTable(np.zeros((2, 2)))
        self.beat(1, FadeIn(table))
        self.beat(2, table.fill(list(zip(y, y_hat)), batch=True), table.error_rate())
    """

    def __init__(self, counts, row_title: str = "Y", col_title: str = r"\hat Y",
                 labels: Sequence[str] | None = None, *, error_label: str = r"\hat e",
                 decimals: int = 3, width: float = 9.0, height: float = 4.5):
        super().__init__()
        self._start = np.asarray(counts, int)
        k = len(self._start)
        if self._start.shape != (k, k) or k < 2:
            raise ValueError(f"counts is a k × k table with k >= 2, got shape {self._start.shape}")
        self.counts = self._start.copy()
        labels = [str(i) for i in range(k)] if labels is None else [str(s) for s in labels]
        if len(labels) != k:
            raise ValueError(f"{k} classes, {len(labels)} labels")
        cw = min(width / (k + 2.5), 1.6)
        ch = min((height - 1.0) / (k + 1.5), 1.0)
        size = BODY if ch >= 0.7 else SMALL
        self._cell_of: list[int] = []
        self._cache: tuple[float, np.ndarray] | None = None
        self.tokens = _Arrivals(self._pose)

        def at(row: float, col: float):
            return col * cw * RIGHT + row * ch * DOWN

        self.cells = [[_Cell(cw, ch, self._start[i, j], 0, size, fill_color=ROLES["error"],
                             source=lambda i=i, j=j: self.shown_counts()[i, j]).move_to(at(i + 1, j + 1))
                       for j in range(k)] for i in range(k)]
        colours = [_class_colour(c) for c in range(k)]
        self.row_labels = VGroup(*(tex(s, font_size=size, color=colours[i]).move_to(at(i + 1, 0))
                                   for i, s in enumerate(labels)))
        self.col_labels = VGroup(*(tex(s, font_size=size, color=colours[j]).move_to(at(0, j + 1))
                                   for j, s in enumerate(labels)))
        grid = VGroup(*(c for row in self.cells for c in row))
        self.col_title = tex(col_title, font_size=size).next_to(self.col_labels, UP, buff=0.2)
        self.row_title = tex(row_title, font_size=size).next_to(self.row_labels, LEFT, buff=0.35)
        self.readout = _Readout(error_label, self.shown_error_rate, ROLES["error"], decimals,
                                shown=False)
        self.readout.next_to(grid, DOWN, buff=0.4).align_to(grid, LEFT)
        self.add(grid, self.row_labels, self.col_labels, self.col_title, self.row_title,
                 self.readout, self.tokens)
        self.move_to(ORIGIN)

    def shown_counts(self) -> np.ndarray:
        """The counts as drawn now: the starting counts and the tokens landed so far."""
        clock = self.tokens.clock.get_value()
        if self._cache is None or self._cache[0] != clock:
            k = len(self._start)
            landed = np.bincount(np.asarray(self._cell_of[:self.tokens.landed()], int),
                                 minlength=k * k).reshape(k, k)
            self._cache = (clock, self._start + landed)
        return self._cache[1]

    def shown_error_rate(self) -> float:
        """Off-diagonal share of the counts drawn now (0 for an empty table)."""
        c = self.shown_counts()
        total = c.sum()
        return float((total - np.trace(c)) / total) if total else 0.0

    def _pose(self, token: Dot, cell: tuple[int, int], stage: float) -> None:
        r, c = cell
        box = self.cells[r][c].box
        # From between the row's label and the grid to the cell, fading in and out
        # so that it neither covers the label nor hides the count it lands on.
        start = (self.row_labels[r].get_right() + self.cells[r][0].box.get_left()) / 2
        end = box.get_center()
        moved = stage * stage * (3 - 2 * stage)
        token.move_to(start + (end - start) * moved)
        token.set_fill(opacity=float(np.clip(min(6 * stage, 4 * (1 - stage)), 0, 1)))

    def fill(self, pairs: Sequence[tuple[int, int]], batch: bool = False) -> Animation:
        """Drop (true, predicted) pairs into their cells: one after another, or overlapping."""
        k = len(self._start)
        pairs = [(int(t), int(p)) for t, p in pairs]
        if not pairs:
            raise ValueError("no pair to fill")
        if any(not (0 <= t < k and 0 <= p < k) for t, p in pairs):
            raise ValueError(f"classes are 0..{k - 1}")
        for t, p in pairs:
            self.counts[t, p] += 1
            self._cell_of.append(t * k + p)
        tokens = [Dot(radius=0.09, color=_class_colour(t)) for t, _ in pairs]
        return self.tokens.schedule(tokens, pairs, travel=0.25 if batch else 0.0)

    def error_rate(self) -> Animation:
        """Bring in the readout of the error rate."""
        return self.readout.reveal()

    def highlight_errors(self) -> Animation:
        """Shade the off-diagonal cells in the error colour."""
        k = len(self._start)
        return AnimationGroup(*(_go(self.cells[i][j].fill, 0.35)
                                for i in range(k) for j in range(k) if i != j))


# --- LogisticCurve -------------------------------------------------------------------


class LogisticCurve(VGroup):
    """The logistic curve p(x) = e^(a+bx) / (1 + e^(a+bx)) and its threshold.

    The curve is redrawn from the trackers ``a`` and ``b``; a dashed line at
    1/2 and a marker at the induced threshold x* = −a/b, where p crosses 1/2,
    with its value under the axis (hidden when b = 0 or x* is off the plot).
    Optional data points sit at height 0 or 1 in their class colour.

    Arguments: ``a``, ``b`` (start values), ``x_range``, ``points`` (x values),
    ``labels`` (0/1 per point), ``a_label``, ``b_label`` (TeX of the readouts,
    default ``a`` and ``b``), ``decimals``, ``width``, ``height``.

    Trackers: ``a``, ``b``. Methods: ``p(x)``, ``threshold()`` (−a/b, or None
    when b = 0).

        logit = LogisticCurve(-3, 2, (-1, 4), points=xs, labels=ys)
        self.beat(1, FadeIn(logit))
        self.beat(2, logit.b.animate.set_value(4))
    """

    def __init__(self, a: float, b: float, x_range: tuple[float, float],
                 points: Sequence[float] | None = None, labels: Sequence[int] | None = None, *,
                 a_label: str = "a", b_label: str = "b", decimals: int = 2,
                 width: float = 9.0, height: float = 4.5):
        super().__init__()
        if (points is None) != (labels is None) or (
                points is not None and len(points) != len(labels)):
            raise ValueError("points and labels go together, one label per point")
        x0, x1 = (float(v) for v in x_range)
        self.a, self.b = ValueTracker(float(a)), ValueTracker(float(b))
        self.plane = plane = _Plane((x0, x1), (0, 1.1), width, height - _STRIP - _BELOW)
        param, muted = ROLES["param"], ROLES["muted"]
        one = _hline(plane, 1.0, muted).set_stroke(opacity=0.6)
        half = _hline(plane, 0.5, muted)
        one_label = _decimal(1, 0, SMALL, muted)
        one_label.next_to(plane.c2p(x0, 1.0), LEFT, buff=0.15)
        half_label = tex("1/2", font_size=SMALL, color=muted)
        half_label.next_to(plane.c2p(x0, 0.5), LEFT, buff=0.15)
        self.curve = always_redraw(lambda: _graph(plane, self.p, x0, x1, ROLES["model"]))

        def mark() -> VGroup:
            x = self.threshold()
            if x is None or not x0 <= x <= x1:
                return VGroup()
            number = _decimal(x, decimals, SMALL, param)
            return VGroup(_vline(plane, x, param, width=2, dashed=True),
                          Dot(plane.c2p(x, 0.5), radius=0.08, color=param),
                          number.next_to(plane.c2p(x, 0), DOWN, buff=0.15))

        self.marker = always_redraw(mark)
        self.add(plane, one, half, one_label, half_label, self.curve, self.marker)
        if points is not None:
            self.dots = VGroup(*(Dot(plane.c2p(x, y), radius=0.08, color=_class_colour(int(y)))
                                 for x, y in zip(points, labels)))
            self.add(self.dots)
        self.readouts = [_Readout(a_label, self.a.get_value, param, decimals),
                         _Readout(b_label, self.b.get_value, param, decimals)]
        _strip(self.readouts, plane)
        self.add(*self.readouts)

    def p(self, x: float) -> float:
        """The curve's value at ``x``."""
        z = self.a.get_value() + self.b.get_value() * x
        return 1 / (1 + math.exp(-z)) if z >= 0 else math.exp(z) / (1 + math.exp(z))

    def threshold(self) -> float | None:
        """−a/b, where the curve crosses 1/2; None when b = 0."""
        b = self.b.get_value()
        return None if abs(b) < 1e-12 else -self.a.get_value() / b
