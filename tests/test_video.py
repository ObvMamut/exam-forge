"""Tests for the narrated video pipeline.

Slow tests need manim, piper and dvisvgm; they are skipped by default and run
with ``uv run pytest -m slow`` (or ``-m "slow or not slow"`` for everything).
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from forge.video.pipeline import split_sentences, srt_cues
from forge.video.setup import DEFAULT_VOICE, voice_paths

_HAVE_STACK = (
    importlib.util.find_spec("manim") is not None
    and importlib.util.find_spec("piper") is not None
    and shutil.which("dvisvgm") is not None
    and shutil.which("ffmpeg") is not None
)
_HAVE_VOICE = all(p.exists() for p in voice_paths(DEFAULT_VOICE))
needs_stack = pytest.mark.skipif(
    not (_HAVE_STACK and _HAVE_VOICE),
    reason="needs manim, piper, dvisvgm, ffmpeg and the voice (run forge setup-video)",
)


def test_split_sentences_french():
    out = split_sentences("Bonjour. On pose x = 1,5 ! Ensuite ?")
    assert out == ["Bonjour.", "On pose x = 1,5 !", "Ensuite ?"]


def test_srt_cues_timing():
    srt = srt_cues([("Un. Deux.", 2.0), ("Trois.", 3.0)])
    blocks = [b.splitlines() for b in srt.strip().split("\n\n")]
    assert [b[0] for b in blocks] == ["1", "2", "3"]
    spans = [b[1].split(" --> ") for b in blocks]
    assert spans[0][0] == "00:00:00,000"
    assert spans[-1][1] == "00:00:05,000"
    flat = [t for s in spans for t in s]
    assert flat == sorted(flat)
    assert spans[0][1] == spans[1][0]  # contiguous within a scene
    assert spans[1][1] == "00:00:02,000"


def _duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout
    return float(out.strip())


def _write_project(d: Path, scenes: list[tuple[str, str]]) -> None:
    (d / "video.yaml").write_text(
        "title: Test\nquality: l\nscenes:\n"
        + "".join(
            f"  - id: {i}\n    cls: {c}\n    narration: \"{n}\"\n"
            for (i, n), c in zip(scenes, ["S1", "S2"][: len(scenes)])
        ),
        encoding="utf-8",
    )
    (d / "scenes.py").write_text(
        textwrap.dedent(
            """
            from manim import *
            from forge.video.scene_base import NarratedScene

            class S1(NarratedScene):
                def construct(self):
                    c = Circle()
                    self.play(Create(c), run_time=1)
                    self.finish()

            class S2(NarratedScene):
                def construct(self):
                    s = Square()
                    self.play(Create(s), run_time=1)
                    self.finish()
            """
        ),
        encoding="utf-8",
    )


@pytest.mark.slow
@needs_stack
def test_scene_padded_to_audio(tmp_path):
    from forge.video import pipeline
    from forge.video.spec import SceneTiming, SentenceTiming, Timings, write_timings

    _write_project(tmp_path, [("a", "Bonjour tout le monde.")])
    (tmp_path / "audio").mkdir()
    (tmp_path / "render").mkdir()
    # 3 s of audio against a ~1 s animation.
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
         "sine=frequency=440:duration=3", str(tmp_path / "audio" / "a.wav")],
        check=True,
    )
    # Render with a deliberately short budget so the video is shorter than audio.
    timing = SceneTiming(duration=1.0, sentences=[
        SentenceTiming(text="Bonjour tout le monde.", start=0.0, end=1.0),
    ])
    write_timings(tmp_path, Timings(scenes={"a": timing}))
    spec = pipeline.load_spec(tmp_path)
    pipeline.render_scene(tmp_path, spec, spec.scenes[0], timing)
    assert _duration(tmp_path / "render" / "a.mp4") < 2.0
    pipeline.assemble(tmp_path)
    assert _duration(tmp_path / "lecture.mp4") == pytest.approx(3.0, abs=0.15)
    assert "--> 00:00:03,000" in (tmp_path / "lecture.srt").read_text()


@pytest.mark.slow
@needs_stack
def test_two_second_scene_end_to_end(tmp_path):
    from forge.cli import main

    _write_project(tmp_path, [("a", "Bonjour tout le monde.")])
    assert main(["video", "build", str(tmp_path)]) == 0
    assert (tmp_path / "audio" / "a.wav").exists()
    assert (tmp_path / "frames" / "a.png").exists()
    assert (tmp_path / "lecture.srt").exists()
    durations = json.loads((tmp_path / "durations.json").read_text())
    assert _duration(tmp_path / "lecture.mp4") == pytest.approx(
        durations["a"], abs=0.3
    )
    # Idempotent: a second build leaves outputs untouched.
    before = (tmp_path / "lecture.mp4").stat().st_mtime_ns
    assert main(["video", "build", str(tmp_path)]) == 0
    assert (tmp_path / "lecture.mp4").stat().st_mtime_ns == before


def test_voice_url():
    from forge.video.setup import voice_url

    assert voice_url("fr_FR-siwis-medium", ".onnx.json") == (
        "https://huggingface.co/rhasspy/piper-voices/resolve/main"
        "/fr/fr_FR/siwis/medium/fr_FR-siwis-medium.onnx.json"
    )


def test_tts_names_the_voice_to_fetch(monkeypatch, tmp_path, capsys):
    """A missing voice tells the exact setup command, voice included."""
    import forge.video.tts as tts_module
    from forge.video import pipeline

    monkeypatch.setattr(tts_module, "voice_paths", lambda name: (tmp_path / "v.onnx", tmp_path / "v.onnx.json"))
    (tmp_path / "video.yaml").write_text("title: T\nvoice: en_US-lessac-medium\nscenes: []\n", encoding="utf-8")
    assert pipeline.tts(tmp_path) == 1
    assert "run `forge setup-video --voice en_US-lessac-medium`" in capsys.readouterr().err


def test_setup_video_reports_missing_dvisvgm(monkeypatch, tmp_path, capsys):
    from forge.video import setup

    monkeypatch.setattr(
        setup.shutil, "which", lambda t: None if t == "dvisvgm" else f"/bin/{t}"
    )
    monkeypatch.setattr(setup, "_import_check", lambda module: None)
    monkeypatch.setattr(setup, "voice_dir", lambda: tmp_path)
    monkeypatch.setattr(setup, "_download", lambda url, dest: dest.write_text("x"))
    assert setup.setup_video() == 1
    out = capsys.readouterr().out
    assert "install dvisvgm with your TeX distribution (TeX Live: tlmgr install dvisvgm)" in out
    assert "xbps" not in out and "sudo" not in out
    assert (tmp_path / "fr_FR-siwis-medium.onnx").exists()


def test_setup_video_hint_for_python_modules_matches_the_readme(monkeypatch, tmp_path, capsys):
    from forge.video import setup

    def no_module(module):
        raise ImportError(f"No module named {module!r}")

    monkeypatch.setattr(setup.shutil, "which", lambda t: f"/bin/{t}")
    monkeypatch.setattr(setup, "_import_check", no_module)
    monkeypatch.setattr(setup, "voice_dir", lambda: tmp_path)
    monkeypatch.setattr(setup, "_download", lambda url, dest: dest.write_text("x"))
    assert setup.setup_video() == 1
    out = capsys.readouterr().out
    hint = "uv tool install --force 'exam-forge[video] @ git+https://github.com/ObvMamut/exam-forge'"
    assert hint in out and "uv sync" not in out
    readme = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
    assert hint in readme


@pytest.mark.slow
@needs_stack
def test_build_with_relative_project_dir(tmp_path, monkeypatch):
    from forge.cli import main

    proj = tmp_path / "exams" / "v1"
    proj.mkdir(parents=True)
    _write_project(proj, [("a", "Bonjour tout le monde.")])
    monkeypatch.chdir(tmp_path)
    assert main(["video", "build", "exams/v1"]) == 0
    assert (proj / "lecture.mp4").exists()
    assert not (proj / "exams").exists()


def test_tts_passes_length_scale(monkeypatch, tmp_path):
    """``length_scale`` in video.yaml reaches piper; absent, piper's default is kept."""
    import types
    import wave

    import forge.video.tts as tts_module
    from forge.video import pipeline

    seen = []

    class FakeConfig:
        def __init__(self, length_scale=None):
            self.length_scale = length_scale

    class FakeVoice:
        @classmethod
        def load(cls, *args, **kwargs):
            return cls()

        def synthesize_wav(self, text, out, syn_config=None):
            seen.append(syn_config.length_scale)
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(1000)
            out.writeframes(b"\0\0" * 500)

    monkeypatch.setitem(
        sys.modules, "piper",
        types.SimpleNamespace(PiperVoice=FakeVoice, SynthesisConfig=FakeConfig),
    )
    voice = (tmp_path / "v.onnx", tmp_path / "v.onnx.json")
    for p in voice:
        p.write_text("x")
    monkeypatch.setattr(tts_module, "voice_paths", lambda name: voice)

    for yaml_extra, expected in (("length_scale: 1.3\n", 1.3), ("", None)):
        proj = tmp_path / f"p{len(seen)}"
        proj.mkdir()
        (proj / "video.yaml").write_text(
            "title: T\n" + yaml_extra
            + "scenes:\n  - id: a\n    cls: S1\n    narration: Bonjour.\n",
            encoding="utf-8",
        )
        assert pipeline.tts(proj) == 0
        assert seen[-1] == expected
        with wave.open(str(proj / "audio" / "a.wav")) as w:
            assert w.getnframes() == 500


