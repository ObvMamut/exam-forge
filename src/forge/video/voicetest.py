"""``forge video voice-test``: a blind listening page to choose an engine and a voice.

Every engine x voice reads the same built-in test texts of a language: three hard
sentences (indices and an estimator, numbers, a formula and a question), a one-word and a
three-word sentence, and a five-sentence paragraph joined like a scene. Each sentence is
checked like a narration clip (``forge video tts``'s transcript check, retried with the
next seeds), finished the same way, and the clips of each text are brought to one
loudness. The output folder holds:

    index.html   one section per text, one lettered player per candidate in shuffled
                 order; a letter is the same candidate in every section. No key and no
                 external reference: it works from file://.
    clips/       the clips, under random names, written in the page's order so that their
                 times and inode numbers say nothing the page does not
    key.json     letter -> engine, voice, step count, licences and measurements
    REPORT.md    the measurements per engine and voice, without the letters
"""

from __future__ import annotations

import argparse
import html
import json
import math
import re
import secrets
import statistics
import string
import sys
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path

from forge.video.assemble import _loudness
from forge.video.engines import (
    ENGINES, STEPPED, TO_ACCEPT, engine_info, engine_python, licence_accepted, path_engines,
    run_worker, transcribe,
)
from forge.video.qc import check_clip, speaking_rate
from forge.video.spec import MAX_STEPS, MIN_STEPS
from forge.video.tts import SAMPLE_RATE, TRIES, _scene_audio, finish_clip, worker_voice
from forge.video.util import _ffmpeg
from forge.video.voices import NAMED_VOICES, VOICES, voice_credit, voice_file

SEED = 1234
PAUSE = 0.4  # between the paragraph's sentences, as ``pause_sentence`` in a video
PEAK = -1.5  # dBTP: no clip is raised above it
LOUDNESS = -16.0  # LUFS, when every clip of a text can reach it

# Per language: S1-S5 are single sentences, P1 a paragraph.
TEXTS: dict[str, dict[str, str | list[str]]] = {
    "fr": {
        "S1": "Soient x indice i, pour i allant de un à n, des observations indépendantes ; "
        "on note thêta chapeau l'estimateur du maximum de vraisemblance, et les hypothèses "
        "habituelles portent sur les hauteurs des deux échantillons.",
        "S2": "Avec n égal à deux cent quatre-vingt-onze, la moyenne vaut zéro virgule "
        "quarante-cinq, l'écart-type vaut un virgule zéro huit, et le quantile à "
        "quatre-vingt-dix-sept virgule cinq pour cent vaut environ un virgule "
        "quatre-vingt-seize.",
        "S3": "La variance de x barre est égale à sigma carré sur n, donc l'erreur standard "
        "décroît en un sur racine de n : est-ce que vingt et un essais suffisent pour "
        "rejeter l'hypothèse nulle au seuil de cinq pour cent ?",
        "S4": "Exactement.",
        "S5": "Passons à la suite.",
        "P1": [
            "Imaginons un médecin qui doit décider si un patient est malade.",
            "Il dispose d'une seule mesure, et de données sur d'anciens patients.",
            "Pour chaque valeur possible de la mesure, on compare deux probabilités.",
            "La classe la plus probable l'emporte.",
            "C'est tout le principe du classifieur de Bayes.",
        ],
    },
    "en": {
        "S1": "Let x sub i, for i going from one to n, be independent observations; we write "
        "theta hat for the maximum likelihood estimator, and the usual assumptions concern "
        "the heights of the two samples.",
        "S2": "With n equal to two hundred and ninety-one, the mean is zero point four five, "
        "the standard deviation is one point zero eight, and the ninety-seven point five "
        "percent quantile is about one point nine six.",
        "S3": "The variance of x bar equals sigma squared over n, so the standard error "
        "shrinks like one over the square root of n: are twenty-one trials enough to reject "
        "the null hypothesis at the five percent level?",
        "S4": "Exactly.",
        "S5": "Let's move on.",
        "P1": [
            "Imagine a doctor who must decide whether a patient is ill.",
            "She has a single measurement, and data on former patients.",
            "For each possible value of the measurement, we compare two probabilities.",
            "The most likely class wins.",
            "That is the whole idea of the Bayes classifier.",
        ],
    },
}


@dataclass
class _Take:
    path: Path
    seed: int
    heard: str = ""
    wer: float = 1.0
    reason: str | None = "not checked"


