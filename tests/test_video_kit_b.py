"""Tests for the kit's probability, estimation and classification blocks.

Fast tests build each block from small data and play its animations in a
dry-run scene (nothing is written), so the scene updates the block as it would
in a render; the readouts are then compared with values computed independently
(``statistics.NormalDist``, numpy). Slow tests render one short scene per
module with manim; run them with ``-m slow``.
"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import sys
import textwrap
from statistics import NormalDist

import numpy as np
import pytest

pytest.importorskip("manim")

from manim import (  # noqa: E402
    DOWN, ORIGIN, UP, UR, Animation, DecimalNumber, Dot, FadeIn, ManimColor, Scene, Succession,
    VGroup, config, tempconfig,
)

from forge.video import style  # noqa: E402
from forge.video.kit import classif, estimation, proba  # noqa: E402
from forge.video.kit.data import _Dashed  # noqa: E402
from forge.video.style import ROLES, SMALL  # noqa: E402

N = NormalDist()


@pytest.fixture(scope="module", autouse=True)
def _in_tmp(tmp_path_factory):
    """LaTeX caches under ./media: build the blocks in a scratch directory."""
    with pytest.MonkeyPatch.context() as mp:
        mp.chdir(tmp_path_factory.mktemp("kit_b"))
        yield


def _play(block, *animations, fade_in: bool = True) -> None:
    """Play animations on ``block`` in a dry-run scene, after fading it in.

    Fading in first matters: it is how a lesson shows a block, and the scene
    then updates the block through its own family, as in a render.
    """
    with tempconfig({"dry_run": True, "frame_rate": 4, "verbosity": "WARNING",
                     "progress_bar": "none"}):
        scene = Scene()
        if fade_in:
            scene.play(FadeIn(block), run_time=0.25)
        else:
            scene.add(block)
        for animation in animations:
            assert isinstance(animation, Animation)
            scene.play(animation, run_time=0.5)


def _number(readout) -> float:
    return readout.number.get_value()


def _opacity(mobject) -> float:
    return max(m.get_fill_opacity() for m in mobject.family_members_with_points())


def _drawn(readout) -> list:
    """The parts of a readout that show, after its label: what stands for its value."""
    return [m for m in readout.submobjects if m is not readout.label
            and m.family_members_with_points() and _opacity(m) > 0.05]


def _frames(block, animation, look, *, before=(), run_time: float = 2.0) -> None:
    """Fade ``block`` in, play ``before`` (callables returning animations), then build
    and play ``animation()``, calling ``look(scene)`` after each of its frames (60 a
    second): the scene's mobjects are then what that frame shows."""
    class Watching(Scene):
        watching = False

        def update_to_time(self, t):
            super().update_to_time(t)
            if self.watching:
                look(self)

    with tempconfig({"dry_run": True, "frame_rate": 60, "verbosity": "WARNING",
                     "progress_bar": "none"}):
        scene = Watching()
        scene.play(FadeIn(block), run_time=0.25)
        for step in before:
            scene.play(step(), run_time=0.5)
        scene.watching = True
        scene.play(animation(), run_time=run_time)


def _beside(block, scene, kind=DecimalNumber) -> list:
    """The mobjects of ``kind`` that the scene shows outside ``block``."""
    own = {id(m) for m in block.get_family()}
    return [m for m in scene.get_mobject_family_members()
            if isinstance(m, kind) and id(m) not in own and _opacity(m) > 0.05]


def _colour(mobject) -> ManimColor:
    return ManimColor(mobject.get_color())


# --- proba: DensityArea --------------------------------------------------------------


def test_density_area_reads_the_integral_up_to_t():
    area = proba.DensityArea(N.pdf, (-5, 5))
    area.t.set_value(1.3)
    area.update()
    assert _number(area.readout) == pytest.approx(N.cdf(1.3) - N.cdf(-5), abs=1e-5)
    area.t.set_value(-0.4)
    area.update()
    assert _number(area.readout) == pytest.approx(N.cdf(-0.4) - N.cdf(-5), abs=1e-5)


def test_density_area_slides_to_a_quantile():
    area = proba.DensityArea(N.pdf, (-5, 5))
    _play(area, area.to_quantile(0.9))
    # Areas start at the left end of the range.
    assert area.t.get_value() == pytest.approx(N.inv_cdf(0.9 + N.cdf(-5)), abs=1e-4)
    assert _number(area.readout) == pytest.approx(0.9, abs=1e-5)


def test_density_area_between_two_markers():
    area = proba.DensityArea(N.pdf, (-5, 5), interval=(-1, 1))
    assert area.t is area.hi
    assert _number(area.readout) == pytest.approx(N.cdf(1) - N.cdf(-1), abs=1e-5)
    _play(area, area.to_quantiles(0.025, 0.975))
    assert area.lo.get_value() == pytest.approx(-1.96, abs=1e-3)
    assert area.hi.get_value() == pytest.approx(1.96, abs=1e-3)
    assert _number(area.readout) == pytest.approx(0.95, abs=1e-5)


@pytest.mark.parametrize("ends", [(1.0, 1.02), (1.0, 1.0), (1.3, 1.25)])
def test_density_area_interval_labels_never_touch(ends):
    area = proba.DensityArea(N.pdf, (-4, 4), interval=(-1, 1))
    area.lo.set_value(ends[0])
    area.hi.set_value(ends[1])
    area.update()
    left, right = sorted(area.labels, key=lambda m: m.get_center()[0])
    assert left.get_right()[0] < right.get_left()[0]
    assert sorted(m.get_value() for m in area.labels) == pytest.approx(sorted(ends), abs=0.005)
    assert left.get_right()[0] <= area.plane.c2p(min(ends), 0)[0] + 0.3


def test_a_readout_fades_in_with_its_block():
    """FadeIn updates the faded copy it starts from; the readout must stay faded."""
    area = proba.DensityArea(N.pdf, (-4, 4))
    fade = FadeIn(area)
    fade.begin()
    fade.update_mobjects(0.1)
    fade.interpolate(0.2)
    assert _opacity(area.readout) < 0.5
    fade.finish()
    assert _opacity(area.readout) == pytest.approx(1.0)


# --- proba: CdfTrace -----------------------------------------------------------------


def test_cdf_trace_point_and_readout_follow_t():
    trace = proba.CdfTrace(N.pdf, N.cdf, (-4, 4))
    trace.t.set_value(0.7)
    trace.update()
    assert _number(trace.readout) == pytest.approx(N.cdf(0.7))
    dot = trace.point[-1]
    assert np.allclose(dot.get_center(), trace.cdf_plane.c2p(0.7, N.cdf(0.7)), atol=1e-6)
    _play(trace, trace.trace(), trace.to_quantile(0.5))
    assert trace.t.get_value() == pytest.approx(0.0, abs=1e-3)


def test_cdf_trace_integrates_the_density_without_a_cdf():
    trace = proba.CdfTrace(N.pdf, None, (-6, 6))
    for x in (-1.5, 0.0, 2.0):
        assert trace.cdf(x) == pytest.approx(N.cdf(x), abs=1e-5)


# --- proba: DiscreteLaw --------------------------------------------------------------

VALUES = [0, 1, 2, 3]
PROBS = [0.125, 0.375, 0.375, 0.125]


def test_discrete_law_highlights_an_event_and_shows_its_probability():
    law = proba.DiscreteLaw(VALUES, PROBS)
    _play(law, law.highlight(lambda k: k >= 2))
    assert _number(law.event_readout) == pytest.approx(0.5)
    assert _opacity(law.event_readout) == pytest.approx(1.0)
    hl, model = ManimColor(ROLES["highlight"]), ManimColor(ROLES["model"])
    assert [_colour(s) for s in law.sticks] == [model, model, hl, hl]
    _play(law, law.highlight([0]))
    assert _number(law.event_readout) == pytest.approx(0.125)
    assert [_colour(s) for s in law.sticks] == [hl, model, model, model]


def test_discrete_law_slides_the_mean_marker_to_the_expectation():
    law = proba.DiscreteLaw([1, 2, 6], [0.5, 0.25, 0.25])
    assert _opacity(law.mean_readout) == 0
    _play(law, law.show_mean())
    assert law.mean == pytest.approx(2.5)
    assert _number(law.mean_readout) == pytest.approx(2.5)
    apex = law.mean_marker[0].get_vertices()[0]
    assert np.allclose(apex, law.plane.c2p(2.5, 0), atol=1e-6)


def test_discrete_law_sample_counts_the_draws_of_the_rng():
    law = proba.DiscreteLaw(VALUES, PROBS)
    rng = np.random.default_rng(5)
    _play(law, law.sample(30, rng), law.sample(200, rng))
    check = np.random.default_rng(5)
    draws = np.concatenate([check.choice(4, size=30, p=PROBS), check.choice(4, size=200, p=PROBS)])
    expected = np.bincount(draws, minlength=4)
    assert law.counts.tolist() == expected.tolist()
    assert _number(law.count_readout) == 230
    tops = [bar.get_top()[1] for bar in law.bars]
    assert np.allclose(tops, [law.plane.c2p(0, f)[1] for f in expected / 230], atol=1e-6)


