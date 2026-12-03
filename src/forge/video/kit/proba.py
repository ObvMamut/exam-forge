"""Probability pictures: the area under a density, the distribution function, a
discrete law, a joint-law table and a likelihood curve.

Each block is a ``VGroup`` built from plain data and Python callables. Its
moving parts hang on public ``ValueTracker`` attributes, and its methods return
the animation of the next step::

    block = DensityArea(pdf, (-4, 4))
    self.beat(1, FadeIn(block))
    self.beat(2, block.to_quantile(0.975))

A block that plots exposes its coordinate system as ``axes``, with ``c2p(x, y)``
and ``p2c(point)``, so that a scene can place its own marks on it (``plane`` is
the same object); a block with two plots names the other one.

The private helpers here (``_Plane``, ``_Readout``, ``_graph``, ...) are shared
with ``kit.estimation`` and ``kit.classif``.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence

import numpy as np
from manim import (
    DOWN, LEFT, ORIGIN, RIGHT, UP, Animation, AnimationGroup, Axes, DecimalNumber,
    Dot, FadeIn, FadeOut, LaggedStart, Line, ManimColor, Polygon, Rectangle, Succession,
    UpdateFromAlphaFunc, ValueTracker, VectorizedPoint, VGroup, VMobject, always_redraw,
    interpolate_color, rate_functions,
)

from forge.video.kit.data import _Dashed
from forge.video.style import BODY, ROLES, SMALL, _digit_bottom, number, tex

__all__ = ["CdfTrace", "DensityArea", "DiscreteLaw", "JointTable", "LikelihoodCurve"]

# Points of the numerical grids: integrals, quantiles, maxima.
_GRID = 2001
# Points of a drawn curve.
_CURVE = 240
# Height kept above a plot for the readouts, and below it for the moving labels.
_STRIP = 0.75
_BELOW = 0.55
_AREA_OPACITY = 0.45
_DIM = 0.3


# --- shared helpers (also used by kit.estimation and kit.classif) --------------------


def _values(f: Callable[[float], float], xs: np.ndarray) -> np.ndarray:
    """``f`` at each point; ``f`` takes and returns one float."""
    return np.array([f(float(x)) for x in xs], dtype=float)


def _finite(v: float) -> float:
    return float(v) if math.isfinite(v) else 0.0


def _log(p: float) -> float:
    """log p, and −inf for p = 0 (a likelihood factor outside the support)."""
    return math.log(p) if p > 0 else -math.inf


def _decimal(value: float, decimals: int, size: float = SMALL, color=None) -> DecimalNumber:
    """A number as the kit shows it: the course's decimal separator (``style.number``),
    no thousands separator (it differs by language)."""
    kwargs = {} if color is None else {"color": color}
    return number(value, decimals, font_size=size, group_with_commas=False, **kwargs)


class _Plane(VGroup):
    """A plot window: an x-axis line and an optional y-axis line.

    The x-axis is drawn at y = 0 when 0 lies inside the y-range (an integrand
    that goes negative hangs from it), else at the bottom; likewise a shown
    y-axis at x = 0 or at the left. ``at_zero=False`` keeps both at the edges,
    for the frame of a scatter plot. Labels that follow a marker stay under
    the bottom edge, clear of the curves.

    manim's ``Axes`` cross at the origin when 0 is in range and set their
    lines there; here the ``Axes`` are built on ranges shifted to start at 0,
    serve as the coordinate system (``c2p`` shifts back) and draw the edge
    lines, and a separate line is drawn at zero when needed. ``c2p`` reads the
    current geometry, so it follows the block when it is moved or scaled.
    """

    def __init__(self, x_range, y_range, width: float, height: float, y_axis: bool = False,
                 at_zero: bool = True):
        super().__init__()
        self.x0, self.x1 = (float(v) for v in x_range)
        self.y0, self.y1 = (float(v) for v in y_range)
        if not (self.x1 > self.x0 and self.y1 > self.y0):
            raise ValueError(f"empty plot range: x {tuple(x_range)}, y {tuple(y_range)}")
        self._width = width
        muted = ROLES["muted"]
        self.axes = Axes(
            x_range=[0, self.x1 - self.x0, self.x1 - self.x0],
            y_range=[0, self.y1 - self.y0, self.y1 - self.y0],
            x_length=width, y_length=height, tips=False,
            axis_config={
                "color": muted, "include_tip": False, "include_ticks": False,
                "stroke_width": 2,
            },
        )
        if not y_axis:
            self.axes.y_axis.set_stroke(opacity=0)
        self.add(self.axes)
        if at_zero and self.y0 < 0 < self.y1:
            self.axes.x_axis.set_stroke(opacity=0)
            self.add(Line(self.c2p(self.x0, 0), self.c2p(self.x1, 0), color=muted, stroke_width=2))
        if at_zero and y_axis and self.x0 < 0 < self.x1:
            self.axes.y_axis.set_stroke(opacity=0)
            self.add(Line(self.c2p(0, self.y0), self.c2p(0, self.y1), color=muted, stroke_width=2))

    def _frame(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The scene point of (x0, y0) and the scene vectors of one unit along x and y."""
        o = self.axes.c2p(0, 0)
        return o, self.axes.c2p(1, 0) - o, self.axes.c2p(0, 1) - o

    def c2p(self, x, y) -> np.ndarray:
        """Scene point(s) of data coordinates; arrays give one point per row."""
        o, ex, ey = self._frame()
        return (
            o + np.multiply.outer(np.asarray(x, float) - self.x0, ex)
            + np.multiply.outer(np.asarray(y, float) - self.y0, ey)
        )

    def p2c(self, point) -> np.ndarray:
        """Data coordinates (x, y) of a scene point."""
        o, ex, ey = self._frame()
        dx, dy = np.linalg.solve(np.column_stack([ex[:2], ey[:2]]), np.asarray(point, float)[:2] - o[:2])
        return np.array([self.x0 + dx, self.y0 + dy])

    def zoom(self) -> float:
        """How much the plot has been scaled since it was built."""
        return self.axes.x_axis.width / self._width

    def clip_x(self, x: float) -> float:
        return min(max(x, self.x0), self.x1)

    def clip_y(self, y: np.ndarray) -> np.ndarray:
        y = np.nan_to_num(np.asarray(y, float), nan=self.y0, posinf=self.y1, neginf=self.y0)
        return np.clip(y, self.y0, self.y1)


def _polyline(plane: _Plane, xs, ys, color, width: float = 4) -> VMobject:
    curve = VMobject(stroke_color=color, stroke_width=width)
    return curve.set_points_as_corners(plane.c2p(xs, plane.clip_y(ys)))


def _pieces(plane: _Plane, xs: np.ndarray, ys: np.ndarray, color, every: int = 8) -> VGroup:
    """A curve with gaps where ``ys`` is not finite: one polyline per finite run.

    Each run keeps its end points, so a curve that starts at a cliff (a
    likelihood that is 0 below some θ) starts exactly there.
    """
    finite = np.isfinite(ys)
    edges = np.flatnonzero(np.diff(np.concatenate([[0], finite.astype(int), [0]])))
    pieces = VGroup()
    for start, stop in zip(edges[::2], edges[1::2]):
        idx = np.unique(np.append(np.arange(start, stop, every), stop - 1))
        if len(idx) >= 2:
            pieces.add(_polyline(plane, xs[idx], ys[idx], color))
    return pieces


