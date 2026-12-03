"""Transcript check of a synthesised clip: what was heard against what was meant.

The narration is written in words, but the transcriber writes much of what it hears
as digits and symbols: "30 %", "0,45", "1er", "-3". For French and English these are
spelt out before comparing, the same way on both sides: numbers go from digits to
words, never the other way, since a number in words can be read back in several ways.
A decimal part is read as one number after its leading zeros in French
("1,08": un virgule zéro huit; "0,45": zéro virgule quarante-cinq) and digit by digit
in English ("0.45": zero point four five); ``check_clip`` accepts either reading in
either language. Other languages compare digits as digits: write such a number in
digits in the narration and give its spoken form in ``pronunciation``.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

_LIGATURES = str.maketrans({"œ": "oe", "æ": "ae", "ß": "ss"})
# Apostrophes and hyphens join words that are said apart: "l'écart", "dix-sept".
_JOINERS = re.compile(r"['’ʼ‘`´\-‐‑‒–—]")
_NOT_WORD = re.compile(r"[^\w\s]|_")


def normalise(text: str, lang: str, *, digit_by_digit: bool | None = None) -> list[str]:
    """The words of ``text``: lowercase, no accents or punctuation, numbers in words.

    ``digit_by_digit`` chooses how a decimal part is read; None takes the language's
    usual reading (French: as one number, English: digit by digit).
    """
    text = unicodedata.normalize("NFKC", text).lower().translate(_LIGATURES)
    if lang in _SPELLERS:
        usual = lang == "en"
        text = _spell_numbers(text, lang, usual if digit_by_digit is None else digit_by_digit)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return _NOT_WORD.sub(" ", _JOINERS.sub(" ", text)).split()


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


def _readings(text: str, lang: str) -> list[list[str]]:
    """``text`` normalised with each reading of decimal parts (one entry if they agree)."""
    readings: list[list[str]] = []
    for digit_by_digit in (False, True):
        words = normalise(text, lang, digit_by_digit=digit_by_digit)
        if words not in readings:
            readings.append(words)
    return readings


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
    the spoken form its pronunciation rules give. The closest one counts, under either
    reading of decimal parts. A clip fails when its WER is above ``max_wer``, when a
    sentence of at most three words is not heard exactly, or when its speaking ``rate``
    is outside 0.5x-1.8x ``median_rate`` (a ``median_rate`` of 0, with no clip
    measured, skips that rule).
    """
    pairs = [
        (said, got)
        for text in expected
        for said in _readings(text, lang)
        for got in _readings(heard, lang)
    ]
    closest, heard_words = min(pairs, key=lambda pair: wer(*pair))
    error = wer(closest, heard_words)
    if len(closest) <= 3 and closest != heard_words:
        return error, "a sentence of at most 3 words must be heard exactly"
    if error > max_wer:
        return error, f"word error rate {error:.2f} > {max_wer}"
    if median_rate > 0 and not 0.5 * median_rate <= rate <= 1.8 * median_rate:
        return error, f"speaking rate {rate / median_rate:.2f}x the median (0.5x-1.8x allowed)"
    return error, None


# --- digits and symbols in words (French and English) ----------------------------

_WORDS = {
    "fr": {"%": "pour cent", "‰": "pour mille", "minus": "moins", "point": "virgule"},
    "en": {"%": "percent", "‰": "per mille", "minus": "minus", "point": "point"},
}
# Thousands separators between digit groups ("1 000"; NFKC made no-break spaces
# plain) and decimal separators.
_GROUPS = {"fr": " .", "en": " ,"}
_DECIMALS = {"fr": ",.", "en": "."}
_ORDINAL_SUFFIX = {"fr": r"(?:ère|ere|ème|eme|er|re|e)s?", "en": r"(?:st|nd|rd|th)"}
_LIMIT = 999_999


def _spell_numbers(text: str, lang: str, digit_by_digit: bool) -> str:
    words = _WORDS[lang]
    groups, decimals = re.escape(_GROUPS[lang]), re.escape(_DECIMALS[lang])
    text = re.sub(
        rf"(?<![\w.,])[1-9]\d{{0,2}}(?:[{groups}]\d{{3}})+(?!\d)",
        lambda m: re.sub(r"\D", "", m.group()), text,
    )
    for symbol in ("%", "‰"):
        text = text.replace(symbol, f" {words[symbol]} ")
    text = re.sub(r"(?<![\w.,])[-−](?=\d)", f" {words['minus']} ", text)

    def ordinal(m: re.Match) -> str:
        n, suffix = int(m.group(1)), m.group(2)
        if n > _LIMIT:
            return m.group()
        if lang == "en":
            return f" {ordinal_words(n, lang)} "
        base = suffix.rstrip("s")
        word = ordinal_words(n, lang, feminine=base in ("ère", "ere", "re"))
        return f" {word}{'s' if suffix != base else ''} "

    text = re.sub(rf"(?<![\w.,])(\d+)({_ORDINAL_SUFFIX[lang]})(?!\w)", ordinal, text)

    def decimal(m: re.Match) -> str:
        whole, part = m.group(1), m.group(2)
        if int(whole) > _LIMIT or len(part) > 6:
            return m.group()
        if digit_by_digit:
            spoken = [number_words(int(d), lang) for d in part]
        else:
            rest = part.lstrip("0")
            spoken = [number_words(0, lang)] * (len(part) - len(rest))
            spoken += [number_words(int(rest), lang)] if rest else []
        return f" {number_words(int(whole), lang)} {words['point']} {' '.join(spoken)} "

    def integer(m: re.Match) -> str:
        n = int(m.group())
        return f" {number_words(n, lang)} " if n <= _LIMIT else m.group()

    text = re.sub(rf"(?<![\w.,])(\d+)[{decimals}](\d+)(?!\w)", decimal, text)
    return re.sub(r"(?<!\w)\d+(?!\w)", integer, text)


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


_EN_ORDINALS = {
    "one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
    "nine": "ninth", "twelve": "twelfth",
}


def ordinal_words(n: int, lang: str, *, feminine: bool = False) -> str:
    """The ordinal of ``n`` (1 to 999 999) in words; ``feminine`` only changes French 1."""
    words = number_words(n, lang)
    if lang == "en":
        head, last = re.fullmatch(r"(.*?)([a-z]+)", words).groups()
        if last in _EN_ORDINALS:
            return head + _EN_ORDINALS[last]
        return head + (last[:-1] + "ieth" if last.endswith("y") else last + "th")
    if n == 1:
        return "première" if feminine else "premier"
    words = words.removesuffix("s") if words.endswith(("cents", "vingts")) else words
    if words.endswith("cinq"):
        return words + "uième"
    if words.endswith("neuf"):
        return words[:-1] + "vième"
    return (words[:-1] if words.endswith("e") else words) + "ième"
