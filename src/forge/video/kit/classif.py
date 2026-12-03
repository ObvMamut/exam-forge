"""Classification pictures: two class densities and a threshold, k nearest
neighbours, repeated train/test splits, a confusion table and the logistic curve.

Classes are numbered 0, 1, ...; class c takes the colour of role ``class<c>``
(the course may add ``class2``... in ``video_style.yaml``; without it, classes
from 2 on borrow the ``data``, ``param`` and ``model`` colours)::

    two = TwoDensities(0, 1, 2.5, 1, pi0=0.6)
    self.beat(1, FadeIn(two), two.error())
    self.beat(2, two.to_best_threshold())
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
from manim import (
    DL, DOWN, DR, LEFT, ORIGIN, RIGHT, UL, UP, UR, Animation, AnimationGroup, Circle,
    Dot, Line, ManimColor, Square, Succession, Transform, VGroup, VMobject, ValueTracker,
    always_redraw, interpolate_color,
)

from forge.video.kit.data import _Appear, _Dashed, _opacities
from forge.video.kit.proba import (
    _BELOW, _STRIP, _Arrivals, _Cell, _area, _decimal, _fade_with, _go, _graph, _hline,
    _Plane, _Readout, _reveal, _strip, _value_label, _vline,
)
from forge.video.style import BODY, ROLES, SMALL, tex

__all__ = ["ConfusionTable", "KnnPlot", "LogisticCurve", "SplitShuffle", "TwoDensities"]

_FALLBACK = ("data", "param", "model")
# The error areas of class 0 and of class 1: one colour, two densities.
_ERROR_OPACITY = (0.6, 0.3)
# Scene units before an edge of the plot over which a threshold's value fades out.
_EDGE_FADE = 0.3


def _class_colour(c: int) -> str:
    """The colour of class ``c``: role ``class<c>``, else a role the block does not use."""
    return ROLES.get(f"class{c}") or ROLES[_FALLBACK[(c - 2) % len(_FALLBACK)]]


def _mix(a, b, t: float) -> ManimColor:
    return interpolate_color(ManimColor(a), ManimColor(b), t)


def _phi(z: float) -> float:
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


# --- TwoDensities --------------------------------------------------------------------


class TwoDensities(VGroup):
    """Two classes' weighted densities, a threshold between them, and the Bayes rule.

    The curves are π0·N(μ0, σ0²) and π1·N(μ1, σ1²) with π1 = 1 − π0. A single
    threshold classifies the points on μ1's side as 1; its two error areas are
    shaded in the error colour, class 0's (beyond it) denser than class 1's
    (before it), and ``error()`` brings in the readout of their total, in the
    same colour; the threshold, a parameter, keeps the parameter colour.
    ``to_best_threshold()`` slides it to the best single threshold: the
    crossing of the weighted densities where that error is lowest, unless
    predicting one class everywhere errs less (π1 for class 0, π0 for class
    1), as when one weighted density is above the other almost everywhere:
    then ``constant_rule`` is that class and the threshold goes to the edge
    of the plot where it calls every point of the plot that class. At an edge
    the threshold stands for ±∞: the readout is the error of predicting one
    class everywhere (π1 or π0 exactly), and no value is printed under the
    line, which has none to print; the value fades out over the last stretch
    before the edge, where it could no longer sit under the line.

    A single threshold is the Bayes rule only when the variances are equal.
    With unequal variances the weighted densities can cross twice, and the
    Bayes rule classifies 1 wherever π1·f1 > π0·f0, which no single threshold
    does: ``show_bayes_rule()`` marks every crossing, shades the Bayes error,
    the area under min(π0·f0, π1·f1), and switches the readout to the Bayes
    risk while the threshold fades out (``to_best_threshold()`` brings it
    back). With equal variances the two pictures coincide.

    With ``posterior=True`` a lower plot shows P(Y = 1 | x), in the ``class1``
    colour (as ``ContingencyBars.to_proportions()``; ``LogisticCurve`` takes a
    ``role`` to match), and its 1/2 line; the curve crosses 1/2 exactly at the
    crossings, under their marks. With ``show_posterior=False`` the block is
    laid out the same but that plot is hidden, and the threshold, the crossing
    marks and their values stop at the densities' plot; ``reveal_posterior()``
    brings the plot in and takes them down to it.

    Arguments: ``mu0``, ``s0``, ``mu1``, ``s1`` (means and standard
    deviations), ``pi0`` (prior of class 0), ``threshold`` (start, default the
    middle of the means), ``posterior``, ``x_range`` (default 3.5 σ around
    each mean), ``error_label`` (TeX, default ``P(\\hat Y \\neq Y)``),
    ``posterior_label`` (TeX, put in a corner of the posterior plot that the
    curve keeps away from; default none), ``decimals=2`` (of every number it
    prints: the threshold's value, the crossings', the error), ``width``, ``height``
    (default 6.4 with the posterior, each plot 2.4 tall; 4.5 without),
    ``show_errors=True`` (False: start without the error areas),
    ``show_threshold=True`` (False: start without the threshold, its value and
    its point on the posterior), ``show_readout=False`` (start with the error
    readout, which ``error()`` brings in otherwise), ``show_posterior=True``
    (with ``posterior=True``; False: start without the posterior plot).

    Plots: ``axes`` (also ``plane``), the densities; with the posterior,
    ``posterior_plane`` below, in ``posterior_panel`` with its 1/2 line, the
    curve ``posterior_curve`` and the label.
    Tracker: ``threshold``. Attributes: ``crossings`` (the points of the plot
    where π0·f0 = π1·f1, in closed form from a quadratic: none, one or two),
    ``bayes_risk`` (the integral of min(π0·f0, π1·f1), from normal tails),
    ``constant_rule`` (None, or the class to predict everywhere when that
    beats every crossing).
    Methods: ``error()`` (``reveal_readout()`` is the same), ``reveal_errors()``
    (the areas and the readout; ``readout=False``: the areas alone), ``reveal_threshold()``,
    ``reveal_posterior()``, ``to_best_threshold()``
    (``to_bayes()`` is an alias), ``show_bayes_rule()``, ``best_threshold()``,
    ``error_probability(t=None)``, ``posterior(x)``, ``f0(x)``, ``f1(x)``.

        two = TwoDensities(0, 1, 1, 3, pi0=0.5, posterior=True)
        self.beat(1, FadeIn(two), two.error(), two.to_best_threshold())
        self.beat(2, two.show_bayes_rule())
    """

    def __init__(self, mu0: float, s0: float, mu1: float, s1: float, pi0: float = 0.5, *,
                 threshold: float | None = None, posterior: bool = False,
                 x_range: tuple[float, float] | None = None,
                 error_label: str = r"P(\hat Y \neq Y)", posterior_label: str | None = None,
                 decimals: int = 2, width: float = 9.0, height: float | None = None,
                 show_errors: bool = True, show_threshold: bool = True, show_readout: bool = False,
                 show_posterior: bool = True):
        super().__init__()
        if s0 <= 0 or s1 <= 0:
            raise ValueError("standard deviations are > 0")
        if not 0 < pi0 < 1:
            raise ValueError(f"pi0 is in (0, 1), got {pi0}")
        if height is None:
            height = 6.4 if posterior else 4.5
        self.mu0, self.s0, self.mu1, self.s1 = (float(v) for v in (mu0, s0, mu1, s1))
        self.pi0, self.pi1 = float(pi0), 1 - float(pi0)
        self._side = 1.0 if self.mu1 >= self.mu0 else -1.0
        if x_range is None:
            x_range = (min(self.mu0 - 3.5 * self.s0, self.mu1 - 3.5 * self.s1),
                       max(self.mu0 + 3.5 * self.s0, self.mu1 + 3.5 * self.s1))
        x0, x1 = (float(v) for v in x_range)
        self._ends = (x0, x1)
        roots = self._roots()
        self.crossings = [r for r in roots if x0 <= r <= x1]
        self.bayes_risk = self._risk(roots)
        c0, c1, param, err = ROLES["class0"], ROLES["class1"], ROLES["param"], ROLES["error"]
        top = 1.12 * max(self.f0(self.mu0), self.f1(self.mu1))

        gap = 0.3
        room = height - _STRIP - _BELOW
        dens_h = (room - gap) / 2 if posterior else room
        self.axes = self.plane = plane = _Plane((x0, x1), (0, top), width, dens_h)
        self.threshold = ValueTracker(
            (self.mu0 + self.mu1) / 2 if threshold is None else float(threshold))
        # 0: the single threshold is shown; 1: the Bayes rule.
        self._rule = ValueTracker(0.0)
        # The threshold's error areas, and the threshold itself: 0 hidden, 1 shown.
        self._errors_on = ValueTracker(1.0 if show_errors else 0.0)
        self._threshold_on = ValueTracker(1.0 if show_threshold else 0.0)
        # The posterior plot: 0 hidden, 1 shown.
        self._posterior_on = ValueTracker(1.0 if posterior and show_posterior else 0.0)
        self._posterior = posterior
        t, rule = self.threshold.get_value, self._rule.get_value

        def threshold_on() -> float:
            return (1 - rule()) * self._threshold_on.get_value()

        # The redrawn parts are drawn even while hidden, transparent: a part that starts
        # empty and fills in later is made of placeholder points, with no extent a camera
        # could frame.
        def errors() -> VGroup:
            on = (1 - rule()) * self._errors_on.get_value()
            # Class 0 wrongly called 1 lies on μ1's side, class 1 wrongly called 0 on μ0's.
            ends = (t(), x1) if self._side > 0 else (x0, t())
            other = (x0, t()) if self._side > 0 else (t(), x1)
            return VGroup(_area(plane, self.f0, *ends, err, _ERROR_OPACITY[0] * on),
                          _area(plane, self.f1, *other, err, _ERROR_OPACITY[1] * on))

        def bayes_errors() -> VGroup:
            on = rule()
            cuts = [x0, *self.crossings, x1]
            parts = VGroup()
            for a, b in zip(cuts, cuts[1:]):
                # Where π0·f0 is above, x is called 0 and the error is class 1's, and back.
                f, c = (self.f1, 1) if self._h((a + b) / 2) > 0 else (self.f0, 0)
                parts.add(_area(plane, f, a, b, err, _ERROR_OPACITY[c] * on))
            return parts

        self.error_areas = always_redraw(errors)
        self.bayes_areas = always_redraw(bayes_errors)
        self.curves = VGroup(_graph(plane, self.f0, x0, x1, c0), _graph(plane, self.f1, x0, x1, c1))
        self.add(self.error_areas, self.bayes_areas, plane, self.curves)
        lowest = low = plane
        if posterior:
            low = _Plane((x0, x1), (0, 1.08), width, room - gap - dens_h)
            low.next_to(plane, DOWN, buff=gap)
            self.posterior_plane = low
            half = _hline(low, 0.5, ROLES["muted"])
            half_label = tex("1/2", font_size=SMALL, color=ROLES["muted"])
            half_label.next_to(low.c2p(x0, 0.5), LEFT, buff=0.15)
            self.posterior_curve = _graph(low, self.posterior, x0, x1, c1)
            self.posterior_panel = VGroup(low, half, half_label, self.posterior_curve)
            if posterior_label:
                self.posterior_label = tex(posterior_label, font_size=SMALL, color=c1)
                self._place_clear(self.posterior_label, low)
                self.posterior_panel.add(self.posterior_label)
            self._panel_opacity = _opacities(self.posterior_panel)
            if not show_posterior:
                self.posterior_panel.set_opacity(0)

            def posterior_dot() -> VMobject:
                # Hidden, drawn transparent: a placeholder would have no extent.
                on = threshold_on() * self._posterior_on.get_value()
                x = low.clip_x(t())
                return Dot(low.c2p(x, self.posterior(x)), radius=0.08, color=param).set_fill(opacity=on)

            self.posterior_dot = always_redraw(posterior_dot)
            self.add(self.posterior_panel, self.posterior_dot)
            lowest = low

        def bottom(x: float) -> np.ndarray:
            """The point at ``x`` on the bottom of the lowest plot shown: the posterior's
            as it comes in, the densities' while it is hidden."""
            upper = plane.c2p(plane.clip_x(x), 0)
            if lowest is plane:
                return upper
            return upper + self._posterior_on.get_value() * (lowest.c2p(lowest.clip_x(x), 0) - upper)

        def marker() -> VMobject:
            on = threshold_on()
            if on <= 0:
                return VMobject()
            x = t()
            return Line(bottom(x), plane.c2p(plane.clip_x(x), top),
                        color=param, stroke_width=3).set_stroke(opacity=on)

        def crossing_marks() -> VGroup:
            on = rule()
            marks = VGroup()
            for r in self.crossings:
                marks.add(_Dashed(bottom(r), plane.c2p(r, top), color=param,
                                  stroke_width=3, dash_length=0.1).set_stroke(opacity=on))
                if posterior:
                    marks.add(Dot(low.c2p(r, 0.5), radius=0.08, color=param)
                              .set_fill(opacity=on * self._posterior_on.get_value()))
            return marks

        self.marker = always_redraw(marker)
        self.crossing_marks = always_redraw(crossing_marks)
        def label_on() -> float:
            # Gone at an edge, where the threshold stands for ±∞ (and beyond it).
            x = t()
            if not x0 < x < x1:
                return 0.0
            left, at, right = (lowest.c2p(v, 0)[0] for v in (x0, x, x1))
            near = min(at - left, right - at)
            return threshold_on() * min(1.0, near / (_EDGE_FADE * lowest.zoom()))

        self.label = _value_label(lowest, t, param, decimals, opacity=label_on)
        # Under the lowest plot shown: up under the densities' while the posterior's is hidden.
        self.label.add_updater(lambda m: m.shift((bottom(t())[1] - lowest.c2p(x0, 0)[1]) * UP),
                               call_updater=True)

        def under(r: float):
            return lambda m: m.next_to(bottom(r), DOWN, buff=0.15)

        self.crossing_labels = VGroup(*(
            _fade_with(_decimal(r, decimals, SMALL, param).add_updater(under(r), call_updater=True), rule)
            for r in self.crossings
        ))
        if lowest is not plane:
            # The values' place under the posterior plot, kept while they sit higher: the
            # block's extent does not change as the posterior comes in.
            self.add(_decimal(0, decimals, SMALL).set_opacity(0)
                     .next_to(lowest.c2p(x0, 0), DOWN, buff=0.15))
        self.readout = _Readout(error_label, self._shown_error, err, decimals, shown=show_readout)
        _strip([self.readout], plane)
        self.add(self.marker, self.crossing_marks, self.label, self.crossing_labels, self.readout)
        self.move_to(ORIGIN)

    # -- the law

    def f0(self, x: float) -> float:
        """π0 times the density of class 0."""
        return self.pi0 * math.exp(-0.5 * ((x - self.mu0) / self.s0) ** 2) / (self.s0 * math.sqrt(2 * math.pi))

    def f1(self, x: float) -> float:
        """π1 times the density of class 1."""
        return self.pi1 * math.exp(-0.5 * ((x - self.mu1) / self.s1) ** 2) / (self.s1 * math.sqrt(2 * math.pi))

    def posterior(self, x: float) -> float:
        """P(Y = 1 | X = x)."""
        a, b = self.f0(x), self.f1(x)
        return b / (a + b) if a + b > 0 else float(self._h(x) < 0)

    def _quadratic(self) -> tuple[float, float, float]:
        """a, b, c with a·x² + b·x + c = log(π0·f0(x)) − log(π1·f1(x))."""
        m0, s0, m1, s1 = self.mu0, self.s0, self.mu1, self.s1
        a = 1 / (2 * s1 ** 2) - 1 / (2 * s0 ** 2)
        b = m0 / s0 ** 2 - m1 / s1 ** 2
        c = m1 ** 2 / (2 * s1 ** 2) - m0 ** 2 / (2 * s0 ** 2) + math.log(self.pi0 * s1 / (self.pi1 * s0))
        return a, b, c

    def _h(self, x: float) -> float:
        """log(π0·f0(x)) − log(π1·f1(x)): > 0 where class 0 is the likelier."""
        a, b, c = self._quadratic()
        return (a * x + b) * x + c

    def _roots(self) -> list[float]:
        """Every real x where π0·f0 = π1·f1 and the sign changes, sorted."""
        a, b, c = self._quadratic()
        if a == 0:
            return [] if b == 0 else [-c / b]
        disc = b * b - 4 * a * c
        if disc <= 0:
            return []
        # The stable form: no cancellation when the variances are close and one root is far.
        q = -0.5 * (b + math.copysign(math.sqrt(disc), b))
        return sorted({q / a, c / q})

    def _risk(self, roots: list[float]) -> float:
        """The integral of min(π0·f0, π1·f1): on each piece between crossings, the mass of the lower one."""
        cuts = [-math.inf, *roots, math.inf]
        risk = 0.0
        for lo, hi in zip(cuts, cuts[1:]):
            mid = (0.0 if math.isinf(hi) else hi - 1) if math.isinf(lo) else (
                lo + 1 if math.isinf(hi) else (lo + hi) / 2)
            if self._h(mid) > 0:
                mu, s, pi = self.mu1, self.s1, self.pi1
            else:
                mu, s, pi = self.mu0, self.s0, self.pi0
            risk += pi * (_phi((hi - mu) / s) - _phi((lo - mu) / s))
        return risk

    def error_probability(self, t: float | None = None) -> float:
        """Error of the single threshold ``t``, with exact normal tails. By default the
        tracker's, where a threshold at or past an edge of the plot stands for ±∞:
        one class predicted everywhere, as for a ``constant_rule``."""
        if t is None:
            t = self.threshold.get_value()
            x0, x1 = self._ends
            t = -math.inf if t <= x0 else math.inf if t >= x1 else t
        above0 = 1 - _phi((t - self.mu0) / self.s0)
        above1 = 1 - _phi((t - self.mu1) / self.s1)
        if self._side > 0:
            return self.pi0 * above0 + self.pi1 * (1 - above1)
        return self.pi0 * (1 - above0) + self.pi1 * above1

    def _shown_error(self) -> float:
        r = self._rule.get_value()
        return (1 - r) * self.error_probability() + r * self.bayes_risk

    @property
    def constant_rule(self) -> int | None:
        """The class to predict everywhere when that errs less than the best crossing
        (always 0 errs with probability π1, always 1 with π0); None otherwise."""
        crossing = min((self.error_probability(r) for r in self._roots()), default=math.inf)
        cls, error = min(((0, self.pi1), (1, self.pi0)), key=lambda c: c[1])
        return cls if error < crossing else None

    def best_threshold(self) -> float:
        """The best single threshold: the crossing of π0·f0 and π1·f1 with the lowest
        error; with a ``constant_rule``, the edge of the plot that calls every point of
        the plot that class (a threshold at ±∞, parked where it shows)."""
        cls = self.constant_rule
        if cls is None:
            return min(self._roots(), key=self.error_probability)
        # Class 1 lies on μ1's side of the threshold: all 1 puts it at the far end on μ0's.
        x0, x1 = self._ends
        return x0 if (cls == 1) == (self._side > 0) else x1

    def bayes_threshold(self) -> float:
        """Alias of ``best_threshold()``; with unequal variances it is not the Bayes rule."""
        return self.best_threshold()

    # -- layout

    def _place_clear(self, label: VMobject, low: _Plane) -> None:
        """``label`` in the first corner of the posterior plot that the curve keeps away
        from (top left, top right, bottom left, bottom right); else past the curve's end."""
        corners = [(low.c2p(low.x0, low.y1), UL), (low.c2p(low.x1, low.y1), UR),
                   (low.c2p(low.x0, low.y0), DL), (low.c2p(low.x1, low.y0), DR)]
        for point, edge in corners:
            label.move_to(point, aligned_edge=edge).shift(-0.08 * edge)
            if self._clear(label, low):
                return
        label.next_to(low.c2p(low.x1, self.posterior(low.x1)), RIGHT, buff=0.15)

    def _clear(self, box: VMobject, low: _Plane, margin: float = 0.1) -> bool:
        """Whether the posterior curve and the 1/2 line stay ``margin`` away from ``box``."""
        left, right = box.get_left()[0] - margin, box.get_right()[0] + margin
        bottom, top = box.get_bottom()[1] - margin, box.get_top()[1] + margin
        origin = low.c2p(low.x0, 0)
        per_unit = (low.c2p(low.x0 + 1, 0) - origin)[0]
        xs = np.clip(low.x0 + (np.linspace(left, right, 80) - origin[0]) / per_unit, low.x0, low.x1)
        ys = low.c2p(xs, np.array([self.posterior(float(x)) for x in xs]))[:, 1]
        half = low.c2p(low.x0, 0.5)[1]
        return not (bottom <= half <= top or np.any((ys >= bottom) & (ys <= top)))

    # -- steps

    def error(self) -> Animation:
        """Bring in the readout of the probability of error."""
        return self.readout.reveal()

    reveal_readout = error

    def reveal_errors(self, readout: bool = True) -> Animation:
        """Bring in the threshold's error areas and, unless ``readout=False``, the readout
        of their total (``reveal_readout()`` brings it in later)."""
        steps = [_go(self._errors_on, 1.0)]
        if readout:
            steps.append(self.readout.reveal())
        return AnimationGroup(*steps)

    def reveal_threshold(self) -> Animation:
        """Bring in the threshold, its value and its point on the posterior."""
        return _go(self._threshold_on, 1.0)

    def reveal_posterior(self) -> Animation:
        """Bring in the posterior plot; the threshold and the crossing marks reach down
        to it, and their values go under it."""
        if not self._posterior:
            raise ValueError("no posterior plot to reveal: build the block with posterior=True")
        return AnimationGroup(_Appear(self.posterior_panel, self._panel_opacity),
                              _go(self._posterior_on, 1.0))

    def to_best_threshold(self) -> Animation:
        """Slide the threshold to the best single threshold (and back from the Bayes rule)."""
        return AnimationGroup(_go(self.threshold, self.best_threshold()), _go(self._rule, 0.0))

    def to_bayes(self) -> Animation:
        """Alias of ``to_best_threshold()``; see ``show_bayes_rule()`` for the Bayes rule."""
        return self.to_best_threshold()

    def show_bayes_rule(self) -> Animation:
        """Mark the crossings, shade the Bayes error and read out the Bayes risk."""
        return AnimationGroup(_go(self._rule, 1.0), self.readout.reveal())


