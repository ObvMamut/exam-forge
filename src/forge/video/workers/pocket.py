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
Weights: CC BY 4.0, at the revision the installed ``pocket-tts`` names in its config. The
voice ``estelle`` is Kyutai's own recording, CC0.
"""

import argparse
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time

MODEL = "french"


def load_common():
    """The helpers the workers share, from ``_common.py`` next to this file."""
    path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "_common.py")
    spec = importlib.util.spec_from_file_location("forge_worker_common", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


common = load_common()


def _join_threads() -> None:
    # generate_audio leaves a generation thread behind; if it is still inside a torch op
    # when the interpreter exits, the process aborts after writing every file.
    for thread in threading.enumerate():
        if thread is not threading.main_thread():
            thread.join(60)


def _ungated_config(directory: str) -> tuple[str, str]:
    """The packaged config, rewritten to name only the ungated weights; its path, and the
    weights' ``hf://<repo>/<file>@<revision>``."""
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
    return path, config["weights_path"]


def _not_cached(weights: str):
    """``NotCached`` naming ``hf://<org>/<repo>/<file>@<revision>`` as repo@revision."""
    where, _, revision = weights.removeprefix("hf://").partition("@")
    return common.not_cached("pocket", "/".join(where.split("/")[:2]), revision)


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

    from huggingface_hub.errors import LocalEntryNotFoundError
    from pocket_tts import TTSModel
    from pocket_tts.utils.utils import get_predefined_voice

    start = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="forge-pocket-") as tmp:
        config, weights = _ungated_config(tmp)
        try:
            model = TTSModel.load_model(config=config)
            voice = get_predefined_voice(language=MODEL, name=args.voice)
            state = model.get_state_for_audio_prompt(voice)
        except LocalEntryNotFoundError:
            raise _not_cached(weights) from None
    rate = model.sample_rate
    load_s = time.perf_counter() - start
    for job in jobs:
        seed = int(job.get("seed", args.seed))
        common.seed(seed)
        start = time.perf_counter()
        audio = model.generate_audio(state, job["text"], copy_state=True)
        _join_threads()
        compute_s = time.perf_counter() - start
        common.write_take("pocket", results, job, seed, audio.detach().cpu().float().numpy(),
                          rate, compute_s, load_s, 0)
    return 0


if __name__ == "__main__":
    sys.exit(common.run(main, "pocket"))
