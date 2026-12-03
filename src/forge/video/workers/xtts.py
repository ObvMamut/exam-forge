"""XTTS-v2 engine worker (coqui-tts, the maintained fork): one WAV per job, in a cloned voice.

The contract is in ``forge/video/engines.py``. It runs with the Python of its own venv,
where ``coqui-tts`` is installed, and so never imports ``forge``.

- ``--voice`` is the path of the reference WAV (no transcript needed).
- ``--speed`` is XTTS's own pace factor (higher is faster).
- ``--lang`` is the language code (``fr``); XTTS cannot read without one.
- An empty or silent take is written as half a second of silence and reported with
  ``"empty": true``: the transcript check fails it and the next seed is tried.

The weights come from the Hugging Face cache (coqui/XTTS-v2 at the revision
``REVISION``). coqui-tts rewrites an old checkpoint in place on first load, and cache files
are read-only links, so the worker loads from a copy in ``ckpt/`` next to its venv, made on
first use and again when ``REVISION`` moves (1.8 GB). The model runs on the GPU in fp32
when there is one (about 3 GB at most), else on the CPU.

Weights: Coqui Public Model License 1.0.0 (``LICENCE_URL``, the licence file at the pinned
revision; readable at https://tts-hub.github.io/cpml/), non-commercial use only. The worker
runs only once the user has accepted it: ``forge setup-video --engine xtts
--accept-licence`` writes a record naming the licence in ``licence-accepted`` next to the
venv, or the user sets ``COQUI_TOS_AGREED=1`` themselves; otherwise it exits 2.
"""

import argparse
import importlib.util
import json
import os
import shutil
import sys
import time

REPO = "coqui/XTTS-v2"
REVISION = "6c2b0d75eae4b7047358e3b6bd9325f857d43f77"  # the weights every measurement used
LICENCE = "Coqui Public Model License 1.0.0"
LICENCE_URL = f"https://huggingface.co/{REPO}/blob/{REVISION}/LICENSE.txt"
FILES = ("config.json", "model.pth", "vocab.json", "speakers_xtts.pth", "LICENSE.txt")
LANGUAGES = {"zh": "zh-cn"}  # XTTS's own codes, where they are not the plain ones
LIGHTER = "omnivoice (about 2.3 GB of GPU memory), or piper or pocket on the CPU"


def load_common():
    """The helpers the workers share, from ``_common.py`` next to this file."""
    path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "_common.py")
    spec = importlib.util.spec_from_file_location("forge_worker_common", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


common = load_common()


def _accepted() -> bool:
    """Whether the user has accepted the weights' licence: their own COQUI_TOS_AGREED=1, or
    the record setup wrote, which names the licence (an empty file does not)."""
    if os.environ.get("COQUI_TOS_AGREED") == "1":
        return True
    record = os.path.join(os.path.dirname(sys.prefix), "licence-accepted")
    if not os.path.isfile(record):
        return False
    with open(record, encoding="utf-8") as f:
        return LICENCE in f.read()


def _checkpoint() -> str:
    """A writable copy of the weights at ``REVISION``, next to this venv."""
    snapshot = common.snapshot("xtts", REPO, REVISION, allow_patterns=list(FILES))
    ckpt = os.path.join(os.path.dirname(sys.prefix), "ckpt")
    os.makedirs(ckpt, exist_ok=True)
    marker = os.path.join(ckpt, "REVISION")
    copied = open(marker, encoding="utf-8").read().strip() if os.path.exists(marker) else None
    if copied != REVISION:
        for name in FILES:
            dest = os.path.join(ckpt, name)
            shutil.copyfile(os.path.join(snapshot, name), dest + ".part")
            os.replace(dest + ".part", dest)
        with open(marker, "w", encoding="utf-8") as f:
            f.write(REVISION + "\n")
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

    if not _accepted():
        print(f"xtts: the {LICENCE} ({LICENCE_URL}) has not been accepted: read it, then run "
              "`forge setup-video --engine xtts --accept-licence`", file=sys.stderr)
        return 2
    if not os.path.isfile(args.voice):
        print(f"xtts: reference voice not found: {args.voice}", file=sys.stderr)
        return 1
    with open(args.jobs, encoding="utf-8") as f:
        jobs = json.load(f)
    if jobs and not args.lang:
        print("xtts: the model needs the language: give --lang (lang: in video.yaml)", file=sys.stderr)
        return 2
    language = LANGUAGES.get(args.lang, args.lang)

    import torch
    from TTS.tts.configs.xtts_config import XttsConfig
    from TTS.tts.models.xtts import Xtts

    device = common.device("xtts", args.device)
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
        common.seed(seed)
        start = time.perf_counter()
        with torch.inference_mode():
            out = model.inference(
                job["text"], language, gpt_cond, speaker, speed=args.speed,
                enable_text_splitting=False,
            )
        if gpu:
            torch.cuda.synchronize()
        compute_s = time.perf_counter() - start
        common.write_take("xtts", results, job, seed, out["wav"], rate, compute_s, load_s,
                          common.peak_vram_mb(gpu))
    return 0


if __name__ == "__main__":
    sys.exit(common.run(main, "xtts", LIGHTER))
