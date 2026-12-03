"""Kit blocks for data, regression, clustering and optimisation.

Fast tests build each block from small sample data, play its animations to the
end without a scene (``begin`` then ``finish``) and compare what the block shows
with the same quantity computed independently with numpy. Slow tests render one
short scene per module with manim; run them with ``-m slow``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import textwrap

import numpy as np
import pytest

pytest.importorskip("manim")

from manim import (  # noqa: E402
    LEFT, Animation, AnimationGroup, DecimalNumber, Dot, FadeOut, VGroup, VMobject, Wait, config,
)

from forge.video.kit.clustering import KMeans  # noqa: E402
from forge.video.kit.data import Boxplot, ContingencyBars, Histogram  # noqa: E402
from forge.video.kit.optim import Dichotomy, GradientCurve, GradientPath, NewtonSteps  # noqa: E402
from forge.video.kit.regression import FitLine  # noqa: E402
from forge.video.style import ROLES  # noqa: E402


@pytest.fixture(autouse=True, scope="module")
def _media(tmp_path_factory):
    """LaTeX files of the labels go to a temp dir, not the working directory."""
    from manim import config

    old = config.media_dir
    config.media_dir = str(tmp_path_factory.mktemp("media"))
    yield
    config.media_dir = old


def _play(anim: Animation) -> None:
    """Run an animation to its end, as ``Scene.play`` would, without rendering."""
    from manim import Scene

    assert isinstance(anim, Animation)
    anim._setup_scene(Scene())  # a Succession starts its parts in a scene
    anim.begin()
    anim.finish()


def _number(readout: VGroup) -> float:
    numbers = [m for m in readout.get_family() if isinstance(m, DecimalNumber)]
    assert len(numbers) == 1
    return numbers[0].get_value()


def _colour(m) -> str:
    return m.get_fill_color().to_hex().upper()


def _cross_colour(marker) -> str:
    """Colour of a k-means centre: its cross, over the outline."""
    return marker[1].get_stroke_color().to_hex().upper()


def _scene():
    """A real scene that plays animations through ``Scene.play`` without rendering frames."""
    from manim import Scene

    return Scene(skip_animations=True)


def _visible(scene) -> list:
    """The mobjects of the scene that show something."""
    return [
        m for m in scene.get_mobject_family_members()
        if isinstance(m, VMobject) and len(m.points)
        and ((m.get_stroke_opacity() > 0.01 and m.get_stroke_width() > 0)
             or m.get_fill_opacity() > 0.01)
    ]


# --- data ---------------------------------------------------------------------------


VALUES = np.random.default_rng(3).normal(10.0, 2.0, 60)


def test_histogram_bars_rise_to_the_counts():
    hist = Histogram(VALUES, bins=6)
    counts, edges = np.histogram(VALUES, bins=6)
    assert hist.counts.tolist() == counts.tolist()
    assert hist.bars not in hist.submobjects  # the starting picture is the empty axes
    _play(hist.grow())
    assert hist.bars in hist.submobjects
    for bar, c, lo, hi in zip(hist.bars, counts, edges[:-1], edges[1:]):
        x0, y0 = hist.axes.p2c(bar.get_corner([-1, -1, 0]))
        x1, y1 = hist.axes.p2c(bar.get_corner([1, 1, 0]))
        assert (x0, x1, y0, y1) == pytest.approx((lo, hi, 0, c), abs=1e-6)


def test_histogram_density_heights():
    hist = Histogram(VALUES, bins=[4, 8, 10, 12, 16], density=True)
    density, _ = np.histogram(VALUES, bins=[4, 8, 10, 12, 16], density=True)
    _play(hist.grow())
    tops = [hist.axes.p2c(bar.get_top())[1] for bar in hist.bars]
    assert tops == pytest.approx(density.tolist(), abs=1e-6)


def test_histogram_points_fall_into_their_bins_then_fade():
    hist = Histogram(VALUES, bins=6)
    dots = hist.dots(seed=1)
    assert len(dots) == len(VALUES)
    _play(hist.from_points(dots))
    xs = np.array([hist.axes.p2c(d.get_center())[0] for d in dots])
    tops = np.array([hist.axes.p2c(d.get_top())[1] for d in dots])
    per_bin = np.histogram(xs, bins=hist.edges)[0]
    assert per_bin.tolist() == hist.counts.tolist()
    # Each stack fits inside its bar.
    bins = np.clip(np.searchsorted(hist.edges, xs, side="right") - 1, 0, len(hist.counts) - 1)
    assert np.all(tops <= hist.counts[bins] + 1e-6)
    grow = hist.grow()
    assert any(dots[0] in a.mobject.get_family() for a in grow.animations
               if hasattr(a, "mobject") and a.mobject is not None)
    with pytest.raises(ValueError):
        hist.from_points(VGroup(*dots[:-1]))
    # Values outside explicit edges have no bin: their dots fade where they are,
    # and stay in the dots' group once the scene has cleaned up after the animation.
    from manim import Scene

    narrow = Histogram(VALUES, bins=[8, 10, 12])
    dots = narrow.dots()
    scene = Scene()
    scene.add(narrow, dots)
    anim = narrow.from_points(dots)
    anim._setup_scene(scene)
    anim.begin()
    anim.finish()
    anim.clean_up_from_scene(scene)
    outside = (VALUES < 8) | (VALUES > 12)
    assert outside.any()
    assert dots in scene.mobjects
    assert [d.get_fill_opacity() == 0 for d in dots] == outside.tolist()


def test_histogram_markers_at_mean_and_median():
    hist = Histogram(VALUES, bins=6)
    _play(hist.mark("mean"))
    _play(hist.mark("median", label=r"$m$"))
    mean_line, median_line = (m[0] for m in hist.markers)
    assert hist.axes.p2c(mean_line.get_center())[0] == pytest.approx(VALUES.mean())
    assert hist.axes.p2c(median_line.get_center())[0] == pytest.approx(np.median(VALUES))
    assert _colour(mean_line) != _colour(median_line)
    # Close lines: each label goes to the outer side of its own line.
    left, right = sorted(hist.markers, key=lambda m: m[0].get_x())
    assert left[1].get_right()[0] <= left[0].get_x() < right[0].get_x() <= right[1].get_left()[0]
    with pytest.raises(ValueError):
        hist.mark("mode")


def test_histogram_dots_wait_above_the_plot():
    hist = Histogram(VALUES, bins=6, y_label="$n$")
    dots = hist.dots(seed=2)
    # Above the axes and their labels, so their heights do not read as counts.
    assert min(d.get_bottom()[1] for d in dots) > hist.get_top()[1]
    lo, hi = hist.axes.x_range[:2]
    xs = [hist.axes.p2c(d.get_center())[0] for d in dots]
    assert xs == pytest.approx(np.clip(VALUES, lo, hi).tolist())


@pytest.mark.parametrize("method", ["linear", "inverted_cdf", "hazen"])
def test_boxplot_five_numbers_follow_the_quantile_definition(method):
    box = Boxplot(VALUES, method=method)
    q1, med, q3 = np.quantile(VALUES, [0.25, 0.5, 0.75], method=method)
    assert box.five == pytest.approx((VALUES.min(), q1, med, q3, VALUES.max()))
    _play(box.draw())
    left = box.line.p2n(box.box.get_left())
    right = box.line.p2n(box.box.get_right())
    assert (left, right) == pytest.approx((q1, q3))
    assert box.line.p2n(box.median.get_center()) == pytest.approx(med)


def test_boxplot_custom_quantile_and_points():
    box = Boxplot(VALUES, method=lambda v, q: float(np.sort(v)[int(q * (len(v) - 1))]))
    s = np.sort(VALUES)
    assert box.five[1:4] == pytest.approx((s[14], s[29], s[44]))
    dots = box.dots(seed=0)
    assert len(dots) == len(VALUES)
    _play(box.from_points(dots))
    assert box.box in box.get_family()


TABLE = np.array([[30, 10, 20], [5, 25, 15]])


def _bar_values(bars: ContingencyBars) -> np.ndarray:
    """Bar heights read back from the picture, in the units of the y axis."""
    return np.array([[bars.axes.p2c(b.get_top())[1] for b in row] for row in bars.bars])


def test_contingency_bars_counts_proportions_and_swap():
    bars = ContingencyBars(TABLE, ["$a$", "$b$"], ["$x$", "$y$", "$z$"])
    assert bars.shown == pytest.approx(TABLE)
    assert _bar_values(bars) == pytest.approx(TABLE / bars.y_max)

    _play(bars.to_proportions())
    rows = TABLE / TABLE.sum(axis=1, keepdims=True)
    assert bars.shown == pytest.approx(rows)
    assert _bar_values(bars) == pytest.approx(rows)

    _play(bars.swap_grouping())
    cols = TABLE / TABLE.sum(axis=0, keepdims=True)
    assert bars.shown == pytest.approx(cols)
    assert _bar_values(bars) == pytest.approx(cols)
    # Grouped by column now: the bars of one column sit side by side, coloured by row.
    centres = np.array([[bars.axes.p2c(b.get_center())[0] for b in row] for row in bars.bars])
    assert centres[:, 0].max() < centres[:, 1].min() < centres[:, 1].max() < centres[:, 2].min()
    assert _colour(bars.bars[0][2]) == _colour(bars.bars[0][0]) != _colour(bars.bars[1][0])

    _play(bars.to_counts())
    assert _bar_values(bars) == pytest.approx(TABLE / bars.y_max)


# --- regression ---------------------------------------------------------------------


X = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0])
Y = np.array([2.1, 2.9, 4.2, 4.8, 6.3, 6.6, 8.1])


def test_fitline_least_squares_and_sse_readout():
    fit = FitLine(X, Y)
    assert fit.a.get_value() == pytest.approx(Y.mean())
    assert fit.b.get_value() == 0
    readout = fit.sse()
    assert _number(readout) == pytest.approx(((Y - Y.mean()) ** 2).sum(), abs=0.01)

    fit.a.set_value(1.0)
    fit.b.set_value(0.5)
    readout.update()
    assert _number(readout) == pytest.approx(((Y - 1.0 - 0.5 * X) ** 2).sum(), abs=0.01)

    _play(fit.to_least_squares())
    b, a = np.polyfit(X, Y, 1)
    assert (fit.a.get_value(), fit.b.get_value()) == pytest.approx((a, b))
    readout.update()
    assert _number(readout) == pytest.approx(((Y - a - b * X) ** 2).sum(), abs=0.01)


def test_fitline_residuals_and_squares_follow_the_line():
    fit = FitLine(X, Y, a=0.0, b=1.0)
    _play(fit.show_residuals())
    _play(fit.show_squares())
    fit.a.set_value(1.2)
    fit.update()
    line_y = 1.2 + X
    for seg, x, y, ly in zip(fit.residuals, X, Y, line_y):
        ends = sorted(fit.axes.p2c(p)[1] for p in seg.get_start_and_end())
        assert ends == pytest.approx(sorted([y, ly]))
    # Squares are squares on screen, of side the residual.
    unit = fit.axes.c2p(0, 1)[1] - fit.axes.c2p(0, 0)[1]
    for sq, y, ly in zip(fit.squares, Y, line_y):
        assert sq.width == pytest.approx(sq.height, abs=1e-6)
        assert sq.height == pytest.approx(abs(y - ly) * unit, abs=1e-6)


def test_fitline_parts_stay_in_the_plot_and_turn_about_the_mean_point():
    fit = FitLine(X, Y)
    _play(fit.show_residuals())
    _play(fit.show_squares())
    _play(fit.turn(3.0))
    assert fit.a.get_value() + 3.0 * X.mean() == pytest.approx(Y.mean())
    fit.update()
    lo = fit.axes.c2p(fit.axes.x_range[0], fit.axes.y_range[0])
    hi = fit.axes.c2p(fit.axes.x_range[1], fit.axes.y_range[1])
    for part in [*fit.residuals, *fit.squares, fit.line]:
        assert np.all(part.get_corner([-1, -1, 0])[:2] >= lo[:2] - 1e-6)
        assert np.all(part.get_corner([1, 1, 0])[:2] <= hi[:2] + 1e-6)


def test_fitline_extreme_points_sit_inside_the_axes():
    x = np.linspace(-4.0, 6.0, 10)
    y = 3 - 0.8 * x + np.random.default_rng(4).normal(0, 1, 10)
    fit = FitLine(x, y)
    (x0, x1), (y0, y1) = fit.axes.x_range[:2], fit.axes.y_range[:2]
    assert x0 < x.min() and x.max() < x1
    assert y0 < y.min() and y.max() < y1


# --- clustering ---------------------------------------------------------------------


def _lloyd(points, centres):
    """Plain numpy k-means: (labels, centres) after each assignment/update pair,
    until an assignment would change no label."""
    history, labels = [], None
    while True:
        new = np.argmin(((points[:, None] - centres[None]) ** 2).sum(-1), axis=1)
        if labels is not None and (new == labels).all():
            return history
        labels = new
        centres = np.array([points[labels == j].mean(0) if np.any(labels == j) else centres[j]
                            for j in range(len(centres))])
        history.append((labels, centres))


def test_kmeans_reproduces_lloyd_and_stops_when_converged():
    rng = np.random.default_rng(0)
    points = np.vstack([rng.normal(c, 0.6, (15, 2)) for c in ([0, 0], [4, 1], [1, 4])])
    init = points[[0, 1, 2]]
    km = KMeans(points, 3, init)
    readout = km.wss()
    expected = _lloyd(points, init.copy())
    steps = 0
    while not km.converged:
        _play(km.assign())
        labels, centres = expected[steps]
        assert km.labels.tolist() == labels.tolist()
        readout.update()
        assert _number(readout) == pytest.approx(
            ((points - km.centers[km.labels]) ** 2).sum(), abs=0.01)
        _play(km.move())
        assert km.centers == pytest.approx(centres)
        readout.update()
        assert _number(readout) == pytest.approx(((points - centres[labels]) ** 2).sum(), abs=0.01)
        steps += 1
        assert steps <= 20
    assert steps == len(expected)
    # The centre markers sit at the group means, the dots wear their group's colour.
    for marker, c in zip(km.markers, km.centers):
        assert km.axes.p2c(marker.get_center()) == pytest.approx(c)
    colours = [_cross_colour(m) for m in km.markers]
    assert [_colour(d) for d in km.dots] == [colours[j] for j in km.labels]


def test_kmeans_colours_up_to_five_groups():
    points = np.random.default_rng(1).uniform(0, 10, (40, 2))
    km = KMeans(points, 5, seed=2)
    assert len({_cross_colour(m) for m in km.markers}) == 5
    assert _cross_colour(km.markers[0]) == ROLES["class0"].upper()
    with pytest.raises(ValueError):
        KMeans(points, 6)


def test_kmeans_keeps_its_data_apart_from_its_points_and_marks_centres_clearly():
    data = np.random.default_rng(4).uniform(-1, 1, (30, 2))
    km = KMeans(data, 3, seed=0)
    assert km.data == pytest.approx(data)
    km.shift(LEFT).scale(0.5)  # a mobject like any other
    assert np.isfinite(km.get_center()).all()
    assert km.data == pytest.approx(data)
    # A centre is a cross clearly bigger than a dot, outlined in the background colour.
    marker, dot = km.markers[0], km.dots[0]
    assert marker.width > 2.5 * dot.width
    outline, cross = marker
    assert outline.get_stroke_color().to_hex().upper() == config.background_color.to_hex().upper()
    assert outline.get_stroke_width() > cross.get_stroke_width()


def _drawn_beside(block, animation: Animation) -> int:
    """Play ``animation`` frame by frame in a dry-run scene holding ``block``; the most
    mobjects outside the block that showed something in any one frame."""
    from manim import Scene, tempconfig

    most = [0]

    class Watching(Scene):
        def update_to_time(self, t):
            super().update_to_time(t)
            inside = {id(m) for m in block.get_family()}
            most[0] = max(most[0], sum(id(m) not in inside for m in _visible(self)))

    with tempconfig({"dry_run": True, "frame_rate": 10, "verbosity": "WARNING",
                     "progress_bar": "none"}):
        scene = Watching()
        scene.add(block)
        scene.play(animation, run_time=1)
    return most[0]


def test_kmeans_hidden_centres_flash_and_trail_nothing():
    """Without the centres, ``assign()`` and ``move()`` recolour and move them unseen:
    no line flashes out of an invisible centre, no trail follows one."""
    rng = np.random.default_rng(0)
    points = np.vstack([rng.normal(c, 0.6, (8, 2)) for c in ([0, 0], [4, 1], [1, 4])])
    km = KMeans(points, 3, points[[0, 1, 2]], show_centres=False)
    assert _drawn_beside(km, km.assign()) == 0
    assert _drawn_beside(km, km.move()) == 0
    assert _seen_centres(km) == 0
    # Revealed, the next steps draw them again; in one beat, in either order, the
    # flashes come in as the centres do.
    twin = KMeans(points, 3, points[[0, 1, 2]], show_centres=False)
    for k in (km, twin):
        _play(k.assign())
        _play(k.move())
    revealed_first = _drawn_beside(km, AnimationGroup(km.reveal_centres(), km.assign()))
    assert revealed_first > 0
    assert _drawn_beside(twin, AnimationGroup(twin.assign(), twin.reveal_centres())) == revealed_first
    assert _drawn_beside(km, km.move()) > 0
    assert _seen_centres(km) == pytest.approx(1.0)


def test_kmeans_centres_revealed_while_they_move_show_in_either_order():
    """``move()`` slides the centres without touching their colour: in the beat that
    reveals them, they end shown and at the means, whichever is listed first."""
    from manim import Scene, tempconfig

    rng = np.random.default_rng(0)
    points = np.vstack([rng.normal(c, 0.6, (8, 2)) for c in ([0, 0], [4, 1], [1, 4])])
    ends = []
    for reveal_first in (False, True):
        km = KMeans(points, 3, points[[0, 1, 2]], show_centres=False)
        _play(km.assign())
        steps = [km.move(), km.reveal_centres()]
        with tempconfig({"dry_run": True, "frame_rate": 10, "verbosity": "WARNING",
                         "progress_bar": "none"}):
            scene = Scene()
            scene.add(km)
            scene.play(AnimationGroup(*(steps[::-1] if reveal_first else steps)), run_time=1)
        assert _seen_centres(km) == pytest.approx(1.0)
        ends.append(np.array([m.get_center() for m in km.markers]))
        assert ends[-1][:, :2] == pytest.approx(np.array([km.axes.c2p(*c) for c in km.centers])[:, :2])
    assert ends[0] == pytest.approx(ends[1])


def _seen_centres(km) -> float:
    return max(float(m.get_stroke_opacity()) for m in km.markers.family_members_with_points())


def _plot_size(axes) -> np.ndarray:
    """Width and height of the plotted box, ticks aside."""
    lo = axes.c2p(axes.x_range[0], axes.y_range[0])
    hi = axes.c2p(axes.x_range[1], axes.y_range[1])
    return hi[:2] - lo[:2]


def test_equal_aspect_blocks_fill_a_9_by_6_2_box():
    square = np.array([[-1, -1], [1, 1], [-1, 1], [1, -1], [0, 0]], dtype=float)
    assert _plot_size(KMeans(square, 2, seed=0).axes) == pytest.approx((6.2, 6.2))
    assert _plot_size(KMeans(square * [4, 1], 2, seed=0).axes)[0] == pytest.approx(9.0)
    path = GradientPath(_bowl, _bowl_grad, (1.0, 1.0), 0.1, (-2, 2), (-2, 2))
    assert _plot_size(path.axes) == pytest.approx((6.2, 6.2))


# --- optimisation -------------------------------------------------------------------


def test_newton_steps_follow_the_recursion():
    f, df = (lambda x: x**2 - 2), (lambda x: 2 * x)
    newton = NewtonSteps(f, df, 3.0, (-1, 4))
    x = 3.0
    for _ in range(5):
        _play(newton.step())
        x = x - f(x) / df(x)
        assert newton.x == pytest.approx(x)
        assert newton.axes.p2c(newton.point.get_center()) == pytest.approx((x, f(x)), abs=1e-6)
    assert newton.x == pytest.approx(np.sqrt(2), abs=1e-6)
    # Minimising g: pass g' and g''.
    newton = NewtonSteps(lambda x: 4 * x**3 - 3, lambda x: 12 * x**2, 1.5, (0, 2))
    for _ in range(6):
        newton.step()
    assert newton.x == pytest.approx(0.75 ** (1 / 3))


def test_dichotomy_halves_the_bracket():
    f = lambda x: np.cos(x) - x  # noqa: E731
    dich = Dichotomy(f, 0.0, 1.5)
    a, b = 0.0, 1.5
    for _ in range(4):
        _play(dich.step())
        m = (a + b) / 2
        a, b = (a, m) if f(a) * f(m) <= 0 else (m, b)
        assert (dich.a, dich.b) == pytest.approx((a, b))
        assert (dich.lo.get_value(), dich.hi.get_value()) == pytest.approx((a, b))
    with pytest.raises(ValueError):
        Dichotomy(f, 1.0, 1.5)


def test_newton_leaves_its_range_like_the_gradient_blocks():
    f, df = (lambda x: np.exp(x) - 5), np.exp
    newton = NewtonSteps(f, df, 0.0, (-1, 2))
    _play(newton.step())
    assert newton.x == pytest.approx(4.0)  # 0 - (e^0 - 5) / e^0, outside (-1, 2)
    assert newton.escaped
    # The point slid down the tangent y = x - 4 to the edge of the plot and faded there.
    x, y = newton.axes.p2c(newton.point.get_center())
    assert x == pytest.approx(newton.axes.x_range[1])
    assert y == pytest.approx(x - 4)
    assert newton.point.get_fill_opacity() == 0
    assert isinstance(newton.step(), Wait)
    assert newton.xs == pytest.approx([0.0, 4.0])


def test_gradient_curve_escape_rolls_along_the_curve_to_the_edge():
    curve = GradientCurve(lambda x: x**2, lambda x: 2 * x, 2.0, 1.2, (-3, 3))
    _play(curve.step())  # to -2.8, still inside
    assert not curve.escaped
    _play(curve.step())  # to 3.92: out of the curve's domain
    assert curve.escaped
    assert curve.x == pytest.approx(-2.8 + 1.2 * 5.6)
    x, y = curve.axes.p2c(curve.point.get_center())
    assert (x, y) == pytest.approx((3.0, 9.0), abs=1e-3)  # on the curve, at its edge
    assert curve.point.get_fill_opacity() == 0
    assert isinstance(curve.step(), Wait)


def test_gradient_curve_steps_built_in_advance_fade_only_the_escaping_one():
    curve = GradientCurve(lambda x: x**2, lambda x: 2 * x, 2.0, 1.2, (-3, 3))
    inside, out = curve.step(), curve.step()  # both built before either plays
    assert curve.escaped
    _play(inside)
    assert curve.axes.p2c(curve.point.get_center()) == pytest.approx((-2.8, 7.84), abs=1e-6)
    assert curve.point.get_fill_opacity() == 1
    _play(out)
    assert curve.point.get_fill_opacity() == 0


def _bowl(x, y):
    return x**2 + 4 * y**2


def _bowl_grad(x, y):
    return 2 * x, 8 * y


def test_gradient_path_steps_and_level_lines():
    path = GradientPath(_bowl, _bowl_grad, (3.0, 1.5), 0.1, (-4, 4), (-2, 2))
    p = np.array([3.0, 1.5])
    for _ in range(3):
        _play(path.step())
        p = p - 0.1 * np.array(_bowl_grad(*p))
        assert path.position == pytest.approx(p)
        assert path.axes.p2c(path.point.get_center()) == pytest.approx(p, abs=1e-6)
    assert len(path.arrows) == 3
    for level, line in zip(path.level_values, path.level_lines):
        pts = np.array([path.axes.p2c(q) for q in line.get_anchors()[::7]])
        assert np.array([_bowl(*q) for q in pts]) == pytest.approx(level, rel=0.03)


def test_gradient_path_too_large_rate_escapes_and_stays_inside():
    path = GradientPath(_bowl, _bowl_grad, (3.0, 1.5), 0.3, (-4, 4), (-2, 2))
    for _ in range(4):
        _play(path.step())
    assert path.escaped
    x, y = path.axes.p2c(path.point.get_center())
    assert -4 - 1e-6 <= x <= 4 + 1e-6 and -2 - 1e-6 <= y <= 2 + 1e-6
    assert isinstance(path.step(), Animation)


def test_gradient_curve_converges_oscillates_or_diverges():
    f, df = (lambda x: x**2), (lambda x: 2 * x)
    for rate, sign_flips, escapes in ((0.2, False, False), (0.8, True, False), (1.2, True, True)):
        curve = GradientCurve(f, df, 2.0, rate, (-3, 3))
        xs, x = [], 2.0
        for _ in range(5):
            _play(curve.step())
            x = x - rate * df(x)
            xs.append(x)
            if curve.escaped:
                break
        assert curve.escaped == escapes
        if not escapes:
            assert curve.x == pytest.approx(xs[-1])
            assert curve.axes.p2c(curve.point.get_center()) == pytest.approx((x, f(x)), abs=1e-6)
        assert (np.diff(np.sign([2.0, *xs])) != 0).any() == sign_flips


# --- every block, moved, played in a scene, faded out -------------------------------


def _moved(block):
    block.scale(0.5).to_edge(LEFT)
    return block


def _histogram_case():
    hist = _moved(Histogram(VALUES, bins=6))
    dots = hist.dots(seed=1)

    def check(scene):
        counts, edges = np.histogram(VALUES, bins=6)
        for bar, c, lo, hi in zip(hist.bars, counts, edges[:-1], edges[1:]):
            (x0, y0), (x1, y1) = (hist.axes.p2c(bar.get_corner(v)) for v in ([-1, -1, 0], [1, 1, 0]))
            assert (x0, x1, y0, y1) == pytest.approx((lo, hi, 0, c), abs=1e-6)
        xs = [hist.axes.p2c(m[0].get_center())[0] for m in hist.markers]
        assert xs == pytest.approx([VALUES.mean(), np.median(VALUES)])

    steps = [lambda: hist.from_points(dots), hist.grow, lambda: hist.mark("mean"),
             lambda: hist.mark("median")]
    return hist, [dots], steps, check


def _boxplot_case():
    box = _moved(Boxplot(VALUES))
    dots = box.dots(seed=1)

    def check(scene):
        q1, med, q3 = np.quantile(VALUES, [0.25, 0.5, 0.75])
        ends = (box.line.p2n(box.box.get_left()), box.line.p2n(box.box.get_right()))
        assert ends == pytest.approx((q1, q3))
        assert box.line.p2n(box.median.get_center()) == pytest.approx(med)
        assert not [m for m in _visible(scene) if isinstance(m, Dot)]

    return box, [dots], [lambda: box.from_points(dots)], check


def _contingency_case():
    bars = _moved(ContingencyBars(TABLE))

    def check(scene):
        assert _bar_values(bars) == pytest.approx(TABLE / bars.y_max)

    return bars, [], [bars.to_proportions, bars.swap_grouping, bars.to_counts], check


def _fitline_case():
    fit = _moved(FitLine(X, Y))
    readout = fit.sse()

    def check(scene):
        b, a = np.polyfit(X, Y, 1)
        readout.update()
        assert _number(readout) == pytest.approx(((Y - a - b * X) ** 2).sum(), abs=0.01)
        for p in fit.line.get_start_and_end():
            x, y = fit.axes.p2c(p)
            assert y == pytest.approx(a + b * x, abs=1e-6)

    steps = [fit.show_residuals, fit.show_squares, lambda: fit.turn(0.5), fit.to_least_squares]
    return fit, [], steps, check


def _kmeans_case():
    rng = np.random.default_rng(0)
    data = np.vstack([rng.normal(c, 0.6, (15, 2)) for c in ([0, 0], [4, 1], [1, 4])])
    init = data[[0, 1, 2]]
    km = _moved(KMeans(data, 3, init))
    readout = km.wss()

    def check(scene):
        labels, centres = _lloyd(data, init.copy())[1]
        assert km.labels.tolist() == labels.tolist()
        assert np.array([km.axes.p2c(m.get_center()) for m in km.markers]) == pytest.approx(centres)
        readout.update()
        assert _number(readout) == pytest.approx(((data - centres[labels]) ** 2).sum(), abs=0.01)
        # Flashes and trails are gone: only the dots and the centres show.
        shown = {id(m) for part in (km.dots, km.markers) for m in part.get_family()}
        assert all(id(m) in shown for m in _visible(scene))

    return km, [], [km.assign, km.move, km.assign, km.move], check


def _newton_case(escape=False):
    if escape:
        f, df, x0, x_range = (lambda x: np.exp(x) - 5), np.exp, 0.0, (-1, 2)
    else:
        f, df, x0, x_range = (lambda x: x**2 - 2), (lambda x: 2 * x), 3.0, (-1, 4)
    newton = _moved(NewtonSteps(f, df, x0, x_range))

    def check(scene):
        x = x0
        for _ in range(3 if not escape else 1):
            x = x - f(x) / df(x)
        assert newton.x == pytest.approx(x)
        if not escape:
            assert newton.axes.p2c(newton.point.get_center()) == pytest.approx((x, f(x)), abs=1e-6)

    return newton, [], [newton.step] * 3, check


def _dichotomy_case():
    f = lambda x: np.cos(x) - x  # noqa: E731
    dich = _moved(Dichotomy(f, 0.0, 1.5))

    def check(scene):
        a, b = 0.0, 1.5
        for _ in range(3):
            m = (a + b) / 2
            a, b = (a, m) if f(a) * f(m) <= 0 else (m, b)
        dich.update()
        ends = sorted(dich.axes.p2c(p)[0] for p in dich.bracket[0].get_start_and_end())
        assert ends == pytest.approx([a, b])

    return dich, [], [dich.step] * 3, check


def _gradient_path_case(rate=0.1):
    path = _moved(GradientPath(_bowl, _bowl_grad, (3.0, 1.5), rate, (-4, 4), (-2, 2)))

    def check(scene):
        p = np.array([3.0, 1.5])
        for _ in range(3):  # until it leaves the plot; later steps wait
            p = p - rate * np.array(_bowl_grad(*p))
            if abs(p[0]) > 4 or abs(p[1]) > 2:
                break
        assert path.position == pytest.approx(p)
        if not path.escaped:
            assert path.axes.p2c(path.point.get_center()) == pytest.approx(p, abs=1e-6)

    return path, [], [path.step] * 3, check


def _gradient_curve_case(rate=0.2):
    f, df = (lambda x: x**2), (lambda x: 2 * x)
    curve = _moved(GradientCurve(f, df, 2.0, rate, (-3, 3)))

    def check(scene):
        x = 2.0
        for _ in range(3):  # until it leaves the curve's domain; later steps wait
            x = x - rate * df(x)
            if abs(x) > 3:
                break
        assert curve.x == pytest.approx(x)
        if not curve.escaped:
            assert curve.axes.p2c(curve.point.get_center()) == pytest.approx((x, f(x)), abs=1e-6)

    return curve, [], [curve.step] * 3, check


_CASES = {
    "histogram": _histogram_case,
    "boxplot": _boxplot_case,
    "contingency": _contingency_case,
    "fitline": _fitline_case,
    "kmeans": _kmeans_case,
    "newton": _newton_case,
    "newton_escape": lambda: _newton_case(escape=True),
    "dichotomy": _dichotomy_case,
    "gradient_path": _gradient_path_case,
    "gradient_path_escape": lambda: _gradient_path_case(rate=0.3),
    "gradient_curve": _gradient_curve_case,
    "gradient_curve_escape": lambda: _gradient_curve_case(rate=1.2),
}


@pytest.mark.parametrize("case", sorted(_CASES))
def test_block_moves_plays_in_a_scene_and_fades_out_whole(case):
    block, extras, steps, check = _CASES[case]()
    # Moved and scaled like any mobject, and still on screen.
    centre = block.get_center()
    assert np.isfinite(centre).all() and np.isfinite(block.width)
    w, h = config.frame_width / 2, config.frame_height / 2
    assert -w - 1e-6 <= block.get_left()[0] and block.get_right()[0] <= w + 1e-6
    assert -h - 1e-6 <= block.get_bottom()[1] and block.get_top()[1] <= h + 1e-6
    scene = _scene()
    scene.add(block, *extras)
    for step in steps:
        scene.play(step())
    # Nothing but the block shows once its animations are over, and its numbers
    # still match numpy although it was moved and scaled first.
    mine = {id(m) for m in block.get_family()}
    assert [type(m).__name__ for m in _visible(scene) if id(m) not in mine] == []
    check(scene)
    scene.play(FadeOut(block))
    assert [type(m).__name__ for m in _visible(scene)] == []


# --- slow: real renders -------------------------------------------------------------


needs_manim_stack = pytest.mark.skipif(
    shutil.which("dvisvgm") is None or shutil.which("ffmpeg") is None,
    reason="needs dvisvgm and ffmpeg",
)

_RENDERS = {
    "data": """
        hist = Histogram(np.random.default_rng(0).normal(0, 1, 40), bins=6)
        self.add(hist)
        self.play(hist.grow(), run_time=1)
    """,
    "regression": """
        fit = FitLine([1, 2, 3, 4], [1.5, 1.9, 3.4, 3.8])
        self.add(fit, fit.sse().to_corner(UR))
        self.play(fit.show_squares(), run_time=0.5)
        self.play(fit.to_least_squares(), run_time=1)
    """,
    "clustering": """
        pts = np.random.default_rng(0).normal(0, 1, (20, 2)) + np.repeat([[0, 0], [3, 2]], 10, 0)
        km = KMeans(pts, 2, seed=0)
        self.add(km)
        self.play(km.assign(), run_time=0.75)
        self.play(km.move(), run_time=0.75)
    """,
    "optim": """
        newton = NewtonSteps(lambda x: x**2 - 2, lambda x: 2 * x, 3.0, (-1, 4))
        self.add(newton)
        self.play(newton.step(), run_time=1.5)
    """,
}


@pytest.mark.slow
@needs_manim_stack
@pytest.mark.parametrize("module", sorted(_RENDERS))
def test_block_renders(tmp_path, module):
    names = {"data": "Histogram", "regression": "FitLine", "clustering": "KMeans",
             "optim": "NewtonSteps"}
    body = textwrap.indent(textwrap.dedent(_RENDERS[module]), " " * 8)
    (tmp_path / "scenes.py").write_text(
        "import numpy as np\nfrom manim import *\n"
        "from forge.video.scene_base import Lesson\n"
        f"from forge.video.kit.{module} import {names[module]}\n\n\n"
        f"class Demo(Lesson):\n    def construct(self):\n{body}",
        encoding="utf-8",
    )
    env = {k: v for k, v in os.environ.items() if k != "FORGE_SCENE_ID"}
    subprocess.run(
        [sys.executable, "-m", "manim", "-ql", "--disable_caching", "--progress_bar", "none",
         "--media_dir", str(tmp_path / "media"), "scenes.py", "Demo"],
        cwd=tmp_path, env=env, check=True, capture_output=True,
    )
    videos = list((tmp_path / "media").glob("videos/scenes/*/Demo.mp4"))
    assert videos and videos[0].stat().st_size > 0


def test_contingency_bars_keep_their_class_roles_through_a_swap():
    """``roles`` fixes the colour of each level of the class variable (the columns): a
    class keeps its colour when the bars regroup."""
    bars = ContingencyBars(TABLE, ["$a$", "$b$"], ["$x$", "$y$", "$z$"],
                           roles=["class1", "class0", "error"])
    want = [ROLES[r].upper() for r in ("class1", "class0", "error")]
    assert [_colour(bars.bars[1][j]) for j in range(3)] == want
    _play(bars.swap_grouping())
    assert [_colour(bars.bars[1][j]) for j in range(3)] == want
    assert [_colour(bars.bars[0][j]) for j in range(3)] == want
    legend = [_colour(item[0]) for item in bars.legend]
    assert legend == want
    with pytest.raises(ValueError, match="3 roles"):
        ContingencyBars(TABLE, roles=["class0"])


@pytest.mark.parametrize("where", ["ur", "ul", "below", None])
def test_contingency_bars_legend_where_asked(where):
    bars = ContingencyBars(TABLE, ["$a$", "$b$"], ["$x$", "$y$", "$z$"], legend=where)
    if where is None:
        assert len(bars.legend) == 0
        return
    axes = bars.axes
    if where == "ur":
        assert bars.legend.get_right()[0] == pytest.approx(axes.get_right()[0], abs=0.01)
        assert bars.legend.get_bottom()[1] > axes.get_top()[1]
    elif where == "ul":
        assert bars.legend.get_left()[0] == pytest.approx(axes.get_left()[0], abs=0.01)
        assert bars.legend.get_bottom()[1] > axes.get_top()[1]
    else:
        assert bars.legend.get_top()[1] < bars.group_labels.get_bottom()[1]
    _play(bars.swap_grouping())  # the legend stays where it was asked for
    if where == "below":
        assert bars.legend.get_top()[1] < bars.group_labels.get_bottom()[1]
    with pytest.raises(ValueError, match="legend"):
        ContingencyBars(TABLE, legend="top")
