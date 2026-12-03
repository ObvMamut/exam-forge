"""Narration synthesis: one clip per sentence, each checked against its transcript.

    audio/clips/<key>.wav   an accepted sentence clip, 48 kHz mono 16-bit
    audio/raw/<key>.wav     the engine's output; <key>.trim.wav is the finished take
                            under check (kept there when it fails)
    audio/qc.json           per clip key: the seed used, the WER, the heard text, the
                            heard words with their starts (``words``), and
                            ``accepted`` for a transcript listed in ``qc_accept``
    audio/scenes.json       per scene: the clip keys and pauses its audio holds
    audio/<id>.wav          scene audio: its clips, the pauses, the closing pause
    timings.json            sentence times per scene (``forge.video.spec.Timings``), and
                            the start of each word, from the heard words (``qc.word_times``)

A clip's key hashes everything that changes its sound (``clip_key``), so a narration
edit synthesises only the sentences it touched, and a scene's audio is rewritten only
when its clips or pauses change. A take with no sound is never cached, checked or not.
A clip checked before the heard words were kept is heard again, never made again, to
time its words.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import statistics
import sys
import wave
from dataclasses import dataclass
from pathlib import Path

from forge.video.engines import check_steps, engine_info, run_worker, transcribe
from forge.video.qc import check_clip, speaking_rate, spelt_letters, tokens, word_times
from forge.video.setup import voice_paths
from forge.video.spec import (
    SceneTiming, SentenceTiming, Timings, VideoSpec, WordTiming, load_spec, read_timings,
    split_sentences, write_timings,
)
from forge.video.util import _ffmpeg, _fresh, _partial, _write_if_changed
from forge.video.voices import voice_file

SAMPLE_RATE = 48_000
TRIES = 3  # the spec's seed, then seed + 1 and seed + 2

# Trim leading silence below -45 dB but keep 30 ms of it, so a quiet first
# consonant is not cut; the chain reverses the clip to trim its tail the same way.
_TRIM_DB = -45
_TRIM = f"silenceremove=start_periods=1:start_threshold={_TRIM_DB}dB:start_silence=0.03"
_FADE = "afade=t=in:d=0.01"
# The trim measures loudness as RMS, so a take that peaks below about -42 dBFS (a
# sine 3 dB above its RMS) is trimmed away whole, and is then silent (``_silent``).
_SILENT = f"no sound, or too quiet to use (peak below about {_TRIM_DB + 3} dBFS)"


@dataclass(frozen=True)
class _Sentence:
    scene: str
    index: int  # 0-based within its scene, as Lesson cues count
    text: str  # as written: subtitles and timings
    spoken: str  # as sent to the engine
    key: str


def spoken_text(sentence: str, pronunciation: dict[str, str]) -> str:
    """``sentence`` with each pronunciation key replaced by its value.

    Keys match whole words, case-sensitively, longest first; a replacement is never
    replaced again. A sentence keeps exactly one final stop, its own: a value that ends
    the sentence loses its trailing stops, and a key that ends the sentence with its own
    ("i.i.d." in "… sont i.i.d.") leaves that stop after its value.
    """
    if not pronunciation:
        return sentence
    keys = sorted(pronunciation, key=lambda k: (-len(k), k))
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, keys)) + r")(?!\w)")

    def spoken(m: re.Match) -> str:
        key, value, rest = m.group(0), pronunciation[m.group(0)], sentence[m.end():]
        if rest.strip(_STOPS + " \t\r\n"):  # the sentence goes on
            return value
        value = value.rstrip().rstrip(_STOPS).rstrip()
        stop = key[-1] if key[-1] in _STOPS else ""
        # The key's stop is the sentence's when nothing follows, or the first dot of "...".
        if stop and (not rest.strip() or (stop == "." and rest.startswith("."))):
            value += stop
        return value

    return pattern.sub(spoken, sentence)


_STOPS = ".!?…"


def other_steps(spec: VideoSpec) -> int | None:
    """``steps`` when it is not the engine's default step count, else None."""
    return None if spec.steps == engine_info(spec.engine).steps else spec.steps