def test_discrete_law_rescales_probabilities_that_round_to_1():
    law = proba.DiscreteLaw([0, 1, 2], [0.2, 0.3, 0.5000005])
    assert law.probs.sum() == pytest.approx(1, abs=1e-15)
    _play(law, law.sample(10, np.random.default_rng(0)))
    assert law.counts.sum() == 10


def test_discrete_law_rejects_a_bad_law():
    with pytest.raises(ValueError, match="sum to 1"):
        proba.DiscreteLaw([0, 1], [0.5, 0.6])
    with pytest.raises(ValueError, match="distinct"):
        proba.DiscreteLaw([0, 0], [0.5, 0.5])


# --- proba: JointTable ---------------------------------------------------------------

TABLE = np.array([[0.1, 0.2, 0.1], [0.15, 0.25, 0.2]])


def _shown(cells) -> list[float]:
    return [c.number.get_value() for c in cells]


def test_joint_table_margins_are_the_sums():
    joint = proba.JointTable(TABLE, ["0", "1"], ["-1", "0", "1"], row_title="X", col_title="Y")
    assert all(_opacity(c.number) == 0 for c in joint.margins[1])
    _play(joint, joint.marginal(1), joint.marginal(0))
    assert _shown(joint.margins[1]) == pytest.approx(TABLE.sum(axis=1).tolist())
    assert _shown(joint.margins[0]) == pytest.approx(TABLE.sum(axis=0).tolist())
    assert all(_opacity(c.number) == pytest.approx(1.0) for c in joint.margins[0])


def test_joint_table_conditions_a_row_then_a_column_then_resets():
    joint = proba.JointTable(TABLE, ["0", "1"], ["-1", "0", "1"])
    _play(joint, joint.marginal(1), joint.condition(0, 1))
    # 0.25, 0.4166.., 0.3333..: rounded at 2 decimals so that they add up to 1 as shown.
    assert _shown(joint.cells[1]) == pytest.approx([0.25, 0.42, 0.33])
    assert _shown(joint.cells[0]) == pytest.approx(TABLE[0].tolist())
    assert _shown(joint.margins[1]) == pytest.approx([TABLE[0].sum(), 1.0])
    assert _opacity(joint.cells[0][0].number) < 0.5 < _opacity(joint.cells[1][0].number)
    _play(joint, joint.condition(1, 2))
    assert [joint.cells[i][2].number.get_value() for i in range(2)] == pytest.approx([0.33, 0.67])
    assert _shown(joint.cells[1])[:2] == pytest.approx(TABLE[1, :2].tolist())
    _play(joint, joint.reset())
    assert np.allclose([_shown(r) for r in joint.cells], TABLE)


def test_joint_table_conditional_adds_up_as_shown():
    table = [[0.05, 0.10, 0.08, 0.07], [0.12, 0.06, 0.10, 0.02], [0.03, 0.15, 0.12, 0.10]]
    joint = proba.JointTable(table, ["0", "1", "2"], ["1", "2", "3", "4"])
    _play(joint, joint.condition(0, 2))
    shown = np.array(_shown(joint.cells[2]))
    exact = np.array(table[2]) / sum(table[2])  # 0.075, 0.375, 0.3, 0.25: rounding each gives 0.99
    assert round(shown.sum(), 9) == 1
    assert np.allclose(shown * 100, np.round(shown * 100))
    assert np.all(np.abs(shown - exact) < 0.01)


def test_joint_table_marginal_restores_the_numbers_it_dims():
    joint = proba.JointTable(TABLE, ["0", "1"], ["-1", "0", "1"])
    _play(joint, joint.marginal(0))
    assert all(_opacity(c.number) == pytest.approx(1.0) for row in joint.cells for c in row)


def _apart(a, b) -> bool:
    return (a.get_right()[0] <= b.get_left()[0] or b.get_right()[0] <= a.get_left()[0]
            or a.get_top()[1] <= b.get_bottom()[1] or b.get_top()[1] <= a.get_bottom()[1])


@pytest.mark.parametrize("axis", [0, 1])
@pytest.mark.parametrize("dimmed", [False, True])
def test_joint_table_marginal_copies_cross_no_number(axis, dimmed):
    """In every frame, a flying copy overlaps no number or label but the one it leaves,
    nor another copy; each copy shows at full opacity at some point, dimmed cell or not."""
    joint = proba.JointTable(TABLE, ["0", "1"], ["-1", "0", "1"], row_title="X", col_title="Y")
    numbers = [c.number for row in joint.cells for c in row] + [
        c.number for side in (0, 1) for c in joint.margins[side]]
    labels = [*joint.row_labels, *joint.col_labels]
    sources, brightest = {}, {}

    def look(scene):
        copies = _beside(joint, scene)
        shown = [n for n in numbers if _opacity(n) > 0.05] + labels
        for copy in copies:
            brightest[id(copy)] = max(brightest.get(id(copy), 0.0), _opacity(copy))
            # The number it leaves: under it when it first shows.
            source = sources.setdefault(id(copy), min(
                numbers, key=lambda n: np.linalg.norm(n.get_center() - copy.get_center())))
            for n in shown:
                if n is not source:
                    assert _apart(copy, n), (copy.get_value(), n.get_value())
            for other in copies:
                if other is not copy:
                    assert _apart(copy, other), (copy.get_value(), other.get_value())

    # After condition(), the cells of the other lines are dimmed.
    before = [lambda: joint.condition(1 - axis, 0)] if dimmed else []
    _frames(joint, lambda: joint.marginal(axis), look, before=before)
    assert len(brightest) == TABLE.size
    assert set(brightest.values()) == {1.0}


@pytest.mark.parametrize("axis", [0, 1])
def test_joint_table_marginal_after_condition_sums_the_joint_law(axis):
    """After ``condition()``, ``marginal()`` goes back to the joint law first: each
    copy shows the joint probability that its cell shows as it leaves, and the
    margin ends on the joint sums."""
    joint = proba.JointTable(TABLE, ["0", "1"], ["-1", "0", "1"])
    numbers = [c.number for row in joint.cells for c in row]
    seen = {}

    def look(scene):
        for copy in _beside(joint, scene):
            if id(copy) not in seen:
                source = min(numbers, key=lambda n: np.linalg.norm(n.get_center() - copy.get_center()))
                seen[id(copy)] = (copy.get_value(), source.get_value())

    _frames(joint, lambda: joint.marginal(axis), look, before=[lambda: joint.condition(0, 0)])
    assert len(seen) == TABLE.size
    assert all(value == pytest.approx(source) for value, source in seen.values())
    assert sorted(value for value, _ in seen.values()) == pytest.approx(sorted(TABLE.flat))
    assert [c.number.get_value() for c in joint.margins[axis]] == pytest.approx(TABLE.sum(axis))
    assert [c.number.get_value() for row in joint.cells for c in row] == pytest.approx(list(TABLE.flat))


# --- proba: LikelihoodCurve ----------------------------------------------------------

SAMPLE = [1.2, 2.3, 0.7, 1.9, 2.8, 1.5]


def _normal_pdf(x: float, m: float) -> float:
    return math.exp(-((x - m) ** 2) / 2) / math.sqrt(2 * math.pi)


def test_likelihood_curve_slides_to_the_maximiser():
    lik = proba.LikelihoodCurve(None, (-1, 4), sample=SAMPLE, pdf=_normal_pdf, theta=0.0)
    step = 5 / 2000
    _play(lik, lik.to_max())
    assert lik.theta.get_value() == pytest.approx(np.mean(SAMPLE), abs=step)
    expected = sum(math.log(_normal_pdf(x, lik.theta.get_value())) for x in SAMPLE)
    assert _number(lik.readout) == pytest.approx(expected)
    tops = [line.get_end()[1] for line in lik.factors]
    th = lik.theta.get_value()
    assert np.allclose(tops, [lik.data_plane.c2p(x, _normal_pdf(x, th))[1] for x in SAMPLE])


def _uniform_pdf(x: float, theta: float) -> float:
    return 1 / theta if 0 <= x <= theta else 0.0


def test_likelihood_curve_with_a_zero_density():
    """Uniform(0, θ): the likelihood is 0 below max(sample), θ^-n above."""
    sample = [0.4, 1.3, 0.9, 2.1, 1.7]
    lik = proba.LikelihoodCurve(None, (0.5, 4), sample=sample, pdf=_uniform_pdf, theta=1.0)
    assert lik.theta_hat == pytest.approx(max(sample), abs=3.5 / 2000)
    assert lik.theta_hat >= max(sample)
    _play(lik)
    assert [d.get_tex_string() for d in _drawn(lik.readout)] == [r"-\infty"]  # -inf: -oo
    assert _opacity(lik.rider) == 0  # no dot
    # The curve starts at max(sample): nothing is drawn left of it.
    start = lik.plane.c2p(max(sample), 0)[0]
    assert min(piece.get_left()[0] for piece in lik.curve) >= start - 0.01
    _play(lik, lik.to_max(), fade_in=False)
    assert _drawn(lik.readout) == [lik.readout.number]
    assert _number(lik.readout) == pytest.approx(-5 * math.log(lik.theta.get_value()))


