"""Narration synthesis: one clip per sentence, each checked against its transcript.

    audio/clips/<key>.wav   an accepted sentence clip, 48 kHz mono 16-bit
    audio/raw/<key>.wav     the engine's output; <key>.trim.wav is the finished take
                            under check (kept there when it fails)
    audio/qc.json           per clip key: the seed used, the WER, the heard text
    audio/scenes.json       per scene: the clip keys and pauses its audio holds
    audio/<id>.wav          scene audio: its clips, the pauses, the closing pause
    timings.json            sentence times per scene (``forge.video.spec.Timings``)

A clip's key hashes everything that changes its sound, so a narration edit
synthesises only the sentences it touched, and a scene's audio is rewritten only
when its clips or pauses change.
"""

from __future__ import annotations

import hashlib
import json
import re
import statistics
import sys
import wave
from dataclasses import dataclass
from pathlib import Path

from forge.video.engines import run_worker, transcribe
from forge.video.qc import check_clip, speaking_rate
from forge.video.setup import voice_paths
from forge.video.spec import (
    SceneTiming, SentenceTiming, Timings, VideoSpec, load_spec, split_sentences,
    write_timings,
)
from forge.video.util import _ffmpeg, _fresh, _partial, _write_if_changed

SAMPLE_RATE = 48_000
TRIES = 3  # the spec's seed, then seed + 1 and seed + 2

# Trim leading silence below -45 dB but keep 30 ms of it, so a quiet first
# consonant is not cut; the chain reverses the clip to trim its tail the same way.
_TRIM = "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.03"
_FADE = "afade=t=in:d=0.01"


@dataclass(frozen=True)
class _Sentence:
    scene: str
    number: int  # 1-based, within its scene
    text: str  # as written: subtitles and timings
    spoken: str  # as sent to the engine
    key: str


def spoken_text(sentence: str, pronunciation: dict[str, str]) -> str:
    """``sentence`` with each pronunciation key replaced by its value.

    Keys match whole words, case-sensitively, longest first; a replacement is never
    replaced again.
    """
    if not pronunciation:
        return sentence
    keys = sorted(pronunciation, key=lambda k: (-len(k), k))
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, keys)) + r")(?!\w)")
    return pattern.sub(lambda m: pronunciation[m.group(0)], sentence)


def clip_key(spec: VideoSpec, spoken: str) -> str:
    raw = f"{spec.engine}|{spec.voice}|{spec.seed}|{spec.speed}|{spoken}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def finish_clip(raw: Path, out: Path) -> None:
    """Trim the silence at both ends, fade 10 ms in and out, make it 48 kHz mono 16-bit."""
    _ffmpeg(
        "-i", str(raw),
        "-af", f"aresample={SAMPLE_RATE},{_TRIM},{_FADE},areverse,{_TRIM},{_FADE},areverse",
        "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", str(out),
    )


def _frames(wav: Path) -> int:
    with wave.open(str(wav), "rb") as w:
        return w.getnframes()


def _worker_voice(spec: VideoSpec) -> str | None:
    """What the engine's ``--voice`` gets; None, after saying why, when it is missing."""
    if spec.engine != "piper":
        return spec.voice
    onnx, config = voice_paths(spec.voice)
    if not (onnx.exists() and config.exists()):
        print(
            f"voice {spec.voice} not found: run `forge setup-video --voice {spec.voice}`",
            file=sys.stderr,
        )
        return None
    return str(onnx)


_LANGUAGE = re.compile(r"([a-z]{2,3})(?:[_-]|$)")


def _language(voice: str) -> str:
    """The narration's language, from the voice name (``fr_FR-siwis-medium``: fr)."""
    match = _LANGUAGE.match(voice)
    if not match:
        raise SystemExit(
            f"cannot tell the narration language from the voice name {voice!r} "
            "(expected e.g. fr_FR-siwis-medium); the transcript check needs it, "
            "or skip the check with --no-qc"
        )
    return match.group(1)


class _Clips:
    """Synthesis of the missing clips into ``audio/clips``, with the transcript check."""

    def __init__(self, spec: VideoSpec, voice: str, audio: Path):
        self.spec, self.voice = spec, voice
        self.clips, self.raw = audio / "clips", audio / "raw"
        self.clips.mkdir(parents=True, exist_ok=True)
        self.raw.mkdir(exist_ok=True)

    def path(self, key: str) -> Path:
        return self.clips / f"{key}.wav"

    def take(self, key: str) -> Path:
        return self.raw / f"{key}.trim.wav"

    def make(self, todo: list[_Sentence], seed: int) -> None:
        """Synthesise ``todo`` with ``seed`` (one worker call) and finish each take."""
        print(f"tts: synthesising {len(todo)} clip(s) with {self.spec.engine} (seed {seed})")
        run_worker(self.spec.engine, self.voice, self.spec.seed, self.spec.speed, [
            {"text": s.spoken, "out": str(self.raw / f"{s.key}.wav"), "seed": seed}
            for s in todo
        ])
        for s in todo:
            finish_clip(self.raw / f"{s.key}.wav", self.take(s.key))

    def accept(self, s: _Sentence) -> None:
        self.take(s.key).replace(self.path(s.key))
        (self.raw / f"{s.key}.wav").unlink()

    def checked(
        self, todo: list[_Sentence], cached: list[_Sentence], records: dict
    ) -> dict[str, tuple[str, str]]:
        """Make ``todo`` and check every take, retrying failures with the next seeds.

        Accepted clips go to the cache and into ``records``; returns, per clip key
        that failed all tries, the last heard text and the reason.
        """
        lang = _language(self.spec.voice)
        self.make(todo, self.spec.seed)

        def rate(s: _Sentence, wav: Path) -> float:
            return speaking_rate(s.spoken, _frames(wav) / SAMPLE_RATE, lang)

        # The median speaking rate over the project's clips, first takes included.
        rates = [rate(s, self.path(s.key)) for s in cached] + [rate(s, self.take(s.key)) for s in todo]
        positive = [r for r in rates if r > 0]
        median_rate = statistics.median(positive) if positive else 0.0
        failed: dict[str, tuple[str, str]] = {}
        for attempt in range(TRIES):
            seed = self.spec.seed + attempt
            if attempt:
                print(f"tts: {len(todo)} clip(s) failed the transcript check: retrying")
                self.make(todo, seed)
            print(f"tts: checking {len(todo)} clip(s)")
            heard = transcribe(lang, [self.take(s.key) for s in todo])
            failed = {}
            for s, text in zip(todo, heard):
                error, reason = check_clip(
                    [s.text, s.spoken], text, lang, max_wer=self.spec.qc_max_wer,
                    rate=rate(s, self.take(s.key)), median_rate=median_rate,
                )
                if reason is None:
                    self.accept(s)
                    records[s.key] = {"seed": seed, "wer": round(error, 3), "heard": text}
                else:
                    failed[s.key] = (text, reason)
            todo = [s for s in todo if s.key in failed]
            if not todo:
                break
        return failed


