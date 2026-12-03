"""Tests for the voice core: engines, workers, transcript check, tts and assembly.

Synthesis goes through the fake workers in ``tests/fixtures`` (registered with
``FORGE_TTS_ENGINE_PATH``); ffmpeg runs for real on the clips they write.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import wave
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from forge.video import engines, qc
from forge.video.spec import read_timings

FIXTURES = Path(__file__).parent / "fixtures"
WORKERS = Path(__file__).parent.parent / "src" / "forge" / "video" / "workers"
needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="needs ffmpeg and ffprobe",
)


# --- fixtures and helpers ------------------------------------------------------


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """Fake engine ``fake`` and fake transcriber; returns the engine's job log."""
    log = tmp_path / "engine.log"
    monkeypatch.setenv(
        "FORGE_TTS_ENGINE_PATH",
        f"fake={sys.executable}:{FIXTURES / 'fake_engine.py'},"
        f"whisper={sys.executable}:{FIXTURES / 'fake_transcriber.py'}",
    )
    monkeypatch.setenv("FAKE_ENGINE_LOG", str(log))
    monkeypatch.setenv("FORGE_TTS_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("FAKE_HEARD", raising=False)
    monkeypatch.delenv("FAKE_ENGINE_FAIL", raising=False)
    return log


@pytest.fixture
def stepped(fake, monkeypatch):
    """The fake engine registered as ``omnivoice``, which keeps omnivoice's step count;
    returns the engine's job log."""
    monkeypatch.setenv(
        "FORGE_TTS_ENGINE_PATH",
        f"omnivoice={sys.executable}:{FIXTURES / 'fake_engine.py'},"
        f"whisper={sys.executable}:{FIXTURES / 'fake_transcriber.py'}",
    )
    return fake


def _jobs(log: Path) -> list[dict]:
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def _project(d: Path, scenes: list[dict], extra: str = "") -> Path:
    d.mkdir(parents=True, exist_ok=True)
    data = {"title": "STAT101 test", "engine": "fake", "voice": "fr_FR-fake", "scenes": scenes}
    text = json.dumps(data, ensure_ascii=False)  # JSON is YAML
    if extra:
        text = text[:-1] + ", " + extra + "}"
    (d / "video.yaml").write_text(text, encoding="utf-8")
    return d


def _scene(id_: str, narration: str, chapter: str | None = None) -> dict:
    scene = {"id": id_, "cls": "S", "narration": narration}
    if chapter:
        scene["chapter"] = chapter
    return scene


def _frames(path: Path) -> int:
    with wave.open(str(path), "rb") as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (48000, 1, 2)
        return w.getnframes()


def _key(
    spoken: str, engine="fake", voice="fr_FR-fake", seed=1234, speed=1.0, lang="fr", revision="",
    steps=None,
) -> str:
    """A clip's cache key; ``revision`` is the engine's (none for a FORGE_TTS_ENGINE_PATH one),
    ``steps`` a step count other than the engine's default (the default is not in the key)."""
    engine = f"{engine}|{revision}" + (f"|steps={steps}" if steps is not None else "")
    raw = f"{engine}|{voice}|{seed}|{speed}|{lang or ''}|{spoken}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _tts(project: Path, *args: str) -> int:
    from forge.cli import main

    return main(["video", "tts", *args, str(project)])


TWO_SCENES = [
    _scene("intro", "Bonjour à tous. On commence."),
    _scene("suite", "Voici la suite. Et la fin du cours."),
]


# --- qc: tokens, numbers, WER -----------------------------------------------------


def _words(text: str, lang: str = "fr") -> list[str]:
    found = qc.tokens(text, lang)
    assert all(t.kind == "word" for t in found)
    return [t.word for t in found]


def _values(text: str, lang: str = "fr") -> list[str]:
    """The numbers, minus signs and powers of ``text``: "-", "^" or the value."""
    return [
        {"minus": "-", "power": "^"}.get(t.kind) or f"{t.value.normalize():f}"
        for t in qc.tokens(text, lang) if t.kind != "word"
    ]


def test_tokens_fold_case_accents_punctuation_apostrophes_and_hyphens():
    assert _words("L'écart-type, c’est ça !") == ["l", "ecart", "type", "c", "est", "ca"]
    assert _words("  Œuvre « déjà » vue…  ") == ["oeuvre", "deja", "vue"]
    assert _words("Y a-t-il des biais ?") == ["y", "a", "t", "il", "des", "biais"]
    assert _words("Y a-t'il des biais ?") == ["y", "a", "t", "il", "des", "biais"]
    assert _words("Va-t-on y arriver ?") == ["va", "t", "on", "y", "arriver"]
    assert _words("yt, Xn, xi, ξ, ksi, si") == ["y", "t", "x", "n", "xi", "xi", "xi", "si"]


@pytest.mark.parametrize("n, words", [
    (71, "soixante et onze"),
    (80, "quatre-vingts"),
    (91, "quatre-vingt-onze"),
    (200, "deux cents"),
    (291, "deux cent quatre-vingt-onze"),
    (1000, "mille"),
    (21, "vingt et un"),
    (81, "quatre-vingt-un"),
    (17, "dix-sept"),
    (101, "cent un"),
    (80_000, "quatre-vingt mille"),
    (200_000, "deux cent mille"),
    (21_291, "vingt et un mille deux cent quatre-vingt-onze"),
    (0, "zéro"),
])
def test_french_number_words(n, words):
    assert qc.number_words(n, "fr") == words


@pytest.mark.parametrize("n, words", [
    (0, "zero"), (13, "thirteen"), (40, "forty"), (291, "two hundred ninety-one"),
    (1000, "one thousand"), (120_005, "one hundred twenty thousand five"),
])
def test_english_number_words(n, words):
    assert qc.number_words(n, "en") == words


def test_digits_and_words_read_as_the_same_tokens():
    written = "La somme vaut deux cent quatre-vingt-onze, soit mille moins sept cent neuf."
    heard = "La somme vaut 291, soit 1 000 moins 709."
    assert qc.tokens(heard, "fr") == qc.tokens(written, "fr")

    def num(value):
        return qc.Token("num", value=Decimal(value))

    assert qc.tokens("It costs 1,000 dollars.", "en") == [
        qc.Token("word", "it"), qc.Token("word", "costs"), num(1000), qc.Token("word", "dollars"),
    ]
    # Other languages compare digits as digits.
    assert qc.tokens("Es kostet 291 Euro.", "de") == [
        qc.Token("word", "es"), qc.Token("word", "kostet"), num(291), qc.Token("word", "euro"),
    ]


_OK = dict(max_wer=0.2, rate=10.0, median_rate=10.0)


@pytest.mark.parametrize("lang, written, heard", [
    ("fr", "Le seuil vaut trente pour cent.", "Le seuil vaut 30 %."),
    ("en", "The correlation is zero point four five.", "The correlation is 0.45."),
    ("en", "About thirty percent.", "About 30%."),
    ("fr", "Soit cinq pour cent.", "Soit 5 %."),
    ("fr", "La moyenne vaut zéro virgule quarante-cinq.", "La moyenne vaut 0,45."),
    ("fr", "L'écart type vaut un virgule zéro huit.", "L'écart-type vaut 1,08."),
    ("fr", "Le quantile vaut un virgule quatre-vingt-seize.", "Le quantile vaut 1,96."),
    ("fr", "Avec n égal à deux cent quatre-vingt-onze.", "Avec n égal à 291."),
    # Both readings of a French decimal part, and a decimal point.
    ("fr", "Soit zéro virgule quatre cinq.", "Soit 0,45."),
    ("fr", "On trouve zéro virgule quarante-cinq.", "On trouve 0.45."),
    ("fr", "Soit trois pour mille.", "Soit 3 ‰."),
    ("en", "Three per mille.", "3‰."),
    ("fr", "Le premier et la première, puis le deuxième.", "Le 1er et la 1re, puis le 2e."),
    ("fr", "La première ligne et la vingt et unième.", "La 1ère ligne et la 21ème."),
    ("fr", "Les deuxièmes valeurs.", "Les 2es valeurs."),
    ("en", "The first, second, third and fourth rows.", "The 1st, 2nd, 3rd and 4th rows."),
    ("en", "The twenty-first and the ninetieth.", "The 21st and the 90th."),
    ("fr", "La température vaut moins trois.", "La température vaut −3."),
    ("fr", "Il vaut moins zéro virgule cinq.", "Il vaut -0,5."),
    ("en", "It is minus three.", "It is -3."),
    ("fr", "Il y a deux mille cinq cents cas.", "Il y a 2\u202f500 cas."),
    ("fr", "Soit mille virgule cinq.", "Soit 1 000,5."),
    ("en", "One thousand point two five.", "1,000.25."),
])
def test_numbers_heard_as_digits_pass_the_check(lang, written, heard):
    assert qc.check_clip([written], heard, lang, **_OK) == (0.0, None)


def test_a_wrong_number_fails_whatever_the_sentence_length():
    wer, reason = qc.check_clip(
        ["Le seuil vaut trente pour cent."], "Le seuil vaut 13 %.", "fr", **_OK
    )
    assert wer < 0.2 and reason == "numbers differ: expected 30 %, heard 13 %"
    assert qc.check_clip(["Trente pour cent."], "13 %.", "fr", **_OK)[1].startswith("numbers")
    assert qc.check_clip(["Soit zéro virgule quarante-cinq."], "Soit 0,54.", "fr", **_OK)[1] == (
        "numbers differ: expected 0,45, heard 0,54"
    )
    assert qc.check_clip(["Il vaut moins trois."], "Il vaut 3.", "fr", **_OK)[1] == (
        "numbers differ: expected -3, heard 3"
    )


_SENTENCE = "La moyenne vaut douze et l'écart type vaut trois."


@pytest.mark.parametrize("lang, written, heard, reason", [
    ("fr", _SENTENCE, "La moyenne vaut 12 et l'écart-type vaut 3.", None),
    ("fr", _SENTENCE, "La moyenne vaut 13 et l'écart-type vaut 3.",
     "numbers differ: expected 12, 3, heard 13, 3"),
    ("fr", _SENTENCE, "La moyenne vaut 12 et l'écart-type vaut.",
     "numbers differ: expected 12, 3, heard 12"),
    ("fr", _SENTENCE, "La moyenne vaut 12 et l'écart-type vaut 3 et 4.",
     "numbers differ: expected 12, 3, heard 12, 3, 4"),
    # "un"/"une" is always the number 1: an article heard as 1 passes, a dropped one fails.
    ("fr", "On tire un échantillon de taille dix.", "On tire un échantillon de taille 10.", None),
    ("fr", "On tire un échantillon de taille dix.", "On tire 1 échantillon de taille 10.", None),
    ("fr", "Il y a une seule racine.", "Il y a une seule racine.", None),
    ("fr", "Il y a une seule racine en x.", "Il y a 2 seules racines en x.",
     "numbers differ: expected 1, heard 2"),
    ("fr", "On ajoute un et on garde le reste.", "On ajoute 1 et on garde le reste.", None),
    ("fr", "Il reste donc vingt et un cas.", "Il reste donc 21 cas.", None),
    # French numbers the transcriber writes apart are one number where the grammar
    # allows it ("20 et 1" is vingt et un), never where it does not ("20 et 2").
    ("fr", "Il reste donc vingt et un cas.", "Il reste donc 20 et 1 cas.", None),
    ("fr", "Il reste donc vingt et un cas.", "Il reste donc 20 et 2 cas.",
     "numbers differ: expected 21, heard 20, 2"),
    ("fr", "La pente vaut un virgule cinq ici.", "La pente vaut 1,5 ici.", None),
    ("fr", "On pose x un égal à trois.", "On pose x1 égal à 3.", None),
    ("fr", "Puis trois moins deux font un.", "Puis 3 - 2 font 1.", None),
    ("fr", "C'est la deuxième ligne du tableau.", "C'est la 3e ligne du tableau.",
     "numbers differ: expected 2, heard 3"),
    ("en", "The mean is twelve and the variance is three.",
     "The mean is 12 and the variance is 3.", None),
    ("en", "The mean is twelve and the variance is three.",
     "The mean is 13 and the variance is 3.", "numbers differ: expected 12, 3, heard 13, 3"),
    ("en", "The mean is 12 and the variance is 3.",
     "The mean is twelve and the variance is three.", None),
    ("en", "We draw a sample and one more of size ten.",
     "We draw a sample and one more of size 10.", None),
    ("en", "Take the second row.", "Take the 3rd row.",
     "numbers differ: expected 2, heard 3"),
])
def test_numbers_must_match(lang, written, heard, reason):
    assert qc.check_clip([written], heard, lang, **_OK)[1] == reason


_QUANTILE = "Le quantile vaut moins un virgule quatre-vingt-seize."


@pytest.mark.parametrize("lang, written, heard, reason", [
    # A minus is its own element: "n moins un" is [-, 1], as "n-1" and "n − 1" are.
    ("fr", "n moins un", "n-1", None),
    ("fr", "n moins un", "n - 1", None),
    ("fr", "n moins un", "n − 1", None),
    ("fr", "La loi de Student à n moins deux degrés de liberté",
     "La loi de Student à n-2 degrés de liberté", None),
    ("fr", _QUANTILE, "Le quantile vaut -1,96.", None),
    ("fr", _QUANTILE, "Le quantile vaut −1,96.", None),
    ("fr", _QUANTILE, "Le quantile vaut 1,96.", "numbers differ: expected -1,96, heard 1,96"),
    ("fr", "On garde n moins un.", "On garde n.", "numbers differ: expected -1, heard none"),
    ("fr", "plus ou moins deux écarts types", "± 2 écarts-types", None),
    ("fr", "plus ou moins deux écarts types", "Plus ou moins 2 écarts types", None),
    ("en", "We divide by n minus one.", "We divide by n-1.", None),
    ("en", "Plus or minus two standard deviations.", "± 2 standard deviations.", None),
    ("fr", "plus ou moins un virgule quatre-vingt-seize", "+/- 1,96", None),
    ("fr", "plus ou moins un virgule quatre-vingt-seize", "+-1,96", None),
    ("en", "plus or minus two", "+/- 2", None),
    # A dash after a bracket or an accented letter (x barre, theta hat) is a minus.
    ("fr", "x barre moins mu", "x̄ - μ", None),
    ("fr", "x barre moins mu", "(X barre - mu)", None),
    ("fr", "thêta chapeau moins thêta", "θ chapeau - θ", None),
    ("fr", "On calcule y i moins y chapeau i pour chaque observation.",
     "On calcule yi - ŷi pour chaque observation.", None),
    ("en", "theta hat minus theta", "theta hat - theta", None),
    # A power is its own element: ² and « au carré » are [^, 2], ³ and « cube » [^, 3].
    ("fr", "R carré vaut zéro virgule neuf", "R² vaut 0,9", None),
    ("fr", "sigma carré", "σ²", None),
    ("fr", "x au carré", "x²", None),
    ("fr", "dix puissance trois", "10³", None),
    ("fr", "dix au cube", "10³", None),
    ("fr", "dix puissance moins trois", "10⁻³", None),
    ("fr", "dix puissance six", "10⁶", None),
    ("fr", "On trouve dix puissance quatre.", "On trouve 10³.",
     "numbers differ: expected 10, ^4, heard 10, ^3"),
    ("fr", "dix puissance moins trois", "dix moins trois",
     "numbers differ: expected 10, ^-3, heard 10, -3"),
    ("fr", "dix puissance moins trois", "10 - 3", "numbers differ: expected 10, ^-3, heard 10, -3"),
    ("fr", "dix puissance trois", "10 3", "numbers differ: expected 10, ^3, heard 10, 3"),
    ("fr", "sigma au carré", "σ2", "numbers differ: expected ^2, heard 2"),
    ("fr", "sigma deux", "σ²", "numbers differ: expected 2, heard ^2"),
    # The khi-deux (chi-squared) test: its 2 is part of the name, written χ² or χ2.
    ("fr", "le test du khi deux", "le test du χ²", None),
    ("fr", "le test du khi carré", "le test du χ2", None),
    ("en", "the chi-squared test", "the χ² test", None),
    ("en", "the chi square test", "the χ² test", None),
    ("fr", "Soit z égal x moins mu.", "Soit z égal x mu.",
     "numbers differ: expected minus, heard none"),
    ("en", "Then x squared and y cubed.", "Then x² and y³.", None),
    ("en", "Ten to the power six.", "10⁶.", None),
    # un/une/one is the number 1 wherever it stands.
    ("fr", "Le biais vaut un.", "Le biais vaut.", "numbers differ: expected 1, heard none"),
    ("fr", "Le poids vaut deux.", "Le poids vaut deux un.",
     "numbers differ: expected 2, heard 2, 1"),
    ("fr", "Le biais vaut un.", "Le biais vaut 1.", None),
    ("fr", "Il en reste un ou deux.", "Il en reste deux.",
     "numbers differ: expected 1, 2, heard 2"),
    ("fr", "x un et x deux", "x1 et x2", None),
    ("en", "The bias is one.", "The bias is.", "numbers differ: expected 1, heard none"),
    # "un" and "une" are both the number 1.
    ("fr", "Une fois sur deux.", "1 fois sur 2.", None),
    ("fr", "Une fois sur deux.", "Un fois sur deux.", None),
    # Millions.
    ("fr", "Il y a un million d'échantillons.", "Il y a 1 000 000 d'échantillons.", None),
    ("fr", "Il y a un million d'échantillons.", "Il y a 1 million d'échantillons.", None),
    ("fr", "Soit deux millions cinq cent mille.", "Soit 2 500 000.", None),
    ("fr", "Soit deux millions de cas.", "Soit 3 millions de cas.",
     "numbers differ: expected 2000000, heard 3000000"),
    ("fr", "Soit deux virgule cinq millions de cas.", "Soit 2,5 millions de cas.", None),
    ("en", "About two million five hundred thousand.", "About 2,500,000.", None),
])
def test_signs_superscripts_articles_and_millions(lang, written, heard, reason):
    assert qc.check_clip([written], heard, lang, **_OK)[1] == reason


@pytest.mark.parametrize("n, lang, words", [
    (1_000_000, "fr", "un million"),
    (2_500_000, "fr", "deux millions cinq cent mille"),
    (80_000_000, "fr", "quatre-vingts millions"),
    (999_999_999, "fr", "neuf cent quatre-vingt-dix-neuf millions neuf cent "
                        "quatre-vingt-dix-neuf mille neuf cent quatre-vingt-dix-neuf"),
    (2_500_000, "en", "two million five hundred thousand"),
    (1_000_001, "en", "one million one"),
])
def test_number_words_up_to_a_billion(n, lang, words):
    assert qc.number_words(n, lang) == words


def test_number_words_stop_below_a_billion():
    with pytest.raises(ValueError, match="999999999"):
        qc.number_words(1_000_000_000, "fr")


@pytest.mark.parametrize("lang, text, values", [
    ("en", "About a hundred and twenty cases, one of them at -0.5 %.", ["120", "1", "-", "0.5", "100"]),
    ("fr", "Deux mille trois cents, le vingt et unième, quatre-vingt pour mille.", ["2300", "21", "80", "1000"]),
    # un, une, one are always 1; moins and minus always a sign, also in prose.
    ("fr", "Un virgule zéro huit, un cas et un.", ["1.08", "1", "1"]),
    ("fr", "Un ou deux, moins un cas.", ["1", "2", "-", "1"]),
    ("fr", "Au moins, plus ou moins deux.", ["-", "-", "2"]),
    ("en", "A sample of one, minus a hundred.", ["1", "-", "100"]),
    ("de", "Es kostet 291 Euro.", ["291"]),
    # Dashes: a range, a separator or a minus, by their neighbours.
    ("fr", "12-15, 2015–2019", ["12", "15", "2015", "2019"]),
    ("fr", "Covid-19, GPT-4", ["19", "4"]),
    ("fr", "3 - 2, n-1, x−4, -5, (n-1)/n, e^-2, -λx, x - μ, 1-p, 1 - exp(-x)",
     ["3", "-", "2", "-", "1", "-", "4", "-", "5", "-", "1", "^", "-", "2", "-", "-", "1", "-", "1", "-", "^", "-"]),
    # An operand ends with a letter, a bracket or an accent word (barre, chapeau...).
    ("fr", "x̄ - μ, x barre-μ, (X barre - mu), μ chapeau - μ, yi - ŷi, (a+b) - c, x - (y), x-(y)",
     ["-"] * 8),
    ("fr", "θ̂ - θ, ŷi, être, Hôpital", ["-"]),
    ("fr", "yt-1, xn-1, Covid-19, si-1", ["-", "1", "-", "1", "19", "1"]),
    ("fr", "x tilde - y, x prime - y, x étoile - y, une prime - un bonus", ["-", "-", "-", "1", "1"]),
    ("en", "theta hat - theta, x bar - mu, x star - y, x-bar", ["-", "-", "-"]),
    ("fr", "+/- 2, +-2, ± 2", ["-", "2", "-", "2", "-", "2"]),
    ("fr", "Quatre-vingt-dix, l'écart-type, peut-être x-barre, a-t-il.", ["90"]),
    # Millions, in words or digits, and a decimal before "millions".
    ("fr", "Deux millions cinq cent mille, 2 500 000, 1 million, 2,5 millions.",
     ["2500000", "2500000", "1000000", "2500000"]),
    ("fr", "Trois milliards, 3 000 000 000.", ["3000000000", "3000000000"]),
    ("en", "A million and 1.5 million.", ["1000000", "1500000"]),
    # Powers: a power sign, then the exponent.
    ("fr", "10³ et x⁻¹, dix à la puissance trois", ["10", "^", "3", "^", "-", "1", "10", "^", "3"]),
    ("fr", "x au carré, x², x puissance deux, x^2, le carré, x au cube", ["^", "2"] * 5 + ["^", "3"]),
    ("fr", "khi deux, χ², khi carré, χ2, khi-deux, khi au carré", ["2"] * 6),
    ("en", "x squared, x², x to the power of 2, chi-squared, chi square", ["^", "2"] * 5),
    # Fractions: numerator, "sur", denominator; a plural ordinal after a cardinal.
    ("fr", "Trois quarts, 3/4, un treizième, deux centièmes, le deux centième.",
     ["3", "4", "3", "4", "1", "13", "2", "100", "200"]),
    ("en", "Two thirds, a quarter, 1/2.", ["2", "3", "1", "4", "1", "2"]),
    # Ordinals are their number; a Roman one needs two numerals, or "siècle" after it.
    ("fr", "1er, 1re, 2e, 2nd, premier, vingt et unième, quatre-vingtième", ["1", "1", "2", "2", "1", "21", "80"]),
    ("fr", "Au XIXe siècle, au IIe, au V siècle. Ce cas, Le cas.", ["19", "2", "5"]),
    ("fr", "Le siècle des Lumières. Les siècles, des siècles, ces siècles.", []),
    ("en", "1st, second, twenty-first, 90th", ["1", "2", "21", "90"]),
    # French compound numbers the transcriber writes apart, where the grammar allows it.
    ("fr", "20 et 1, 30 et 1, 60 et 11, vingt et 1, 20 et un, 40 et 1", ["21", "31", "71", "21", "21", "41"]),
    ("fr", "4 20, quatre 20, 4 20 10, 4 20 1, 4 20 17, 60 10, 60 18, 20 7",
     ["80", "80", "90", "81", "97", "70", "78", "27"]),
    ("fr", "1000 200, mille 200, 1000 250, 2 1000, 100 20, 100 25, 100 20 et 1",
     ["1200", "1200", "1250", "2000", "120", "125", "121"]),
    ("fr", "20 et 2, 3 et 1, 10 3, 5 20, 20 17, 60 20, 60 et 12, 2 20, 20, 1",
     ["20", "2", "3", "1", "10", "3", "5", "20", "20", "17", "60", "20", "60", "12", "2", "20", "20", "1"]),
    ("fr", "1 virgule 20 et 1, 0 virgule 4 20 10, 1,2 et 1", ["1.21", "0.9", "1.2", "1"]),
    ("en", "20 1, 4 20, 20 and 1", ["20", "1", "4", "20", "20", "1"]),
    # Spoken years, and scientific notation.
    ("fr", "Dix-neuf cent quatre-vingt-dix, onze cents, 1e-3", ["1990", "1100", "1", "-", "3"]),
])
def test_token_values(lang, text, values):
    assert _values(text, lang) == values


def test_wer():
    assert qc.wer(["a", "b", "c", "d"], ["a", "b", "c", "d"]) == 0
    assert qc.wer(["a", "b", "c", "d"], ["a", "x", "c", "d"]) == 0.25
    assert qc.wer(["a", "b"], ["a", "b", "c", "d"]) == 1.0
    assert qc.wer(["a", "b", "c", "d"], []) == 1.0
    assert qc.wer([], []) == 0.0


def test_check_clip_rules():
    ok = dict(lang="fr", max_wer=0.2, rate=10.0, median_rate=10.0)
    sentence = "On calcule la moyenne puis la variance de l'échantillon."
    assert qc.check_clip([sentence], sentence.upper(), **ok) == (0.0, None)
    # One word in ten is within 0.2; three are not.
    assert qc.check_clip([sentence], sentence.replace("moyenne", "moyen"), **ok)[1] is None
    wer, reason = qc.check_clip(
        [sentence], "On calcule la médiane puis la valeur du truc.", **ok,
    )
    assert wer > 0.2 and "word error rate" in reason
    # A sentence of at most three words must be heard exactly.
    assert "exactly" in qc.check_clip(["Bonjour à tous."], "Bonjour à tout.", **{**ok, "max_wer": 0.5})[1]
    assert qc.check_clip(["Bonjour à tous."], "bonjour, à tous", **ok)[1] is None
    # The heard text may match the written sentence or its spoken form.
    assert qc.check_clip(["Soit σ.", "Soit sigma."], "Soit sigma.", **ok)[1] is None
    # Letters the narration spells out are one word, glued, spaced or dotted.
    for heard in ("Les KNN.", "Les K N N.", "les k.n.n.", "Les k-nn."):
        assert qc.check_clip(["Les k-nn.", "Les ka-ène-ène."], heard, spelt=["knn"], **ok)[1] is None
    assert "variables differ" in qc.check_clip(["Les k-nn."], "Les KNN.", **ok)[1]
    # A spelt term is a variable: it must be heard in its place.
    reason = qc.check_clip(["Les k-nn."], "Les KMN.", spelt=["knn"], **ok)[1]
    assert reason == "variables differ: expected knn, heard kmn"
    reason = qc.check_clip(["Les k-nn sont simples ici."], "Les NN sont simples ici.", spelt=["knn"], **ok)[1]
    assert reason == "variables differ: expected knn, heard nn"
    # Speaking rate outside 0.5x-1.8x the median.
    assert "speaking rate" in qc.check_clip([sentence], sentence, **{**ok, "rate": 4.9})[1]
    assert "speaking rate" in qc.check_clip([sentence], sentence, **{**ok, "rate": 18.1})[1]
    assert qc.check_clip([sentence], sentence, **{**ok, "rate": 17.9})[1] is None


@pytest.mark.parametrize("lang, spoken, letters", [
    ("fr", "ka-ène-ène", "knn"),
    ("fr", "i, i, dé", "iid"),
    ("fr", "k N N", "knn"),
    ("fr", "i grec, double vé, ixe, zède", "ywxz"),
    ("fr", "hache té ème el", "html"),
    ("fr", "ère ème esse e", "rmse"),
    # The whole alphabet as French speakers spell it.
    ("fr", "a bé cé dé e effe gé hache i ji ka elle ème ène o pé qu ère esse té u vé "
           "double vé ixe i grec zède", "abcdefghijklmnopqrstuvwxyz"),
    ("fr", "a bé cé dé eu ef gé ache i ji ka el emme enne o pé ku erre es té u vé "
           "doublevé iks igrec zed", "abcdefghijklmnopqrstuvwxyz"),
    ("fr", "Bèze", None),
    ("fr", "dé", None),  # one letter is no abbreviation
    ("fr", "de Bèze", None),
    ("fr", "téta", None),
    ("en", "eye eye dee", "iid"),
    ("en", "kay en en", "knn"),
    ("en", "double u, why", "wy"),
    ("en", "aitch tee em el", "html"),
    ("en", "a bee cee dee ee ef gee aitch i jay kay el em en o pee cue ar ess tee u vee "
           "double u ex wye zed", "abcdefghijklmnopqrstuvwxyz"),
    ("en", "ay be see dee e eff gee haitch eye jay kay ell em en oh pee queue are es tea "
           "you vee double you ex why zee", "abcdefghijklmnopqrstuvwxyz"),
    ("en", "x bar", None),
    ("de", "ka en en", None),
])
def test_letter_names(lang, spoken, letters):
    assert qc.letter_names(spoken, lang) == letters


def _variables(text: str, lang: str) -> list[str]:
    return [t.word for t in qc.tokens(text, lang) if t.variable]


@pytest.mark.parametrize("lang, text, variables", [
    ("fr", "Prenons n observations.", ["n"]),
    ("fr", "Prenons l'observation, il n'y a qu'elle.", []),  # elisions
    ("fr", "Il y a k voisins. Y a-t-il un biais ?", ["k"]),  # the y of il y a, the t of a-t-il
    ("fr", "Le score vaut a fois x plus b, à peu près.", ["a", "x", "b"]),  # « à » is a word
    ("fr", "Il a x points, il y a plus de b, on a k.", ["x", "b", "k"]),  # the verb a
    ("fr", "x barre, y chapeau et les x i", ["x", "barre", "y", "chapeau", "x", "i"]),  # marks
    ("fr", "ène, ixe, i grec, ka, zède, double vé", ["n", "x", "y", "k", "z", "w"]),
    ("fr", "On répète 10 x, 2x3, 20 h 10, 5 m.", ["x", "x", "h", "m"]),  # a times sign, units: heard
    ("fr", "On fait deux n comparaisons, 2n en tout.", ["n", "n"]),
    ("fr", "Le modèle n°3 et y = a + bx.", ["y", "a", "b", "x"]),
    ("fr", "Les k-nn et e puissance x.", ["k", "x"]),  # e is the constant
    ("en", "Take n observations; the model's error is z.", ["n", "z"]),
    ("en", "I think a sample of size n is fine, e.g. here.", ["n", "g"]),
    ("en", "The line is y = ax + b, not by 2.", ["y", "a", "x", "b"]),
    ("fr", "y = -ax et a - bx, une prévision ex-post.", ["y", "a", "x", "a", "b", "x"]),
    # a, i, e: variables in a maths context only
    ("fr", "Soit a un réel, a et b deux constantes, le coefficient a, a chapeau.", ["a", "a", "b", "a", "a", "chapeau"]),
    ("fr", "Il a dit que e vaut deux virgule sept.", []),
    ("fr", "Si a > 0 et a² < 4, a carré aussi ; le réel a, lui, a changé.", ["a", "a", "a", "a"]),
    ("en", "The sum over i, for each i, let i run; all I want is a cat.", ["i", "i", "i"]),
    ("en", "Let a be real; for i from 1 to n, the i-th term, x sub i, x_i, a and b.",
     ["a", "i", "n", "i", "x", "i", "x", "i", "a", "b"]),
    ("en", "I think a plus side is a bar chart with a prime number; e is a constant.", []),
    # apostrophes: an elision before a vowel, a prime after a letter
    ("fr", "La dérivée f'(x), le point x', l'x et d'n, l'erreur n'est pas d'un.",
     ["f", "prime", "x", "x", "prime", "x", "n"]),
    ("fr", "Il n'y a pas, s'il y a, qu'y faire, jusqu'à n, d'1 point.", ["n"]),
    ("en", "It's x's value; f'(x) and x' don't differ.", ["x", "f", "prime", "x", "x", "prime"]),
    # ordinals of a letter, in any spelling: the suffix is none
    ("fr", "Le i-ème, le n-ième, le ène-ième, le ième, le énième, le nème, le kième, le n ème terme.",
     ["i", "n", "n", "i", "n", "n", "k", "n"]),
    ("fr", "On note m la médiane, l'IMC se dit i ème cé.", ["m", "i", "m"]),  # cé: a word too
    # Greek letters are variables, never split
    ("fr", "Le paramètre xi, ksi, ξ, nu, mu, pi, khi, chi, psi, phi, êta, tau, rhô.",
     ["xi", "xi", "xi", "nu", "mu", "pi", "khi", "khi", "psi", "phi", "eta", "tau", "rho"]),
    ("en", "The parameter xi, ksi, nu, mu, pi, chi, khi, psi, phi, eta, tau, rho, θ*.",
     ["xi", "xi", "nu", "mu", "pi", "chi", "chi", "psi", "phi", "eta", "tau", "rho", "theta", "star"]),
])
def test_one_letter_variables(lang, text, variables):
    assert _variables(text, lang) == variables


def test_variables_must_be_heard_in_order():
    ok = dict(lang="fr", max_wer=0.2, rate=1.0, median_rate=0.0)
    sentence = "Pour n assez grand, la moyenne suit une loi normale."
    for heard in (sentence, "Pour N assez grand, la moyenne suit une loi normale.",
                  "Pour ène assez grand, la moyenne suit une loi normale.",
                  "Pour haine assez grand, la moyenne suit une loi normale."):
        assert qc.check_clip([sentence], heard, **ok)[1] is None, heard
    error, reason = qc.check_clip([sentence], "Pour assez grand, la moyenne suit une loi normale.", **ok)
    assert error < 0.2 and reason == "variables differ: expected n, heard none"
    reason = qc.check_clip([sentence], "Pour l'assez grand, la moyenne suit une loi normale.", **ok)[1]
    assert reason == "variables differ: expected n, heard l"  # an elided l is no n
    sentence = "La variable y dépend de x dans ce modèle."
    reason = qc.check_clip([sentence], "La variable x dépend de y dans ce modèle.", **ok)[1]
    assert reason == "variables differ: expected y, x, heard x, y"
    # A word that sounds like a letter's name may stand for an expected variable only.
    knn, cases = "Les k plus proches voisins votent ici.", "Les cas plus proches voisins votent ici."
    assert qc.check_clip([knn], cases, **ok)[1] is None
    assert qc.check_clip([cases], knn, **ok)[1] == "variables differ: expected cas, heard k"
    # ... and only in its place, never when the same word is said there.
    for said, heard in [
        ("Dans ce cas, k vaut trois.", "Dans ce cas, vaut trois."),
        ("En pratique, on choisit n par validation croisée.", "En pratique, on choisit par validation croisée."),
        ("Soit d la distance de l'origine au point.", "Soit la distance de l'origine au point."),
    ]:
        assert qc.check_clip([said], heard, **ok)[1].startswith("variables differ: expected "), heard
    assert qc.check_clip(["Dans ce cas, k vaut trois."], "Dans ce cas, cas vaut trois.", **ok) == (0.0, None)
    assert qc.check_clip(["k vaut trois"], "cas vaut trois", **ok) == (0.0, None)  # no edit
    # Two letters heard glued are the two letters the narration says side by side.
    assert qc.check_clip(["Le modèle s'écrit a plus b x."], "Le modèle s'écrit a plus bx.", **ok)[1] is None
    assert qc.check_clip(["On pose x indice i."], "On pose xi.", **ok)[1] is None
    # Numbers are compared first.
    assert qc.check_clip([sentence], "La variable 1 dépend de x dans ce modèle.", **ok)[1].startswith(
        "numbers differ"
    )


def test_a_decimal_tail_is_compared_as_written_or_said():
    def places(text, lang="fr"):
        return [(f"{t.value}", t.places) for t in qc.tokens(text, lang) if t.kind == "num"]

    assert places("un virgule vingt, 1,20") == [("1.20", 2), ("1.20", 2)]
    assert places("un virgule deux, 1,2") == [("1.2", 1), ("1.2", 1)]
    assert places("trois virgule zéro cinq, 3,05") == [("3.05", 2), ("3.05", 2)]
    assert places("deux virgule cinq millions, 2,5 millions, 2 500 000") == [("2500000", 0)] * 3
    assert qc.tokens("1,20", "fr") != qc.tokens("1,2", "fr")
    assert qc.tokens("1.50", "en") == qc.tokens("one point five zero", "en")
    ok = dict(lang="fr", max_wer=0.2, rate=1.0, median_rate=0.0)
    assert qc.check_clip(["La pente vaut un virgule cinq."], "La pente vaut 1,50.", **ok)[1] == (
        "numbers differ: expected 1,5, heard 1,50"
    )


def test_a_variable_a_pronunciation_entry_rewrites_must_still_be_heard():
    from forge.video.tts import spoken_text

    rules = {"thêta": "téta"}

    def check(sentence, heard):
        spoken = spoken_text(sentence, rules)
        return qc.check_clip([sentence, spoken], heard, "fr", max_wer=0.2, rate=1.0, median_rate=0.0)[1]

    sentence = "L'estimateur de thêta est biaisé."
    assert check(sentence, "L'estimateur de est biaisé.") == "variables differ: expected theta, heard none"
    assert check(sentence, "L'estimateur de mu est biaisé.") == "variables differ: expected theta, heard mu"
    for heard in ("téta", "teta", "tetha", "thêta", "θ"):
        assert check(sentence, f"L'estimateur de {heard} est biaisé.") is None, heard
    # The marks carry too: the hat must be heard.
    assert check("L'estimateur thêta chapeau est biaisé.", "L'estimateur téta est biaisé.") == (
        "variables differ: expected chapeau, heard none"
    )
    assert check("L'estimateur thêta chapeau est biaisé.", "L'estimateur θ̂ est biaisé.") is None
    # A language read as digits and words has no variables to carry.
    assert qc.check_clip(["Der Wert ist 5.", "Der Wert ist fünf."], "Der Wert ist 5.", "de",
                         max_wer=0.2, rate=1.0, median_rate=0.0) == (0.0, None)


def test_a_unit_or_times_sign_after_a_number_must_be_heard():
    ok = dict(lang="fr", max_wer=0.2, rate=1.0, median_rate=0.0)
    assert qc.check_clip(["La hauteur est de 3 m ici."], "La hauteur est de 3 ici.", **ok)[1] == (
        "units differ: expected m, heard none"
    )
    assert qc.check_clip(["La hauteur est de 3 m ici."], "La hauteur est de 3 mètres ici.", **ok)[1] is None
    assert qc.check_clip(["Le cours dure 2 h 30 en tout."], "Le cours dure 2 heures 30 en tout.", **ok)[1] is None
    assert qc.check_clip(["On répète dix fois l'essai."], "On répète 10 x l'essai.", **ok)[1] is None
    # x is never a unit: before a formula it is the variable, and so is any letter.
    assert qc.check_clip(["y égale deux x plus trois"], "y égale deux plus trois", **ok)[1] == (
        "variables differ: expected x, heard none"
    )
    assert qc.check_clip(["y égale 2x plus 3 ici"], "y égale 2m plus 3 ici", **ok)[1] == (
        "variables differ: expected x, heard m"
    )
    assert [t.word for t in qc.tokens("In the 1990s.", "en") if t.variable] == []
    assert [t.word for t in qc.tokens("H0 s'oppose à H1.", "fr") if t.variable] == ["h", "h"]


def test_a_is_a_variable_in_the_usual_shapes_of_maths():
    def variables(text, lang="fr"):
        return [t.word for t in qc.tokens(text, lang) if t.variable]

    for text in ("a au carré plus b", "a au cube", "a puissance n", "on note a la pente",
                 "notons a la pente", "posons a égal deux", "la somme sur a des carrés",
                 "la pente a est positive", "le coefficient a vaut deux"):
        assert "a" in variables(text), text
    for text in ("we denote by a the rate", "the variable a depends on x", "the sum over a of it",
                 "the parameter a is estimated"):
        assert "a" in variables(text, "en"), text
    # The verb stays a word.
    for text in ("il a n points", "on a x égale deux", "le coefficient a été estimé",
                 "la variable a une loi normale", "la note a augmenté"):
        assert "a" not in variables(text), text
    assert "a" not in variables("the parameter a priori", "en")


def test_opposite_words_and_negations_must_be_heard_as_written():
    ok = dict(lang="fr", max_wer=0.2, rate=1.0, median_rate=0.0)
    sentence = "La statistique est inférieure au seuil dans ce test."
    assert qc.check_clip([sentence], "La statistique est supérieure au seuil dans ce test.", **ok)[1] == (
        "opposite word: expected « inférieur », heard « supérieur »"
    )
    # Anywhere in the clip, and both ways.
    assert qc.check_clip(["Le test est unilatéral à droite ici."], "Le test est unilatéral à gauche ici.",
                         **ok)[1] == "opposite word: expected « droite », heard « gauche »"
    # « sur » and « fois » only between two maths tokens.
    assert qc.check_clip(["L'erreur vaut sigma sur racine de n."], "L'erreur vaut sigma fois racine de n.",
                         **ok)[1] == "opposite word: expected « sur », heard « fois »"
    assert qc.check_clip(["On compte sur dix essais."], "On compte dix fois les essais.", **ok)[1] != (
        "opposite word: expected « sur », heard « fois »"
    )
    # The video's own groups.
    classes = "La classe prédite est survie pour ce patient."
    assert qc.check_clip([classes], "La classe prédite est décès pour ce patient.", **ok)[1] is None
    assert qc.check_clip([classes], "La classe prédite est décès pour ce patient.", **ok,
                         opposites=[["survie", "décès"]])[1] == "opposite word: expected « survie », heard « décès »"
    # Negations: each as often as written; « ne » alone and the noun « pas » do not count.
    assert qc.check_clip(["On ne rejette pas l'hypothèse nulle ici."], "On rejette l'hypothèse nulle ici.",
                         **ok)[1] == "negation differs: expected 1 « pas », heard 0"
    assert qc.check_clip(["On ne rejette pas l'hypothèse nulle ici."],
                         "On rejette pas l'hypothèse nulle ici.", **ok)[1] is None
    assert qc.check_clip(["Le pas de gradient vaut un dixième ici."], "Le pas de gradient vaut 1/10e ici.",
                         **ok)[1] is None
    en = dict(ok, lang="en")
    assert qc.check_clip(["We do not reject the null hypothesis."], "We do reject the null hypothesis.",
                         **en)[1] == "negation differs: expected 1 « not », heard 0"
    contracted = "We don't reject the null hypothesis at the five percent level here."
    assert qc.check_clip([contracted], contracted.replace("don't", "do not"), **en)[1] is None


def test_letters_heard_glued_or_joined_are_the_spelt_term():
    ok = dict(lang="fr", max_wer=0.2, rate=1.0, median_rate=0.0, spelt=["knn"])
    for heard in ("K&N", "K et N", "KNN", "K N N", "K et N et N"):
        assert qc.check_clip(["Les k-nn sont simples ici."], f"Les {heard} sont simples ici.", **ok)[1] is None
    assert qc.check_clip(["Les k-nn sont simples ici."], "Les K&M sont simples ici.", **ok)[1] == (
        "variables differ: expected knn, heard k, m"
    )
    # Without an entry, letters heard glued are still the letters written apart.
    assert qc.check_clip(["Les variables sont i.i.d. ici."], "Les variables sont IID ici.", lang="fr",
                         max_wer=0.2, rate=1.0, median_rate=0.0)[1] is None


def test_greek_sound_alikes_count_only_where_the_letter_is():
    ok = dict(lang="fr", max_wer=0.2, rate=1.0, median_rate=0.0)
    for name, heard in (("rho", "rô"), ("phi", "fi"), ("psi", "psy"), ("khi", "ki"), ("tau", "to"),
                        ("nu", "nue"), ("mu", "mue"), ("êta", "éta"), ("thêta", "téta")):
        sentence = f"Le paramètre {name} est positif dans ce cas."
        assert qc.check_clip([sentence], f"Le paramètre {heard} est positif dans ce cas.", **ok)[1] is None
    # Never a free alias: « to » where no tau is expected is no Greek letter.
    assert [t.word for t in qc.tokens("to", "fr") if t.variable] == []


def test_more_glued_and_pronoun_letters():
    def variables(text, lang="fr"):
        return [t.word for t in qc.tokens(text, lang) if t.variable]

    assert variables("the nth term, the kth and the ith", "en") == ["n", "k", "i"]
    assert variables("xbar et xbarre") == ["x", "barre", "x", "barre"]
    assert variables("son erreur y paraît trop faible") == []
    assert variables("y égale deux, y chapeau, de y, en y") == ["y", "y", "chapeau", "y", "y"]
    ok = dict(lang="fr", max_wer=0.2, rate=1.0, median_rate=0.0)
    assert qc.check_clip(["La valeur ab égale cinq ici."], "La valeur ac égale cinq ici.", **ok)[1] == (
        "variables differ: expected b, heard c"
    )
    assert qc.check_clip(["Le modèle est a plus bx ici."], "Le modèle est a plus by ici.", **ok)[1] == (
        "variables differ: expected x, heard y"
    )


def test_spelt_letters_come_from_the_pronunciation_entries():
    rules = {"k-nn": "ka-ène-ène", "Bayes": "Bèze", "i.i.d.": "i, i, dé"}
    assert qc.spelt_letters(rules, "fr") == ["knn", "iid"]
    assert qc.spelt_letters(rules, "de") == []


def test_speaking_rate_counts_letters_per_second():
    assert qc.speaking_rate("Un, deux.", 1.0, "fr") == 6.0  # u-n-d-e-u-x
    assert qc.speaking_rate("Un.", 0.0, "fr") == 0.0


# --- engines -------------------------------------------------------------------


def test_engine_registry_and_cache_dir(monkeypatch, tmp_path):
    monkeypatch.delenv("FORGE_TTS_ENGINE_PATH", raising=False)
    monkeypatch.delenv("FORGE_TTS_CACHE", raising=False)
    assert engines.cache_dir() == Path.home() / ".cache" / "exam-forge" / "tts"
    monkeypatch.setenv("FORGE_TTS_CACHE", str(tmp_path))
    assert engines.cache_dir() == tmp_path
    piper = engines.ENGINES["piper"]
    assert piper.worker == WORKERS / "piper.py" and piper.worker.exists()
    assert piper.speed_control and not piper.needs_reference
    assert any(p.startswith("piper-tts") for p in piper.packages)
    # Each engine's revision names its worker's output, for the clip cache key.
    for name, info in engines.ENGINES.items():
        assert info.revision.startswith(f"{name}-"), name
    assert "16steps" in engines.ENGINES["omnivoice"].revision
    assert engines.engine_python("piper") == tmp_path / "piper" / "venv" / "bin" / "python"
    assert engines.engine_python("whisper") == tmp_path / "whisper" / "venv" / "bin" / "python"
    with pytest.raises(SystemExit, match="unknown TTS engine 'nope'"):
        engines.engine_python("nope")


@pytest.mark.parametrize("name", ["omnivoice", "qwen3", "xtts"])
def test_an_engine_revision_names_the_pins_of_its_worker(name):
    # Read from the worker file (it runs in its own venv and is not imported here), so the
    # cache key cannot drift from the weights or the default the worker really uses.
    import re

    source = engines.ENGINES[name].worker.read_text(encoding="utf-8")
    pinned = re.search(r'^REVISION = "([0-9a-f]{40})"', source, re.M).group(1)
    revision = engines.ENGINES[name].revision
    assert revision.endswith(f"-{pinned[:7]}"), (name, revision, pinned)
    if name == "omnivoice":
        steps = re.search(r"^NUM_STEP = (\d+)", source, re.M).group(1)
        assert revision == f"omnivoice-{steps}steps-{pinned[:7]}"
        # The default step count, which a video's `steps:` at that value leaves in place.
        assert engines.ENGINES[name].steps == int(steps) == engines.worker_steps("omnivoice.py")


def test_engine_path_env_registers_and_overrides(monkeypatch):
    monkeypatch.setenv("FORGE_TTS_ENGINE_PATH", "x=/opt/py/bin/python:/w/x.py,piper=/usr/bin/python3:/w/p.py")
    assert engines.engine_python("x") == Path("/opt/py/bin/python")
    assert engines.engine_info("x").worker == Path("/w/x.py")
    assert engines.engine_info("piper").worker == Path("/w/p.py")
    # An engine given in place of one of the same name keeps its step count; a new one has none.
    monkeypatch.setenv("FORGE_TTS_ENGINE_PATH", "x=/py:/w/x.py,omnivoice=/py:/w/o.py")
    assert engines.engine_info("omnivoice").steps == engines.ENGINES["omnivoice"].steps == 16
    assert engines.engine_info("x").steps is None
    monkeypatch.setenv("FORGE_TTS_ENGINE_PATH", "broken")
    with pytest.raises(SystemExit, match="FORGE_TTS_ENGINE_PATH"):
        engines.engine_info("piper")


def test_run_worker_follows_the_contract(fake, tmp_path):
    out = tmp_path / "a.wav"
    results = engines.run_worker(
        "fake", "fr_FR-fake", 7, 1.25, [{"text": "abcde", "out": str(out)}], lang="fr",
    )
    assert results == [{"out": str(out), "seconds": pytest.approx(0.3)}]
    with wave.open(str(out), "rb") as w:
        assert (w.getnchannels(), w.getsampwidth()) == (1, 2)
    assert _jobs(fake) == [
        {"text": "abcde", "seed": 7, "voice": "fr_FR-fake", "speed": 1.25, "lang": "fr"},
    ]


def test_run_worker_passes_a_step_count_only_when_given(stepped, tmp_path):
    for name, steps in (("a", None), ("b", 32), ("c", 16)):
        engines.run_worker(
            "omnivoice", "v", 1, 1.0, [{"text": "abc", "out": str(tmp_path / f"{name}.wav")}],
            steps=steps,
        )
    jobs = _jobs(stepped)
    assert "num_step" not in jobs[0]
    assert [j.get("num_step") for j in jobs] == [None, 32, 16]


def test_an_engine_without_a_step_count_is_refused_one(fake, tmp_path):
    job = [{"text": "a", "out": str(tmp_path / "a.wav")}]
    with pytest.raises(SystemExit, match=r"^fake has no step count: remove `steps: 32` from "
                       r"video.yaml, or use an engine that has one \(omnivoice\)$"):
        engines.run_worker("fake", "v", 1, 1.0, job, steps=32)
    # tts refuses it before it makes or writes anything.
    proj = _project(tmp_path / "v", [_scene("a", "Bonjour à tous.")], '"steps": 32')
    with pytest.raises(SystemExit, match="^fake has no step count: remove `steps: 32`"):
        _tts(proj)
    assert _jobs(fake) == [] and not (proj / "audio").exists()


def test_run_worker_failure_names_the_engine(fake, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_ENGINE_FAIL", "1")
    with pytest.raises(SystemExit, match="fake worker failed"):
        engines.run_worker("fake", "v", 1, 1.0, [{"text": "a", "out": str(tmp_path / "a.wav")}])


def test_missing_engine_venv_names_the_setup_command(monkeypatch, tmp_path):
    monkeypatch.delenv("FORGE_TTS_ENGINE_PATH", raising=False)
    monkeypatch.setenv("FORGE_TTS_CACHE", str(tmp_path))
    with pytest.raises(SystemExit, match="forge setup-video --engine piper"):
        engines.run_worker("piper", "v", 1, 1.0, [{"text": "a", "out": str(tmp_path / "a.wav")}])


# --- the real workers, against stub libraries ------------------------------------------


def _stub_run(tmp_path: Path, worker: str, stub: dict[str, str], args: list[str], jobs: list) -> subprocess.CompletedProcess:
    lib = tmp_path / "lib"
    for rel, code in stub.items():
        (lib / rel).parent.mkdir(parents=True, exist_ok=True)
        (lib / rel).write_text(code, encoding="utf-8")
    jobs_file = tmp_path / "jobs.json"
    jobs_file.write_text(json.dumps(jobs), encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(WORKERS / worker), *args, str(jobs_file)],
        capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(lib)},
        cwd=tmp_path,
    )


