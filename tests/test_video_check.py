"""Tests for ``forge video check``: static analysis of a video's scenes.py."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from forge.cli import main
from forge.video.check import analyse, check
from forge.video.spec import SceneTiming, Timings, write_timings

FIXTURES = Path(__file__).parent / "fixtures" / "video_check"


def _project(tmp_path: Path, fixture: str, classes: list[str]) -> Path:
    shutil.copy(FIXTURES / fixture, tmp_path / "scenes.py")
    (tmp_path / "video.yaml").write_text(
        "title: T\nscenes:\n" + "".join(
            f"  - id: s{i}\n    cls: {c}\n    narration: Un.\n"
            for i, c in enumerate(classes, 1)
        ),
        encoding="utf-8",
    )
    return tmp_path


def test_analyse_finds_each_kind_of_motion():
    found = analyse((FIXTURES / "animated.py").read_text(encoding="utf-8"))
    assert found["Morph"].features == {"transform"}
    assert found["Morph"].plays == 2  # one play, one beat
    # The tracker, its .animate and the always_redraw in a module-level helper.
    assert found["Slide"].features == {"tracker", "animate", "redraw"}
    assert found["Zoom"].features == {"camera", "animate"}
    # A name imported from the kit, and a kit module reached through its alias.
    assert found["Fit"].features == {"kit"}
    assert found["Fit"].plays == 2
    # An updater added in a base class defined in the same file.
    assert found["Spin"].features == {"updater"}
    assert found["Spin"].plays == 0


def test_analyse_slides_are_static():
    found = analyse((FIXTURES / "slides.py").read_text(encoding="utf-8"))
    assert found["Intro"].features == set()
    assert found["Intro"].plays == 3
    assert found["Summary"].features == set()


def test_check_prints_the_table_and_static_count(tmp_path, capsys):
    project = _project(tmp_path, "slides.py", ["Intro", "Summary"])
    assert check(project) == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[0].split() == ["scene", "class", "plays", "motion"]
    assert lines[1].split() == ["s1", "Intro", "3", "static"]
    assert lines[2].split() == ["s2", "Summary", "1", "static"]
    assert "static: 2/2 scenes" in out
    assert "total" not in out  # no timings.json yet


def test_check_adds_durations_from_timings(tmp_path, capsys):
    project = _project(tmp_path, "animated.py", ["Morph", "Slide", "Spin"])
    write_timings(project, Timings(scenes={
        "s1": SceneTiming(duration=20.0, sentences=[]),
        "s2": SceneTiming(duration=25.5, sentences=[]),
        "s3": SceneTiming(duration=74.5, sentences=[]),
    }))
    assert main(["video", "check", str(project)]) == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[0].split() == ["scene", "class", "plays", "seconds", "motion"]
    assert lines[1].split() == ["s1", "Morph", "2", "20.0", "transform"]
    assert lines[2].split() == ["s2", "Slide", "1", "25.5", "animate,", "redraw,", "tracker"]
    assert "static: 0/3 scenes" in out
    assert "total: 120.0 s (2.0 min)" in out


def test_check_skips_a_class_not_written_yet(tmp_path, capsys):
    project = _project(tmp_path, "slides.py", ["Intro", "Outro"])
    assert check(project) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "s2: Outro not defined in scenes.py yet" in lines
    assert [line.split()[0] for line in lines[lines.index("s2: Outro not defined in scenes.py yet") + 1:]][:2] \
        == ["scene", "s1"]
    assert lines[-1] == "skipped: 1 of 2 scenes, not written yet"


def test_check_without_scenes_py_says_so_in_one_line(tmp_path, capsys):
    project = _project(tmp_path, "slides.py", ["Intro"])
    (project / "scenes.py").unlink()
    assert main(["video", "check", str(project)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "s1: scenes.py not written yet", "skipped: 1 of 1 scenes, not written yet"]


def _authors(tmp_path: Path) -> Path:
    """Four scenes over three files, as several authors leave them midway: s1 and s4
    written, s2's file not written yet, s3's class not written yet."""
    shutil.copy(FIXTURES / "slides.py", tmp_path / "scenes_a.py")
    shutil.copy(FIXTURES / "animated.py", tmp_path / "scenes_b.py")
    (tmp_path / "video.yaml").write_text(
        "title: T\nscenes:\n"
        "  - id: s1-intro\n    cls: Intro\n    narration: Un.\n    file: scenes_a.py\n"
        "  - id: s2-voisins\n    cls: Voisins\n    narration: Un.\n    file: scenes_c.py\n"
        "  - id: s3-outro\n    cls: Outro\n    narration: Un.\n    file: scenes_a.py\n"
        "  - id: s4-morph\n    cls: Morph\n    narration: Un.\n    file: scenes_b.py\n",
        encoding="utf-8",
    )
    return tmp_path


def test_check_checks_the_scenes_written_and_names_the_others(tmp_path, capsys):
    project = _authors(tmp_path)
    assert main(["video", "check", str(project)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[:2] == ["s2-voisins: scenes_c.py not written yet",
                         "s3-outro: Outro not defined in scenes_a.py yet"]
    assert [line.split()[0] for line in lines[2:5]] == ["scene", "s1-intro", "s4-morph"]
    assert "static: 1/2 scenes" in lines
    assert lines[-1] == "skipped: 2 of 4 scenes, not written yet"


def test_check_only_the_scenes_asked_for(tmp_path, capsys):
    project = _authors(tmp_path)
    assert main(["video", "check", str(project), "--scene", "s4-morph", "--scene", "s1-intro"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in lines[:3]] == ["scene", "s1-intro", "s4-morph"]
    assert not any("skipped" in line or "not written" in line for line in lines)
    # Asked for by name, a scene not written yet is a finding.
    assert main(["video", "check", str(project), "--scene", "s2-voisins"]) == 1
    assert capsys.readouterr().err.splitlines() == ["s2-voisins: scenes_c.py not written yet"]
    assert main(["video", "check", str(project), "--scene", "s9"]) == 1
    assert capsys.readouterr().err.splitlines() == ["no scene 's9' in video.yaml"]


def test_a_syntax_error_in_one_file_leaves_the_others_checked(tmp_path, capsys):
    project = _authors(tmp_path)
    (project / "scenes_b.py").write_text("class Morph(:\n", encoding="utf-8")
    assert check(project) == 1
    out = capsys.readouterr()
    assert "scenes_b.py:1" in out.err
    assert [line.split()[0] for line in out.out.splitlines()].count("s1-intro") == 1


def test_check_reads_each_scene_from_its_own_file(tmp_path, capsys):
    """Scenes in several files (``file`` in video.yaml): each class is looked for in its
    scene's file, and a missing class or file is named with that file."""
    shutil.copy(FIXTURES / "slides.py", tmp_path / "scenes.py")
    shutil.copy(FIXTURES / "animated.py", tmp_path / "scenes_b.py")
    (tmp_path / "video.yaml").write_text(
        "title: T\nscenes:\n"
        "  - id: s1\n    cls: Intro\n    narration: Un.\n"
        "  - id: s2\n    cls: Morph\n    narration: Un.\n    file: scenes_b.py\n",
        encoding="utf-8",
    )
    assert check(tmp_path) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].split() == ["s1", "Intro", "3", "static"]
    assert lines[2].split() == ["s2", "Morph", "2", "transform"]
    # Intro is in scenes.py, not in scenes_b.py: the message names the scene's file.
    yaml = (tmp_path / "video.yaml").read_text(encoding="utf-8")
    (tmp_path / "video.yaml").write_text(yaml.replace("cls: Morph", "cls: Intro"), encoding="utf-8")
    assert check(tmp_path) == 0
    assert capsys.readouterr().out.splitlines()[0] == "s2: Intro not defined in scenes_b.py yet"
    (tmp_path / "scenes_b.py").unlink()
    assert check(tmp_path) == 0
    assert capsys.readouterr().out.splitlines()[0] == "s2: scenes_b.py not written yet"