def test_a_readout_shows_a_dash_for_a_value_it_cannot_show():
    value = [math.nan]
    readout = proba._Readout("x", lambda: value[0], ROLES["model"])
    number_left = readout.number.get_left()[0]
    _play(readout)
    dash = _drawn(readout)
    assert [d.get_tex_string() for d in dash] == [r"\text{---}"]
    # On the readout's line, after its label, where the number goes.
    assert dash[0].get_left()[0] == pytest.approx(number_left)
    assert abs(dash[0].get_y() - readout.label[1].get_y()) < 0.02
    value[0] = 0.25
    readout.update()
    assert _drawn(readout) == [readout.number] and _number(readout) == 0.25
    # +inf too; -inf only where it reads -oo (a likelihood of 0).
    for bad in (math.inf, -math.inf):
        value[0] = bad
        readout.update()
        assert [d.get_tex_string() for d in _drawn(readout)] == [r"\text{---}"]
    hidden = proba._Readout("x", lambda: math.nan, ROLES["model"], shown=False)
    assert _opacity(hidden) == 0


def test_a_block_readout_shows_a_dash_for_nan():
    area = proba.DensityArea(lambda x: math.nan if x > 0 else N.pdf(x), (-4, 4), t=1.0, y_max=0.5)
    _play(area)
    assert [d.get_tex_string() for d in _drawn(area.readout)] == [r"\text{---}"]


def test_a_readout_dash_moves_and_scales_with_its_block():
    """Moved and scaled, then made NaN in the middle of an animation, the readout shows
    its dash where the number was, at the number's scale."""
    def pdf(x: float) -> float:
        return math.nan if x > 2 else N.pdf(x)

    area = proba.DensityArea(pdf, (-4, 4), t=0.0, y_max=0.5).scale(0.5).to_corner(UR)
    _play(area)
    readout = area.readout
    number_left, axis = readout.number.get_left()[0], readout.label[1].get_y()
    _play(area, area.t.animate.set_value(3.0).build(), fade_in=False)
    dash = _drawn(readout)
    assert [d.get_tex_string() for d in dash] == [r"\text{---}"]
    assert dash[0].get_left()[0] == pytest.approx(number_left)
    assert abs(dash[0].get_y() - axis) < 0.01
    plain = proba.DensityArea(pdf, (-4, 4), t=3.0, y_max=0.5)
    _play(plain)
    assert dash[0].height == pytest.approx(0.5 * _drawn(plain.readout)[0].height)


@pytest.mark.parametrize("interval", [(-4, -3.9), (3.9, 4), (-4, 4), (-4.5, -3.95)])
def test_density_area_values_stay_within_the_plot_width(interval):
    area = proba.DensityArea(N.pdf, (-4, 4), interval=interval)
    _play(area)
    plane, (left, right) = area.plane, area.labels
    lo, hi = plane.c2p(plane.x0, 0)[0], plane.c2p(plane.x1, 0)[0]
    assert left.get_left()[0] >= lo - 1e-6 and right.get_right()[0] <= hi + 1e-6
    assert left.get_right()[0] < right.get_left()[0]  # apart


def _density_area_at_the_end():
    area = proba.DensityArea(N.pdf, (-4, 4), t=4.0)
    return area, area.labels[0], area.plane, []


def _uniform_to_its_last_quantile():
    area = proba.DensityArea(lambda x: 1.0, (0, 1), t=0.5)
    return area, area.labels[0], area.plane, [area.to_quantile(1.0)]


def _cdf_traced_to_the_start():
    cdf = proba.CdfTrace(N.pdf, N.cdf, (-4, 4))
    return cdf, cdf.label, cdf.cdf_plane, [cdf.trace(-4.0)]


def _likelihood_at_the_end():
    lik = proba.LikelihoodCurve(None, (-1, 4), sample=SAMPLE, pdf=_normal_pdf, theta=4.0)
    return lik, lik.label, lik.plane, []


def _threshold_by_the_edge():
    two = classif.TwoDensities(0, 1, 2, 1, x_range=(-4, 6), threshold=5.98, posterior=True)
    return two, two.label, two.posterior_plane, []


@pytest.mark.parametrize("build", [_density_area_at_the_end, _uniform_to_its_last_quantile,
                                   _cdf_traced_to_the_start, _likelihood_at_the_end,
                                   _threshold_by_the_edge])
def test_a_value_under_a_plot_stays_within_its_width(build):
    """A value that follows its marker along the bottom of a plot stops at the plot's
    ends rather than hang over them."""
    block, label, plane, steps = build()
    _play(block, *steps)
    lo, hi = plane.c2p(plane.x0, plane.y0)[0], plane.c2p(plane.x1, plane.y0)[0]
    assert lo - 1e-6 <= label.get_left()[0] and label.get_right()[0] <= hi + 1e-6


def test_likelihood_curve_of_a_given_function():
    lik = proba.LikelihoodCurve(lambda p: 7 * math.log(p) + 3 * math.log(1 - p), (0.01, 0.99))
    assert lik.theta_hat == pytest.approx(0.7, abs=0.98 / 2000)
    lik.theta.set_value(0.4)
    lik.update()
    assert _number(lik.readout) == pytest.approx(7 * math.log(0.4) + 3 * math.log(0.6))


# --- estimation: SamplingDistribution ------------------------------------------------


def _draw(rng):
    return rng.normal(1.0, 2.0, 8)


def test_sampling_distribution_reproduces_the_estimates_and_their_histogram():
    dist = estimation.SamplingDistribution(_draw, np.mean, 120, truth=1.0, seed=3)
    rng = np.random.default_rng(3)
    expected = np.array([np.mean(_draw(rng)) for _ in range(120)])
    assert dist.estimates == pytest.approx(expected)
    anim = dist.draw(20)
    _play(dist, anim, dist.draw(100), dist.bias(), dist.sd())
    assert dist.landed() == 120
    assert _number(dist.bias_readout) == pytest.approx(expected.mean() - 1.0)
    assert _number(dist.sd_readout) == pytest.approx(expected.std(ddof=1))
    # The bricks pile into the histogram of the estimates.
    plane = dist.plane
    left = [plane.c2p(e, 0)[0] for e in dist.edges]
    xs = np.array([brick.get_center()[0] for brick in dist.bricks])
    piles = np.histogram(xs, bins=left)[0]
    assert piles.tolist() == np.histogram(expected, bins=dist.edges)[0].tolist()
    assert max(brick.get_top()[1] for brick in dist.bricks) <= dist.plane.c2p(0, 1)[1] + 1e-6


def test_sampling_distribution_first_bricks_read_and_the_scale_grows():
    dist = estimation.SamplingDistribution(_draw, np.mean, 400, seed=5)
    plot = (dist.plane.c2p(0, 1) - dist.plane.c2p(0, 0))[1]
    _play(dist, dist.draw(15))
    first = dist.bricks[0].height
    assert first > 0.6 * plot / 6  # six bricks to the plot's height at first
    _play(dist, dist.draw(385), fade_in=False)
    tallest = np.bincount(dist._bin).max()
    assert dist.bricks[0].height < first
    assert max(brick.get_top()[1] for brick in dist.bricks) <= dist.plane.c2p(0, 1)[1] + 1e-6
    assert tallest * dist.bricks[0].height <= plot


def test_sampling_distribution_readouts_follow_the_landed_estimates():
    dist = estimation.SamplingDistribution(_draw, np.median, 50, truth=1.0, seed=1)
    _play(dist, dist.draw(10), dist.bias())
    first = dist.estimates[:10]
    assert _number(dist.bias_readout) == pytest.approx(first.mean() - 1.0)
    assert dist.sd_readout.opacity.get_value() == 0


def test_sampling_distribution_steps_are_checked():
    dist = estimation.SamplingDistribution(_draw, np.mean, 10, seed=0)
    assert dist.add(Dot()) is dist  # manim's own VGroup.add
    with pytest.raises(ValueError, match="truth"):
        dist.bias()
    dist.draw(8)
    with pytest.raises(ValueError, match="only 2"):
        dist.draw(3)


# --- estimation: Monte Carlo ---------------------------------------------------------


def _in_disc(x: float, y: float) -> bool:
    return x * x + y * y <= 1