_PIPER_STUB = '''
import json, os, sys
LOG = os.path.join(os.path.dirname(__file__), "..", "..", "calls.json")

class SynthesisConfig:
    def __init__(self, length_scale=None):
        self.length_scale = length_scale

class PiperVoice:
    @classmethod
    def load(cls, model, config_path=None):
        print("noise from the library on stdout")
        os.write(1, b"and from C code\\n")
        voice = cls()
        voice.loaded = [str(model), str(config_path)]
        return voice

    def synthesize_wav(self, text, out, syn_config=None):
        with open(LOG, "a") as f:
            f.write(json.dumps([self.loaded, text, syn_config.length_scale]) + "\\n")
        out.setnchannels(1); out.setsampwidth(2); out.setframerate(22050)
        out.writeframes(b"\\0\\0" * 2205)
'''


@pytest.mark.parametrize("speed, length_scale", [(0.8, 1.25), (2.0, 0.5), (1.0, None)])
def test_piper_worker_maps_speed_to_length_scale(tmp_path, speed, length_scale):
    out = tmp_path / "a.wav"
    proc = _stub_run(
        tmp_path, "piper.py", {"piper/__init__.py": _PIPER_STUB},
        ["--voice", "/v/fr.onnx", "--seed", "1", "--speed", str(speed)],
        [{"text": "Bonjour.", "out": str(out)}],
    )
    assert proc.returncode == 0, proc.stderr
    # stdout carries only the result lines, whatever the library prints.
    assert [json.loads(line) for line in proc.stdout.splitlines()] == [
        {"out": str(out), "seconds": 0.1},
    ]
    assert "noise from the library" in proc.stderr and "from C code" in proc.stderr
    calls = [json.loads(x) for x in (tmp_path / "calls.json").read_text().splitlines()]
    assert calls == [[["/v/fr.onnx", "/v/fr.onnx.json"], "Bonjour.", length_scale]]


