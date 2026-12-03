"""Estimation pictures: the sampling distribution of an estimator, and Monte
Carlo estimates of an area or an integral that converge as points are thrown.

The randomness is drawn once, at construction, from ``np.random.default_rng(seed)``;
``draw(n)`` / ``throw(n)`` then reveal the next n results and return the
animation, so a scene is the same at every render::

    darts = MonteCarloDarts(lambda x, y: x * x + y * y <= 1, 2000, target=math.pi / 4)
    self.beat(1, FadeIn(darts))
    self.beat(2, darts.throw(500))
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import numpy as np
from manim import (
    DOWN, LEFT, ORIGIN, RIGHT, UP, Animation, AnimationGroup, Dot, Line, Polygon, Rectangle,
    VGroup, VMobject, ValueTracker, always_redraw,
)

from forge.video.kit.proba import (
    _Arrivals, _graph, _go, _hline, _Plane, _Readout, _reveal, _strip, _values, _vline,
)
from forge.video.style import ROLES, SMALL, tex

__all__ = ["MonteCarloDarts", "MonteCarloMean", "SamplingDistribution"]

# The vertical scale of SamplingDistribution starts at this many bricks.
_MIN_LEVELS = 6.0


def _check_room(done: int, n: int, total: int, what: str) -> None:
    if n < 1:
        raise ValueError(f"n is at least 1, got {n}")
    if done + n > total:
        raise ValueError(f"only {total - done} of the {total} {what} are left, asked for {n}")


def _column(readouts: Sequence[_Readout], anchor, buff: float = 0.35) -> VGroup:
    """Readouts stacked on the right of ``anchor``, left-aligned, from its top."""
    col = VGroup(*readouts).arrange(DOWN, buff=buff, aligned_edge=LEFT)
    return col.next_to(anchor, RIGHT, buff=0.6).align_to(anchor, UP)


# --- SamplingDistribution ------------------------------------------------------------


class SamplingDistribution(VGroup):
    """Estimates from repeated samples piling up into the estimator's distribution.

    Each repetition draws a sample and computes the estimate; ``draw(n)``
    drops the next n estimates as bricks into their bins, so the pile becomes
    the histogram of the sampling distribution. The vertical scale starts at
    6 bricks to the plot's height, so the first bricks read clearly, and grows
    as the pile does. A vertical line marks the true value, a dashed one the
    running mean of the estimates: their gap is the bias, the spread of the
    pile the variance. ``bias()`` and ``sd()`` bring in readouts of the
    empirical bias (mean − truth) and standard deviation (``ddof=1``); ``sd()``
    also marks mean ± sd on the axis.

    Arguments: ``draw`` (rng -> one sample), ``estimator`` (sample -> float),
    ``n_rep`` (repetitions, all computed at construction), ``truth`` (the true
    value; needed by ``bias()``), ``seed``, ``bins`` (default 2·n_rep^(1/3),
    between 8 and 40), ``truth_label`` (TeX, default ``\\theta``),
    ``mean_label`` (default ``\\bar{\\hat\\theta}``), ``bias_label``,
    ``sd_label``, ``decimals``, ``width``, ``height``, ``show_readout=False``
    (start with the readouts of the bias, with ``truth``, and of the standard
    deviation, which ``bias()`` and ``sd()`` bring in otherwise).

    Attributes: ``estimates`` (all n_rep, in order), ``edges`` (bin edges, as
    ``np.histogram_bin_edges``). Methods: ``draw(n)``, ``bias()``, ``sd()``,
    ``reveal_readout()`` (both readouts, without the mean ± sd mark of
    ``sd()``), ``landed()`` (the estimates on the pile now).

        dist = SamplingDistribution(lambda rng: rng.normal(0, 1, 10), np.mean, 300, truth=0)
        self.beat(1, FadeIn(dist))
        self.beat(2, dist.draw(300))
    """

    def __init__(self, draw: Callable[[np.random.Generator], object],
                 estimator: Callable[[object], float], n_rep: int, *,
                 truth: float | None = None, seed: int = 0, bins: int | None = None,
                 truth_label: str = r"\theta", mean_label: str = r"\bar{\hat\theta}",
                 bias_label: str = r"\bar{\hat\theta} - \theta", sd_label: str = r"s_{\hat\theta}",
                 decimals: int = 3, width: float = 9.0, height: float = 4.5,
                 show_readout: bool = False):
        super().__init__()
        if n_rep < 1:
            raise ValueError(f"n_rep is at least 1, got {n_rep}")
        rng = np.random.default_rng(seed)
        self.estimates = np.array([float(estimator(draw(rng))) for _ in range(n_rep)])
        self.truth = None if truth is None else float(truth)
        n_bins = bins if bins is not None else int(np.clip(round(2 * n_rep ** (1 / 3)), 8, 40))
        self.edges = np.histogram_bin_edges(self.estimates, bins=n_bins)
        self._bin = np.clip(np.searchsorted(self.edges, self.estimates, side="right") - 1, 0, n_bins - 1)
        # Height of each estimate's brick in its bin's pile: how many came before it there.
        self._level = np.array([int(np.sum(self._bin[:i] == b)) for i, b in enumerate(self._bin)])
        # Bricks to the plot's height: grows with the pile, never below _MIN_LEVELS.
        self._levels = ValueTracker(_MIN_LEVELS)
        self._levels_goal = _MIN_LEVELS
        self._posed_levels = _MIN_LEVELS

        lo, hi = float(self.edges[0]), float(self.edges[-1])
        if self.truth is not None:
            lo, hi = min(lo, self.truth), max(hi, self.truth)
        pad = 0.06 * (hi - lo) if hi > lo else 1.0
        # y runs from 0 to 1, the plot's height; a brick is 1 / levels of it.
        self.axes = self.plane = plane = _Plane((lo - pad, hi + pad), (0, 1), width, height - 1.4)
        param, hl = ROLES["param"], ROLES["highlight"]
        self._added = 0

        self.bricks = _Arrivals(self._pose)
        self._sd_on = ValueTracker(0.0)
        self.span = always_redraw(self._span)
        self.mean_marker = always_redraw(self._mean_marker)
        self.mean_label = tex(mean_label, font_size=SMALL, color=hl)
        self.mean_label.add_updater(self._follow_mean)
        self._label_shown: float | None = None
        self._follow_mean(self.mean_label)
        self.add(self.bricks, plane, self.span, self.mean_marker, self.mean_label)

        self.bias_readout = _Readout(bias_label, self._bias, ROLES["error"], decimals,
                                     shown=show_readout and self.truth is not None)
        self.sd_readout = _Readout(sd_label, lambda: self._stats()[2], hl, decimals,
                                   shown=show_readout)
        anchor = plane
        if self.truth is not None:
            line = _vline(plane, self.truth, param, width=4)
            label = tex(truth_label, font_size=SMALL, color=param).next_to(line, UP, buff=0.12)
            self.truth_marker = VGroup(line, label)
            self.add(self.truth_marker)
            anchor = VGroup(plane, self.truth_marker)
        _strip([self.bias_readout, self.sd_readout], anchor)
        self.add(self.bias_readout, self.sd_readout)
        self.add_updater(lambda m: m._rescale())
        self.move_to(ORIGIN)

    # -- drawing

    def _pose(self, brick: VMobject, i: int, stage: float) -> None:
        plane = self.plane
        b, level = self._bin[i], self._level[i]
        levels = self._levels.get_value()
        width = 0.88 * (plane.c2p(self.edges[b + 1], 0) - plane.c2p(self.edges[b], 0))[0]
        unit = (plane.c2p(0, 1) - plane.c2p(0, 0))[1] / levels
        brick.stretch_to_fit_width(width).stretch_to_fit_height(max(unit - min(0.04, 0.25 * unit), 0.6 * unit))
        x = (self.edges[b] + self.edges[b + 1]) / 2
        slot = plane.c2p(x, (level + 0.5) / levels)
        if stage <= 0:
            brick.move_to(plane.c2p(x, plane.y1)).set_fill(opacity=0)
            return
        fall = 1 - (1 - stage) ** 2 if stage < 1 else 1.0
        start = plane.c2p(x, plane.y1)
        brick.move_to(start + (slot - start) * fall).set_fill(opacity=0.85)

    def _rescale(self) -> None:
        # Change-driven, as the readouts: a faded copy in a FadeIn stays as it is.
        levels = self._levels.get_value()
        if levels != self._posed_levels:
            self._posed_levels = levels
            self.bricks.repose()

    def _stats(self) -> tuple[int, float, float]:
        """Count, mean and standard deviation (ddof=1) of the estimates on the pile."""
        n = self.bricks.landed()
        if n == 0:
            return 0, 0.0, 0.0
        shown = self.estimates[:n]
        return n, float(shown.mean()), float(shown.std(ddof=1)) if n > 1 else 0.0

    def _bias(self) -> float:
        n, mean, _ = self._stats()
        return mean - self.truth if n and self.truth is not None else 0.0

    def _mean_marker(self) -> VMobject:
        n, mean, _ = self._stats()
        if n == 0:
            return VMobject()
        return _vline(self.plane, mean, ROLES["highlight"], width=3, dashed=True)

    def _span(self) -> VMobject:
        n, mean, sd = self._stats()
        on = self._sd_on.get_value()
        if n < 2 or on <= 0 or sd <= 0:
            return VMobject()
        plane = self.plane
        a, b = plane.clip_x(mean - sd), plane.clip_x(mean + sd)
        return Line(plane.c2p(a, plane.y0), plane.c2p(b, plane.y0), color=ROLES["highlight"],
                    stroke_width=8, stroke_opacity=on)

    def _follow_mean(self, label: VMobject) -> None:
        n, mean, _ = self._stats()
        label.next_to(self.plane.c2p(self.plane.clip_x(mean), self.plane.y0), DOWN, buff=0.15)
        shown = 1.0 if n else 0.0
        if shown != self._label_shown:
            label.set_opacity(shown)
            self._label_shown = shown

    # -- steps

    def landed(self) -> int:
        """How many estimates are on the pile now (as drawn)."""
        return self.bricks.landed()

    def draw(self, n: int) -> Animation:
        """Drop the next ``n`` estimates into the histogram, growing the scale if the pile needs it."""
        _check_room(self._added, n, len(self.estimates), "estimates")
        idx = list(range(self._added, self._added + n))
        self._added += n
        tallest = int(np.bincount(self._bin[:self._added]).max())
        self._levels_goal = max(self._levels_goal, 1.15 * tallest)
        bricks = [Rectangle(width=1, height=1, stroke_width=0, fill_color=ROLES["data"], fill_opacity=0)
                  for _ in idx]
        # A few bricks in the air at a time: many falling at once read as noise.
        fall = self.bricks.schedule(bricks, idx, travel=min(0.25, 6 / n))
        return AnimationGroup(fall, _go(self._levels, self._levels_goal))

    def bias(self) -> Animation:
        """Bring in the readout of mean(estimates) − truth."""
        if self.truth is None:
            raise ValueError("bias() needs the true value: pass truth=")
        return self.bias_readout.reveal()

    def sd(self) -> Animation:
        """Bring in the readout of the estimates' standard deviation and mark mean ± sd."""
        return AnimationGroup(self.sd_readout.reveal(), _go(self._sd_on, 1.0))

    def reveal_readout(self) -> Animation:
        """Bring in the readouts: the bias (with ``truth``) and the standard deviation."""
        shown = [self.sd_readout] if self.truth is None else [self.bias_readout, self.sd_readout]
        return _reveal(shown)


