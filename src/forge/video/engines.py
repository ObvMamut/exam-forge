"""TTS engines and the transcriber: worker scripts run in their own venvs.

Each engine is a script under ``workers/`` that never imports ``forge``: it runs with
the Python of ``cache_dir()/<name>/venv``, which ``forge setup-video`` creates. The
engine worker contract:

    python <worker>.py --voice V --seed N --speed F [--lang L] [--num-step S] jobs.json

- ``--voice``: a voice the engine knows by name or file; for an engine that clones a
  reference recording (``needs_reference``), the path of the reference WAV, with its
  exact transcript in the ``.txt`` next to it.
- ``--speed``: pace, higher is faster. An engine without pace control (``speed_control``
  false) exits 2 for anything but 1; ``run_worker`` refuses before it starts.
- ``--lang``: the narration's language code (``fr``), given when it is known.
- ``--num-step``: decoding steps, given only when asked for (a video's ``steps:``,
  ``voice-test --steps``), and only to an engine that has a step count
  (``EngineInfo.steps``, its default); ``run_worker`` refuses one for another engine.
- ``jobs.json`` is ``[{"text": str, "out": "/abs.wav", "seed": int?}]``; a job's ``seed``
  overrides ``--seed``, so one model load serves every retry.

The worker loads its model once (also for an empty job list, which is how ``forge
setup-video`` fetches the weights), writes one 16-bit PCM mono WAV per job at the
engine's native rate, prints one JSON line ``{"out": ..., "seconds": ...}`` per job
(``seconds``: the take's length) and exits non-zero on any failure. A take that comes out
empty or silent is not a failure of the run: the worker writes it as a short silence and
adds ``"empty": true``, the transcript check fails it and the next seed is tried. Other
keys are allowed: ``compute_s`` (synthesis time, model load excluded), ``load_s``,
``seed``, ``peak_vram_mb``. Workers run with ``HF_HUB_DISABLE_IMPLICIT_TOKEN=1``, and
offline (``HF_HUB_OFFLINE=1``) except when ``prepare_engine`` fetches their weights.

The transcriber (``workers/transcribe.py``, name ``whisper``) takes ``--lang L jobs.json``
with ``[{"wav": path}]`` and prints ``{"wav": ..., "text": ..., "words": [[word, start],
...]}`` per job (``words`` may be missing: a transcriber that does not time words).

``FORGE_TTS_ENGINE_PATH=<name>=<python>:<worker>`` (several entries joined by commas)
registers an engine run by the given interpreter, or replaces one of the same name (whose
step count it keeps), the transcriber included: the tests plug in fake workers this way.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

WORKERS = Path(__file__).parent / "workers"


def _worker_constant(worker: str, pattern: str) -> str:
    """A constant of a worker, read from the file: a worker runs in its own venv and is
    never imported here."""
    source = (WORKERS / worker).read_text(encoding="utf-8")
    return re.search(pattern, source, re.M).group(1)


def worker_pin(worker: str) -> str:
    """The weights revision a worker pins (its ``REVISION``)."""
    return _worker_constant(worker, r'^REVISION = "([0-9a-f]{40})"')


def worker_steps(worker: str) -> int:
    """The decoding steps a worker makes by default (its ``NUM_STEP``)."""
    return int(_worker_constant(worker, r"^NUM_STEP = (\d+)"))


_CC_BY = "https://creativecommons.org/licenses/by/4.0/"
_OMNIVOICE = "https://huggingface.co/k2-fsa/OmniVoice"
# The licences' own files at the pinned revisions, so the address moves with the pin.
HIGGS_LICENCE_URL = f"{_OMNIVOICE}/blob/{worker_pin('omnivoice.py')}/audio_tokenizer/LICENSE"
XTTS_LICENCE_URL = (
    f"https://huggingface.co/coqui/XTTS-v2/blob/{worker_pin('xtts.py')}/LICENSE.txt"
)
CPML_PAGE = "https://tts-hub.github.io/cpml/"  # the same licence as a readable page


@dataclass(frozen=True)
class Acceptance:
    """A licence the user accepts before forge installs the weights under it."""
    licence: str
    url: str  # the licence's own file, at the pinned revision
    page: str  # the same licence as a readable page
    variable: str  # set to 1 by the user, it counts as acceptance too


# Engine -> the licence its weights need accepted. ``forge setup-video --accept-licence``
# records the acceptance in ``cache_dir()/<engine>/licence-accepted``, which the worker
# also reads.
TO_ACCEPT: dict[str, Acceptance] = {
    "xtts": Acceptance("Coqui Public Model License 1.0.0", XTTS_LICENCE_URL, CPML_PAGE,
                       "COQUI_TOS_AGREED"),
}
ACCEPTED = "licence-accepted"


def acceptance_record(name: str) -> Path:
    return cache_dir() / name / ACCEPTED


def licence_recorded(name: str) -> bool:
    """Whether a record of the acceptance names the licence (an empty file does not)."""
    record = acceptance_record(name)
    return record.is_file() and TO_ACCEPT[name].licence in record.read_text(encoding="utf-8")


def licence_accepted(name: str) -> bool:
    """Whether the user has accepted the licence ``name``'s weights need (True when they
    need none): the variable set to 1, or the record. The worker checks the same."""
    need = TO_ACCEPT.get(name)
    return need is None or os.environ.get(need.variable) == "1" or licence_recorded(name)


@dataclass(frozen=True)
class EngineInfo:
    name: str
    # The Python version ``uv venv -p`` gets; for an engine from
    # FORGE_TTS_ENGINE_PATH, the interpreter itself.
    python: str
    packages: list[str]
    worker: Path
    needs_reference: bool  # clones a reference recording rather than a named voice
    speed_control: bool  # honours --speed
    code_licence: str
    weights_licence: str  # piper's weights are its voices, each under its own licence
    # The lines ``forge video assemble`` puts in CREDITS.txt (one per line of the string)
    # when the weights' licences ask for them with what the engine reads (an attribution,
    # or the licence's address); "" when they ask for none.
    credit: str
    # Names what the worker makes of a text: part of every clip's cache key. It changes
    # whenever the worker's output for the same text, voice, seed and speed would change:
    # a weights pin (``REVISION`` in the worker) or a worker default (OmniVoice's
    # ``NUM_STEP``) moves, another model, a pinned package that sounds different. The
    # clips made before are then made again; a test checks that it names the worker's
    # pins. Empty for the transcriber and for an engine from FORGE_TTS_ENGINE_PATH.
    revision: str = ""
    # For an engine whose worker takes ``--num-step`` (a video's ``steps:``), the decoding
    # steps it makes by default; None for an engine without a step count.
    steps: int | None = None


# torch and torchaudio are pinned as a pair: torchaudio 2.11.1 declares torch>=2.11 but
# fails to import with torch 2.11.0. The PyPI torch 2.11.0 wheel is built for CUDA 13.0.
_TORCH = ["torch==2.11.0", "torchaudio==2.11.0"]

ENGINES: dict[str, EngineInfo] = {
    "piper": EngineInfo(
        name="piper",
        python="3.12",
        packages=["piper-tts~=1.8"],
        worker=WORKERS / "piper.py",
        needs_reference=False,
        speed_control=True,
        code_licence="GPL-3.0-or-later",
        weights_licence="each voice under its own licence (see its MODEL_CARD)",
        credit="",
        revision="piper-1",
    ),
    "omnivoice": EngineInfo(
        name="omnivoice",
        python="3.12",
        packages=[*_TORCH, "omnivoice==0.2.1", "transformers==5.25.1"],
        worker=WORKERS / "omnivoice.py",
        needs_reference=True,
        speed_control=True,
        code_licence="Apache-2.0",
        # The model card says "CC-BY-NC" with no version. The audio tokenizer in the same
        # repository (Higgs Audio 2) has a licence of its own.
        weights_licence="CC BY-NC (k2-fsa/OmniVoice), non-commercial use only, with an audio "
        "tokenizer under the Boson Higgs Audio 2 Community License",
        credit=f"Speech synthesis: OmniVoice (k2-fsa), model weights from {_OMNIVOICE}, whose "
        "model card states the licence CC BY-NC, without a version: non-commercial use only.\n"
        "Audio tokenizer in those weights: Higgs Audio 2 (Boson AI), under the Boson Higgs "
        f"Audio 2 Community License, {HIGGS_LICENCE_URL}",
        revision="omnivoice-16steps-3fc979d",
        steps=worker_steps("omnivoice.py"),
    ),
    "qwen3": EngineInfo(
        name="qwen3",
        python="3.12",
        packages=[*_TORCH, "qwen-tts==0.1.1"],
        worker=WORKERS / "qwen3.py",
        needs_reference=True,
        speed_control=False,
        code_licence="Apache-2.0",
        weights_licence="Apache-2.0 (Qwen/Qwen3-TTS-12Hz-0.6B-Base)",
        credit="",
        revision="qwen3-5d83992",
    ),
    "xtts": EngineInfo(
        name="xtts",
        python="3.12",
        # coqui-tts 0.28 fails at inference with transformers 5, and forgets six.
        packages=[*_TORCH, "coqui-tts[codec]==0.28.0", "torchcodec==1.0.0", "transformers==4.57.3",
                  "six==1.17.0"],
        worker=WORKERS / "xtts.py",
        needs_reference=True,
        speed_control=True,
        code_licence="MPL-2.0",
        weights_licence="Coqui Public Model License 1.0.0 (coqui/XTTS-v2), non-commercial use "
        "only",
        # The licence asks that whoever gets the output also gets its terms or their address.
        credit="Speech synthesis: XTTS-v2 (Coqui), under the Coqui Public Model License 1.0.0, "
        f"{XTTS_LICENCE_URL} (readable at {CPML_PAGE}): non-commercial use only.",
        revision="xtts-6c2b0d7",
    ),
    "pocket": EngineInfo(
        name="pocket",
        python="3.12",
        packages=["torch==2.11.0", "pocket-tts[audio]==4.0.1"],
        worker=WORKERS / "pocket.py",
        needs_reference=False,
        speed_control=False,
        code_licence="MIT",
        weights_licence="CC BY 4.0 (kyutai/pocket-tts-without-voice-cloning)",
        credit="Speech synthesis: Pocket TTS by Kyutai, model weights from "
        f"https://huggingface.co/kyutai/pocket-tts-without-voice-cloning, CC BY 4.0 ({_CC_BY}).",
        revision="pocket-1",
    ),
}

# The engines whose worker takes a step count, for the messages that name them.
STEPPED = ", ".join(sorted(n for n, e in ENGINES.items() if e.steps is not None))

TRANSCRIBER = EngineInfo(
    name="whisper",
    python="3.12",
    # faster-whisper 1.2.1 opens audio with av.open(metadata_errors=...), which
    # PyAV 19 no longer accepts.
    packages=["faster-whisper~=1.2", "av<19"],
    worker=WORKERS / "transcribe.py",
    needs_reference=False,
    speed_control=False,
    code_licence="MIT",
    weights_licence="MIT (Systran/faster-whisper-medium)",
    credit="",
)


def cache_dir() -> Path:
    """Where the engines' venvs live: ``~/.cache/exam-forge/tts`` or ``$FORGE_TTS_CACHE``."""
    override = os.environ.get("FORGE_TTS_CACHE")
    return Path(override) if override else Path.home() / ".cache" / "exam-forge" / "tts"