_HUB_ERRORS = '''
class LocalEntryNotFoundError(Exception):
    pass
'''

_WHISPER_STUB = '''
import json, os
LOG = os.path.join(os.path.dirname(__file__), "..", "..", "calls.json")

class _Word:
    def __init__(self, word, start):
        self.word, self.start, self.end = word, start, start + 0.3

class _Seg:
    def __init__(self, text, words):
        self.text = text
        self.words = [_Word(w, t) for w, t in words]

class WhisperModel:
    def __init__(self, name, device=None, compute_type=None):
        if os.environ.get("HF_HUB_OFFLINE") == "1":  # and nothing cached, in these tests
            from huggingface_hub.errors import LocalEntryNotFoundError
            raise LocalEntryNotFoundError("Cannot find an appropriate cached snapshot folder")
        with open(LOG, "a") as f:
            f.write(json.dumps(["load", name, device, compute_type]) + "\\n")

    def transcribe(self, path, language=None, word_timestamps=False):
        with open(LOG, "a") as f:
            f.write(json.dumps(["transcribe", path, language, word_timestamps]) + "\\n")
        print("progress on stdout")
        return iter([_Seg(" Deux cent", [(" Deux", 0.0), (" cent", 0.32)]),
                     _Seg(" quatre-vingt-onze.", [(" quatre-vingt-onze.", 0.71)])]), None
'''


def test_transcribe_worker(tmp_path):
    proc = _stub_run(
        tmp_path, "transcribe.py", {"faster_whisper/__init__.py": _WHISPER_STUB,
                                    "huggingface_hub/__init__.py": "",
                                    "huggingface_hub/errors.py": _HUB_ERRORS},
        ["--lang", "fr"], [{"wav": "/x/a.wav"}],
    )
    assert proc.returncode == 0, proc.stderr
    assert [json.loads(line) for line in proc.stdout.splitlines()] == [
        {"wav": "/x/a.wav", "text": "Deux cent quatre-vingt-onze.",
         "words": [["Deux", 0.0], ["cent", 0.32], ["quatre-vingt-onze.", 0.71]]},
    ]
    calls = [json.loads(x) for x in (tmp_path / "calls.json").read_text().splitlines()]
    assert calls == [["load", "medium", "cpu", "int8"], ["transcribe", "/x/a.wav", "fr", True]]


