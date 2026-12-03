"""Tests for the scene base class, the style module, per-scene rendering and frames.

Fast tests need no rendering: cue arithmetic and layout geometry are pure
functions, ``tex`` only compiles LaTeX, and frames are cut from lavfi clips.
Slow tests render real scenes with manim; run them with ``-m slow``.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from forge.video.spec import (
    SceneTiming, SentenceTiming, Timings, WordTiming, read_timings, write_timings,
)

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="needs ffmpeg and ffprobe",
)
needs_manim_stack = pytest.mark.skipif(
    importlib.util.find_spec("manim") is None
    or shutil.which("dvisvgm") is None
    or shutil.which("ffmpeg") is None,
    reason="needs manim, dvisvgm and ffmpeg",
)

TIMING = SceneTiming(duration=6.0, sentences=[
    SentenceTiming(text="Un.", start=0.0, end=1.2),
    SentenceTiming(text="Deux.", start=1.6, end=3.5),
    SentenceTiming(text="Trois.", start=4.0, end=5.0),
])


def _scene_base():
    pytest.importorskip("manim")
    from forge.video import scene_base

    return scene_base


def _style():
    pytest.importorskip("manim")
    from forge.video import style

    return style


@pytest.fixture
def timed_project(tmp_path: Path) -> Path:
    write_timings(tmp_path, Timings(scenes={"a": TIMING}))
    return tmp_path


# --- cues ----------------------------------------------------------------------


def test_cues_are_the_sentence_starts(timed_project):
    sb = _scene_base()
    timing = sb.scene_timing(timed_project, "a")
    assert sb.cues_of(timing) == [0.0, 1.6, 4.0]
    assert timing.duration == 6.0


def test_outside_the_pipeline_one_cue_at_zero(tmp_path):
    """No FORGE_SCENE_ID: no timings.json needed, a single cue at 0."""
    sb = _scene_base()
    assert sb.scene_timing(tmp_path, None) is None
    assert sb.cues_of(None) == [0.0]


def test_a_scene_without_timing_names_the_tts_step(timed_project):
    sb = _scene_base()
    with pytest.raises(SystemExit, match="forge video tts"):
        sb.scene_timing(timed_project, "b")
    with pytest.raises(SystemExit, match="forge video tts"):
        sb.scene_timing(timed_project / "nowhere", "a")


def test_wait_before_a_cue():
    sb = _scene_base()
    assert sb.wait_before(1.6, now=0.5, frame_rate=15) == pytest.approx(1.1)
    # Less than one frame left, or already past: nothing to wait.
    assert sb.wait_before(1.6, now=1.56, frame_rate=15) == 0.0
    assert sb.wait_before(1.6, now=2.0, frame_rate=15) == 0.0


def test_run_time_to_a_cue_is_at_least_one_frame():
    sb = _scene_base()
    assert sb.run_time_to(4.0, now=1.5, frame_rate=30) == pytest.approx(2.5)
    assert sb.run_time_to(4.0, now=4.0, frame_rate=30) == pytest.approx(1 / 30)
    assert sb.run_time_to(4.0, now=5.0, frame_rate=30) == pytest.approx(1 / 30)


def test_late_by_allows_one_frame():
    """manim's clock moves by whole frames, so a cue reached within a frame is on time."""
    sb = _scene_base()
    assert sb.late_by(1.6, now=1.6 + 1 / 15, frame_rate=15) == 0.0
    assert sb.late_by(1.6, now=1.0, frame_rate=15) == 0.0
    assert sb.late_by(1.6, now=2.1, frame_rate=15) == pytest.approx(0.5)


# --- layout ----------------------------------------------------------------------

FRAME = (-7.0, -4.0, 7.0, 4.0)


def test_layout_reports_text_cut_by_the_frame_edge():
    sb = _scene_base()
    issues = sb.layout_issues([("long line", (-8.0, 0.0, 2.0, 0.5))], FRAME)
    assert issues == ["text cut by the frame edge: 'long line'"]
    assert sb.layout_issues([("inside", (-6.0, 0.0, 6.0, 0.5))], FRAME) == []


def test_layout_reports_any_text_not_inside_an_unmoved_frame():
    """At the default camera frame, text off screen is a mistake, wherever its centre."""
    sb = _scene_base()
    texts = [
        ("title", (-3.0, 4.5, 3.0, 5.1)),       # entirely above the frame
        ("caption", (-8.0, 1.0, -6.6, 1.4)),    # centre outside, corner inside
        ("label", (1.0, 1.0, 2.0, 1.4)),        # inside
    ]
    assert sb.layout_issues(texts, FRAME) == [
        "text outside the frame: 'title'",
        "text cut by the frame edge: 'caption'",
    ]


def test_layout_ignores_text_centred_outside_a_moved_frame():
    """After a zoom or a pan, text around the new view is off screen on purpose."""
    sb = _scene_base()
    zoomed = (0.0, 0.0, 4.0, 2.25)
    texts = [
        ("title", (-3.0, 3.0, 3.0, 3.6)),       # entirely outside
        ("caption", (-1.0, 1.0, 0.6, 1.4)),     # centre outside, corner inside
        ("label", (1.0, 1.0, 2.0, 1.4)),        # inside
    ]
    assert sb.layout_issues(texts, zoomed, moved=True) == []
    # The same label at the zoomed frame's edge is reported.
    assert sb.layout_issues([("label", (3.0, 1.0, 4.5, 1.4))], zoomed, moved=True) == [
        "text cut by the frame edge: 'label'"
    ]


def test_layout_checks_a_formula_part_by_part_after_a_zoom():
    sb = _scene_base()
    zoomed = (0.0, 0.0, 4.0, 2.25)

    def formula(b_box):
        whole = ("a = b", (2.0, 1.0, b_box[2], 1.4))
        parts = [("a", (2.0, 1.0, 2.6, 1.4)), ("=", (2.9, 1.0, 3.5, 1.4)), ("b", b_box)]
        return [whole], [parts]

    # The edge (x = 4) falls between "=" and "b": "b" is cropped on purpose.
    texts, parts = formula((4.3, 1.0, 5.0, 1.4))
    assert sb.layout_issues(texts, zoomed, margin=0.05, moved=True, parts=parts) == []
    # The edge runs through "b": that part is cut, and named.
    texts, parts = formula((3.8, 1.0, 4.4, 1.4))
    assert sb.layout_issues(texts, zoomed, margin=0.05, moved=True, parts=parts) == [
        "text cut by the frame edge: 'b'"
    ]
    # Centred outside the view, a formula with a part across the edge is still cut there.
    texts, parts = formula((3.8, 1.0, 9.0, 1.4))
    assert sb.layout_issues(texts, zoomed, margin=0.05, moved=True, parts=parts) == [
        "text cut by the frame edge: 'b'"
    ]
    # At the default frame the formula is checked whole, as before.
    texts, parts = [("a = b", (6.0, 0.0, 7.5, 0.5))], [[("a", (6.0, 0.0, 6.4, 0.5)),
                                                        ("b", (7.1, 0.0, 7.5, 0.5))]]
    assert sb.layout_issues(texts, FRAME, parts=parts) == ["text cut by the frame edge: 'a = b'"]


def test_lesson_checks_a_zoomed_formula_part_by_part(styled, monkeypatch):
    sb = _scene_base()
    from manim import RIGHT, config

    monkeypatch.delenv("FORGE_SCENE_ID", raising=False)
    config.dry_run = True
    scene = sb.Lesson()
    eq = styled.tex(r"\hat\theta = \bar x + 1", "+", r"\bar y")
    scene.add(eq)
    frame = scene.camera.frame
    frame.scale(0.3)
    # The right edge of the view between "+" and the last part, the formula's
    # centre inside the view: the whole formula would be cut.
    gap = (eq[1].get_right()[0] + eq[2].get_left()[0]) / 2
    frame.move_to(eq.get_center()).set_x(gap - frame.width / 2)
    assert frame.get_left()[0] < eq.get_center()[0] < frame.get_right()[0]
    scene.check_layout()
    assert scene._findings == {}
    # The edge through the last part: it is cut, and named.
    frame.shift((eq[2].get_center()[0] - gap) * RIGHT)
    scene.check_layout()
    assert list(scene._findings) == [r"text cut by the frame edge: '\bar y'"]