def path_engines() -> dict[str, EngineInfo]:
    """The engines given by ``FORGE_TTS_ENGINE_PATH``."""
    found: dict[str, EngineInfo] = {}
    for entry in filter(None, os.environ.get("FORGE_TTS_ENGINE_PATH", "").split(",")):
        name, _, rest = entry.partition("=")
        python, _, worker = rest.partition(":")
        if not (name and python and worker):
            raise SystemExit(
                f"FORGE_TTS_ENGINE_PATH: expected <name>=<python>:<worker>, got {entry!r}"
            )
        found[name] = EngineInfo(
            name=name, python=python, packages=[], worker=Path(worker),
            needs_reference=False, speed_control=True, code_licence="unknown",
            weights_licence="unknown", credit="",
            steps=ENGINES[name].steps if name in ENGINES else None,
        )
    return found


def engine_info(name: str) -> EngineInfo:
    given = path_engines()
    if name in given:
        return given[name]
    if name == TRANSCRIBER.name:
        return TRANSCRIBER
    if name not in ENGINES:
        raise SystemExit(f"unknown TTS engine {name!r}; known: {', '.join(sorted(ENGINES))}")
    return ENGINES[name]


def engine_python(name: str) -> Path:
    """The interpreter that runs ``name``'s worker."""
    info = engine_info(name)
    if name in path_engines():
        return Path(info.python)
    return cache_dir() / name / "venv" / "bin" / "python"


