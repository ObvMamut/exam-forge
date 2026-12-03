"""Reference voices for the engines that clone a recording (``needs_reference``).

Each voice is a short public recording with its exact transcript. ``fetch_voice``
downloads it into ``cache_dir()/voices/<id>.wav`` (the transcript next to it in
``<id>.txt``) and checks its SHA-256; the repository holds no audio. The four voices
are French speakers of the CML-TTS dataset as published in ``kyutai/tts-voices``,
picked by measurement (clean, steady, 8.5 s each), and need the credit line below
wherever the narration is published: ``forge video assemble`` writes it into
``CREDITS.txt``.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from forge.video.engines import cache_dir
from forge.video.util import _download

# A fixed revision of kyutai/tts-voices, so the files never change under their hashes.
_KYUTAI = (
    "https://huggingface.co/kyutai/tts-voices/resolve/"
    "323332d33f997de8394f24a193e1a76df720e01a/cml-tts/fr"
)
_CC_BY = "CC BY 4.0 (CML-TTS dataset)"


def _credit(speaker: int, cleaned: bool) -> str:
    """The attribution CC BY 4.0 asks for: the source, the licence with its address, and
    the change made to the recording (Kyutai's ``_enhanced`` files are cleaned copies)."""
    return (
        f"Reference voice: French speaker {speaker} of the CML-TTS dataset (Oliveira et al., "
        f"2023, https://www.openslr.org/146/), "
        + ("cleaned by Kyutai and " if cleaned else "")
        + "published in https://huggingface.co/kyutai/tts-voices, CC BY 4.0 "
        "(https://creativecommons.org/licenses/by/4.0/)."
    )


@dataclass(frozen=True)
class VoiceInfo:
    id: str
    url: str
    transcript: str  # exactly what the recording says
    licence: str
    credit: str  # to publish with anything made in this voice
    sha256: str  # of the file at ``url``


VOICES: dict[str, VoiceInfo] = {
    v.id: v
    for v in (
        VoiceInfo(
            id="cml-fr-296-m",
            url=f"{_KYUTAI}/296_1028_000022-0001_enhanced.wav",
            transcript="Seigneur, lui répondit le sultan, je vous suis fort obligé de la "
            "bonne opinion que vous avez de moi.",
            licence=_CC_BY,
            credit=_credit(296, cleaned=True),
            sha256="ba89d56c2e8ad9e8f17767510e173b0c4bc98ecd3372d7676f477dc336cf88f7",
        ),
        VoiceInfo(
            id="cml-fr-2154-f",
            url=f"{_KYUTAI}/2154_2576_000020-0003.wav",
            transcript="L'affection jalouse d'une femme, cette affection ombrageuse, "
            "inquiète et charnelle, ne tolère point l'attachement vigoureux et franc.",
            licence=_CC_BY,
            credit=_credit(2154, cleaned=False),
            sha256="93117dc5e0e6fba48e48ceeaafec44b846b546b816d466a04858970bbd87922d",
        ),
        VoiceInfo(
            id="cml-fr-4724-m",
            url=f"{_KYUTAI}/4724_3731_000031-0001_enhanced.wav",
            transcript="D'où vient donc que son influence agit différemment sur ces deux "
            "hommes-ci ?",
            licence=_CC_BY,
            credit=_credit(4724, cleaned=True),
            sha256="04aac864a85570998a590393ec45ceaf6bac7ae5877d1c949abeee85e6c5f328",
        ),
        VoiceInfo(
            id="cml-fr-6318-f",
            url=f"{_KYUTAI}/6318_7016_000027-0002.wav",
            transcript="En disant ces mots, il saisit son pistolet, ajuste l'esprit, la "
            "balle part, frappe sa poitrine et roule à ses pieds.",
            licence=_CC_BY,
            credit=_credit(6318, cleaned=False),
            sha256="8439707dfa4136507851ba527bc97dbf15be3fcaa6999b0b7e395bb71d109d6c",
        ),
    )
}


# The voices of the engines that read in voices of their own (no reference recording),
# per language: what ``forge setup-video`` and ``forge video voice-test`` use by default.
NAMED_VOICES: dict[str, dict[str, str]] = {
    "piper": {"fr": "fr_FR-siwis-medium", "en": "en_US-lessac-medium"},
    "pocket": {"fr": "estelle"},
}


def voice_file(voice: str) -> Path:
    """Where a reference voice's WAV lives; its transcript is the ``.txt`` next to it."""
    return cache_dir() / "voices" / f"{voice}.wav"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch_voice(voice: str) -> Path:
    """Download ``voice`` into the cache unless it is there with the right hash, write its
    transcript next to it, and return the WAV's path."""
    if voice not in VOICES:
        raise SystemExit(f"unknown reference voice {voice!r}; known: {', '.join(VOICES)}")
    info = VOICES[voice]
    wav = voice_file(voice)
    if not (wav.exists() and _sha256(wav) == info.sha256):
        fetched = wav.with_name(wav.name + ".new")
        _download(info.url, fetched)
        if (digest := _sha256(fetched)) != info.sha256:
            fetched.unlink()
            raise SystemExit(f"{info.url}: SHA-256 {digest}, expected {info.sha256}: not used")
        fetched.replace(wav)
    transcript = wav.with_suffix(".txt")
    if not transcript.exists() or transcript.read_text(encoding="utf-8") != info.transcript + "\n":
        transcript.write_text(info.transcript + "\n", encoding="utf-8")
    return wav
