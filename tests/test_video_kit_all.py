"""What every block of the kit shares: the course's decimal separator in every
number it prints, its coordinate system as ``axes``, and parts that it can
start without and bring in later.

Each of the 22 blocks is built from small sample data and played in a dry-run
scene (nothing is written): faded in, then its methods, so that its readouts
and labels show numbers.
"""

from __future__ import annotations

import math
from contextlib import contextmanager
from statistics import NormalDist

import numpy as np
import pytest

pytest.importorskip("manim")

from manim import (  # noqa: E402
    DOWN, LEFT, RIGHT, UP, Animation, DecimalNumber, FadeIn, Scene, tempconfig,
)

from forge.video import style  # noqa: E402
from forge.video.kit.classif import (  # noqa: E402
    ConfusionTable, KnnPlot, LogisticCurve, SplitShuffle, TwoDensities,
)
from forge.video.kit.clustering import KMeans  # noqa: E402
from forge.video.kit.data import Boxplot, ContingencyBars, Histogram  # noqa: E402
from forge.video.kit.estimation import (  # noqa: E402
    MonteCarloDarts, MonteCarloMean, SamplingDistribution,
)
from forge.video.kit.optim import Dichotomy, GradientCurve, GradientPath, NewtonSteps  # noqa: E402
from forge.video.kit.proba import (  # noqa: E402
    CdfTrace, DensityArea, DiscreteLaw, JointTable, LikelihoodCurve,
)
from forge.video.kit.proba import _Readout  # noqa: E402
from forge.video.kit.regression import FitLine  # noqa: E402

N = NormalDist()


@pytest.fixture(scope="module", autouse=True)
def _in_tmp(tmp_path_factory):
    """LaTeX caches under ./media: build the blocks in a scratch directory."""
    with pytest.MonkeyPatch.context() as mp:
        mp.chdir(tmp_path_factory.mktemp("kit_all"))
        yield


@contextmanager
def _scene():
    """A dry-run scene: animations play, nothing is written."""
    with tempconfig({"dry_run": True, "frame_rate": 4, "verbosity": "WARNING",
                     "progress_bar": "none"}):
        yield Scene()


def _play(block, extras=(), steps=(), fade_in: bool = True) -> Scene:
    """Fade ``block`` in (with ``extras`` beside it) and play ``steps``, each a callable
    returning an animation, in a dry-run scene."""
    with _scene() as scene:
        scene.add(*extras)
        if fade_in:
            scene.play(FadeIn(block), run_time=0.25)
        else:
            scene.add(block)
        for step in steps:
            animation = step()
            assert isinstance(animation, Animation)
            scene.play(animation, run_time=0.5)
    return scene


# --- every block ---------------------------------------------------------------------

VALUES = np.random.default_rng(3).normal(1.0, 0.35, 60)  # ticks every 0.5
X = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0])
Y = np.array([2.1, 2.9, 4.2, 4.8, 6.3, 6.6, 8.1])
CLUSTERS = np.vstack([np.random.default_rng(0).normal(c, 0.6, (12, 2))
                      for c in ([0, 0], [4, 1], [1, 4])])
LAW = ([0, 1, 2, 3], [0.125, 0.375, 0.375, 0.125])
JOINT = np.array([[0.1, 0.2, 0.1], [0.15, 0.25, 0.2]])
SAMPLE = [1.2, 2.3, 0.7, 1.9, 2.8, 1.5]
KNN_POINTS = [(0.3, 0.1), (-0.2, 0.35), (0.1, -0.5), (-0.55, -0.2), (0.6, 0.5), (-0.7, 0.6)]
KNN_LABELS = [0, 1, 1, 0, 1, 0]


def _normal_pdf(x: float, m: float) -> float:
    return math.exp(-0.5 * (x - m) ** 2) / math.sqrt(2 * math.pi)


def _draw(rng):
    return rng.normal(1.0, 1.0, 8)


def _in_disc(x: float, y: float) -> bool:
    return x * x + y * y <= 1


def _histogram():
    hist = Histogram(VALUES, bins=6)
    dots = hist.dots(seed=1)
    return hist, [dots], [lambda: hist.from_points(dots), hist.grow, lambda: hist.mark("mean")]


def _boxplot():
    box = Boxplot(VALUES)
    return box, [], [box.draw]


def _contingency():
    bars = ContingencyBars([[30, 10], [5, 25]])
    return bars, [], [bars.to_proportions]


