"""Narration synthesis: one clip per scene, then ``durations.json``."""

from __future__ import annotations

import json
import sys
import wave
from pathlib import Path

from forge.video.setup import voice_paths
from forge.video.spec import load_spec
from forge.video.util import _fresh, _partial


def tts(project: Path) -> int:
    project = project.resolve()
    spec = load_spec(project)
    onnx, config = voice_paths(spec.voice)
    if not (onnx.exists() and config.exists()):
        print(f"voice {spec.voice} not found: run `forge setup-video --voice {spec.voice}`", file=sys.stderr)
        return 1
    from piper import PiperVoice, SynthesisConfig

    # Piper's pace is its length_scale (higher is slower). The default speed
    # keeps the voice's own default. Task 3 replaces this with the worker.
    length_scale = None if spec.speed == 1.0 else 1 / spec.speed
    syn_config = SynthesisConfig(length_scale=length_scale)
    voice = None
    (project / "audio").mkdir(exist_ok=True)
    durations: dict[str, float] = {}
    for scene in spec.scenes:
        wav = project / "audio" / f"{scene.id}.wav"
        if not _fresh(wav, project / "video.yaml"):
            voice = voice or PiperVoice.load(onnx, config_path=config)
            print(f"tts: {scene.id}")
            tmp = _partial(wav)
            with wave.open(str(tmp), "wb") as out:
                voice.synthesize_wav(scene.narration, out, syn_config=syn_config)
            tmp.replace(wav)
        with wave.open(str(wav), "rb") as w:
            durations[scene.id] = round(w.getnframes() / w.getframerate(), 3)
    path = project / "durations.json"
    text = json.dumps(durations, indent=2) + "\n"
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")
    return 0
