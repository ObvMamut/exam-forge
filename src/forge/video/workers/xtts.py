"""XTTS-v2 engine worker (coqui-tts, the maintained fork): one WAV per job, in a cloned voice.

The contract is in ``forge/video/engines.py``. It runs with the Python of its own venv,
where ``coqui-tts`` is installed, and so never imports ``forge``.

- ``--voice`` is the path of the reference WAV (no transcript needed).
- ``--speed`` is XTTS's own pace factor (higher is faster).
- ``--lang`` is the language code (``fr``); XTTS cannot read without one.
- An empty or silent take is written as half a second of silence and reported with
  ``"empty": true``: the transcript check fails it and the next seed is tried.

The weights come from the Hugging Face cache (coqui/XTTS-v2). coqui-tts rewrites an old
checkpoint in place on first load, and cache files are read-only links, so the worker
loads from a copy in ``ckpt/`` next to its venv, made on first use (1.8 GB).
The model runs on the GPU in fp32 when there is one (about 3 GB at most), else on the CPU.
Weights: Coqui Public Model License 1.0.0, non-commercial use only; this worker accepts
it for you (COQUI_TOS_AGREED).
"""

import argparse
import json
import os
import random
import shutil
import sys
import time

os.environ.setdefault("COQUI_TOS_AGREED", "1")

REPO = "coqui/XTTS-v2"
FILES = ("config.json", "model.pth", "vocab.json", "speakers_xtts.pth", "LICENSE.txt")
LANGUAGES = {"zh": "zh-cn"}  # XTTS's own codes, where they are not the plain ones
SILENT = 1e-3  # peak below -60 dBFS: nothing was said


def _seed(seed: int) -> None:
    import numpy as np
    import torch

    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def _checkpoint() -> str:
    """A writable copy of the weights, next to this venv."""
    from huggingface_hub import snapshot_download

    snapshot = snapshot_download(REPO, allow_patterns=list(FILES))
    ckpt = os.path.join(os.path.dirname(sys.prefix), "ckpt")
    os.makedirs(ckpt, exist_ok=True)
    for name in FILES:
        dest = os.path.join(ckpt, name)
        if not os.path.exists(dest):
            shutil.copyfile(os.path.join(snapshot, name), dest + ".part")
            os.replace(dest + ".part", dest)
    return ckpt


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--voice", required=True, help="reference WAV")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--speed", type=float, required=True, help="higher is faster")
    parser.add_argument("--lang", help="language code, e.g. fr")
    parser.add_argument("--device", help="torch device (default: cuda:0 when there is a GPU, else cpu)")
    parser.add_argument("jobs", help="JSON list of {text, out, seed?}")
    args = parser.parse_args()
    # stdout carries the result lines only: whatever else writes to fd 1 goes to stderr.
    results = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)

    if not os.path.isfile(args.voice):
        print(f"xtts: reference voice not found: {args.voice}", file=sys.stderr)
        return 1
    with open(args.jobs, encoding="utf-8") as f:
        jobs = json.load(f)
    if jobs and not args.lang:
        print("xtts: the model needs the language: give --lang (lang: in video.yaml)", file=sys.stderr)
        return 2
    language = LANGUAGES.get(args.lang, args.lang)

    import numpy as np
    import soundfile as sf
    import torch
    from TTS.tts.configs.xtts_config import XttsConfig
    from TTS.tts.models.xtts import Xtts

    device = args.device or ("cuda:0" if torch.cuda.is_available() else "cpu")
    gpu = device.startswith("cuda")
    start = time.perf_counter()
    ckpt = _checkpoint()
    config = XttsConfig()
    config.load_json(os.path.join(ckpt, "config.json"))
    if jobs and language not in config.languages:
        print(f"xtts: no {args.lang!r}; it reads {', '.join(config.languages)}", file=sys.stderr)
        return 2
    model = Xtts(config)
    model.load_checkpoint(config, checkpoint_dir=ckpt, use_deepspeed=False)
    model.to(device).eval()
    gpt_cond, speaker = model.get_conditioning_latents(audio_path=[args.voice])
    rate = config.audio.output_sample_rate
    load_s = time.perf_counter() - start
    if gpu:
        torch.cuda.reset_peak_memory_stats()
    for job in jobs:
        seed = int(job.get("seed", args.seed))
        _seed(seed)
        start = time.perf_counter()
        with torch.inference_mode():
            out = model.inference(
                job["text"], language, gpt_cond, speaker, speed=args.speed,
                enable_text_splitting=False,
            )
        if gpu:
            torch.cuda.synchronize()
        compute_s = time.perf_counter() - start
        y = np.asarray(out["wav"], dtype=np.float32).reshape(-1)
        empty = y.size == 0 or not np.isfinite(y).all() or float(np.abs(y).max()) < SILENT
        if empty:
            print(f"xtts: empty take for {job['out']} (seed {seed})", file=sys.stderr)
            y = np.zeros(rate // 2, dtype=np.float32)
        sf.write(job["out"], np.clip(y, -1, 1), rate, subtype="PCM_16")
        print(json.dumps({
            "out": job["out"], "seconds": round(y.size / rate, 3), "compute_s": round(compute_s, 3),
            "load_s": round(load_s, 1), "seed": seed, "empty": empty,
            "peak_vram_mb": round(torch.cuda.max_memory_allocated() / 2**20) if gpu else 0,
        }), file=results, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
