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

from manim import Animation, Dot, FadeIn, ManimColor, Scene, tempconfig  # noqa: E402

from forge.video.kit import classif, estimation, proba  # noqa: E402
from forge.video.style import ROLES  # noqa: E402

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
    row = TABLE[1] / TABLE[1].sum()
    assert _shown(joint.cells[1]) == pytest.approx(row.tolist())
    assert _shown(joint.cells[0]) == pytest.approx(TABLE[0].tolist())
    assert _shown(joint.margins[1]) == pytest.approx([TABLE[0].sum(), 1.0])
    assert _opacity(joint.cells[0][0].number) < 0.5 < _opacity(joint.cells[1][0].number)
    _play(joint, joint.condition(1, 2))
    col = TABLE[:, 2] / TABLE[:, 2].sum()
    assert [joint.cells[i][2].number.get_value() for i in range(2)] == pytest.approx(col.tolist())
    assert _shown(joint.cells[1])[:2] == pytest.approx(TABLE[1, :2].tolist())
    _play(joint, joint.reset())
    assert np.allclose([_shown(r) for r in joint.cells], TABLE)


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
    anim = dist.add(20)
    _play(dist, anim, dist.add(100), dist.bias(), dist.sd())
    assert dist.landed() == 120
    assert _number(dist.bias_readout) == pytest.approx(expected.mean() - 1.0)
    assert _number(dist.sd_readout) == pytest.approx(expected.std(ddof=1))
    # The bricks pile into the histogram of the estimates.
    plane = dist.plane
    left = [plane.c2p(e, 0)[0] for e in dist.edges]
    xs = np.array([brick.get_center()[0] for brick in dist.bricks])
    piles = np.histogram(xs, bins=left)[0]
    assert piles.tolist() == np.histogram(expected, bins=dist.edges)[0].tolist()


def test_sampling_distribution_readouts_follow_the_landed_estimates():
    dist = estimation.SamplingDistribution(_draw, np.median, 50, truth=1.0, seed=1)
    _play(dist, dist.add(10), dist.bias())
    first = dist.estimates[:10]
    assert _number(dist.bias_readout) == pytest.approx(first.mean() - 1.0)
    assert dist.sd_readout.opacity.get_value() == 0


def test_sampling_distribution_steps_are_checked():
    dist = estimation.SamplingDistribution(_draw, np.mean, 10, seed=0)
    assert dist.add(Dot()) is dist  # VGroup.add still works
    with pytest.raises(ValueError, match="truth"):
        dist.bias()
    dist.add(8)
    with pytest.raises(ValueError, match="only 2"):
        dist.add(3)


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


def test_two_densities_slides_to_the_bayes_point_with_equal_variances():
    two = classif.TwoDensities(0, 1, 2, 1, pi0=0.7)
    _play(two, two.to_bayes())
    expected = 1 + math.log(0.7 / 0.3) / 2
    assert two.threshold.get_value() == pytest.approx(expected)


def test_two_densities_bayes_point_between_the_means_with_unequal_variances():
    two = classif.TwoDensities(0, 1, 2.5, 1.6, pi0=0.6, posterior=True)
    _play(two, two.to_bayes())
    t = two.threshold.get_value()
    assert 0 < t < 2.5
    assert two.f0(t) == pytest.approx(two.f1(t))
    assert two.posterior(t) == pytest.approx(0.5)
    dot = two.posterior_dot.get_center()
    assert np.allclose(dot, two.posterior_plane.c2p(t, 0.5), atol=1e-6)
    # Bayes minimises the error.
    assert all(two.error_probability(t) <= two.error_probability(t + d) for d in (-0.2, 0.2))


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
    # Nothing left to draw: become(VGroup()) collapses the parts to one point.
    assert all(len(np.unique(m.points.round(9), axis=0)) <= 1
               for m in logit.marker.family_members_with_points())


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
        import math
        from manim import FadeIn
        from forge.video.scene_base import Lesson
        from forge.video.kit.estimation import MonteCarloDarts

        class Demo(Lesson):
            def construct(self):
                darts = MonteCarloDarts(lambda x, y: x * x + y * y <= 1, 200, target=math.pi / 4)
                self.play(FadeIn(darts), run_time=0.4)
                self.play(darts.throw(200), run_time=1)
    """,
    "classif": """
        from manim import FadeIn
        from forge.video.scene_base import Lesson
        from forge.video.kit.classif import TwoDensities

        class Demo(Lesson):
            def construct(self):
                two = TwoDensities(0, 1, 2.5, 1.4, pi0=0.6, posterior=True)
                self.play(FadeIn(two), two.error(), run_time=0.4)
                self.play(two.to_bayes(), run_time=1)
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