def test_the_transcriber_missing_from_the_cache_says_to_run_setup(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    proc = _stub_run(
        tmp_path, "transcribe.py", {"faster_whisper/__init__.py": _WHISPER_STUB,
                                    "huggingface_hub/__init__.py": "",
                                    "huggingface_hub/errors.py": _HUB_ERRORS},
        ["--lang", "fr"], [{"wav": "/x/a.wav"}],
    )
    assert proc.returncode == 1 and proc.stdout == ""
    assert proc.stderr == ("whisper: the transcriber's model (medium) is not in the local "
                           "cache: run `forge setup-video`\n")


def test_workers_never_import_forge():
    for worker in WORKERS.glob("*.py"):
        text = worker.read_text(encoding="utf-8")
        assert "import forge" not in text and "from forge" not in text, worker


# --- the engine workers, against stub libraries ------------------------------------------

# Shared by the stubs: a log of calls, and the audio an engine "says" (0.25 s of tone, or
# silence for the text "Silence.").
_STUB_COMMON = {
    "stubaudio.py": '''
import json, os
import numpy as np

def log(*entry):
    with open(os.environ["STUB_LOG"], "a") as f:
        f.write(json.dumps(entry) + "\\n")

def audio(text, rate):
    n = rate // 4
    if text == "Silence.":
        return np.zeros(n, np.float32)
    return (0.5 * np.sin(np.arange(n) * 0.1)).astype(np.float32)
''',
    "torch/__init__.py": '''
import contextlib
from stubaudio import log
float16, bfloat16, float32 = "float16", "bfloat16", "float32"

class cuda:
    class OutOfMemoryError(RuntimeError):
        pass

    @staticmethod
    def is_available():
        return False

def manual_seed(seed):
    log("seed", seed)

def inference_mode():
    return contextlib.nullcontext()
''',
    "soundfile/__init__.py": '''
import wave
import numpy as np

def write(path, data, rate, subtype=None):
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes((np.asarray(data) * 32767).astype("<i2").tobytes())
''',
    "huggingface_hub/__init__.py": '''
import os
import re
from stubaudio import log
from huggingface_hub.errors import LocalEntryNotFoundError

def empty_offline_cache():
    """Offline with nothing in HF_HOME: what the real library refuses."""
    home = os.environ.get("HF_HOME")
    return os.environ.get("HF_HUB_OFFLINE") == "1" and home and not os.listdir(home)

def snapshot_download(repo, revision=None, allow_patterns=None):
    log("snapshot", repo, revision)
    if empty_offline_cache():
        raise LocalEntryNotFoundError(
            "Cannot find an appropriate cached snapshot folder for the specified revision on "
            "the local disk and outgoing traffic has been disabled. To enable repo look-ups and "
            "downloads online, set 'HF_HUB_OFFLINE=0' as environment variable.")
    path = os.environ["STUB_SNAPSHOT"]
    os.makedirs(path, exist_ok=True)
    for name in allow_patterns or []:
        with open(os.path.join(path, name), "w") as f:
            f.write(name)
    return path
''',
    "huggingface_hub/errors.py": _HUB_ERRORS,
}

_ENGINE_STUBS = {
    "omnivoice.py": {"omnivoice/__init__.py": '''
from stubaudio import audio, log

class OmniVoice:
    sampling_rate = 24000

    @classmethod
    def from_pretrained(cls, repo, device_map=None, dtype=None):
        print("noise from the library on stdout")
        log("load", repo, device_map, dtype)
        return cls()

    def create_voice_clone_prompt(self, ref_audio, ref_text):
        log("prompt", ref_audio, ref_text)
        return "prompt"

    def generate(self, text, language, voice_clone_prompt, num_step, speed):
        log("generate", text, language, num_step, speed)
        if text == "Too long.":
            import torch
            raise torch.cuda.OutOfMemoryError("CUDA out of memory. Tried to allocate 2.00 GiB")
        return [audio(text, 24000)]
'''},
    "qwen3.py": {"qwen_tts/__init__.py": '''
from stubaudio import audio, log

class Qwen3TTSModel:
    @classmethod
    def from_pretrained(cls, path, device_map=None, dtype=None, attn_implementation=None):
        print("noise from the library on stdout")
        log("load", path, device_map, dtype)
        return cls()

    def create_voice_clone_prompt(self, ref_audio, ref_text, x_vector_only_mode):
        log("prompt", ref_audio, ref_text)
        return "prompt"

    def generate_voice_clone(self, text, language, voice_clone_prompt):
        log("generate", text, language)
        return [audio(text, 24000)], 24000
'''},
    "xtts.py": {
        "TTS/__init__.py": "",
        "TTS/tts/__init__.py": "",
        "TTS/tts/configs/__init__.py": "",
        "TTS/tts/configs/xtts_config.py": '''
from stubaudio import log

class _Audio:
    output_sample_rate = 24000

class XttsConfig:
    def __init__(self):
        self.audio, self.languages = _Audio(), ["en", "fr", "zh-cn"]

    def load_json(self, path):
        log("config", path)
''',
        "TTS/tts/models/__init__.py": "",
        "TTS/tts/models/xtts.py": '''
import os
import re
from stubaudio import audio, log

class Xtts:
    def __init__(self, config):
        print("noise from the library on stdout")

    def load_checkpoint(self, config, checkpoint_dir, use_deepspeed):
        log("checkpoint", checkpoint_dir, sorted(os.listdir(checkpoint_dir)))
        log("tos", os.environ.get("COQUI_TOS_AGREED"))

    def to(self, device):
        return self

    def eval(self):
        return self

    def get_conditioning_latents(self, audio_path):
        log("prompt", audio_path)
        return "latent", "speaker"

    def inference(self, text, language, gpt_cond, speaker, speed, enable_text_splitting):
        log("generate", text, language, speed)
        return {"wav": audio(text, 24000)}
''',
    },
    "pocket.py": {
        "pocket_tts/__init__.py": '''
import yaml
from stubaudio import audio, log

class _Tensor:
    def __init__(self, a):
        self.a = a
    def detach(self):
        return self
    def cpu(self):
        return self
    def float(self):
        return self
    def numpy(self):
        return self.a

class TTSModel:
    sample_rate = 24000

    @classmethod
    def load_model(cls, config):
        print("noise from the library on stdout")
        from huggingface_hub import empty_offline_cache
        from huggingface_hub.errors import LocalEntryNotFoundError
        if empty_offline_cache():
            raise LocalEntryNotFoundError("An error happened while trying to locate the file")
        with open(config) as f:
            log("load", yaml.safe_load(f))
        return cls()

    def get_state_for_audio_prompt(self, voice):
        log("prompt", voice)
        return "state"

    def generate_audio(self, state, text, copy_state):
        log("generate", text)
        return _Tensor(audio(text, 24000))
''',
        "pocket_tts/config/french.yaml": (
            "weights_path: hf://kyutai/pocket-tts/languages/french/model.safetensors@1\n"
            "weights_path_without_voice_cloning: "
            "hf://kyutai/pocket-tts-without-voice-cloning/languages/french/model.safetensors@2\n"
        ),
        "pocket_tts/utils/__init__.py": "",
        "pocket_tts/utils/utils.py": '''
def get_predefined_voice(language, name):
    return f"{language}/{name}"
''',
    },
}


# A worker runs as itself (its folder first on sys.path, as in real use), with sys.prefix
# set to the venv folder given first: xtts keeps its checkpoint and reads its licence
# record next to it.
_BOOT = (
    "import runpy, sys; sys.prefix = sys.argv.pop(1); sys.argv.pop(0); "
    "sys.path.insert(0, __import__('os').path.dirname(sys.argv[0])); "
    "runpy.run_path(sys.argv[0], run_name='__main__')"
)


def _engine_stub_run(tmp_path: Path, worker: str, args: list[str], jobs: list,
                     accepted: bool = True, env: dict | None = None,
                     ) -> tuple[subprocess.CompletedProcess, list]:
    """Run a real engine worker against stub libraries, as if from ``<tmp>/engine/venv``;
    return the process and the stubs' call log. ``accepted``: the weights' licence was
    accepted at setup (xtts); ``env``: more environment."""
    record = tmp_path / "engine" / "licence-accepted"
    record.parent.mkdir(parents=True, exist_ok=True)
    if accepted:
        record.write_text(f"Coqui Public Model License 1.0.0 ({engines.XTTS_LICENCE_URL}) "
                          "accepted on 2026-12-03 with --accept-licence\n", encoding="utf-8")
    else:
        record.unlink(missing_ok=True)
    lib = tmp_path / "lib"
    for rel, code in {**_STUB_COMMON, **_ENGINE_STUBS[worker]}.items():
        (lib / rel).parent.mkdir(parents=True, exist_ok=True)
        (lib / rel).write_text(code, encoding="utf-8")
    jobs_file = tmp_path / "jobs.json"
    jobs_file.write_text(json.dumps(jobs), encoding="utf-8")
    log = tmp_path / "calls.json"
    base = {
        **os.environ, "PYTHONPATH": str(lib), "STUB_LOG": str(log),
        "STUB_SNAPSHOT": str(tmp_path / "snapshot"),
    }
    base.pop("COQUI_TOS_AGREED", None)
    proc = subprocess.run(
        [sys.executable, "-c", _BOOT, str(tmp_path / "engine" / "venv"), str(WORKERS / worker),
         *args, str(jobs_file)],
        capture_output=True, text=True, env={**base, **(env or {})}, cwd=tmp_path,
    )
    calls = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    return proc, calls


def _reference(tmp_path: Path) -> Path:
    wav = tmp_path / "ref.wav"
    wav.write_bytes(b"")
    wav.with_suffix(".txt").write_text("Texte de référence.\n", encoding="utf-8")
    return wav


@pytest.mark.parametrize("worker, voice, lang, heard_lang", [
    ("omnivoice.py", "ref", "fr", "fr"),
    ("qwen3.py", "ref", "fr", "french"),
    ("xtts.py", "ref", "zh", "zh-cn"),
    ("pocket.py", "estelle", "fr", None),
])
def test_engine_workers_follow_the_contract(tmp_path, worker, voice, lang, heard_lang):
    voice = str(_reference(tmp_path)) if voice == "ref" else voice
    a, b = tmp_path / "a.wav", tmp_path / "b.wav"
    proc, calls = _engine_stub_run(
        tmp_path, worker, ["--voice", voice, "--seed", "3", "--speed", "1.0", "--lang", lang],
        [{"text": "Bonjour.", "out": str(a)}, {"text": "Silence.", "out": str(b), "seed": 7}],
    )
    assert proc.returncode == 0, proc.stderr
    # stdout carries only the result lines, whatever the library prints.
    lines = [json.loads(line) for line in proc.stdout.splitlines()]
    assert "noise from the library" in proc.stderr
    if worker != "pocket.py":  # pocket runs on the CPU by design
        assert "no usable GPU (CUDA): running on the CPU, where a lecture takes hours" in proc.stderr
    assert [(r["out"], r["seed"], r["empty"], r["seconds"]) for r in lines] == [
        (str(a), 3, False, 0.25), (str(b), 7, True, 0.5),
    ]
    assert all("compute_s" in r for r in lines)
    # A silent take is written as half a second of silence, and said so.
    assert "empty take" in proc.stderr
    with wave.open(str(b), "rb") as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 24000)
        assert w.readframes(w.getnframes()) == b"\0\0" * 12000
    assert [c[1] for c in calls if c[0] == "seed"] == [3, 7]
    generated = [c for c in calls if c[0] == "generate"]
    assert [c[1] for c in generated] == ["Bonjour.", "Silence."]
    if heard_lang:
        assert {c[2] for c in generated} == {heard_lang}
    if worker != "pocket.py":
        assert [c for c in calls if c[0] == "prompt"][0][1] in (str(voice), [str(voice)])


def test_omnivoice_worker_passes_speed_steps_and_transcript(tmp_path):
    voice = _reference(tmp_path)
    proc, calls = _engine_stub_run(
        tmp_path, "omnivoice.py", ["--voice", str(voice), "--seed", "1", "--speed", "1.2"],
        [{"text": "Bonjour.", "out": str(tmp_path / "a.wav")}],
    )
    assert proc.returncode == 0, proc.stderr
    # The weights at the pinned revision, loaded from the local snapshot.
    assert ["snapshot", "k2-fsa/OmniVoice", "3fc979d1cd72492cd679c5ac2611e0d7ac047ba1"] in calls
    assert ["load", str(tmp_path / "snapshot"), "cpu", "float32"] in calls
    assert ["prompt", str(voice), "Texte de référence."] in calls
    # 16 steps by default (measured: half the time of the model's 32, within noise on quality);
    # no --lang: the model's language-agnostic mode.
    assert ["generate", "Bonjour.", None, 16, 1.2] in calls
    proc, calls = _engine_stub_run(
        tmp_path, "omnivoice.py",
        ["--voice", str(voice), "--seed", "1", "--speed", "1", "--lang", "fr", "--num-step", "32"],
        [{"text": "Bonjour.", "out": str(tmp_path / "a.wav")}],
    )
    assert proc.returncode == 0, proc.stderr
    assert ["generate", "Bonjour.", "fr", 32, 1.0] in calls


def test_qwen3_worker_loads_the_local_snapshot(tmp_path):
    proc, calls = _engine_stub_run(
        tmp_path, "qwen3.py", ["--voice", str(_reference(tmp_path)), "--seed", "1", "--speed", "1.0"],
        [{"text": "Bonjour.", "out": str(tmp_path / "a.wav")}],
    )
    assert proc.returncode == 0, proc.stderr
    assert ["snapshot", "Qwen/Qwen3-TTS-12Hz-0.6B-Base", "5d83992436eae1d760afd27aff78a71d676296fc"] in calls
    assert ["load", str(tmp_path / "snapshot"), "cpu", "float32"] in calls
    assert ["generate", "Bonjour.", "auto"] in calls


def test_xtts_worker_loads_a_writable_copy_of_the_checkpoint(tmp_path):
    args = ["--voice", str(_reference(tmp_path)), "--seed", "1", "--speed", "0.9", "--lang", "fr"]
    jobs = [{"text": "Bonjour.", "out": str(tmp_path / "a.wav")}]
    proc, calls = _engine_stub_run(tmp_path, "xtts.py", args, jobs)
    assert proc.returncode == 0, proc.stderr
    revision = "6c2b0d75eae4b7047358e3b6bd9325f857d43f77"
    assert ["snapshot", "coqui/XTTS-v2", revision] in calls
    ckpt = tmp_path / "engine" / "ckpt"
    files = ["LICENSE.txt", "REVISION", "config.json", "model.pth", "speakers_xtts.pth", "vocab.json"]
    assert ["checkpoint", str(ckpt), files] in calls
    assert (ckpt / "model.pth").read_text() == "model.pth"
    assert (ckpt / "REVISION").read_text() == revision + "\n"
    assert ["generate", "Bonjour.", "fr", 0.9] in calls
    assert ["tos", None] in calls  # accepted at setup; the worker accepts nothing itself
    # The copy is made once: a checkpoint rewritten by the library stays as it is...
    (ckpt / "model.pth").write_text("converted")
    proc, _ = _engine_stub_run(tmp_path, "xtts.py", args, jobs)
    assert proc.returncode == 0, proc.stderr
    assert (ckpt / "model.pth").read_text() == "converted"
    # ...until the pinned revision moves.
    (ckpt / "REVISION").write_text("an older revision\n")
    proc, _ = _engine_stub_run(tmp_path, "xtts.py", args, jobs)
    assert proc.returncode == 0, proc.stderr
    assert (ckpt / "model.pth").read_text() == "model.pth"
    assert (ckpt / "REVISION").read_text() == revision + "\n"


def test_xtts_worker_runs_only_once_its_licence_is_accepted(tmp_path):
    args = ["--voice", str(_reference(tmp_path)), "--seed", "1", "--speed", "1.0", "--lang", "fr"]
    jobs = [{"text": "Bonjour.", "out": str(tmp_path / "a.wav")}]
    proc, calls = _engine_stub_run(tmp_path, "xtts.py", args, jobs, accepted=False)
    assert proc.returncode == 2 and proc.stdout == "" and calls == []
    assert ("xtts: the Coqui Public Model License 1.0.0 (https://huggingface.co/coqui/XTTS-v2/"
            "blob/6c2b0d75eae4b7047358e3b6bd9325f857d43f77/LICENSE.txt) has not been accepted: "
            "read it, then run `forge setup-video --engine xtts --accept-licence`") in proc.stderr
    # An empty record, or one that does not name the licence, does not unlock it.
    for text in ("", "ok\n"):
        record = tmp_path / "engine" / "licence-accepted"
        record.write_text(text, encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-c", _BOOT, str(tmp_path / "engine" / "venv"),
             str(WORKERS / "xtts.py"), *args, str(tmp_path / "jobs.json")],
            capture_output=True, text=True, cwd=tmp_path,
            env={**os.environ, "PYTHONPATH": str(tmp_path / "lib"),
                 "STUB_LOG": str(tmp_path / "calls.json"),
                 "STUB_SNAPSHOT": str(tmp_path / "snapshot")},
        )
        assert proc.returncode == 2, (text, proc.stderr)
    # The user's own COQUI_TOS_AGREED=1 counts as acceptance.
    proc, calls = _engine_stub_run(tmp_path, "xtts.py", args, jobs, accepted=False,
                                   env={"COQUI_TOS_AGREED": "1"})
    assert proc.returncode == 0, proc.stderr
    assert ["tos", "1"] in calls


@pytest.mark.parametrize("worker, voice, weights", [
    ("omnivoice.py", "ref", "k2-fsa/OmniVoice@3fc979d"),
    ("qwen3.py", "ref", "Qwen/Qwen3-TTS-12Hz-0.6B-Base@5d83992"),
    ("xtts.py", "ref", "coqui/XTTS-v2@6c2b0d7"),
    ("pocket.py", "estelle", "kyutai/pocket-tts-without-voice-cloning@2"),
])
def test_weights_missing_from_the_cache_say_to_run_setup(tmp_path, worker, voice, weights):
    # Offline with an empty Hugging Face cache, as the reviewer ran it: one line, no
    # traceback, and not the library's advice to go online.
    voice = str(_reference(tmp_path)) if voice == "ref" else voice
    (tmp_path / "hf").mkdir()
    proc, _ = _engine_stub_run(
        tmp_path, worker, ["--voice", voice, "--seed", "1", "--speed", "1.0", "--lang", "fr"],
        [{"text": "Bonjour.", "out": str(tmp_path / "a.wav")}],
        env={"HF_HOME": str(tmp_path / "hf"), "HF_HUB_OFFLINE": "1"},
    )
    engine = worker.removesuffix(".py")
    assert proc.returncode == 1 and proc.stdout == ""
    assert "Traceback" not in proc.stderr and "HF_HUB_OFFLINE" not in proc.stderr
    assert proc.stderr.splitlines()[-1] == (
        f"{engine}: weights {weights} are not in the local cache: run "
        f"`forge setup-video --engine {engine}`"
    )


@pytest.mark.slow
@pytest.mark.parametrize("name, voice", [
    ("omnivoice", "cml-fr-296-m"), ("qwen3", "cml-fr-296-m"), ("pocket", "estelle"),
    ("whisper", None),
])
def test_installed_workers_with_an_empty_cache_say_to_run_setup(tmp_path, monkeypatch, name, voice):
    # The real libraries, offline, with an empty Hugging Face cache, on the CPU. (xtts
    # stops at its licence first unless accepted, which a test does not do for the user.)
    from forge.video.voices import VOICES, voice_file

    monkeypatch.delenv("FORGE_TTS_ENGINE_PATH", raising=False)
    python = engines.engine_python(name)
    if not python.exists():
        pytest.skip(f"{name} is not installed")
    jobs = tmp_path / "jobs.json"
    jobs.write_text("[]", encoding="utf-8")
    if voice is None:
        args = ["--lang", "fr"]
    else:
        given = str(voice_file(voice)) if voice in VOICES else voice
        if voice in VOICES and not voice_file(voice).exists():
            pytest.skip(f"the reference voice {voice} is not fetched")
        args = ["--voice", given, "--seed", "1", "--speed", "1.0", "--lang", "fr"]
    (tmp_path / "hf").mkdir()
    env = {**os.environ, "HF_HOME": str(tmp_path / "hf"), "HF_HUB_OFFLINE": "1",
           "CUDA_VISIBLE_DEVICES": ""}
    proc = subprocess.run([str(python), str(engines.engine_info(name).worker), *args, str(jobs)],
                          capture_output=True, text=True, env=env, timeout=600)
    assert proc.returncode == 1 and proc.stdout == ""
    assert "Traceback" not in proc.stderr and "HF_HUB_OFFLINE" not in proc.stderr
    last = proc.stderr.splitlines()[-1]
    assert last.endswith("not in the local cache: run `forge setup-video"
                         + ("`" if name == "whisper" else f" --engine {name}`")), last


def test_a_worker_out_of_gpu_memory_names_the_lighter_engines(tmp_path):
    proc, _ = _engine_stub_run(
        tmp_path, "omnivoice.py", ["--voice", str(_reference(tmp_path)), "--seed", "1", "--speed", "1.0"],
        [{"text": "Too long.", "out": str(tmp_path / "a.wav")}],
    )
    assert proc.returncode == 1 and proc.stdout == ""
    err = proc.stderr.splitlines()
    assert "Traceback (most recent call last):" in err
    assert err[-2].endswith("OutOfMemoryError: CUDA out of memory. Tried to allocate 2.00 GiB")
    assert err[-1] == ("omnivoice: out of GPU memory: close what else uses the GPU, or use a "
                       "lighter engine: piper or pocket, on the CPU")


def test_pocket_worker_asks_only_for_the_ungated_weights(tmp_path):
    proc, calls = _engine_stub_run(
        tmp_path, "pocket.py", ["--voice", "estelle", "--seed", "1", "--speed", "1.0"],
        [{"text": "Bonjour.", "out": str(tmp_path / "a.wav")}],
    )
    assert proc.returncode == 0, proc.stderr
    config = next(c[1] for c in calls if c[0] == "load")
    assert config == {"weights_path": "hf://kyutai/pocket-tts-without-voice-cloning/languages/"
                      "french/model.safetensors@2"}
    assert ["prompt", "french/estelle"] in calls