def _run_jobs(
    name: str, args: list[str], jobs: list[dict], key: str, *, offline: bool = True
) -> list[dict]:
    """Run ``name``'s worker on ``jobs``; return its result lines, checked against the jobs.

    ``offline`` keeps the Hugging Face hub off the network: ``forge setup-video`` has
    fetched every model the workers load.
    """
    info, python = engine_info(name), engine_python(name)
    if not python.exists():
        if name in path_engines():
            raise SystemExit(f"{python} not found (FORGE_TTS_ENGINE_PATH entry {name!r})")
        engine = "" if name == TRANSCRIBER.name else f" --engine {name}"
        raise SystemExit(f"{name} is not installed: run `forge setup-video{engine}`")
    env = {**os.environ, "HF_HUB_DISABLE_IMPLICIT_TOKEN": "1"}
    if offline:
        env["HF_HUB_OFFLINE"] = "1"
    with tempfile.TemporaryDirectory(prefix="forge-tts-") as tmp:
        jobs_file = Path(tmp) / "jobs.json"
        jobs_file.write_text(json.dumps(jobs, ensure_ascii=False), encoding="utf-8")
        # stderr is left to the terminal: the worker's own error message is the useful one.
        proc = subprocess.run(
            [str(python), str(info.worker), *args, str(jobs_file)],
            stdout=subprocess.PIPE, text=True, encoding="utf-8", env=env,
        )
    if proc.returncode != 0:
        raise SystemExit(f"the {name} worker failed (exit {proc.returncode}): see its error above")
    results = []
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        try:
            results.append(json.loads(line))
        except json.JSONDecodeError:
            raise SystemExit(
                f"the {name} worker printed a line that is not JSON: {line!r}"
            ) from None
    if [r.get(key) for r in results] != [j[key] for j in jobs]:
        raise SystemExit(
            f"the {name} worker gave {len(results)} results for {len(jobs)} jobs, "
            "or not in the order of the jobs"
        )
    return results


