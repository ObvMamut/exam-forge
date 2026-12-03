"""Transcriber worker (faster-whisper on the CPU): what is heard in each WAV.

The contract is in ``forge/video/engines.py``: ``--lang L jobs.json`` with
``[{"wav": path}]``; one ``{"wav", "text", "words"}`` JSON line per job, ``words``
holding ``[word, start in seconds]`` for each word heard. It runs with the Python
of its own venv, where ``faster-whisper`` is installed, and so never imports ``forge``.
The model is loaded even for an empty job list, which downloads it on first use:
``forge setup-video`` relies on that.
"""

import argparse
import json
import os
import sys


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lang", required=True, help="language code, e.g. fr")
    parser.add_argument("--model", default="medium", help="faster-whisper model name")
    parser.add_argument("jobs", help="JSON list of {wav}")
    args = parser.parse_args()
    # stdout carries the result lines only: whatever else writes to fd 1 goes
    # to stderr.
    results = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)

    from faster_whisper import WhisperModel
    from huggingface_hub.errors import LocalEntryNotFoundError

    with open(args.jobs, encoding="utf-8") as f:
        jobs = json.load(f)
    try:
        model = WhisperModel(args.model, device="cpu", compute_type="int8")
    except LocalEntryNotFoundError:
        # Offline, huggingface_hub's own message would advise going online.
        print(f"whisper: the transcriber's model ({args.model}) is not in the local cache: run "
              "`forge setup-video`", file=sys.stderr)
        return 1
    for job in jobs:
        segments, _info = model.transcribe(job["wav"], language=args.lang, word_timestamps=True)
        segments = list(segments)
        text = "".join(segment.text for segment in segments).strip()
        words = [[w.word.strip(), round(w.start, 3)]
                 for segment in segments for w in (segment.words or []) if w.word.strip()]
        print(json.dumps({"wav": job["wav"], "text": text, "words": words}, ensure_ascii=False),
              file=results, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