@pytest.mark.parametrize("worker, args, code, message", [
    ("qwen3.py", ["--speed", "1.15"], 2, "no pace control"),
    ("pocket.py", ["--speed", "1.15"], 2, "no pace control"),
    ("pocket.py", ["--lang", "en"], 2, "only the French model"),
    ("qwen3.py", ["--lang", "xx"], 2, "no 'xx'"),
    ("xtts.py", [], 2, "needs the language"),
    ("xtts.py", ["--lang", "xx"], 2, "no 'xx'"),
    ("omnivoice.py", ["--voice", "/nowhere/v.wav"], 1, "reference voice not found"),
    ("qwen3.py", ["--voice", "/nowhere/v.wav"], 1, "reference voice not found"),
    ("xtts.py", ["--voice", "/nowhere/v.wav", "--lang", "fr"], 1, "reference voice not found"),
])
def test_engine_workers_refuse_what_they_cannot_do(tmp_path, worker, args, code, message):
    voice = "estelle" if worker == "pocket.py" else str(_reference(tmp_path))
    base = {"--voice": voice, "--seed": "1", "--speed": "1.0"}
    base.update(dict(zip(args[::2], args[1::2])))
    proc, _ = _engine_stub_run(
        tmp_path, worker, [x for kv in base.items() for x in kv],
        [{"text": "Bonjour.", "out": str(tmp_path / "a.wav")}],
    )
    assert proc.returncode == code
    assert message in proc.stderr
    assert proc.stdout == ""


# --- tts -----------------------------------------------------------------------


def test_spoken_text_applies_pronunciation_whole_words_longest_first():
    from forge.video.tts import spoken_text

    rules = {"Var": "variance", "Var(X)": "variance de X", "X": "iks", "σ": "sigma"}
    assert spoken_text("Var(X) et Var Y, σ.", rules) == "variance de X et variance Y, sigma."
    # Whole words only, case-sensitive, and a replacement is not replaced again.
    assert spoken_text("Variable var X", rules) == "Variable var iks"
    assert spoken_text("Rien.", {}) == "Rien."


def test_spoken_text_keeps_the_stop_of_a_key_that_ends_the_sentence():
    from forge.video.tts import spoken_text

    rules = {"i.i.d.": "i, i, dé", "etc.": "et cetera."}
    assert spoken_text("Les observations sont i.i.d.", rules) == "Les observations sont i, i, dé."
    assert spoken_text("Les observations sont i.i.d. ", rules) == "Les observations sont i, i, dé. "
    # Inside the sentence the stop is the key's own; a value with its own stop keeps one.
    assert spoken_text("Des i.i.d. tirages.", rules) == "Des i, i, dé tirages."
    assert spoken_text("Des lois, etc.", rules) == "Des lois, et cetera."
    assert spoken_text("Sont-elles i.i.d. ?", rules) == "Sont-elles i, i, dé ?"
    # Exactly one final stop, the sentence's, whatever stop the value ends with.
    for value in ("i, i, dé!", "i, i, dé?", "i, i, dé…", "i, i, dé.", "i, i, dé. ", "i, i, dé !"):
        assert spoken_text("Elles sont i.i.d.", {"i.i.d.": value}) == "Elles sont i, i, dé.", value
        assert spoken_text("Sont-elles i.i.d.?", {"i.i.d.": value}) == "Sont-elles i, i, dé?", value
    assert spoken_text("Elles sont i.i.d...", {"i.i.d.": "i, i, dé!"}) == "Elles sont i, i, dé..."
    assert spoken_text("Elles sont iid", {"iid": "i, i, dé!"}) == "Elles sont i, i, dé"


def test_clip_key_formula(fake, monkeypatch):
    import forge.video.tts as tts_module
    from forge.video.spec import VideoSpec
    from forge.video.tts import clip_key

    spec = VideoSpec.model_validate({"title": "T", "engine": "fake", "voice": "fr_FR-fake"})
    assert clip_key(spec, "Bonjour.") == _key("Bonjour.")
    assert len(clip_key(spec, "Bonjour.")) == 16
    monkeypatch.delenv("FORGE_TTS_ENGINE_PATH")
    slower = VideoSpec.model_validate({"title": "T", "length_scale": 1.25})
    assert clip_key(slower, "a") == _key(
        "a", engine="piper", voice=slower.voice, speed=0.8,
        revision=engines.ENGINES["piper"].revision,
    )
    # The language and the engine's revision are in the key: either one changed makes the
    # clips again.
    english = slower.model_copy(update={"lang": "en"})
    assert clip_key(english, "a") != clip_key(slower, "a")
    assert clip_key(english, "a") == _key(
        "a", engine="piper", voice=slower.voice, speed=0.8, lang="en",
        revision=engines.ENGINES["piper"].revision,
    )
    real = tts_module.engine_info
    monkeypatch.setattr(
        tts_module, "engine_info",
        lambda name: dataclasses.replace(real(name), revision=real(name).revision + "-next"),
    )
    assert clip_key(slower, "a") != _key(
        "a", engine="piper", voice=slower.voice, speed=0.8,
        revision=engines.ENGINES["piper"].revision,
    )


def test_the_default_step_count_keeps_the_clip_keys_another_changes_them(monkeypatch):
    from forge.video.spec import VideoSpec
    from forge.video.tts import clip_key

    monkeypatch.delenv("FORGE_TTS_ENGINE_PATH", raising=False)
    said = "Bonjour à tous."
    omnivoice = {"title": "T", "engine": "omnivoice", "voice": "cml-fr-296-m", "speed": 1.1,
                 "lang": "fr"}

    def key(**extra):
        return clip_key(VideoSpec.model_validate({**omnivoice, **extra}), said)

    # The keys clips had before `steps:` existed, byte for byte: a lecture's clips are 20
    # minutes of GPU time to make again.
    assert key() == "fe45416c3eee036e"
    assert clip_key(VideoSpec.model_validate({"title": "T"}), said) == "a120f688aca232b2"
    revision = engines.ENGINES["omnivoice"].revision
    assert key() == _key(said, engine="omnivoice", voice="cml-fr-296-m", speed=1.1,
                         revision=revision)
    # The default written out is the same clip as no `steps:`.
    assert engines.ENGINES["omnivoice"].steps == 16
    assert key(steps=16) == key()
    # Any other step count is another clip, never one made at the default.
    assert key(steps=32) == _key(said, engine="omnivoice", voice="cml-fr-296-m", speed=1.1,
                                 revision=revision, steps=32)
    assert len({key(), key(steps=4), key(steps=24), key(steps=32), key(steps=64)}) == 5


@needs_ffmpeg
def test_a_videos_step_count_reaches_the_engine_and_keys_its_clips(stepped, tmp_path, capsys):
    said = "Bonjour à tous."
    proj = _project(tmp_path / "v", [_scene("a", said)])
    base = (proj / "video.yaml").read_text().replace('"fake"', '"omnivoice"')

    def run(extra: str = "") -> list[str]:
        (proj / "video.yaml").write_text(base[:-1] + extra + "}" if extra else base)
        assert _tts(proj) == 0
        return capsys.readouterr().out.splitlines()

    clips = proj / "audio" / "clips"
    out = run()
    assert [j.get("num_step") for j in _jobs(stepped)] == [None]  # nothing passed
    assert (clips / f"{_key(said, engine='omnivoice')}.wav").exists()
    assert not any("decoding steps" in line for line in out)
    # The default written out: passed on, but the clip is the one already made.
    out = run(', "steps": 16')
    assert len(_jobs(stepped)) == 1
    assert not any("decoding steps" in line for line in out)
    # Another step count: a new clip, made with it, and said on the first line.
    out = run(', "steps": 32')
    assert [j.get("num_step") for j in _jobs(stepped)] == [None, 32]
    assert (clips / f"{_key(said, engine='omnivoice', steps=32)}.wav").exists()
    assert out[0] == "tts: omnivoice at 32 decoding steps, not its default 16"
    # Back to the default: its clip is still cached.
    run()
    assert len(_jobs(stepped)) == 2


@needs_ffmpeg
@pytest.mark.parametrize("edge, low, high", [
    (0.02, 0.62, 0.69),   # quiet edges (about -39 dB) are speech: kept, plus padding
    (0.0, 0.50, 0.565),   # pure silence goes, but for at most 30 ms each side
])
def test_finish_clip_trims_silence_but_keeps_quiet_edges(tmp_path, edge, low, high):
    from forge.video.tts import finish_clip

    raw = tmp_path / "raw.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-f", "lavfi", "-i", f"anoisesrc=d=0.06:a={edge}:r=22050:seed=1",
         "-f", "lavfi", "-i", "sine=f=440:d=0.5:r=22050",
         "-f", "lavfi", "-i", "anullsrc=r=22050:cl=mono",
         "-filter_complex",
         "[2]atrim=duration=0.5[s1];[2]atrim=duration=0.5[s2];[0]asplit[n1][n2];"
         "[s1][n1][1][n2][s2]concat=n=5:v=0:a=1,"
         "aformat=sample_fmts=s16:channel_layouts=mono",
         str(raw)],
        check=True,
    )
    out = tmp_path / "out.wav"
    finish_clip(raw, out)
    assert low <= _frames(out) / 48000 <= high


@needs_ffmpeg
def test_tts_builds_clips_scene_audio_and_timings(fake, tmp_path):
    proj = _project(tmp_path / "v", TWO_SCENES, '"pause_sentence": 0.25, "pause_scene": 0.75')
    (proj / "durations.json").write_text("{}")
    assert _tts(proj) == 0
    texts = ["Bonjour à tous.", "On commence.", "Voici la suite.", "Et la fin du cours."]
    assert sorted(j["text"] for j in _jobs(fake)) == sorted(texts)
    assert not (proj / "durations.json").exists()

    timings = read_timings(proj)
    qc_log = json.loads((proj / "audio" / "qc.json").read_text())
    for scene in TWO_SCENES:
        timing = timings.scenes[scene["id"]]
        pos = 0
        for sentence in timing.sentences:
            frames = _frames(proj / "audio" / "clips" / f"{_key(sentence.text)}.wav")
            assert sentence.start == pytest.approx(pos / 48000, abs=1e-3)
            assert sentence.end == pytest.approx((pos + frames) / 48000, abs=1e-3)
            # The fake tone lasts 0.06 s per character; trimming leaves it whole.
            assert frames / 48000 == pytest.approx(0.06 * len(sentence.text), abs=0.01)
            pos += frames + 0.25 * 48000
            entry = qc_log[_key(sentence.text)]
            words = [[m.group(), round(0.06 * m.start(), 3)] for m in re.finditer(r"\S+", sentence.text)]
            assert entry == {"seed": 1234, "wer": 0.0, "heard": sentence.text, "words": words}
        assert [s.text for s in timing.sentences] == [t for t in texts if t in scene["narration"]]
        scene_frames = pos - 0.25 * 48000 + 0.75 * 48000
        assert timing.duration == pytest.approx(scene_frames / 48000, abs=1e-3)
        assert _frames(proj / "audio" / f"{scene['id']}.wav") == scene_frames


@needs_ffmpeg
def test_tts_times_the_words_of_each_sentence(fake, tmp_path):
    """Word starts from the scene's start, as written; the fake take lasts 0.06 s per
    character and its fake transcript times each word so."""
    proj = _project(tmp_path / "v", [_scene("intro", "Bonjour à tous. On commence, réciproquement.")])
    assert _tts(proj) == 0
    first, second = read_timings(proj).scenes["intro"].sentences
    assert [(w.w, w.start, w.est) for w in first.words] == [
        ("Bonjour", 0.0, None), ("à", 0.48, None), ("tous", 0.6, None)]
    assert [(w.w, w.est) for w in second.words] == [("On", None), ("commence", None),
                                                    ("réciproquement", None)]
    assert second.words[2].start == pytest.approx(second.start + 0.06 * len("On commence, "), abs=1e-3)
    assert '"est"' not in (proj / "timings.json").read_text()


@needs_ffmpeg
def test_clips_checked_before_word_times_are_heard_again_not_made_again(fake, tmp_path, monkeypatch):
    proj = _project(tmp_path / "v", TWO_SCENES)
    assert _tts(proj) == 0
    records_path = proj / "audio" / "qc.json"
    records = json.loads(records_path.read_text())
    old = _key("On commence.")
    del records[old]["words"]  # as the check kept it before word times
    records_path.write_text(json.dumps(records))
    heard = tmp_path / "heard.log"
    monkeypatch.setenv("FAKE_TRANSCRIBER_LOG", str(heard))
    jobs = len(_jobs(fake))
    assert _tts(proj) == 0
    assert len(_jobs(fake)) == jobs  # nothing synthesised
    assert [Path(line).name for line in heard.read_text().splitlines()] == [f"{old}.wav"]
    assert json.loads(records_path.read_text())[old]["words"] == [["On", 0.0], ["commence.", 0.18]]
    assert read_timings(proj).scenes["intro"].sentences[1].words[1].w == "commence"
    heard.unlink()
    assert _tts(proj) == 0 and not heard.exists()  # all timed: the transcriber is not run


@needs_ffmpeg
def test_no_qc_leaves_the_words_untimed(fake, tmp_path):
    proj = _project(tmp_path / "v", TWO_SCENES)
    assert _tts(proj, "--no-qc") == 0
    assert all(s.words is None for t in read_timings(proj).scenes.values() for s in t.sentences)
    assert '"words"' not in (proj / "timings.json").read_text()


def test_word_times_take_the_heard_words_and_estimate_the_others():
    from forge.video.qc import word_times

    heard = [("Prenons", 0.1), ("réciproquement", 0.9), ("la", 1.8), ("de", 2.0), ("x", 2.2)]
    got = word_times("Prenons, réciproquement, la montée de x.", heard, "fr", 3.0)
    assert [w for w, _, _ in got] == ["Prenons", "réciproquement", "la", "montée", "de", "x"]
    assert [(t, est) for _, t, est in got if not est] == [(0.1, False), (0.9, False), (1.8, False),
                                                       (2.0, False), (2.2, False)]
    (_, t, est), = [g for g in got if g[0] == "montée"]  # not heard: between its neighbours
    assert est and 1.8 < t < 2.0
    # Nothing heard at all: spread over the clip by length.
    spread = word_times("Un deux trois.", [], "fr", 1.4)
    assert [round(t, 2) for _, t, _ in spread] == [0.0, 0.3, 0.8] and all(e for *_, e in spread)


def test_word_times_align_numbers_and_elisions_as_the_check_does():
    from forge.video.qc import word_times

    heard = [("l'erreur", 0.2), ("vaut", 0.7), ("0,25.", 1.0)]
    got = word_times("L'erreur vaut 0,25.", heard, "fr", 1.6)
    assert [(w, t, est) for w, t, est in got] == [
        ("L", 0.2, False), ("erreur", 0.2, False), ("vaut", 0.7, False), ("0,25", 1.0, False)]


@pytest.mark.slow
def test_the_real_transcriber_times_the_words_of_a_take(tmp_path, monkeypatch):
    """piper says a sentence, faster-whisper hears it with word times; the tts step
    keeps them in timings.json, in order, inside the sentence."""
    monkeypatch.delenv("FORGE_TTS_ENGINE_PATH", raising=False)
    if not engines.engine_python("whisper").exists() or not engines.engine_python("piper").exists():
        pytest.skip("needs the piper engine and the transcriber installed")
    from forge.video.setup import voice_paths

    if not all(p.exists() for p in voice_paths("fr_FR-siwis-medium")):
        pytest.skip("the piper voice fr_FR-siwis-medium is not fetched")
    text = "On trace la courbe, puis réciproquement on lit le seuil sur l'axe."
    proj = _project(tmp_path / "v", [_scene("a", text)])
    data = json.loads((proj / "video.yaml").read_text())
    data.update(engine="piper", voice="fr_FR-siwis-medium")
    (proj / "video.yaml").write_text(json.dumps(data, ensure_ascii=False))
    assert _tts(proj) == 0
    sentence = read_timings(proj).scenes["a"].sentences[0]
    words = sentence.words
    assert [w.w for w in words] == ["On", "trace", "la", "courbe", "puis", "réciproquement", "on",
                                    "lit", "le", "seuil", "sur", "l", "axe"]
    starts = [w.start for w in words]
    assert starts == sorted(starts) and sentence.start <= starts[0] and starts[-1] < sentence.end
    assert sum(bool(w.est) for w in words) <= 2
    cue = next(w for w in words if w.w == "réciproquement")
    assert not cue.est and 0.3 * sentence.end < cue.start < 0.8 * sentence.end


@needs_ffmpeg
def test_tts_ends_with_the_length_and_pace_of_each_scene(fake, tmp_path, capsys):
    scenes = [_scene("intro", "Bonjour à tous. On commence."),
              _scene("suite", "Voici la suite : 1,5 % — et la fin.")]
    proj = _project(tmp_path / "v", scenes)
    assert _tts(proj) == 0
    timings = read_timings(proj).scenes
    out = capsys.readouterr().out.splitlines()
    # Words as written; a lone sign or dash is not a word.
    total = timings["intro"].duration + timings["suite"].duration
    speech = sum(s.end - s.start for t in timings.values() for s in t.sentences)
    assert 0 < speech < total
    assert out[-5:] == [
        f"intro  {timings['intro'].duration:.1f}s  5 words",
        f"suite  {timings['suite'].duration:.1f}s  7 words",
        f"total  {total:.1f}s  12 words, {speech:.1f}s of speech",
        f"spoken pace  {60 * 12 / speech:.0f} words per minute (speech only, pauses excluded)",
        f"overall pace  {60 * 12 / total:.0f} words per minute (whole duration, pauses included)",
    ]
    assert _tts(proj, "--no-qc") == 0  # nothing to make: still the summary
    assert capsys.readouterr().out.splitlines()[-1].startswith("overall pace  ")


@needs_ffmpeg
def test_second_run_synthesises_nothing_and_touches_nothing(fake, tmp_path):
    proj = _project(tmp_path / "v", TWO_SCENES)
    assert _tts(proj) == 0
    outputs = [proj / "timings.json", proj / "audio" / "intro.wav", proj / "audio" / "suite.wav"]
    before = [p.stat().st_mtime_ns for p in outputs]
    jobs = len(_jobs(fake))
    assert _tts(proj) == 0
    assert len(_jobs(fake)) == jobs
    assert [p.stat().st_mtime_ns for p in outputs] == before


@needs_ffmpeg
def test_editing_one_sentence_synthesises_one_clip_and_rebuilds_one_scene(fake, tmp_path):
    proj = _project(tmp_path / "v", TWO_SCENES)
    assert _tts(proj) == 0
    intro = proj / "audio" / "intro.wav"
    before = intro.stat().st_mtime_ns
    jobs = len(_jobs(fake))
    edited = [TWO_SCENES[0], _scene("suite", "Voici la suite. Et la fin du chapitre.")]
    _project(proj, edited)
    assert _tts(proj) == 0
    assert [j["text"] for j in _jobs(fake)[jobs:]] == ["Et la fin du chapitre."]
    assert intro.stat().st_mtime_ns == before
    assert read_timings(proj).scenes["suite"].sentences[1].text == "Et la fin du chapitre."


@needs_ffmpeg
def test_a_clip_made_again_rebuilds_its_scene(fake, tmp_path):
    proj = _project(tmp_path / "v", TWO_SCENES)
    assert _tts(proj) == 0
    (proj / "audio" / "clips" / f"{_key('On commence.')}.wav").unlink()
    intro, suite = proj / "audio" / "intro.wav", proj / "audio" / "suite.wav"
    before = intro.stat().st_mtime_ns, suite.stat().st_mtime_ns
    assert _tts(proj) == 0
    assert [j["text"] for j in _jobs(fake)][-1] == "On commence."
    assert intro.stat().st_mtime_ns != before[0]
    assert suite.stat().st_mtime_ns == before[1]