@dataclass
class _Candidate:
    engine: str
    voice: str
    worker_voice: str
    work: Path
    steps: int | None = None  # what --steps asks of its engine; None: the engine's default
    takes: dict[str, list[_Take]] = field(default_factory=dict)  # unit -> takes, in order
    results: list[dict] = field(default_factory=list)  # the worker's result lines

    def best(self, unit: str) -> _Take:
        """The passing take, else the closest one."""
        return min(self.takes[unit], key=lambda t: (t.reason is not None, t.wer))

    def read_at(self) -> int | None:
        """The decoding steps it reads at; None for an engine without a step count."""
        return self.steps if self.steps is not None else engine_info(self.engine).steps


def _units(texts: dict[str, str | list[str]]) -> dict[str, str]:
    """Each sentence to synthesise, by unit id: ``S1``, ..., ``P1_1``, ``P1_2``, ..."""
    units = {}
    for section, text in texts.items():
        if isinstance(text, list):
            units.update({f"{section}_{i}": s for i, s in enumerate(text, 1)})
        else:
            units[section] = text
    return units


def _parts(section: str, texts: dict[str, str | list[str]]) -> list[str]:
    return [f"{section}_{i}" for i in range(1, len(texts[section]) + 1)] \
        if isinstance(texts[section], list) else [section]


def _words(text: str) -> int:
    return sum(1 for w in text.split() if any(c.isalnum() for c in w))


def _seconds(wav: Path) -> float:
    with wave.open(str(wav), "rb") as w:
        return w.getnframes() / w.getframerate()


def _candidates(
    engines: list[str] | None, voices: list[str] | None, lang: str, work: Path,
    steps: int | None = None,
) -> list[_Candidate]:
    """Each installed engine with each voice it can read in: a cloning engine takes the
    reference voices (all of them by default), another engine its own named voices (its
    default for ``lang``). ``steps`` goes to the engines that have a step count."""
    names = engines or [name for name in ENGINES if engine_python(name).exists()]
    found = []
    for name in names:
        info = engine_info(name)
        if not engine_python(name).exists():
            print(f"voice-test: {name} is not installed: run `forge setup-video --engine {name}`",
                  file=sys.stderr)
            continue
        if name not in path_engines() and not licence_accepted(name):
            # Its worker would refuse to run; the other engines go on.
            print(f"voice-test: skipping {name}: the {TO_ACCEPT[name].licence} has not been "
                  f"accepted (`forge setup-video --engine {name} --accept-licence`)",
                  file=sys.stderr)
            continue
        if steps is not None and info.steps is None:
            print(f"voice-test: {name} has no step count: --steps {steps} applies to {STEPPED} "
                  "only", file=sys.stderr)
        if voices:
            mine = [v for v in voices
                    if (v in VOICES or voice_file(v).exists()) == info.needs_reference]
        elif info.needs_reference:
            mine = list(VOICES)
        else:
            mine = [NAMED_VOICES[name][lang]] if lang in NAMED_VOICES.get(name, {}) else []
        if not mine:
            print(f"voice-test: no voice for {name} in {lang!r}: name one with --voices",
                  file=sys.stderr)
        for voice in mine:
            given = worker_voice(name, voice)
            if given is not None:
                found.append(_Candidate(name, voice, given, work / f"c{len(found)}",
                                        steps if info.steps is not None else None))
    return found


def _synthesise(cand: _Candidate, units: dict[str, str], todo: list[str], seed: int,
                lang: str) -> list[_Take]:
    cand.work.mkdir(parents=True, exist_ok=True)
    print(f"voice-test: {cand.engine} / {cand.voice}: {len(todo)} sentence(s), seed {seed}")
    jobs = [{"text": units[u], "out": str(cand.work / f"{u}-{seed}.wav"), "seed": seed} for u in todo]
    cand.results += run_worker(cand.engine, cand.worker_voice, seed, 1.0, jobs, lang=lang,
                               steps=cand.steps)
    made = []
    for u in todo:
        take = _Take(cand.work / f"{u}-{seed}.fin.wav", seed)
        finish_clip(cand.work / f"{u}-{seed}.wav", take.path)
        cand.takes.setdefault(u, []).append(take)
        made.append(take)
    return made


