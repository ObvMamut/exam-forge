"""Fake transcriber worker for the tests: the transcriber contract, no forge import.

A clip ``<dir>/<key>.<anything>.wav`` is heard as the text the fake engine stored in
``<dir>/<key>.json``, unless ``$FAKE_HEARD`` plants another: it is a JSON object
``{"<spoken text>": {"<seed>": "<heard text>"}}``. It refuses a clip that is not
48 kHz mono 16-bit, so the tests also prove that finished clips are checked.
``FAKE_TRANSCRIBER_CRASH_SEED=<seed>`` makes it exit 4 on a clip made with that seed.
"""

import argparse
import json
import os
import sys
import wave


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lang", required=True)
    parser.add_argument("--model", default="medium")
    parser.add_argument("jobs")
    args = parser.parse_args()
    with open(args.jobs, encoding="utf-8") as f:
        jobs = json.load(f)
    planted = json.loads(os.environ.get("FAKE_HEARD") or "{}")
    crash_seed = os.environ.get("FAKE_TRANSCRIBER_CRASH_SEED")
    for job in jobs:
        wav = job["wav"]
        with wave.open(wav, "rb") as w:
            if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (48000, 1, 2):
                print(f"fake transcriber: {wav} is not 48 kHz mono 16-bit", file=sys.stderr)
                return 3
        key = os.path.basename(wav).split(".")[0]
        with open(os.path.join(os.path.dirname(wav), key + ".json"), encoding="utf-8") as f:
            stored = json.load(f)
        if str(stored["seed"]) == crash_seed:
            print(f"fake transcriber: planted crash on seed {crash_seed}", file=sys.stderr)
            return 4
        heard = planted.get(stored["text"], {}).get(str(stored["seed"]), stored["text"])
        print(json.dumps({"wav": wav, "text": heard}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
