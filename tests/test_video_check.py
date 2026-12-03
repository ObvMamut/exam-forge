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


def test_check_reports_a_class_missing_from_scenes_py(tmp_path, capsys):
    project = _project(tmp_path, "slides.py", ["Intro", "Outro"])
    assert check(project) == 1
    out = capsys.readouterr()
    assert "Outro" in out.err and "not defined in scenes.py" in out.err


def test_check_without_scenes_py_says_so_in_one_line(tmp_path, capsys):
    project = _project(tmp_path, "slides.py", ["Intro"])
    (project / "scenes.py").unlink()
    assert main(["video", "check", str(project)]) == 1
    err = capsys.readouterr().err
    assert err.splitlines() == [f"no scenes.py in {project}: write the scenes before checking them"]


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
    assert check(tmp_path) == 1
    assert capsys.readouterr().err.splitlines() == ["Intro not defined in scenes_b.py"]
    (tmp_path / "scenes_b.py").unlink()
    assert check(tmp_path) == 1
    assert capsys.readouterr().err.splitlines() == [
        f"no scenes_b.py in {tmp_path}: write the scenes before checking them"]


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