# --- KnnPlot -------------------------------------------------------------------------


class KnnPlot(VGroup):
    """Labelled points in the plane, a query point and its k nearest neighbours.

    ``grow(k)`` grows a circle around the query to its k-th nearest neighbour,
    rings the k neighbours, counts their votes per class and colours the query
    with the winning class. A class wins with strictly more votes than every
    other (a plurality); a tie for the most votes leaves the query undecided
    (muted). Distances are Euclidean, and both axes share one scale so the
    circle is round. Every step's targets are absolute, so steps built in
    advance (``Succession(knn.grow(1), knn.grow(4))``) play right.

    Arguments: ``points`` (N × 2), ``labels`` (N class numbers 0, 1, ...),
    ``query`` (x, y), ``vote_labels`` (TeX per class, default ``n_{0}``,
    ``n_{1}``, ...), ``width``, ``height``, ``show_readout=False`` (start with
    the vote counts, which ``grow`` brings in otherwise), ``show_query=True``
    (False: start without the query point, which ``reveal_query()`` brings
    in; ``grow`` does not).

    Tracker: ``radius`` (of the circle, in data units). Methods: ``grow(k)``,
    ``neighbours(k)`` (indices, nearest first), ``vote(k)`` (the winning
    class, or None on a tie), ``reveal_query()``, ``reveal_readout()``,
    ``morph_to(other)`` (this plot becomes ``other``, a KnnPlot of the same
    points in other coordinates: each dot slides to its place there, the
    circle and the rings move with the query and their dots, then ``other``
    takes over; never ``Transform(knn, other)``, which folds the redrawn
    circle and rings into a blob).

        knn = KnnPlot(points, labels, (0.4, 0.6))
        self.beat(1, FadeIn(knn))
        self.beat(2, knn.grow(5))
    """

    def __init__(self, points, labels: Sequence[int], query: Sequence[float], *,
                 vote_labels: Sequence[str] | None = None, width: float = 9.0, height: float = 4.5,
                 show_readout: bool = False, show_query: bool = True):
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
        self.axes = self.plane = plane = _Plane((lo[0], hi[0]), (lo[1], hi[1]),
                                    (hi[0] - lo[0]) * scale, (hi[1] - lo[1]) * scale,
                                    y_axis=True, at_zero=False)
        colours = [_class_colour(c) for c in range(self.n_classes)]
        hl, muted = ROLES["highlight"], ROLES["muted"]

        self.radius = ValueTracker(0.0)
        self._ring = [ValueTracker(0.0) for _ in pts]
        # The query's colour: a weight per class, and a last one for "undecided".
        palette = np.array([ManimColor(c).to_rgb() for c in colours] + [ManimColor(muted).to_rgb()])
        self._q_weight = [ValueTracker(0.0) for _ in colours] + [ValueTracker(1.0)]
        self._query_on = ValueTracker(1.0 if show_query else 0.0)

        def circle() -> VMobject:
            r = self.radius.get_value() * np.linalg.norm(plane.c2p(1, 0) - plane.c2p(0, 0))
            if r <= 1e-3:
                return VMobject()
            return Circle(radius=r, color=hl, stroke_width=3).move_to(plane.c2p(*q))

        def ring(i: int) -> Circle:
            return Circle(radius=0.16 * plane.zoom(), color=hl, stroke_width=3,
                          stroke_opacity=self._ring[i].get_value()).move_to(plane.c2p(*pts[i]))

        def rings() -> VGroup:
            return VGroup(*(ring(i) for i, on in enumerate(self._ring) if on.get_value() > 0))

        def query_dot() -> VGroup:
            w = np.array([t.get_value() for t in self._q_weight])
            fill = ManimColor(w @ palette / w.sum()) if w.sum() > 1e-9 else ManimColor(muted)
            centre, on = plane.c2p(*q), self._query_on.get_value()
            # Hidden, it is drawn transparent: the block keeps its extent.
            return VGroup(Dot(centre, radius=0.13 * plane.zoom(), color=fill).set_fill(opacity=on),
                          Circle(radius=0.17 * plane.zoom(), color=hl, stroke_width=3)
                          .move_to(centre).set_stroke(opacity=on))

        self.dots = VGroup(*(Dot(plane.c2p(*p), radius=0.08, color=colours[c])
                             for p, c in zip(pts, self.labels)))
        self._drawn = (circle, ring, query_dot)  # what the updaters draw, for morph_to
        self.circle = always_redraw(circle)
        self.rings = always_redraw(rings)
        self.query_dot = always_redraw(query_dot)
        self._votes = [ValueTracker(0.0) for _ in range(self.n_classes)]
        names = list(vote_labels) if vote_labels is not None else [
            f"n_{{{c}}}" for c in range(self.n_classes)]
        if len(names) != self.n_classes:
            raise ValueError(f"{self.n_classes} classes, {len(names)} vote labels")
        self.vote_readouts = VGroup(*(
            _Readout(name, v.get_value, colours[c], 0, shown=show_readout)
            for c, (name, v) in enumerate(zip(names, self._votes))
        )).arrange(DOWN, buff=0.35, aligned_edge=LEFT).next_to(plane, RIGHT, buff=0.6)
        self.add(plane, self.circle, self.dots, self.rings, self.query_dot, self.vote_readouts)
        self.move_to(ORIGIN)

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
        colour = self.n_classes if winner is None else winner
        reach = AnimationGroup(
            _go(self.radius, self._dist[self._order[k - 1]]),
            *(_go(ring, 1.0 if i in near else 0.0) for i, ring in enumerate(self._ring)),
        )
        count = AnimationGroup(
            *(_go(v, c) for v, c in zip(self._votes, counts)),
            *(r.reveal() for r in self.vote_readouts),
            *(_go(w, 1.0 if c == colour else 0.0) for c, w in enumerate(self._q_weight)),
        )
        return Succession(reach, count)

    def reveal_query(self) -> Animation:
        """Bring in the query point."""
        return _go(self._query_on, 1.0)

    def morph_to(self, other: KnnPlot, **kwargs) -> Animation:
        """This plot becomes ``other`` (the same points, in other coordinates): the plane,
        each dot and the query move to their places in ``other``; the circle and each
        ring go with the query and their dot, and fade where ``other`` has none (or
        come in where this one has none); the vote counts cross-fade. Played on still
        copies: at the end ``other`` is in the scene in place of this plot, which is
        left as it was. ``kwargs`` (``run_time``...) go to the transform."""
        if len(other.xy) != len(self.xy):
            raise ValueError(f"morph_to takes a KnnPlot of the same {len(self.xy)} points, "
                             f"not one of {len(other.xy)}")
        (circle0, ring0, query0), (circle1, ring1, query1) = self._drawn, other._drawn
        start, end = VGroup(), VGroup()

        def pair(a: VMobject, b: VMobject) -> None:
            start.add(a)
            end.add(b)

        pair(_still(self.plane), _still(other.plane))
        pair(_still(self.dots), _still(other.dots))
        q0, q1 = query0(), query1()
        pair(q0, q1)
        c0, c1 = circle0(), circle1()
        if c0.has_points() and not c1.has_points():
            c1 = c0.copy().move_to(q1).set_stroke(opacity=0)
        elif c1.has_points() and not c0.has_points():
            c0 = c1.copy().move_to(q0).set_stroke(opacity=0)
        pair(c0, c1)
        r0, r1 = VGroup(), VGroup()
        for i in range(len(self.xy)):
            on0, on1 = self._ring[i].get_value() > 0, other._ring[i].get_value() > 0
            if on0 or on1:
                a = ring0(i) if on0 else ring1(i).move_to(self.dots[i]).set_stroke(opacity=0)
                b = ring1(i) if on1 else ring0(i).move_to(other.dots[i]).set_stroke(opacity=0)
                r0.add(a)
                r1.add(b)
        pair(r0, r1)
        v0, v1 = _still(self.vote_readouts), _still(other.vote_readouts)
        pair(VGroup(v0, v1.copy().set_opacity(0)), VGroup(v0.copy().set_opacity(0), v1))
        return _Handover(self, other, start, end, **kwargs)

    def reveal_readout(self) -> Animation:
        return _reveal(self.vote_readouts)