def _fitline():
    fit = FitLine(X, Y)
    return fit, [fit.sse()], [fit.show_residuals, fit.to_least_squares]


def _kmeans():
    km = KMeans(CLUSTERS, 3, seed=1)
    return km, [km.wss()], [km.assign, km.move]


def _newton():
    newton = NewtonSteps(lambda x: x**2 - 2, lambda x: 2 * x, 1.9, (0.5, 2))
    return newton, [], [newton.step]


def _dichotomy():
    dich = Dichotomy(lambda x: x**3 - 2, 1.0, 1.5)
    return dich, [], [dich.step]


def _gradient_path():
    path = GradientPath(lambda x, y: x**2 + 4 * y**2, lambda x, y: (2 * x, 8 * y),
                        (1.5, 0.75), 0.1, (-2, 2), (-1, 1))
    return path, [], [path.step]


def _gradient_curve():
    roll = GradientCurve(lambda x: x**2, lambda x: 2 * x, 0.8, 0.2, (-1, 1))
    return roll, [], [roll.step]


def _density_area():
    area = DensityArea(N.pdf, (-4, 4))
    return area, [], [lambda: area.to_quantile(0.9)]


def _cdf_trace():
    trace = CdfTrace(N.pdf, N.cdf, (-4, 4))
    return trace, [], [lambda: trace.trace(1.0)]


def _discrete_law():
    law = DiscreteLaw(*LAW)
    rng = np.random.default_rng(0)
    return law, [], [lambda: law.highlight(lambda k: k >= 2), law.show_mean,
                      lambda: law.sample(20, rng)]


def _joint_table():
    joint = JointTable(JOINT, ["0", "1"], ["-1", "0", "1"], row_title="X", col_title="Y")
    return joint, [], [lambda: joint.marginal(1), lambda: joint.condition(0, 1)]


def _likelihood():
    lik = LikelihoodCurve(None, (-1, 4), sample=SAMPLE, pdf=_normal_pdf)
    return lik, [], [lik.to_max]


def _sampling():
    dist = SamplingDistribution(_draw, np.mean, 30, truth=1.0)
    return dist, [], [lambda: dist.draw(30), dist.bias, dist.sd]


def _darts():
    darts = MonteCarloDarts(_in_disc, 100, target=math.pi / 4)
    return darts, [], [lambda: darts.throw(100)]


def _mc_mean():
    mc = MonteCarloMean(math.cos, (0, 2.5), 50, target=math.sin(2.5))
    return mc, [], [lambda: mc.throw(50)]


def _two_densities():
    two = TwoDensities(0, 1, 2.5, 2, pi0=0.7, posterior=True)
    return two, [], [two.error, two.show_bayes_rule]


def _knn():
    knn = KnnPlot(KNN_POINTS, KNN_LABELS, (0, 0))
    return knn, [], [lambda: knn.grow(3)]


def _split():
    split = SplitShuffle(30, 8, errors=[0.25, 0.375, 0.125])
    rng = np.random.default_rng(0)
    return split, [], [lambda: split.reshuffle(rng)]


def _confusion():
    table = ConfusionTable(np.zeros((2, 2), int))
    pairs = [(0, 0), (0, 1), (1, 1), (1, 1), (1, 0), (0, 0)]
    return table, [], [lambda: table.fill(pairs, batch=True), table.error_rate]


def _logistic():
    logit = LogisticCurve(-3, 2, (-1, 4), points=[0, 1, 2, 3], labels=[0, 0, 1, 1])
    return logit, [], [lambda: logit.b.animate.set_value(2.5).build()]


BLOCKS = {
    "Histogram": _histogram, "Boxplot": _boxplot, "ContingencyBars": _contingency,
    "FitLine": _fitline, "KMeans": _kmeans, "NewtonSteps": _newton, "Dichotomy": _dichotomy,
    "GradientPath": _gradient_path, "GradientCurve": _gradient_curve,
    "DensityArea": _density_area, "CdfTrace": _cdf_trace, "DiscreteLaw": _discrete_law,
    "JointTable": _joint_table, "LikelihoodCurve": _likelihood,
    "SamplingDistribution": _sampling, "MonteCarloDarts": _darts, "MonteCarloMean": _mc_mean,
    "TwoDensities": _two_densities, "KnnPlot": _knn, "SplitShuffle": _split,
    "ConfusionTable": _confusion, "LogisticCurve": _logistic,
}
# Blocks whose numbers are all whole: they show no decimal separator at all.
WHOLE_NUMBERS = {"KnnPlot"}


