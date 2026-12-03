"""Root finding and optimisation, one step at a time: Newton, bisection, gradient descent."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import contourpy  # matplotlib's contour engine
import numpy as np
from manim import (
    UP, Animation, AnimationGroup, Arrow, Axes, Create, DashedLine, Dot, FadeIn, FadeOut, GrowArrow,
    Line, Mobject, Succession, Transform, UpdateFromAlphaFunc, ValueTracker, VGroup, VMobject, Wait,
    always_redraw,
)

from forge.video.kit.data import _axes, _clip, _nice_range, _step
from forge.video.style import ROLES

__all__ = ["Dichotomy", "GradientCurve", "GradientPath", "NewtonSteps"]

Function = Callable[[float], float]


def _function_axes(
    f: Function, x_range: Sequence[float], y_range: Sequence[float] | None, width: float, height: float,
) -> Axes:
    """Axes at the plot's edges, tall enough for ``f`` over ``x_range`` and for y = 0.

    The line y = 0, where the roots are, is drawn across the plot when it is
    not the bottom edge; the numbers stay on the edges, clear of the curve.
    """
    lo, hi = x_range
    if y_range is None:
        ys = np.array([float(f(x)) for x in np.linspace(lo, hi, 201)])
        ys = ys[np.isfinite(ys)]
        y_axis = _nice_range(min(ys.min(), 0), max(ys.max(), 0), 5)
    else:
        y_axis = [y_range[0], y_range[1], _step(y_range[1] - y_range[0], 5)]
    axes = _axes(_nice_range(lo, hi, 6), y_axis, width, height)
    if y_axis[0] < 0 < y_axis[1]:
        x0, x1 = axes.x_range[:2]
        axes.add(Line(axes.c2p(x0, 0), axes.c2p(x1, 0), color=ROLES["muted"], stroke_width=2))
    return axes


def _move(mob: Mobject, point: np.ndarray, fade: bool = False) -> Animation:
    """``mob`` slides to ``point`` from wherever it is when the animation starts;
    with ``fade``, it vanishes on the way (it stays in its block, invisible)."""
    target = mob.copy().move_to(point)
    if fade:
        target.set_opacity(0)
    return Transform(mob, target)


def _grow(mob: Mobject, point: np.ndarray) -> Animation:
    """``mob``, already in its block, hidden until the animation grows it out of ``point``.

    Hidden rather than added later, so that a part drawn in a late stage of a
    ``Succession`` does not show before its stage.
    """
    full = mob.copy()
    mob.scale(0, about_point=point).set_opacity(0)
    return Transform(mob, full)


def _dashed(start: np.ndarray, end: np.ndarray, **style) -> VMobject:
    """A dashed segment; a plain invisible one when it has no length to dash."""
    if np.linalg.norm(end - start) < 1e-3:
        return Line(start, end, **style).set_stroke(opacity=0)
    return DashedLine(start, end, **style)


def _box_exit(p: np.ndarray, q: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> float:
    """The largest t in [0, 1] with p + t (q - p) inside the box [lo, hi]."""
    t = 1.0
    for i in range(len(p)):
        d = q[i] - p[i]
        if q[i] > hi[i]:
            t = min(t, (hi[i] - p[i]) / d)
        elif q[i] < lo[i]:
            t = min(t, (lo[i] - p[i]) / d)
    return max(t, 0.0)


# --- Newton --------------------------------------------------------------------------


class NewtonSteps(VGroup):
    r"""Newton's method on a curve: tangent, drop to the axis, back up to the curve.

    Finds a root of ``f``. Each ``step()`` draws the tangent at the current
    point, slides the point down the tangent to where it cuts the x axis
    (``x - f(x) / f'(x)``), then up to the curve; the tangent then greys and
    stays, with the dashed drop, as a trace. An iterate outside ``x_range``
    ends the run as in the gradient blocks: the point slides down the
    tangent to the edge of the plot and fades there, ``escaped`` turns True
    and later steps only wait. To minimise ``g``, pass ``g'`` and ``g''`` as
    ``f`` and ``df``: the curve shown is then ``g'``.

    Arguments: ``f``, ``df`` (its derivative), ``x0``, ``x_range`` (the
    curve's domain), ``y_range`` (default: from ``f`` over ``x_range``, with
    0), ``width=9``, ``height=4.5``.

    Attributes: ``axes``, ``curve``, ``point``, ``traces``, ``xs`` (the
    iterates so far), ``x`` (the current one), ``escaped``.

    Methods: ``step()`` returns the animation of one step and moves ``x`` on.
    It raises ``ValueError`` on a horizontal tangent.

    Usage, inside a ``Lesson``::

        newton = NewtonSteps(lambda x: x**2 - 2, lambda x: 2 * x, 3.0, (-1, 4))
        self.add(newton)
        for k in range(1, 4): self.beat(k, newton.step())
    """

    def __init__(
        self, f: Function, df: Function, x0: float, x_range: Sequence[float], *,
        y_range: Sequence[float] | None = None, width: float = 9.0, height: float = 4.5,
    ):
        super().__init__()
        self.f, self.df = f, df
        self.xs = [float(x0)]
        self.escaped = False
        self._domain = (float(x_range[0]), float(x_range[1]))
        self.axes = _function_axes(f, x_range, y_range, width, height)
        self.curve = self.axes.plot(f, x_range=list(x_range), color=ROLES["model"], stroke_width=4)
        self.traces = VGroup()
        self.point = Dot(self.axes.c2p(x0, f(x0)), radius=0.09, color=ROLES["param"])
        self.add(self.axes, self.curve, self.traces, self.point)

    @property
    def x(self) -> float:
        return self.xs[-1]

    def _tangent(self, x: float, nx: float, a: float, b: float) -> Line:
        """The tangent ``y = a + b t`` from the point to the axis, a quarter longer each
        way, and long enough to be seen once the steps get small."""
        reach = max(0.25 * abs(nx - x), 0.08 * (self.axes.x_range[1] - self.axes.x_range[0]))
        lo, hi = min(x, nx) - reach, max(x, nx) + reach
        inside = _clip(self.axes, a, b) or (x, x)
        lo, hi = max(lo, inside[0]), min(hi, inside[1])
        return Line(*(self.axes.c2p(t, a + b * t) for t in (lo, hi)),
                    color=ROLES["highlight"], stroke_width=3)

    def step(self) -> Animation:
        if self.escaped:
            return Wait()
        x = self.x
        fx, d = float(self.f(x)), float(self.df(x))
        if d == 0 or not np.isfinite(d):
            raise ValueError(f"horizontal tangent at x = {x:g}: Newton's step is undefined")
        nx = x - fx / d
        self.xs.append(nx)
        a, b = fx - d * x, d
        touch = self.axes.c2p(x, fx)
        tangent = self._tangent(x, nx, a, b)
        greyed = tangent.copy().set_stroke(ROLES["muted"], opacity=0.5)
        if not (np.isfinite(nx) and self._domain[0] <= nx <= self._domain[1]):
            # Out of the curve's domain: down the tangent to the plot's edge, and gone.
            self.escaped = True
            t = float(np.clip(nx, *(_clip(self.axes, a, b) or (x, x))))
            self.traces.add(tangent)
            return Succession(
                _grow(tangent, touch),
                _move(self.point, self.axes.c2p(t, a + b * t), fade=True),
                Transform(tangent, greyed),
            )
        foot, top = self.axes.c2p(nx, 0), self.axes.c2p(nx, self.f(nx))
        drop = _dashed(foot, top, color=ROLES["muted"], stroke_width=2)
        self.traces.add(tangent, drop)
        return Succession(
            _grow(tangent, touch),
            _move(self.point, foot),
            AnimationGroup(_grow(drop, foot), _move(self.point, top)),
            Transform(tangent, greyed),
        )


# --- bisection -----------------------------------------------------------------------


class Dichotomy(VGroup):
    r"""Bisection: the bracket ``[a, b]`` around a root of ``f``, halved at each step.

    The bracket is a thick segment on the x axis, with dashed lines up to
    the curve at its ends. Each ``step()`` marks the midpoint ``m`` and its
    value ``f(m)``, then moves the end on the side where the sign does not
    change to ``m``.

    Arguments: ``f``, ``a``, ``b`` (``f(a)`` and ``f(b)`` of opposite signs),
    ``x_range`` (default ``[a, b]`` widened by 15 % on each side),
    ``y_range`` (default: from ``f``, with 0), ``width=9``, ``height=4.5``.

    Attributes: ``axes``, ``curve``, ``bracket`` (redrawn from the trackers),
    the trackers ``lo`` and ``hi`` (the ends as drawn), ``a`` and ``b`` (the
    current bracket).

    Methods: ``step()`` returns the animation of one halving and updates
    ``a`` and ``b``. After a few halvings the bracket is no wider than its
    end dots: zoom in with ``self.camera.frame`` to keep following it.

    Usage, inside a ``Lesson``::

        dich = Dichotomy(lambda x: x**3 - 2, 0, 2)
        self.add(dich)
        for k in range(1, 5): self.beat(k, dich.step())
    """

    def __init__(
        self, f: Function, a: float, b: float, *, x_range: Sequence[float] | None = None,
        y_range: Sequence[float] | None = None, width: float = 9.0, height: float = 4.5,
    ):
        super().__init__()
        a, b = float(a), float(b)
        if not a < b or f(a) * f(b) > 0:
            raise ValueError("need a < b with f(a) and f(b) of opposite signs")
        self.f = f
        self._a, self._b = a, b
        self.lo, self.hi = ValueTracker(a), ValueTracker(b)
        span = b - a
        x_range = x_range or (a - 0.15 * span, b + 0.15 * span)
        self.axes = _function_axes(f, x_range, y_range, width, height)
        self.curve = self.axes.plot(f, x_range=list(x_range), color=ROLES["model"], stroke_width=4)
        self.bracket = always_redraw(self._bracket)
        self.add(self.axes, self.curve, self.bracket)

    @property
    def a(self) -> float:
        return self._a

    @property
    def b(self) -> float:
        return self._b

    def _bracket(self) -> VGroup:
        colour, muted = ROLES["param"], ROLES["muted"]
        ends = [self.lo.get_value(), self.hi.get_value()]
        feet = [self.axes.c2p(x, 0) for x in ends]
        on_curve = [self.axes.c2p(x, self.f(x)) for x in ends]
        cap = 0.18 * UP
        return VGroup(
            Line(*feet, color=colour, stroke_width=8),
            *(Line(p - cap, p + cap, color=colour, stroke_width=4) for p in feet),
            *(_dashed(p, q, color=muted, stroke_width=2) for p, q in zip(feet, on_curve)),
            *(Dot(q, radius=0.07, color=colour) for q in on_curve),
        )

    def step(self) -> Animation:
        a, b = self._a, self._b
        m = (a + b) / 2
        fm = float(self.f(m))
        keep_left = self.f(a) * fm <= 0
        self._a, self._b = (a, m) if keep_left else (m, b)
        colour = ROLES["highlight"]
        foot, value = self.axes.c2p(m, 0), self.axes.c2p(m, fm)
        line = _dashed(foot, value, color=colour, stroke_width=3)
        dot = Dot(value, radius=0.08, color=colour)
        end = self.hi if keep_left else self.lo
        return Succession(
            AnimationGroup(Create(line), FadeIn(dot)),
            AnimationGroup(end.animate.set_value(m), FadeOut(line), FadeOut(dot)),
        )


# --- gradient descent ----------------------------------------------------------------


class GradientPath(VGroup):
    r"""Gradient descent on a function of two variables, over its level lines.

    Level lines of ``f(x, y)`` (traced on a grid by matplotlib's contour
    engine) fill the plot, with the same scale on both axes so that the
    gradient is seen square to them. Each ``step()`` adds an arrow from the
    current point ``p`` to ``p - rate * grad(p)`` and moves the point. With
    too large a ``rate`` the path zigzags or leaves the plot: the arrow then
    stops at the edge where the point vanishes, ``escaped`` turns True and
    later steps only wait.

    Arguments: ``f(x, y)``, ``grad(x, y)`` (returning the two partial
    derivatives), ``start`` (x, y), ``rate``, ``x_range``, ``y_range``,
    ``levels`` (a count, spaced to give evenly spaced rings around a quadratic
    bottom, or the list of levels), ``width=9``, ``height=6.2`` (the plot
    fills that box as far as the equal scale allows).

    Attributes: ``axes``, ``level_lines`` (one mobject per level),
    ``level_values``, ``arrows``, ``point``, ``position``, ``history`` (the
    points so far), ``escaped``.

    Usage, inside a ``Lesson``, with ``f = lambda x, y: x**2 + 4*y**2`` and
    ``grad = lambda x, y: (2*x, 8*y)``::

        path = GradientPath(f, grad, (3, 1.5), 0.1, x_range=(-4, 4), y_range=(-2, 2))
        self.add(path)
        for k in range(1, 6): self.beat(k, path.step())
    """

    def __init__(
        self, f: Callable[[float, float], float], grad: Callable[[float, float], Sequence[float]],
        start: Sequence[float], rate: float, x_range: Sequence[float], y_range: Sequence[float], *,
        levels: int | Sequence[float] = 8, width: float = 9.0, height: float = 6.2,
    ):
        super().__init__()
        self.f, self.grad, self.rate = f, grad, rate
        self._lo = np.array([x_range[0], y_range[0]], dtype=float)
        self._hi = np.array([x_range[1], y_range[1]], dtype=float)
        spans = self._hi - self._lo
        unit = min(width / spans[0], height / spans[1])
        self.axes = _axes(
            [*x_range[:2], _step(spans[0], 6)], [*y_range[:2], _step(spans[1], 4)],
            spans[0] * unit, spans[1] * unit,
        )
        gx = np.linspace(x_range[0], x_range[1], 160)
        gy = np.linspace(y_range[0], y_range[1], 160)
        z = np.vectorize(lambda x, y: float(f(x, y)))(*np.meshgrid(gx, gy))
        if isinstance(levels, int):
            top = np.quantile(z, 0.9)
            levels = z.min() + (top - z.min()) * (np.arange(1, levels + 1) / levels) ** 2
        self.level_values = [float(v) for v in levels]
        contours = contourpy.contour_generator(gx, gy, z)
        self.level_lines = VGroup()
        for k, level in enumerate(self.level_values):
            line = VMobject(stroke_color=ROLES["model"], stroke_width=2,
                            stroke_opacity=0.85 - 0.5 * k / max(len(self.level_values) - 1, 1))
            for piece in contours.lines(level):
                points = [self.axes.c2p(x, y) for x, y in piece]
                line.start_new_path(points[0])
                line.add_points_as_corners(points[1:])
            self.level_lines.add(line)
        self.position = np.array(start, dtype=float)
        self.history = [self.position.copy()]
        self.escaped = False
        self.arrows = VGroup()
        self.point = Dot(self.axes.c2p(*self.position), radius=0.09, color=ROLES["param"])
        self.add(self.axes, self.level_lines, self.arrows, self.point)

    def step(self) -> Animation:
        if self.escaped:
            return Wait()
        p = self.position
        q = p - self.rate * np.asarray(self.grad(*p), dtype=float)
        shown = p + _box_exit(p, q, self._lo, self._hi) * (q - p)
        self.escaped = not np.allclose(shown, q)
        self.position = q
        self.history.append(q)
        start, end = self.axes.c2p(*p), self.axes.c2p(*shown)
        if np.linalg.norm(end - start) < 1e-3:
            return Wait()
        arrow = Arrow(start, end, buff=0, color=ROLES["param"], stroke_width=4, tip_length=0.2,
                      max_tip_length_to_length_ratio=0.3)
        self.arrows.add(arrow)
        return AnimationGroup(GrowArrow(arrow), _move(self.point, end, fade=self.escaped))


class GradientCurve(VGroup):
    r"""Gradient descent on a curve: a point rolling down ``f`` step by step.

    Each ``step()`` goes from ``x`` to ``x - rate * f'(x)``: a chord arrow
    joins the two points of the curve, the point rolls along the curve to the
    new one and leaves a muted mark behind. A small ``rate`` creeps down, a
    larger one overshoots and oscillates across the bottom, too large a one
    climbs out: the arrow stops at the edge of the plot, the point rolls
    along the curve to where the curve leaves the plot and fades there,
    ``escaped`` turns True and later steps only wait.

    Arguments: ``f``, ``df`` (its derivative), ``x0``, ``rate``, ``x_range``,
    ``y_range`` (default: from ``f``, with 0), ``width=9``, ``height=4.5``.

    Attributes: ``axes``, ``curve``, ``point``, ``arrows``, ``marks``, ``xs``
    (the iterates so far), ``x`` (the current one), ``escaped``.

    Usage, inside a ``Lesson``::

        roll = GradientCurve(lambda x: x**2, lambda x: 2 * x, 2.0, 0.8, (-3, 3))
        self.add(roll)
        for k in range(1, 6): self.beat(k, roll.step())
    """

    def __init__(
        self, f: Function, df: Function, x0: float, rate: float, x_range: Sequence[float], *,
        y_range: Sequence[float] | None = None, width: float = 9.0, height: float = 4.5,
    ):
        super().__init__()
        self.f, self.df, self.rate = f, df, rate
        self.xs = [float(x0)]
        self.escaped = False
        self.axes = _function_axes(f, x_range, y_range, width, height)
        self._lo = np.array([x_range[0], self.axes.y_range[0]], dtype=float)
        self._hi = np.array([x_range[1], self.axes.y_range[1]], dtype=float)
        self.curve = self.axes.plot(f, x_range=list(x_range), color=ROLES["model"], stroke_width=4)
        self.marks = VGroup()
        self.arrows = VGroup()
        self.point = Dot(self.axes.c2p(x0, f(x0)), radius=0.09, color=ROLES["param"])
        self.add(self.axes, self.curve, self.marks, self.arrows, self.point)

    @property
    def x(self) -> float:
        return self.xs[-1]

    def step(self) -> Animation:
        if self.escaped:
            return Wait()
        x = self.x
        nx = x - self.rate * float(self.df(x))
        self.xs.append(nx)
        p, q = np.array([x, self.f(x)], dtype=float), np.array([nx, self.f(nx)], dtype=float)
        shown = p + _box_exit(p, q, self._lo, self._hi) * (q - p)
        # Fixed now: a step built before a later one escapes must not fade.
        escapes = self.escaped = not np.allclose(shown, q)
        start, end = self.axes.c2p(*p), self.axes.c2p(*shown)
        self.marks.add(Dot(start, radius=0.05, color=ROLES["muted"]))
        if np.linalg.norm(end - start) < 1e-3:
            return Wait()
        arrow = Arrow(start, end, buff=0.12, color=ROLES["param"], stroke_width=3, tip_length=0.18,
                      max_tip_length_to_length_ratio=0.2)
        self.arrows.add(arrow)
        last = self._exit(x, nx) if escapes else nx

        def roll(m: Mobject, alpha: float) -> None:
            u = x + (last - x) * alpha
            m.move_to(self.axes.c2p(u, self.f(u)))
            if escapes:  # fades over the last part of the way out
                m.set_opacity(min(1.0, (1 - alpha) / 0.4))

        return AnimationGroup(GrowArrow(arrow), UpdateFromAlphaFunc(self.point, roll))

    def _inside(self, u: float) -> bool:
        with np.errstate(all="ignore"):
            y = float(self.f(u))
        return bool(
            self._lo[0] <= u <= self._hi[0] and np.isfinite(y) and self._lo[1] <= y <= self._hi[1]
        )

    def _exit(self, x: float, nx: float) -> float:
        """Where the curve, followed from ``x`` towards ``nx``, first leaves the plot."""
        us = np.linspace(x, nx, 401)
        out = next((k for k, u in enumerate(us) if not self._inside(u)), len(us) - 1)
        if out == 0:
            return x
        inside, outside = us[out - 1], us[out]
        for _ in range(50):
            mid = (inside + outside) / 2
            inside, outside = (mid, outside) if self._inside(mid) else (inside, mid)
        return float(inside)
