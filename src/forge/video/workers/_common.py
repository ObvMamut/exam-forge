"""What the engine workers share; each loads this file by its path (``load_common`` in the
worker), since a worker runs in its engine's venv and never imports ``forge``.

numpy, soundfile and torch are imported inside the functions: the worker has already
imported them by then, and this file stays importable anywhere.
"""

import json
import random
import sys
import traceback

SILENT = 1e-3  # peak below -60 dBFS: nothing was said


def seed(value: int) -> None:
    """Seed every generator a take can draw from."""
    import numpy as np
    import torch

    random.seed(value)
    np.random.seed(value)
    torch.manual_seed(value)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(value)


def device(engine: str, requested: str | None) -> str:
    """``requested``, else the first GPU, else the CPU, said on stderr: on the CPU these
    models take several times the length of the speech."""
    import torch

    if requested:
        return requested
    if torch.cuda.is_available():
        return "cuda:0"
    print(f"{engine}: no usable GPU (CUDA): running on the CPU, where a lecture takes hours",
          file=sys.stderr)
    return "cpu"


def peak_vram_mb(gpu: bool) -> int:
    import torch

    return round(torch.cuda.max_memory_allocated() / 2**20) if gpu else 0


def write_take(engine: str, results, job: dict, take_seed: int, audio, rate: int,
               compute_s: float, load_s: float, peak_mb: int) -> None:
    """Write one take as 16-bit PCM mono and print its result line. A take that came out
    empty or silent is written as half a second of silence, with ``"empty": true``."""
    import numpy as np
    import soundfile as sf

    y = np.asarray(audio, dtype=np.float32).reshape(-1)
    empty = y.size == 0 or not np.isfinite(y).all() or float(np.abs(y).max()) < SILENT
    if empty:
        print(f"{engine}: empty take for {job['out']} (seed {take_seed})", file=sys.stderr)
        y = np.zeros(rate // 2, dtype=np.float32)
    sf.write(job["out"], np.clip(y, -1, 1), rate, subtype="PCM_16")
    print(json.dumps({
        "out": job["out"], "seconds": round(y.size / rate, 3), "compute_s": round(compute_s, 3),
        "load_s": round(load_s, 1), "seed": take_seed, "empty": empty, "peak_vram_mb": peak_mb,
    }), file=results, flush=True)


def run(main, engine: str, lighter: str) -> int:
    """``main()``; when the GPU runs out of memory, the traceback and then one line naming
    ``lighter``, the engines that need less."""
    try:
        return main()
    except Exception as exc:
        torch = sys.modules.get("torch")
        if torch is None or not isinstance(exc, torch.cuda.OutOfMemoryError):
            raise
        sys.stdout.flush()  # what the library printed (stdout goes to stderr) comes first
        traceback.print_exc()
        print(f"{engine}: out of GPU memory: close what else uses the GPU, or use a lighter "
              f"engine: {lighter}", file=sys.stderr)
        return 1