def test_the_registry_holds_all_22_blocks():
    from forge.video.check import kit_exports

    assert len(BLOCKS) == 22
    assert set(BLOCKS) == kit_exports()


# --- 7. one coordinate attribute ----------------------------------------------------

# Tables: no coordinate system.
NO_AXES = {"JointTable", "ConfusionTable"}
# Blocks with a second plot: its name, and where it sits from the main one (``axes``).
OTHER_PLOTS = {"CdfTrace": ("cdf_plane", DOWN), "TwoDensities": ("posterior_plane", DOWN),
               "LikelihoodCurve": ("data_plane", LEFT)}


@pytest.mark.parametrize("name", sorted(BLOCKS))
def test_a_block_that_plots_exposes_its_coordinates_as_axes(name):
    block = BLOCKS[name]()[0]
    if name in NO_AXES:
        assert not hasattr(block, "axes")
        return
    axes = block.axes
    if hasattr(block, "plane"):
        assert block.plane is axes
    for xy in [(0.3, 0.7), (-1.25, 2.5)]:
        assert np.asarray(axes.p2c(axes.c2p(*xy)))[:2] == pytest.approx(xy)
    # The coordinates follow the block when it moves.
    before = axes.c2p(0.3, 0.7)
    block.shift(RIGHT + 0.5 * UP)
    assert axes.c2p(0.3, 0.7) == pytest.approx(before + RIGHT + 0.5 * UP)
    if name in OTHER_PLOTS:
        other, side = OTHER_PLOTS[name]
        other = getattr(block, other)
        assert other is not axes
        assert np.dot(other.get_center() - axes.get_center(), side) > 0


def test_split_shuffle_has_axes_only_with_its_chart():
    assert hasattr(SplitShuffle(30, 8, errors=[0.2, 0.3]), "axes")
    assert not hasattr(SplitShuffle(30, 8), "axes")


def test_box_plot_axes_read_along_its_number_line():
    box = Boxplot(VALUES)
    assert box.axes.c2p(1.0) == pytest.approx(box.line.n2p(1.0))
    assert box.axes.c2p(1.0, 0.5) == pytest.approx(box.line.n2p(1.0) + 0.5 * box.line.get_unit_size() * UP)


# --- 1. the decimal separator --------------------------------------------------------


def _tex_strings(*mobjects) -> list[str]:
    """The TeX of every glyph group: formula parts and the characters of numbers."""
    return [m.tex_string for mob in mobjects for m in mob.get_family()
            if getattr(m, "tex_string", None)]


@pytest.fixture
def comma(monkeypatch):
    monkeypatch.setattr(style, "DECIMAL", ",")


@pytest.mark.parametrize("name", sorted(BLOCKS))
def test_with_a_decimal_comma_no_number_shows_a_point(comma, name):
    block, extras, steps = BLOCKS[name]()
    _play(block, extras, steps)
    shown = _tex_strings(block, *extras)
    assert [t for t in shown if "." in t] == []
    if name not in WHOLE_NUMBERS:
        assert any("," in t for t in shown)


@pytest.mark.parametrize("name", sorted(BLOCKS))
def test_the_default_separator_is_a_point(name):
    block, extras, steps = BLOCKS[name]()
    _play(block, extras, steps)
    shown = _tex_strings(block, *extras)
    assert [t for t in shown if "," in t] == []
    if name not in WHOLE_NUMBERS:
        assert any("." in t for t in shown)


def test_tick_labels_read_with_the_course_separator(comma):
    hist = Histogram(VALUES, bins=6)
    assert {"0{,}5", "1{,}0", "1{,}5"} <= set(_tex_strings(hist))
    box = Boxplot(VALUES)
    assert "0{,}5" in _tex_strings(box)


def _digits(number: DecimalNumber) -> str:
    return "".join(m.tex_string for m in number.submobjects)


