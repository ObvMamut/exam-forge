"""A straight line fitted to a scatter plot, with its residuals, their squares and their sum."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from manim import (
    Animation, AnimationGroup, Create, Dot, FadeIn, Line, Rectangle, ValueTracker, VGroup, Wait,
    always_redraw,
)

from forge.video.kit.data import _as_1d, _axes, _axis_label, _digits, _line, _nice_range, _readout
from forge.video.style import ROLES

__all__ = ["FitLine"]


def _padded(v: np.ndarray) -> tuple[float, float]:
    """The range of ``v`` widened by 4 % on each side, so that once rounded out to
    the ticks no point sits on an axis line."""
    lo, hi = float(v.min()), float(v.max())
    pad = 0.04 * (hi - lo) or 0.5
    return lo - pad, hi + pad


class FitLine(VGroup):
    r"""A scatter plot and the line ``y = a + b x``, driven by the trackers ``a`` and ``b``.

    The residual of each point (its vertical gap to the line) and, on demand,
    the square built on it follow the line as ``a`` and ``b`` move, and so does
    the readout of the sum of squared residuals: the picture of least squares.
    Squares are true squares on screen, of side the residual on the y scale,
    drawn towards the middle of the plot; residuals and squares are cut at
    the edge of the plot when the line strays far from the points.

    Arguments: ``x``, ``y`` (the data), ``a`` / ``b`` (the starting line;
    default the horizontal line at the mean of ``y``), ``width=9``,
    ``height=4.5``, ``x_label`` / ``y_label`` (LaTeX text, none by default),
    ``show_residuals=False`` / ``show_squares=False`` (start with them shown).

    Attributes: ``axes``, ``dots``, ``line``, the trackers ``a`` and ``b``,
    ``a_hat`` / ``b_hat`` (the least-squares values), ``residuals`` and
    ``squares`` (redrawn each frame, shown once introduced).

    Methods:

    - ``reveal_residuals()`` / ``reveal_squares()``: animation introducing
      them (nothing once they are shown); ``show_residuals()`` /
      ``show_squares()`` are the same.
    - ``sse(label=r"\sum e_i^2")``: a readout mobject ``label = value`` of the
      current sum of squared residuals, to place and add.
    - ``turn(slope)``: animation of the line turning to ``slope`` about the
      mean point (mean of ``x``, mean of ``y``), which the least-squares line
      goes through.
    - ``to_least_squares()``: animation of ``a`` and ``b`` to the least-squares
      line (``np.polyfit(x, y, 1)``).

    Usage, inside a ``Lesson``::

        fit = FitLine(x, y); self.add(fit, fit.sse().to_corner(UR))
        self.beat(1, fit.reveal_squares()); self.beat(2, fit.turn(0.8))
        self.beat(3, fit.to_least_squares())
    """

    def __init__(
        self, x: Sequence[float], y: Sequence[float], *, a: float | None = None,
        b: float | None = None, width: float = 9.0, height: float = 4.5,
        x_label: str | None = None, y_label: str | None = None,
        show_residuals: bool = False, show_squares: bool = False,
    ):
        super().__init__()
        self.x, self.y = _as_1d(x), _as_1d(y)
        if self.x.size != self.y.size or self.x.size < 2:
            raise ValueError("x and y need the same length, at least 2")
        self.b_hat, self.a_hat = (float(c) for c in np.polyfit(self.x, self.y, 1))
        self.a = ValueTracker(float(self.y.mean()) if a is None else a)
        self.b = ValueTracker(0.0 if b is None else b)
        self.axes = _axes(
            _nice_range(*_padded(self.x), 6), _nice_range(*_padded(self.y), 5), width, height,
        )
        self.add(self.axes)
        for label, side in ((x_label, "x"), (y_label, "y")):
            if label:
                self.add(_axis_label(self.axes, label, side))
        self.dots = VGroup(*(
            Dot(self.axes.c2p(xi, yi), radius=0.08, color=ROLES["data"])
            for xi, yi in zip(self.x, self.y)
        ))
        self.line = always_redraw(lambda: _line(
            self.axes, self.a.get_value(), self.b.get_value(), color=ROLES["model"], stroke_width=4))
        self.residuals = always_redraw(self._residuals)
        self.squares = always_redraw(self._squares)
        self.add(self.line, self.dots)
        for part, shown in ((self.residuals, show_residuals), (self.squares, show_squares)):
            if shown:
                self._show(part)

    def _fitted(self) -> np.ndarray:
        return self.a.get_value() + self.b.get_value() * self.x

    def _in_plot(self, a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The box with corners ``a`` and ``b`` (scene points) cut to the plot."""
        lo = self.axes.c2p(self.axes.x_range[0], self.axes.y_range[0])
        hi = self.axes.c2p(self.axes.x_range[1], self.axes.y_range[1])
        a, b = np.minimum(a, b), np.maximum(a, b)
        a, b = np.clip(a, lo, hi), np.clip(b, lo, hi)
        return a, b

    def _residuals(self) -> VGroup:
        colour = ROLES["error"]
        return VGroup(*(
            Line(*self._in_plot(self.axes.c2p(xi, yi), self.axes.c2p(xi, fi)),
                 color=colour, stroke_width=3)
            for xi, yi, fi in zip(self.x, self.y, self._fitted())
        ))

    def _squares(self) -> VGroup:
        """Squares on the residuals, towards the middle of the plot, cut to the plot."""
        colour = ROLES["error"]
        unit = self.axes.c2p(0, 1)[1] - self.axes.c2p(0, 0)[1]
        middle = sum(self.axes.x_range[:2]) / 2
        squares = VGroup()
        for xi, yi, fi in zip(self.x, self.y, self._fitted()):
            side = abs(yi - fi) * unit
            inward = 1 if xi <= middle else -1
            a = self.axes.c2p(xi, yi)
            lo, hi = self._in_plot(a, self.axes.c2p(xi, fi) + np.array([inward * side, 0, 0]))
            squares.add(
                Rectangle(width=hi[0] - lo[0], height=hi[1] - lo[1], color=colour, stroke_width=2,
                          fill_opacity=0.25).move_to((lo + hi) / 2)
            )
        return squares

    def _show(self, part: VGroup) -> bool:
        """Add ``part`` under the line and the dots; False if it is there already."""
        if part in self.submobjects:
            return False
        self.insert(self.submobjects.index(self.line), part)
        return True

    def reveal_residuals(self) -> Animation:
        return Create(self.residuals) if self._show(self.residuals) else Wait()

    def reveal_squares(self) -> Animation:
        return FadeIn(self.squares) if self._show(self.squares) else Wait()

    show_residuals = reveal_residuals
    show_squares = reveal_squares

    def _sse(self) -> float:
        return float(((self.y - self._fitted()) ** 2).sum())

    def sse(self, label: str = r"\sum e_i^2") -> VGroup:
        best = float(((self.y - self.a_hat - self.b_hat * self.x) ** 2).sum())
        return _readout(label, self._sse, _digits(best or self._sse()), ROLES["error"])

    def turn(self, slope: float) -> Animation:
        """The line turns about the mean point to ``slope`` (``a`` follows ``b``)."""
        pivot_x, pivot_y = float(self.x.mean()), float(self.y.mean())
        return AnimationGroup(
            self.b.animate.set_value(slope), self.a.animate.set_value(pivot_y - slope * pivot_x),
        )

    def to_least_squares(self) -> Animation:
        return AnimationGroup(
            self.a.animate.set_value(self.a_hat), self.b.animate.set_value(self.b_hat),
        )