def test_darts_estimate_the_area_from_the_points_thrown():
    darts = estimation.MonteCarloDarts(_in_disc, 400, region=(-1, 1, -1, 1), target=math.pi, seed=2)
    rng = np.random.default_rng(2)
    xs, ys = rng.uniform(-1, 1, 400), rng.uniform(-1, 1, 400)
    assert darts.xy == pytest.approx(np.column_stack([xs, ys]))
    _play(darts, darts.throw(100))
    hits = xs[:100] ** 2 + ys[:100] ** 2 <= 1
    assert _number(darts.count_readout) == 100
    assert _number(darts.estimate_readout) == pytest.approx(4 * hits.mean())
    assert _number(darts.target_readout) == pytest.approx(math.pi)
    colours = {_colour(d) for d, h in zip(darts.dots, hits) if h}
    assert colours == {ManimColor(ROLES["data"])}
    _play(darts, darts.throw(300))
    assert _number(darts.estimate_readout) == pytest.approx(4 * np.mean(xs ** 2 + ys ** 2 <= 1))
    with pytest.raises(ValueError, match="only 0"):
        darts.throw(1)


def test_monte_carlo_mean_estimates_the_integral():
    mc = estimation.MonteCarloMean(lambda x: x * x, (0, 2), 80, target=8 / 3, seed=4)
    u = np.random.default_rng(4).uniform(0, 2, 80)
    assert mc.u == pytest.approx(u)
    _play(mc, mc.throw(30))
    assert _number(mc.estimate_readout) == pytest.approx(2 * np.mean(u[:30] ** 2))
    line = mc.mean_line[1]
    assert line.get_center()[1] == pytest.approx(mc.plane.c2p(0, np.mean(u[:30] ** 2))[1])
    top = mc.sticks[0][1].get_center()
    assert np.allclose(top, mc.plane.c2p(u[0], u[0] ** 2), atol=1e-6)
    # The count grows from 0 to 80 without closing the gap to the next readout.
    gap = mc.estimate_readout.get_left()[0] - mc.count_readout.number.get_right()[0]
    _play(mc, mc.throw(50), fade_in=False)
    assert _number(mc.count_readout) == 80
    assert mc.estimate_readout.get_left()[0] - mc.count_readout.number.get_right()[0] > 0.5
    assert gap > 0.5


def test_monte_carlo_mean_hangs_from_zero_when_the_integrand_goes_negative():
    mc = estimation.MonteCarloMean(math.cos, (0, 2.5), 60, target=math.sin(2.5), seed=5)
    u = np.random.default_rng(5).uniform(0, 2.5, 60)
    plane = mc.plane
    zero = plane.c2p(0, 0)[1]
    assert plane.y0 < 0 < plane.y1
    assert plane.axes.x_axis.get_stroke_opacity() == 0  # the bottom edge is not the axis...
    axis = plane.submobjects[-1]
    assert axis.get_start()[1] == pytest.approx(zero) == axis.get_end()[1]  # ...y = 0 is
    _play(mc, mc.throw(60))
    assert _number(mc.estimate_readout) == pytest.approx(2.5 * np.mean(np.cos(u)))
    i = int(np.argmin(np.cos(u)))
    line, dot = mc.sticks[i]
    assert line.get_start()[1] == pytest.approx(zero)
    assert dot.get_center()[1] == pytest.approx(plane.c2p(0, math.cos(u[i]))[1])
    mean = float(np.mean(np.cos(u)))
    shade = mc.mean_line[0]
    assert shade.get_bottom()[1] == pytest.approx(min(zero, plane.c2p(0, mean)[1]))


# --- classif: TwoDensities -----------------------------------------------------------


def _error(mu0, s0, mu1, s1, pi0, t):
    n0, n1 = NormalDist(mu0, s0), NormalDist(mu1, s1)
    if mu1 >= mu0:
        return pi0 * (1 - n0.cdf(t)) + (1 - pi0) * n1.cdf(t)
    return pi0 * n0.cdf(t) + (1 - pi0) * (1 - n1.cdf(t))


@pytest.mark.parametrize("params", [(0, 1, 2, 1, 0.5), (0, 1, 2.5, 1.5, 0.7), (3, 1, 0, 0.5, 0.4)])
def test_two_densities_error_readout(params):
    two = classif.TwoDensities(*params)
    _play(two, two.error())
    for t in (0.8, 1.7):
        two.threshold.set_value(t)
        two.update()
        assert _number(two.readout) == pytest.approx(_error(*params, t))


def test_two_densities_equal_variances_one_crossing_is_the_bayes_rule():
    two = classif.TwoDensities(0, 1, 2, 1, pi0=0.7)
    expected = 1 + math.log(0.7 / 0.3) / 2
    assert two.crossings == pytest.approx([expected])
    _play(two, two.to_best_threshold())
    assert two.threshold.get_value() == pytest.approx(expected)
    assert two.bayes_risk == pytest.approx(_error(0, 1, 2, 1, 0.7, expected))
    _play(two, two.show_bayes_rule())
    assert _number(two.readout) == pytest.approx(_error(0, 1, 2, 1, 0.7, expected))


def test_two_densities_best_single_threshold_with_unequal_variances():
    two = classif.TwoDensities(0, 1, 2.5, 1.6, pi0=0.6, posterior=True)
    _play(two, two.to_bayes())  # the alias
    t = two.threshold.get_value()
    assert t == pytest.approx(two.best_threshold())
    assert two.f0(t) == pytest.approx(two.f1(t))
    assert two.posterior(t) == pytest.approx(0.5)
    dot = two.posterior_dot.get_center()
    assert np.allclose(dot, two.posterior_plane.c2p(t, 0.5), atol=1e-6)
    # The best single threshold: a local minimum of the single-threshold error.
    assert all(two.error_probability(t) <= two.error_probability(t + d) for d in (-0.2, 0.2))


def test_two_densities_error_areas_read_as_error_apart_from_the_threshold():
    two = classif.TwoDensities(0, 1, 1, 3, pi0=0.5, posterior=True)
    err, param = ManimColor(ROLES["error"]), ManimColor(ROLES["param"])
    areas = list(two.error_areas)
    assert [a.get_fill_color() for a in areas] == [err, err]
    # Class 0's errors denser than class 1's: one colour, two opacities.
    opacities = [round(a.get_fill_opacity(), 3) for a in areas]
    assert opacities[0] > opacities[1] > 0
    assert two.readout.number.get_fill_color() == err
    assert two.marker.get_stroke_color() == param != err
    _play(two, two.show_bayes_rule())
    bayes = list(two.bayes_areas)
    assert {a.get_fill_color() for a in bayes} == {err}
    assert {round(a.get_fill_opacity(), 3) for a in bayes} == set(opacities)


def test_two_densities_best_rule_can_be_to_predict_one_class_everywhere():
    """With (μ0, σ0, μ1, σ1, π0) = (2, 1, 0, 3, 0.3) the best crossing errs 0.3048
    while calling everything 1 errs π0 = 0.3: the threshold goes to the edge."""
    two = classif.TwoDensities(2, 1, 0, 3, pi0=0.3)
    crossing = min(two.error_probability(r) for r in two._roots())
    assert crossing == pytest.approx(0.3048, abs=1e-4)
    assert two.constant_rule == 1
    x1 = two.plane.x1
    assert two.best_threshold() == x1  # class 1 lies left of the threshold: all of the plot
    assert two.error_probability(two.best_threshold()) == pytest.approx(0.3, abs=1e-3)
    _play(two, two.to_best_threshold(), two.error())
    assert two.threshold.get_value() == pytest.approx(x1)
    assert two.marker.get_x() == pytest.approx(two.plane.c2p(x1, 0)[0])
    assert _number(two.readout) == pytest.approx(0.3, abs=1e-12)
    # Mirrored: class 1 on the right, the threshold parks at the left edge.
    mirror = classif.TwoDensities(-2, 1, 0, 3, pi0=0.3)
    assert mirror.constant_rule == 1 and mirror.best_threshold() == mirror.plane.x0
    # And as usual a crossing when one beats both constant rules.
    usual = classif.TwoDensities(0, 1, 2.5, 2, pi0=0.7)
    assert usual.constant_rule is None
    assert usual.best_threshold() in usual._roots()


@pytest.mark.parametrize("mu0", [2, -2])
def test_two_densities_at_an_edge_read_as_one_class_everywhere(mu0):
    """Parked at an edge of the plot, the threshold stands for ±∞: the readout is the
    constant rule's error itself, and no value is printed under the line."""
    two = classif.TwoDensities(mu0, 1, 0, 3, pi0=0.3, show_readout=True)
    _play(two)
    assert _opacity(two.label) == pytest.approx(1.0)  # an ordinary threshold
    _play(two, two.to_best_threshold(), fade_in=False)
    edge = two.threshold.get_value()
    assert edge in (two.plane.x0, two.plane.x1)
    assert _number(two.readout) == pytest.approx(0.3, abs=1e-12)
    assert two.error_probability() == pytest.approx(0.3, abs=1e-12)
    assert two.error_probability(edge) == pytest.approx(0.30016, abs=1e-5)  # a given t is that t
    assert _opacity(two.label) == 0


