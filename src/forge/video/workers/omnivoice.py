"""OmniVoice engine worker (k2-fsa): one WAV per job, in a cloned voice.

The contract is in ``forge/video/engines.py``. It runs with the Python of its own venv,
where ``omnivoice`` is installed, and so never imports ``forge``.

- ``--voice`` is the path of the reference WAV; its exact transcript is the ``.txt`` next
  to it (given that, OmniVoice never loads its own speech recogniser).
- ``--speed`` is OmniVoice's own pace factor (higher is faster): it divides the length
  the model plans for each sentence.
- ``--lang`` is the language code (``fr``); without it the model reads in its
  language-agnostic mode.
- ``--num-step`` is the number of decoding steps: 16 by default, half the model's own 32.
  What that rests on, measured on an RTX 3050 Laptop (4 GB) with voice cml-fr-296-m at
  speed 1.1, on eight test sentences x three seeds:
  - Compute is halved: 0.28 s of GPU per second of audio at 16 steps, 0.54 at 32.
  - The UTMOS22 naturalness predictor averages 3.81, 3.79 and 3.77 at 32, 24 and 16 steps.
  - Paired against 32 steps, every predictor's 95 % interval for 16 steps contains 0:
    UTMOS22 -0.04 (-0.13 to +0.04), NISQA-TTS -0.02 (-0.16 to +0.12), DNSMOS -0.00
    (-0.05 to +0.05). 16 steps is not shown worse, and not shown equivalent either.
  The transcript check cannot settle it: its pass counts are not monotone in steps or
  speed, and one sentence drives them.
- A take that comes out empty or silent (OmniVoice does this now and then on a one-word
  sentence) is written as half a second of silence and reported with ``"empty": true``:
  the transcript check fails it and the next seed is tried.

The model runs on the GPU in fp16 when there is one (about 2.3 GB at most), else on the
CPU in fp32. Weights: k2-fsa/OmniVoice at the revision ``REVISION``, CC BY-NC,
non-commercial use only; the audio tokenizer in it is under the Boson Higgs Audio 2
Community License.
"""

import argparse
import importlib.util
import json
import os
import sys
import time

# The reference encoder needs room on a 4 GB GPU; see also inference_mode below.
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

# This script is named like the package it drives: take its directory off the
# import path, or `import omnivoice` would import this file.
_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path = [p for p in sys.path if os.path.realpath(p or os.curdir) != _HERE]

REPO = "k2-fsa/OmniVoice"
REVISION = "3fc979d1cd72492cd679c5ac2611e0d7ac047ba1"  # the weights every measurement used
NUM_STEP = 16  # see --num-step in the docstring
LIGHTER = "piper or pocket, on the CPU"


def load_common():
    """The helpers the workers share, from ``_common.py`` next to this file."""
    path = os.path.join(_HERE, "_common.py")
    spec = importlib.util.spec_from_file_location("forge_worker_common", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


common = load_common()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--voice", required=True, help="reference WAV, with its transcript in the .txt next to it")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--speed", type=float, required=True, help="higher is faster")
    parser.add_argument("--lang", help="language code, e.g. fr")
    parser.add_argument("--num-step", type=int, default=NUM_STEP, help="decoding steps")
    parser.add_argument("--device", help="torch device (default: cuda:0 when there is a GPU, else cpu)")
    parser.add_argument("jobs", help="JSON list of {text, out, seed?}")
    args = parser.parse_args()
    # stdout carries the result lines only: whatever else writes to fd 1 goes to stderr.
    results = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)

    transcript = os.path.splitext(args.voice)[0] + ".txt"
    if not (os.path.isfile(args.voice) and os.path.isfile(transcript)):
        print(f"omnivoice: reference voice not found: {args.voice} and {transcript}", file=sys.stderr)
        return 1
    with open(transcript, encoding="utf-8") as f:
        ref_text = f.read().strip()
    with open(args.jobs, encoding="utf-8") as f:
        jobs = json.load(f)

    import torch
    from huggingface_hub import snapshot_download
    from omnivoice import OmniVoice

    device = common.device("omnivoice", args.device)
    gpu = device.startswith("cuda")
    start = time.perf_counter()
    model = OmniVoice.from_pretrained(
        snapshot_download(REPO, revision=REVISION), device_map=device,
        dtype=torch.float16 if gpu else torch.float32,
    )
    # Upstream encodes the reference with autograd on, which runs a 4 GB GPU out of memory.
    with torch.inference_mode():
        prompt = model.create_voice_clone_prompt(ref_audio=args.voice, ref_text=ref_text)
    rate = model.sampling_rate
    load_s = time.perf_counter() - start
    if gpu:
        torch.cuda.reset_peak_memory_stats()
    for job in jobs:
        seed = int(job.get("seed", args.seed))
        common.seed(seed)
        start = time.perf_counter()
        with torch.inference_mode():
            audio = model.generate(
                text=job["text"], language=args.lang, voice_clone_prompt=prompt,
                num_step=args.num_step, speed=args.speed,
            )
        if gpu:
            torch.cuda.synchronize()
        compute_s = time.perf_counter() - start
        common.write_take("omnivoice", results, job, seed, audio[0], rate, compute_s, load_s,
                          common.peak_vram_mb(gpu))
    return 0


if __name__ == "__main__":
    sys.exit(common.run(main, "omnivoice", LIGHTER))
