"""Fake TTS engine worker for the tests: the engine worker contract, no forge import.

For each job it writes a tone lasting 0.06 s per character of the text, at 22.05 kHz: its
pitch is 220 Hz plus 110 Hz per character of the voice's name (up to 12), so each voice
can be told apart, and it is 12 dB quieter for a voice whose name holds "quiet". It
stores ``{"text", "seed"}`` next to the WAV (``<out stem>.json``) for the fake
transcriber, and appends one JSON line per job (text, seed, voice, speed, lang, and
num_step when ``--num-step`` is given) to ``$FAKE_ENGINE_LOG`` when set.
``FAKE_ENGINE_FAIL=1`` makes it exit 3 before writing anything.
``FAKE_ENGINE_SILENT`` plants silent takes, as a real worker writes them (0.5 s of zeros,
``"empty": true``): a JSON object ``{"<text>": [<seed>, ...]}``.
"""

import argparse
import json
import math
import os
import sys
import wave
from array import array

RATE = 22050


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--voice", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--speed", type=float, required=True)
    parser.add_argument("--lang")
    parser.add_argument("--num-step", type=int)
    parser.add_argument("jobs")
    args = parser.parse_args()
    if os.environ.get("FAKE_ENGINE_FAIL") == "1":
        print("fake engine: planted failure", file=sys.stderr)
        return 3
    with open(args.jobs, encoding="utf-8") as f:
        jobs = json.load(f)
    log = os.environ.get("FAKE_ENGINE_LOG")
    silent = json.loads(os.environ.get("FAKE_ENGINE_SILENT") or "{}")
    amplitude = 4000 if "quiet" in args.voice else 16000
    pitch = 220 + 110 * min(len(args.voice), 12)
    for job in jobs:
        seed = job.get("seed", args.seed)
        empty = seed in silent.get(job["text"], [])
        n = round((0.5 if empty else 0.06 * len(job["text"])) * RATE)
        samples = array(
            "h", (0 if empty else int(amplitude * math.sin(2 * math.pi * pitch * i / RATE))
                  for i in range(n))
        )
        if sys.byteorder == "big":
            samples.byteswap()
        with wave.open(job["out"], "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(samples.tobytes())
        sidecar = os.path.splitext(job["out"])[0] + ".json"
        with open(sidecar, "w", encoding="utf-8") as f:
            json.dump({"text": job["text"], "seed": seed}, f)
        if log:
            entry = {"text": job["text"], "seed": seed,
                     "voice": args.voice, "speed": args.speed, "lang": args.lang}
            if args.num_step is not None:
                entry["num_step"] = args.num_step
            with open(log, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        result = {"out": job["out"], "seconds": n / RATE}
        if empty:
            result["empty"] = True
        print(json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