def test_length_scale_converts_to_speed():
    from forge.video.spec import VideoSpec

    spec = VideoSpec.model_validate({"title": "T", "length_scale": 1.25})
    assert spec.speed == pytest.approx(0.8)


def test_speed_and_length_scale_together_is_an_error():
    from pydantic import ValidationError

    from forge.video.spec import VideoSpec

    with pytest.raises(ValidationError, match="not both"):
        VideoSpec.model_validate({"title": "T", "speed": 1.0, "length_scale": 1.25})


def test_old_video_yaml_loads(tmp_path):
    from forge.video.spec import load_spec

    (tmp_path / "video.yaml").write_text(
        "title: T\nvoice: en_US-lessac-medium\nlength_scale: 1.25\n"
        "scenes:\n  - id: a\n    cls: S1\n    narration: Bonjour.\n",
        encoding="utf-8",
    )
    spec = load_spec(tmp_path)
    assert spec.engine == "piper"
    assert spec.speed == pytest.approx(0.8)
    assert spec.voice == "en_US-lessac-medium"
    assert spec.scenes[0].chapter is None
    assert (spec.seed, spec.pause_sentence, spec.pause_scene, spec.qc_max_wer) == (
        1234, 0.4, 1.0, 0.2,
    )
    assert spec.pronunciation == {}