def clip_key(spec: VideoSpec, spoken: str) -> str:
    """The cache key of a clip: the engine and its ``revision`` (what its worker makes
    of a text), a step count other than the engine's default, the voice, seed, speed,
    the language it reads in, and the spoken text. The default step count, written or
    not, leaves the key as it was before ``steps`` existed."""
    revision, lang = engine_info(spec.engine).revision, spoken_language(spec) or ""
    steps = other_steps(spec)
    engine = f"{spec.engine}|{revision}" + (f"|steps={steps}" if steps is not None else "")
    raw = f"{engine}|{spec.voice}|{spec.seed}|{spec.speed}|{lang}|{spoken}"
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


def _silent(wav: Path) -> bool:
    """Whether a finished take holds no sound: no frames (a take too quiet to use is
    trimmed away whole), or only zero samples."""
    with wave.open(str(wav), "rb") as w:
        return not any(w.readframes(w.getnframes()))


def worker_voice(engine: str, voice: str) -> str | None:
    """What ``engine``'s ``--voice`` gets for ``voice``; None, after saying why, when it
    is missing: a cloning engine gets the reference WAV, piper the voice's ``.onnx``."""
    if engine_info(engine).needs_reference:
        wav = voice_file(voice)
        if not (wav.exists() and wav.with_suffix(".txt").exists()):
            print(
                f"voice {voice} not found: run `forge setup-video --engine {engine} "
                f"--voice {voice}`",
                file=sys.stderr,
            )
            return None
        return str(wav)
    if engine != "piper":
        return voice
    onnx, config = voice_paths(voice)
    if not (onnx.exists() and config.exists()):
        print(
            f"voice {voice} not found: run `forge setup-video --voice {voice}`",
            file=sys.stderr,
        )
        return None
    return str(onnx)


_PIPER_VOICE = re.compile(r"([a-z]{2,3})_[A-Z]{2}-")
_LANGUAGE_TAG = re.compile(r"[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})*")


def spoken_language(spec: VideoSpec) -> str | None:
    """The narration's language: ``lang`` (its primary subtag, lowercase: "fr-FR" is
    "fr"), else the voice's locale; None when neither says."""
    if spec.lang is not None:
        if not _LANGUAGE_TAG.fullmatch(spec.lang):
            raise SystemExit(
                f"`lang: {spec.lang}` in video.yaml is not a language code: give one such "
                "as `lang: fr` or `lang: en-US`"
            )
        return re.split(r"[-_]", spec.lang, maxsplit=1)[0].lower()
    match = _PIPER_VOICE.match(spec.voice)
    return match.group(1) if match else None


def narration_language(spec: VideoSpec) -> str:
    """The language the transcript check listens for (``spoken_language``)."""
    lang = spoken_language(spec)
    if lang is None:
        raise SystemExit(
            f"cannot tell the narration's language from the voice {spec.voice!r}: "
            "set `lang:` in video.yaml (e.g. `lang: fr`), or skip the transcript "
            "check with --no-qc"
        )
    return lang