# --- MonteCarloDarts -----------------------------------------------------------------


class MonteCarloDarts(VGroup):
    """Random points thrown into a rectangle; the hit fraction estimates an area.

    Points are uniform in ``region``; those with ``inside(x, y)`` true are
    hits, in the data colour, the others muted. A readout follows
    area(region) × hits / thrown as points land; with ``target`` the value
    estimated is shown beside it. ``boundary`` draws the edge of the region of
    interest as a curve y = boundary(x).

    Arguments: ``inside`` ((x, y) -> bool), ``n_total`` (points drawn at
    construction: x then y, each ``rng.uniform`` of size n_total), ``region``
    (x0, x1, y0, y1), ``boundary`` (x -> y), ``target``, ``seed``,
    ``estimate_label`` (TeX, default ``\\hat A_n``), ``target_label`` (default
    ``A``), ``count_label`` (default ``n``), ``decimals``, ``width``,
    ``height``, ``show_readout=True``.

    Attributes: ``xy`` (the n_total points, n_total × 2), ``hits`` (booleans),
    ``target_value``, ``readouts`` (count, estimate, then target). Methods:
    ``throw(n)``, ``estimate()`` (from the points landed now),
    ``reveal_readout()``.

        darts = MonteCarloDarts(lambda x, y: x * x + y * y <= 1, 1000, target=math.pi / 4)
        self.beat(1, FadeIn(darts))
        self.beat(2, darts.throw(1000))
    """

    def __init__(self, inside: Callable[[float, float], bool], n_total: int, *,
                 region: tuple[float, float, float, float] = (0.0, 1.0, 0.0, 1.0),
                 boundary: Callable[[float], float] | None = None, target: float | None = None,
                 seed: int = 0, estimate_label: str = r"\hat A_n", target_label: str = "A",
                 count_label: str = "n", decimals: int = 3, width: float = 9.0, height: float = 4.5,
                 show_readout: bool = True):
        super().__init__()
        if n_total < 1:
            raise ValueError(f"n_total is at least 1, got {n_total}")
        x0, x1, y0, y1 = (float(v) for v in region)
        rng = np.random.default_rng(seed)
        xs = rng.uniform(x0, x1, n_total)
        ys = rng.uniform(y0, y1, n_total)
        self.xy = np.column_stack([xs, ys])
        self.hits = np.array([bool(inside(float(x), float(y))) for x, y in self.xy])
        self._cum_hits = np.concatenate([[0], np.cumsum(self.hits)])
        self.area = (x1 - x0) * (y1 - y0)
        self.target_value = target
        self._thrown = 0

        # Equal units on both axes, so that a circle stays round.
        side = min(height / (y1 - y0), 0.58 * width / (x1 - x0))
        self.axes = self.plane = plane = _Plane((x0, x1), (y0, y1), (x1 - x0) * side, (y1 - y0) * side,
                                    y_axis=True, at_zero=False)
        frame = Polygon(plane.c2p(x0, y0), plane.c2p(x1, y0), plane.c2p(x1, y1), plane.c2p(x0, y1),
                        color=ROLES["muted"], stroke_width=2)
        self._radius = float(np.clip(0.5 * min(plane.width, plane.height) / np.sqrt(n_total), 0.02, 0.06))
        self.dots = _Arrivals(self._pose)
        self.add(frame, plane, self.dots)
        if boundary is not None:
            self.boundary = _graph(plane, boundary, x0, x1, ROLES["model"])
            self.add(self.boundary)

        self.count_readout = _Readout(count_label, lambda: self.dots.landed(), ROLES["data"], 0,
                                      widest=n_total, shown=show_readout)
        self.estimate_readout = _Readout(estimate_label, self.estimate, ROLES["highlight"], decimals,
                                         shown=show_readout)
        self.readouts = [self.count_readout, self.estimate_readout]
        if target is not None:
            self.target_readout = _Readout(target_label, lambda: float(target), ROLES["param"],
                                           decimals, shown=show_readout)
            self.readouts.append(self.target_readout)
        self.add(_column(self.readouts, plane))
        self.move_to(ORIGIN)

    def _pose(self, dot: Dot, i: int, stage: float) -> None:
        x, y = self.xy[i]
        size = 2 * self._radius * self.plane.zoom() * (1 + 1.5 * (1 - stage))
        dot.scale_to_fit_width(size).move_to(self.plane.c2p(x, y))
        dot.set_fill(opacity=stage)

    def estimate(self) -> float:
        """area(region) × hits / thrown, over the points landed now (0 before any)."""
        n = self.dots.landed()
        return self.area * self._cum_hits[n] / n if n else 0.0

    def throw(self, n: int) -> Animation:
        """Throw the next ``n`` points."""
        _check_room(self._thrown, n, len(self.xy), "points")
        idx = list(range(self._thrown, self._thrown + n))
        self._thrown += n
        colours = (ROLES["muted"], ROLES["data"])
        dots = [Dot(radius=self._radius * self.plane.zoom(), color=colours[int(self.hits[i])]) for i in idx]
        return self.dots.schedule(dots, idx, travel=min(0.25, 40 / n))

    def reveal_readout(self) -> Animation:
        return _reveal(self.readouts)