def test_two_densities_reveal_errors_with_or_without_the_readout():
    two = classif.TwoDensities(0, 1, 2, 1, show_errors=False)
    _play(two, two.reveal_errors(readout=False))
    assert _opacity(two.error_areas) == pytest.approx(0.6) and _opacity(two.readout) == 0
    _play(two, two.reveal_readout(), fade_in=False)
    assert _opacity(two.readout) == pytest.approx(1.0)
    both = classif.TwoDensities(0, 1, 2, 1, show_errors=False)
    _play(both, both.reveal_errors())  # by default with the readout of their total
    assert _opacity(both.error_areas) == pytest.approx(0.6) and _opacity(both.readout) == pytest.approx(1.0)


def _errors_revealed():
    two = classif.TwoDensities(0, 1, 2, 1, show_errors=False)
    shown = classif.TwoDensities(0, 1, 2, 1)
    return two, [two.reveal_errors()], lambda b: b.error_areas[0], shown


def _bayes_areas_shown():
    two = classif.TwoDensities(0, 1, 2.5, 2, pi0=0.7)
    return two, [two.show_bayes_rule()], lambda b: b.bayes_areas[0], None


def _crossing_marks_shown():
    two = classif.TwoDensities(0, 1, 2.5, 2, pi0=0.7)
    return two, [two.show_bayes_rule()], lambda b: b.crossing_marks[0], None


def _threshold_onto_the_plot():
    logit = classif.LogisticCurve(-3, 0, (-1, 4))  # b = 0: no threshold to start with
    return logit, [logit.b.animate.set_value(2).build()], lambda b: b.marker[1], None


def _likelihood_back_from_zero():
    lik = proba.LikelihoodCurve(None, (0.5, 4), sample=[0.4, 1.3, 2.1], pdf=_uniform_pdf, theta=1.0)
    return lik, [lik.theta.animate.set_value(3.0).build()], lambda b: b.rider[1], None


@pytest.mark.parametrize("build", [_errors_revealed, _bayes_areas_shown, _crossing_marks_shown,
                                   _threshold_onto_the_plot, _likelihood_back_from_zero])
def test_a_redrawn_part_has_its_real_extent_once_it_shows(build):
    """A part redrawn every frame that starts hidden (or leaves and comes back) is the
    real thing once it shows: a camera can frame it by its width and height."""
    block, steps, part, reference = build()
    _play(block, *steps)
    piece = part(block)
    pieces = piece.family_members_with_points()
    assert max(max(m.get_fill_opacity(), m.get_stroke_opacity() * (m.get_stroke_width() > 0))
               for m in pieces) > 0.05
    points = np.vstack([m.points for m in pieces])
    lo, hi = points.min(axis=0), points.max(axis=0)
    assert piece.width == pytest.approx(float(hi[0] - lo[0]))
    assert piece.height == pytest.approx(float(hi[1] - lo[1]))
    assert piece.width > 0.1 or piece.height > 0.1
    if reference is not None:
        _play(reference)
        assert piece.width == pytest.approx(part(reference).width)


def test_hidden_error_areas_keep_their_real_extent():
    """Before their reveal, the error areas are there, transparent, at their size."""
    two = classif.TwoDensities(0, 1, 2, 1, show_errors=False)
    _play(two)
    shown = classif.TwoDensities(0, 1, 2, 1)
    _play(shown)
    assert _opacity(two.error_areas) == 0
    assert [a.width for a in two.error_areas] == pytest.approx([a.width for a in shown.error_areas])


def test_two_densities_that_never_cross_predict_one_class():
    two = classif.TwoDensities(0, 3, 0, 1, pi0=0.9)  # π0·f0 above π1·f1 everywhere
    assert two._roots() == [] and two.crossings == []
    assert two.constant_rule == 0
    assert two.best_threshold() == two.plane.x1  # nothing on the plot is called 1


def _weighted(mu0, s0, mu1, s1, pi0):
    return (lambda x: pi0 * NormalDist(mu0, s0).pdf(x),
            lambda x: (1 - pi0) * NormalDist(mu1, s1).pdf(x))


@pytest.mark.parametrize("params, risk", [
    ((0, 1, 1, 3, 0.5), 0.2467), ((0, 1, 2.5, 2, 0.7), 0.1339), ((0, 2, 1.5, 0.6, 0.3), 0.1323),
])
def test_two_densities_bayes_rule_with_two_crossings(params, risk):
    from scipy.integrate import quad

    two = classif.TwoDensities(*params, posterior=True)
    f0, f1 = _weighted(*params)
    # Crossings: the sign changes of π0 f0 − π1 f1 on a fine grid of the plot.
    xs = np.linspace(two.plane.x0, two.plane.x1, 200001)
    diff = np.array([f0(x) - f1(x) for x in xs[::50]])
    changes = np.flatnonzero(np.diff(np.sign(diff)))
    assert len(two.crossings) == len(changes) == 2
    for r, i in zip(two.crossings, changes):
        assert xs[::50][i] <= r <= xs[::50][i + 1]
        assert f0(r) == pytest.approx(f1(r), rel=1e-9)
    cuts = [-np.inf, *two.crossings, np.inf]
    reference = sum(quad(lambda x: min(f0(x), f1(x)), a, b)[0] for a, b in zip(cuts, cuts[1:]))
    assert two.bayes_risk == pytest.approx(reference, abs=1e-8)
    assert two.bayes_risk == pytest.approx(risk, abs=5e-5)
    assert two.bayes_risk < two.error_probability(two.best_threshold())
    _play(two, two.error(), two.show_bayes_rule())
    assert _number(two.readout) == pytest.approx(two.bayes_risk)
    # Every crossing is marked (a line, then a dot on the posterior: the marks are
    # redrawn with become(), which keeps the first build's classes), and the
    # posterior crosses 1/2 under each mark.
    lines, dots = two.crossing_marks[0::2], two.crossing_marks[1::2]
    assert len(lines) == len(dots) == 2
    for r, line, dot in zip(two.crossings, lines, dots):
        assert line.get_center()[0] == pytest.approx(two.plane.c2p(r, 0)[0])
        assert np.allclose(dot.get_center(), two.posterior_plane.c2p(r, 0.5), atol=1e-6)
        assert two.posterior(r) == pytest.approx(0.5)
    assert [lab.get_value() for lab in two.crossing_labels] == pytest.approx(two.crossings)
    assert all(_opacity(lab) == pytest.approx(1.0) for lab in two.crossing_labels)
    assert _opacity(two.label) == 0  # the single threshold is faded out
    _play(two, two.to_best_threshold(), fade_in=False)
    assert _number(two.readout) == pytest.approx(two.error_probability(two.best_threshold()))
    assert _opacity(two.label) == pytest.approx(1.0)


@pytest.mark.parametrize("params", [(0, 1, 2.5, 2, 0.7), (0, 1, 2, 1, 0.5), (3, 1, 0, 1.5, 0.4)])
def test_two_densities_posterior_label_clear_of_the_curve(params):
    two = classif.TwoDensities(*params, posterior=True, posterior_label=r"P(Y = 1 \mid x)")
    box = two.posterior_label
    pts = two.posterior_curve.points
    inside = ((pts[:, 0] > box.get_left()[0] - 0.05) & (pts[:, 0] < box.get_right()[0] + 0.05)
              & (pts[:, 1] > box.get_bottom()[1] - 0.05) & (pts[:, 1] < box.get_top()[1] + 0.05))
    assert not inside.any()


# --- classif: KnnPlot ----------------------------------------------------------------

KNN_POINTS = [(0.1, 0.1), (0.2, 0.3), (0.9, 0.8), (0.7, 0.9), (0.45, 0.5), (0.6, 0.55)]
KNN_LABELS = [0, 0, 1, 1, 0, 1]


def test_knn_grows_to_the_kth_neighbour_and_votes():
    knn = classif.KnnPlot(KNN_POINTS, KNN_LABELS, (0.5, 0.5))
    dist = np.hypot(*(np.array(KNN_POINTS) - (0.5, 0.5)).T)
    order = np.argsort(dist)
    _play(knn, knn.grow(3))
    assert knn.neighbours(3).tolist() == order[:3].tolist()
    assert knn.radius.get_value() == pytest.approx(dist[order[2]])
    votes = np.bincount(np.array(KNN_LABELS)[order[:3]], minlength=2)
    assert [_number(r) for r in knn.vote_readouts] == votes.tolist()
    winner = int(np.argmax(votes))
    assert _colour(knn.query_dot[0]) == ManimColor(ROLES[f"class{winner}"])
    assert len(knn.rings) == 3


def test_knn_tie_leaves_the_query_undecided():
    knn = classif.KnnPlot(KNN_POINTS, KNN_LABELS, (0.5, 0.5))
    assert knn.vote(2) is None
    _play(knn, knn.grow(1), knn.grow(2))
    assert _colour(knn.query_dot[0]) == ManimColor(ROLES["muted"])