@needs_ffmpeg
def test_changed_pauses_rebuild_scene_audio_without_synthesis(fake, tmp_path):
    proj = _project(tmp_path / "v", TWO_SCENES)
    assert _tts(proj) == 0
    jobs = len(_jobs(fake))
    first = read_timings(proj).scenes["intro"]
    _project(proj, TWO_SCENES, '"pause_sentence": 0.6')
    assert _tts(proj) == 0
    assert len(_jobs(fake)) == jobs
    second = read_timings(proj).scenes["intro"]
    assert second.sentences[1].start == pytest.approx(first.sentences[1].start + 0.2, abs=1e-3)
    assert _frames(proj / "audio" / "intro.wav") / 48000 == pytest.approx(second.duration, abs=1e-3)


@needs_ffmpeg
def test_clip_failing_three_times_exits_1_and_is_not_cached(fake, tmp_path, monkeypatch, capsys):
    bad = "Et la fin du cours."
    monkeypatch.setenv("FAKE_HEARD", json.dumps(
        {bad: {"1234": "Et la faim du court.", "1235": "Elle a fait un cours.", "1236": "Et là."}}
    ))
    proj = _project(tmp_path / "v", TWO_SCENES)
    assert _tts(proj) == 1
    assert [j["seed"] for j in _jobs(fake) if j["text"] == bad] == [1234, 1235, 1236]
    assert not (proj / "audio" / "clips" / f"{_key(bad)}.wav").exists()
    record = json.loads((proj / "audio" / "qc.json").read_text())[_key(bad)]
    assert record["seed"] == 1236 and record["heard"] == "Et là."
    assert record["failed"].startswith("word error rate")
    err = capsys.readouterr().err
    assert "sentence indices start at 0" in err
    lines = err.splitlines()
    at = next(i for i, x in enumerate(lines) if "scene suite" in x)
    assert lines[at].startswith("  scene suite, sentence 1: word error rate")
    assert lines[at + 1] == f'    expected: "{bad}"'
    assert lines[at + 2] == '    heard:    "Et là."'
    take = proj / "audio" / "raw" / f"{_key(bad)}.trim.wav"
    assert lines[at + 3] == f"    last take, for a person to listen to: {take}"
    assert take.exists()
    assert "listen to the last take" not in err.lower()
    assert not (proj / "timings.json").exists()
    # The good clips are cached: a second run retries only the bad one.
    jobs = len(_jobs(fake))
    assert _tts(proj) == 1
    assert {j["text"] for j in _jobs(fake)[jobs:]} == {bad}


@needs_ffmpeg
def test_a_wrong_number_is_named_in_the_error_and_qc_json(fake, tmp_path, monkeypatch, capsys):
    sentence = "Le seuil de ce test vaut trente pour cent."
    heard = "Le seuil de ce test vaut 13 %."
    monkeypatch.setenv("FAKE_HEARD", json.dumps(
        {sentence: {"1234": heard, "1235": heard, "1236": heard}}
    ))
    proj = _project(tmp_path / "v", [_scene("a", sentence)])
    assert _tts(proj) == 1
    reason = "numbers differ: expected 30 %, heard 13 %"
    assert json.loads((proj / "audio" / "qc.json").read_text())[_key(sentence)]["failed"] == reason
    err = capsys.readouterr().err
    assert f"  scene a, sentence 0: {reason}\n" in err
    # A ready-to-paste qc_accept entry, and when not to use it.
    assert "never for a different word or number" in err
    assert yaml.safe_load(err[err.index("qc_accept:"):]) == {
        "qc_accept": [{"text": sentence, "heard": heard}]
    }


@needs_ffmpeg
def test_qc_accept_accepts_exactly_the_listed_transcript(fake, tmp_path, monkeypatch, capsys):
    sentence = "Le seuil vaut trente pour cent."
    monkeypatch.setenv("FAKE_HEARD", json.dumps(
        {sentence: {seed: "Le seuil vaut 0,3." for seed in ("1234", "1235", "1236")}}
    ))
    other = '"qc_accept": [{"text": "Le seuil vaut trente pour cent.", "heard": "Le seuil vaut 0,4."}]'
    proj = _project(tmp_path / "other", [_scene("a", sentence)], other)
    assert _tts(proj) == 1
    record = json.loads((proj / "audio" / "qc.json").read_text())[_key(sentence)]
    assert record["failed"].startswith("numbers differ") and "accepted" not in record
    # Compared as tokens: case and punctuation do not matter, the number does.
    listed = '"qc_accept": [{"text": "Le seuil vaut trente pour cent.", "heard": "le seuil vaut 0,3"}]'
    proj = _project(tmp_path / "listed", [_scene("a", sentence)], listed)
    assert _tts(proj) == 0
    record = json.loads((proj / "audio" / "qc.json").read_text())[_key(sentence)]
    assert record.pop("words")[-1] == ["0,3.", 0.84]  # the words heard, timed
    assert record == {
        "seed": 1234, "wer": 0.5, "heard": "Le seuil vaut 0,3.", "accepted": "listed in qc_accept",
    }
    assert "unused" not in capsys.readouterr().err


@needs_ffmpeg
def test_a_qc_accept_entry_for_no_sentence_is_reported_unused(fake, tmp_path, capsys):
    extra = '"qc_accept": [{"text": "Une phrase absente.", "heard": "1 phrase absente."}]'
    proj = _project(tmp_path / "v", TWO_SCENES, extra)
    assert _tts(proj) == 0
    assert 'tts: unused qc_accept entry: no sentence reads "Une phrase absente."' in (
        capsys.readouterr().err
    )


@needs_ffmpeg
def test_clip_passing_on_retry_records_the_seed(fake, tmp_path, monkeypatch):
    bad = "On commence."
    monkeypatch.setenv("FAKE_HEARD", json.dumps({bad: {"1234": "On commença."}}))
    proj = _project(tmp_path / "v", TWO_SCENES)
    assert _tts(proj) == 0
    assert [j["seed"] for j in _jobs(fake) if j["text"] == bad] == [1234, 1235]
    entry = json.loads((proj / "audio" / "qc.json").read_text())[_key(bad)]
    assert entry.pop("words") == [["On", 0.0], ["commence.", 0.18]]  # the passing take's
    assert entry == {"seed": 1235, "wer": 0.0, "heard": bad}
    # The key keeps the spec's seed.
    assert (proj / "audio" / "clips" / f"{_key(bad)}.wav").exists()


@needs_ffmpeg
def test_pronunciation_changes_spoken_text_and_key_not_subtitles(fake, tmp_path):
    scenes = [_scene("a", "Soit σ positif.")]
    proj = _project(tmp_path / "v", scenes, '"pronunciation": {"σ": "sigma"}')
    assert _tts(proj) == 0
    assert [j["text"] for j in _jobs(fake)] == ["Soit sigma positif."]
    assert (proj / "audio" / "clips" / f"{_key('Soit sigma positif.')}.wav").exists()
    assert read_timings(proj).scenes["a"].sentences[0].text == "Soit σ positif."


@needs_ffmpeg
def test_old_length_scale_reaches_the_engine_as_speed(fake, tmp_path):
    proj = _project(tmp_path / "v", [_scene("a", "Bonjour à tous.")], '"length_scale": 1.25')
    assert _tts(proj) == 0
    assert [(j["voice"], j["speed"]) for j in _jobs(fake)] == [("fr_FR-fake", 0.8)]
    assert (proj / "audio" / "clips" / f"{_key('Bonjour à tous.', speed=0.8)}.wav").exists()


@needs_ffmpeg
def test_piper_gets_the_voice_file(fake, tmp_path, monkeypatch, capsys):
    import forge.video.tts as tts_module

    monkeypatch.setenv(
        "FORGE_TTS_ENGINE_PATH",
        f"piper={sys.executable}:{FIXTURES / 'fake_engine.py'},"
        f"whisper={sys.executable}:{FIXTURES / 'fake_transcriber.py'}",
    )
    onnx, config = tmp_path / "fr_FR-x-medium.onnx", tmp_path / "fr_FR-x-medium.onnx.json"
    monkeypatch.setattr(tts_module, "voice_paths", lambda name: (onnx, config))
    proj = _project(tmp_path / "v", [_scene("a", "Bonjour à tous.")])
    text = (proj / "video.yaml").read_text()
    (proj / "video.yaml").write_text(text.replace('"fake"', '"piper"'))
    assert _tts(proj) == 1  # no voice file yet
    assert "forge setup-video --voice fr_FR-fake" in capsys.readouterr().err
    onnx.write_text("x")
    config.write_text("x")
    assert _tts(proj) == 0
    assert [j["voice"] for j in _jobs(fake)] == [str(onnx)]
    key = _key("Bonjour à tous.", engine="piper")
    assert (proj / "audio" / "clips" / f"{key}.wav").exists()


@needs_ffmpeg
def test_no_qc_skips_the_transcript_check(fake, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_HEARD", json.dumps({"On commence.": {"1234": "Rien du tout."}}))
    # The transcriber must not even start.
    monkeypatch.setenv(
        "FORGE_TTS_ENGINE_PATH",
        f"fake={sys.executable}:{FIXTURES / 'fake_engine.py'},whisper=/nonexistent/python:/x.py",
    )
    proj = _project(tmp_path / "v", TWO_SCENES)
    assert _tts(proj, "--no-qc") == 0
    assert "--no-qc" in capsys.readouterr().err
    assert (proj / "audio" / "clips" / f"{_key('On commence.')}.wav").exists()
    assert not (proj / "audio" / "qc.json").exists()
    assert set(read_timings(proj).scenes) == {"intro", "suite"}


@needs_ffmpeg
def test_clips_made_under_no_qc_are_checked_by_the_next_run(fake, tmp_path, monkeypatch, capsys):
    bad = "On commence."
    monkeypatch.setenv("FAKE_HEARD", json.dumps({bad: {"1234": "Rien du tout."}}))
    proj = _project(tmp_path / "v", TWO_SCENES)
    assert _tts(proj, "--no-qc") == 0
    assert "the next run without --no-qc checks them" in capsys.readouterr().err
    jobs = len(_jobs(fake))
    assert _tts(proj) == 0
    assert [(j["text"], j["seed"]) for j in _jobs(fake)[jobs:]] == [(bad, 1235)]
    records = json.loads((proj / "audio" / "qc.json").read_text())
    texts = ["Bonjour à tous.", bad, "Voici la suite.", "Et la fin du cours."]
    assert {k: r["seed"] for k, r in records.items()} == {
        _key(t): 1235 if t == bad else 1234 for t in texts
    }
    # Checked once: a third run has nothing to do.
    assert _tts(proj) == 0
    assert len(_jobs(fake)) == jobs + 1


@needs_ffmpeg
def test_an_unchecked_clip_that_fails_leaves_the_cache(fake, tmp_path, monkeypatch):
    bad = "On commence."
    proj = _project(tmp_path / "v", TWO_SCENES)
    assert _tts(proj, "--no-qc") == 0
    monkeypatch.setenv("FAKE_HEARD", json.dumps(
        {bad: {"1234": "Rien.", "1235": "Rien.", "1236": "Rien."}}
    ))
    assert _tts(proj) == 1
    assert not (proj / "audio" / "clips" / f"{_key(bad)}.wav").exists()
    assert "failed" in json.loads((proj / "audio" / "qc.json").read_text())[_key(bad)]


@needs_ffmpeg
def test_qc_records_are_saved_after_each_round(fake, tmp_path, monkeypatch):
    """A transcriber that dies in the retry round keeps the first round's records."""
    bad = "On commence."
    monkeypatch.setenv("FAKE_HEARD", json.dumps({bad: {"1234": "Rien du tout."}}))
    monkeypatch.setenv("FAKE_TRANSCRIBER_CRASH_SEED", "1235")
    proj = _project(tmp_path / "v", TWO_SCENES)
    with pytest.raises(SystemExit, match="whisper worker failed"):
        _tts(proj)
    records = json.loads((proj / "audio" / "qc.json").read_text())
    assert set(records) == {_key(t) for t in
                            ["Bonjour à tous.", "Voici la suite.", "Et la fin du cours."]}


@needs_ffmpeg
def test_no_qc_still_rejects_a_silent_take(fake, tmp_path, monkeypatch, capsys):
    """A take with no sound is made again with the next seed, and after three silent
    takes the sentence fails: the scene is not assembled with silence."""
    quiet = "On commence."
    monkeypatch.setenv("FAKE_ENGINE_SILENT", json.dumps({quiet: [1234]}))
    proj = _project(tmp_path / "a", TWO_SCENES)
    assert _tts(proj, "--no-qc") == 0
    assert [j["seed"] for j in _jobs(fake) if j["text"] == quiet] == [1234, 1235]
    monkeypatch.setenv("FAKE_ENGINE_SILENT", json.dumps({quiet: [1234, 1235, 1236]}))
    proj = _project(tmp_path / "b", TWO_SCENES)
    assert _tts(proj, "--no-qc") == 1
    err = capsys.readouterr().err
    assert "1 clip(s) came out 3 times with no sound, or too quiet to use (peak below about -42" in err
    assert f'scene intro, sentence 1: "{quiet}"' in err
    assert not (proj / "audio" / "clips" / f"{_key(quiet)}.wav").exists()
    assert not (proj / "audio" / "intro.wav").exists() and not (proj / "timings.json").exists()


@needs_ffmpeg
def test_the_check_fails_a_silent_take_whatever_is_heard(fake, tmp_path, monkeypatch, capsys):
    quiet = "On commence."
    # The fake transcriber hears the sentence even in silence; the take still fails.
    monkeypatch.setenv("FAKE_ENGINE_SILENT", json.dumps({quiet: [1234]}))
    proj = _project(tmp_path / "a", TWO_SCENES)
    assert _tts(proj) == 0
    assert json.loads((proj / "audio" / "qc.json").read_text())[_key(quiet)]["seed"] == 1235
    monkeypatch.setenv("FAKE_ENGINE_SILENT", json.dumps({quiet: [1234, 1235, 1236]}))
    proj = _project(tmp_path / "b", TWO_SCENES)
    capsys.readouterr()
    assert _tts(proj) == 1
    assert json.loads((proj / "audio" / "qc.json").read_text())[_key(quiet)]["failed"] == (
        "no sound, or too quiet to use (peak below about -42 dBFS)"
    )
    # qc_accept cannot clear it, so the listing offers no qc_accept entry for it.
    err = capsys.readouterr().err
    assert "scene intro, sentence 1: no sound, or too quiet to use" in err
    assert "qc_accept" not in err
    extra = '"qc_accept": [{"text": "On commence.", "heard": "On commence."}]'
    proj = _project(tmp_path / "c", TWO_SCENES, extra)
    assert _tts(proj) == 1


@needs_ffmpeg
def test_a_take_too_quiet_to_use_is_silent_once_finished(tmp_path):
    """The trim takes away a take whose peak is below about -42 dBFS (a sine)."""
    import math
    import struct
    import wave

    from forge.video.tts import _silent, finish_clip

    for peak_db, silent in ((-40, False), (-44, True)):
        raw, out = tmp_path / f"{peak_db}.wav", tmp_path / f"{peak_db}.trim.wav"
        amplitude = 32767 * 10 ** (peak_db / 20)
        with wave.open(str(raw), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24_000)
            w.writeframes(b"".join(
                struct.pack("<h", round(amplitude * math.sin(2 * math.pi * 220 * i / 24_000)))
                for i in range(24_000)
            ))
        finish_clip(raw, out)
        assert _silent(out) == silent, peak_db


@needs_ffmpeg
def test_the_videos_opposites_fail_a_clip_that_swaps_them(fake, tmp_path, monkeypatch):
    sentence = "La classe prédite est survie pour ce patient."
    heard = "La classe prédite est décès pour ce patient."
    monkeypatch.setenv("FAKE_HEARD", json.dumps({sentence: {s: heard for s in ("1234", "1235", "1236")}}))
    proj = _project(tmp_path / "plain", [_scene("a", sentence)])
    assert _tts(proj) == 0  # an ordinary word: within the tolerance
    proj = _project(tmp_path / "listed", [_scene("a", sentence)], '"opposites": [["survie", "décès"]]')
    assert _tts(proj) == 1
    assert json.loads((proj / "audio" / "qc.json").read_text())[_key(sentence)]["failed"] == (
        "opposite word: expected « survie », heard « décès »"
    )


@needs_ffmpeg
def test_letters_spelt_by_a_pronunciation_entry_may_be_heard_glued(fake, tmp_path, monkeypatch):
    sentence, spoken = "Les k-nn.", "Les ka-ène-ène."
    monkeypatch.setenv("FAKE_HEARD", json.dumps({spoken: {"1234": "Les KNN."}}))
    extra = '"pronunciation": {"k-nn": "ka-ène-ène"}'
    proj = _project(tmp_path / "v", [_scene("a", sentence)], extra)
    assert _tts(proj) == 0
    record = json.loads((proj / "audio" / "qc.json").read_text())[_key(spoken)]
    assert record == {"seed": 1234, "wer": 0.0, "heard": "Les KNN.",
                      "words": [["Les", 0.0], ["KNN.", 0.24]]}


def test_check_language_comes_from_lang_then_the_voice_name():
    from forge.video.spec import VideoSpec
    from forge.video.tts import narration_language

    def spec(**kw):
        return VideoSpec.model_validate({"title": "T", **kw})

    assert narration_language(spec(voice="fr_FR-siwis-medium")) == "fr"
    assert narration_language(spec(voice="en_US-lessac-medium")) == "en"
    assert narration_language(spec(voice="narrator-1", lang="en")) == "en"
    assert narration_language(spec(voice="fr_FR-siwis-medium", lang="en")) == "en"
    for lang, primary in [("fr", "fr"), ("fr-FR", "fr"), ("fr_FR", "fr"), ("FR", "fr"),
                          ("fra", "fra")]:
        assert narration_language(spec(voice="narrator-1", lang=lang)) == primary
    assert narration_language(spec(voice="narrator-1", lang="zh-Hant-TW")) == "zh"
    for lang in ("french", "f", "f1", "-FR", "", "fr-", "fr-@@", "fr FR", " fr", "fr-F", "12"):
        with pytest.raises(SystemExit, match="`lang:"):
            narration_language(spec(voice="narrator-1", lang=lang))
    with pytest.raises(SystemExit, match="set `lang:` in video.yaml"):
        narration_language(spec(voice="narrator-1"))


def test_tts_needs_a_language_for_the_check(fake, tmp_path):
    from forge.video.tts import tts

    proj = _project(tmp_path / "v", TWO_SCENES)
    text = (proj / "video.yaml").read_text().replace("fr_FR-fake", "narrator-2")
    (proj / "video.yaml").write_text(text)
    with pytest.raises(SystemExit, match="set `lang:` in video.yaml"):
        tts(proj)
    (proj / "video.yaml").write_text(text[:-1] + ', "lang": "fr"}')
    assert tts(proj) == 0


# --- assemble ------------------------------------------------------------------


def _render_stub(proj: Path, seconds: float) -> None:
    """Silent stand-in for manim's renders: a short colour clip per scene."""
    (proj / "render").mkdir(exist_ok=True)
    spec = json.loads((proj / "video.yaml").read_text())
    for scene in spec["scenes"]:
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
             "-i", f"color=c=navy:s=160x90:r=15:d={seconds}",
             "-c:v", "libx264", "-pix_fmt", "yuv420p",
             str(proj / "render" / f"{scene['id']}.mp4")],
            check=True,
        )


