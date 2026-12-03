"""Tests for ``forge video kit``: the kit's blocks, read from their code and docstrings."""

from __future__ import annotations

import ast
import importlib.util
import inspect
import re
import sys
from pathlib import Path

import pytest

from forge.cli import main

KIT_DIR = Path(__file__).resolve().parents[1] / "src" / "forge" / "video" / "kit"
needs_manim = pytest.mark.skipif(
    importlib.util.find_spec("manim") is None, reason="needs the video extra (manim)"
)


def _public_classes(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [n.name for n in tree.body if isinstance(n, ast.ClassDef) and not n.name.startswith("_")]


def _section(out: str, block: str) -> str:
    """The lines printed for ``block``: from its signature line (two spaces, then the
    name) to the next block's or the next module's."""
    lines = out.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"  {block}("))
    end = next(
        (i for i in range(start + 1, len(lines)) if re.match(r"forge\.video\.kit\.|  [A-Z]", lines[i])),
        len(lines),
    )
    return "\n".join(lines[start:end])


@needs_manim
def test_lists_every_public_block_of_every_module(capsys):
    assert main(["video", "kit"]) == 0
    out = capsys.readouterr().out
    modules = sorted(p.stem for p in KIT_DIR.glob("*.py") if not p.stem.startswith("_"))
    for module in modules:
        assert f"forge.video.kit.{module}" in out
        for block in _public_classes(KIT_DIR / f"{module}.py"):
            assert f"  {block}(" in out, block


@needs_manim
@pytest.mark.parametrize("args", [[], ["regression"]])
def test_the_listing_starts_with_how_to_continue_a_picture(capsys, args):
    assert main(["video", "kit", *args]) == 0
    head = capsys.readouterr().out.split("\n\n")[0]
    assert "self.settle(" in head and "first frame" in head
    assert "plain Transform" in " ".join(head.split())  # wrapped over two lines


@needs_manim
def test_one_module_shows_signature_summary_trackers_and_methods(capsys):
    assert main(["video", "kit", "regression"]) == 0
    out = capsys.readouterr().out
    assert "forge.video.kit.regression" in out
    assert "KMeans" not in out  # another module's block
    fit = _section(out, "FitLine")
    # The constructor, annotations unquoted, keyword-only marker kept.
    assert "FitLine(x: Sequence[float], y: Sequence[float], *, a: float | None = None" in fit
    # The first paragraph of the docstring, and not the rest of it.
    assert "A scatter plot and the line ``y = a + b x``" in fit
    assert "Usage, inside a" not in fit
    assert "trackers: a, b" in fit
    assert "turn(slope" in fit and "to_least_squares()" in fit
    # Only the block's own methods, not VGroup's.
    assert "arrange(" not in fit and "add(" not in fit


@needs_manim
def test_trackers_through_tuples_generators_and_aliases(capsys):
    assert main(["video", "kit", "proba"]) == 0
    out = capsys.readouterr().out
    # lo, hi from a tuple of trackers or a generator; t an alias of hi.
    assert "trackers: lo, hi, t" in _section(out, "DensityArea")
    assert "trackers: theta" in _section(out, "LikelihoodCurve")
    # Private trackers (DiscreteLaw's _freq, _lit, ...) are not listed.
    assert "trackers" not in _section(out, "DiscreteLaw")


def _example(self, label: str = r"P(\hat Y \neq Y)", n: int = 3, *, colour: str = "x") -> None:
    """A method as a kit block writes one: a LaTeX default, keyword-only options."""


@needs_manim
def test_signature_unquotes_annotations_and_keeps_raw_string_defaults():
    from forge.video import kitdoc

    assert kitdoc.signature(_example, "f") == (
        r"f(label: str = r'P(\hat Y \neq Y)', n: int = 3, *, colour: str = 'x')"
    )
    assert kitdoc.signature(_example, "f", annotations=False) == (
        r"f(label=r'P(\hat Y \neq Y)', n=3, *, colour='x')"
    )


