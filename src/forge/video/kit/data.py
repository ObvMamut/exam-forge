"""Pictures of a data set: a histogram, a box plot, grouped bars of a two-way table.

A block that plots exposes its coordinate system as ``axes``, with ``c2p(x, y)``
and ``p2c(point)``, so that a scene can place its own marks on it.

The private helpers at the top (round axis ranges, chart axes, readouts, group
colours) are shared with the regression, clustering and optim blocks.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

import numpy as np
from manim import (
    DOWN, LEFT, RIGHT, UP, Animation, AnimationGroup, Axes, Create, DashedLine, Dot, FadeIn,
    LaggedStart, Line, MoveToTarget, NumberLine, Rectangle, Square, Succession, Transform, VGroup,
    Wait, rate_functions,
)
from manim.utils.color import manim_colors

from forge.video.style import BODY, ROLES, SMALL, _digit_bottom, fmt, number, tex, text

__all__ = ["Boxplot", "ContingencyBars", "Histogram"]


# --- helpers shared by the kit blocks of this package --------------------------------


def _step(span: float, target: int) -> float:
    """The round step (1, 2 or 5 times a power of ten) closest to ``span / target``."""
    raw = span / target
    power = 10.0 ** np.floor(np.log10(raw))
    return min((m * power for m in (1, 2, 5, 10)), key=lambda s: abs(np.log(raw / s)))


def _nice_range(lo: float, hi: float, target: int = 5) -> list[float]:
    """``[start, stop, step]`` covering ``[lo, hi]``, with round ends and a round step."""
    if hi - lo < 1e-12:
        lo, hi = lo - 1, hi + 1
    step = _step(hi - lo, target)
    start = np.floor(lo / step + 1e-9) * step
    stop = np.ceil(hi / step - 1e-9) * step
    return [round(float(start), 10), round(float(stop), 10), step]


def _places(step: float) -> int:
    """Decimal places that write every multiple of ``step`` exactly."""
    return next(p for p in range(10) if abs(round(step, p) - step) < 1e-9 * max(1.0, abs(step)))


def _digits(scale: float) -> int:
    """Decimal places that show about three significant digits of numbers near ``scale``."""
    if not np.isfinite(scale) or scale <= 0:
        return 2
    return int(np.clip(2 - np.floor(np.log10(scale)), 0, 4))


def _numbers(line: NumberLine, places: int) -> VGroup:
    """The numbers of ``line``'s ticks, as ``NumberLine.add_numbers`` places them, but
    set by ``fmt`` (the course's decimal separator); added to ``line`` as ``numbers``."""
    numbers = VGroup()
    for x in line.get_tick_range():
        label = tex(fmt(x, places), font_size=line.font_size, color=ROLES["muted"])
        label.next_to(line.number_to_point(x), line.label_direction, buff=line.line_to_number_buff)
        if x < 0 and line.label_direction[0] == 0:  # centred on the digits, not the sign
            label.shift(label[0][0].width * LEFT / 2)
        numbers.add(label)
    line.add(numbers)
    line.numbers = numbers
    return numbers


def _axes(
    x_range: Sequence[float], y_range: Sequence[float], width: float, height: float,
    *, numbers: bool = True,
) -> Axes:
    """Muted axes without tips along the left and bottom edges, numbered at ``SMALL``.

    The axes stay at the edges wherever zero is, as in a statistics chart, so
    that their numbers never sit in the middle of the picture: the axis manim
    puts through zero is kept, invisible, for ``c2p``, and a visible copy goes
    to the edge.
    """
    muted = ROLES["muted"]
    axes = Axes(
        x_range=x_range, y_range=y_range, x_length=width, y_length=height,
        axis_config={"color": muted, "include_tip": False, "stroke_width": 2, "font_size": SMALL,
                     "numbers_to_exclude": []},
    )
    ox, oy = Axes._origin_shift(x_range[:2]), Axes._origin_shift(y_range[:2])
    offsets = (
        axes.c2p(ox, y_range[0]) - axes.c2p(ox, oy),
        axes.c2p(x_range[0], oy) - axes.c2p(ox, oy),
    )
    for axis, offset in zip((axes.x_axis, axes.y_axis), offsets):
        if np.linalg.norm(offset) > 1e-9:
            shown = axis.copy().shift(offset)
            axis.set_stroke(opacity=0)
            axes.add(shown)
        else:
            shown = axis
        # At the edge, zero is a tick like any other.
        shown.remove(shown.ticks)
        shown.exclude_origin_tick = False
        shown.add_ticks()
        if numbers:
            _numbers(shown, _places(shown.x_range[2]))
    return axes


def _box(axes: Axes, x0: float, x1: float, y0: float, y1: float, **style) -> Rectangle:
    """The rectangle ``[x0, x1] x [y0, y1]`` in the coordinates of ``axes``."""
    a, b = axes.c2p(x0, y0), axes.c2p(x1, y1)
    return Rectangle(width=abs(b[0] - a[0]), height=abs(b[1] - a[1]), **style).move_to((a + b) / 2)


class _Dashed(DashedLine):
    """A ``DashedLine`` whose number of dashes does not tip with rounding noise.

    ``DashedLine`` takes ``ceil(length / dash_length * ratio)`` dashes. When that is
    a whole number, as for round sizes, a redrawn line a hair longer (its plot in the
    middle of a ``FadeIn``) gets one more dash than the copies the ``FadeIn`` made,
    and the transform fails on parts that no longer pair up. The ratio is rounded
    to 6 places before the ceiling.
    """

    def _calculate_num_dashes(self) -> int:
        return max(2, math.ceil(round(self.get_length() / self.dash_length * self.dashed_ratio, 6)))


def _clip(axes: Axes, a: float, b: float) -> tuple[float, float] | None:
    """The x interval where the line ``y = a + b x`` lies inside the axes' box; None if nowhere."""
    lo, hi = axes.x_range[:2]
    y0, y1 = axes.y_range[:2]
    if abs(b) > 1e-12:
        t0, t1 = sorted(((y0 - a) / b, (y1 - a) / b))
        lo, hi = max(lo, t0), min(hi, t1)
    elif not y0 <= a <= y1:
        return None
    return (lo, hi) if lo < hi else None


def _line(axes: Axes, a: float, b: float, **style) -> Line:
    """The line ``y = a + b x`` cut to the axes' box (invisible when it misses the box)."""
    span = _clip(axes, a, b)
    if span is None:
        p = axes.c2p(axes.x_range[0], axes.y_range[0])
        return Line(p, p, **style).set_stroke(opacity=0)
    return Line(*(axes.c2p(x, a + b * x) for x in span), **style)


def _readout(label: str, value: Callable[[], float], places: int, colour: str) -> VGroup:
    """``label = value`` at ``BODY``, the number kept up to date by an updater.

    The number takes the place of a ``0`` set in the label's own formula, so
    it sits on the label's baseline whatever the label's depth.
    """
    formula = tex(label, "=", "0", font_size=BODY)
    formula[0].set_color(colour)
    zero = formula[-1]
    shown = number(value(), places, font_size=BODY, color=colour)
    shown.move_to(zero, aligned_edge=LEFT)
    shown.shift((zero.get_bottom()[1] - _digit_bottom(shown)) * UP)
    formula.remove(zero)
    shown.add_updater(lambda m: m.set_value(value()))
    return VGroup(formula, shown)


class _CrossFade(Animation):
    """``group``, a part of a block, fades out while ``new`` fades in in its place.

    Unlike ``FadeTransform``, ``group`` stays the same object in the block and
    ends up holding ``new``'s parts, so the block keeps its structure.
    """

    def __init__(self, group: VGroup, new: VGroup, **kwargs):
        self._old, self._new = list(group.submobjects), list(new.submobjects)
        self._opacity = {
            id(m): (m.get_fill_opacity(), m.get_stroke_opacity())
            for part in self._old + self._new for m in part.family_members_with_points()
        }
        super().__init__(group, **kwargs)

    def begin(self) -> None:
        self.mobject.add(*self._new)
        super().begin()

    def interpolate_mobject(self, alpha: float) -> None:
        a = self.rate_func(alpha)
        for parts, weight in ((self._old, 1 - a), (self._new, a)):
            for m in (m for part in parts for m in part.family_members_with_points()):
                fill, stroke = self._opacity[id(m)]
                m.set_fill(opacity=fill * weight, family=False)
                m.set_stroke(opacity=stroke * weight, family=False)
        if alpha >= 1:
            self.mobject.remove(*self._old)


class _FadeAway(Animation):
    """``mob`` fades out where it is and stays in the scene, invisible.

    ``FadeOut`` removes its mobject from the scene and then restores its
    opacity; when an earlier animation's group still holds the mobject's
    parts (dots moved one by one, say), those parts would show again.
    """

    def begin(self) -> None:
        self._opacity = {
            id(m): (m.get_fill_opacity(), m.get_stroke_opacity())
            for m in self.mobject.family_members_with_points()
        }
        super().begin()

    def interpolate_mobject(self, alpha: float) -> None:
        a = 1 - self.rate_func(alpha)
        for m in self.mobject.family_members_with_points():
            fill, stroke = self._opacity[id(m)]
            m.set_fill(opacity=fill * a, family=False)
            m.set_stroke(opacity=stroke * a, family=False)


def _opacities(mob) -> list[tuple[float, float]]:
    """Fill and stroke opacity of each part of ``mob`` that has points, in family order."""
    return [(m.get_fill_opacity(), m.get_stroke_opacity()) for m in mob.family_members_with_points()]


class _Appear(Animation):
    """``mob``, hidden where it is (opacity 0), fades back to ``opacity`` (from
    ``_opacities``, taken before hiding it); from where it is now, so that a
    part already shown stays as it is.

    Not ``FadeIn``: that one brings in a mobject from outside the scene, and
    the part here is already in its block.
    """

    def __init__(self, mob, opacity: list[tuple[float, float]], **kwargs):
        self._to = opacity
        super().__init__(mob, **kwargs)

    def begin(self) -> None:
        self._from = _opacities(self.mobject)
        super().begin()

    def interpolate_mobject(self, alpha: float) -> None:
        a = self.rate_func(alpha)
        members = self.mobject.family_members_with_points()
        for m, (f0, s0), (f1, s1) in zip(members, self._from, self._to):
            m.set_fill(opacity=f0 + (f1 - f0) * a, family=False)
            m.set_stroke(opacity=s0 + (s1 - s0) * a, family=False)


def _group_colours(k: int) -> list[str]:
    """Colours of ``k`` groups: the roles ``class0``, ``class1``, then ``class2``.. when a
    course defines them, else manim colours picked to stay apart from the first two
    under colour-vision deficiency."""
    extra = [manim_colors.LIGHT_BROWN, manim_colors.TEAL_E, manim_colors.WHITE]
    if not 1 <= k <= 2 + len(extra):
        raise ValueError(f"between 1 and {2 + len(extra)} groups, not {k}")
    return [ROLES["class0"], ROLES["class1"]] + [
        ROLES.get(f"class{2 + i}", c.to_hex()) for i, c in enumerate(extra)
    ][: k - 2]


def _as_1d(values: Sequence[float]) -> np.ndarray:
    v = np.asarray(values, dtype=float).ravel()
    if v.size == 0:
        raise ValueError("no values")
    return v


# --- histogram -----------------------------------------------------------------------


class Histogram(VGroup):
    r"""A histogram whose bars rise from the axis, optionally from the data points.

    Built from ``values`` and ``bins`` (a count or the bin edges, as for
    ``np.histogram``). The block starts as the empty axes; ``grow()`` adds the
    bars. Bars are counts, or a density (total area 1) with ``density=True``,
    so that ``hist.axes.plot(pdf)`` lays a density curve over them.

    Arguments: ``values``, ``bins=10``, ``density=False``, ``width=9``,
    ``height=4.5``, ``x_label`` / ``y_label`` (LaTeX text, none by default),
    ``show_mean=False`` (start with the mean marked, as ``mark("mean")`` would).

    Attributes: ``axes``, ``bars`` (one ``Rectangle`` per bin), ``counts``,
    ``edges``, ``heights`` (counts or densities), ``markers``.

    Methods, each returning the animation:

    - ``grow(lag_ratio=0.1)``: the bars rise from zero, left to right; points
      dropped by ``from_points`` fade out as the bars cover them.
    - ``dots(seed=0)``: one ``Dot`` per value, at its own x, scattered in a
      band above the plot and its labels (a mobject to add, not an animation).
    - ``from_points(dots)``: the dots (one per value, in the order of
      ``values``) fall into their bins and pile up to the bin's height.
    - ``mark("mean" | "median", label=None)``: a dashed vertical line at the
      statistic, labelled ``$\bar x$`` / ``$\tilde x$`` by default (``""``: no label).
    - ``reveal_mean()``: ``mark("mean")``, once; nothing if the mean is marked.

    Usage, inside a ``Lesson``::

        hist = Histogram(values, bins=8); dots = hist.dots()
        self.add(hist, dots); self.beat(1, hist.from_points(dots))
        self.beat(2, hist.grow()); self.beat(3, hist.mark("mean"))
    """

    def __init__(
        self, values: Sequence[float], bins: int | Sequence[float] = 10, *,
        density: bool = False, width: float = 9.0, height: float = 4.5,
        x_label: str | None = None, y_label: str | None = None, show_mean: bool = False,
    ):
        super().__init__()
        self.values = _as_1d(values)
        self.counts, self.edges = np.histogram(self.values, bins)
        self.density = density
        self.heights = (
            np.histogram(self.values, self.edges, density=True)[0] if density
            else self.counts.astype(float)
        )
        self.axes = _axes(
            _nice_range(self.edges[0], self.edges[-1], 6),
            _nice_range(0, max(self.heights.max(), 1e-9) * 1.05, 4),
            width, height,
        )
        self.add(self.axes)
        for label, side in ((x_label, "x"), (y_label, "y")):
            if label:
                self.add(_axis_label(self.axes, label, side))
        self._style = {
            "fill_color": ROLES["data"], "fill_opacity": 0.55,
            "stroke_color": ROLES["data"], "stroke_width": 2,
        }
        self.bars = VGroup(*self._bars())
        self.markers = VGroup()
        self._fallen: VGroup | None = None
        self._marked: set[str] = set()
        if show_mean:
            self.mark("mean")  # drawn as the animation would leave it

    def _bars(self) -> list[Rectangle]:
        bars = []
        for lo, hi, h in zip(self.edges[:-1], self.edges[1:], self.heights):
            bar = _box(self.axes, lo, hi, 0, h, **self._style)
            if h == 0:  # an empty bin shows nothing, not a line along the axis
                bar.set_stroke(opacity=0)
            bars.append(bar)
        return bars

    def _bin_of(self) -> np.ndarray:
        """Bin index of each value as ``np.histogram`` counts it; -1 outside the edges."""
        i = np.searchsorted(self.edges, self.values, side="right") - 1
        i[self.values == self.edges[-1]] = len(self.counts) - 1
        i[(self.values < self.edges[0]) | (self.values > self.edges[-1])] = -1
        return i

    def dots(self, seed: int = 0) -> VGroup:
        """One dot per value, at its x, in a band above the block (axes and labels), so
        that their heights do not read as counts before they fall."""
        rng = np.random.default_rng(seed)
        base = self.get_top()[1] + 0.2
        lo, hi = self.axes.x_range[:2]
        return VGroup(*(
            Dot([self.axes.c2p(np.clip(v, lo, hi), 0)[0], base + h, 0],
                radius=0.06, color=ROLES["data"])
            for v, h in zip(self.values, rng.uniform(0.06, 0.6, self.values.size))
        ))

    def from_points(self, dots: VGroup) -> Animation:
        if len(dots) != self.values.size:
            raise ValueError(f"{len(dots)} dots for {self.values.size} values")
        bins = self._bin_of()
        unit_y = self.axes.c2p(0, 1)[1] - self.axes.c2p(0, 0)[1]
        n_in = max(int((bins >= 0).sum()), 1)
        filled = np.zeros(len(self.counts), dtype=int)
        moves = []
        for dot, b in zip(dots, bins):
            if b < 0:  # outside the bins: fades where it is
                moves.append(_FadeAway(dot))
                continue
            lo, hi = self.edges[b], self.edges[b + 1]
            per_dot = 1 / (n_in * (hi - lo)) if self.density else 1.0
            cell_h = per_dot * unit_y
            cell_w = self.axes.c2p(hi, 0)[0] - self.axes.c2p(lo, 0)[0]
            # One column while the dots stay visible; else as many columns as
            # make the cells square, so that the dots stay big enough to see.
            cols = 1 if 0.8 * min(cell_w, cell_h) >= 0.6 * dot.width else max(
                1, round(np.sqrt(cell_w / cell_h)))
            k = filled[b]
            filled[b] += 1
            row, col = divmod(k, cols)
            target = self.axes.c2p(lo, 0) + np.array([
                (col + 0.5) * cell_w / cols, (row + 0.5) * cols * cell_h, 0,
            ])
            size = min(dot.width, 0.8 * min(cell_w / cols, cols * cell_h))
            dot.generate_target()
            dot.target.set(width=size).move_to(target)
            moves.append(MoveToTarget(dot, rate_func=rate_functions.ease_in_quad))
        self._fallen = dots
        return LaggedStart(*moves, lag_ratio=3 / max(len(moves), 1))

    def grow(self, lag_ratio: float = 0.1) -> Animation:
        rises = []
        for bar, full in zip(self.bars, self._bars()):
            # Flat and outline-free until its turn comes in the lag.
            bar.become(full).stretch(0, 1, about_edge=DOWN).set_stroke(opacity=0)
            rises.append(Transform(bar, full))
        if self.bars not in self.submobjects:
            self.insert(1, self.bars)  # above the axes, under the markers
        rise = LaggedStart(*rises, lag_ratio=lag_ratio)
        if self._fallen is None:
            return rise
        fallen, self._fallen = self._fallen, None
        return AnimationGroup(rise, _FadeAway(fallen))

    def mark(self, which: str = "mean", label: str | None = None) -> Animation:
        stats = {
            "mean": (np.mean, "highlight", r"$\bar x$"),
            "median": (np.median, "param", r"$\tilde x$"),
        }
        if which not in stats:
            raise ValueError(f"mark 'mean' or 'median', not {which!r}")
        stat, role, default = stats[which]
        self._marked.add(which)
        colour = ROLES[role]
        x = float(stat(self.values))
        top = self.axes.y_range[1]
        line = DashedLine(self.axes.c2p(x, 0), self.axes.c2p(x, top), color=colour, stroke_width=4)
        marker = VGroup(line)
        intro = [Create(line)]
        label = default if label is None else label
        if label:
            tag = text(label, BODY, color=colour).next_to(line, UP, buff=0.12)
            for other in self.markers:
                if len(other) > 1 and _overlap(tag, other[1], 0.15):
                    # Too close: the two labels go to either side of their lines' tops.
                    away = RIGHT if line.get_x() >= other[0].get_x() else LEFT
                    tag.next_to(line.get_end(), away, buff=0.1)
                    intro.append(other[1].animate.next_to(other[0].get_end(), -away, buff=0.1))
            marker.add(tag)
            intro.append(FadeIn(tag, shift=0.2 * DOWN))
        if self.markers not in self.submobjects:
            self.add(self.markers)
        self.markers.add(marker)
        return AnimationGroup(*intro)

    def reveal_mean(self) -> Animation:
        """Mark the mean (``mark("mean")``), unless it is marked already."""
        return Wait() if "mean" in self._marked else self.mark("mean")


def _overlap(a, b, margin: float = 0.0) -> bool:
    """Whether the boxes of ``a`` and ``b`` come closer than ``margin``."""
    return (
        a.get_left()[0] < b.get_right()[0] + margin and b.get_left()[0] < a.get_right()[0] + margin
        and a.get_bottom()[1] < b.get_top()[1] + margin and b.get_bottom()[1] < a.get_top()[1] + margin
    )


def _axis_label(axes: Axes, label: str, side: str) -> VGroup:
    """An axis title: under the x numbers at the right end, or over the y axis."""
    tag = text(label, SMALL, color=ROLES["muted"])
    if side == "x":
        return tag.next_to(axes, DOWN, buff=0.15).align_to(axes, RIGHT)
    return tag.next_to(axes, UP, buff=0.2).align_to(axes, LEFT)


# --- box plot ------------------------------------------------------------------------


class _LineAxes:
    """A number line as a coordinate system: x along the line, y up from it, in the
    line's own unit, so that ``c2p``/``p2c`` read as on the other blocks' axes."""

    def __init__(self, line: NumberLine):
        self.line = line

    def c2p(self, x: float, y: float = 0.0) -> np.ndarray:
        return self.line.n2p(x) + y * self.line.get_unit_size() * UP

    def p2c(self, point) -> np.ndarray:
        x = self.line.p2n(point)
        return np.array([x, (np.asarray(point, float) - self.line.n2p(x))[1] / self.line.get_unit_size()])


class Boxplot(VGroup):
    r"""A horizontal box plot over a number line, built from the data points.

    The box runs from the first to the third quartile with the median inside;
    the whiskers reach the minimum and the maximum. The quartiles follow the
    definition ``method``: a ``np.quantile`` method name (default
    ``"linear"``, numpy's; ``"inverted_cdf"`` is the "first value whose
    cumulative frequency reaches q") or a function ``f(values, q) -> float``.

    Arguments: ``values``, ``method="linear"``, ``width=9``, ``box_height=0.9``,
    ``label`` (LaTeX text under the line, none by default).

    Attributes: ``five`` (min, Q1, median, Q3, max), ``line`` (the
    ``NumberLine``), ``axes`` (``c2p(x, y=0)``: x on the line, y up from it in
    the line's unit; ``p2c``), ``box``, ``median``, ``whiskers``, ``summary``
    (the three). The block starts as the bare number line.

    Methods, each returning the animation:

    - ``draw()``: the box, whiskers and median open out from the median.
    - ``dots(seed=0)``: one ``Dot`` per value, scattered above the box at its
      own x (a mobject to add, not an animation).
    - ``from_points(dots)``: the dots drop onto one line in sorted order, then
      the box is drawn around them as they fade into it.

    Usage, inside a ``Lesson``::

        box = Boxplot(values, method="inverted_cdf"); dots = box.dots()
        self.add(box, dots)
        self.beat(1, box.from_points(dots))
    """

    def __init__(
        self, values: Sequence[float], *, method: str | Callable[[np.ndarray, float], float] = "linear",
        width: float = 9.0, box_height: float = 0.9, label: str | None = None,
    ):
        super().__init__()
        self.values = _as_1d(values)
        if isinstance(method, str):
            def q(p: float) -> float:
                return float(np.quantile(self.values, p, method=method))
        else:
            def q(p: float) -> float:
                return float(method(self.values, p))
        self.five = (float(self.values.min()), q(0.25), q(0.5), q(0.75), float(self.values.max()))
        x_range = _nice_range(self.five[0], self.five[-1], 6)
        muted = ROLES["muted"]
        self.line = NumberLine(
            x_range, length=width, color=muted, include_tip=False, stroke_width=2, font_size=SMALL,
        )
        _numbers(self.line, _places(x_range[2]))
        self.axes = _LineAxes(self.line)
        self.add(self.line)
        if label:
            self.add(text(label, SMALL, color=muted).next_to(self.line, DOWN, buff=0.15)
                     .align_to(self.line, RIGHT))
        self._box_height = box_height
        self._unit = self.line.get_unit_size()
        self.summary = self._shapes()
        self.whiskers, self.box, self.median = self.summary

    def _shapes(self) -> VGroup:
        """Whiskers, box and median over the line where it is now."""
        scale = self.line.get_unit_size() / self._unit
        h = self._box_height * scale
        y = self.line.get_top()[1] + 0.4 * scale + h / 2
        lo, q1, med, q3, hi = (self.line.n2p(v)[0] for v in self.five)
        colour = ROLES["data"]
        whiskers = VGroup(
            Line([lo, y, 0], [q1, y, 0]), Line([q3, y, 0], [hi, y, 0]),
            Line([lo, y - h / 3, 0], [lo, y + h / 3, 0]), Line([hi, y - h / 3, 0], [hi, y + h / 3, 0]),
        ).set_stroke(colour, width=3)
        box = Rectangle(
            width=q3 - q1, height=h, color=colour, stroke_width=3, fill_color=colour, fill_opacity=0.2,
        ).move_to([(q1 + q3) / 2, y, 0])
        median = Line([med, y - h / 2, 0], [med, y + h / 2, 0], color=ROLES["param"], stroke_width=5)
        return VGroup(whiskers, box, median)

    def dots(self, seed: int = 0) -> VGroup:
        """One dot per value, at its x, scattered in a band above the box."""
        rng = np.random.default_rng(seed)
        base = self._shapes()[1].get_top()[1] + 0.3
        return VGroup(*(
            Dot([self.line.n2p(v)[0], base + h, 0], radius=0.06, color=ROLES["data"])
            for v, h in zip(self.values, rng.uniform(0, 1.2, self.values.size))
        ))

    def draw(self) -> Animation:
        full = self._shapes()
        if self.summary not in self.submobjects:
            # Hidden and folded onto the median, then opened out to the quartiles.
            self.summary.become(full).stretch(0, 0, about_point=self.median.get_center()).set_opacity(0)
            self.add(self.summary)
        return Transform(self.summary, full)

    def from_points(self, dots: VGroup) -> Animation:
        if len(dots) != self.values.size:
            raise ValueError(f"{len(dots)} dots for {self.values.size} values")
        reveal = self.draw()
        y = self.median.get_center()[1]
        order = np.argsort(self.values, kind="stable")
        drop = LaggedStart(*(
            dots[i].animate.move_to([self.line.n2p(self.values[i])[0], y, 0]) for i in order
        ), lag_ratio=2 / len(order))
        return Succession(drop, AnimationGroup(reveal, _FadeAway(dots)))


# --- grouped bars of a two-way table ------------------------------------------------


class ContingencyBars(VGroup):
    r"""Grouped bars of a two-way count table, as counts or as proportions within groups.

    ``table[i][j]`` counts the individuals in row category ``i`` and column
    category ``j``. Bars are grouped by row, one bar per column category,
    coloured by column (``class0``, ``class1``, ...); a legend names the
    colours. ``to_proportions()`` turns each bar into its share of its group
    (``table[i][j] / table[i].sum()``, the conditional frequencies: with the
    classes 0, 1 in the columns, P(Y = 1 | x) in ``class1``, as
    ``TwoDensities.posterior_curve``), and ``swap_grouping()`` regroups the
    same cells by column, coloured by row: the picture behind conditional
    frequencies and Simpson's paradox. With ``roles`` the colours stay with
    the columns (the class variable) through ``swap_grouping()``, so that a
    class keeps its colour.

    Arguments: ``table`` (R x C counts, up to 5 categories per variable),
    ``row_labels`` / ``col_labels`` (LaTeX text; ``$A_1$``.. / ``$B_1$``.. by
    default), ``width=9``, ``height=4.5``, ``roles`` (one role per column
    category, e.g. ``["class0", "class1"]``: its colour in both groupings, and
    the legend names the columns), ``legend="ur"`` (where the legend goes:
    ``"ur"`` and ``"ul"`` above the plot at its right or left end,
    ``"below"`` under the group names, None for no legend).

    Attributes: ``axes`` (x and y both from 0 to 1: y is the fraction of the
    axis height), ``bars`` (``bars[i][j]`` is the cell ``(i, j)`` whatever the
    grouping), ``shown`` (the R x C values the bars show now), ``y_max`` (the
    count at the top of the axis in counts mode).

    Methods, each returning the animation: ``to_proportions()``,
    ``to_counts()``, ``swap_grouping()``.

    Usage, inside a ``Lesson``::

        bars = ContingencyBars([[30, 10], [5, 25]], ["$a$", "$b$"], ["$x$", "$y$"])
        self.add(bars); self.beat(1, bars.to_proportions())
        self.beat(2, bars.swap_grouping())
    """

    def __init__(
        self, table: Sequence[Sequence[float]], row_labels: Sequence[str] | None = None,
        col_labels: Sequence[str] | None = None, *, width: float = 9.0, height: float = 4.5,
        roles: Sequence[str] | None = None, legend: str | None = "ur",
    ):
        super().__init__()
        self.table = np.asarray(table, dtype=float)
        if self.table.ndim != 2 or (self.table < 0).any() or self.table.sum() <= 0:
            raise ValueError("a two-way table of non-negative counts")
        n_rows, n_cols = self.table.shape
        if legend not in ("ur", "ul", "below", None):
            raise ValueError(f'legend is "ur", "ul", "below" or None, got {legend!r}')
        self._legend_at = legend
        if roles is not None:
            roles = list(roles)
            if len(roles) != n_cols:
                raise ValueError(f"{n_cols} roles, one per column category, got {len(roles)}")
            unknown = [r for r in roles if r not in ROLES]
            if unknown:
                raise KeyError(f"unknown role {', '.join(unknown)}: roles are {', '.join(ROLES)}")
        self._roles = roles
        self._labels = (
            list(row_labels) if row_labels is not None else [f"$A_{{{i + 1}}}$" for i in range(n_rows)],
            list(col_labels) if col_labels is not None else [f"$B_{{{j + 1}}}$" for j in range(n_cols)],
        )
        if (len(self._labels[0]), len(self._labels[1])) != self.table.shape:
            raise ValueError(f"labels for a {n_rows} x {n_cols} table")
        _group_colours(max(n_rows, n_cols))  # up to five categories
        self._count_range = _nice_range(0, self.table.max(), 4)
        self.y_max = self._count_range[1]
        self._proportions = False
        self._by_rows = True
        muted = ROLES["muted"]
        self.axes = Axes(
            x_range=[0, 1, 1], y_range=[0, 1, 1], x_length=width - 0.9, y_length=height - 1.3,
            axis_config={
                "color": muted, "include_tip": False, "stroke_width": 2, "include_ticks": False,
            },
        )
        self.y_ticks = self._ticks()
        cells = self._targets()
        self.bars = VGroup(*(VGroup(*cells[i * n_cols:(i + 1) * n_cols]) for i in range(n_rows)))
        self.group_labels, self.legend = self._labelling()
        self.add(self.axes, self.y_ticks, self.bars, self.group_labels, self.legend)

    @property
    def shown(self) -> np.ndarray:
        if not self._proportions:
            return self.table.copy()
        totals = self.table.sum(axis=1 if self._by_rows else 0, keepdims=True)
        return np.divide(self.table, totals, out=np.zeros_like(self.table), where=totals > 0)

    def _cells(self) -> list[Rectangle]:
        return [bar for row in self.bars for bar in row]

    def _targets(self) -> list[Rectangle]:
        """Where each cell's bar goes for the current mode and grouping, row-major."""
        n_rows, n_cols = self.table.shape
        groups, inner = (n_rows, n_cols) if self._by_rows else (n_cols, n_rows)
        colours = _group_colours(inner)
        heights = self.shown / (1 if self._proportions else self.y_max)
        fixed = None if self._roles is None else [ROLES[r] for r in self._roles]
        slot = 0.8 / groups / inner
        targets = []
        for i in range(n_rows):
            for j in range(n_cols):
                g, k = (i, j) if self._by_rows else (j, i)
                x0 = (g + 0.1) / groups + k * slot
                colour = colours[k] if fixed is None else fixed[j]
                targets.append(_box(
                    self.axes, x0 + 0.06 * slot, x0 + 0.94 * slot, 0, heights[i, j],
                    fill_color=colour, fill_opacity=0.7, stroke_color=colour, stroke_width=2,
                ))
        return targets

    def _ticks(self) -> VGroup:
        """Tick marks and numbers of the y axis for the current mode."""
        if self._proportions:
            values, top, places = np.arange(0, 1.001, 0.25), 1.0, 2
        else:
            start, stop, step = self._count_range
            values, top, places = np.arange(start, stop + step / 2, step), stop, _places(step)
        muted = ROLES["muted"]
        ticks = VGroup()
        for v in values:
            p = self.axes.c2p(0, v / top)
            mark = Line(p, p + 0.12 * LEFT, color=muted, stroke_width=2)
            label = tex(fmt(v, places), font_size=SMALL, color=muted)
            ticks.add(VGroup(mark, label.next_to(mark, LEFT, buff=0.1)))
        return ticks

    def _labelling(self) -> tuple[VGroup, VGroup]:
        """Group names under the groups, and the legend of the bar colours where asked."""
        outer, inner = self._labels if self._by_rows else self._labels[::-1]
        muted = ROLES["muted"]
        names = VGroup(*(
            text(s, SMALL, color=muted)
            .next_to(self.axes.c2p((g + 0.5) / len(outer), 0), DOWN, buff=0.2)
            for g, s in enumerate(outer)
        ))
        if self._legend_at is None:
            return names, VGroup()
        if self._roles is not None:  # the colours name the columns, whatever the grouping
            keys = list(zip((ROLES[r] for r in self._roles), self._labels[1]))
        else:
            keys = list(zip(_group_colours(len(inner)), inner))
        legend = VGroup(*(
            VGroup(Square(0.22, color=c, fill_opacity=0.7, stroke_width=2), text(s, SMALL))
            .arrange(RIGHT, buff=0.12)
            for c, s in keys
        )).arrange(RIGHT, buff=0.4)
        if self._legend_at == "below":
            legend.next_to(names, DOWN, buff=0.3).set_x(self.axes.get_center()[0])
        else:
            legend.next_to(self.axes, UP, buff=0.25)
            legend.align_to(self.axes, RIGHT if self._legend_at == "ur" else LEFT)
        return names, legend

    def _morph(self) -> Animation:
        anims = [Transform(bar, t) for bar, t in zip(self._cells(), self._targets())]
        return AnimationGroup(*anims)

    def to_proportions(self) -> Animation:
        return self._set_mode(True)

    def to_counts(self) -> Animation:
        return self._set_mode(False)

    def _set_mode(self, proportions: bool) -> Animation:
        self._proportions = proportions
        return AnimationGroup(self._morph(), _CrossFade(self.y_ticks, self._ticks()))

    def swap_grouping(self) -> Animation:
        self._by_rows = not self._by_rows
        names, legend = self._labelling()
        steps = [self._morph(), _CrossFade(self.group_labels, names)]
        if self._legend_at is not None:
            steps.append(_CrossFade(self.legend, legend))
        return AnimationGroup(*steps)