def test_a_readout_with_a_comma_still_follows_its_tracker(comma):
    area = DensityArea(N.pdf, (-5, 5))
    for t in (1.3, -0.4):
        area.t.set_value(t)
        area.update()
        expected = N.cdf(t) - N.cdf(-5)
        assert area.readout.number.get_value() == pytest.approx(expected, abs=1e-5)
        assert _digits(area.readout.number) == f"{expected:.3f}".replace(".", ",")
    fit = FitLine(X, Y)
    readout = fit.sse()
    fit.a.set_value(1.0)
    fit.b.set_value(1.0)
    readout.update()
    number = readout[1]
    sse = float(((Y - 1.0 - X) ** 2).sum())
    assert number.get_value() == pytest.approx(sse)
    assert _digits(number) == f"{sse:.{number.num_decimal_places}f}".replace(".", ",")


def test_a_comma_hangs_below_the_digits_without_lifting_them(monkeypatch):
    """Readouts set their number on the label's baseline: a decimal comma, which hangs
    below the digits, must not lift them."""
    from forge.video.style import _digit_bottom

    def offsets() -> tuple[float, float]:
        area = DensityArea(N.pdf, (-4, 4))
        sse = FitLine(X, Y).sse()
        return (_digit_bottom(area.readout.number) - area.readout.label.get_bottom()[1],
                _digit_bottom(sse[1]) - sse[0].get_bottom()[1])

    point = offsets()
    monkeypatch.setattr(style, "DECIMAL", ",")
    assert offsets() == pytest.approx(point, abs=1e-3)


def test_fmt_and_number_follow_the_course_file(tmp_path, monkeypatch):
    from manim import tempconfig as _tempconfig

    (tmp_path / "p").mkdir()
    monkeypatch.chdir(tmp_path / "p")
    saved = dict(style.ROLES)
    monkeypatch.setattr(style, "DECIMAL", style.DECIMAL)  # restored after the test
    try:
        with _tempconfig({}):
            style.apply_style()
            assert style.DECIMAL == "."
            assert style.fmt(1.4242, 2) == "1.42"
            (tmp_path / "video_style.yaml").write_text('decimal: ","\n')
            style.apply_style()
            assert style.DECIMAL == ","
            assert style.fmt(1.4242, 2) == "1{,}42"
            assert style.fmt(-0.0001, 2) == "0{,}00"
            assert style.fmt(12345.6, 1) == "12345{,}6"
            n = style.number(12345.678, 2)
            assert _digits(n) == "12345,68"
            n.set_value(0.5)
            assert _digits(n) == "0,50" and n.get_value() == 0.5
            (tmp_path / "video_style.yaml").write_text('decimal: ";"\n')
            with pytest.raises(ValueError, match=r'(?s)video_style.yaml.*decimal is "\." or ","'):
                style.apply_style()
    finally:
        style.ROLES.clear()
        style.ROLES.update(saved)


@pytest.mark.parametrize("separator", [".", ","])
def test_number_never_groups_thousands(separator, monkeypatch):
    """As ``fmt`` and the tick labels: no thousands separator, whatever the decimal one."""
    monkeypatch.setattr(style, "DECIMAL", separator)
    n = style.number(-1234567.891, 2)
    assert _digits(n) == f"-1234567{separator}89"
    n.set_value(98765.4321)
    assert _digits(n) == f"98765{separator}43"
    assert style.fmt(1234.5, 1) == ("1234.5" if separator == "." else "1234{,}5")


# --- 8. start without what comes later -----------------------------------------------


def _seen(block, parts) -> float:
    """How visible ``parts`` are in ``block``: the highest opacity among their pieces
    with points that are in the block (a stroke counts only with a width)."""
    inside = {id(m) for p in parts for m in p.get_family()}
    return max((
        max(float(m.get_fill_opacity()),
            float(m.get_stroke_opacity()) if m.get_stroke_width() > 0 else 0.0)
        for m in block.get_family() if id(m) in inside and m.has_points()
    ), default=0.0)


def _look(block, parts) -> list:
    """Opacities and places of the pieces of ``parts``, to compare two blocks."""
    inside = {id(m) for p in parts for m in p.get_family()}
    return [
        float(v) for m in block.get_family() if id(m) in inside and m.has_points()
        for v in (m.get_fill_opacity(), m.get_stroke_opacity(), *m.get_center())
    ]


class Part:
    """A part a block can start without: ``build(**flags)`` makes the block, ``flag``
    hides the part when False, ``reveal`` names the method that brings it in, ``parts``
    gives its mobjects, ``default`` is whether it shows by default, ``drive`` are
    steps that move its trackers afterwards."""

    def __init__(self, build, flag, reveal, parts, default, drive=(), hide=None, show=None):
        self.build, self.reveal, self.parts, self.default, self.drive = (
            build, reveal, parts, default, drive)
        self.hide = {flag: False} | (hide or {})
        self.show = {flag: True} | (show or {})