def test_layout_margin_counts_as_edge():
    sb = _scene_base()
    texts = [("near edge", (5.0, 0.0, 6.95, 0.5))]
    assert sb.layout_issues(texts, FRAME, margin=0.0) == []
    assert sb.layout_issues(texts, FRAME, margin=0.1) == [
        "text cut by the frame edge: 'near edge'"
    ]


def test_layout_reports_overlaps_beyond_tolerance():
    sb = _scene_base()
    a = ("a", (0.0, 0.0, 2.0, 1.0))
    assert sb.layout_issues([a, ("b", (1.0, 0.5, 3.0, 1.5))], FRAME) == [
        "text overlaps text: 'a' / 'b'"
    ]
    # Touching boxes (overlap 0.04) are fine.
    assert sb.layout_issues([a, ("c", (1.96, 0.0, 3.0, 1.0))], FRAME) == []


# --- style -----------------------------------------------------------------------


def test_roles_cover_the_contract():
    style = _style()
    assert set(style.ROLES) >= {
        "data", "param", "model", "error", "class0", "class1", "highlight", "muted",
    }
    assert all(v.startswith("#") and len(v) == 7 for v in style.ROLES.values())
    # The six content roles have six different colours, none equal to the highlight.
    content = [style.ROLES[r] for r in ("data", "param", "model", "error", "class0", "class1")]
    assert len(set(content + [style.ROLES["highlight"], style.ROLES["muted"]])) == 8


def test_palette_is_manims(tmp_path):
    style = _style()
    import manim

    for name in ("BLUE", "TEAL", "GREEN", "YELLOW", "RED", "MAROON", "PURPLE", "GREY"):
        assert getattr(style, name) == getattr(manim, name)


def test_isolate_splits_at_role_substrings():
    style = _style()
    assert style.isolate(r"\hat\theta = \bar x", [r"\hat\theta", r"\bar x"]) == [
        r"\hat\theta", "=", r"\bar x",
    ]
    # Longest match first, and never inside a control word.
    assert style.isolate(r"\exp(x_i) + x", ["x", "x_i"]) == [r"\exp(", "x_i", ") +", "x"]
    assert style.isolate(r"\mu_0 + \mu", [r"\mu"]) == [r"\mu", "_0 +", r"\mu"]
    assert style.isolate(r"\mul", [r"\mu"]) == [r"\mul"]


def test_isolate_keeps_an_accent_with_its_argument():
    style = _style()
    assert style.isolate(r"\bar x = \frac{1}{n}\sum x_i", ["x"]) == [
        r"\bar x", r"= \frac{1}{n}\sum", "x", "_i",
    ]
    assert style.isolate(r"\hat\theta = 2", [r"\theta"]) == [r"\hat\theta", "= 2"]
    assert style.isolate(r"\hat{\theta} + \hat \bar x", [r"\theta", "x"]) == [
        r"\hat{\theta}", "+", r"\hat \bar x",
    ]
    # A symbol is not an accent; a braced first argument of \frac is split inside.
    assert style.isolate(r"\alpha x", ["x"]) == [r"\alpha", "x"]
    assert style.isolate(r"\frac{x}{2}", ["x"]) == [r"\frac{", "x", "}{2}"]


def test_isolate_leaves_sub_and_superscripts_with_their_base():
    style = _style()
    assert style.isolate("x_i", ["i"]) == ["x_i"]
    assert style.isolate("e^x + x", ["x"]) == ["e^x +", "x"]
    assert style.isolate(r"\frac x2", ["x"]) == [r"\frac x2"]
    # So does an unbraced second argument, after any first one.
    assert style.isolate(r"\frac x y", ["y"]) == [r"\frac x y"]
    assert style.isolate(r"\frac12", ["2"]) == [r"\frac12"]
    assert style.isolate(r"\frac{a} y + y", ["y"]) == [r"\frac{a} y +", "y"]
    assert style.isolate(r"\binom\alpha\beta", [r"\beta"]) == [r"\binom\alpha\beta"]
    # After a whole \frac{1}{n}, or after a one-argument accent, it is isolated.
    assert style.isolate(r"\frac{1}{n} y", ["y"]) == [r"\frac{1}{n}", "y"]
    assert style.isolate(r"\hat x y", ["y"]) == [r"\hat x", "y"]


def test_a_key_inside_a_longer_key_s_span_is_not_cut_out_of_it():
    """``\\sigma_1`` inside ``\\widehat\\sigma_1^2``: the longer key takes the span, and the
    shorter one, seen there, is not missing; elsewhere it is isolated as usual."""
    style = _style()
    keys = [r"\sigma_1", r"\widehat\sigma_1^2"]
    assert style.isolate(r"\widehat\sigma_1^2 = \frac{1}{n_1}", keys) == [
        r"\widehat\sigma_1^2", r"= \frac{1}{n_1}"]
    assert style.isolate(r"\widehat\sigma_1^2 \neq \sigma_1 = 1.2", keys) == [
        r"\widehat\sigma_1^2", r"\neq", r"\sigma_1", "= 1.2"]


def test_a_number_key_matches_whole_numbers_only():
    """A number is a token: the key ``1`` is not the 1 of 11, 0.1, 1.5, 2{,}1, nor an
    index inside a subscript (Y=1 in f_{X\\mid Y=1}); it is a subscript only when it
    is that whole subscript."""
    style = _style()
    assert style.isolate(r"p_{Y\mid X=x}(1) = 0.1 + 11 + 1.5 + 2{,}1 + 1", ["1"]) == [
        r"p_{Y\mid X=x}(", "1", r") = 0.1 + 11 + 1.5 + 2{,}1 +", "1"]
    assert style.isolate(r"f_{X\mid Y=1}(x) \geq 1", ["1"]) == [r"f_{X\mid Y=1}(x) \geq", "1"]
    assert style.isolate(r"\frac{1}{2}", ["1"]) == [r"\frac{", "1", "}{2}"]
    assert style.isolate(r"x_{12} + 12", ["12"]) == ["x_{", "12", "} +", "12"]


def test_tex_names_the_key_and_the_formula_it_does_not_occur_in(restore_style):
    style = restore_style
    with pytest.raises(ValueError) as e:
        style.tex(r"f_{X\mid Y=1} + 0.1 + 11", roles={"1": "class1"})
    assert "role key '1'" in str(e.value) and "Y=1} + 0.1 + 11" in str(e.value)
    assert "only inside another number or a subscript" in str(e.value)
    with pytest.raises(ValueError) as e:
        style.tex(r"\mu_1", roles={r"\mu_2": "class1"})
    assert "mu_2'" in str(e.value) and "mu_1'" in str(e.value) and "not at all" in str(e.value)
    # Inside a longer key only, or the whole subscript: no error.
    formula = style.tex(r"\widehat\sigma_1^2 = 1.44 + x_{12}",
                        roles={r"\widehat\sigma_1^2": "class1", r"\sigma_1": "class1", "12": "param"})
    assert formula.tex_to_color_map == {r"\widehat\sigma_1^2": style.ROLES["class1"],
                                        "12": style.ROLES["param"]}


def test_load_roles_merges_the_course_file(tmp_path):
    style = _style()
    project = tmp_path / "videos" / "01-intro"
    project.mkdir(parents=True)
    assert style.load_roles(project) == style.ROLES_DEFAULT
    (tmp_path / "videos" / "video_style.yaml").write_text(
        "roles:\n  data: BLUE_E\n  param: '#123abc'\n  class2: TEAL_E\n", encoding="utf-8"
    )
    roles = style.load_roles(project)
    assert roles["data"] == "#236B8E"
    assert roles["param"] == "#123ABC"
    assert roles["class2"] == "#49A88F"
    assert roles["error"] == style.ROLES_DEFAULT["error"]
    # A relative project path resolves before looking one level up.
    cwd = os.getcwd()
    try:
        os.chdir(project)
        assert style.load_roles(Path(".")) == roles
    finally:
        os.chdir(cwd)