def test_knn_steps_built_in_advance_play_in_order():
    knn = classif.KnnPlot(KNN_POINTS, KNN_LABELS, (0.5, 0.5))
    first, second = knn.grow(1), knn.grow(3)
    nearest = KNN_LABELS[knn.neighbours(1)[0]]
    _play(knn, first)
    assert _colour(knn.query_dot[0]) == ManimColor(ROLES[f"class{nearest}"])
    _play(knn, second, fade_in=False)
    assert _colour(knn.query_dot[0]) == ManimColor(ROLES[f"class{knn.vote(3)}"])
    again = classif.KnnPlot(KNN_POINTS, KNN_LABELS, (0.5, 0.5))
    _play(again, Succession(again.grow(1), again.grow(2)))
    assert _colour(again.query_dot[0]) == ManimColor(ROLES["muted"])


KNN3_POINTS = [(0.3, 0.1), (-0.2, 0.35), (0.1, -0.5), (-0.55, -0.2), (0.6, 0.5), (-0.7, 0.6),
               (0.9, -0.6), (1.2, 0.3), (-1.1, -0.9), (1.3, 1.1)]
KNN3_LABELS = [0, 1, 1, 0, 2, 2, 2, 1, 0, 2]


def test_knn_three_classes_plurality_and_tie():
    knn = classif.KnnPlot(KNN3_POINTS, KNN3_LABELS, (0, 0))
    order = np.argsort(np.hypot(*np.array(KNN3_POINTS).T), kind="stable")
    votes = {k: np.bincount(np.array(KNN3_LABELS)[order[:k]], minlength=3) for k in (4, 7)}
    assert votes[4].tolist() == [2, 2, 0] and knn.vote(4) is None  # a tie for the most
    assert votes[7].tolist() == [2, 2, 3] and knn.vote(7) == 2  # 3 of 7: a plurality
    _play(knn, knn.grow(4))
    assert _colour(knn.query_dot[0]) == ManimColor(ROLES["muted"])
    assert [_number(r) for r in knn.vote_readouts] == [2, 2, 0]
    _play(knn, knn.grow(7), fade_in=False)
    class2 = ROLES.get("class2") or ROLES["data"]  # the documented fallback
    assert _colour(knn.query_dot[0]) == ManimColor(class2)
    assert [_number(r) for r in knn.vote_readouts] == [2, 2, 3]


# --- classif: SplitShuffle -----------------------------------------------------------


def test_split_shuffle_draws_test_sets_from_the_rng():
    split = classif.SplitShuffle(12, 4, errors=[0.25, 0.5, 0.0])
    rng = np.random.default_rng(9)
    _play(split, split.reshuffle(rng), split.reshuffle(rng))
    check = np.random.default_rng(9)
    check.choice(12, 4, replace=False)
    expected = np.zeros(12, bool)
    expected[check.choice(12, 4, replace=False)] = True
    assert split.test.tolist() == expected.tolist()
    ys = np.array([item.get_center()[1] for item in split.items])
    assert ys[expected].max() < ys[~expected].min()
    hl = ManimColor(ROLES["highlight"])
    assert all(_colour(item) == hl for item, t in zip(split.items, expected) if t)
    assert _number(split.readout) == pytest.approx(0.375)
    assert len(split.chart) == 3  # the mean line and two dots
    err = ManimColor(ROLES["error"])
    assert _colour(split.readout.number) == err and _colour(split.chart[0]) == err
    scale = sorted(m.get_value() for m in split.get_family()
                   if isinstance(m, DecimalNumber) and m.font_size == pytest.approx(SMALL))
    assert scale == pytest.approx([0.0, 0.5])
    split.reshuffle(rng)
    with pytest.raises(ValueError, match="all 3"):
        split.reshuffle(rng)


# --- classif: ConfusionTable ---------------------------------------------------------


def test_confusion_table_fills_pairs_and_reads_the_error_rate():
    table = classif.ConfusionTable(np.zeros((2, 2), int))
    pairs = [(0, 0), (0, 1), (1, 1), (1, 1), (1, 0), (0, 0), (1, 1)]
    _play(table, table.fill(pairs[:2]), table.fill(pairs[2:], batch=True), table.error_rate(),
          table.highlight_errors())
    expected = np.zeros((2, 2), int)
    np.add.at(expected, tuple(np.array(pairs).T), 1)
    assert table.counts.tolist() == expected.tolist()
    assert [[c.number.get_value() for c in row] for row in table.cells] == expected.tolist()
    assert _number(table.readout) == pytest.approx(2 / 7)
    fills = [[c.box.get_fill_opacity() for c in row] for row in table.cells]
    assert fills[0][1] > 0 and fills[1][0] > 0 and fills[0][0] == fills[1][1] == 0
    assert all(_opacity(token) == 0 for token in table.tokens)


def test_confusion_table_counts_land_with_their_tokens():
    table = classif.ConfusionTable([[3, 1], [0, 2]])
    table.fill([(1, 0)])
    table.tokens.clock.set_value(0.5)
    table.update()
    assert table.cells[1][0].number.get_value() == 0
    table.tokens.clock.set_value(1.0)
    table.update()
    assert table.cells[1][0].number.get_value() == 1
    assert table.shown_error_rate() == pytest.approx(2 / 7)


# --- classif: LogisticCurve ----------------------------------------------------------


def test_logistic_curve_threshold_follows_a_and_b():
    logit = classif.LogisticCurve(-3, 2, (-1, 4), points=[0, 1, 2, 3], labels=[0, 0, 1, 1])
    _play(logit, logit.b.animate.set_value(4).build())
    assert logit.threshold() == pytest.approx(0.75)
    assert np.allclose(logit.marker[1].get_center(), logit.plane.c2p(0.75, 0.5), atol=1e-6)
    # The marker is redrawn with become(): its glyphs, not its attributes, follow.
    assert logit.marker[2].get_center()[0] == pytest.approx(logit.plane.c2p(0.75, 0)[0])
    assert logit.p(2.0) == pytest.approx(1 / (1 + math.exp(-(-3 + 4 * 2))))
    assert np.allclose(logit.dots[2].get_center(), logit.plane.c2p(2, 1))
    logit.b.set_value(0)
    logit.update()
    assert logit.threshold() is None
    # No threshold to show: the marker is drawn transparent, at the plot's end.
    assert all(m.get_fill_opacity() == 0 and (m.get_stroke_opacity() == 0 or m.get_stroke_width() == 0)
               for m in logit.marker.family_members_with_points())


def test_logistic_curve_threshold_marker_scales_with_the_block():
    def marker_size(scale: float) -> tuple[float, float]:
        logit = classif.LogisticCurve(-3, 2, (-1, 4)).scale(scale)
        _play(logit, logit.b.animate.set_value(2.5).build())  # redrawn after the scaling
        return logit.marker[1].width, logit.marker[2].height

    full, half = marker_size(1.0), marker_size(0.5)
    assert half == pytest.approx((full[0] / 2, full[1] / 2), rel=0.02)


@pytest.mark.parametrize("separator", [".", ","])
@pytest.mark.parametrize("scale", [1.0, 0.5])
def test_readouts_in_a_row_keep_apart_as_a_value_grows(separator, scale, monkeypatch):
    """a goes from 0.5 to −1234.57: b moves along rather than be written over, at the
    row's gap (which scales with the block) and no more."""
    monkeypatch.setattr(style, "DECIMAL", separator)
    logit = classif.LogisticCurve(0.5, 2, (-1, 4)).scale(scale)
    a, b = logit.readouts
    gaps = []

    def look(scene):
        gaps.append(b.label.get_left()[0] - max(d.get_right()[0] for d in _drawn(a)))

    _frames(logit, lambda: logit.a.animate.set_value(-1234.57), look, run_time=1.0)
    assert a.number.get_value() == pytest.approx(-1234.57)
    assert min(gaps) >= 0.7 * scale - 1e-6
    assert gaps[-1] <= 0.7 * scale + 1e-6  # against the widest number, at the gap


def test_logistic_curve_fades_in_without_points():
    with tempconfig({"dry_run": True, "frame_rate": 10, "verbosity": "WARNING",
                     "progress_bar": "none"}):
        Scene().play(FadeIn(classif.LogisticCurve(-3, 2, (-1, 4))), run_time=0.3)


def test_a_redrawn_dashed_line_keeps_its_dash_count_through_rounding_noise():
    """3.2 long in dashes of 0.08 is 20 dashes exactly: a length a hair longer, as a
    redrawn line gets in the middle of a FadeIn, must not tip it to 21."""
    for noise in (0.0, 1e-12, -1e-12):
        assert len(_Dashed(ORIGIN, (3.2 + noise) * UP, dash_length=0.08).submobjects) == 20


@pytest.mark.parametrize("k", [2, 3])
def test_confusion_table_fills_about_60_percent_of_the_frame_height(k):
    table = classif.ConfusionTable(np.zeros((k, k), int))
    assert 0.5 * config.frame_height <= table.height <= 0.7 * config.frame_height


def _places(block) -> set[int]:
    return {m.num_decimal_places for m in block.get_family() if isinstance(m, DecimalNumber)}


