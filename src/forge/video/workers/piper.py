"""Piper engine worker: one WAV per job (the contract is in ``forge/video/engines.py``).

It runs with the Python of its own venv, where ``piper-tts`` is installed, and so never
imports ``forge``. ``--voice`` is the path of the voice's ``.onnx``; its config is the
``.onnx.json`` next to it, and the voice sets the language, so ``--lang`` is ignored.
``--seed`` (and a job's ``seed``) has no effect: piper draws its noise inside the ONNX
model, so a retry is a fresh draw anyway.
"""

import argparse
import json
import os
import sys
import wave

# This script is named like the package it drives: take its directory off the
# import path, or `import piper` would import this file.
_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path = [p for p in sys.path if os.path.realpath(p or os.curdir) != _HERE]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--voice", required=True, help="path of the voice .onnx")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--speed", type=float, required=True, help="higher is faster")
    parser.add_argument("--lang", help="ignored: the voice sets the language")
    parser.add_argument("jobs", help="JSON list of {text, out, seed?}")
    args = parser.parse_args()
    # stdout carries the result lines only: whatever else writes to fd 1 (the
    # library, onnxruntime) goes to stderr.
    results = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)

    from piper import PiperVoice, SynthesisConfig

    with open(args.jobs, encoding="utf-8") as f:
        jobs = json.load(f)
    voice = PiperVoice.load(args.voice, config_path=args.voice + ".json")
    # Piper's pace is its length_scale (higher is slower): 1 / speed. Speed 1
    # keeps the voice's own length_scale.
    syn_config = SynthesisConfig(length_scale=None if args.speed == 1.0 else 1 / args.speed)
    for job in jobs:
        with wave.open(job["out"], "wb") as out:
            voice.synthesize_wav(job["text"], out, syn_config=syn_config)
        with wave.open(job["out"], "rb") as w:
            seconds = w.getnframes() / w.getframerate()
        print(json.dumps({"out": job["out"], "seconds": round(seconds, 3)}), file=results, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
