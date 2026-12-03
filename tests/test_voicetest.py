"""Tests for ``forge video voice-test``, with the fake engine and the fake transcriber."""

from __future__ import annotations

import json
import re
import shutil
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

from forge.video.assemble import _loudness
from forge.video.voicetest import TEXTS, voice_test

FIXTURES = Path(__file__).parent / "fixtures"
pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="needs ffmpeg and ffprobe",
)
SECTIONS = ["S1", "S2", "S3", "S4", "S5", "P1"]


def _register(monkeypatch, tmp_path: Path, *engines: str) -> None:
    """The fake engine under each name, and the fake transcriber."""
    fake = f"{sys.executable}:{FIXTURES / 'fake_engine.py'}"
    entries = [f"{name}={fake}" for name in engines]
    entries.append(f"whisper={sys.executable}:{FIXTURES / 'fake_transcriber.py'}")
    monkeypatch.setenv("FORGE_TTS_ENGINE_PATH", ",".join(entries))
    monkeypatch.setenv("FORGE_TTS_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("FAKE_ENGINE_LOG", str(tmp_path / "engine.log"))
    monkeypatch.delenv("FAKE_HEARD", raising=False)
    monkeypatch.delenv("FAKE_ENGINE_FAIL", raising=False)


def _players(page: str) -> dict[str, list[tuple[str, str]]]:
    """Per section, the (letter, clip) of each player, in page order."""
    found = {}
    for section in re.findall(r"<section>.*?</section>", page, re.S):
        name = re.search(r"<h2>(.*?)</h2>", section).group(1)
        found[name] = re.findall(
            r'<span class="lt">(\w+)</span><audio controls preload="none" src="clips/([0-9a-f]+\.wav)">',
            section,
        )
    return found


def _pitch(clip: Path) -> float:
    """The fake engine's tone frequency: zero crossings over the time the tone sounds
    (the paragraph has silences between its sentences)."""
    with wave.open(str(clip), "rb") as w:
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(float)
        rate = w.getframerate()
    sounding = np.count_nonzero(np.abs(x) > 50) / rate
    return np.count_nonzero(np.diff(np.signbit(x))) / 2 / sounding


VOICE_PITCH = {"v": 330, "vw": 440, "vwx": 550, "quiet": 770}  # the fake engine's tones


@pytest.fixture(scope="module")
def four(tmp_path_factory):
    """One run in French: the fake engine with four voices, each with its own pitch. The
    files ffmpeg writes are logged, in order, in ``writes.log`` next to the output."""
    from forge.video import voicetest

    tmp_path = tmp_path_factory.mktemp("voice-test")
    writes = tmp_path / "writes.log"

    def logged(*args):
        with writes.open("a", encoding="utf-8") as f:
            f.write(args[-1] + "\n")
        ffmpeg(*args)

    ffmpeg = voicetest._ffmpeg
    with pytest.MonkeyPatch.context() as monkeypatch:
        _register(monkeypatch, tmp_path, "fake")
        monkeypatch.setattr(voicetest, "_ffmpeg", logged)
        out = tmp_path / "out"
        assert voice_test(out, ["fake"], list(VOICE_PITCH), "fr") == 0
    return out


def test_the_page_has_every_clip_once_and_one_letter_per_candidate(four):
    page = (four / "index.html").read_text(encoding="utf-8")
    players = _players(page)
    assert list(players) == SECTIONS
    for section in SECTIONS:
        assert sorted(letter for letter, _ in players[section]) == ["A", "B", "C", "D"]
    clips = [clip for section in SECTIONS for _, clip in players[section]]
    assert len(set(clips)) == 24
    assert sorted(p.name for p in (four / "clips").iterdir()) == sorted(clips)
    # The texts are on the page, the paragraph as one.
    assert "Exactement." in page
    assert "Imaginons un médecin" in page and "classifieur de Bayes." in page
    # Nothing outside the folder, and no key.
    assert "http" not in page.lower()
    for word in ("fake", "quiet", "vwx", "engine.log"):
        assert word not in page


def test_the_clips_are_written_in_page_order(four):
    # So their times and inode numbers give nothing away that the page does not show.
    players = _players((four / "index.html").read_text(encoding="utf-8"))
    page_order = [clip for section in SECTIONS for _, clip in players[section]]
    written = (four.parent / "writes.log").read_text(encoding="utf-8").splitlines()
    clips = [Path(w).name for w in written if Path(w).parent == four / "clips"]
    assert clips == page_order


def test_a_letter_is_the_same_candidate_in_every_section(four):
    key = json.loads((four / "key.json").read_text(encoding="utf-8"))
    assert list(key) == ["A", "B", "C", "D"]
    assert sorted(v["voice"] for v in key.values()) == sorted(VOICE_PITCH)
    players = _players((four / "index.html").read_text(encoding="utf-8"))
    for section in SECTIONS:
        for letter, clip in players[section]:
            expected = VOICE_PITCH[key[letter]["voice"]]
            assert _pitch(four / "clips" / clip) == pytest.approx(expected, rel=0.03), (
                section, letter,
            )
    for entry in key.values():
        assert entry["engine"] == "fake"
        assert entry["code_licence"] == entry["weights_licence"] == "unknown"
        assert entry["passed"] == entry["sentences"] == 10
        assert entry["retries"] == 0 and entry["never_passed"] == []
        assert entry["voice_licence"] is None and entry["voice_credit"] is None
        assert entry["words_per_minute_p1"] > 0


def test_the_clips_of_a_section_are_at_one_loudness(four):
    players = _players((four / "index.html").read_text(encoding="utf-8"))
    for section in ("S1", "P1"):
        levels = [float(_loudness(four / "clips" / clip)["input_i"]) for _, clip in players[section]]
        assert max(levels) - min(levels) < 0.5, (section, levels)
        assert max(levels) <= -15.0


def test_the_report_lists_each_candidate_without_letters(four):
    report = (four / "REPORT.md").read_text(encoding="utf-8")
    for voice in VOICE_PITCH:
        assert f"| fake | {voice} | 10/10 | 0 | - |" in report
    assert "does not use the letters" in report
    assert not re.search(r"\|\s*[A-D]\s*\|", report)


def test_a_new_run_replaces_its_own_clips_only(monkeypatch, tmp_path):
    _register(monkeypatch, tmp_path, "fake")
    clips = tmp_path / "out" / "clips"
    clips.mkdir(parents=True)
    (clips / "0123456789ab.wav").write_bytes(b"an earlier run's clip")
    (clips / "notes.txt").write_text("mine", encoding="utf-8")
    (clips / "intro.wav").write_bytes(b"mine too")
    assert voice_test(tmp_path / "out", ["fake"], ["a"], "fr") == 0
    names = {p.name for p in clips.iterdir()}
    assert {"notes.txt", "intro.wav"} <= names and "0123456789ab.wav" not in names
    assert len(names) == 2 + len(SECTIONS)


def test_failed_sentences_are_retried_and_reported(monkeypatch, tmp_path):
    _register(monkeypatch, tmp_path, "fake")
    monkeypatch.setenv("FAKE_HEARD", json.dumps({
        "Exactement.": {"1234": "Rien."},  # passes on the second try
        "Passons à la suite.": {str(s): "Passons à la cuite." for s in (1234, 1235, 1236)},
    }))
    out = tmp_path / "out"
    assert voice_test(out, ["fake"], ["a"], "fr") == 0
    (entry,) = json.loads((out / "key.json").read_text(encoding="utf-8")).values()
    assert (entry["passed"], entry["retries"], entry["never_passed"]) == (9, 3, ["S5"])
    report = (out / "REPORT.md").read_text(encoding="utf-8")
    assert "| fake | a | 9/10 | 3 | S5 |" in report
    assert '- fake / a, S4 (seed 1234): ' in report
    assert '- fake / a, S5 (seed 1236): ' in report and 'heard "Passons à la cuite."' in report
    seeds = [j["seed"] for j in map(json.loads, (tmp_path / "engine.log").read_text().splitlines())]
    assert seeds == [1234] * 10 + [1235, 1235, 1236]


def test_english_texts_and_two_engines_from_the_command_line(monkeypatch, tmp_path, capsys):
    from forge.cli import main

    _register(monkeypatch, tmp_path, "fake", "fake2")
    out = tmp_path / "out"
    assert main(["video", "voice-test", str(out), "--engines", "fake,fake2", "--voices", "a",
                 "--lang", "en"]) == 0
    page = (out / "index.html").read_text(encoding="utf-8")
    assert '<html lang="en">' in page and "the whole idea of the Bayes classifier." in page
    assert all(len(players) == 2 for players in _players(page).values())
    key = json.loads((out / "key.json").read_text(encoding="utf-8"))
    assert sorted((v["engine"], v["voice"]) for v in key.values()) == [("fake", "a"), ("fake2", "a")]
    jobs = [json.loads(x) for x in (tmp_path / "engine.log").read_text().splitlines()]
    assert {j["lang"] for j in jobs} == {"en"} and len(jobs) == 20
    assert "index.html" in capsys.readouterr().out


def test_steps_apply_to_the_engines_that_have_a_step_count(monkeypatch, tmp_path, capsys):
    from forge.cli import main
    from forge.video.voicetest import _candidates

    # The fake engine as omnivoice keeps omnivoice's step count; as fake it has none.
    _register(monkeypatch, tmp_path, "omnivoice", "fake")
    out = tmp_path / "out"
    assert main(["video", "voice-test", str(out), "--engines", "omnivoice,fake", "--voices", "a",
                 "--steps", "32"]) == 0
    assert ("voice-test: fake has no step count: --steps 32 applies to omnivoice only"
            in capsys.readouterr().err.splitlines())
    jobs = [json.loads(x) for x in (tmp_path / "engine.log").read_text().splitlines()]
    assert sorted(str(j.get("num_step")) for j in jobs) == ["32"] * 10 + ["None"] * 10
    key = json.loads((out / "key.json").read_text(encoding="utf-8"))
    assert sorted((v["engine"], v["steps"]) for v in key.values()) == [
        ("fake", None), ("omnivoice", 32)]
    report = (out / "REPORT.md").read_text(encoding="utf-8")
    assert "| omnivoice, 32 steps | a | 10/10 |" in report and "| fake | a | 10/10 |" in report
    # Without --steps the worker is given none and reads at its engine's default.
    found = _candidates(["omnivoice", "fake"], ["a"], "fr", tmp_path / "work")
    assert [(c.engine, c.steps, c.read_at()) for c in found] == [
        ("omnivoice", None, 16), ("fake", None, None)]
    # Out of range, the command line refuses it.
    with pytest.raises(SystemExit):
        main(["video", "voice-test", str(out), "--steps", "65"])
    assert "an integer from 4 to 64" in capsys.readouterr().err


def test_the_test_texts_have_the_same_shape_in_every_language():
    shapes = {
        lang: {k: (len(v) if isinstance(v, list) else 1) for k, v in texts.items()}
        for lang, texts in TEXTS.items()
    }
    assert shapes == {lang: {"S1": 1, "S2": 1, "S3": 1, "S4": 1, "S5": 1, "P1": 5}
                      for lang in TEXTS}


def test_unknown_language_and_no_candidate(monkeypatch, tmp_path, capsys):
    _register(monkeypatch, tmp_path, "fake")
    with pytest.raises(SystemExit, match="no test texts in 'de'"):
        voice_test(tmp_path / "out", ["fake"], ["a"], "de")
    # A cloning engine's reference voice for an engine that reads named voices: nothing to test.
    assert voice_test(tmp_path / "out", ["fake"], ["cml-fr-296-m"], "fr") == 1
    err = capsys.readouterr().err
    assert "no voice for fake in 'fr'" in err and "no engine and voice to test" in err


def test_an_engine_whose_licence_is_not_accepted_is_skipped(monkeypatch, tmp_path, capsys):
    # xtts installed but its licence not accepted: its worker would refuse, so it is left
    # out with one line and the other engines' clips are made.
    _register(monkeypatch, tmp_path, "fake")
    monkeypatch.delenv("COQUI_TOS_AGREED", raising=False)
    python = tmp_path / "cache" / "xtts" / "venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.touch()
    out = tmp_path / "out"
    assert voice_test(out, ["xtts", "fake"], ["a"], "fr") == 0
    assert ("voice-test: skipping xtts: the Coqui Public Model License 1.0.0 has not been "
            "accepted (`forge setup-video --engine xtts --accept-licence`)"
            in capsys.readouterr().err.splitlines())
    key = json.loads((out / "key.json").read_text(encoding="utf-8"))
    assert [(v["engine"], v["voice"]) for v in key.values()] == [("fake", "a")]