@pytest.mark.parametrize("text, match", [
    ("roles:\n  data: bleu\n", "bleu"),
    ("colours:\n  data: BLUE\n", "colours"),
])
def test_load_roles_rejects_bad_files(tmp_path, text, match):
    style = _style()
    project = tmp_path / "p"
    project.mkdir()
    (tmp_path / "video_style.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=match):
        style.load_roles(project)


@pytest.fixture
def restore_style():
    """Global manim config, the role table and Table's defaults, restored after."""
    style = _style()
    from manim import tempconfig

    saved = dict(style.ROLES)
    with tempconfig({}):
        yield style
    style.ROLES.clear()
    style.ROLES.update(saved)


@pytest.fixture
def styled(restore_style, tmp_path, monkeypatch):
    """apply_style() runs inside ``tmp_path/p``: the course style file is ``tmp_path/video_style.yaml``."""
    (tmp_path / "p").mkdir()
    monkeypatch.chdir(tmp_path / "p")
    return restore_style


def test_apply_style(styled, tmp_path):
    from manim import Table, Tex, config

    (tmp_path / "video_style.yaml").write_text("roles:\n  data: BLUE_E\n")
    styled.apply_style()
    assert config.background_color.to_hex() == styled.BG
    assert r"\usepackage[T1]{fontenc}" in config.tex_template.preamble
    assert r"\usepackage{lmodern}" in config.tex_template.preamble
    assert styled.ROLES["data"] == "#236B8E"
    # manim's own Table keeps its Pango cells: old scenes put % or _ in them.
    assert not isinstance(Table([["10%", "x_1"]]).get_entries()[0], Tex)


def test_table_has_latex_cells_and_labels(styled):
    from manim import Table, Tex

    styled.apply_style()
    t = styled.table([["a", "b"], ["1", "2"]], col_labels=["gauche", "droite"],
                     row_labels=["un", "deux"])
    assert isinstance(t, Table)
    assert all(isinstance(e, Tex) for e in t.get_entries())
    assert {e.tex_string for e in t.get_col_labels()} == {"gauche", "droite"}
    assert {e.tex_string for e in t.get_row_labels()} == {"un", "deux"}


def test_tex_colours_role_parts_and_keeps_them_matchable(styled):
    from manim import ManimColor, MathTex, TransformMatchingTex

    styled.apply_style()
    a = styled.tex(r"\hat\theta = \bar x", roles={r"\hat\theta": "param", r"\bar x": "data"})
    b = styled.tex(r"\hat\theta", "=", r"\frac{1}{n}\sum x_i", roles={r"\hat\theta": "param"})
    assert isinstance(a, MathTex)
    assert [p.tex_string for p in a.submobjects] == [r"\hat\theta", "=", r"\bar x"]
    assert a.tex_to_color_map == {
        r"\hat\theta": styled.ROLES["param"], r"\bar x": styled.ROLES["data"],
    }
    assert a[0].get_color() == ManimColor(styled.ROLES["param"])
    assert a[2].get_color() == ManimColor(styled.ROLES["data"])
    assert a[1].get_color() == ManimColor("#FFFFFF")
    keys = TransformMatchingTex.get_mobject_key
    shared = {keys(p) for p in a.submobjects} & {keys(p) for p in b.submobjects}
    assert shared == {r"\hat\theta", "="}


@pytest.mark.parametrize("parts, roles, coloured", [
    ([r"\bar x = \frac{1}{n}\sum x_i"], {"x": "data"}, {r"\bar x": "data", "x": "data"}),
    ([r"\hat\theta = 2"], {r"\theta": "param"}, {r"\hat\theta": "param"}),
    (["x_i"], {"i": "data"}, {}),
    ([r"\frac x y + y"], {"y": "data"}, {"y": "data"}),
])
def test_tex_compiles_accents_and_scripts(styled, parts, roles, coloured):
    from manim import ManimColor, TransformMatchingTex

    styled.apply_style()
    formula = styled.tex(*parts, roles=roles)
    got = {p.tex_string: p.get_color() for p in formula.submobjects
           if p.tex_string in formula.tex_to_color_map}
    assert got == {s: ManimColor(styled.ROLES[r]) for s, r in coloured.items()}
    for part in coloured:  # the accent and its argument travel as one part
        other = styled.tex(part, "+ 1", roles={part: "highlight"})
        key = TransformMatchingTex.get_mobject_key
        assert key(other[0]) in {key(p) for p in formula.submobjects}


def test_tex_rejects_unknown_roles_and_absent_substrings(styled):
    with pytest.raises(KeyError, match="parameter"):
        styled.tex("x", roles={"x": "parameter"})
    with pytest.raises(ValueError, match=r"\\bar y"):
        styled.tex("x", roles={r"\bar y": "data"})
    with pytest.raises(ValueError, match="x"):  # only inside a control word
        styled.tex(r"\exp(1)", roles={"x": "data"})


def _morph_pair(style):
    """Two coloured formulas sharing terms; x_i (2 glyphs) becomes \\bar x (2 glyphs) and
    \\frac{1}{n}\\sum (5 glyphs) becomes 1 (1 glyph), where TransformMatchingTex's
    key_map crashes."""
    a = style.tex(r"\hat\theta", "=", r"\frac{1}{n}\sum", "x_i", "+", "0",
                  roles={r"\hat\theta": "param", "x_i": "data"})
    b = style.tex(r"\hat\theta", "=", "1", r"\bar x", roles={r"\hat\theta": "param", r"\bar x": "data"})
    return a, b


def test_morph_carries_shared_parts_and_key_mapped_ones(styled, monkeypatch):
    from manim import Scene, TransformMatchingTex, config

    styled.apply_style()
    config.dry_run = True
    a, b = _morph_pair(styled)
    key_map = {"x_i": r"\bar x", r"\frac{1}{n}\sum": "1"}
    with pytest.raises(ValueError, match="zip"):  # manim 0.22.1, the reason for morph
        Scene().play(TransformMatchingTex(a.copy(), b.copy(), key_map=key_map))
    scene = Scene()
    scene.add(a)
    end = [p.get_center().copy() for p in b]
    scene.play(styled.morph(a, b, key_map=key_map), run_time=0.5)
    assert scene.mobjects == [b]
    assert all((p.get_center() == c).all() for p, c in zip(b, end))
    assert {m.get_fill_opacity() for m in b.family_members_with_points()} == {1.0}


def test_morph_fades_what_goes_where_it_is(styled):
    """TransformMatchingTex slides a part with no counterpart toward the frame's centre."""
    from manim import UP

    styled.apply_style()
    a = styled.tex("x", "+", "0", "=", "y", roles={"x": "data"}).shift(3 * UP)
    b = styled.tex("x", "=", "y", roles={"x": "data"}).shift(3 * UP)
    gone = next(p for p in a if p.tex_string == "0")
    start = gone.get_center().copy()
    animation = styled.morph(a, b)
    animation.begin()
    animation.interpolate(0.5)
    assert gone.get_center() == pytest.approx(start)
    assert 0 < gone.family_members_with_points()[0].get_fill_opacity() < 1


def test_morph_names_a_key_map_entry_that_is_not_a_part(styled):
    styled.apply_style()
    a, b = _morph_pair(styled)
    with pytest.raises(KeyError, match="x_j"):
        styled.morph(a, b, key_map={"x_j": r"\bar x"})
    with pytest.raises(KeyError, match="y"):
        styled.morph(a, b, key_map={"x_i": "y"})


def test_text_is_latex(styled):
    from manim import Tex

    t = styled.text("Moyenne empirique", styled.SMALL)
    assert isinstance(t, Tex)
    assert t.font_size == pytest.approx(styled.SMALL)


def test_settle_applies_animations_at_once(styled, monkeypatch):
    """No frame and no time: FadeIn adds, FadeOut removes, a Succession runs to its
    end, and the updaters see the end state."""
    sb = _scene_base()
    from manim import RIGHT, Circle, DecimalNumber, FadeIn, FadeOut, Square, Succession, ValueTracker, config

    monkeypatch.delenv("FORGE_SCENE_ID", raising=False)
    config.dry_run = True
    scene = sb.Lesson()
    square, gone, tracker = Square(), Circle(), ValueTracker(0)
    readout = DecimalNumber(0).add_updater(lambda d: d.set_value(tracker.get_value()))
    scene.add(gone, readout)
    scene.settle(FadeIn(square), Succession(square.animate.shift(RIGHT), FadeOut(gone)),
                 tracker.animate.set_value(5))
    assert scene.time == 0 and scene.renderer.num_plays == 0
    assert square in scene.mobjects and gone not in scene.mobjects
    assert square.get_center()[0] == pytest.approx(1.0)
    assert square.get_stroke_opacity() == pytest.approx(1.0)
    assert readout.get_value() == pytest.approx(5.0)


def _kit_states(build, steps):
    """What a kit block draws (``_look`` of each part) after ``steps``
    (a function of the block returning its animations) settled, and after they played."""
    from manim import config

    sb = _scene_base()
    config.dry_run = True
    states = []
    for how in ("settle", "play"):
        scene = sb.Lesson()
        block = build()
        scene.add(block)
        for animation in steps(block):
            scene.settle(animation) if how == "settle" else scene.play(animation, run_time=0.5)
        states.append([_look(m) for m in scene.get_mobject_family_members() if _draws(m)])
    return states


def _look(m) -> tuple:
    """Where a drawn part is, its size and colours: the animated path may leave a glyph
    with its curves cut into more pieces, the same shape."""
    import numpy as np

    return (tuple(np.round(m.get_center(), 4)), round(m.width, 4), round(m.height, 4),
            m.get_fill_color().to_hex(), round(float(m.get_fill_opacity()), 4),
            round(float(m.get_stroke_opacity()), 4))


def _draws(m) -> bool:
    """Whether ``m`` puts anything on the frame: the null parts manim pads a redrawn
    group with (``become`` keeps them) do not, and depend on the path taken."""
    import numpy as np
    from manim import VMobject

    if not isinstance(m, VMobject) or not m.has_points() or np.ptp(m.points, axis=0).max() == 0:
        return False
    return m.get_fill_opacity() > 0 or (m.get_stroke_opacity() > 0 and m.get_stroke_width() > 0)


@pytest.mark.parametrize("name", ["knn", "bars", "shuffle", "logit", "densities"])
def test_settle_leaves_a_kit_block_as_playing_it_does(styled, monkeypatch, name):
    """Readouts placed when the block is built, at other values, end as the animated
    path leaves them."""
    import numpy as np

    from manim import AnimationGroup

    from forge.video.kit.classif import KnnPlot, LogisticCurve, SplitShuffle, TwoDensities
    from forge.video.kit.data import ContingencyBars

    monkeypatch.delenv("FORGE_SCENE_ID", raising=False)
    points = np.random.default_rng(0).normal(size=(12, 2)).round(2)
    cases = {
        "knn": (lambda: KnnPlot(points, [0, 1] * 6, (0.1, 0.2)),
                lambda b: [b.grow(1), b.grow(4), b.reveal_readout()]),
        "bars": (lambda: ContingencyBars([[3, 5], [6, 2], [4, 4]], ["a", "b", "c"], ["0", "1"]),
                 lambda b: [b.to_proportions()]),
        "shuffle": (lambda: SplitShuffle(20, 5, errors=[0.2, 0.4]),
                    lambda b: [b.reshuffle(np.random.default_rng(1)), b.reshuffle(np.random.default_rng(2))]),
        "logit": (lambda: LogisticCurve(-1, 0.3, (18, 44), points=[20, 30, 40], labels=[0, 1, 1],
                                        decimals=1, show_threshold=False),
                  lambda b: [AnimationGroup(b.a.animate.set_value(-11.0), b.b.animate.set_value(0.36)),
                             b.reveal_threshold()]),
        "densities": (lambda: TwoDensities(179, 7.26, 166, 6.01, posterior=True, decimals=2),
                      lambda b: [b.to_best_threshold(), b.error()]),
    }
    settled, played = _kit_states(*cases[name])
    assert settled == played


def test_settle_brings_a_block_not_shown_yet_up_to_date(styled, monkeypatch):
    """Settled before it is added, a block named among the arguments is redrawn, so that
    a FadeIn afterwards copies it as it stays."""
    import numpy as np
    from manim import FadeIn, config

    from forge.video.kit.classif import KnnPlot, TwoDensities

    monkeypatch.delenv("FORGE_SCENE_ID", raising=False)
    sb = _scene_base()
    config.dry_run = True
    points = np.random.default_rng(0).normal(size=(12, 2)).round(2)
    for build, steps in (
        (lambda: KnnPlot(points, [0, 1] * 6, (0.1, 0.2)), lambda b: [b.grow(3)]),
        (lambda: TwoDensities(0, 1, 2, 1.2, posterior=True), lambda b: [b.to_best_threshold(), b.error()]),
    ):
        played, settled = sb.Lesson(), sb.Lesson()
        a, b = build(), build()
        played.add(a)
        for step in steps(a):
            played.play(step, run_time=0.5)
        settled.settle(b, *steps(b))
        assert b not in settled.mobjects
        settled.play(FadeIn(b), run_time=0.5)
        assert [_look(m) for m in a.get_family() if _draws(m)] == [_look(m) for m in b.get_family() if _draws(m)]


def test_lesson_reads_its_cues(restore_style, timed_project, monkeypatch):
    sb = _scene_base()
    from manim import config

    monkeypatch.chdir(timed_project)
    monkeypatch.setenv("FORGE_SCENE_ID", "a")
    config.dry_run = True
    scene = sb.Lesson()
    assert scene.cues == [0.0, 1.6, 4.0]
    assert scene.budget == 6.0
    assert scene.scene_id == "a"
    assert scene.camera.background_color.to_hex() == restore_style.BG
    monkeypatch.delenv("FORGE_SCENE_ID")
    alone = sb.Lesson()
    assert (alone.cues, alone.budget, alone.scene_id) == ([0.0], 0.0, "Lesson")
    # Alone, no cue lies ahead to aim at: a beat lasts DEFAULT_BEAT, even beat(0).
    assert alone.until(0) == alone.until(3) == sb.DEFAULT_BEAT
    assert sb.NarratedScene is sb.Lesson


_WORDED = SceneTiming(duration=6.0, sentences=[
    SentenceTiming(text="Un.", start=0.0, end=1.2),
    SentenceTiming(text="La pente de la courbe, réciproquement, de x.", start=1.6, end=5.0, words=[
        WordTiming(w="La", start=1.6), WordTiming(w="pente", start=1.8),
        WordTiming(w="de", start=2.2), WordTiming(w="la", start=2.4),
        WordTiming(w="courbe", start=2.6), WordTiming(w="réciproquement", start=3.1),
        WordTiming(w="de", start=4.0, est=True), WordTiming(w="x", start=4.6),
    ]),
])


def _worded_lesson(project, monkeypatch, timing):
    from manim import config

    write_timings(project, Timings(scenes={"a": timing}))
    monkeypatch.chdir(project)
    monkeypatch.setenv("FORGE_SCENE_ID", "a")
    config.dry_run = True
    return _scene_base().Lesson()


def test_a_cue_on_a_word_inside_a_sentence(restore_style, tmp_path, monkeypatch):
    scene = _worded_lesson(tmp_path, monkeypatch, _WORDED)
    assert scene.until(1, word="réciproquement") == pytest.approx(3.1)
    assert scene.until(1, word="Réciproquement") == pytest.approx(3.1)  # case aside
    assert scene.until(1, word="de") == pytest.approx(2.2)  # the first
    assert scene.until(1, word=("de", 2)) == pytest.approx(4.0)
    scene.at(1, word="pente")
    assert scene.time == pytest.approx(1.8, abs=1 / scene.camera.frame_rate)
    with pytest.raises(ValueError, match="montée") as e:
        scene.until(1, word="montée")
    assert "sentence 1" in str(e.value) and "réciproquement" in str(e.value)
    with pytest.raises(ValueError, match="de.*3"):
        scene.until(1, word=("de", 3))
    assert scene._findings == {}


def test_a_word_cue_without_word_times_is_estimated_and_said_once(restore_style, tmp_path,
                                                                  monkeypatch):
    """An old timings.json: the word's place in the sentence, by length, and one line."""
    old = SceneTiming(duration=6.0, sentences=[
        SentenceTiming(text="Un.", start=0.0, end=1.2),
        SentenceTiming(text="Deux mots ici.", start=1.6, end=3.0),
    ])
    scene = _worded_lesson(tmp_path, monkeypatch, old)
    assert scene.until(1, word="mots") == pytest.approx(1.6 + 1.4 * 5 / 14)
    assert scene.until(1, word="ici") == pytest.approx(1.6 + 1.4 * 10 / 14)
    assert [line.split(":", 1)[0].split()[0] for line in scene._findings.values()] == ["WORDS"]
    with pytest.raises(ValueError, match="nope"):
        scene.until(1, word="nope")


def test_old_timings_without_words_still_read(tmp_path):
    (tmp_path / "timings.json").write_text(json.dumps({"scenes": {"a": TIMING.model_dump(
        exclude_none=True)}}))
    sentences = read_timings(tmp_path).scenes["a"].sentences
    assert [s.words for s in sentences] == [None, None, None]


# --- render: staleness ---------------------------------------------------------------


def test_word_times_render_again_only_the_scenes_that_cue_on_words(tmp_path):
    """Filling in word times changes every scene's timing; only a scene file (or a shared
    module) that says ``word=`` can use them."""
    from forge.video.render import is_stale

    before = _WORDED.model_copy(update={"sentences": [
        s.model_copy(update={"words": None}) for s in _WORDED.sentences]})
    _rendered(tmp_path, "a", before)
    assert not is_stale(tmp_path, "a", _WORDED, "m")
    (tmp_path / "scenes.py").write_text("self.at(1, word='x')\n")
    os.utime(tmp_path / "scenes.py", ns=(1_000_000_000, 1_000_000_000))
    assert is_stale(tmp_path, "a", _WORDED, "m")
    (tmp_path / "common.py").write_text("def cue(s): s.at(1, word='x')\n")
    _rendered(tmp_path, "a", before, shared={"common.py": "h"})
    assert is_stale(tmp_path, "a", _WORDED, "m", shared={"common.py": "h"})
    (tmp_path / "common.py").write_text("def cue(s): s.at(1)\n")
    assert not is_stale(tmp_path, "a", _WORDED, "m", shared={"common.py": "h"})


def _rendered(project: Path, scene_id: str, timing: SceneTiming, quality: str = "m",
              file: str = "scenes.py", shared: dict[str, str] | None = None) -> None:
    from forge.video.render import RenderRecord

    (project / "scenes.py").write_text("# scenes\n")
    (project / "render").mkdir(exist_ok=True)
    (project / "render" / f"{scene_id}.mp4").write_bytes(b"x")
    record = RenderRecord(quality=quality, timing=timing, file=file, shared=shared or {})
    (project / "render" / f"{scene_id}.json").write_text(record.model_dump_json())
    old = 1_000_000_000
    os.utime(project / "scenes.py", ns=(old, old))


def test_fresh_render_is_not_stale(tmp_path):
    from forge.video.render import is_stale

    _rendered(tmp_path, "a", TIMING)
    assert not is_stale(tmp_path, "a", TIMING, "m")


def test_missing_render_or_dump_is_stale(tmp_path):
    from forge.video.render import is_stale

    _rendered(tmp_path, "a", TIMING)
    assert is_stale(tmp_path, "b", TIMING, "m")
    (tmp_path / "render" / "a.json").unlink()
    assert is_stale(tmp_path, "a", TIMING, "m")


def test_changed_quality_or_an_old_record_makes_a_render_stale(tmp_path):
    from forge.video.render import is_stale

    _rendered(tmp_path, "a", TIMING, quality="l")
    assert not is_stale(tmp_path, "a", TIMING, "l")
    assert is_stale(tmp_path, "a", TIMING, "h")
    # A record from before the quality was recorded: the timing alone.
    (tmp_path / "render" / "a.json").write_text(TIMING.model_dump_json())
    assert is_stale(tmp_path, "a", TIMING, "l")


def test_newer_scenes_py_or_style_makes_a_render_stale(tmp_path):
    from forge.video.render import is_stale

    project = tmp_path / "p"
    project.mkdir()
    _rendered(project, "a", TIMING)
    (tmp_path / "video_style.yaml").write_text("roles: {}\n")
    assert is_stale(project, "a", TIMING, "m")
    os.utime(tmp_path / "video_style.yaml", ns=(1, 1))
    assert not is_stale(project, "a", TIMING, "m")
    os.utime(project / "scenes.py")
    assert is_stale(project, "a", TIMING, "m")


def test_changed_timing_makes_only_that_scene_stale(tmp_path):
    from forge.video.render import is_stale

    other = SceneTiming(duration=2.0, sentences=[SentenceTiming(text="X.", start=0, end=1)])
    _rendered(tmp_path, "a", TIMING)
    _rendered(tmp_path, "b", other)
    edited = TIMING.model_copy(update={"duration": 6.5})
    assert is_stale(tmp_path, "a", edited, "m")
    assert not is_stale(tmp_path, "b", other, "m")


def test_default_jobs_is_half_the_cpus_capped(monkeypatch):
    from forge.video import render

    for cpus, jobs in ((None, 1), (1, 1), (6, 3), (32, 8)):
        monkeypatch.setattr(render.os, "cpu_count", lambda c=cpus: c)
        assert render.default_jobs() == jobs


@pytest.mark.parametrize("value", ["0", "-2", "two"])
def test_render_jobs_must_be_a_positive_integer(tmp_path, capsys, value):
    from forge.cli import main

    with pytest.raises(SystemExit) as exit_:
        main(["video", "render", str(tmp_path), "--jobs", value])
    assert exit_.value.code == 2
    assert "--jobs" in capsys.readouterr().err


def test_render_jobs_reaches_render(tmp_path, monkeypatch):
    from forge.cli import main
    from forge.video import pipeline

    seen = []
    monkeypatch.setattr(pipeline, "render",
                        lambda d, scene, jobs, force: seen.append((scene, jobs, force)) or 0)
    assert main(["video", "render", str(tmp_path), "--jobs", "3"]) == 0
    assert main(["video", "render", str(tmp_path), "--scene", "a", "--force"]) == 0
    assert main(["video", "render", str(tmp_path), "--scene", "a", "--scene", "b"]) == 0
    assert seen == [(None, 3, False), (["a"], None, True), (["a", "b"], None, False)]


def test_render_and_frames_take_several_scenes(tmp_path, monkeypatch, capsys):
    from forge.video.render import render

    done = _two_files(tmp_path, monkeypatch)
    assert render(tmp_path, ["c", "a"], force=True) == 0
    assert sorted(done) == ["a:scenes.py", "c:scenes_b.py"]
    assert render(tmp_path, ["a", "zz", "yy"]) == 1
    assert capsys.readouterr().err.splitlines() == ["no scene 'zz', 'yy' in video.yaml"]


def test_force_renders_fresh_scenes(tmp_path, monkeypatch, capsys):
    from forge.video import render

    (tmp_path / "video.yaml").write_text(
        "title: T\nquality: l\nscenes:\n"
        "  - id: a\n    cls: A\n    narration: Un. Deux. Trois.\n"
        "  - id: b\n    cls: B\n    narration: Un. Deux. Trois.\n"
    )
    write_timings(tmp_path, Timings(scenes={"a": TIMING, "b": TIMING}))
    for scene in ("a", "b"):
        _rendered(tmp_path, scene, TIMING, quality="l")
    done = []

    class Pool:  # runs in this process, so the stub below is seen
        def __init__(self, max_workers):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def submit(self, fn, *args):
            from concurrent.futures import Future

            future = Future()
            future.set_result(fn(*args))
            return future

    monkeypatch.setattr(render, "ProcessPoolExecutor", Pool)
    monkeypatch.setattr(render, "render_scene", lambda p, spec, s, t: done.append(s.id) or [])
    assert render.render(tmp_path) == 0 and done == []
    assert render.render(tmp_path, only="b", force=True) == 0 and done == ["b"]
    assert render.render(tmp_path, force=True) == 0 and sorted(done[1:]) == ["a", "b"]


def _two_files(project: Path, monkeypatch) -> list[str]:
    """Scenes a and b in scenes.py, c in scenes_b.py, all rendered; render_scene stubbed
    to record what it is asked to render, and with which file, and to touch its render."""
    from forge.video import render

    (project / "video.yaml").write_text(
        "title: T\nquality: l\nscenes:\n"
        "  - id: a\n    cls: A\n    narration: Un. Deux. Trois.\n"
        "  - id: b\n    cls: B\n    narration: Un. Deux. Trois.\n"
        "  - id: c\n    cls: C\n    narration: Un. Deux. Trois.\n    file: scenes_b.py\n"
    )
    write_timings(project, Timings(scenes={"a": TIMING, "b": TIMING, "c": TIMING}))
    for scene, file in (("a", "scenes.py"), ("b", "scenes.py"), ("c", "scenes_b.py")):
        _rendered(project, scene, TIMING, quality="l", file=file)
    (project / "scenes_b.py").write_text("# scenes\n")
    old = 1_000_000_000
    os.utime(project / "scenes_b.py", ns=(old, old))
    done: list[str] = []

    class Pool:  # runs in this process, so the stub below is seen
        def __init__(self, max_workers):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def submit(self, fn, *args):
            from concurrent.futures import Future

            future = Future()
            future.set_result(fn(*args))
            return future

    def render_scene(p, spec, scene, timing):
        done.append(f"{scene.id}:{scene.file}")
        os.utime(p / "render" / f"{scene.id}.mp4")  # rendered now
        record = render.RenderRecord(quality=spec.quality, timing=timing, file=scene.file,
                                     shared=render.shared_modules(p, spec))
        (p / "render" / f"{scene.id}.json").write_text(record.model_dump_json())
        return []

    monkeypatch.setattr(render, "ProcessPoolExecutor", Pool)
    monkeypatch.setattr(render, "render_scene", render_scene)
    return done


def test_an_edit_to_one_scenes_file_renders_only_its_scenes(tmp_path, monkeypatch):
    from forge.video.render import render

    done = _two_files(tmp_path, monkeypatch)
    assert render(tmp_path) == 0 and done == []
    os.utime(tmp_path / "scenes_b.py")  # edited
    assert render(tmp_path) == 0 and done == ["c:scenes_b.py"]
    os.utime(tmp_path / "scenes.py")
    assert render(tmp_path) == 0 and sorted(done[1:]) == ["a:scenes.py", "b:scenes.py"]


def test_an_edit_to_a_shared_module_renders_every_scene(tmp_path, monkeypatch):
    """Every .py file of the project folder that no scene names (common.py) is a
    module the scene files share: one edited, added or gone renders every scene."""
    from forge.video.render import render, shared_modules
    from forge.video.spec import load_spec

    every = ["a:scenes.py", "b:scenes.py", "c:scenes_b.py"]
    done = _two_files(tmp_path, monkeypatch)
    (tmp_path / "common.py").write_text("STEP = 1\n")  # added
    (tmp_path / "notes.md").write_text("not a module\n")
    assert list(shared_modules(tmp_path, load_spec(tmp_path))) == ["common.py"]
    assert render(tmp_path) == 0 and sorted(done) == every
    done.clear()
    assert render(tmp_path) == 0 and done == []
    (tmp_path / "common.py").write_text("STEP = 2\n")  # edited
    assert render(tmp_path) == 0 and sorted(done) == every
    done.clear()
    (tmp_path / "scenes_b.py").write_text("# scenes, edited\n")
    assert render(tmp_path) == 0 and done == ["c:scenes_b.py"]
    done.clear()
    (tmp_path / "common.py").unlink()  # gone
    assert render(tmp_path) == 0 and sorted(done) == every


def test_render_scene_runs_manim_on_the_scene_s_file(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from forge.video import render
    from forge.video.spec import load_spec

    (tmp_path / "video.yaml").write_text(
        "title: T\nscenes:\n  - id: c\n    cls: C\n    narration: Un.\n    file: scenes_b.py\n")
    spec = load_spec(tmp_path)
    calls = []
    media = tmp_path / "render" / "_media" / "c" / "videos"

    def manim(cmd, **kw):
        # manim writes under videos/<file stem>/<quality>/; a newer video of the same id
        # from when the scene lived in scenes.py must not be taken for it.
        calls.append(cmd)
        for stem, data in (("scenes_b", b"from scenes_b"), ("scenes", b"stale, from scenes")):
            (media / stem / "480p15").mkdir(parents=True, exist_ok=True)
            (media / stem / "480p15" / "c.mp4").write_bytes(data)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(render.subprocess, "run", manim)
    render.render_scene(tmp_path, spec, spec.scenes[0], TIMING)
    assert calls[0][-2:] == ["scenes_b.py", "C"]
    assert (tmp_path / "render" / "c.mp4").read_bytes() == b"from scenes_b"


def test_a_scene_file_that_shadows_a_module_names_the_clash():
    from pydantic import ValidationError

    from forge.video.spec import VideoSpec

    scene = {"id": "a", "cls": "A", "narration": "Un.", "file": "numpy.py"}
    with pytest.raises(ValidationError, match="numpy"):
        VideoSpec.model_validate({"title": "T", "scenes": [scene]})


def test_a_scene_moved_to_another_file_renders_again(tmp_path):
    from forge.video.render import RenderRecord, is_stale

    _rendered(tmp_path, "a", TIMING)
    (tmp_path / "scenes_b.py").write_text("# scenes\n")
    old = 1_000_000_000
    os.utime(tmp_path / "scenes_b.py", ns=(old, old))  # older than the render
    assert not is_stale(tmp_path, "a", TIMING, "m", "scenes.py")
    assert is_stale(tmp_path, "a", TIMING, "m", "scenes_b.py")
    # A record from before the file (or the shared modules) was recorded: rendered again once.
    for old_field in ("file", "shared"):
        (tmp_path / "render" / "a.json").write_text(
            RenderRecord(quality="m", timing=TIMING, file="scenes.py", shared={})
            .model_dump_json(exclude={old_field}))
        assert is_stale(tmp_path, "a", TIMING, "m", "scenes.py")


def test_render_with_a_missing_scenes_file_says_so_in_one_line(tmp_path, monkeypatch, capsys):
    from forge.video.render import render

    done = _two_files(tmp_path, monkeypatch)
    (tmp_path / "scenes_b.py").unlink()
    assert render(tmp_path, force=True) == 1 and done == []
    assert capsys.readouterr().err.splitlines() == [
        f"no scenes_b.py in {tmp_path} (scene c): write the scenes before rendering them"]


@pytest.mark.parametrize("name", ["sub/scenes.py", "..\\scenes.py", "/tmp/scenes.py", "..",
                                  "scenes.txt", "", "my scenes.py", "C:x.py", "1st.py",
                                  "manim.py", "random.py", "numpy.py", "forge.py"])
def test_a_scene_file_is_a_python_file_of_the_project_folder(name):
    from pydantic import ValidationError

    from forge.video.spec import VideoSpec

    scene = {"id": "a", "cls": "A", "narration": "Un.", "file": name}
    with pytest.raises(ValidationError, match="file"):
        VideoSpec.model_validate({"title": "T", "scenes": [scene]})
    for good in ("scenes_b.py", "common.py", "_part2.py"):
        scene["file"] = good
        assert VideoSpec.model_validate({"title": "T", "scenes": [scene]}).scenes[0].file == good
    del scene["file"]
    assert VideoSpec.model_validate({"title": "T", "scenes": [scene]}).scenes[0].file == "scenes.py"


def test_render_without_timing_for_a_scene_names_tts(tmp_path, capsys):
    from forge.video.render import render

    (tmp_path / "video.yaml").write_text(
        "title: T\nscenes:\n  - id: a\n    cls: A\n    narration: Un.\n"
    )
    write_timings(tmp_path, Timings(scenes={}))
    assert render(tmp_path) == 1
    assert "forge video tts" in capsys.readouterr().err


# --- frames --------------------------------------------------------------------------


def test_frame_times_one_frame_before_each_next_sentence_then_the_last_frame():
    from forge.video.frames import frame_times

    # Sentences start at 0, 1.6 and 4.0 s; at 15 fps a frame lasts 1/15 s.
    assert frame_times(TIMING, length=6.0, fps=15) == pytest.approx([23 / 15, 59 / 15, 89 / 15])
    # A render shorter than the narration: no seek past its last frame.
    assert frame_times(TIMING, length=4.0, fps=15) == pytest.approx([23 / 15, 59 / 15, 59 / 15])
    assert frame_times(TIMING, length=1.0, fps=30) == pytest.approx([29 / 30] * 3)


def _clip(path: Path, seconds: float) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
         f"testsrc=size=320x180:rate=15:duration={seconds}",
         "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )


def _numbered_clip(path: Path, seconds: float) -> None:
    """A 10 fps clip whose frame n is a flat grey of value 4n (give or take 1)."""
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
         f"color=black:s=320x180:r=10:d={seconds},format=gray,geq=lum='4*N'",
         "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )


def _frame_number(png: Path) -> int:
    grey = subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", str(png), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        check=True, capture_output=True,
    ).stdout
    return round(grey[len(grey) // 2] / 4)


def _size(path: Path) -> tuple[int, int]:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height", "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout
    w, h = out.strip().split(",")
    return int(w), int(h)


@needs_ffmpeg
def test_contact_sheet_tiles_three_columns_of_960px(tmp_path):
    from forge.video.frames import GAP, contact_sheet

    clip = tmp_path / "a.mp4"
    _clip(clip, 3)
    out = tmp_path / "sheet.png"
    contact_sheet(clip, [0.2, 0.9, 1.5, 2.1, 2.8], out)
    # 5 frames: 3 columns, 2 rows of 960x540 tiles.
    assert _size(out) == (3 * 960 + 2 * GAP, 2 * 540 + GAP)
    contact_sheet(clip, [0.2, 2.8], out)
    assert _size(out) == (2 * 960 + GAP, 540)


def _frames_project(tmp_path: Path) -> Path:
    (tmp_path / "video.yaml").write_text(
        "title: T\nscenes:\n"
        "  - id: a\n    cls: A\n    narration: Un. Deux. Trois.\n"
        "  - id: b\n    cls: B\n    narration: Un. Deux. Trois.\n"
    )
    write_timings(tmp_path, Timings(scenes={"a": TIMING, "b": TIMING}))
    (tmp_path / "render").mkdir()
    for scene in ("a", "b"):
        _numbered_clip(tmp_path / "render" / f"{scene}.mp4", 6)
    return tmp_path


def _flat_clip(path: Path, grey: int, seconds: float) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
         f"color=black:s=320x180:r=10:d={seconds},format=gray,geq=lum={grey}",
         "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )


@needs_ffmpeg
def test_frames_cuts_ranks_the_cuts_and_writes_one_sheet(tmp_path, capsys):
    """Each scene's last frame beside the next one's first: a continued picture scores
    about 0 (the very last frame is the one compared), a new one high; d has no render."""
    pytest.importorskip("PIL")
    from forge.cli import main
    from forge.video.frames import CUT_TILE, GAP

    (tmp_path / "video.yaml").write_text(
        "title: T\nscenes:\n" + "".join(
            f"  - id: {i}\n    cls: {i.upper()}\n    narration: Un.\n" for i in "abcd"))
    (tmp_path / "render").mkdir()
    _numbered_clip(tmp_path / "render" / "a.mp4", 6)  # its last frame: grey 4 * 59
    _flat_clip(tmp_path / "render" / "b.mp4", 236, 2)
    _flat_clip(tmp_path / "render" / "c.mp4", 0, 2)
    assert main(["video", "frames", str(tmp_path), "--cuts"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "d: not rendered, its cuts are left out"
    assert len(lines) == 3 and lines[1].endswith("b -> c")
    assert float(lines[1].split()[0]) > 0.8
    sheet = tmp_path / "frames" / "cuts.png"
    assert lines[2] == f"1 of 2 cuts differ by more than 0.001: look at {sheet}"
    assert _size(sheet)[0] == 2 * CUT_TILE + GAP
    # No sentence sheets: --cuts only looks at the cuts.
    assert sorted(p.name for p in (tmp_path / "frames").iterdir()) == ["cuts.png"]


def test_cut_score_is_the_share_of_pixels_changed_visibly():
    """Compression noise (a few grey levels) is not a change."""
    from forge.video.frames import cut_score

    assert cut_score(bytes([10, 20, 30]), bytes([10, 20, 30])) == 0
    assert cut_score(bytes([0, 0]), bytes([255, 0])) == pytest.approx(0.5)
    assert cut_score(bytes([0, 100]), bytes([15, 85])) == 0


@needs_ffmpeg
def test_frames_writes_one_tile_per_sentence_and_skips_fresh_sheets(tmp_path):
    from forge.video.frames import GAP, frames

    project = _frames_project(tmp_path)
    assert frames(project) == 0
    sheet = project / "frames" / "a.png"
    assert _size(sheet) == (3 * 960 + 2 * GAP, 540)
    assert (project / "frames" / "b.png").exists()
    assert not (project / "frames" / "a").exists()  # full frames only with --full
    before = sheet.stat().st_mtime_ns
    assert frames(project) == 0
    assert sheet.stat().st_mtime_ns == before


@needs_ffmpeg
def test_frames_full_writes_each_tile_at_full_size_for_one_scene(tmp_path, capsys):
    from forge.cli import main

    project = _frames_project(tmp_path)
    assert main(["video", "frames", str(project), "--scene", "a", "--full"]) == 0
    assert (project / "frames" / "a.png").exists() and not (project / "frames" / "b.png").exists()
    tiles = sorted((project / "frames" / "a").iterdir())
    assert [p.name for p in tiles] == ["00.png", "01.png", "02.png"]
    assert all(_size(p) == (320, 180) for p in tiles)
    # At 10 fps: the frame before sentences 1 (1.6 s) and 2 (4.0 s) start, then the last.
    assert [_frame_number(p) for p in tiles] == [15, 39, 59]
    # A fresh sheet without its full frames gets them; fresh ones are left alone.
    (project / "frames" / "a" / "01.png").unlink()
    assert main(["video", "frames", str(project), "--scene", "a", "--full"]) == 0
    assert (project / "frames" / "a" / "01.png").exists()
    before = (project / "frames" / "a" / "00.png").stat().st_mtime_ns
    assert main(["video", "frames", str(project), "--scene", "a", "--full"]) == 0
    assert (project / "frames" / "a" / "00.png").stat().st_mtime_ns == before
    assert main(["video", "frames", str(project), "--scene", "c"]) == 1
    assert "no scene 'c'" in capsys.readouterr().err


@needs_ffmpeg
def test_frames_without_full_drops_full_frames_of_an_older_render(tmp_path, monkeypatch):
    """A new render makes the sheet stale; rewritten without ``--full``, it takes the
    full-size frames of the old render with it rather than leave them disagreeing."""
    import forge.video.frames as frames_module

    project = _frames_project(tmp_path)
    assert frames_module.frames(project, "a", full=True) == 0
    full_dir = project / "frames" / "a"
    assert len(list(full_dir.glob("*.png"))) == 3
    sheet = project / "frames" / "a.png"
    video = project / "render" / "a.mp4"
    before = sheet.stat().st_mtime_ns
    later = sheet.stat().st_mtime + 10
    os.utime(video, (later, later))  # rendered again
    probes = []
    real = frames_module._frame_rate
    monkeypatch.setattr(frames_module, "_frame_rate", lambda v: probes.append(v) or real(v))
    assert frames_module.frames(project, "a") == 0
    assert sheet.stat().st_mtime_ns != before  # rewritten
    assert not full_dir.exists() or not list(full_dir.glob("*.png"))
    assert len(probes) == 1  # the frame rate is probed once per scene


# --- slow: real renders ----------------------------------------------------------------

_SCENES = textwrap.dedent(
    """
    from manim import *
    from forge.video.scene_base import Lesson, NarratedScene
    from forge.video.style import ROLES, tex, text


    class Good(Lesson):
        def construct(self):
            # The zoom crops the title out: on purpose, so not a finding.
            self.add(text("Titre").to_edge(UP))
            eq = tex(r"\\hat\\theta = \\bar x", roles={r"\\hat\\theta": "param", r"\\bar x": "data"})
            self.beat(1, Write(eq))
            self.at(2)
            self.play(self.camera.frame.animate.scale(0.5).move_to(eq), run_time=0.5)
            self.finish()


    class Crowded(Lesson):
        def construct(self):
            a = text("Premier texte")
            b = text("Second texte").move_to(a.get_center() + 0.1 * RIGHT)
            far = text("Une ligne bien trop longue pour tenir dans le cadre de la vid\\\\'eo").scale(2)
            off = text("Hors champ").move_to(9 * RIGHT)
            self.play(FadeIn(a), FadeIn(b), FadeIn(far), FadeIn(off), run_time=2.5)
            self.at(1)
            self.beat(1, FadeOut(b))
            self.finish()


    class Old(NarratedScene):
        # An old template scene: its own layout check prints to stdout.
        def construct(self):
            print("LAYOUT Old t=0.0: off-frame 'old text'")
            self.play(FadeIn(Square()), run_time=0.5)
            self.finish()


    class Broken(Lesson):
        def construct(self):
            raise RuntimeError("boom in Broken")
    """
)


def _project(tmp_path: Path, scenes: list[tuple[str, str]]) -> Path:
    (tmp_path / "video.yaml").write_text(
        "title: T\nquality: l\nscenes:\n" + "".join(
            f"  - id: {i}\n    cls: {c}\n    narration: Un. Deux. Trois.\n" for i, c in scenes
        ),
        encoding="utf-8",
    )
    (tmp_path / "scenes.py").write_text(_SCENES, encoding="utf-8")
    write_timings(tmp_path, Timings(scenes={i: TIMING for i, _ in scenes}))
    return tmp_path


def _duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout
    return float(out.strip())


@pytest.mark.slow
@needs_manim_stack
def test_render_in_parallel_reports_failures_and_warnings(tmp_path, capsys):
    from forge.video.render import render

    project = _project(
        tmp_path, [("good", "Good"), ("crowded", "Crowded"), ("old", "Old"), ("broken", "Broken")]
    )
    assert render(project, jobs=4) == 1
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert "boom in Broken" in out
    assert "LAYOUT crowded" in out and "overlaps" in out and "cut by the frame edge" in out
    assert "LAYOUT crowded t=2.5s: text outside the frame: 'Hors champ'" in out
    assert "  LAYOUT Old t=0.0: off-frame 'old text'" in out
    # Cue 1 is at 1.6 s, reached after a 2.5 s play; the beat after it has no time left.
    assert "LATE crowded t=2.5s: cue 1 (1.6s) reached 0.9s late" in out
    assert "LATE crowded t=2.5s: beat 1 starts at 2.5s, too late" in out
    assert "LAYOUT good" not in out and "LATE good" not in out
    for scene in ("good", "crowded"):
        assert _duration(project / "render" / f"{scene}.mp4") == pytest.approx(6.0, abs=0.15)
        assert json.loads((project / "render" / f"{scene}.json").read_text()) == {
            "quality": "l", "timing": TIMING.model_dump(), "file": "scenes.py", "shared": {},
        }
    assert not (project / "render" / "broken.mp4").exists()
    # A fresh scene is not rendered again.
    assert render(project, only="good") == 0
    assert "render: good" not in capsys.readouterr().out


@pytest.mark.slow
@needs_manim_stack
def test_scenes_in_two_files_render_and_get_their_sheets(tmp_path, capsys):
    """A scene from a second file renders for real (manim writes it under the file's
    stem) and gets its contact sheet, next to a scene of scenes.py."""
    from forge.video.frames import frames
    from forge.video.render import render

    (tmp_path / "video.yaml").write_text(
        "title: T\nquality: l\nscenes:\n"
        "  - id: good\n    cls: Good\n    narration: Un. Deux. Trois.\n"
        "  - id: other\n    cls: Good\n    narration: Un. Deux. Trois.\n    file: scenes_b.py\n",
        encoding="utf-8",
    )
    (tmp_path / "scenes.py").write_text(_SCENES, encoding="utf-8")
    (tmp_path / "scenes_b.py").write_text(_SCENES, encoding="utf-8")
    (tmp_path / "common.py").write_text("STEP = 1\n", encoding="utf-8")
    write_timings(tmp_path, Timings(scenes={"good": TIMING, "other": TIMING}))
    code, first = render(tmp_path, jobs=2), capsys.readouterr()
    assert code == 0, first.out + first.err
    for scene in ("good", "other"):
        assert _duration(tmp_path / "render" / f"{scene}.mp4") == pytest.approx(6.0, abs=0.15)
    assert list((tmp_path / "render" / "_media" / "other").glob("videos/scenes_b/*/other.mp4"))
    assert frames(tmp_path) == 0
    assert (tmp_path / "frames" / "good.png").exists() and (tmp_path / "frames" / "other.png").exists()
    # Fresh now: a second run renders nothing; an edit to the shared module, both.
    capsys.readouterr()
    assert render(tmp_path) == 0
    assert "render:" not in capsys.readouterr().out
    (tmp_path / "common.py").write_text("STEP = 2\n", encoding="utf-8")
    assert render(tmp_path, jobs=2) == 0
    out = capsys.readouterr().out
    assert "render: good" in out and "render: other" in out


_CONTINUED = textwrap.dedent(
    """
    import numpy as np
    from manim import *
    from forge.video.kit.data import ContingencyBars
    from forge.video.kit.classif import KnnPlot
    from forge.video.scene_base import Lesson

    POINTS = np.random.default_rng(0).normal(size=(12, 2)).round(2)


    def blocks():
        bars = ContingencyBars([[3, 5], [6, 2], [4, 4]], ["a", "b", "c"], ["0", "1"], width=6, height=3)
        knn = KnnPlot(POINTS, [0, 1] * 6, (0.1, 0.2), width=6, height=3)
        VGroup(bars, knn).arrange(DOWN, buff=0.3)
        return bars, knn


    class Played(Lesson):
        def construct(self):
            bars, knn = blocks()
            self.add(bars, knn)
            self.play(bars.to_proportions(), Succession(knn.grow(1), knn.grow(4)), run_time=1)
            self.wait(0.5)


    class Settled(Lesson):
        def construct(self):
            bars, knn = blocks()
            self.add(bars, knn)
            self.settle(bars.to_proportions(), knn.grow(1), knn.grow(4))
            self.wait(0.5)
    """
)


def _frame(video: Path, out: Path, last: bool):
    import numpy as np
    from PIL import Image

    where = ["-sseof", "-0.1"] if last else []
    subprocess.run(["ffmpeg", "-v", "error", "-y", *where, "-i", str(video), "-update", "1",
                    "-frames:v", "1" if not last else "100", str(out)], check=True)
    return np.asarray(Image.open(out).convert("L"), dtype=float)


@pytest.mark.slow
@needs_manim_stack
def test_a_settled_scene_starts_where_the_played_one_ends(tmp_path):
    """The first frame of a scene that settles kit animations is the last frame of a
    scene that played them: no earlier state flashes at the cut."""
    import sys

    from forge.video.util import _run

    (tmp_path / "scenes.py").write_text(_CONTINUED, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "FORGE_SCENE_ID"}
    videos = {}
    for cls in ("Played", "Settled"):
        _run([sys.executable, "-m", "manim", "-ql", "--disable_caching", "--progress_bar", "none",
              "--media_dir", str(tmp_path / f"m_{cls}"), "scenes.py", cls],
             cwd=tmp_path, env=env, capture_output=True)
        videos[cls] = next((tmp_path / f"m_{cls}").glob(f"videos/scenes/*/{cls}.mp4"))
    end = _frame(videos["Played"], tmp_path / "played_last.png", last=True)
    start = _frame(videos["Settled"], tmp_path / "settled_first.png", last=False)
    assert abs(end - start).mean() < 0.5 and abs(end - start).max() < 40


_MORPHED = """
from manim import *
from forge.video.style import morph, tex


class Morphed(Scene):
    def construct(self):
        a = tex(r"\\hat\\theta", "=", r"\\frac{1}{n}\\sum", "x_i", "+", "0",
                roles={r"\\hat\\theta": "param", "x_i": "data"})
        b = tex(r"\\hat\\theta", "=", "1", r"\\bar x", roles={r"\\hat\\theta": "param", r"\\bar x": "data"})
        self.add(a)
        self.play(morph(a, b, key_map={"x_i": r"\\bar x", r"\\frac{1}{n}\\sum": "1"}), run_time=1)
        self.play(morph(b, tex(r"\\hat\\theta", "=", r"\\bar x", roles={r"\\bar x": "data"}),
                        transform_mismatches=True), run_time=1)
        self.wait(0.2)
"""


@pytest.mark.slow
@needs_manim_stack
def test_morph_renders_two_coloured_formulas_sharing_terms(tmp_path):
    import sys

    from forge.video.util import _run

    (tmp_path / "scenes.py").write_text(_MORPHED, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "FORGE_SCENE_ID"}
    _run([sys.executable, "-m", "manim", "-ql", "--disable_caching", "--progress_bar", "none",
          "--media_dir", str(tmp_path / "media"), "scenes.py", "Morphed"],
         cwd=tmp_path, env=env, capture_output=True)
    assert list((tmp_path / "media").glob("videos/scenes/*/Morphed.mp4"))


@pytest.mark.slow
@needs_manim_stack
def test_lesson_renders_alone_with_manim(tmp_path):
    """Outside the pipeline: no FORGE_SCENE_ID, no timings.json."""
    from forge.video.util import _run
    import sys

    (tmp_path / "scenes.py").write_text(_SCENES, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "FORGE_SCENE_ID"}
    _run([sys.executable, "-m", "manim", "-ql", "--disable_caching", "--progress_bar", "none",
          "--media_dir", str(tmp_path / "media"), "scenes.py", "Good"],
         cwd=tmp_path, env=env, capture_output=True)
    assert list((tmp_path / "media").glob("videos/scenes/*/Good.mp4"))