@needs_manim
def test_one_block_prints_its_whole_docstring_and_method_docs(capsys):
    from forge.video.kit.classif import TwoDensities

    assert main(["video", "kit", "TwoDensities"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("forge.video.kit.classif: ")
    assert "  TwoDensities(" in out
    # Every line of the docstring, past its first paragraph (the usage) included.
    for line in (inspect.getdoc(TwoDensities) or "").splitlines():
        assert line.strip() in out, line
    # Each of the block's own methods, with its first docstring line.
    methods = [n for n, v in vars(TwoDensities).items()
               if inspect.isfunction(v) and not n.startswith("_")]
    assert methods
    for name in methods:
        assert f"      {name}(" in out, name
        if doc := inspect.getdoc(getattr(TwoDensities, name)):
            assert doc.splitlines()[0] in out, name


_BLOCK = """
from __future__ import annotations

from manim import Axes, Line, ValueTracker, VGroup, VMobject, always_redraw

from forge.video.style import ROLES


def _curve(axes, colour) -> VMobject:
    return axes.plot(lambda x: x, color=colour)


class _Scale:
    # a coordinate system that is not a mobject

    def c2p(self, x, y=0):
        return (x, y, 0)


class Block(VGroup):
    def __init__(self):
        super().__init__()
        fit, _ = ROLES["model"], ROLES["data"]
        self.t = ValueTracker(0.0)
        self.axes = self.plane = axes = Axes()
        self.curve = _curve(axes, fit)
        self.upper = Axes()
        self.top = self.upper
        self.scale = _Scale()
        if fit:
            self.lower = Axes()
        self.bottom = self.lower  # shallower than the part it names
        self._build()
        self.edge = self.right  # names a part set by a method defined below

        def marker():
            x = self.t.get_value()
            return Line(axes.c2p(x, 0), axes.c2p(x, 1), color=ROLES["param"])

        self.marker = always_redraw(marker)
        self.mean = 3.0
        self.fitted = axes.plot(lambda x: x)
        self._hidden = Line()

    def _build(self):
        self.right = Axes()
"""


@needs_manim
def test_parts_with_their_class_coordinates_and_roles(tmp_path, monkeypatch):
    from forge.video import kitdoc

    path = tmp_path / "kitdoc_block.py"
    path.write_text(_BLOCK, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("kitdoc_block", path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "kitdoc_block", module)
    spec.loader.exec_module(module)
    # The tracker, a number, a part whose class the code does not show and a private
    # part are left out; a function's return annotation gives its part's class. A second
    # name for a part, in the same statement or another one anywhere in the class, is
    # listed with it.
    assert kitdoc.parts(module.Block) == [
        ("axes", "Axes", True, [], ["plane"]),
        ("curve", "VMobject", False, ["model"], []),
        ("upper", "Axes", True, [], ["top"]),
        ("scale", "Scale", True, [], []),
        ("lower", "Axes", True, [], ["bottom"]),
        ("marker", "Line, redrawn", False, ["param"], []),
        ("right", "Axes", True, [], ["edge"]),
    ]
    assert kitdoc._part(*kitdoc.parts(module.Block)[0]) == "axes (alias: plane; Axes, coordinates: c2p)"


@needs_manim
def test_kit_blocks_show_their_coordinate_systems_and_part_roles(capsys):
    assert main(["video", "kit", "classif"]) == 0
    two = _section(capsys.readouterr().out, "TwoDensities")
    assert "coordinates: c2p" in two
    assert "curves (VGroup; class0, class1)" in two
    assert "readout (VGroup; error)" in two
    assert "crossings" not in two.split("parts:")[1].split("methods:")[0]  # data, not a part
    assert "axes (alias: plane; VGroup, coordinates: c2p)" in two
    assert " plane (" not in two  # listed once, as an alias of axes


@needs_manim
def test_every_plotting_block_lists_its_axes_once(capsys):
    from forge.video import kitdoc

    assert main(["video", "kit", "proba"]) == 0
    cdf = _section(capsys.readouterr().out, "CdfTrace")
    assert "axes (alias: density_plane; VGroup, coordinates: c2p)" in " ".join(cdf.split())
    for module in kitdoc.kit_modules():
        for cls in kitdoc.blocks(kitdoc._import(module)):
            names = [p[0] for p in kitdoc.parts(cls)]
            if hasattr(cls, "axes") or any("self.axes" in line for line in
                                            kitdoc.inspect.getsource(cls).splitlines()):
                assert names.count("axes") == 1, cls.__name__
            aliases = [a for p in kitdoc.parts(cls) for a in p[4]]
            assert not set(aliases) & set(names), cls.__name__


@needs_manim
def test_unknown_name_names_the_modules(capsys):
    assert main(["video", "kit", "nosuchthing"]) == 1
    err = capsys.readouterr().err
    assert "nosuchthing" in err
    assert "regression" in err and "proba" in err


def test_without_manim_it_says_how_to_install_the_video_extra(capsys, monkeypatch):
    monkeypatch.setitem(sys.modules, "manim", None)  # import manim now raises
    for name in [m for m in sys.modules if m.startswith("forge.video.kit.")]:
        monkeypatch.delitem(sys.modules, name)
    for name in ("forge.video.style", "forge.video.scene_base"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    assert main(["video", "kit"]) == 1
    err = capsys.readouterr().err
    assert "manim" in err and "exam-forge[video]" in err