def test_check_reports_a_syntax_error(tmp_path, capsys):
    project = _project(tmp_path, "slides.py", ["Intro"])
    (project / "scenes.py").write_text("class Intro(:\n", encoding="utf-8")
    assert check(project) == 1
    assert "scenes.py:1" in capsys.readouterr().err


@pytest.mark.parametrize("line", [
    "from forge.video.kit import *",
    "from forge.video import kit as k",
    "import forge.video.kit",
])
def test_analyse_kit_imports(line):
    use = {
        "from forge.video.kit import *": "FitLine([1], [2])",
        "from forge.video import kit as k": "k.regression.FitLine([1], [2])",
        "import forge.video.kit": "forge.video.kit.regression.FitLine([1], [2])",
    }[line]
    source = f"{line}\nclass A(Lesson):\n    def construct(self):\n        {use}\n"
    assert analyse(source, kit_names={"FitLine"})["A"].features == {"kit"}


def test_a_helper_reached_twice_counts_once():
    """A calls ``shared`` directly and through ``via``: its play counts once.

    The order helpers are visited in follows set order, so try many names.
    """
    for k in range(30):
        source = (
            f"def shared{k}(scene):\n    scene.play(FadeIn(Square()))\n"
            f"def via{k}(scene):\n    shared{k}(scene)\n"
            f"class A(Lesson):\n    def construct(self):\n"
            f"        shared{k}(self)\n        via{k}(self)\n"
        )
        assert analyse(source)["A"].plays == 1, k