class _Clips:
    """Synthesis of the missing clips into ``audio/clips``, with the transcript check.

    ``records`` (``audio/qc.json``) holds, per checked clip key, the seed used, the
    WER and the heard text, plus ``failed`` (the reason) for a clip that failed every
    try and so is not cached, or ``accepted`` for a clip whose transcript failed the
    comparison but is listed for its sentence in ``qc_accept``. A cached clip without a
    passing record has not been checked.
    """

    def __init__(self, spec: VideoSpec, voice: str, audio: Path):
        self.spec, self.voice = spec, voice
        self.clips, self.raw = audio / "clips", audio / "raw"
        self.clips.mkdir(parents=True, exist_ok=True)
        self.raw.mkdir(exist_ok=True)
        self.records_path = audio / "qc.json"
        self.records: dict[str, dict] = (
            json.loads(self.records_path.read_text(encoding="utf-8"))
            if self.records_path.exists() else {}
        )

    def save_records(self) -> None:
        if self.records or self.records_path.exists():
            text = json.dumps(self.records, indent=2, ensure_ascii=False) + "\n"
            _write_if_changed(self.records_path, text)

    def passed(self, key: str) -> bool:
        return key in self.records and "failed" not in self.records[key]

    def timed(self, key: str) -> bool:
        """Whether the record of a passing clip holds its heard words."""
        return "words" in self.records.get(key, {})

    def time_words(self, todo: list[_Sentence]) -> None:
        """Hear again the cached clips of ``todo``, checked before the heard words were
        kept, for their words alone: the check's outcome stands."""
        print(f"tts: timing the words of {len(todo)} clip(s) checked before word times were kept")
        heard = transcribe(narration_language(self.spec), [self.path(s.key) for s in todo])
        for s, h in zip(todo, heard):
            self.records[s.key]["words"] = [[w, t] for w, t in h.words]
        self.save_records()

    def path(self, key: str) -> Path:
        return self.clips / f"{key}.wav"

    def take(self, key: str) -> Path:
        return self.raw / f"{key}.trim.wav"

    def listed(self, s: _Sentence, heard: str, lang: str) -> bool:
        """Whether ``heard`` is listed in ``qc_accept`` for ``s``: same sentence as
        written, same transcript once read into tokens."""
        return any(
            entry.text.strip() == s.text and tokens(entry.heard, lang) == tokens(heard, lang)
            for entry in self.spec.qc_accept
        )

    def make(self, todo: list[_Sentence], seed: int) -> None:
        """Synthesise ``todo`` with ``seed`` (one worker call) and finish each take."""
        print(f"tts: synthesising {len(todo)} clip(s) with {self.spec.engine} (seed {seed})")
        run_worker(self.spec.engine, self.voice, self.spec.seed, self.spec.speed, [
            {"text": s.spoken, "out": str(self.raw / f"{s.key}.wav"), "seed": seed}
            for s in todo
        ], lang=spoken_language(self.spec), steps=self.spec.steps)
        for s in todo:
            finish_clip(self.raw / f"{s.key}.wav", self.take(s.key))

    def accept(self, s: _Sentence) -> None:
        self.take(s.key).replace(self.path(s.key))
        (self.raw / f"{s.key}.wav").unlink(missing_ok=True)

    def unchecked(self, todo: list[_Sentence]) -> list[_Sentence]:
        """Make ``todo`` without the transcript check, but never a silent take: one is
        made again with the next seed; returns the sentences silent at every try. A
        clip made so has no record: the next checked run checks it."""
        for attempt in range(TRIES):
            if not todo:
                break
            self.make(todo, self.spec.seed + attempt)
            for s in todo:
                if not _silent(self.take(s.key)):
                    self.records.pop(s.key, None)
                    self.accept(s)
            todo = [s for s in todo if not self.path(s.key).exists()]
        return todo

    def checked(
        self, new: list[_Sentence], unchecked: list[_Sentence], checked: list[_Sentence]
    ) -> dict[str, tuple[str, str, bool]]:
        """Check ``new`` clips (made here) and ``unchecked`` cached ones, retrying
        failures with the next seeds.

        Accepted clips go to the cache and into ``records``, saved after each round;
        returns, per clip key that failed all tries, the last heard text, the reason
        (also recorded, with ``failed``) and whether the last take was silent.
        """
        lang = narration_language(self.spec)
        if new:
            self.make(new, self.spec.seed)
        # An unchecked clip is checked as a first take; it stays cached until it fails.
        for s in unchecked:
            shutil.copyfile(self.path(s.key), self.take(s.key))
        todo = new + unchecked

        def rate(s: _Sentence, wav: Path) -> float:
            return speaking_rate(s.spoken, _frames(wav) / SAMPLE_RATE, lang)

        # The median speaking rate over the project's clips, first takes included.
        rates = [rate(s, self.path(s.key)) for s in checked]
        rates += [rate(s, self.take(s.key)) for s in todo]
        positive = [r for r in rates if r > 0]
        median_rate = statistics.median(positive) if positive else 0.0
        spelt = spelt_letters(self.spec.pronunciation, lang)
        failed: dict[str, tuple[str, str, float, bool]] = {}
        for attempt in range(TRIES):
            seed = self.spec.seed + attempt
            if attempt:
                print(f"tts: {len(todo)} clip(s) failed the transcript check: retrying")
                self.make(todo, seed)
            print(f"tts: checking {len(todo)} clip(s)")
            heard = transcribe(lang, [self.take(s.key) for s in todo])
            failed = {}
            for s, h in zip(todo, heard):
                text = h.text
                checks = dict(
                    lang=lang, max_wer=self.spec.qc_max_wer,
                    rate=rate(s, self.take(s.key)), median_rate=median_rate,
                )
                silent = _silent(self.take(s.key))  # whatever the transcriber made of it
                if silent:
                    error, reason = 1.0, _SILENT
                else:
                    error, reason = check_clip(
                        [s.text, s.spoken], text, spelt=spelt, opposites=self.spec.opposites,
                        **checks,
                    )
                listed = reason is not None and not silent and self.listed(s, text, lang)
                if listed:  # the comparison no longer counts; the speaking rate does
                    _, reason = check_clip([text], text, **checks)
                if reason is None:
                    self.accept(s)
                    self.records[s.key] = {"seed": seed, "wer": round(error, 3), "heard": text,
                                           "words": [[w, t] for w, t in h.words]}
                    if listed:
                        self.records[s.key]["accepted"] = "listed in qc_accept"
                else:
                    failed[s.key] = (text, reason, error, silent)
            todo = [s for s in todo if s.key in failed]
            if todo and attempt == TRIES - 1:
                for key, (text, reason, error, _) in failed.items():
                    self.path(key).unlink(missing_ok=True)
                    self.records[key] = {
                        "seed": seed, "wer": round(error, 3), "heard": text, "failed": reason,
                    }
            self.save_records()
            if not todo:
                break
        return {key: (text, reason, silent) for key, (text, reason, _, silent) in failed.items()}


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
    check_steps(spec.engine, spec.steps)
    if (steps := other_steps(spec)) is not None:
        default = engine_info(spec.engine).steps
        print(f"tts: {spec.engine} at {steps} decoding steps, not its default {default}")
    voice = worker_voice(spec.engine, spec.voice)
    if voice is None:
        return 1
    sentences = []
    for scene in spec.scenes:
        for index, text in enumerate(split_sentences(scene.narration)):
            spoken = spoken_text(text, spec.pronunciation)
            sentences.append(_Sentence(scene.id, index, text, spoken, clip_key(spec, spoken)))
    written = {s.text for s in sentences}
    for entry in spec.qc_accept:
        if entry.text.strip() not in written:
            print(
                f"tts: unused qc_accept entry: no sentence reads \"{entry.text}\"",
                file=sys.stderr,
            )
    audio = project / "audio"
    clips = _Clips(spec, voice, audio)
    unique = list({s.key: s for s in sentences}.values())
    new = [s for s in unique if not clips.path(s.key).exists()]
    cached = [s for s in unique if clips.path(s.key).exists()]
    if not qc:
        print(
            "tts: --no-qc: new clips are not checked against their transcript; "
            "the next run without --no-qc checks them",
            file=sys.stderr,
        )
        silent = clips.unchecked(new)
        clips.save_records()
        if silent:
            print(
                f"tts: {len(silent)} clip(s) came out {TRIES} times with {_SILENT}, and are "
                "not cached; reword the sentence or try another seed:",
                file=sys.stderr,
            )
            for s in sentences:
                if s in silent:
                    print(f"  scene {s.scene}, sentence {s.index}: \"{s.text}\"", file=sys.stderr)
            return 1
    elif new or not all(clips.passed(s.key) for s in cached):
        unchecked = [s for s in cached if not clips.passed(s.key)]
        checked = [s for s in cached if clips.passed(s.key)]
        failed = clips.checked(new, unchecked, checked)
        if failed:
            print(
                f"tts: {len(failed)} clip(s) failed the transcript check {TRIES} times and "
                "are not cached (sentence indices start at 0, as Lesson cues count):",
                file=sys.stderr,
            )
            entries = {}  # qc_accept cannot clear a silent take: no hint for one
            for s in sentences:
                if s.key in failed:
                    heard, reason, no_sound = failed[s.key]
                    print(
                        f"  scene {s.scene}, sentence {s.index}: {reason}\n"
                        f"    expected: \"{s.text}\"\n"
                        f"    heard:    \"{heard}\"\n"
                        f"    last take, for a person to listen to: {clips.take(s.key)}",
                        file=sys.stderr,
                    )
                    if not no_sound:
                        entries[s.text] = heard
            if entries:
                print(
                    "tts: qc_accept is for a take that says its sentence right but that the "
                    "transcriber wrote another way (digits, symbols), never for a different "
                    "word or number. For a take a person has found right, add to video.yaml:\n"
                    "qc_accept:",
                    file=sys.stderr,
                )
            for text, heard in entries.items():
                print(
                    f"  - text: {json.dumps(text, ensure_ascii=False)}\n"
                    f"    heard: {json.dumps(heard, ensure_ascii=False)}",
                    file=sys.stderr,
                )
            return 1
    if qc:
        untimed = [s for s in unique if clips.passed(s.key) and not clips.timed(s.key)]
        if untimed:
            clips.time_words(untimed)
    _build_scenes(project, spec, sentences, clips)
    (project / "durations.json").unlink(missing_ok=True)
    _summary(project, spec)
    return 0