def _scene_audio(out: Path, clips: list[Path], gap: int, tail: int) -> None:
    """Join ``clips`` with ``gap`` frames of silence between them and ``tail`` after."""
    tmp = _partial(out)
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        for i, clip in enumerate(clips):
            if i:
                w.writeframes(b"\0\0" * gap)
            with wave.open(str(clip), "rb") as c:
                w.writeframes(c.readframes(c.getnframes()))
        w.writeframes(b"\0\0" * tail)
    tmp.replace(out)


def tts(project: Path, qc: bool = True) -> int:
    project = project.resolve()
    spec = load_spec(project)
    voice = _worker_voice(spec)
    if voice is None:
        return 1
    sentences = []
    for scene in spec.scenes:
        for number, text in enumerate(split_sentences(scene.narration), 1):
            spoken = spoken_text(text, spec.pronunciation)
            sentences.append(_Sentence(scene.id, number, text, spoken, clip_key(spec, spoken)))
    audio = project / "audio"
    clips = _Clips(spec, voice, audio)
    unique = list({s.key: s for s in sentences}.values())
    todo = [s for s in unique if not clips.path(s.key).exists()]
    if not qc:
        print("tts: --no-qc: new clips are not checked against their transcript", file=sys.stderr)
        if todo:
            clips.make(todo, spec.seed)
            for s in todo:
                clips.accept(s)
    elif todo:
        records_path = audio / "qc.json"
        records = json.loads(records_path.read_text(encoding="utf-8")) if records_path.exists() else {}
        cached = [s for s in unique if clips.path(s.key).exists()]
        failed = clips.checked(todo, cached, records)
        _write_if_changed(records_path, json.dumps(records, indent=2, ensure_ascii=False) + "\n")
        if failed:
            print(
                f"tts: {len(failed)} clip(s) failed the transcript check {TRIES} times and "
                f"are not cached (last takes in {clips.raw}):",
                file=sys.stderr,
            )
            for s in sentences:
                if s.key in failed:
                    heard, reason = failed[s.key]
                    print(
                        f"  scene {s.scene}, sentence {s.number}: expected \"{s.text}\" "
                        f"heard \"{heard}\" ({reason})",
                        file=sys.stderr,
                    )
            return 1
    _build_scenes(project, spec, sentences, clips)
    (project / "durations.json").unlink(missing_ok=True)
    return 0


def _build_scenes(project: Path, spec: VideoSpec, sentences: list[_Sentence], clips: _Clips) -> None:
    """Write each scene's audio when its clips or pauses changed, then ``timings.json``.

    A scene is rebuilt when its clip keys or pauses differ from ``audio/scenes.json``,
    or when one of its clips is newer than its audio (a clip made again).
    """
    audio = project / "audio"
    manifest_path = audio / "scenes.json"
    built = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    manifest = {}
    gap, tail = round(spec.pause_sentence * SAMPLE_RATE), round(spec.pause_scene * SAMPLE_RATE)
    timings = Timings()
    for scene in spec.scenes:
        mine = [s for s in sentences if s.scene == scene.id]
        entry = {
            "keys": [s.key for s in mine],
            "pause_sentence": spec.pause_sentence,
            "pause_scene": spec.pause_scene,
        }
        wav = audio / f"{scene.id}.wav"
        paths = [clips.path(s.key) for s in mine]
        if built.get(scene.id) != entry or not _fresh(wav, *paths):
            print(f"tts: {scene.id}")
            _scene_audio(wav, paths, gap, tail)
        manifest[scene.id] = entry
        position, spans = 0, []
        for s, path in zip(mine, paths):
            if spans:
                position += gap
            frames = _frames(path)
            spans.append(SentenceTiming(
                text=s.text,
                start=round(position / SAMPLE_RATE, 3),
                end=round((position + frames) / SAMPLE_RATE, 3),
            ))
            position += frames
        timings.scenes[scene.id] = SceneTiming(
            duration=round((position + tail) / SAMPLE_RATE, 3), sentences=spans,
        )
    _write_if_changed(manifest_path, json.dumps(manifest, indent=2) + "\n")
    write_timings(project, timings)