def check_steps(name: str, steps: int | None) -> None:
    """Refuse a step count for an engine that has none."""
    if steps is not None and engine_info(name).steps is None:
        raise SystemExit(
            f"{name} has no step count: remove `steps: {steps}` from video.yaml, or use an "
            f"engine that has one ({STEPPED})"
        )


def _engine_args(
    name: str, voice: str, seed: int, speed: float, lang: str | None, steps: int | None = None
) -> list[str]:
    info = engine_info(name)
    if not info.speed_control and speed != 1.0:
        paced = ", ".join(sorted(n for n, e in ENGINES.items() if e.speed_control))
        raise SystemExit(
            f"{name} has no pace control: set `speed: 1.0` in video.yaml, or use an engine "
            f"that has one ({paced})"
        )
    check_steps(name, steps)
    args = ["--voice", voice, "--seed", str(seed), "--speed", repr(speed)]
    if lang:
        args += ["--lang", lang]
    return args + ["--num-step", str(steps)] if steps is not None else args


def run_worker(
    name: str, voice: str, seed: int, speed: float, jobs: list[dict], lang: str | None = None,
    steps: int | None = None,
) -> list[dict]:
    """Synthesise ``jobs`` with engine ``name``: one WAV per job, one result dict each.
    ``steps`` (None: the engine's default) is for an engine that has a step count."""
    if not jobs:
        return []
    return _run_jobs(name, _engine_args(name, voice, seed, speed, lang, steps), jobs, "out")


def prepare_engine(name: str, voice: str, lang: str | None = None) -> None:
    """Load ``name``'s model once with ``voice``, which downloads its weights if needed."""
    _run_jobs(name, _engine_args(name, voice, 0, 1.0, lang), [], "out", offline=False)


@dataclass(frozen=True)
class Heard:
    """What the transcriber hears in a WAV: the text, and each word with its start in
    seconds (none from a transcriber that does not time words)."""

    text: str
    words: list[tuple[str, float]]


def transcribe(lang: str, wavs: list[Path]) -> list[Heard]:
    """What the transcriber hears in each WAV, in order."""
    if not wavs:
        return []
    results = _run_jobs(
        TRANSCRIBER.name, ["--lang", lang], [{"wav": str(w)} for w in wavs], "wav"
    )
    return [Heard(r["text"], [(w, float(t)) for w, t in r.get("words", [])]) for r in results]


def prepare_transcriber() -> None:
    """Load the transcriber's model once, which downloads it if needed."""
    _run_jobs(TRANSCRIBER.name, ["--lang", "en"], [], "wav", offline=False)
