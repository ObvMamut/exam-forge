"""Qwen3-TTS engine worker (Qwen3-TTS-12Hz-0.6B-Base): one WAV per job, in a cloned voice.

The contract is in ``forge/video/engines.py``. It runs with the Python of its own venv,
where ``qwen-tts`` is installed, and so never imports ``forge``.

- ``--voice`` is the path of the reference WAV; its exact transcript is the ``.txt`` next
  to it (in-context cloning: reference codes, transcript and speaker embedding).
- ``--speed``: the model has no pace control, so any value other than 1 exits 2.
- ``--lang`` is the language code (``fr``); without it the model guesses.
- An empty or silent take is written as half a second of silence and reported with
  ``"empty": true``: the transcript check fails it and the next seed is tried.

The 0.6B model runs on the GPU in bf16 when there is one (about 3.5 GB at most, nearly
all of a 4 GB card), else on the CPU in fp32. The 1.7B model is not offered: it does not
fit in 4 GB, and on the CPU it needs over five seconds per second of speech.
Weights: Qwen/Qwen3-TTS-12Hz-0.6B-Base, Apache-2.0.
"""

import argparse
import json
import os
import random
import sys
import time

REPO = "Qwen/Qwen3-TTS-12Hz-0.6B-Base"
LANGUAGES = {
    "zh": "chinese", "en": "english", "de": "german", "it": "italian", "pt": "portuguese",
    "es": "spanish", "ja": "japanese", "ko": "korean", "fr": "french", "ru": "russian",
}
SILENT = 1e-3  # peak below -60 dBFS: nothing was said


def _seed(seed: int) -> None:
    import numpy as np
    import torch

    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--voice", required=True, help="reference WAV, with its transcript in the .txt next to it")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--speed", type=float, required=True, help="only 1 (no pace control)")
    parser.add_argument("--lang", help="language code, e.g. fr")
    parser.add_argument("--device", help="torch device (default: cuda:0 when there is a GPU, else cpu)")
    parser.add_argument("jobs", help="JSON list of {text, out, seed?}")
    args = parser.parse_args()
    # stdout carries the result lines only: whatever else writes to fd 1 goes to stderr.
    results = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)

    if args.speed != 1.0:
        print(f"qwen3: the model has no pace control: --speed must be 1, not {args.speed}", file=sys.stderr)
        return 2
    if args.lang is not None and args.lang not in LANGUAGES:
        print(f"qwen3: no {args.lang!r} model; it reads {', '.join(sorted(LANGUAGES))}", file=sys.stderr)
        return 2
    language = LANGUAGES.get(args.lang, "auto")
    transcript = os.path.splitext(args.voice)[0] + ".txt"
    if not (os.path.isfile(args.voice) and os.path.isfile(transcript)):
        print(f"qwen3: reference voice not found: {args.voice} and {transcript}", file=sys.stderr)
        return 1
    with open(transcript, encoding="utf-8") as f:
        ref_text = f.read().strip()
    with open(args.jobs, encoding="utf-8") as f:
        jobs = json.load(f)

    import numpy as np
    import soundfile as sf
    import torch
    from huggingface_hub import snapshot_download
    from qwen_tts import Qwen3TTSModel

    device = args.device or ("cuda:0" if torch.cuda.is_available() else "cpu")
    gpu = device.startswith("cuda")
    start = time.perf_counter()
    # Loaded from the local snapshot: given the repository name, transformers 4.57 asks
    # the hub about the tokenizer even when it is offline, and fails.
    model = Qwen3TTSModel.from_pretrained(
        snapshot_download(REPO), device_map=device,
        dtype=torch.bfloat16 if gpu else torch.float32, attn_implementation="sdpa",
    )
    prompt = model.create_voice_clone_prompt(
        ref_audio=args.voice, ref_text=ref_text, x_vector_only_mode=False,
    )
    load_s = time.perf_counter() - start
    if gpu:
        torch.cuda.reset_peak_memory_stats()
    for job in jobs:
        seed = int(job.get("seed", args.seed))
        _seed(seed)
        start = time.perf_counter()
        wavs, rate = model.generate_voice_clone(
            text=job["text"], language=language, voice_clone_prompt=prompt,
        )
        if gpu:
            torch.cuda.synchronize()
        compute_s = time.perf_counter() - start
        y = np.asarray(wavs[0], dtype=np.float32).reshape(-1)
        empty = y.size == 0 or not np.isfinite(y).all() or float(np.abs(y).max()) < SILENT
        if empty:
            print(f"qwen3: empty take for {job['out']} (seed {seed})", file=sys.stderr)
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
