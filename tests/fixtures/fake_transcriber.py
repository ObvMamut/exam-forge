"""Fake transcriber worker for the tests: the transcriber contract, no forge import.

A clip ``<dir>/<key>.<anything>.wav`` is heard as the text the fake engine stored in
``<dir>/<key>.json`` (or ``<dir>/../raw/<key>.json`` for a cached clip), unless
``$FAKE_HEARD`` plants another: it is a JSON object
``{"<spoken text>": {"<seed>": "<heard text>"}}``. Each word heard starts 0.06 s per
character into the text, as long as the fake engine's tone lasts.
``$FAKE_TRANSCRIBER_LOG``, when set, gets one line per clip heard. It refuses a clip that is not
48 kHz mono 16-bit, so the tests also prove that finished clips are checked.
``FAKE_TRANSCRIBER_CRASH_SEED=<seed>`` makes it exit 4 on a clip made with that seed.
"""

import argparse
import json
import os
import re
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
        stored_path = os.path.join(os.path.dirname(wav), key + ".json")
        if not os.path.exists(stored_path):
            stored_path = os.path.join(os.path.dirname(wav), "..", "raw", key + ".json")
        with open(stored_path, encoding="utf-8") as f:
            stored = json.load(f)
        if os.environ.get("FAKE_TRANSCRIBER_LOG"):
            with open(os.environ["FAKE_TRANSCRIBER_LOG"], "a", encoding="utf-8") as log:
                log.write(wav + "\n")
        if str(stored["seed"]) == crash_seed:
            print(f"fake transcriber: planted crash on seed {crash_seed}", file=sys.stderr)
            return 4
        heard = planted.get(stored["text"], {}).get(str(stored["seed"]), stored["text"])
        words = [[m.group(), round(0.06 * m.start(), 3)] for m in re.finditer(r"\S+", heard)]
        print(json.dumps({"wav": wav, "text": heard, "words": words}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