_WORD = re.compile(r"\S*\w\S*")


def _summary(project: Path, spec: VideoSpec) -> None:
    """One line per scene, ``<id>  <seconds>s  <words> words``, then the total and two
    paces in words per minute: spoken (over the sentences' own time, pauses excluded)
    and overall (over the whole duration, pauses included; a lecture's length is
    budgeted from this one). Words of the written narration, seconds from timings.json."""
    durations = read_timings(project).scenes
    total_s, speech_s, total_words = 0.0, 0.0, 0
    for scene in spec.scenes:
        timing, words = durations[scene.id], len(_WORD.findall(scene.narration))
        print(f"{scene.id}  {timing.duration:.1f}s  {words} words")
        total_s += timing.duration
        speech_s += sum(s.end - s.start for s in timing.sentences)
        total_words += words
    print(f"total  {total_s:.1f}s  {total_words} words, {speech_s:.1f}s of speech")
    spoken = 60 * total_words / speech_s if speech_s else 0.0
    overall = 60 * total_words / total_s if total_s else 0.0
    print(f"spoken pace  {spoken:.0f} words per minute (speech only, pauses excluded)")
    print(f"overall pace  {overall:.0f} words per minute (whole duration, pauses included)")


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
        lang = spoken_language(spec) or ""
        for s, path in zip(mine, paths):
            if spans:
                position += gap
            frames = _frames(path)
            start = position / SAMPLE_RATE
            words = None
            if clips.timed(s.key):
                heard = [(w, float(t)) for w, t in clips.records[s.key]["words"]]
                words = [
                    WordTiming(w=w, start=round(start + t, 3), est=True if est else None)
                    for w, t, est in word_times(s.text, heard, lang, frames / SAMPLE_RATE)
                ]
            spans.append(SentenceTiming(
                text=s.text,
                start=round(start, 3),
                end=round((position + frames) / SAMPLE_RATE, 3),
                words=words,
            ))
            position += frames
        timings.scenes[scene.id] = SceneTiming(
            duration=round((position + tail) / SAMPLE_RATE, 3), sentences=spans,
        )
    _write_if_changed(manifest_path, json.dumps(manifest, indent=2) + "\n")
    write_timings(project, timings)