def _probe_json(path: Path, *what: str) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", *what, "-of", "json", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout
    return json.loads(out)


def _srt_cues(path: Path) -> list[tuple[float, float, str]]:
    def secs(stamp: str) -> float:
        h, m, rest = stamp.split(":")
        s, ms = rest.split(",")
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000

    cues = []
    for block in path.read_text(encoding="utf-8").strip().split("\n\n"):
        _, span, text = block.split("\n", 2)
        a, b = span.split(" --> ")
        cues.append((secs(a), secs(b), text))
    return cues


@needs_ffmpeg
def test_assemble_subtitles_chapters_and_loudness_follow_timings(fake, tmp_path):
    from forge.video.assemble import assemble

    scenes = [
        _scene("a", "Bonjour à tous.", chapter="Intro"),
        _scene("b", "On pose σ positif. Puis on avance."),
        _scene("c", "Voici la méthode.", chapter="Méthode = clé; #1"),
    ]
    proj = _project(tmp_path / "v", scenes, '"pronunciation": {"σ": "sigma"}')
    assert _tts(proj) == 0
    _render_stub(proj, 0.5)
    assert assemble(proj) == 0

    timings = read_timings(proj)
    parts = [float(_probe_json(proj / "build" / f"{s['id']}.mp4", "-show_entries",
                               "format=duration")["format"]["duration"]) for s in scenes]
    offsets = [sum(parts[:i]) for i in range(len(parts))]
    expected = [
        (off + s.start, off + s.end, s.text)
        for scene, off in zip(scenes, offsets)
        for s in timings.scenes[scene["id"]].sentences
    ]
    cues = _srt_cues(proj / "lecture.srt")
    assert [c[2] for c in cues] == [e[2] for e in expected]
    assert cues[1][2] == "On pose σ positif."  # written text, not the spoken form
    for (a, b, _), (ea, eb, _) in zip(cues, expected):
        assert a == pytest.approx(ea, abs=1e-3) and b == pytest.approx(eb, abs=1e-3)
    # Each part lasts its scene's audio, pauses included.
    for scene, part in zip(scenes, parts):
        assert part == pytest.approx(timings.scenes[scene["id"]].duration, abs=0.05)

    lecture = proj / "lecture.mp4"
    chapters = _probe_json(lecture, "-show_chapters")["chapters"]
    assert [c["tags"]["title"] for c in chapters] == ["Intro", "Méthode = clé; #1"]
    assert float(chapters[0]["start_time"]) == pytest.approx(0, abs=1e-3)
    assert float(chapters[0]["end_time"]) == pytest.approx(offsets[2], abs=1e-3)
    assert float(chapters[1]["start_time"]) == pytest.approx(offsets[2], abs=1e-3)
    assert float(chapters[1]["end_time"]) == pytest.approx(sum(parts), abs=1e-3)

    assert not (proj / "build" / "concat.mp4").exists()
    audio = _probe_json(lecture, "-select_streams", "a", "-show_entries", "stream=sample_rate")
    assert audio["streams"][0]["sample_rate"] == "48000"
    loud = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-i", str(lecture), "-af",
         "loudnorm=print_format=json", "-f", "null", "-"],
        check=True, capture_output=True, text=True,
    ).stderr
    measured = json.loads(loud[loud.rindex("{"): loud.rindex("}") + 1])
    assert float(measured["input_i"]) == pytest.approx(-16, abs=1.5)

    # Idempotent: a second assemble rewrites nothing.
    outputs = [lecture, proj / "lecture.srt"]
    before = [p.stat().st_mtime_ns for p in outputs]
    assert assemble(proj) == 0
    assert [p.stat().st_mtime_ns for p in outputs] == before


@needs_ffmpeg
def test_assemble_without_chapter_keys_writes_no_markers(fake, tmp_path):
    from forge.video.assemble import assemble

    proj = _project(tmp_path / "v", [_scene("a", "Bonjour à tous.")])
    assert _tts(proj) == 0
    _render_stub(proj, 0.5)
    assert assemble(proj) == 0
    assert _probe_json(proj / "lecture.mp4", "-show_chapters")["chapters"] == []


def test_chapter_metadata_file():
    from forge.video.assemble import chapter_metadata

    assert chapter_metadata([]) == ";FFMETADATA1\n"
    assert chapter_metadata([("A = b; #c\\d", 0.0, 1.5), ("Fin", 1.5, 2.0)]) == (
        ";FFMETADATA1\n"
        "\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1500\ntitle=A \\= b\\; \\#c\\\\d\n"
        "\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=1500\nEND=2000\ntitle=Fin\n"
    )


# --- setup-video -------------------------------------------------------------------