def _still(mobject: VMobject) -> VMobject:
    """A copy of ``mobject`` that nothing updates."""
    copy = mobject.copy()
    for part in copy.get_family():
        part.clear_updaters()
    return copy


class _Handover(Transform):
    """Still copies of ``source``'s parts (``start``) become ``target``'s (``end``):
    ``source`` leaves the scene as it starts, ``target`` comes in as it ends."""

    def __init__(self, source: VMobject, target: VMobject, start: VGroup, end: VGroup, **kwargs):
        self._source, self._target = source, target
        super().__init__(start, end, **kwargs)

    def _setup_scene(self, scene) -> None:
        super()._setup_scene(scene)
        if scene is not None:
            scene.remove(self._source)

    def clean_up_from_scene(self, scene) -> None:
        super().clean_up_from_scene(scene)
        scene.remove(self.mobject)
        self._target.update(0)
        scene.add(self._target)


# --- SplitShuffle --------------------------------------------------------------------


class SplitShuffle(VGroup):
    """n items split at random into train and test, again and again.

    Items sit in a row (a grid past 20); ``reshuffle(rng)`` draws a new test
    set: test items drop a little and take the highlight colour, the others
    stay in the data colour. With ``errors`` (one error rate per split) a chart
    below, scaled from 0 to the largest error, collects a dot per split and a
    dashed line at their running mean, all in the error colour: the picture of
    repeated random-split cross-validation. The first test set comes without
    its dot, so that the dot can come in the sentence that names the error:
    ``record_error()`` brings it in, and so does the next ``reshuffle``, which
    adds its own as well; ``reshuffle(rng, record=True)`` records at once,
    ``record=False`` leaves a later set's dot for ``record_error()``.

    Arguments: ``n``, ``n_test``, ``errors`` (error rates, the k-th for the
    k-th test set), ``error_label`` (TeX of the mean, default ``\\bar e``),
    ``decimals``, ``width``, ``height``, ``show_readout=False`` (with
    ``errors``: start with the readout of the mean, which comes in with the
    first dot otherwise).

    State: ``test`` (boolean mask of the current test set); with ``errors``,
    ``axes`` (also ``plane``) is the chart. Methods: ``reshuffle(rng,
    record=None)`` (test set ``rng.choice(n, n_test, replace=False)``),
    ``record_error()``, ``reveal_readout()``.

        split = SplitShuffle(20, 5, errors=[0.2, 0.25, 0.15])
        self.beat(1, FadeIn(split))
        self.beat(2, split.reshuffle(rng))
    """

    def __init__(self, n: int, n_test: int, *, errors: Sequence[float] | None = None,
                 error_label: str = r"\bar e", decimals: int = 3,
                 width: float = 9.0, height: float = 4.5, show_readout: bool = False):
        super().__init__()
        if not 0 < n_test < n:
            raise ValueError(f"0 < n_test < n, got n_test={n_test}, n={n}")
        self.n, self.n_test = n, n_test
        self.test = np.zeros(n, bool)
        self.errors = None if errors is None else np.asarray(errors, float)
        self._splits = 0  # test sets drawn
        self._recorded = 0  # their errors shown on the chart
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
            self.axes = self.plane = plane = _Plane(
                (0.5, k + 0.5), (0, top), min(width, 0.6 * k + 1), chart_h, y_axis=True)
            plane.next_to(anchor, DOWN, buff=_STRIP + 0.4).align_to(anchor, LEFT)
            self._k = ValueTracker(0.0)
            self._mean = ValueTracker(0.0)

            err, muted = ROLES["error"], ROLES["muted"]
            highest = float(self.errors.max())
            scale = VGroup(_decimal(0, 0, SMALL, muted).next_to(plane.c2p(0.5, 0), LEFT, buff=0.15))
            if highest > 0:
                tick = Line(plane.c2p(0.5, highest), plane.c2p(0.5, highest) + 0.12 * RIGHT,
                            color=muted, stroke_width=2)
                scale.add(tick, _decimal(highest, decimals, SMALL, muted).next_to(tick, LEFT, buff=0.15))

            def chart() -> VGroup:
                shown = self._k.get_value()
                dots = [Dot(plane.c2p(j + 1, e), radius=0.08, color=err,
                            fill_opacity=float(np.clip(shown - j, 0, 1)))
                        for j, e in enumerate(self.errors) if shown > j]
                line = _hline(plane, self._mean.get_value(), err, width=3) if shown > 0 else VMobject()
                return VGroup(line, *dots)

            self.chart = always_redraw(chart)
            self.readout = _Readout(error_label, self._mean.get_value, err, decimals,
                                    shown=show_readout)
            _strip([self.readout], plane)
            self.add(plane, scale, self.chart, self.readout)
        self.move_to(ORIGIN)

    def reshuffle(self, rng: np.random.Generator, record: bool | None = None) -> Animation:
        """Draw a new test set; with ``errors``, add its error rate to the chart (and one
        still missing), except for the first set unless ``record=True``."""
        if self.errors is not None and self._splits >= len(self.errors):
            raise ValueError(f"all {len(self.errors)} error rates are shown")
        test = np.zeros(self.n, bool)
        test[rng.choice(self.n, self.n_test, replace=False)] = True
        self.test = test
        self._splits += 1
        anims = [_go(t, float(m)) for t, m in zip(self._t, test)]
        if self.errors is not None:
            if record is None:
                record = self._splits > 1
            upto = self._splits if record else self._splits - 1
            if upto > self._recorded:
                anims += self._record(upto)
        return AnimationGroup(*anims)

    def _record(self, upto: int) -> list[Animation]:
        self._recorded = upto
        return [_go(self._k, upto), _go(self._mean, float(self.errors[:upto].mean())),
                self.readout.reveal()]

    def record_error(self) -> Animation:
        """Add the current test set's error rate to the chart (and the mean's readout)."""
        if self.errors is None:
            raise ValueError("no error rate to record without errors=")
        if self._recorded >= self._splits:
            raise ValueError(f"the error rates of all {self._splits} test sets drawn are recorded")
        return AnimationGroup(*self._record(self._splits))

    def reveal_readout(self) -> Animation:
        if self.errors is None:
            raise ValueError("no readout without errors=")
        return self.readout.reveal()