@pytest.mark.parametrize("decimals", [1, 2, 3])
def test_two_densities_prints_every_number_with_its_decimals(decimals):
    """The threshold's value, the crossings' and the error: one ``decimals`` for all
    (the threshold showed 172.52 under decimals=1)."""
    two = classif.TwoDensities(179, 7.26, 166, 6.01, pi0=0.5, posterior=True, decimals=decimals,
                               show_readout=True)
    _play(two, two.to_best_threshold(), two.show_bayes_rule())
    assert _places(two) == {decimals}
    assert two.label.get_value() == pytest.approx(two.threshold.get_value())


@pytest.mark.parametrize("decimals", [1, 2])
def test_logistic_curve_prints_every_number_with_its_decimals(decimals):
    """The threshold's marker and the a, b readouts (the "1" on the axis is a label)."""
    logit = classif.LogisticCurve(-1, 0.3, (18, 44), decimals=decimals, show_threshold=False)
    _play(logit, logit.a.animate.set_value(-11.0).build(), logit.b.animate.set_value(0.36).build(),
          logit.reveal_threshold())
    readouts = [r.number for r in logit.readouts]
    assert {m.num_decimal_places for m in readouts} == {decimals}
    # The marker is redrawn: become copies glyphs, not a DecimalNumber's attributes.
    drawn = [g for g in logit.marker[2] if g.get_fill_opacity() > 0]
    expected = DecimalNumber(11 / 0.36, num_decimal_places=decimals)
    assert len(drawn) == len(expected)  # 30.6 or 30.56
    assert VGroup(*drawn).width == pytest.approx(expected.width * drawn[0].height / expected[0].height, rel=0.02)


def _digit_height(size: float) -> float:
    return DecimalNumber(8, num_decimal_places=0, font_size=size).height


@pytest.mark.parametrize("width, height", [(7.0, 5.2), (12.0, 6.5), (9.0, 4.8), (5.0, 3.0)])
def test_confusion_table_takes_the_size_it_is_given(width, height):
    """It fits the box and fills it one way; counts and labels grow with the cells, and
    never go below the style's SMALL."""
    table = classif.ConfusionTable([[356, 1], [10, 202]], labels=["B", "M"], width=width,
                                   height=height, show_readout=True)
    assert table.width <= 1.01 * width and table.height <= 1.01 * height
    assert max(table.width / width, table.height / height) > 0.97
    count = table.cells[1][1].number  # 202: its digits
    assert count[0].height >= 0.99 * DecimalNumber(2, num_decimal_places=0, font_size=style.SMALL)[0].height


def test_confusion_table_counts_grow_with_the_cells():
    small, big = (classif.ConfusionTable([[3, 1], [0, 2]], width=w, height=h) for w, h in ((7, 5.2), (12, 7)))
    ratio = [t.cells[0][0].number.height / t.cells[0][0].box.height for t in (small, big)]
    assert big.cells[0][0].box.height > 1.2 * small.cells[0][0].box.height
    assert ratio[1] == pytest.approx(ratio[0], rel=0.02)
    assert big.cells[0][0].number.height > _digit_height(style.BODY)


def test_two_panel_blocks_give_each_plot_room():
    cdf = proba.CdfTrace(N.pdf, N.cdf, (-4, 4))
    two = classif.TwoDensities(0, 1, 2, 1.5, posterior=True)
    lik = proba.LikelihoodCurve(None, (-1, 4), sample=SAMPLE, pdf=_normal_pdf)
    for plane in (cdf.density_plane, cdf.cdf_plane, two.plane, two.posterior_plane,
                  lik.plane, lik.data_plane):
        assert plane.axes.y_axis.height >= 2.3


# --- every block ---------------------------------------------------------------------

BLOCKS = {
    "DensityArea": lambda: proba.DensityArea(N.pdf, (-4, 4)),
    "CdfTrace": lambda: proba.CdfTrace(N.pdf, N.cdf, (-4, 4)),
    "DiscreteLaw": lambda: proba.DiscreteLaw(VALUES, PROBS),
    "JointTable": lambda: proba.JointTable(TABLE, ["0", "1"], ["-1", "0", "1"], row_title="X",
                                           col_title="Y"),
    "LikelihoodCurve": lambda: proba.LikelihoodCurve(None, (-1, 4), sample=SAMPLE, pdf=_normal_pdf),
    "SamplingDistribution": lambda: estimation.SamplingDistribution(_draw, np.mean, 50, truth=1.0),
    "MonteCarloDarts": lambda: estimation.MonteCarloDarts(_in_disc, 100, target=math.pi / 4),
    "MonteCarloMean": lambda: estimation.MonteCarloMean(math.cos, (0, 2.5), 50, target=math.sin(2.5)),
    "TwoDensities": lambda: classif.TwoDensities(0, 1, 2.5, 2, pi0=0.7, posterior=True,
                                                 posterior_label="P"),
    "KnnPlot": lambda: classif.KnnPlot(KNN3_POINTS, KNN3_LABELS, (0, 0)),
    "SplitShuffle": lambda: classif.SplitShuffle(30, 8, errors=[0.25, 0.375, 0.125]),
    "ConfusionTable": lambda: classif.ConfusionTable(np.zeros((3, 3), int)),
    "LogisticCurve": lambda: classif.LogisticCurve(-3, 2, (-1, 4), points=[0, 1, 2, 3],
                                                   labels=[0, 0, 1, 1]),
}


@pytest.mark.parametrize("name", sorted(BLOCKS))
def test_a_block_is_centred_and_fits_the_frame(name):
    block = BLOCKS[name]()
    assert np.all(np.abs(block.get_center()[:2]) < 0.05)
    assert block.width <= config.frame_width - 2 * 0.3
    assert block.height <= config.frame_height - 2 * 0.3


@pytest.mark.parametrize("name", sorted(BLOCKS))
def test_a_block_shadows_no_manim_attribute(name):
    """``self.points = data`` broke moves and fades in a block; none of the kit's own
    attributes or methods may reuse a name that a VGroup has."""
    block = BLOCKS[name]()
    manim_names = set(dir(VGroup()))
    # What manim's metaclass puts in every subclass's namespace.
    injected = set(vars(type("Empty", (VGroup,), {})))
    for part in [block, *block.get_family()]:
        cls = type(part)
        if not cls.__module__.startswith("forge.video.kit"):
            continue
        own = set(vars(part)) - set(vars(VGroup()))
        own |= {n for c in cls.__mro__ if c.__module__.startswith("forge.video.kit")
                for n in vars(c) if n not in injected and not n.startswith("__")}
        assert not own & manim_names, f"{cls.__name__}: {sorted(own & manim_names)}"


# --- slow: one real render per module ------------------------------------------------

needs_render = pytest.mark.skipif(
    shutil.which("latex") is None or shutil.which("dvisvgm") is None
    or shutil.which("ffmpeg") is None,
    reason="needs latex, dvisvgm and ffmpeg",
)

_SCENES = {
    "proba": """
        from statistics import NormalDist
        from manim import FadeIn
        from forge.video.scene_base import Lesson
        from forge.video.kit.proba import DensityArea

        class Demo(Lesson):
            def construct(self):
                area = DensityArea(NormalDist().pdf, (-4, 4), t=-1.5)
                self.play(FadeIn(area), run_time=0.4)
                self.play(area.to_quantile(0.9), run_time=1)
    """,
    "estimation": """
        import numpy as np
        from manim import FadeIn
        from forge.video.scene_base import Lesson
        from forge.video.kit.estimation import SamplingDistribution

        class Demo(Lesson):
            def construct(self):
                dist = SamplingDistribution(lambda rng: rng.normal(0, 1, 5), np.mean, 60, truth=0)
                self.play(FadeIn(dist), run_time=0.4)
                self.play(dist.draw(60), run_time=1)
    """,
    "classif": """
        from manim import FadeIn
        from forge.video.scene_base import Lesson
        from forge.video.kit.classif import TwoDensities

        class Demo(Lesson):
            def construct(self):
                two = TwoDensities(0, 1, 1, 3, posterior=True)
                self.play(FadeIn(two), two.error(), run_time=0.4)
                self.play(two.show_bayes_rule(), run_time=1)
    """,
}


@pytest.mark.slow
@needs_render
@pytest.mark.parametrize("module", sorted(_SCENES))
def test_a_kit_scene_renders(module, tmp_path):
    (tmp_path / "scenes.py").write_text(textwrap.dedent(_SCENES[module]), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "FORGE_SCENE_ID"}  # alone, no cues
    subprocess.run(
        [sys.executable, "-m", "manim", "-ql", "--disable_caching", "--progress_bar", "none",
         "--media_dir", str(tmp_path / "media"), "scenes.py", "Demo"],
        cwd=tmp_path, env=env, check=True, capture_output=True,
    )
    videos = list((tmp_path / "media").glob("videos/scenes/*/Demo.mp4"))
    assert videos and videos[0].stat().st_size > 0


# --- parts the narration names later (hide flags and reveals) ------------------------