def test_setup_creates_engine_and_transcriber_venvs_once(monkeypatch, tmp_path, capsys):
    from forge.video import setup

    monkeypatch.delenv("FORGE_TTS_ENGINE_PATH", raising=False)
    monkeypatch.setenv("FORGE_TTS_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(setup.shutil, "which", lambda t: f"/bin/{t}")
    monkeypatch.setattr(setup, "_import_check", lambda module: None)
    monkeypatch.setattr(setup, "voice_dir", lambda: tmp_path)
    monkeypatch.setattr(setup, "_download", lambda url, dest: dest.write_text("x"))
    fetched = []
    monkeypatch.setattr(setup, "prepare_transcriber", lambda: fetched.append(True))
    commands = []

    def fake_run(cmd):
        commands.append(cmd)
        if cmd[1] == "venv":
            python = Path(cmd[-1]) / "bin" / "python"
            python.parent.mkdir(parents=True)
            python.write_text("")

    monkeypatch.setattr(setup, "_run", fake_run)
    assert setup.setup_video("piper", "fr_FR-siwis-medium") == 0
    cache = tmp_path / "cache"
    piper, whisper = engines.ENGINES["piper"], engines.TRANSCRIBER
    assert commands == [
        ["/bin/uv", "venv", "--quiet", "-p", piper.python, str(cache / "piper" / "venv")],
        ["/bin/uv", "pip", "install", "--quiet", "--python",
         str(cache / "piper" / "venv" / "bin" / "python"), *piper.packages],
        ["/bin/uv", "venv", "--quiet", "-p", whisper.python, str(cache / "whisper" / "venv")],
        ["/bin/uv", "pip", "install", "--quiet", "--python",
         str(cache / "whisper" / "venv" / "bin" / "python"), *whisper.packages],
    ]
    assert fetched == [True]
    assert (tmp_path / "fr_FR-siwis-medium.onnx").exists()
    # Second run: everything is in place, nothing is installed again.
    commands.clear()
    assert setup.setup_video("piper", "fr_FR-siwis-medium") == 0
    assert commands == []
    out = capsys.readouterr().out
    assert "python module piper" not in out


def test_setup_reports_a_failed_install(monkeypatch, tmp_path, capsys):
    from forge.video import setup

    monkeypatch.delenv("FORGE_TTS_ENGINE_PATH", raising=False)
    monkeypatch.setenv("FORGE_TTS_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(setup.shutil, "which", lambda t: f"/bin/{t}")

    def failing_run(cmd):
        raise subprocess.CalledProcessError(2, cmd)

    monkeypatch.setattr(setup, "_run", failing_run)
    assert setup._ensure_venv(engines.ENGINES["piper"]) is False
    assert "MISSING  piper" in capsys.readouterr().out


def test_setup_skips_engines_given_by_path(fake, monkeypatch, tmp_path, capsys):
    from forge.video import setup

    monkeypatch.setattr(setup.shutil, "which", lambda t: f"/bin/{t}")
    monkeypatch.setattr(setup, "_import_check", lambda module: None)
    monkeypatch.setattr(setup, "_run", lambda cmd: pytest.fail(f"ran {cmd}"))
    downloads = []
    monkeypatch.setattr(setup, "_download", lambda url, dest: downloads.append(url))
    assert setup.setup_video("fake", "fr_FR-fake") == 0
    assert downloads == []
    out = capsys.readouterr().out
    assert "fake" in out and "FORGE_TTS_ENGINE_PATH" in out


def test_setup_installs_a_cloning_engine_with_its_reference_voice(monkeypatch, tmp_path, capsys):
    from forge.video import setup
    from forge.video.voices import VOICES

    monkeypatch.delenv("FORGE_TTS_ENGINE_PATH", raising=False)
    monkeypatch.setenv("FORGE_TTS_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(setup.shutil, "which", lambda t: f"/bin/{t}")
    monkeypatch.setattr(setup, "_import_check", lambda module: None)
    monkeypatch.setattr(setup, "prepare_transcriber", lambda: None)
    fetched, prepared, commands = [], [], []
    monkeypatch.setattr(setup, "fetch_voice", lambda v: fetched.append(v) or tmp_path / f"{v}.wav")
    monkeypatch.setattr(setup, "prepare_engine", lambda name, voice: prepared.append((name, voice)))

    def fake_run(cmd):
        commands.append(cmd)
        if cmd[1] == "venv":
            python = Path(cmd[-1]) / "bin" / "python"
            python.parent.mkdir(parents=True)
            python.write_text("")

    monkeypatch.setattr(setup, "_run", fake_run)
    assert setup.setup_video("omnivoice", "cml-fr-296-m") == 0
    # The licence comes first, before anything is installed.
    out = capsys.readouterr().out
    assert out.startswith("licence  omnivoice: code Apache-2.0; weights CC BY-NC "
                          "(k2-fsa/OmniVoice), non-commercial use only, with an audio tokenizer "
                          "under the Boson Higgs Audio 2 Community License\n")
    omni, venv = engines.ENGINES["omnivoice"], tmp_path / "cache" / "omnivoice" / "venv"
    assert commands[:2] == [
        ["/bin/uv", "venv", "--quiet", "-p", "3.12", str(venv)],
        ["/bin/uv", "pip", "install", "--quiet", "--python", str(venv / "bin" / "python"),
         *omni.packages],
    ]
    assert fetched == ["cml-fr-296-m"]
    # The model is loaded once with the voice, which fetches its weights.
    assert prepared == [("omnivoice", str(tmp_path / "cml-fr-296-m.wav"))]
    # Without --voice, every reference voice is fetched.
    fetched.clear()
    assert setup.setup_video("omnivoice") == 0
    assert fetched == list(VOICES)
    # An engine with voices of its own loads its default one; nothing is fetched.
    fetched.clear()
    prepared.clear()
    assert setup.setup_video("pocket") == 0
    assert (fetched, prepared) == ([], [("pocket", "estelle")])

    def broken(voice):
        raise OSError("connection reset")

    monkeypatch.setattr(setup, "fetch_voice", broken)
    assert setup.setup_video("omnivoice", "cml-fr-296-m") == 1
    assert "MISSING  voice cml-fr-296-m (connection reset)" in capsys.readouterr().out


@pytest.mark.parametrize("engine, voice, message", [
    ("omnivoice", "nope", "setup-video: unknown reference voice 'nope'; known: cml-fr-296-m, "
     "cml-fr-2154-f, cml-fr-4724-m, cml-fr-6318-f"),
    # `--voice` alone: the default engine, piper, does not clone.
    ("piper", "cml-fr-296-m", "setup-video: cml-fr-296-m is a reference voice, read by an "
     "engine that clones it: add --engine omnivoice or qwen3 or xtts"),
    ("pocket", "cml-fr-296-m", "setup-video: cml-fr-296-m is a reference voice, read by an "
     "engine that clones it: add --engine omnivoice or qwen3 or xtts"),
    ("piper", "siwis", "setup-video: unexpected voice name: 'siwis'; a piper voice is named "
     "like fr_FR-siwis-medium"),
])
def test_setup_refuses_a_voice_before_installing_anything(monkeypatch, tmp_path, engine, voice,
                                                         message):
    from forge.video import setup

    monkeypatch.delenv("FORGE_TTS_ENGINE_PATH", raising=False)
    monkeypatch.setenv("FORGE_TTS_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(setup, "_run", lambda cmd: pytest.fail(f"ran {cmd}"))
    monkeypatch.setattr(setup.shutil, "which", lambda t: pytest.fail("checked the tools"))
    with pytest.raises(SystemExit) as exc:
        setup.setup_video(engine, voice)
    assert str(exc.value).startswith(message) and "\n" not in str(exc.value)


def test_setup_installs_xtts_only_once_its_licence_is_accepted(monkeypatch, tmp_path, capsys):
    from forge.video import setup

    monkeypatch.delenv("FORGE_TTS_ENGINE_PATH", raising=False)
    monkeypatch.delenv("COQUI_TOS_AGREED", raising=False)
    monkeypatch.setenv("FORGE_TTS_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(setup.shutil, "which", lambda t: f"/bin/{t}")
    monkeypatch.setattr(setup, "_import_check", lambda module: None)
    monkeypatch.setattr(setup, "prepare_transcriber", lambda: None)
    monkeypatch.setattr(setup, "prepare_engine", lambda name, voice: None)
    monkeypatch.setattr(setup, "fetch_voice", lambda v: tmp_path / f"{v}.wav")
    installed = []
    monkeypatch.setattr(setup, "_ensure_venv", lambda info: installed.append(info.name) or True)
    record = tmp_path / "cache" / "xtts" / "licence-accepted"
    # Not accepted: the licence and what to pass, and nothing else.
    assert setup.setup_video("xtts", "cml-fr-296-m") == 1
    assert capsys.readouterr().out.splitlines() == [
        "licence  xtts: code MPL-2.0; weights Coqui Public Model License 1.0.0 (coqui/XTTS-v2), "
        "non-commercial use only",
        "MISSING  acceptance of the Coqui Public Model License 1.0.0 (https://huggingface.co/"
        "coqui/XTTS-v2/blob/6c2b0d75eae4b7047358e3b6bd9325f857d43f77/LICENSE.txt, readable "
        "at https://tts-hub.github.io/cpml/): read it, then run `forge setup-video --engine "
        "xtts --accept-licence`",
    ]
    assert installed == [] and not record.exists()
    # A record made by hand that does not name the licence is no acceptance.
    record.parent.mkdir(parents=True)
    record.write_text("", encoding="utf-8")
    assert setup.setup_video("xtts", "cml-fr-296-m") == 1
    assert installed == [] and "MISSING  acceptance" in capsys.readouterr().out
    record.unlink()
    # Accepted: recorded where the worker looks, then installed.
    assert setup.setup_video("xtts", "cml-fr-296-m", accept_licence=True) == 0
    assert installed == ["xtts", "whisper"]
    assert record.read_text(encoding="utf-8").startswith(
        f"Coqui Public Model License 1.0.0 ({engines.XTTS_LICENCE_URL}) accepted on ")
    assert "accepted with --accept-licence; recorded in" in capsys.readouterr().out
    # Later runs need no flag.
    assert setup.setup_video("xtts", "cml-fr-296-m") == 0
    assert f"ok       Coqui Public Model License 1.0.0 accepted ({record})" in capsys.readouterr().out
    # The user's own COQUI_TOS_AGREED=1 is an acceptance too, and recorded as such.
    record.unlink()
    monkeypatch.setenv("COQUI_TOS_AGREED", "1")
    assert setup.setup_video("xtts", "cml-fr-296-m") == 0
    assert record.read_text(encoding="utf-8").rstrip().endswith("with COQUI_TOS_AGREED=1")
    # An engine with no licence to accept says so, records nothing, and goes on.
    capsys.readouterr()
    assert setup.setup_video("pocket", "estelle", accept_licence=True) == 0
    assert ("note     --accept-licence: pocket has no licence to accept; nothing recorded"
            in capsys.readouterr().out.splitlines())
    assert not (tmp_path / "cache" / "pocket" / "licence-accepted").exists()


def test_the_engine_option_lists_each_engine_with_its_licences(capsys, monkeypatch):
    from forge.cli import main

    monkeypatch.setenv("COLUMNS", "2000")  # no wrapping inside a hyphenated name
    with pytest.raises(SystemExit):
        main(["setup-video", "--help"])
    help_text = " ".join(capsys.readouterr().out.split())
    for name, info in engines.ENGINES.items():
        assert f"{name}: code {info.code_licence}; weights {info.weights_licence}" in help_text
    assert "--accept-licence" in help_text


def test_setup_reports_an_engine_model_that_does_not_load(monkeypatch, tmp_path, capsys):
    from forge.video import setup

    monkeypatch.delenv("FORGE_TTS_ENGINE_PATH", raising=False)
    monkeypatch.setenv("FORGE_TTS_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(setup.shutil, "which", lambda t: f"/bin/{t}")
    monkeypatch.setattr(setup, "_import_check", lambda module: None)
    monkeypatch.setattr(setup, "prepare_transcriber", lambda: None)
    monkeypatch.setattr(setup, "_ensure_venv", lambda info: True)

    def broken(name, voice):
        raise SystemExit(f"the {name} worker failed (exit 1): see its error above")

    monkeypatch.setattr(setup, "prepare_engine", broken)
    assert setup.setup_video("pocket") == 1
    assert "MISSING  the pocket model (the pocket worker failed" in capsys.readouterr().out


# --- downloads ---------------------------------------------------------------------------


def test_a_download_shorter_than_announced_is_refused(tmp_path):
    import http.server
    import threading

    from forge.video.util import _download

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            body = b"0123456789"
            if self.path == "/chunked-cut":  # one chunk, then the connection drops
                self.send_response(200)
                self.send_header("Transfer-Encoding", "chunked")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(b"a\r\n" + body + b"\r\n")
                self.close_connection = True
                return
            self.send_response(200)
            self.send_header("Connection", "close")
            self.send_header("Content-Length", "100000" if self.path == "/cut" else str(len(body)))
            self.end_headers()
            self.wfile.write(body)  # then the connection closes (HTTP/1.0)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        dest = tmp_path / "v" / "voice.wav"
        with pytest.raises(OSError, match="got 10 bytes of the 100000 announced"):
            _download(f"{base}/cut", dest)
        assert not dest.exists() and list(dest.parent.iterdir()) == []
        # A chunked body that stops: http.client's IncompleteRead, one OSError, no .part.
        with pytest.raises(OSError, match="chunked-cut: the download stopped after 10 bytes"):
            _download(f"{base}/chunked-cut", dest)
        assert not dest.exists() and list(dest.parent.iterdir()) == []
        _download(f"{base}/whole", dest)
        assert dest.read_bytes() == b"0123456789"
    finally:
        server.shutdown()
        server.server_close()


# --- engines and voices -----------------------------------------------------------------


def test_the_registered_engines():
    registry = engines.ENGINES
    assert set(registry) == {"piper", "omnivoice", "qwen3", "xtts", "pocket"}
    for name, info in registry.items():
        assert info.name == name and info.worker.exists() and info.python == "3.12"
        if name != "piper":  # pinned, so a venv is the one that was measured
            assert all("==" in package for package in info.packages), name
    for name in ("omnivoice", "qwen3", "xtts"):
        assert {"torch==2.11.0", "torchaudio==2.11.0"} <= set(registry[name].packages)
    assert [n for n, e in registry.items() if e.needs_reference] == ["omnivoice", "qwen3", "xtts"]
    assert {n for n, e in registry.items() if not e.speed_control} == {"qwen3", "pocket"}
    # Only OmniVoice's worker takes a step count (`--num-step`, a video's `steps:`).
    assert [n for n, e in registry.items() if e.steps is not None] == ["omnivoice"]
    assert engines.TRANSCRIBER.steps is None
    # The code's licence apart from the weights' (piper's weights are its voices).
    assert {n: e.code_licence for n, e in registry.items()} == {
        "piper": "GPL-3.0-or-later", "omnivoice": "Apache-2.0", "qwen3": "Apache-2.0",
        "xtts": "MPL-2.0", "pocket": "MIT",
    }
    assert "own licence" in registry["piper"].weights_licence
    for name in ("omnivoice", "xtts"):
        assert "non-commercial use only" in registry[name].weights_licence
    for name in ("qwen3", "pocket"):
        assert "non-commercial" not in registry[name].weights_licence
    # The weights whose licence asks for a line with what they read: CC BY (pocket),
    # CC BY-NC (omnivoice), and the CPML's address (xtts).
    assert {n for n, e in registry.items() if e.credit} == {"omnivoice", "xtts", "pocket"}
    assert "https://creativecommons.org/licenses/by/4.0/" in registry["pocket"].credit
    assert engines.XTTS_LICENCE_URL in registry["xtts"].credit
    # The worker checks the record for the same licence name, at the same address.
    worker = (WORKERS / "xtts.py").read_text(encoding="utf-8")
    assert f'LICENCE = "{engines.TO_ACCEPT["xtts"].licence}"' in worker
    assert 'LICENCE_URL = f"https://huggingface.co/{REPO}/blob/{REVISION}/LICENSE.txt"' in worker
    assert engines.XTTS_LICENCE_URL == (
        f"https://huggingface.co/coqui/XTTS-v2/blob/{engines.worker_pin('xtts.py')}/LICENSE.txt")
    assert "https://tts-hub.github.io/cpml/" in registry["xtts"].credit
    assert engines.HIGGS_LICENCE_URL in registry["omnivoice"].credit
    assert "states the licence CC BY-NC, without a version" in registry["omnivoice"].credit
    assert "https://huggingface.co/k2-fsa/OmniVoice" in registry["omnivoice"].credit
    # Reproducible installs: torchcodec is pinned with coqui-tts.
    assert "torchcodec==1.0.0" in registry["xtts"].packages


def test_an_engine_without_pace_control_is_refused_another_speed(monkeypatch, tmp_path):
    monkeypatch.delenv("FORGE_TTS_ENGINE_PATH", raising=False)
    monkeypatch.setenv("FORGE_TTS_CACHE", str(tmp_path))
    job = [{"text": "a", "out": str(tmp_path / "a.wav")}]
    with pytest.raises(SystemExit, match=r"qwen3 has no pace control: set `speed: 1.0` in "
                       r"video.yaml, or use an engine that has one \(omnivoice, piper, xtts\)"):
        engines.run_worker("qwen3", "v.wav", 1, 1.15, job)
    # At speed 1 it gets as far as the install check.
    with pytest.raises(SystemExit, match="forge setup-video --engine qwen3"):
        engines.run_worker("qwen3", "v.wav", 1, 1.0, job)


def test_workers_run_offline_except_to_fetch_their_weights(monkeypatch, tmp_path):
    worker = tmp_path / "envy.py"
    worker.write_text(
        "import json, os, sys\n"
        "with open(os.environ['ENV_LOG'], 'a') as f:\n"
        "    f.write(json.dumps([sys.argv[1:-1], os.environ.get('HF_HUB_OFFLINE'),\n"
        "                        os.environ.get('HF_HUB_DISABLE_IMPLICIT_TOKEN')]) + '\\n')\n"
        "for job in json.load(open(sys.argv[-1])):\n"
        "    print(json.dumps({'out': job['out'], 'seconds': 0}))\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("FORGE_TTS_ENGINE_PATH", f"envy={sys.executable}:{worker}")
    monkeypatch.setenv("ENV_LOG", str(tmp_path / "env.log"))
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    engines.run_worker("envy", "v", 5, 1.0, [{"text": "a", "out": "a.wav"}], lang="fr")
    engines.prepare_engine("envy", "v")
    lines = [json.loads(x) for x in (tmp_path / "env.log").read_text().splitlines()]
    assert lines == [
        [["--voice", "v", "--seed", "5", "--speed", "1.0", "--lang", "fr"], "1", "1"],
        [["--voice", "v", "--seed", "0", "--speed", "1.0"], None, "1"],
    ]


def test_the_reference_voices():
    from forge.video.voices import VOICES

    assert list(VOICES) == ["cml-fr-296-m", "cml-fr-2154-f", "cml-fr-4724-m", "cml-fr-6318-f"]
    for voice_id, info in VOICES.items():
        assert info.id == voice_id
        # A fixed revision of the repository, so the file cannot change under its hash.
        assert info.url.startswith("https://huggingface.co/kyutai/tts-voices/resolve/323332d")
        assert len(info.sha256) == 64 and int(info.sha256, 16) >= 0
        assert info.transcript.strip() == info.transcript and len(info.transcript) > 40
        speaker = voice_id.split("-")[2]
        # CC BY 4.0 asks for the source, the licence with its address, and any change.
        assert info.credit.startswith(
            f"Reference voice: French speaker {speaker} of the CML-TTS dataset (Oliveira et "
            f"al., 2023, https://www.openslr.org/146/), "
        )
        assert info.credit.endswith(
            "published in https://huggingface.co/kyutai/tts-voices, CC BY 4.0 "
            "(https://creativecommons.org/licenses/by/4.0/)."
        )
        assert ("enhanced (cleaned) by Kyutai using ai-coustics" in info.credit) == (
            info.url.endswith("_enhanced.wav"))
        assert info.licence.startswith("CC BY 4.0")


def _published_urls() -> list[str]:
    """Every address forge prints or writes for a licence, a credit or a download."""
    from forge.video import engines, setup, voices

    texts = [setup._VIDEO_EXTRA, setup.__doc__ or ""]
    for info in [*engines.ENGINES.values(), engines.TRANSCRIBER]:
        texts += [info.code_licence, info.weights_licence, info.credit]
    for need in engines.TO_ACCEPT.values():
        texts += [need.url, need.page]
    for info in voices.VOICES.values():
        texts += [info.url, info.credit]
    texts += voices.PIPER_CREDITS.values()
    for voice in {*voices.NAMED_VOICES["piper"].values(), "de_DE-thorsten-high"}:
        texts += [voices.voice_url(voice, ".onnx"), voices.voice_url(voice, ".onnx.json"),
                  voices.voice_credit("piper", voice)]
    texts.append("https://docs.astral.sh/uv/getting-started/installation/")  # setup's hint
    found = set()
    for text in texts:
        found |= {u.rstrip(".:;") for u in re.findall(r"https?://[^\s()<>,'\"]+", text)}
    return sorted(found)


@pytest.mark.network
@pytest.mark.parametrize("url", _published_urls(), ids=str)
def test_every_published_address_answers(url):
    # A dead licence or credit link is caught here (https://coqui.ai/cpml went 404).
    import urllib.request

    request = urllib.request.Request(
        url, headers={"Range": "bytes=0-0", "User-Agent": "exam-forge-link-check"})
    with urllib.request.urlopen(request, timeout=30) as resp:
        assert resp.status in (200, 206), (url, resp.status)


def test_the_readme_gives_the_licence_files_at_the_pinned_revisions():
    # The README cannot build them from the pins: a pin moved without it fails here.
    readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    assert engines.XTTS_LICENCE_URL in readme and engines.HIGGS_LICENCE_URL in readme
    assert "https://coqui.ai/cpml" not in readme


@pytest.mark.network
@pytest.mark.parametrize("voice", ["cml-fr-296-m", "cml-fr-2154-f", "cml-fr-4724-m",
                                   "cml-fr-6318-f"])
def test_the_registered_voice_hashes_match_their_urls(voice):
    import urllib.request

    from forge.video.voices import VOICES

    info = VOICES[voice]
    with urllib.request.urlopen(info.url, timeout=60) as resp:
        assert hashlib.sha256(resp.read()).hexdigest() == info.sha256


def test_fetch_voice_checks_the_hash_and_writes_the_transcript(monkeypatch, tmp_path):
    from forge.video import voices

    monkeypatch.setenv("FORGE_TTS_CACHE", str(tmp_path))
    served = [b"RIFF a reference"]
    info = voices.VoiceInfo(
        id="t-v", url="https://example.invalid/t.wav", transcript="Bonjour à tous.",
        licence="CC0", credit="", sha256=hashlib.sha256(served[0]).hexdigest(),
    )
    monkeypatch.setitem(voices.VOICES, "t-v", info)
    downloads = []

    def download(url, dest):  # as util._download: makes the folder
        downloads.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(served[0])

    monkeypatch.setattr(voices, "_download", download)
    wav = voices.fetch_voice("t-v")
    assert wav == tmp_path / "voices" / "t-v.wav" and wav.read_bytes() == served[0]
    assert wav.with_suffix(".txt").read_text(encoding="utf-8") == "Bonjour à tous.\n"
    assert voices.fetch_voice("t-v") == wav and downloads == [info.url]  # cached
    # A file that does not match is fetched again; a download that does not match is refused.
    wav.write_bytes(b"changed")
    served[0] = b"something else"
    with pytest.raises(SystemExit, match="SHA-256 .* expected"):
        voices.fetch_voice("t-v")
    assert sorted(p.name for p in wav.parent.iterdir()) == ["t-v.txt", "t-v.wav"]
    with pytest.raises(SystemExit, match="unknown reference voice 'nope'"):
        voices.fetch_voice("nope")


@needs_ffmpeg
def test_a_cloning_engine_gets_the_reference_voice_file(fake, tmp_path, monkeypatch, capsys):
    import forge.video.tts as tts_module

    real = tts_module.engine_info
    monkeypatch.setattr(
        tts_module, "engine_info", lambda name: dataclasses.replace(real(name), needs_reference=True),
    )
    proj = _project(tmp_path / "v", [_scene("a", "Bonjour à tous.")], '"lang": "fr-FR"')
    text = (proj / "video.yaml").read_text(encoding="utf-8")
    (proj / "video.yaml").write_text(text.replace("fr_FR-fake", "cml-fr-296-m"), encoding="utf-8")
    assert _tts(proj) == 1
    assert ("voice cml-fr-296-m not found: run `forge setup-video --engine fake --voice "
            "cml-fr-296-m`") in capsys.readouterr().err
    wav = tmp_path / "cache" / "voices" / "cml-fr-296-m.wav"
    wav.parent.mkdir(parents=True)
    wav.write_bytes(b"")
    wav.with_suffix(".txt").write_text("Seigneur.\n", encoding="utf-8")
    assert _tts(proj) == 0
    assert [(j["voice"], j["lang"]) for j in _jobs(fake)] == [(str(wav), "fr")]


@needs_ffmpeg
def test_the_engine_reads_in_the_narration_language(fake, tmp_path):
    # From the piper-style voice name when there is no `lang`.
    assert _tts(_project(tmp_path / "a", [_scene("a", "Bonjour à tous.")])) == 0
    proj = _project(tmp_path / "b", [_scene("a", "Hello there.")], '"lang": "en-GB"')
    assert _tts(proj) == 0
    # Neither: the engine is not told, and only --no-qc can go on.
    proj = _project(tmp_path / "c", [_scene("a", "Hallo.")])
    text = (proj / "video.yaml").read_text(encoding="utf-8")
    (proj / "video.yaml").write_text(text.replace("fr_FR-fake", "narrator-2"), encoding="utf-8")
    assert _tts(proj, "--no-qc") == 0
    assert [(j["text"], j["lang"]) for j in _jobs(fake)] == [
        ("Bonjour à tous.", "fr"), ("Hello there.", "en"), ("Hallo.", None),
    ]


# --- credits -----------------------------------------------------------------------------


def test_credits_name_the_voice_and_the_engine_with_its_licences():
    from forge.video.assemble import CREDITS_BEGIN, CREDITS_END, credits_block
    from forge.video.engines import ENGINES
    from forge.video.spec import VideoSpec
    from forge.video.voices import PIPER_CREDITS, VOICES

    voice = VOICES["cml-fr-296-m"].credit
    spec = VideoSpec(title="t", engine="omnivoice", voice="cml-fr-296-m", lang="fr")
    assert credits_block(spec).splitlines() == [
        CREDITS_BEGIN, voice, *ENGINES["omnivoice"].credit.splitlines(), CREDITS_END,
    ]
    # OmniVoice's weights: the model's line and the Higgs Audio 2 tokenizer's, each with
    # its address.
    assert len(ENGINES["omnivoice"].credit.splitlines()) == 2
    # Weights that ask for nothing: the engine is named with its licences.
    spec = VideoSpec(title="t", engine="qwen3", voice="cml-fr-296-m", lang="fr", speed=1.0)
    assert credits_block(spec).splitlines() == [
        CREDITS_BEGIN, voice,
        "Speech synthesis: qwen3 (code Apache-2.0; weights Apache-2.0 "
        "(Qwen/Qwen3-TTS-12Hz-0.6B-Base)).",
        CREDITS_END,
    ]
    # Weights under CC BY ask for their line even when the voice asks for none.
    spec = VideoSpec(title="t", engine="pocket", voice="estelle", lang="fr", speed=1.0)
    assert credits_block(spec).splitlines() == [CREDITS_BEGIN, ENGINES["pocket"].credit, CREDITS_END]
    # Piper's default voice: its model card's datasets, under CC BY 4.0, then piper itself.
    piper = ("Speech synthesis: piper (code GPL-3.0-or-later; weights each voice under its own "
             "licence (see its MODEL_CARD)).")
    lines = credits_block(VideoSpec(title="t")).splitlines()
    assert lines == [CREDITS_BEGIN, PIPER_CREDITS["fr_FR-siwis-medium"], piper, CREDITS_END]
    assert "https://datashare.is.ed.ac.uk/handle/10283/2353" in lines[1]
    assert "CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)" in lines[1]
    # The English default names its research-only data licence.
    english = VideoSpec(title="t", voice="en_US-lessac-medium", lang="en")
    assert "research purposes only" in credits_block(english).splitlines()[1]
    # Another piper voice: a pointer to its own model card.
    other = VideoSpec(title="t", voice="de_DE-thorsten-high", lang="de")
    assert credits_block(other).splitlines()[1] == (
        "Voice: piper de_DE-thorsten-high, under its own licence: see its model card, "
        "https://huggingface.co/rhasspy/piper-voices/blob/main/de/de_DE/thorsten/high/MODEL_CARD")
    # A cloning engine's own voice, under weights that ask for nothing: no block.
    assert credits_block(VideoSpec(title="t", engine="qwen3", voice="x", speed=1.0)) is None


def test_forge_owns_only_its_block_of_the_credits():
    from forge.video.assemble import merge_credits

    block = "# forge: voice and engine\nReference voice: A.\n# forge: end\n"
    other = "# forge: voice and engine\nReference voice: B.\n# forge: end\n"
    mine = "Music: someone, CC BY.\n"
    # A file of the user's: the block goes at the end, and comes out again exactly.
    added = merge_credits(mine, block)
    assert added == mine + "\n" + block
    assert merge_credits(added, None) == mine
    # The block first, the user's lines after it: replaced in place, then taken out.
    theirs = block + "\nLogo: mine.\n"
    assert merge_credits(theirs, other) == other + "\nLogo: mine.\n"
    assert merge_credits(theirs, None) == "Logo: mine.\n"  # no leading blank line
    # The block between two of the user's lines: taken out, one blank line stays.
    assert merge_credits("A.\n\n" + block + "\nB.\n", None) == "A.\n\nB.\n"
    # No file, or the block alone.
    assert merge_credits(None, block) == block
    assert merge_credits(block, None) is None
    assert merge_credits(None, None) is None and merge_credits(mine, None) == mine
    # A block whose end line is gone is not guessed at, and the message does not ask to
    # delete lines that may be the user's.
    with pytest.raises(SystemExit) as stop:
        merge_credits("# forge: voice and engine\nReference voice: A.\nMusic.\n", block)
    assert str(stop.value) == (
        "CREDITS.txt: the line '# forge: voice and engine' has no '# forge: end' line after it, "
        "so forge cannot tell where its block ends: add a '# forge: end' line after forge's lines")
    assert "delete" not in str(stop.value)


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
@pytest.mark.parametrize("final", [True, False])
def test_the_credits_keep_their_line_endings(eol, final):
    from forge.video.assemble import merge_credits

    block = "# forge: voice and engine\nReference voice: A.\n# forge: end\n"
    mine = eol.join(["Music: someone, CC BY.", "Logo: mine."]) + (eol if final else "")
    added = merge_credits(mine, block)
    assert "\n" not in added.replace(eol, "")  # every line ending is the file's own
    assert added.endswith(eol) == final
    assert merge_credits(added, None) == mine
    replaced = merge_credits(added, block.replace("A.", "B."))
    assert replaced == added.replace("A.", "B.")


def test_the_credits_delimiters_allow_trailing_spaces_and_a_bom():
    from forge.video.assemble import merge_credits

    text = "\ufeff# forge: voice and engine \r\nReference voice: A.\r\n# forge: end\t\r\nLogo.\r\n"
    block = "# forge: voice and engine\nReference voice: B.\n# forge: end\n"
    assert merge_credits(text, block) == (
        "\ufeff# forge: voice and engine\r\nReference voice: B.\r\n# forge: end\r\nLogo.\r\n")
    assert merge_credits(text, None) == "\ufeffLogo.\r\n"


@needs_ffmpeg
def test_assemble_keeps_the_users_credits_around_its_block(fake, tmp_path):
    from forge.video.assemble import assemble

    proj = _project(tmp_path / "v", [_scene("a", "Bonjour à tous.")], '"lang": "fr"')
    yaml_text = (proj / "video.yaml").read_text(encoding="utf-8")
    assert _tts(proj) == 0
    _render_stub(proj, 0.5)
    credits = proj / "CREDITS.txt"
    credits.write_text("Music: someone, CC BY.\n", encoding="utf-8")
    # A voice with a credit line: the block is added after the user's lines.
    (proj / "video.yaml").write_text(yaml_text.replace("fr_FR-fake", "cml-fr-2154-f"),
                                     encoding="utf-8")
    assert _tts(proj) == 0
    assert assemble(proj) == 0
    text = credits.read_text(encoding="utf-8")
    assert text.startswith("Music: someone, CC BY.\n\n# forge: voice and engine\n"
                           "Reference voice: French speaker 2154 of the CML-TTS dataset")
    assert text.endswith("Speech synthesis: fake (code unknown; weights unknown).\n# forge: end\n")
    # Back to a voice without one: the block goes, the user's line stays.
    (proj / "video.yaml").write_text(yaml_text, encoding="utf-8")
    assert _tts(proj) == 0
    assert assemble(proj) == 0
    assert credits.read_text(encoding="utf-8") == "Music: someone, CC BY.\n"
    # With no line of the user's, the file was forge's alone: it goes with the block.
    credits.unlink()
    (proj / "video.yaml").write_text(yaml_text.replace("fr_FR-fake", "cml-fr-2154-f"),
                                     encoding="utf-8")
    assert _tts(proj) == 0
    assert assemble(proj) == 0
    assert credits.read_text(encoding="utf-8").startswith("# forge: voice and engine\n")
    (proj / "video.yaml").write_text(yaml_text, encoding="utf-8")
    assert _tts(proj) == 0
    assert assemble(proj) == 0
    assert not credits.exists()
    # A file with Windows line endings and no final one keeps both, block in and out.
    credits.write_bytes(b"Music: someone, CC BY.\r\nLogo: mine.")
    (proj / "video.yaml").write_text(yaml_text.replace("fr_FR-fake", "cml-fr-2154-f"),
                                     encoding="utf-8")
    assert _tts(proj) == 0
    assert assemble(proj) == 0
    data = credits.read_bytes()
    assert b"\n" not in data.replace(b"\r\n", b"") and data.endswith(b"# forge: end")
    (proj / "video.yaml").write_text(yaml_text, encoding="utf-8")
    assert _tts(proj) == 0
    assert assemble(proj) == 0
    assert credits.read_bytes() == b"Music: someone, CC BY.\r\nLogo: mine."