# --- MonteCarloMean ------------------------------------------------------------------


class MonteCarloMean(VGroup):
    """An integral estimated as (b − a) × the mean of g(U), U uniform on [a, b].

    Each sampled U_i shows as a stick rising from the axis (y = 0, drawn
    across the plot when g goes negative) to the curve, at height g(U_i). A dashed line at the running mean of the g(U_i) settles as
    sticks are added; the rectangle under it, shaded, has the area of the
    estimate. With ``target`` a second dashed line marks the true mean height
    target / (b − a), and a readout shows the target.

    Arguments: ``g`` (float -> float), ``x_range`` (a, b), ``n_total`` (draws
    at construction: ``rng.uniform(a, b, n_total)``), ``target`` (the
    integral), ``seed``, ``y_range`` (default from 0 and the curve),
    ``estimate_label`` (TeX, default ``\\hat I_n``), ``target_label`` (default
    ``I``), ``count_label`` (default ``n``), ``decimals``, ``width``,
    ``height``, ``show_readout=True``.

    Attributes: ``u`` (the draws), ``g_u`` (g at the draws), ``target_value``,
    ``readouts`` (count, estimate, then target). Methods: ``throw(n)``,
    ``estimate()`` (from the sticks landed now), ``reveal_readout()``.

        mc = MonteCarloMean(lambda x: x * x, (0, 1), 200, target=1 / 3)
        self.beat(1, FadeIn(mc))
        self.beat(2, mc.throw(200))
    """

    def __init__(self, g: Callable[[float], float], x_range: tuple[float, float],
                 n_total: int = 200, *, target: float | None = None, seed: int = 0,
                 y_range: tuple[float, float] | None = None, estimate_label: str = r"\hat I_n",
                 target_label: str = "I", count_label: str = "n", decimals: int = 3,
                 width: float = 9.0, height: float = 4.5, show_readout: bool = True):
        super().__init__()
        if n_total < 1:
            raise ValueError(f"n_total is at least 1, got {n_total}")
        a, b = (float(v) for v in x_range)
        rng = np.random.default_rng(seed)
        self.u = rng.uniform(a, b, n_total)
        self.g_u = _values(g, self.u)
        self._cum = np.concatenate([[0.0], np.cumsum(self.g_u)])
        self.length = b - a
        self.target_value = target
        self._thrown = 0
        if y_range is None:
            curve = _values(g, np.linspace(a, b, 200))
            lo = min(0.0, float(curve.min()), float(self.g_u.min()))
            hi = max(0.0, float(curve.max()), float(self.g_u.max()))
            y_range = (lo, hi + 0.12 * (hi - lo or 1.0))
        self.axes = self.plane = plane = _Plane((a, b), y_range, width, height - 1.15)
        hl, param = ROLES["highlight"], ROLES["param"]

        self.sticks = _Arrivals(self._pose)
        self.curve = _graph(plane, g, a, b, ROLES["model"])
        self.mean_line = always_redraw(self._mean_line)
        self.add(self.mean_line, plane, self.sticks, self.curve)
        if target is not None:
            self.target_line = _hline(plane, float(target) / self.length, param, width=3)
            self.add(self.target_line)

        self.count_readout = _Readout(count_label, lambda: self.sticks.landed(), ROLES["data"], 0,
                                      widest=n_total, shown=show_readout)
        self.estimate_readout = _Readout(estimate_label, self.estimate, hl, decimals,
                                         shown=show_readout)
        self.readouts = [self.count_readout, self.estimate_readout]
        if target is not None:
            self.target_readout = _Readout(target_label, lambda: float(target), param, decimals,
                                           shown=show_readout)
            self.readouts.append(self.target_readout)
        _strip(self.readouts, plane)
        self.add(*self.readouts)
        self.move_to(ORIGIN)

    def _pose(self, stick: VGroup, i: int, stage: float) -> None:
        plane = self.plane
        u, gu = self.u[i], self.g_u[i]
        rise = 1 - (1 - stage) ** 2
        base = plane.c2p(u, 0)
        top = plane.c2p(u, float(plane.clip_y(rise * gu)))
        line, dot = stick
        line.set_points_as_corners([base, top]).set_stroke(opacity=0.55 if stage > 0 else 0)
        dot.move_to(top).set_fill(opacity=1.0 if stage > 0 else 0)

    def _mean_line(self) -> VMobject:
        n = self.sticks.landed()
        if n == 0:
            return VMobject()
        plane, hl = self.plane, ROLES["highlight"]
        m = float(plane.clip_y(self._cum[n] / n))
        corners = [plane.c2p(plane.x0, 0), plane.c2p(plane.x1, 0),
                   plane.c2p(plane.x1, m), plane.c2p(plane.x0, m)]
        return VGroup(Polygon(*corners, color=hl, stroke_width=0, fill_opacity=0.1),
                      _hline(plane, m, hl, width=3))

    def estimate(self) -> float:
        """(b − a) × mean of g(U_i) over the sticks landed now (0 before any)."""
        n = self.sticks.landed()
        return self.length * self._cum[n] / n if n else 0.0

    def throw(self, n: int) -> Animation:
        """Draw the next ``n`` points and raise their sticks to the curve."""
        _check_room(self._thrown, n, len(self.u), "draws")
        idx = list(range(self._thrown, self._thrown + n))
        self._thrown += n
        zoom = self.plane.zoom()
        sticks = [VGroup(Line(ORIGIN, UP, color=ROLES["data"], stroke_width=2),
                         Dot(radius=0.05 * zoom, color=ROLES["data"]))
                  for _ in idx]
        return self.sticks.schedule(sticks, idx)

    def reveal_readout(self) -> Animation:
        return _reveal(self.readouts)