def test_timings_round_trip(tmp_path):
    from forge.video.spec import (
        SceneTiming, SentenceTiming, Timings, read_timings, write_timings,
    )

    timings = Timings(scenes={
        "a": SceneTiming(duration=3.5, sentences=[
            SentenceTiming(text="Bonjour.", start=0.0, end=1.2),
            SentenceTiming(text="Merci.", start=1.6, end=2.5),
        ]),
    })
    write_timings(tmp_path, timings)
    assert json.loads((tmp_path / "timings.json").read_text()) == {
        "scenes": {"a": {"duration": 3.5, "sentences": [
            {"text": "Bonjour.", "start": 0.0, "end": 1.2},
            {"text": "Merci.", "start": 1.6, "end": 2.5},
        ]}},
    }
    assert read_timings(tmp_path) == timings


def test_read_timings_missing_names_the_tts_step(tmp_path):
    from forge.video.spec import read_timings

    with pytest.raises(SystemExit, match="forge video tts"):
        read_timings(tmp_path)


def test_unchanged_timings_keep_the_file_mtime(tmp_path):
    import os

    from forge.video.spec import SceneTiming, Timings, write_timings

    timings = Timings(scenes={"a": SceneTiming(duration=1.0, sentences=[])})
    write_timings(tmp_path, timings)
    path = tmp_path / "timings.json"
    os.utime(path, ns=(1_000_000_000, 1_000_000_000))
    write_timings(tmp_path, timings)
    assert path.stat().st_mtime_ns == 1_000_000_000
    write_timings(tmp_path, Timings(scenes={"a": SceneTiming(duration=2.0, sentences=[])}))
    assert path.stat().st_mtime_ns != 1_000_000_000