PARTS = {
    "Histogram mean": Part(lambda **k: Histogram(VALUES, bins=6, **k), "show_mean", "reveal_mean",
                           lambda b: [b.markers], False),
    "FitLine residuals": Part(lambda **k: FitLine(X, Y, **k), "show_residuals", "reveal_residuals",
                              lambda b: [b.residuals], False,
                              drive=[lambda b: b.to_least_squares()]),
    "FitLine squares": Part(lambda **k: FitLine(X, Y, **k), "show_squares", "reveal_squares",
                            lambda b: [b.squares], False, drive=[lambda b: b.turn(0.5)]),
    "KMeans centres": Part(lambda **k: KMeans(CLUSTERS, 3, seed=1, **k), "show_centres",
                           "reveal_centres", lambda b: [b.markers], True,
                           drive=[lambda b: b.assign(), lambda b: b.move()]),
    "DensityArea area": Part(lambda **k: DensityArea(N.pdf, (-4, 4), **k), "show_area",
                             "reveal_area", lambda b: [b.area, b.markers, b.labels], True,
                             drive=[lambda b: b.to_quantile(0.9)]),
    "DensityArea interval": Part(lambda **k: DensityArea(N.pdf, (-4, 4), interval=(-1, 1), **k),
                                 "show_area", "reveal_area",
                                 lambda b: [b.area, b.markers, b.labels], True,
                                 drive=[lambda b: b.to_quantiles(0.1, 0.6)]),
    "DensityArea readout": Part(lambda **k: DensityArea(N.pdf, (-4, 4), **k), "show_readout",
                                "reveal_readout", lambda b: [b.readout], True,
                                drive=[lambda b: b.to_quantile(0.9)]),
    "CdfTrace readout": Part(lambda **k: CdfTrace(N.pdf, N.cdf, (-4, 4), **k), "show_readout",
                             "reveal_readout", lambda b: [b.readout], True,
                             drive=[lambda b: b.trace(1.0)]),
    "DiscreteLaw mean": Part(lambda **k: DiscreteLaw(*LAW, **k), "show_mean", "reveal_mean",
                             lambda b: [b.mean_marker, b.mean_readout], False),
    "DiscreteLaw readout": Part(lambda **k: DiscreteLaw(*LAW, **k), "show_readout",
                                "reveal_readout", lambda b: b.readouts, False,
                                drive=[lambda b: b.highlight(lambda k: k >= 2)]),
    "LikelihoodCurve readout": Part(
        lambda **k: LikelihoodCurve(None, (-1, 4), sample=SAMPLE, pdf=_normal_pdf, **k),
        "show_readout", "reveal_readout", lambda b: [b.readout], True,
        drive=[lambda b: b.to_max()]),
    "SamplingDistribution readout": Part(
        lambda **k: SamplingDistribution(_draw, np.mean, 30, truth=1.0, **k), "show_readout",
        "reveal_readout", lambda b: [b.bias_readout, b.sd_readout], False,
        drive=[lambda b: b.draw(30)]),
    "MonteCarloDarts readout": Part(
        lambda **k: MonteCarloDarts(_in_disc, 100, target=math.pi / 4, **k), "show_readout",
        "reveal_readout", lambda b: b.readouts, True, drive=[lambda b: b.throw(100)]),
    "MonteCarloMean readout": Part(
        lambda **k: MonteCarloMean(math.cos, (0, 2.5), 50, target=math.sin(2.5), **k),
        "show_readout", "reveal_readout", lambda b: b.readouts, True,
        drive=[lambda b: b.throw(50)]),
    "TwoDensities errors": Part(
        lambda **k: TwoDensities(0, 1, 2.5, 2, pi0=0.7, posterior=True, **k), "show_errors",
        "reveal_errors", lambda b: [b.error_areas], True,
        drive=[lambda b: b.to_best_threshold()]),
    "TwoDensities errors and readout": Part(
        lambda **k: TwoDensities(0, 1, 2.5, 2, pi0=0.7, **k), "show_errors", "reveal_errors",
        lambda b: [b.error_areas, b.readout], True, show={"show_readout": True},
        drive=[lambda b: b.to_best_threshold()]),
    "TwoDensities threshold": Part(
        lambda **k: TwoDensities(0, 1, 2.5, 2, pi0=0.7, posterior=True, **k), "show_threshold",
        "reveal_threshold", lambda b: [b.marker, b.label, b.posterior_dot], True,
        drive=[lambda b: b.to_best_threshold()]),
    "TwoDensities readout": Part(
        lambda **k: TwoDensities(0, 1, 2.5, 2, pi0=0.7, **k), "show_readout", "reveal_readout",
        lambda b: [b.readout], False, drive=[lambda b: b.to_best_threshold()]),
    "KnnPlot readout": Part(lambda **k: KnnPlot(KNN_POINTS, KNN_LABELS, (0, 0), **k),
                            "show_readout", "reveal_readout", lambda b: [b.vote_readouts], False,
                            drive=[lambda b: b.grow(3)]),
    "SplitShuffle readout": Part(
        lambda **k: SplitShuffle(30, 8, errors=[0.25, 0.375, 0.125], **k), "show_readout",
        "reveal_readout", lambda b: [b.readout], False,
        drive=[lambda b: b.reshuffle(np.random.default_rng(0))]),
    "ConfusionTable readout": Part(
        lambda **k: ConfusionTable(np.zeros((2, 2), int), **k), "show_readout", "reveal_readout",
        lambda b: [b.readout], False,
        drive=[lambda b: b.fill([(0, 0), (0, 1), (1, 1), (1, 0)], batch=True)]),
    "LogisticCurve threshold": Part(
        lambda **k: LogisticCurve(-3, 2, (-1, 4), points=[0, 1, 2, 3], labels=[0, 0, 1, 1], **k),
        "show_threshold", "reveal_threshold", lambda b: [b.marker], True,
        drive=[lambda b: b.b.animate.set_value(2.5).build()]),
    "LogisticCurve readout": Part(
        lambda **k: LogisticCurve(-3, 2, (-1, 4), points=[0, 1, 2, 3], labels=[0, 0, 1, 1], **k),
        "show_readout", "reveal_readout", lambda b: b.readouts, True,
        drive=[lambda b: b.a.animate.set_value(-2.0).build()]),
}


