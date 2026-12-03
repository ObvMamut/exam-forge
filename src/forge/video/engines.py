"""TTS engines and the transcriber: worker scripts run in their own venvs.

Each engine is a script under ``workers/`` that never imports ``forge``: it runs with
the Python of ``cache_dir()/<name>/venv``, which ``forge setup-video`` creates. The
engine worker contract:

    python <worker>.py --voice V --seed N --speed F jobs.json

``jobs.json`` is ``[{"text": str, "out": "/abs.wav", "seed": int?}]``; the worker writes
one 16-bit PCM mono WAV per job at the engine's native rate, prints one JSON line
``{"out": ..., "seconds": ...}`` per job and exits non-zero on any failure. The
transcriber (``workers/transcribe.py``, name ``whisper``) takes ``--lang L jobs.json``
with ``[{"wav": path}]`` and prints ``{"wav": ..., "text": ...}`` per job.

``FORGE_TTS_ENGINE_PATH=<name>=<python>:<worker>`` (several entries joined by commas)
registers an engine run by the given interpreter, or replaces one of the same name, the
transcriber included: the tests plug in fake workers this way.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

WORKERS = Path(__file__).parent / "workers"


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
    licence: str


ENGINES: dict[str, EngineInfo] = {
    "piper": EngineInfo(
        name="piper",
        python="3.12",
        packages=["piper-tts~=1.8"],
        worker=WORKERS / "piper.py",
        needs_reference=False,
        speed_control=True,
        licence="GPL-3.0-or-later",
    ),
}

TRANSCRIBER = EngineInfo(
    name="whisper",
    python="3.12",
    # faster-whisper 1.2.1 opens audio with av.open(metadata_errors=...), which
    # PyAV 19 no longer accepts.
    packages=["faster-whisper~=1.2", "av<19"],
    worker=WORKERS / "transcribe.py",
    needs_reference=False,
    speed_control=False,
    licence="MIT",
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
            needs_reference=False, speed_control=True, licence="unknown",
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
    name: str, args: list[str], jobs: list[dict], key: str, env: dict[str, str] | None = None
) -> list[dict]:
    """Run ``name``'s worker on ``jobs``; return its result lines, checked against the jobs."""
    info, python = engine_info(name), engine_python(name)
    if not python.exists():
        if name in path_engines():
            raise SystemExit(f"{python} not found (FORGE_TTS_ENGINE_PATH entry {name!r})")
        engine = "" if name == TRANSCRIBER.name else f" --engine {name}"
        raise SystemExit(f"{name} is not installed: run `forge setup-video{engine}`")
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


def run_worker(name: str, voice: str, seed: int, speed: float, jobs: list[dict]) -> list[dict]:
    """Synthesise ``jobs`` with engine ``name``: one WAV per job, one result dict each."""
    if not jobs:
        return []
    args = ["--voice", voice, "--seed", str(seed), "--speed", repr(speed)]
    return _run_jobs(name, args, jobs, "out")


def transcribe(lang: str, wavs: list[Path]) -> list[str]:
    """What the transcriber hears in each WAV, in order."""
    if not wavs:
        return []
    # The model is fetched by ``forge setup-video``: here the hub stays offline.
    env = {**os.environ, "HF_HUB_OFFLINE": "1"}
    results = _run_jobs(
        TRANSCRIBER.name, ["--lang", lang], [{"wav": str(w)} for w in wavs], "wav", env
    )
    return [r["text"] for r in results]


def prepare_transcriber() -> None:
    """Load the transcriber's model once, which downloads it if needed."""
    _run_jobs(TRANSCRIBER.name, ["--lang", "en"], [], "wav")