def _check(cands: list[_Candidate], units: dict[str, str], lang: str) -> None:
    """Synthesise every unit for every candidate, check it, and retry the failures with
    the next seeds; the transcriber runs once per round."""
    todo = {c.work: list(units) for c in cands}
    median: dict[Path, float] = {}
    for attempt in range(TRIES):
        seed = SEED + attempt
        made: list[tuple[_Candidate, str, _Take]] = []
        for c in cands:
            if todo[c.work]:
                takes = _synthesise(c, units, todo[c.work], seed, lang)
                made += [(c, u, take) for u, take in zip(todo[c.work], takes)]
        if not made:
            break
        for c in cands:
            # As in `forge video tts`: the median over each sentence's first take.
            if c.work not in median:
                rates = [speaking_rate(units[u], _seconds(t[0].path), lang)
                         for u, t in c.takes.items()]
                median[c.work] = statistics.median([r for r in rates if r > 0] or [0.0])
        heard = [h.text for h in transcribe(lang, [take.path for _, _, take in made])]
        for (c, u, take), text in zip(made, heard):
            take.heard = text
            take.wer, take.reason = check_clip(
                [units[u]], text, lang, max_wer=0.2,
                rate=speaking_rate(units[u], _seconds(take.path), lang),
                median_rate=median[c.work],
            )
        for c in cands:
            todo[c.work] = [u for u in todo[c.work] if c.takes[u][-1].reason is not None]


def _level(wav: Path) -> tuple[float, float] | None:
    """Integrated loudness (LUFS) and true peak (dBTP); None for a clip too short to measure."""
    if _seconds(wav) == 0:
        return None
    measured = _loudness(wav)
    level, peak = float(measured["input_i"]), float(measured["input_tp"])
    return (level, peak) if math.isfinite(level) and math.isfinite(peak) else None


def _match_loudness(clips: list[Path], outs: list[Path]) -> None:
    """Bring ``clips`` to one loudness with a single gain each: the loudest level, up to
    -16 LUFS, that every clip reaches without its true peak rising above -1.5 dBTP."""
    levels = [_level(c) for c in clips]
    known = [lv for lv in levels if lv is not None]
    target = min([LOUDNESS] + [level + PEAK - peak for level, peak in known])
    for clip, out, lv in zip(clips, outs, levels):
        gain = 0.0 if lv is None else target - lv[0]
        _ffmpeg("-i", str(clip), "-af", f"volume={gain:.2f}dB", "-ac", "1",
                "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", str(out))


def _letters(n: int) -> list[str]:
    letters = list(string.ascii_uppercase)
    while len(letters) < n:
        letters += [a + b for a in string.ascii_uppercase for b in string.ascii_uppercase]
    return letters[:n]


def _stats(cand: _Candidate, units: dict[str, str], texts: dict) -> dict:
    p1 = _parts("P1", texts)
    p1_seconds = sum(_seconds(cand.best(u).path) for u in p1) + PAUSE * (len(p1) - 1)
    compute = [r["compute_s"] for r in cand.results if "compute_s" in r]
    audio = [r["seconds"] for r in cand.results if "compute_s" in r]
    peaks = [r["peak_vram_mb"] for r in cand.results if "peak_vram_mb" in r]
    return {
        "passed": sum(cand.best(u).reason is None for u in units),
        "sentences": len(units),
        "retries": sum(len(t) - 1 for t in cand.takes.values()),
        "never_passed": [u for u in units if cand.best(u).reason is not None],
        "words_per_minute_p1": round(sum(_words(units[u]) for u in p1) / p1_seconds * 60, 1)
        if p1_seconds else None,
        "compute_s_per_audio_s": round(sum(compute) / sum(audio), 2) if sum(audio) else None,
        "peak_vram_mb": max(peaks) if peaks else None,
    }