@pytest.mark.parametrize("name", sorted(PARTS))
def test_a_block_starts_without_a_part_and_brings_it_in(name):
    part = PARTS[name]
    block = part.build(**part.hide)
    assert _seen(block, part.parts(block)) == 0, "shown at construction"
    shown = part.build(**part.show)
    with _scene() as scene, _scene() as other:
        scene.play(FadeIn(block), run_time=0.5)
        other.play(FadeIn(shown), run_time=0.5)
        assert _seen(block, part.parts(block)) == 0, "shown by FadeIn"
        scene.play(getattr(block, part.reveal)(), run_time=0.5)
        assert _seen(block, part.parts(block)) > 0.3
        assert _look(block, part.parts(block)) == pytest.approx(_look(shown, part.parts(shown)), abs=1e-3)
        # Its trackers still drive it.
        for step in part.drive:
            scene.play(step(block), run_time=0.5)
            other.play(step(shown), run_time=0.5)
            assert _look(block, part.parts(block)) == pytest.approx(_look(shown, part.parts(shown)), abs=1e-3)


@pytest.mark.parametrize("name", sorted(PARTS))
def test_the_defaults_keep_the_first_picture(name):
    part = PARTS[name]
    block = part.build()
    assert (_seen(block, part.parts(block)) > 0) == part.default
    if part.default and len(part.show) == 1:  # revealing what shows changes nothing
        before = _look(block, part.parts(block))
        with _scene() as scene:
            scene.add(block)
            scene.play(getattr(block, part.reveal)(), run_time=0.5)
        assert _look(block, part.parts(block)) == pytest.approx(before, abs=1e-3)


def test_a_hidden_readout_is_not_a_text_for_the_layout_check():
    from forge.video.scene_base import TEXTLIKE, _visible

    area = DensityArea(N.pdf, (-4, 4), show_readout=False, show_area=False)
    _play(area)
    texts = [m for m in area.get_family() if isinstance(m, TEXTLIKE) and _visible(m)]
    assert texts == []


def test_every_block_with_a_readout_can_start_without_it():
    with_readout = {name for name, block in ((n, f()[0]) for n, f in BLOCKS.items())
                    if any(isinstance(m, _Readout) for m in block.get_family())}
    covered = {name.split()[0] for name in PARTS if name.endswith("readout")}
    assert with_readout == covered