# --- ConfusionTable ------------------------------------------------------------------


_CELL_H = 1.28  # ConfusionTable: the cells' height at which its text is BODY


class ConfusionTable(VGroup):
    """A k × k table of counts: true class by row, predicted class by column (or,
    with ``rows="predicted"``, the other way round).

    ``fill(pairs)`` drops (true, predicted) pairs into their cells: a token in
    the true class's colour, whichever way the table is read, leaves the row's
    label and slides into its cell, whose count goes up as it lands; one by
    one, or many at once with ``batch=True``. ``error_rate()`` brings in the
    readout of the off-diagonal share; ``highlight_errors()`` colours the
    off-diagonal cells.

    Arguments: ``counts`` (k × k starting counts as the table shows them, rows
    first; zeros for an empty table), ``row_title`` (TeX, default ``Y``, or
    ``\\hat Y`` with the prediction in rows), ``col_title`` (default the other
    one), ``labels`` (TeX per class, default ``0``, ``1``, ...), ``error_label``
    (default ``\\hat e``), ``decimals`` (of the error rate), ``width``,
    ``height`` (default 4.8, about 60 % of the frame's height: the table
    fills the box one way, its counts and labels growing and shrinking with
    the cells, never below SMALL), ``show_readout=False`` (start with the error rate),
    ``rows="true"`` (``"predicted"``: the prediction in rows, the true class
    in columns).

    State: ``counts`` (as shown, with every pair passed to ``fill`` so far). Methods:
    ``fill(pairs, batch=False)``, ``error_rate()`` (``reveal_readout()`` is
    the same), ``highlight_errors()``, ``shown_counts()`` (as drawn now).

        table = ConfusionTable(np.zeros((2, 2)))
        self.beat(1, FadeIn(table))
        self.beat(2, table.fill(list(zip(y, y_hat)), batch=True), table.error_rate())
    """

    def __init__(self, counts, row_title: str | None = None, col_title: str | None = None,
                 labels: Sequence[str] | None = None, *, error_label: str = r"\hat e",
                 decimals: int = 3, width: float = 9.0, height: float = 4.8,
                 show_readout: bool = False, rows: str = "true"):
        super().__init__()
        if rows not in ("true", "predicted"):
            raise ValueError(f'rows is "true" or "predicted", got {rows!r}')
        self._predicted_rows = rows == "predicted"
        titles = ("Y", r"\hat Y")[::-1] if self._predicted_rows else ("Y", r"\hat Y")
        row_title = titles[0] if row_title is None else row_title
        col_title = titles[1] if col_title is None else col_title
        self._start = np.asarray(counts, int)
        k = len(self._start)
        if self._start.shape != (k, k) or k < 2:
            raise ValueError(f"counts is a k × k table with k >= 2, got shape {self._start.shape}")
        self.counts = self._start.copy()
        labels = [str(i) for i in range(k)] if labels is None else [str(s) for s in labels]
        if len(labels) != k:
            raise ValueError(f"{k} classes, {len(labels)} labels")
        self._cell_of: list[int] = []
        self._cache: tuple[float, np.ndarray] | None = None
        self.tokens = _Arrivals(self._pose)
        colours = [_class_colour(c) for c in range(k)]

        def build(ch: float, size: float) -> None:
            """The table with cells ``ch`` high (1.4 times as wide), text at ``size``."""
            cw, gap = 1.4 * ch, size / BODY  # gaps scale with the text

            def at(row: float, col: float):
                return col * cw * RIGHT + row * ch * DOWN

            self.remove(*self.submobjects)
            self.cells = [[_Cell(cw, ch, self._start[i, j], 0, size, fill_color=ROLES["error"],
                                 source=lambda i=i, j=j: self.shown_counts()[i, j])
                           .move_to(at(i + 1, j + 1)) for j in range(k)] for i in range(k)]
            # Beside the grid, at gaps that go with the text rather than a cell's width.
            self.row_labels = VGroup(*(tex(s, font_size=size, color=colours[i])
                                       .next_to(self.cells[i][0], LEFT, buff=0.45 * gap)
                                       for i, s in enumerate(labels)))
            self.col_labels = VGroup(*(tex(s, font_size=size, color=colours[j])
                                       .next_to(self.cells[0][j], UP, buff=0.25 * gap)
                                       for j, s in enumerate(labels)))
            grid = VGroup(*(c for row in self.cells for c in row))
            self.col_title = tex(col_title, font_size=size).next_to(self.col_labels, UP, buff=0.2 * gap)
            self.row_title = tex(row_title, font_size=size).next_to(self.row_labels, LEFT, buff=0.35 * gap)
            self.readout = _Readout(error_label, self.shown_error_rate, ROLES["error"], decimals,
                                    size=size, shown=show_readout)
            self.readout.next_to(grid, DOWN, buff=0.4 * gap).align_to(grid, LEFT)
            self.add(grid, self.row_labels, self.col_labels, self.col_title, self.row_title,
                     self.readout, self.tokens)

        # Text at BODY in cells _CELL_H high, then all of it scaled to fit width × height:
        # cells, text and tokens grow and shrink together...
        build(_CELL_H, BODY)
        fit = min(width / self.width, height / self.height)
        if fit * BODY >= SMALL:
            self.scale(fit)
        else:
            # ...down to text at SMALL; smaller, the cells alone shrink. With the text
            # fixed, the extents are linear in the cells' height: two builds tell how.
            extents = []
            for c in (0.5, 1.0):
                build(c, SMALL)
                extents.append((self.width, self.height))
            (w1, h1), (w2, h2) = extents
            ch = 0.5 + 0.5 * min((width - w1) / (w2 - w1), (height - h1) / (h2 - h1))
            build(max(ch, 0.3), SMALL)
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
        cells = [(p, t) if self._predicted_rows else (t, p) for t, p in pairs]
        for r, c in cells:
            self.counts[r, c] += 1
            self._cell_of.append(r * k + c)
        radius = 0.1 * self.cells[0][0].box.height / _CELL_H
        tokens = [Dot(radius=radius, color=_class_colour(t)) for t, _ in pairs]
        return self.tokens.schedule(tokens, cells, travel=0.25 if batch else 0.0)

    def error_rate(self) -> Animation:
        """Bring in the readout of the error rate."""
        return self.readout.reveal()

    reveal_readout = error_rate

    def highlight_errors(self) -> Animation:
        """Shade the off-diagonal cells in the error colour."""
        k = len(self._start)
        return AnimationGroup(*(_go(self.cells[i][j].fill, 0.35)
                                for i in range(k) for j in range(k) if i != j))