def _seen(mobject) -> float:
    """The most opaque fill or stroke among the parts of ``mobject``."""
    return max(max(m.get_fill_opacity(), m.get_stroke_opacity() if m.get_stroke_width() > 0 else 0)
               for m in mobject.family_members_with_points())


def _knn_pair(grow_other: bool):
    """The same 12 points, then with y in other units (standardised: a new plot)."""
    points = np.random.default_rng(0).normal(size=(12, 2)).round(2)
    labels = [0, 1] * 6
    src = classif.KnnPlot(points, labels, (0.1, 0.2), width=6, height=3)
    dst = classif.KnnPlot(points * [1, 3], labels, (0.1, 0.6), width=6, height=3).shift(0.5 * DOWN)
    _play(src, src.grow(3))
    if grow_other:
        _play(dst, dst.grow(3))
    return src, dst


@pytest.mark.parametrize("grow_other", [False, True])
def test_knn_morph_to_moves_dots_and_rings_by_position(grow_other):
    """Nothing collapses: the circle and the rings move with the query and their dots, and
    fade when the other plot has none (Transform into the other block made a white blob)."""
    src, dst = _knn_pair(grow_other)
    ringed = sorted(src.neighbours(3).tolist())
    # From the points: become keeps the class of its first parts (VectorizedPoint, 0.01 wide).
    ring_width = max(np.ptp(r.points[:, 0]) for r in src.rings)
    animation = src.morph_to(dst, run_time=1)
    animation.begin()
    animation.interpolate(0.5)
    still = animation.mobject  # still copies: plane, dots, query, circle, rings, readouts
    for i, dot in enumerate(still[1]):
        assert dot.get_center() == pytest.approx((src.dots[i].get_center() + dst.dots[i].get_center()) / 2,
                                                  abs=1e-6)
    query = (src.query_dot.get_center() + dst.query_dot.get_center()) / 2
    assert still[3].get_center() == pytest.approx(query, abs=1e-6)
    assert still[3].width == pytest.approx((src.circle.width + (dst.circle.width if grow_other
                                                                 else src.circle.width)) / 2)
    either = sorted(set(ringed) | set(dst.neighbours(3).tolist() if grow_other else []))
    rings = still[4]
    assert len(rings) == len(either)
    for ring, i in zip(rings, either):  # ring i stays around dot i, at its size
        assert ring.get_center() == pytest.approx(still[1][i].get_center(), abs=1e-6)
        assert ring.width == pytest.approx(ring_width, rel=0.3)
        assert ring.get_stroke_opacity() > 0.3


def test_knn_morph_to_hands_over_to_the_other_plot():
    src, dst = _knn_pair(False)
    before = [m.points.copy() for m in dst.family_members_with_points()]
    with tempconfig({"dry_run": True, "frame_rate": 4, "verbosity": "WARNING", "progress_bar": "none"}):
        scene = Scene()
        scene.add(src)
        scene.play(src.morph_to(dst), run_time=0.5)
        assert src not in scene.mobjects and dst in scene.mobjects
        assert [m for m in scene.mobjects if m is not dst] == []
    after = [m.points for m in dst.family_members_with_points()]
    assert len(after) == len(before) and all(np.allclose(a, b) for a, b in zip(after, before))
    scene_two = classif.KnnPlot(np.zeros((3, 2)) + [[0, 0], [1, 1], [2, 0]], [0, 1, 0], (1, 0.5))
    with pytest.raises(ValueError, match="12 points"):
        src.morph_to(scene_two)


def test_knn_query_hidden_until_revealed():
    points = np.random.default_rng(0).normal(size=(10, 2)).round(2)
    shown = classif.KnnPlot(points, [0, 1] * 5, (0.1, 0.2))
    knn = classif.KnnPlot(points, [0, 1] * 5, (0.1, 0.2), show_query=False)
    assert (knn.width, knn.height) == pytest.approx((shown.width, shown.height))
    _play(knn)
    assert _seen(knn.query_dot) == 0
    _play(knn, knn.reveal_query(), fade_in=False)
    assert _seen(knn.query_dot) == pytest.approx(1.0)


def test_logistic_curve_and_half_line_hidden_until_revealed():
    shown = classif.LogisticCurve(-3, 2, (-1, 4))
    logit = classif.LogisticCurve(-3, 2, (-1, 4), show_curve=False, show_half=False)
    assert (logit.width, logit.height) == pytest.approx((shown.width, shown.height))
    _play(logit)
    assert _seen(logit.curve) == 0 and _seen(logit.half) == 0
    _play(logit, logit.reveal_curve(), fade_in=False)
    assert _seen(logit.curve) == pytest.approx(1.0) and _seen(logit.half) == 0
    _play(logit, logit.reveal_half(), fade_in=False)
    assert _seen(logit.half) == pytest.approx(_seen(shown.half))


def test_logistic_curve_takes_the_role_of_its_curve():
    assert _colour(classif.LogisticCurve(-3, 2, (-1, 4)).curve) == ManimColor(ROLES["model"])
    logit = classif.LogisticCurve(-3, 2, (-1, 4), role="class1")
    _play(logit, logit.b.animate.set_value(3).build())
    assert _colour(logit.curve) == ManimColor(ROLES["class1"])
    with pytest.raises(KeyError, match="nope"):
        classif.LogisticCurve(-3, 2, (-1, 4), role="nope")


def test_two_densities_posterior_hidden_until_revealed():
    """Laid out as with the posterior; hidden, the threshold and its value stop at the
    densities' plot, and come down with the posterior's."""
    shown = classif.TwoDensities(0, 1, 2, 1.2, pi0=0.6, posterior=True)
    two = classif.TwoDensities(0, 1, 2, 1.2, pi0=0.6, posterior=True, show_posterior=False)
    assert (two.width, two.height) == pytest.approx((shown.width, shown.height))
    # As built, before any update: a still frame (self.add, then wait) runs no updater.
    built_bottom = two.axes.c2p(0, 0)[1]
    assert built_bottom - 0.6 < two.label.get_top()[1] < built_bottom
    _play(two)
    assert _seen(two.posterior_panel) == 0 and _seen(two.posterior_dot) == 0
    top_bottom = two.axes.c2p(0, 0)[1]
    assert two.marker.get_bottom()[1] == pytest.approx(top_bottom, abs=0.02)
    assert two.label.get_top()[1] < top_bottom and two.label.get_top()[1] > top_bottom - 0.6
    _play(two, two.reveal_posterior(), fade_in=False)
    assert _seen(two.posterior_panel) == pytest.approx(_seen(shown.posterior_panel))
    assert _seen(two.posterior_dot) > 0.9
    low_bottom = two.posterior_plane.c2p(0, 0)[1]
    assert two.marker.get_bottom()[1] == pytest.approx(low_bottom, abs=0.02)
    assert two.label.get_top()[1] < low_bottom
    with pytest.raises(ValueError, match="posterior=True"):
        classif.TwoDensities(0, 1, 2, 1, show_posterior=False).reveal_posterior()


def test_split_shuffle_first_split_without_its_error_dot():
    """The first test set comes without its error, which ``record_error()`` (or the
    next reshuffle) brings in, so that it can come in the sentence naming it."""
    split = classif.SplitShuffle(12, 4, errors=[0.25, 0.5, 0.0])
    rng = np.random.default_rng(9)
    _play(split, split.reshuffle(rng))
    assert split.test.sum() == 4
    assert len(split.chart) == 1 and not split.chart.family_members_with_points()
    assert _opacity(split.readout) == 0
    _play(split, split.record_error(), fade_in=False)
    assert len(split.chart) == 2 and _number(split.readout) == pytest.approx(0.25)
    with pytest.raises(ValueError, match="recorded"):
        split.record_error()
    asked = classif.SplitShuffle(12, 4, errors=[0.25, 0.5])
    _play(asked, asked.reshuffle(np.random.default_rng(9), record=True))
    assert len(asked.chart) == 2 and _number(asked.readout) == pytest.approx(0.25)


# --- ConfusionTable orientation -------------------------------------------------------


def test_confusion_table_with_the_prediction_in_rows():
    table = classif.ConfusionTable(np.zeros((2, 2), int), rows="predicted")
    assert table.row_title.tex_string == r"\hat Y" and table.col_title.tex_string == "Y"
    anim = table.fill([(1, 0), (1, 1), (0, 0)])
    # A token takes its true class's colour, whatever the orientation.
    assert [_colour(t) for t in table.tokens][:3] == [
        ManimColor(ROLES["class1"]), ManimColor(ROLES["class1"]), ManimColor(ROLES["class0"])]
    _play(table, anim, table.error_rate())
    # Rows: the prediction; columns: the true class.
    assert table.counts.tolist() == [[1, 1], [0, 1]]
    assert [[c.number.get_value() for c in row] for row in table.cells] == [[1, 1], [0, 1]]
    assert _number(table.readout) == pytest.approx(1 / 3)
    with pytest.raises(ValueError, match="rows"):
        classif.ConfusionTable(np.zeros((2, 2), int), rows="columns")