_COMMON = (
    "from manim import *\n"
    "from forge.video.kit.classif import TwoDensities\n"
    "from other import far\n"
    "def densities(name):\n    return TwoDensities(0, 1, 2, 1)\n"
    "def _built(x):\n    return TwoDensities(x, 1, 2, 1)\n"
    "def via(x):\n    return _built(x)\n"
    "def title(t):\n    return Text(t)\n"
    "def two_levels():\n    return far()\n"
    "class Chart(VGroup):\n"
    "    def slide(self):\n        return self.dots.animate.shift(RIGHT)\n"
)


@pytest.mark.parametrize("line, use, features", [
    ("from common import *", "densities('taille')", {"kit"}),
    ("from common import *", "via(1)", {"kit"}),  # a helper of the module's own, followed
    ("from common import *", "Chart().slide()", {"animate"}),
    ("from common import *", "TwoDensities(0, 1, 2, 1)", {"kit"}),  # re-exported by the star
    ("from common import *", "title('x')", set()),
    ("from common import densities as d", "d('taille')", {"kit"}),
    ("from common import TwoDensities", "TwoDensities(0, 1, 2, 1)", {"kit"}),
    ("import common", "common.densities('taille')", {"kit"}),
    ("import common as c", "c.densities('taille')", {"kit"}),
    # One level only: what other.far does is not looked at.
    ("from common import *", "two_levels()", set()),
])
def test_analyse_follows_calls_into_the_project_s_shared_modules(line, use, features):
    source = f"{line}\nclass A(Lesson):\n    def construct(self):\n        self.add({use})\n"
    modules = {"common": _COMMON, "other": "def far():\n    return Square().animate.shift(UP)\n"}
    assert analyse(source, modules=modules)["A"].features == features
    assert analyse(source)["A"].features <= {"kit"}  # without the modules: unseen


def test_a_block_the_shared_module_imports_counts_in_a_scene_file_s_own_helper():
    """The block comes through ``from common import *`` alone, into a helper of the scene file."""
    source = ("from common import *\n"
              "def pair():\n    return VGroup(TwoDensities(0, 1, 2, 1), Text('x'))\n"
              "class A(Lesson):\n    def construct(self):\n        self.add(pair())\n")
    assert analyse(source, modules={"common": _COMMON})["A"].features == {"kit"}


def test_check_sees_the_blocks_built_by_the_shared_module(tmp_path, capsys):
    (tmp_path / "common.py").write_text(_COMMON, encoding="utf-8")
    (tmp_path / "scenes.py").write_text(
        "from common import *\nclass A(Lesson):\n    def construct(self):\n"
        "        self.beat(1, FadeIn(densities('taille')))\n", encoding="utf-8")
    (tmp_path / "video.yaml").write_text(
        "title: T\nscenes:\n  - id: s1\n    cls: A\n    narration: Un.\n", encoding="utf-8")
    assert check(tmp_path) == 0
    assert capsys.readouterr().out.splitlines()[1].split() == ["s1", "A", "1", "kit"]


def test_a_play_override_is_not_a_play():
    """The old template's Lesson wraps play(); its super().play() is not a scene's play."""
    source = (
        "class Lesson(NarratedScene):\n"
        "    def play(self, *args, **kwargs):\n"
        "        super().play(*args, **kwargs)\n"
        "        self.check_layout()\n"
        "class A(Lesson):\n    def construct(self):\n        self.play(Write(t))\n"
    )
    assert analyse(source)["A"].plays == 1
