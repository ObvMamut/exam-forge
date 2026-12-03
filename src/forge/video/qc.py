"""Transcript check of a synthesised clip: what was heard against what was meant.

The narration is written in words, but the transcriber may write the numbers it hears
as digits ("291"); for French and English those are spelt back out before comparing.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

# Thousands separators the transcriber may put between digit groups ("1 000").
_GROUP_SEPARATORS = {"fr": "   .", "en": "   ,"}
_LIGATURES = str.maketrans({"œ": "oe", "æ": "ae", "ß": "ss"})
# Apostrophes and hyphens join words that are said apart: "l'écart", "dix-sept".
_JOINERS = re.compile(r"['’ʼ‘`´\-‐‑‒–—]")
_NOT_WORD = re.compile(r"[^\w\s]|_")
_NUMBER = re.compile(r"\d+")


def normalise(text: str, lang: str) -> list[str]:
    """The words of ``text``: lowercase, no accents or punctuation, numbers in words."""
    separators = _GROUP_SEPARATORS.get(lang)
    if separators:
        text = re.sub(rf"(?<=\d)[{re.escape(separators)}](?=\d{{3}}(?!\d))", "", text)
    text = unicodedata.normalize("NFKD", text.lower().translate(_LIGATURES))
    text = "".join(c for c in text if not unicodedata.combining(c))
    words: list[str] = []
    for word in _NOT_WORD.sub(" ", _JOINERS.sub(" ", text)).split():
        if _NUMBER.fullmatch(word) and lang in _SPELLERS and int(word) <= 999_999:
            words += normalise(number_words(int(word), lang), lang)
        else:
            words.append(word)
    return words


def wer(expected: Sequence[str], heard: Sequence[str]) -> float:
    """Word error rate: word edits from ``expected`` to ``heard``, per expected word."""
    if not expected:
        return 0.0 if not heard else 1.0
    previous = list(range(len(heard) + 1))
    for i, word in enumerate(expected, 1):
        current = [i]
        for j, other in enumerate(heard, 1):
            current.append(min(
                previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (word != other),
            ))
        previous = current
    return previous[-1] / len(expected)


def speaking_rate(text: str, seconds: float, lang: str) -> float:
    """Letters said per second (0 for an empty clip)."""
    if seconds <= 0:
        return 0.0
    return sum(len(w) for w in normalise(text, lang)) / seconds


def check_clip(
    expected: Sequence[str],
    heard: str,
    lang: str,
    *,
    max_wer: float,
    rate: float,
    median_rate: float,
) -> tuple[float, str | None]:
    """Check a clip; return its WER and why it fails (None when it passes).

    ``expected`` holds the texts the clip may be heard as: the written sentence and
    the spoken form its pronunciation rules give. The closest one counts. A clip fails
    when its WER is above ``max_wer``, when a sentence of at most three words is not
    heard exactly, or when its speaking ``rate`` is outside 0.5x-1.8x ``median_rate``
    (a ``median_rate`` of 0, with no clip measured, skips that rule).
    """
    heard_words = normalise(heard, lang)
    closest = min((normalise(t, lang) for t in expected), key=lambda w: wer(w, heard_words))
    error = wer(closest, heard_words)
    if len(closest) <= 3 and closest != heard_words:
        return error, "a sentence of at most 3 words must be heard exactly"
    if error > max_wer:
        return error, f"word error rate {error:.2f} > {max_wer}"
    if median_rate > 0 and not 0.5 * median_rate <= rate <= 1.8 * median_rate:
        return error, f"speaking rate {rate / median_rate:.2f}x the median (0.5x-1.8x allowed)"
    return error, None


# --- numbers in words, 0 to 999 999 -------------------------------------------------

_FR_UNITS = (
    "zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize "
    "quatorze quinze seize"
).split()
_FR_TENS = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}


def _fr_below_100(n: int, last: bool) -> str:
    """``last``: nothing follows, so "quatre-vingts" keeps its s (not before "mille")."""
    if n < 17:
        return _FR_UNITS[n]
    if n < 20:
        return "dix-" + _FR_UNITS[n - 10]
    tens, unit = divmod(n, 10)
    if tens == 7:  # soixante-dix, soixante et onze, soixante-douze...
        return "soixante et onze" if unit == 1 else "soixante-" + _fr_below_100(10 + unit, last)
    if tens == 8:
        return ("quatre-vingts" if last else "quatre-vingt") if unit == 0 else (
            "quatre-vingt-" + _FR_UNITS[unit]
        )
    if tens == 9:  # quatre-vingt-dix, quatre-vingt-onze...
        return "quatre-vingt-" + _fr_below_100(10 + unit, last)
    word = _FR_TENS[tens]
    if unit == 0:
        return word
    return f"{word} et un" if unit == 1 else f"{word}-{_FR_UNITS[unit]}"


def _fr_below_1000(n: int, last: bool) -> str:
    hundreds, rest = divmod(n, 100)
    if hundreds == 0:
        return _fr_below_100(rest, last)
    head = "cent" if hundreds == 1 else f"{_FR_UNITS[hundreds]} cent"
    if rest == 0:
        return head + ("s" if hundreds > 1 and last else "")
    return f"{head} {_fr_below_100(rest, last)}"


def _french(n: int) -> str:
    if n == 0:
        return _FR_UNITS[0]
    thousands, rest = divmod(n, 1000)
    parts = []
    if thousands:
        parts.append("mille" if thousands == 1 else _fr_below_1000(thousands, last=False) + " mille")
    if rest:
        parts.append(_fr_below_1000(rest, last=True))
    return " ".join(parts)


_EN_UNITS = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen"
).split()
_EN_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def _en_below_1000(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    parts = [f"{_EN_UNITS[hundreds]} hundred"] if hundreds else []
    if rest or not hundreds:
        tens, unit = divmod(rest, 10)
        if rest < 20:
            parts.append(_EN_UNITS[rest])
        else:
            parts.append(_EN_TENS[tens] + (f"-{_EN_UNITS[unit]}" if unit else ""))
    return " ".join(parts)


def _english(n: int) -> str:
    thousands, rest = divmod(n, 1000)
    if not thousands:
        return _en_below_1000(rest)
    return f"{_en_below_1000(thousands)} thousand" + (f" {_en_below_1000(rest)}" if rest else "")


_SPELLERS = {"fr": _french, "en": _english}


def number_words(n: int, lang: str) -> str:
    """``n`` (0 to 999 999) in words, in French or English."""
    if not 0 <= n <= 999_999:
        raise ValueError(f"{n} is outside 0..999999")
    return _SPELLERS[lang](n)