def _page(lang: str, texts: dict, sections: dict[str, list[tuple[str, str]]], n: int) -> str:
    """index.html: per section, the text and its shuffled ``(letter, clip)`` players."""
    letters = ", ".join(_letters(n))
    out = [
        "<!DOCTYPE html>",
        f'<html lang="{lang}"><head><meta charset="utf-8"><title>Voice test</title>',
        "<style>",
        "body{background:#14161a;color:#e6e6e6;font:16px/1.5 system-ui,sans-serif;margin:0}",
        "main{max-width:860px;margin:0 auto;padding:24px 20px 80px}",
        "h2{font-size:1.1rem;color:#9ecbff;margin:0 0 .4rem}",
        "section{border-top:1px solid #2c313a;padding:18px 0 8px}",
        "blockquote{margin:0 0 12px;padding:8px 12px;background:#1a1d22;"
        "border-left:3px solid #4a7fbf;font-style:italic}",
        ".row{display:flex;align-items:center;gap:12px;margin:6px 0}",
        ".lt{width:2rem;height:2rem;line-height:2rem;text-align:center;font-weight:700;"
        "background:#2a3140;border-radius:50%;flex:none}",
        "audio{flex:1;min-width:200px;height:34px}",
        "#tally{position:sticky;bottom:0;background:#1d2026;padding:8px 20px;"
        "border-top:1px solid #2c313a}",
        "</style></head><body><main>",
        "<h1>Voice test</h1>",
        f"<p>Blind listening: the same texts read by {n} candidates ({letters}). A letter is "
        "the same engine and voice in every section; the order is shuffled in each section, "
        "and the clips of a section are at one loudness. Tick what you like; the key is in "
        "<code>key.json</code>, to open after listening.</p>",
    ]
    for section, players in sections.items():
        text = texts[section]
        shown = " ".join(text) if isinstance(text, list) else text
        out += [f"<section><h2>{section}</h2>", f"<blockquote>{html.escape(shown)}</blockquote>"]
        out += [
            f'<div class="row"><span class="lt">{letter}</span>'
            f'<audio controls preload="none" src="clips/{clip}"></audio>'
            f'<label><input type="checkbox" data-l="{letter}"> like</label></div>'
            for letter, clip in players
        ]
        out.append("</section>")
    out += [
        '<div id="tally">Liked: <span id="liked">none</span></div>',
        "<script>",
        "var KEY='voice-test-likes:'+location.pathname, saved={};",
        "try{saved=JSON.parse(localStorage.getItem(KEY)||'{}')}catch(e){}",
        "var boxes=document.querySelectorAll('input[data-l]');",
        "function tally(){var n={};boxes.forEach(function(b){if(b.checked)"
        "n[b.dataset.l]=(n[b.dataset.l]||0)+1});var k=Object.keys(n).sort(function(a,b)"
        "{return n[b]-n[a]||(a<b?-1:1)});document.getElementById('liked').textContent="
        "k.length?k.map(function(l){return l+' ('+n[l]+')'}).join(' '):'none'}",
        "boxes.forEach(function(b){var id=b.closest('section').querySelector('h2')"
        ".textContent+'|'+b.dataset.l;b.checked=!!saved[id];b.addEventListener('change',"
        "function(){saved[id]=b.checked;try{localStorage.setItem(KEY,JSON.stringify(saved))}"
        "catch(e){}tally()})});tally();",
        "</script></main></body></html>",
    ]
    return "\n".join(out) + "\n"