# --- LogisticCurve -------------------------------------------------------------------


class LogisticCurve(VGroup):
    """The logistic curve p(x) = e^(a+bx) / (1 + e^(a+bx)) and its threshold.

    The curve is redrawn from the trackers ``a`` and ``b``, in the ``model``
    colour by default (``role``: ``TwoDensities.posterior_curve`` and
    ``ContingencyBars.to_proportions()`` draw P(Y = 1 | x) in ``class1``; pass
    ``role="class1"`` for one colour across a video); a dashed line at 1/2
    and a marker at the induced threshold x* = −a/b, where p crosses 1/2, with
    its value under the axis (hidden when b = 0 or x* is off the plot).
    Optional data points sit at height 0 or 1 in their class colour.

    Arguments: ``a``, ``b`` (start values), ``x_range``, ``points`` (x values),
    ``labels`` (0/1 per point), ``a_label``, ``b_label`` (TeX of the readouts,
    default ``a`` and ``b``), ``decimals`` (of every number it prints: the
    threshold's value and the a, b readouts), ``width``, ``height``,
    ``show_threshold=True`` (False: start without the threshold's marker),
    ``show_readout=True``, ``show_curve=True`` (False: start without the
    curve), ``show_half=True`` (False: start without the dashed 1/2 line and
    its label), ``role="model"`` (the role of the curve's colour).

    Trackers: ``a``, ``b``. Parts: ``curve``, ``half`` (the 1/2 line and its
    label). Methods: ``p(x)``, ``threshold()`` (−a/b, or None when b = 0),
    ``reveal_curve()``, ``reveal_half()``, ``reveal_threshold()``,
    ``reveal_readout()``.

        logit = LogisticCurve(-3, 2, (-1, 4), points=xs, labels=ys)
        self.beat(1, FadeIn(logit))
        self.beat(2, logit.b.animate.set_value(4))
    """

    def __init__(self, a: float, b: float, x_range: tuple[float, float],
                 points: Sequence[float] | None = None, labels: Sequence[int] | None = None, *,
                 a_label: str = "a", b_label: str = "b", decimals: int = 2,
                 width: float = 9.0, height: float = 4.5, show_threshold: bool = True,
                 show_readout: bool = True, show_curve: bool = True, show_half: bool = True,
                 role: str = "model"):
        super().__init__()
        if role not in ROLES:
            raise KeyError(f"unknown role {role}: roles are {', '.join(ROLES)}")
        if (points is None) != (labels is None) or (
                points is not None and len(points) != len(labels)):
            raise ValueError("points and labels go together, one label per point")
        x0, x1 = (float(v) for v in x_range)
        self.a, self.b = ValueTracker(float(a)), ValueTracker(float(b))
        self.axes = self.plane = plane = _Plane((x0, x1), (0, 1.1), width, height - _STRIP - _BELOW)
        param, muted = ROLES["param"], ROLES["muted"]
        one = _hline(plane, 1.0, muted).set_stroke(opacity=0.6)
        half = _hline(plane, 0.5, muted)
        one_label = _decimal(1, 0, SMALL, muted)
        one_label.next_to(plane.c2p(x0, 1.0), LEFT, buff=0.15)
        half_label = tex("1/2", font_size=SMALL, color=muted)
        half_label.next_to(plane.c2p(x0, 0.5), LEFT, buff=0.15)
        self.half = VGroup(half, half_label)
        self._half_opacity = _opacities(self.half)
        if not show_half:
            self.half.set_opacity(0)
        self._curve_on = ValueTracker(1.0 if show_curve else 0.0)
        colour = ROLES[role]
        # Hidden, it is drawn transparent: the block keeps its extent.
        self.curve = always_redraw(lambda: _graph(plane, self.p, x0, x1, colour)
                                   .set_stroke(opacity=self._curve_on.get_value()))
        self._threshold_on = ValueTracker(1.0 if show_threshold else 0.0)

        def mark() -> VGroup:
            # Hidden, it is still there (transparent): the block keeps its size and place.
            # Off the plot (or b = 0) too, at the plot's end: a part that came and went
            # would be made of placeholder points, with no extent a camera could frame.
            x, on = self.threshold(), self._threshold_on.get_value()
            if x is None or not x0 <= x <= x1:
                x, on = (x0 if x is None else min(max(x, x0), x1)), 0.0
            # Sized by the plot's zoom: redrawn each frame, it does not scale with the block.
            zoom = plane.zoom()
            number = _decimal(x, decimals, SMALL * zoom, param).set_opacity(on)
            return VGroup(_vline(plane, x, param, width=2, dashed=True).set_stroke(opacity=on),
                          Dot(plane.c2p(x, 0.5), radius=0.08 * zoom, color=param).set_fill(opacity=on),
                          number.next_to(plane.c2p(x, 0), DOWN, buff=0.15 * zoom))

        self.marker = always_redraw(mark)
        self.add(plane, one, self.half, one_label, self.curve, self.marker)
        if points is not None:
            self.dots = VGroup(*(Dot(plane.c2p(x, y), radius=0.08, color=_class_colour(int(y)))
                                 for x, y in zip(points, labels)))
            self.add(self.dots)
        self.readouts = [_Readout(a_label, self.a.get_value, param, decimals, shown=show_readout),
                         _Readout(b_label, self.b.get_value, param, decimals, shown=show_readout)]
        self.add(_strip(self.readouts, plane))
        self.move_to(ORIGIN)

    def p(self, x: float) -> float:
        """The curve's value at ``x``."""
        z = self.a.get_value() + self.b.get_value() * x
        return 1 / (1 + math.exp(-z)) if z >= 0 else math.exp(z) / (1 + math.exp(z))

    def threshold(self) -> float | None:
        """−a/b, where the curve crosses 1/2; None when b = 0."""
        b = self.b.get_value()
        return None if abs(b) < 1e-12 else -self.a.get_value() / b

    def reveal_threshold(self) -> Animation:
        """Bring in the threshold's marker and value."""
        return _go(self._threshold_on, 1.0)

    def reveal_curve(self) -> Animation:
        """Bring in the curve."""
        return _go(self._curve_on, 1.0)

    def reveal_half(self) -> Animation:
        """Bring in the dashed line at 1/2 and its label."""
        return _Appear(self.half, self._half_opacity)

    def reveal_readout(self) -> Animation:
        return _reveal(self.readouts)
