"""Pocket TTS engine worker (Kyutai, on the CPU): one WAV per job, in a bundled voice.

The contract is in ``forge/video/engines.py``. It runs with the Python of its own venv,
where ``pocket-tts`` is installed, and so never imports ``forge``.

- ``--voice`` is a bundled French voice name (``estelle``). Cloning a recording needs
  Kyutai's gated weights, so it is not offered.
- ``--speed``: the model has no pace control, so any value other than 1 exits 2.
- ``--lang``: French only; another language exits 2.
- An empty or silent take is written as half a second of silence and reported with
  ``"empty": true``: the transcript check fails it and the next seed is tried.

The packaged config asks for the gated ``kyutai/pocket-tts`` weights first; the worker
rewrites it to load only the ungated ``kyutai/pocket-tts-without-voice-cloning``, and
refuses to run if the gated repository is still named. The French config turns ``:`` into
``,`` and drops ``;`` before the model sees the text.
Weights: CC BY 4.0. The voice ``estelle`` is Kyutai's own recording, CC0.
"""

import argparse
import json
import os
import random
import sys
import tempfile
import threading
import time

MODEL = "french"
SILENT = 1e-3  # peak below -60 dBFS: nothing was said


def _seed(seed: int) -> None:
    import numpy as np
    import torch

    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def _join_threads() -> None:
    # generate_audio leaves a generation thread behind; if it is still inside a torch op
    # when the interpreter exits, the process aborts after writing every file.
    for thread in threading.enumerate():
        if thread is not threading.main_thread():
            thread.join(60)


def _ungated_config(directory: str) -> str:
    """The packaged config, rewritten to name only the ungated weights."""
    import pocket_tts
    import yaml

    packaged = os.path.join(os.path.dirname(pocket_tts.__file__), "config", f"{MODEL}.yaml")
    with open(packaged, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    if config.get("weights_path_without_voice_cloning"):
        config["weights_path"] = config.pop("weights_path_without_voice_cloning")
    if "kyutai/pocket-tts/" in json.dumps(config):
        raise SystemExit("pocket: the config still names the gated kyutai/pocket-tts weights")
    path = os.path.join(directory, f"{MODEL}.yaml")
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(config, f, allow_unicode=True)
    return path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--voice", required=True, help="bundled French voice, e.g. estelle")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--speed", type=float, required=True, help="only 1 (no pace control)")
    parser.add_argument("--lang", help="language code: fr only")
    parser.add_argument("jobs", help="JSON list of {text, out, seed?}")
    args = parser.parse_args()
    # stdout carries the result lines only: whatever else writes to fd 1 goes to stderr.
    results = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)

    if args.speed != 1.0:
        print(f"pocket: the model has no pace control: --speed must be 1, not {args.speed}", file=sys.stderr)
        return 2
    if args.lang not in (None, "fr"):
        print(f"pocket: only the French model is set up, not {args.lang!r}", file=sys.stderr)
        return 2
    with open(args.jobs, encoding="utf-8") as f:
        jobs = json.load(f)

    import numpy as np
    import soundfile as sf
    from pocket_tts import TTSModel
    from pocket_tts.utils.utils import get_predefined_voice

    start = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="forge-pocket-") as tmp:
        model = TTSModel.load_model(config=_ungated_config(tmp))
    state = model.get_state_for_audio_prompt(get_predefined_voice(language=MODEL, name=args.voice))
    rate = model.sample_rate
    load_s = time.perf_counter() - start
    for job in jobs:
        seed = int(job.get("seed", args.seed))
        _seed(seed)
        start = time.perf_counter()
        audio = model.generate_audio(state, job["text"], copy_state=True)
        _join_threads()
        compute_s = time.perf_counter() - start
        y = audio.detach().cpu().float().numpy().reshape(-1)
        empty = y.size == 0 or not np.isfinite(y).all() or float(np.abs(y).max()) < SILENT
        if empty:
            print(f"pocket: empty take for {job['out']} (seed {seed})", file=sys.stderr)
            y = np.zeros(rate // 2, dtype=np.float32)
        sf.write(job["out"], np.clip(y, -1, 1), rate, subtype="PCM_16")
        print(json.dumps({
            "out": job["out"], "seconds": round(y.size / rate, 3), "compute_s": round(compute_s, 3),
            "load_s": round(load_s, 1), "seed": seed, "empty": empty, "peak_vram_mb": 0,
        }), file=results, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