def _report(lang: str, cands: list[_Candidate], stats: list[dict], units: dict[str, str]) -> str:
    out = [
        "# Voice test",
        "",
        f"Language `{lang}`; seed {SEED}, a failed sentence retried with the next seeds "
        f"({TRIES} tries in all). Each sentence went through the transcript check of "
        "`forge video tts`. Listen blind in `index.html` first; `key.json` maps its letters "
        "to the candidates below. This report does not use the letters.",
        "",
        "| Engine | Voice | Check passed | Retries | Never passed | Words per minute (P1) "
        "| Compute s per audio s | Peak VRAM MiB | Code licence | Weights or voice licence |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c, s in zip(cands, stats):
        engine = c.engine if c.read_at() is None else f"{c.engine}, {c.read_at()} steps"
        out.append(
            f"| {engine} | {c.voice} | {s['passed']}/{s['sentences']} | {s['retries']} "
            f"| {', '.join(s['never_passed']) or '-'} | {s['words_per_minute_p1']} "
            f"| {s['compute_s_per_audio_s'] if s['compute_s_per_audio_s'] is not None else '-'} "
            f"| {s['peak_vram_mb'] if s['peak_vram_mb'] is not None else '-'} "
            f"| {engine_info(c.engine).code_licence} | {_weights_licence(c)} |"
        )
    failed = [
        f"- {c.engine} / {c.voice}, {u} (seed {t.seed}): {t.reason}; heard \"{t.heard}\""
        for c in cands for u in units for t in c.takes[u] if t.reason is not None
    ]
    out += ["", "## Takes that failed the check", ""] + (failed or ["None."])
    credits = sorted({voice_credit(c.engine, c.voice) for c in cands} - {""})
    if credits:
        out += ["", "## Voice credits", ""] + [f"- {line}" for line in credits]
    return "\n".join(out) + "\n"


def _weights_licence(cand: _Candidate) -> str:
    """The weights' licence, and the reference voice's when the engine clones one."""
    weights = engine_info(cand.engine).weights_licence
    voice = VOICES.get(cand.voice)
    return f"{weights}; voice {voice.licence}" if voice else weights


_CLIP = re.compile(r"[0-9a-f]{12}\.wav")  # the names voice-test gives its clips


def voice_test(
    outdir: Path, engines: list[str] | None = None, voices: list[str] | None = None,
    lang: str = "fr", steps: int | None = None,
) -> int:
    if lang not in TEXTS:
        raise SystemExit(f"no test texts in {lang!r}; there are: {', '.join(TEXTS)}")
    texts = TEXTS[lang]
    units = _units(texts)
    outdir = outdir.resolve()
    clips_dir = outdir / "clips"
    with tempfile.TemporaryDirectory(prefix="forge-voice-test-") as tmp:
        cands = _candidates(engines, voices, lang, Path(tmp), steps)
        if not cands:
            print("voice-test: no engine and voice to test", file=sys.stderr)
            return 1
        _check(cands, units, lang)
        clips_dir.mkdir(parents=True, exist_ok=True)
        for old in clips_dir.iterdir():  # an earlier run's clips; anything else stays
            if _CLIP.fullmatch(old.name):
                old.unlink()
        rng = secrets.SystemRandom()
        order = list(range(len(cands)))
        rng.shuffle(order)
        letter_of = dict(zip(order, _letters(len(cands))))
        sections: dict[str, list[tuple[str, str]]] = {}
        for section in texts:
            parts = _parts(section, texts)
            sources, names = [], []
            for i, c in enumerate(cands):
                if len(parts) == 1:
                    source = c.best(parts[0]).path
                else:
                    source = c.work / f"{section}.wav"
                    _scene_audio(source, [c.best(u).path for u in parts],
                                 round(PAUSE * SAMPLE_RATE), 0)
                sources.append(source)
                names.append(f"{secrets.token_hex(6)}.wav")
            page_order = list(range(len(cands)))
            rng.shuffle(page_order)
            _match_loudness([sources[i] for i in page_order],
                            [clips_dir / names[i] for i in page_order])
            sections[section] = [(letter_of[i], names[i]) for i in page_order]
        stats = [_stats(c, units, texts) for c in cands]
    key = {
        letter_of[i]: {
            "engine": c.engine,
            "voice": c.voice,
            "steps": c.read_at(),
            "code_licence": engine_info(c.engine).code_licence,
            "weights_licence": engine_info(c.engine).weights_licence,
            "voice_licence": VOICES[c.voice].licence if c.voice in VOICES else None,
            "voice_credit": voice_credit(c.engine, c.voice) or None,
            **stats[i],
        }
        for i, c in enumerate(cands)
    }
    key = dict(sorted(key.items(), key=lambda kv: (len(kv[0]), kv[0])))
    (outdir / "index.html").write_text(_page(lang, texts, sections, len(cands)), encoding="utf-8")
    (outdir / "key.json").write_text(
        json.dumps(key, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (outdir / "REPORT.md").write_text(_report(lang, cands, stats, units), encoding="utf-8")
    print(f"voice-test: open {outdir / 'index.html'}; the key is {outdir / 'key.json'}")
    return 0


def _names(text: str) -> list[str]:
    return [n.strip() for n in text.split(",") if n.strip()]


def _step_count(text: str) -> int:
    if not text.isdecimal() or not MIN_STEPS <= int(text) <= MAX_STEPS:
        raise argparse.ArgumentTypeError(
            f"an integer from {MIN_STEPS} to {MAX_STEPS}, not {text!r}")
    return int(text)


def register(steps: argparse._SubParsersAction) -> None:
    p = steps.add_parser(
        "voice-test",
        help="blind listening page: built-in test texts read by each engine and voice",
    )
    p.add_argument("outdir", type=Path, help="folder for index.html, key.json and REPORT.md")
    p.add_argument("--engines", type=_names,
                   help="comma-separated engines (default: every installed one)")
    p.add_argument("--voices", type=_names,
                   help="comma-separated voices (default: every reference voice for a cloning "
                   "engine, the engine's own voice for the language otherwise)")
    p.add_argument("--lang", default="fr", choices=sorted(TEXTS),
                   help="language of the test texts (default: fr)")
    p.add_argument("--steps", type=_step_count,
                   help=f"decoding steps ({MIN_STEPS} to {MAX_STEPS}) for the engines that have "
                   f"a step count ({STEPPED}); default: each engine's own")
    p.set_defaults(func=lambda a: voice_test(a.outdir, a.engines, a.voices, a.lang, a.steps))