def _graph(plane: _Plane, f, a: float, b: float, color, width: float = 4) -> VMobject:
    """The graph of ``f`` over [a, b], cut at the top and bottom of the plot."""
    xs = np.linspace(a, b, _CURVE)
    return _polyline(plane, xs, _values(f, xs), color, width)


def _area(plane: _Plane, f, a: float, b: float, color, opacity: float = _AREA_OPACITY) -> VMobject:
    """The region between the x-axis and the graph of ``f`` over [a, b]."""
    a, b = plane.clip_x(a), plane.clip_x(b)
    if b - a <= 1e-9 * (plane.x1 - plane.x0):
        return VMobject()
    xs = np.linspace(a, b, _CURVE // 2)
    points = np.vstack([
        plane.c2p(a, plane.y0)[None], plane.c2p(xs, plane.clip_y(_values(f, xs))),
        plane.c2p(b, plane.y0)[None],
    ])
    return Polygon(*points, color=color, stroke_width=0, fill_opacity=opacity)


def _vline(plane: _Plane, x: float, color, width: float = 3, dashed: bool = False,
           y_top: float | None = None) -> VMobject:
    x = plane.clip_x(x)
    start = plane.c2p(x, plane.y0)
    end = plane.c2p(x, plane.y1 if y_top is None else y_top)
    if dashed:
        if np.linalg.norm(end - start) < 0.05:
            return VMobject()
        return _Dashed(start, end, color=color, stroke_width=width, dash_length=0.08)
    return Line(start, end, color=color, stroke_width=width)


def _hline(plane: _Plane, y: float, color, width: float = 2, x_end: float | None = None) -> VMobject:
    start = plane.c2p(plane.x0, y)
    end = plane.c2p(plane.x1 if x_end is None else x_end, y)
    if np.linalg.norm(end - start) < 0.05:
        return VMobject()
    return _Dashed(start, end, color=color, stroke_width=width, dash_length=0.08)


def _fade_with(mob: VMobject, opacity: Callable[[], float]) -> VMobject:
    """Fade ``mob`` with ``opacity()``, applied only when it changes, as in ``_Readout``.

    The last value applied is shared with the copies a ``FadeIn`` makes, so a
    faded copy is left as it is.
    """
    applied: list[float | None] = [None]

    def follow(m: VMobject) -> None:
        value = opacity()
        if value != applied[0]:
            applied[0] = value
            m.set_opacity(value)

    mob.add_updater(follow)
    follow(mob)
    return mob


def _value_label(plane: _Plane, value: Callable[[], float], color, decimals: int = 2,
                 opacity: Callable[[], float] | None = None) -> DecimalNumber:
    """A number that follows ``value()`` along the bottom of the plot, just below it,
    faded by ``opacity()`` if given. At an end of the plot it stops within the plot's
    width rather than hang over the end."""
    label = _decimal(value(), decimals, SMALL, color)

    def follow(m: DecimalNumber) -> None:
        x = value()
        m.set_value(x)
        m.next_to(plane.c2p(plane.clip_x(x), plane.y0), DOWN, buff=0.15)
        lo, hi = plane.c2p(plane.x0, plane.y0)[0], plane.c2p(plane.x1, plane.y0)[0]
        m.shift((max(0.0, lo - m.get_left()[0]) - max(0.0, m.get_right()[0] - hi)) * RIGHT)

    label.add_updater(follow)
    follow(label)
    return label if opacity is None else _fade_with(label, opacity)


class _Readout(VGroup):
    """``label = value``: the value kept up to date, on the label's baseline.

    ``opacity`` (a ``ValueTracker``) fades the whole readout; ``reveal()``
    animates it to 1. The number is placed where LaTeX would set a digit after
    the ``=``, so label and number share a baseline.

    The opacity is applied only when the tracker changes: ``FadeIn(block)``
    runs the updaters of the faded copy it starts from, and setting the
    opacity there on every frame would show the readout before the rest.

    ``widest``: the widest value it will show (a count's total). An invisible
    point at that number's right end makes the readout as wide from the start,
    so the readouts laid out after it keep their distance as it grows.

    A value that is not finite shows as an em dash in place of the number;
    with ``infinite=True`` a value of −∞ shows as ``-\\infty`` instead (a
    likelihood of 0). Both are built with the readout, transparent, so that
    they move and scale with it.
    """

    def __init__(self, label: str | None, value: Callable[[], float], color,
                 decimals: int = 2, size: float = BODY, shown: bool = True,
                 widest: float | None = None, infinite: bool = False):
        super().__init__()
        self._value = value
        self.opacity = ValueTracker(1.0 if shown else 0.0)
        self._applied: tuple | None = None
        self._set_to: float | None = None
        self.number = _decimal(_finite(value()), decimals, size, color)
        self.label = None
        if label:
            ref = tex(label, "=", "0", font_size=size)
            ref[0].set_color(color)
            self.number.align_to(ref[2], LEFT)
            self.number.shift((ref[2].get_bottom()[1] - _digit_bottom(self.number)) * UP)
            ref.remove(ref[2])
            self.label = ref
            self.add(ref)
        self.add(self.number)
        # On the "=" sign's axis (the maths axis), as LaTeX centres a dash or a minus.
        axis = self.label[1].get_y() if self.label is not None else self.number.get_y()
        self._minus_infinity = None
        if infinite:
            sign = tex(r"-\infty", font_size=size, color=color).align_to(self.number, LEFT)
            self._minus_infinity = sign.set_y(axis)
            self.add(sign)
        # Any other value that is not finite (NaN, +∞) shows as an em dash, never as an
        # empty readout.
        self._dash = tex(r"\text{---}", font_size=size, color=color).align_to(self.number, LEFT)
        self.add(self._dash.set_y(axis).set_opacity(0.0))
        if widest is not None:
            room = _decimal(widest, decimals, size).align_to(self.number, LEFT)
            self.add(VectorizedPoint(room.get_right()))
        self.add_updater(lambda m: m._refresh())
        self._refresh()

    def _refresh(self) -> None:
        value = self._value()
        if math.isfinite(value):
            if value != self._set_to:  # set_value draws the digits anew: only on a change
                # set_value restyles the digits from the number's own fill opacity.
                self.number.set_value(value)
                self._set_to = value
            kind = "number"
        elif value == -math.inf and self._minus_infinity is not None:
            kind = "minus infinity"
        else:
            kind = "dash"
        shown = self.opacity.get_value()
        state = (shown, kind)
        if state != self._applied:
            if self.label is not None:
                self.label.set_opacity(shown)
            self.number.set_opacity(shown if kind == "number" else 0.0)
            if self._minus_infinity is not None:
                self._minus_infinity.set_opacity(shown if kind == "minus infinity" else 0.0)
            self._dash.set_opacity(shown if kind == "dash" else 0.0)
            self._applied = state

    def reveal(self) -> Animation:
        return self.opacity.animate.set_value(1.0).build()


def _reveal(readouts: Sequence[_Readout]) -> Animation:
    """Bring in every readout of ``readouts`` (those shown stay as they are)."""
    return AnimationGroup(*(r.reveal() for r in readouts))


class _Strip(VGroup):
    """Readouts in a row above ``anchor``, from its left edge, numbers on one baseline.

    Left-aligned so that a number growing a digit grows into free space; the
    readouts after it move along to keep the gap ``buff`` (scaled with the
    block), so that a value growing wider never runs into the next readout. A
    block adds the strip, not its readouts, for that to run.
    """

    def __init__(self, readouts: Sequence[_Readout], anchor, buff: float = 0.7):
        super().__init__(*readouts)
        self.arrange(RIGHT, buff=buff)
        base = _digit_bottom(readouts[0].number)
        for r in readouts:
            r.shift((base - _digit_bottom(r.number)) * UP)
        self._readouts = len(readouts)
        if len(readouts) > 1:
            # Two invisible points ``buff`` apart: the gap, as the block is scaled since.
            start = readouts[0].get_left()
            self.add(VectorizedPoint(start), VectorizedPoint(start + buff * RIGHT))
            self.add_updater(lambda m: m._lay_out())
        self.next_to(anchor, UP, buff=0.3).align_to(anchor, LEFT)

    def _lay_out(self) -> None:
        readouts, (p, q) = self.submobjects[:self._readouts], self.submobjects[self._readouts:]
        for r in readouts:
            r._refresh()  # their numbers first: a group's updater runs before its parts'
        gap = float(np.linalg.norm(q.get_center() - p.get_center()))
        for before, r in zip(readouts, readouts[1:]):
            r.shift((before.get_right()[0] + gap - r.get_left()[0]) * RIGHT)


def _strip(readouts: Sequence[_Readout], anchor, buff: float = 0.7) -> _Strip:
    """The readouts in a ``_Strip`` above ``anchor``."""
    return _Strip(readouts, anchor, buff)


class _Arrivals(VGroup):
    """Items that arrive one after another as the tracker ``clock`` advances.

    ``schedule(items, data)`` adds hidden items and returns the animation of
    ``clock`` over them: within one batch of n items each item travels for a
    quarter of the batch (at least one clock unit), the starts spread evenly,
    and the batch takes n clock units. ``pose(item, datum, stage)`` sets an
    item at a stage in [0, 1] of its arrival (0 before, 1 landed), from the
    current geometry. Only items whose stage changed are posed, so landed items
    follow later moves of the block and the faded copy of a ``FadeIn`` stays
    still. Items are never animated directly: an animation on a part of a block
    makes the scene split the block and drop the updaters of its groups.
    """

    def __init__(self, pose: Callable[[VMobject, object, float], None]):
        super().__init__()
        self.clock = ValueTracker(0.0)
        self._pose = pose
        self._data: list = []
        self._stage: list[float] = []
        self._starts = np.zeros(0)
        self._ends = np.zeros(0)
        self._seen = 0.0
        self.add_updater(lambda m: m._advance())

    def schedule(self, items: Sequence[VMobject], data: Sequence, travel: float = 0.25) -> Animation:
        n = len(items)
        c0 = float(self._ends[-1]) if len(self._ends) else 0.0
        trip = max(1.0, travel * n)
        starts = c0 + np.arange(n) * ((n - trip) / (n - 1) if n > 1 else 0.0)
        self._starts = np.concatenate([self._starts, starts])
        self._ends = np.concatenate([self._ends, starts + trip])
        for item, datum in zip(items, data):
            self._pose(item, datum, 0.0)
            self._data.append(datum)
            self._stage.append(0.0)
        self.add(*items)
        return self.clock.animate(rate_func=rate_functions.linear).set_value(c0 + n).build()

    def landed(self) -> int:
        """How many items have landed at the current clock."""
        return int(np.searchsorted(self._ends, self.clock.get_value() + 1e-9, side="right"))

    def repose(self) -> None:
        """Pose every item again at its stage, after the geometry they hang on changed."""
        for item, datum, stage in zip(self.submobjects, self._data, self._stage):
            self._pose(item, datum, stage)

    def _advance(self) -> None:
        now = self.clock.get_value()
        if now == self._seen or not len(self._ends):
            return
        lo, hi = sorted((self._seen, now))
        first = int(np.searchsorted(self._ends, lo, side="left"))
        last = int(np.searchsorted(self._starts, hi, side="right"))
        for i in range(first, last):
            span = self._ends[i] - self._starts[i]
            stage = float(np.clip((now - self._starts[i]) / span, 0.0, 1.0))
            if stage != self._stage[i]:
                self._pose(self.submobjects[i], self._data[i], stage)
                self._stage[i] = stage
        self._seen = now


def _cumulative(xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """Trapezoid integral of ``ys`` from ``xs[0]`` to each ``xs[i]``."""
    return np.concatenate([[0.0], np.cumsum((ys[1:] + ys[:-1]) / 2 * np.diff(xs))])


def _quantile(xs: np.ndarray, cdf: np.ndarray, u: float) -> float:
    """The smallest grid point where ``cdf`` reaches ``u``, refined linearly."""
    if not 0 <= u <= 1:
        raise ValueError(f"a quantile level is in [0, 1], got {u}")
    i = int(np.searchsorted(cdf, u, side="left"))
    if i <= 0:
        return float(xs[0])
    if i >= len(xs):
        return float(xs[-1])
    c0, c1 = cdf[i - 1], cdf[i]
    return float(xs[i - 1] + (xs[i] - xs[i - 1]) * (u - c0) / (c1 - c0))


def _go(tracker: ValueTracker, value: float) -> Animation:
    return tracker.animate.set_value(float(value)).build()


def _largest_remainder(shares: np.ndarray, decimals: int) -> np.ndarray:
    """``shares`` (summing to 1) rounded at ``decimals`` so that the rounded values sum to 1.

    Each value is rounded down, and the units still missing go to the largest
    remainders (the first ones on a tie).
    """
    scale = 10 ** decimals
    units = np.asarray(shares, float) * scale
    base = np.floor(units + 1e-9)
    missing = int(round(scale - base.sum()))
    order = sorted(range(len(units)), key=lambda i: (-round(units[i] - base[i], 9), i))
    for i in order[:max(missing, 0)]:
        base[i] += 1
    return base / scale


# --- DensityArea ---------------------------------------------------------------------


class DensityArea(VGroup):
    """A density with the area under it shaded up to ``t``, and that area's value.

    The picture of P(X ≤ t) and of quantiles: a vertical marker at ``t`` slides
    along the axis, the shaded area follows it, and a readout shows the area,
    integrated numerically from the left end of ``x_range``. With
    ``interval=(a, b)`` the area lies between two markers ``lo`` and ``hi``
    instead, for P(a ≤ X ≤ b); their value labels sit under the markers and
    step aside, outwards, when the markers come close enough for them to touch.

    Arguments: ``pdf`` (float -> float), ``x_range`` (x0, x1), ``t`` (start of
    the marker, default the middle of the range), ``interval`` (a, b),
    ``label`` (TeX of the readout; default ``P(X \\le t)`` or
    ``P(a \\le X \\le b)``), ``decimals``, ``y_max`` (top of the plot, default
    1.1 × the highest density), ``width``, ``height``, ``show_area=True``
    (False: start with the density alone, without the area, its markers and
    their values), ``show_readout=True``.

    Trackers: ``t`` (the same tracker as ``hi``), ``lo`` (the left end of the
    area: the start of the range unless ``interval`` is given), ``hi``.
    Methods: ``probability()`` (the area now), ``quantile(u)``,
    ``to_quantile(u)`` (slides ``t`` to the u-quantile), ``to_quantiles(u_lo,
    u_hi)`` (slides ``lo`` and ``hi``), ``reveal_area()``, ``reveal_readout()``.

        area = DensityArea(lambda x: math.exp(-x * x / 2) / math.sqrt(2 * math.pi), (-4, 4))
        self.beat(1, FadeIn(area))
        self.beat(2, area.to_quantile(0.975))
    """

    def __init__(self, pdf: Callable[[float], float], x_range: tuple[float, float],
                 t: float | None = None, *, interval: tuple[float, float] | None = None,
                 label: str | None = None, decimals: int = 3, y_max: float | None = None,
                 width: float = 9.0, height: float = 4.5, show_area: bool = True,
                 show_readout: bool = True):
        super().__init__()
        model, param = ROLES["model"], ROLES["param"]
        x0, x1 = (float(v) for v in x_range)
        self._xs = np.linspace(x0, x1, _GRID)
        density = _values(pdf, self._xs)
        self._cdf = _cumulative(self._xs, density)
        top = float(y_max) if y_max is not None else 1.1 * float(density.max())
        self.axes = self.plane = _Plane((x0, x1), (0, top), width, height - _STRIP - _BELOW)
        self.curve = _polyline(self.plane, self._xs[::8], density[::8], model)

        if interval is None:
            self.lo = ValueTracker(x0)
            self.hi = ValueTracker((x0 + x1) / 2 if t is None else float(t))
            movable = [self.hi]
            label = r"P(X \le t)" if label is None else label
        else:
            self.lo, self.hi = (ValueTracker(float(v)) for v in interval)
            movable = [self.lo, self.hi]
            label = r"P(a \le X \le b)" if label is None else label
        self.t = self.hi
        # The area, its markers and their values: 0 hidden, 1 shown.
        self._area_on = ValueTracker(1.0 if show_area else 0.0)
        on = self._area_on.get_value

        def area() -> VMobject:
            if on() <= 0:
                return VMobject()
            return _area(self.plane, pdf, self.lo.get_value(), self.hi.get_value(), model,
                         _AREA_OPACITY * on())

        def marker(tr: ValueTracker) -> VMobject:
            if on() <= 0:
                return VMobject()
            return _vline(self.plane, tr.get_value(), param).set_stroke(opacity=on())

        self.area = always_redraw(area)
        self.markers = VGroup(*(always_redraw(lambda tr=tr: marker(tr)) for tr in movable))
        if len(movable) == 1:
            self.labels = VGroup(_value_label(self.plane, self.hi.get_value, param, opacity=on))
        else:
            self.labels = VGroup(_decimal(0, 2, SMALL, param), _decimal(0, 2, SMALL, param))
            self.labels.add_updater(self._place_labels)
            self._place_labels(self.labels)
            _fade_with(self.labels, on)
        self.readout = _Readout(label, self.probability, model, decimals, shown=show_readout)
        _strip([self.readout], self.plane)
        self.add(self.area, self.plane, self.curve, self.markers, self.labels, self.readout)
        self.move_to(ORIGIN)

    def _place_labels(self, labels: VGroup) -> None:
        """The values of ``lo`` and ``hi`` under their markers; when the two would touch,
        the left one moves to the left of its marker and the right one to the right.
        Both stay within the plot's width: at an edge, the label that would stick out
        comes back in and pushes the other one along."""
        plane = self.plane
        ends = sorted((self.lo.get_value(), self.hi.get_value()))
        feet = [plane.c2p(plane.clip_x(x), plane.y0) for x in ends]
        for label, x, foot in zip(labels, ends, feet):
            label.set_value(x)
            label.next_to(foot, DOWN, buff=0.15)
        left, right = labels
        if left.get_right()[0] + 0.12 > right.get_left()[0]:
            left.shift((feet[0][0] - 0.05 - left.get_right()[0]) * RIGHT)
            right.shift((feet[1][0] + 0.05 - right.get_left()[0]) * RIGHT)
        lo, hi = plane.c2p(plane.x0, plane.y0)[0], plane.c2p(plane.x1, plane.y0)[0]
        if left.get_left()[0] < lo:
            left.shift((lo - left.get_left()[0]) * RIGHT)
            right.shift(max(0.0, left.get_right()[0] + 0.1 - right.get_left()[0]) * RIGHT)
        if right.get_right()[0] > hi:
            right.shift((hi - right.get_right()[0]) * RIGHT)
            left.shift(max(0.0, left.get_right()[0] + 0.1 - right.get_left()[0]) * LEFT)

    def probability(self) -> float:
        """The shaded area: the integral of the density from ``lo`` to ``hi``."""
        lo, hi = self.lo.get_value(), self.hi.get_value()
        if hi <= lo:
            return 0.0
        return float(np.interp(hi, self._xs, self._cdf) - np.interp(lo, self._xs, self._cdf))

    def quantile(self, u: float) -> float:
        """The point where the area from the start of the range reaches ``u``."""
        return _quantile(self._xs, self._cdf, u)

    def to_quantile(self, u: float) -> Animation:
        """Slide ``t`` to the u-quantile."""
        return _go(self.t, self.quantile(u))

    def to_quantiles(self, u_lo: float, u_hi: float) -> Animation:
        """Slide ``lo`` and ``hi`` to two quantiles (an interval of probability u_hi − u_lo)."""
        return AnimationGroup(_go(self.lo, self.quantile(u_lo)), _go(self.hi, self.quantile(u_hi)))

    def reveal_area(self) -> Animation:
        """Bring in the area, its markers and their values."""
        return _go(self._area_on, 1.0)

    def reveal_readout(self) -> Animation:
        return self.readout.reveal()


# --- CdfTrace ------------------------------------------------------------------------


class CdfTrace(VGroup):
    """A density above its distribution function, one marker driving both.

    As ``t`` slides, the area under the density up to ``t`` is shaded in the
    upper plot, and in the lower plot the distribution function is drawn up to
    ``t``, with a point at (t, F(t)) whose height is that area. A readout shows
    F(t). The whole of F stays faintly visible as a guide.

    Arguments: ``pdf``, ``cdf`` (float -> float; ``None`` integrates ``pdf``
    numerically from the start of the range), ``x_range``, ``t`` (start, default
    the start of the range), ``label`` (TeX, default ``F(t)``), ``decimals``,
    ``y_max`` (top of the density plot), ``width``, ``height`` (default 6.3, so
    that each of the two plots is 2.3 tall), ``show_readout=True``.

    Plots: ``axes`` (also ``density_plane``) above, ``cdf_plane`` below.
    Tracker: ``t``. Methods: ``cdf(x)``, ``trace(to=None)`` (slides ``t`` to
    ``to``, by default the end of the range), ``to_quantile(u)``,
    ``reveal_readout()``.

        trace = CdfTrace(pdf, cdf, (-4, 4))
        self.beat(1, FadeIn(trace))
        self.beat(2, trace.trace())
    """

    def __init__(self, pdf: Callable[[float], float], cdf: Callable[[float], float] | None,
                 x_range: tuple[float, float], t: float | None = None, *,
                 label: str = "F(t)", decimals: int = 3, y_max: float | None = None,
                 width: float = 9.0, height: float = 6.3, show_readout: bool = True):
        super().__init__()
        model, param, muted = ROLES["model"], ROLES["param"], ROLES["muted"]
        x0, x1 = (float(v) for v in x_range)
        self._xs = np.linspace(x0, x1, _GRID)
        density = _values(pdf, self._xs)
        self._F = _values(cdf, self._xs) if cdf is not None else _cumulative(self._xs, density)
        self._cdf = cdf
        top = float(y_max) if y_max is not None else 1.1 * float(density.max())
        gap = 0.35
        h = (height - _STRIP - _BELOW - gap) / 2
        self.density_plane = _Plane((x0, x1), (0, top), width, h)
        self.cdf_plane = _Plane((x0, x1), (0, 1.1), width, h)
        self.axes = self.density_plane  # the main (upper) plot
        self.cdf_plane.next_to(self.density_plane, DOWN, buff=gap)
        self.t = ValueTracker(x0 if t is None else float(t))
        up, low = self.density_plane, self.cdf_plane

        self.density = _polyline(up, self._xs[::8], density[::8], model)
        self.area = always_redraw(lambda: _area(up, pdf, x0, self.t.get_value(), model))
        guide = _polyline(low, self._xs[::8], self._F[::8], muted, width=2).set_stroke(opacity=0.6)
        one = _hline(low, 1.0, muted).set_stroke(opacity=0.6)
        one_label = _decimal(1, 0, SMALL, muted)
        one_label.next_to(low.c2p(x0, 1.0), LEFT, buff=0.15)

        def traced() -> VMobject:
            t = low.clip_x(self.t.get_value())
            n = max(2, int(np.searchsorted(self._xs, t)))
            xs = np.append(self._xs[:n:8], t)
            return _polyline(low, xs, np.append(self._F[:n:8], self.cdf(t)), model)

        def level() -> VGroup:
            t = low.clip_x(self.t.get_value())
            f = self.cdf(t)
            return VGroup(
                _hline(low, f, model, x_end=t),
                Line(low.c2p(t, 0), low.c2p(t, f), color=model, stroke_width=5),
                Dot(low.c2p(t, f), radius=0.08, color=model),
            )

        self.trace_curve = always_redraw(traced)
        self.point = always_redraw(level)
        self.marker = always_redraw(lambda: Line(
            low.c2p(low.clip_x(self.t.get_value()), 0),
            up.c2p(up.clip_x(self.t.get_value()), top),
            color=param, stroke_width=3))
        self.label = _value_label(low, self.t.get_value, param)
        self.readout = _Readout(label, lambda: self.cdf(self.t.get_value()), model, decimals,
                                shown=show_readout)
        _strip([self.readout], up)
        self.add(self.area, up, low, self.density, guide, one, one_label,
                 self.trace_curve, self.marker, self.point, self.label, self.readout)
        self.move_to(ORIGIN)

    def cdf(self, x: float) -> float:
        """F(x): the given ``cdf``, or the integral of the density from the start of the range."""
        if self._cdf is not None:
            return float(self._cdf(float(x)))
        return float(np.interp(x, self._xs, self._F))

    def trace(self, to: float | None = None) -> Animation:
        """Slide ``t`` to ``to`` (default: the end of the range)."""
        return _go(self.t, self._xs[-1] if to is None else to)

    def to_quantile(self, u: float) -> Animation:
        """Slide ``t`` to the point where F reaches ``u``."""
        return _go(self.t, _quantile(self._xs, np.maximum.accumulate(self._F), u))

    def reveal_readout(self) -> Animation:
        return self.readout.reveal()


# --- DiscreteLaw ---------------------------------------------------------------------

# At most this many of the draws of one sample() are shown falling; all count.
_MAX_DROPS = 60


class DiscreteLaw(VGroup):
    """The stick plot of a discrete law: one stick of height P(X = x) per value.

    ``highlight(event)`` colours the sticks of an event and shows its
    probability; ``reveal_mean()`` slides a balance-point marker in to the
    expectation and shows its value; ``sample(n, rng)`` drops n draws onto the sticks and grows
    frequency bars behind them, so frequencies can be compared with
    probabilities. Bars taller than the plot are cut at its top.

    Arguments: ``values``, ``probs`` (same length, probabilities summing to 1
    within 1e-6; they are rescaled to sum to 1 exactly),
    ``event_label`` (TeX, default ``P(A)``), ``mean_label`` (default
    ``\\mathbb{E}[X]``), ``count_label`` (default ``n``), ``decimals``,
    ``y_max`` (default 1.25 × the largest probability), ``width``, ``height``,
    ``show_mean=False`` (start with the marker at the expectation and its
    readout), ``show_readout=False`` (start with the three readouts, which
    the steps bring in otherwise).

    State: ``counts`` (draws so far per value). Methods: ``highlight(event)``
    (``event`` is a predicate on values or a collection of values),
    ``reveal_mean()`` (``show_mean()`` is the same), ``reveal_readout()``,
    ``sample(n, rng)`` (draws with ``rng.choice(len(values), size=n,
    p=probs)``), ``frequencies()``.

        law = DiscreteLaw([0, 1, 2, 3], [0.125, 0.375, 0.375, 0.125])
        self.beat(1, FadeIn(law))
        self.beat(2, law.highlight(lambda k: k >= 2))
    """

    def __init__(self, values: Sequence[float], probs: Sequence[float], *,
                 event_label: str = "P(A)", mean_label: str = r"\mathbb{E}[X]",
                 count_label: str = "n", decimals: int = 3, y_max: float | None = None,
                 width: float = 9.0, height: float = 4.5, show_mean: bool = False,
                 show_readout: bool = False):
        super().__init__()
        values = np.asarray(values, float)
        probs = np.asarray(probs, float)
        if values.ndim != 1 or values.shape != probs.shape or len(values) == 0:
            raise ValueError("values and probs are two lists of the same non-zero length")
        if len(np.unique(values)) != len(values):
            raise ValueError("the values of a law are distinct")
        if (probs < 0).any() or abs(probs.sum() - 1) > 1e-6:
            raise ValueError(f"probabilities are >= 0 and sum to 1, got sum {probs.sum():g}")
        # Exactly 1, as rng.choice wants: the check above allows rounding in the input.
        probs = probs / probs.sum()
        self.values, self.probs = values, probs
        self.mean = float(values @ probs)
        self.counts = np.zeros(len(values), dtype=int)
        param, data = ROLES["param"], ROLES["data"]

        spacing = float(np.diff(np.sort(values)).min()) if len(values) > 1 else 1.0
        self._spacing = spacing
        top = float(y_max) if y_max is not None else 1.25 * float(probs.max())
        self.axes = self.plane = plane = _Plane(
            (values.min() - 0.7 * spacing, values.max() + 0.7 * spacing), (0, top),
            width, height - _STRIP - _BELOW)

        self._freq = [ValueTracker(0.0) for _ in values]
        self.bars = always_redraw(lambda: VGroup(*(
            self._bar(v, f.get_value(), data) for v, f in zip(values, self._freq)
        )))
        # How much each stick is highlighted, 0 to 1.
        self._lit = [ValueTracker(0.0) for _ in values]
        self.sticks = always_redraw(lambda: VGroup(*(
            self._stick(v, p, lit.get_value()) for v, p, lit in zip(values, probs, self._lit)
        )))
        integral = bool(np.all(values == np.round(values)))
        every = math.ceil(len(values) / 12)
        self.value_labels = VGroup(*(
            _decimal(v, 0 if integral else 2)
            .next_to(plane.c2p(v, 0), DOWN, buff=0.32)
            for v in values[::every]
        ))

        self._p_event = ValueTracker(0.0)
        self._n = ValueTracker(0.0)
        self._mean_x = ValueTracker(plane.x0)
        self._mean_on = ValueTracker(1.0 if show_mean else 0.0)
        self.mean_marker = always_redraw(self._fulcrum)
        self.event_readout = _Readout(event_label, self._p_event.get_value, ROLES["highlight"],
                                      decimals, shown=show_readout)
        self.mean_readout = _Readout(mean_label, lambda: self.mean, param, decimals,
                                     shown=show_readout or show_mean)
        self.count_readout = _Readout(count_label, self._n.get_value, data, 0, shown=show_readout)
        self.readouts = [self.event_readout, self.mean_readout, self.count_readout]
        self.add(self.bars, plane, self.sticks, self.value_labels, self.mean_marker,
                 _strip(self.readouts, plane))
        self.move_to(ORIGIN)
        if show_mean:  # placed as the marker leaves it, the block where it would be
            self._mean_x.set_value(self.mean)
            self.mean_marker.update()

    def _stick(self, v: float, p: float, lit: float) -> VGroup:
        color = interpolate_color(ManimColor(ROLES["model"]), ManimColor(ROLES["highlight"]), lit)
        top = self.plane.c2p(v, p)
        return VGroup(Line(self.plane.c2p(v, 0), top, stroke_width=6),
                      Dot(top, radius=0.08 * self.plane.zoom())).set_color(color)

    def _bar(self, v: float, f: float, color) -> VMobject:
        plane = self.plane
        f = min(f, plane.y1)
        half = 0.3 * self._spacing
        if f <= 0:
            return VMobject()
        return Polygon(plane.c2p(v - half, 0), plane.c2p(v + half, 0),
                       plane.c2p(v + half, f), plane.c2p(v - half, f),
                       color=color, fill_opacity=0.35, stroke_width=2)

    def _fulcrum(self) -> VGroup:
        plane, on = self.plane, self._mean_on.get_value()
        x = plane.clip_x(self._mean_x.get_value())
        apex = plane.c2p(x, plane.y0)
        size = 0.22 * plane.zoom()
        tri = Polygon(apex, apex + size * (DOWN + 0.6 * LEFT), apex + size * (DOWN + 0.6 * RIGHT),
                      color=ROLES["param"], fill_opacity=on, stroke_width=0)
        line = _vline(plane, x, ROLES["param"], width=2, dashed=True)
        return VGroup(tri, line.set_stroke(opacity=on))

    def _mask(self, event) -> np.ndarray:
        if callable(event):
            return np.array([bool(event(float(v))) for v in self.values])
        chosen = np.asarray(list(event), float)
        return np.isin(self.values, chosen)

    def frequencies(self) -> np.ndarray:
        """Relative frequencies of the draws so far (zeros before any draw)."""
        total = self.counts.sum()
        return self.counts / total if total else np.zeros(len(self.values))

    def highlight(self, event: Callable[[float], bool] | Iterable[float]) -> Animation:
        """Colour the sticks of ``event`` and show P(event); others go back to normal."""
        mask = self._mask(event)
        return AnimationGroup(
            *(_go(lit, 1.0 if m else 0.0) for lit, m in zip(self._lit, mask)),
            _go(self._p_event, float(self.probs[mask].sum())),
            self.event_readout.reveal(),
        )

    def reveal_mean(self) -> Animation:
        """Bring the expectation marker in from the left and slide it to E[X]."""
        return Succession(
            AnimationGroup(_go(self._mean_on, 1.0), self.mean_readout.reveal()),
            _go(self._mean_x, self.mean),
        )

    show_mean = reveal_mean

    def reveal_readout(self) -> Animation:
        """Bring in the three readouts: P(event), the expectation and the count."""
        return _reveal(self.readouts)

    def sample(self, n: int, rng: np.random.Generator) -> Animation:
        """Draw ``n`` values; drop them onto the sticks and update the frequency bars."""
        draws = rng.choice(len(self.values), size=int(n), p=self.probs)
        self.counts += np.bincount(draws, minlength=len(self.values))
        freqs = self.frequencies()
        plane, data = self.plane, ROLES["data"]
        dots = []
        for i in draws[:_MAX_DROPS]:
            v = self.values[i]
            land = plane.c2p(v, min(freqs[i], plane.y1))
            dot = Dot(land, radius=0.07 * plane.zoom(), color=data)
            dots.append((dot, plane.c2p(v, plane.y1) - land))
        falls = LaggedStart(
            *(FadeIn(d, shift=-drop, rate_func=rate_functions.rush_into) for d, drop in dots),
            lag_ratio=min(1.0, 3 / max(len(dots) - 1, 1)), run_time=2,
        )
        settle = AnimationGroup(
            *(_go(f, v) for f, v in zip(self._freq, freqs)),
            *(FadeOut(d) for d, _ in dots),
            _go(self._n, float(self.counts.sum())),
            self.count_readout.reveal(),
        )
        return Succession(falls, settle)


# --- JointTable ----------------------------------------------------------------------


class _Cell(VGroup):
    """A table cell: a box and a centred number, driven by trackers.

    ``value`` (the number, unless ``source`` gives it), ``shown`` (box and
    number), ``emphasis`` (the number only, to dim it), ``flight`` (the number
    only, a second factor that a passing animation uses without touching
    ``emphasis``) and ``fill`` (the box's fill opacity, in ``fill_color``).
    Styles are applied only when a tracker changes, as in ``_Readout``. Shared
    with ``kit.classif``.
    """

    def __init__(self, width: float, height: float, value: float, decimals: int,
                 size: float, *, shown: bool = True, fill_color=None,
                 source: Callable[[], float] | None = None):
        super().__init__()
        self.box = Rectangle(
            width=width, height=height, stroke_color=ROLES["muted"], stroke_width=2,
            fill_color=ROLES["highlight"] if fill_color is None else fill_color, fill_opacity=0)
        self.value = ValueTracker(float(value))
        self.shown = ValueTracker(1.0 if shown else 0.0)
        self.emphasis = ValueTracker(1.0)
        self.flight = ValueTracker(1.0)
        self.fill = ValueTracker(0.0)
        self._source = source if source is not None else self.value.get_value
        self._applied: tuple[float, float, float, float] | None = None
        self.number = _decimal(value, decimals, size)
        self.add(self.box, self.number)
        self.add_updater(lambda m: m._refresh())
        self._refresh()

    def _refresh(self) -> None:
        self.number.set_value(self._source())
        self.number.move_to(self.box)
        style = (self.shown.get_value(), self.emphasis.get_value(), self.flight.get_value(),
                 self.fill.get_value())
        if style != self._applied:
            shown, emphasis, flight, fill = style
            self.number.set_opacity(shown * emphasis * flight)
            self.box.set_stroke(opacity=shown).set_fill(opacity=fill)
            self._applied = style


def _fly(number: DecimalNumber, value: float, target: np.ndarray, aside: np.ndarray,
         window: tuple[float, float]) -> Animation:
    """A copy of ``number`` showing ``value``, at full opacity whatever the cell's, flies
    to ``target``
    during ``window`` (start and end, as fractions of the animation): it steps
    ``aside`` off its line first, crosses, and comes back down onto ``target``, so that
    it passes between the numbers of its row (or column) and not over them. It fades
    in as it steps off its cell, shrinks to 0.6 on the way and fades out as it lands;
    it does not show outside its window.
    """
    smooth = rate_functions.smooth
    copy = number.copy().clear_updaters()
    start = copy.get_center()
    copy.set_value(value).move_to(start).set_opacity(0.0)
    height = copy.height
    begin, end = window

    def go(m: VMobject, alpha: float) -> None:
        a = (alpha - begin) / (end - begin)
        if not 0 <= a <= 1:
            m.set_opacity(0.0)
            return
        off = smooth(min(1.0, a / 0.2)) * smooth(min(1.0, (1 - a) / 0.2))
        across = smooth(float(np.clip((a - 0.15) / 0.7, 0.0, 1.0)))
        m.scale_to_fit_height(height * (1 - 0.4 * a))
        m.move_to(start + (target - start) * across + aside * off)
        # Fades in as it leaves its cell and out as it lands.
        m.set_opacity(min(1.0, a / 0.2, (1 - a) / 0.25))

    return UpdateFromAlphaFunc(copy, go, rate_func=rate_functions.linear, remover=True)


class JointTable(VGroup):
    """The table of a joint law P(X = x_i, Y = y_j), with its margins and conditionals.

    ``marginal(axis)`` slides copies of the cells' numbers into the margin one
    after another, between the rows (or columns) rather than over the numbers,
    while the table's own numbers dim; then the sums appear there (the law of
    one variable). After ``condition()`` it goes back to the joint law first, as
    ``reset()``, since the margins sum the joint law: three steps (back to the
    joint law, the copies sliding, the sums) in the beat's run time instead of
    two, so give that beat more time. ``condition(axis, index)`` picks one row
    or column, dims the rest and renormalises the picked line into a conditional
    law, rounded at ``decimals`` by largest remainder so that the numbers shown
    add up to 1 as shown; ``reset()`` goes back to the joint law.

    Arguments: ``table`` (k × m probabilities), ``row_labels`` (k TeX strings:
    the values of X), ``col_labels`` (m TeX strings: the values of Y),
    ``row_title``, ``col_title`` (TeX of X and Y, shown in the corner as
    ``X \\backslash Y``; default none), ``decimals``, ``width``, ``height``.

    Methods: ``marginal(axis)`` (as numpy's ``table.sum(axis)``: axis 0 sums
    each column into a margin row below, axis 1 each row into a margin column
    on the right), ``condition(axis, index)`` (as ``np.take(table, index,
    axis)``: axis 0 picks a row, the law of Y given X = x_index; axis 1 a
    column), ``reset()``.

        joint = JointTable([[0.1, 0.2], [0.3, 0.4]], ["0", "1"], ["0", "1"], row_title="X", col_title="Y")
        self.beat(1, FadeIn(joint))
        self.beat(2, joint.marginal(1))
    """

    def __init__(self, table, row_labels: Sequence[str], col_labels: Sequence[str], *,
                 row_title: str | None = None, col_title: str | None = None,
                 decimals: int = 2, width: float = 9.0, height: float = 4.5):
        super().__init__()
        self.table = table = np.asarray(table, float)
        if table.ndim != 2 or table.shape != (len(row_labels), len(col_labels)):
            raise ValueError(
                f"table is {table.shape}, labels are {len(row_labels)} rows × {len(col_labels)} columns")
        k, m = table.shape
        self._decimals = decimals
        # Set by condition(), cleared by reset(): what marginal() must undo first.
        self._conditioned = False
        cw = min(width / (m + 2.3), 1.8)
        ch = min(height / (k + 2.3), 0.9)
        size = BODY if ch >= 0.7 else SMALL
        gap = 0.2

        def at(row: float, col: float):
            return col * cw * RIGHT + row * ch * DOWN

        self.cells = [[_Cell(cw, ch, table[i, j], decimals, size).move_to(at(i + 1, j + 1))
                       for j in range(m)] for i in range(k)]
        # margins[0]: the column sums, in a row below; margins[1]: the row sums, on the right.
        self.margins = {
            0: [_Cell(cw, ch, s, decimals, size, shown=False).move_to(at(k + 1, j + 1) + gap * DOWN)
                for j, s in enumerate(table.sum(axis=0))],
            1: [_Cell(cw, ch, s, decimals, size, shown=False).move_to(at(i + 1, m + 1) + gap * RIGHT)
                for i, s in enumerate(table.sum(axis=1))],
        }
        self.row_labels = VGroup(*(tex(str(s), font_size=size).move_to(at(i + 1, 0))
                                   for i, s in enumerate(row_labels)))
        self.col_labels = VGroup(*(tex(str(s), font_size=size).move_to(at(0, j + 1))
                                   for j, s in enumerate(col_labels)))
        self.add(*(c for row in self.cells for c in row), *self.margins[0], *self.margins[1],
                 self.row_labels, self.col_labels)
        if row_title or col_title:
            corner = tex(rf"{row_title or ''} \backslash {col_title or ''}", font_size=size)
            self.add(corner.move_to(at(0, 0)))
        self.move_to([0, 0, 0])

    def marginal(self, axis: int) -> Animation:
        """Slide the numbers into the margin sums of ``axis`` (as ``table.sum(axis)``).

        After ``condition()``, the joint law comes back first: three steps in the same
        run time instead of two, so give that beat more time.
        """
        if axis not in (0, 1):
            raise ValueError("axis is 0 (column sums, below) or 1 (row sums, on the right)")
        k, m = self.table.shape
        cells = [c for row in self.cells for c in row]
        box = self.cells[0][0].box
        # Half a cell off the line: on the border between two rows (or two columns).
        aside = box.height / 2 * UP if axis == 1 else box.width / 2 * RIGHT
        flights, reveals = [], []
        for idx, target in enumerate(self.margins[axis]):
            sources = [self.cells[i][idx] for i in range(k)] if axis == 0 else self.cells[idx]
            # The joint law's numbers, whatever the cells show (a conditional law).
            values = np.take(self.table, idx, axis=1 - axis)
            # One after another, the nearest first: a copy lands and fades before the
            # next one comes close, so that the copies never pile up.
            n = len(sources)
            step = 0.5 / (n - 1) if n > 1 else 0.0
            for order, (c, value) in enumerate(reversed(list(zip(sources, values)))):
                window = (order * step, order * step + 1 - (n - 1) * step)
                flights.append(_fly(c.number, value, target.box.get_center(), aside, window))
            reveals.append(_go(target.shown, 1.0))
        leave = AnimationGroup(*(_go(c.flight, 0.3) for c in cells), *flights)
        land = AnimationGroup(*reveals, *(_go(c.flight, 1.0) for c in cells))
        steps = [self.reset()] if self._conditioned else []
        return AnimationGroup(*steps, leave, land, lag_ratio=1.0)

    def _set(self, cell: _Cell, value: float, emphasis: float, fill: float) -> list[Animation]:
        return [_go(cell.value, value), _go(cell.emphasis, emphasis), _go(cell.fill, fill)]

    def condition(self, axis: int, index: int) -> Animation:
        """Pick row ``index`` (axis 0) or column ``index`` (axis 1) and renormalise it."""
        if axis not in (0, 1):
            raise ValueError("axis is 0 (a row: the law of Y given X) or 1 (a column)")
        line = np.take(self.table, index, axis=axis)
        total = float(line.sum())
        if total <= 0:
            raise ValueError(f"line {index} of axis {axis} has probability 0: nothing to condition on")
        shown = _largest_remainder(line / total, self._decimals)
        self._conditioned = True
        anims: list[Animation] = []
        k, m = self.table.shape
        for i in range(k):
            for j in range(m):
                picked = (i if axis == 0 else j) == index
                p = self.table[i, j]
                anims += self._set(self.cells[i][j], shown[j if axis == 0 else i] if picked else p,
                                   1.0 if picked else _DIM, 0.25 if picked else 0.0)
        # The margin of the picked line sums the conditional law: 1.
        sums = {0: self.table.sum(axis=0), 1: self.table.sum(axis=1)}
        for side in (0, 1):
            for idx, cell in enumerate(self.margins[side]):
                picked = side != axis and idx == index
                anims += self._set(cell, 1.0 if picked else sums[side][idx],
                                   1.0 if picked else _DIM, 0.0)
        return AnimationGroup(*anims)

    def reset(self) -> Animation:
        """Back to the joint law: every cell at its probability, nothing dimmed."""
        self._conditioned = False
        sums = {0: self.table.sum(axis=0), 1: self.table.sum(axis=1)}
        anims: list[Animation] = []
        for i, row in enumerate(self.cells):
            for j, cell in enumerate(row):
                anims += self._set(cell, self.table[i, j], 1.0, 0.0)
        for side in (0, 1):
            for idx, cell in enumerate(self.margins[side]):
                anims += self._set(cell, sums[side][idx], 1.0, 0.0)
        return AnimationGroup(*anims)


# --- LikelihoodCurve -----------------------------------------------------------------


class LikelihoodCurve(VGroup):
    """The (log-)likelihood as a function of the parameter, with a point riding it.

    A dot at (θ, ℓ(θ)) rides the curve as ``theta`` slides; a readout shows
    ℓ(θ) and the value of θ follows the marker along the axis. ``to_max()``
    slides θ to the maximiser, found on a grid of 2001 points. With ``pdf``
    (and ``sample``) a second plot on the left shows the model density
    pdf(x, θ) over the sample's points, each joined to the curve by a stick
    whose height is its factor of the likelihood; it reshapes as θ moves.

    Where the likelihood is 0 (a sample point outside the support of
    pdf(·, θ)), ℓ is −∞: the curve has a gap there, the dot is hidden and the
    readout shows ``-\\infty``; ``to_max()`` looks only where ℓ is finite.

    Arguments: ``loglik`` (θ -> float, −inf where the likelihood is 0;
    ``None`` uses Σ log pdf(x_i, θ), with log 0 = −inf), ``theta_range``,
    ``sample`` (the data points), ``pdf`` ((x, θ) -> float), ``theta`` (start,
    default the middle of the range), ``label`` (TeX, default
    ``\\ell(\\theta)``), ``decimals``, ``y_range`` (of the likelihood plot,
    default the curve's finite range over the grid), ``x_range`` (of the data
    plot), ``density_max`` (top of the data plot), ``width``, ``height``
    (default 6 with the data plot, 4.5 without), ``show_readout=True``.

    Plots: ``axes`` (also ``plane``), the likelihood; with ``pdf``, ``data_plane``
    on the left.
    Tracker: ``theta``. Attribute: ``theta_hat`` (the grid maximiser). Methods:
    ``to_max()``, ``reveal_readout()``.

        lik = LikelihoodCurve(None, (0, 4), sample=xs, pdf=lambda x, m: math.exp(-(x - m) ** 2 / 2))
        self.beat(1, FadeIn(lik))
        self.beat(2, lik.to_max())
    """

    def __init__(self, loglik: Callable[[float], float] | None, theta_range: tuple[float, float],
                 sample: Sequence[float] | None = None, *,
                 pdf: Callable[[float, float], float] | None = None, theta: float | None = None,
                 label: str = r"\ell(\theta)", decimals: int = 2,
                 y_range: tuple[float, float] | None = None,
                 x_range: tuple[float, float] | None = None, density_max: float | None = None,
                 width: float = 9.0, height: float | None = None, show_readout: bool = True):
        super().__init__()
        if height is None:
            height = 4.5 if pdf is None else 6.0
        if pdf is not None and sample is None:
            raise ValueError("the data plot needs the sample: pass sample= with pdf=")
        if loglik is None:
            if pdf is None:
                raise ValueError("pass loglik, or pdf= and sample= to sum log pdf(x_i, theta)")
            points = [float(x) for x in sample]
            loglik = lambda th: float(sum(_log(pdf(x, th)) for x in points))  # noqa: E731
        self.loglik = loglik
        model, param, data = ROLES["model"], ROLES["param"], ROLES["data"]
        t0, t1 = (float(v) for v in theta_range)
        grid = np.linspace(t0, t1, _GRID)
        with np.errstate(divide="ignore", invalid="ignore"):
            ll = _values(loglik, grid)
        finite = np.isfinite(ll)
        if not finite.any():
            raise ValueError("the log-likelihood is not finite anywhere on theta_range")
        self.theta_hat = float(grid[np.argmax(np.where(finite, ll, -np.inf))])
        if y_range is None:
            lo, hi = float(ll[finite].min()), float(ll[finite].max())
            pad = 0.1 * (hi - lo) if hi > lo else 1.0
            y_range = (lo, hi + pad)
        plot_h = height - _STRIP - _BELOW
        w = width if pdf is None else 0.54 * width
        self.axes = self.plane = plane = _Plane((t0, t1), y_range, w, plot_h)
        self.curve = _pieces(plane, grid, ll, model)
        self.theta = ValueTracker((t0 + t1) / 2 if theta is None else float(theta))

        def rider() -> VGroup:
            th = plane.clip_x(self.theta.get_value())
            value = self.loglik(th)
            # A likelihood of 0: on the axis, transparent, rather than nothing (a part that
            # came back would be made of placeholder points, with no extent to frame).
            finite = math.isfinite(value)
            y = float(plane.clip_y(value)) if finite else plane.y0
            ride = VGroup(_vline(plane, th, param, width=2, dashed=True, y_top=y),
                          Dot(plane.c2p(th, y), radius=0.09, color=param))
            return ride if finite else ride.set_opacity(0.0)

        self.rider = always_redraw(rider)
        self.label = _value_label(plane, self.theta.get_value, param)
        self.readout = _Readout(label, lambda: self.loglik(self.theta.get_value()), model, decimals,
                                infinite=True, shown=show_readout)
        _strip([self.readout], plane)
        self.add(plane, self.curve, self.rider, self.label, self.readout)

        if pdf is not None:
            xs = np.asarray(sample, float)
            if x_range is None:
                span = float(xs.max() - xs.min()) or 1.0
                x_range = (xs.min() - 0.25 * span, xs.max() + 0.25 * span)
            if density_max is None:
                xg = np.linspace(*x_range, 121)
                peaks = [max(pdf(float(x), float(th)) for x in xg) for th in np.linspace(t0, t1, 41)]
                density_max = 1.1 * max(peaks)
            left = _Plane(x_range, (0, density_max), 0.4 * width, plot_h)
            left.next_to(plane, LEFT, buff=0.06 * width, aligned_edge=DOWN)
            self.data_plane = left
            th_now = self.theta.get_value
            self.density = always_redraw(lambda: _graph(
                left, lambda x: pdf(x, th_now()), left.x0, left.x1, model))
            self.factors = always_redraw(lambda: VGroup(*(
                Line(left.c2p(x, 0), left.c2p(x, float(left.clip_y(pdf(float(x), th_now())))),
                     color=data, stroke_width=3)
                for x in xs
            )))
            self.dots = VGroup(*(Dot(left.c2p(x, 0), radius=0.07, color=data) for x in xs))
            self.add(left, self.factors, self.density, self.dots)
        self.move_to(ORIGIN)

    def to_max(self) -> Animation:
        """Slide ``theta`` to the maximiser of the likelihood on the grid (finite values only)."""
        return _go(self.theta, self.theta_hat)

    def reveal_readout(self) -> Animation:
        return self.readout.reveal()
