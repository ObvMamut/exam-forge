"""Transcript check of a synthesised clip: what was heard against what was meant.

The narration is written in words, but the transcriber writes much of what it hears
as digits and symbols: "30 %", "0,45", "1er", "-3". For French and English these are
spelt out before comparing, the same way on both sides: numbers go from digits to
words, never the other way, since a number in words can be read back in several ways.
A decimal part is read as one number after its leading zeros in French
("1,08": un virgule zéro huit; "0,45": zéro virgule quarante-cinq) and digit by digit
in English ("0.45": zero point four five); ``check_clip`` accepts either reading in
either language. "²" and "³" read as carré/cube (squared/cubed) or as a power
("10³": dix puissance trois), again either way; "±" as plus ou moins; Greek letters
by their names. "Une" and "un" count as the same word. Other languages compare digits
as digits: write such a number in digits in the narration and give its spoken form in
``pronunciation``.
"""

from __future__ import annotations

import functools
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

_LIGATURES = str.maketrans({"œ": "oe", "æ": "ae", "ß": "ss"})
# Apostrophes and hyphens join words that are said apart: "l'écart", "dix-sept".
_JOINERS = re.compile(r"['’ʼ‘`´\-‐‑‒–—]")
_NOT_WORD = re.compile(r"[^\w\s]|_")
_PUNCTUATION = re.compile(r"((?:[^\w\s]|_)+)")
# Wraps the words spelt from digits, so that "1" can be told from the article "un".
_DIGITS = "\x01"


def normalise(
    text: str, lang: str, *, digit_by_digit: bool | None = None, power: bool = False
) -> list[str]:
    """The words of ``text``: lowercase, no accents or punctuation, numbers in words.

    ``digit_by_digit`` chooses how a decimal part is read; None takes the language's
    usual reading (French: as one number, English: digit by digit). ``power`` reads
    "²" and "³" as a power ("puissance deux") rather than as carré/cube.
    """
    return [token.word for token in _tokens(text, lang, digit_by_digit, power)]


@dataclass(frozen=True)
class _Token:
    word: str
    group: int | None  # the digit group it was spelt from; None if written as a word
    clause: int  # counts the punctuation marks before it: no number spans one


def _tokens(
    text: str, lang: str, digit_by_digit: bool | None = None, power: bool = False
) -> list[_Token]:
    """The words of ``text`` as ``normalise`` gives them, with where they come from."""
    text = text.replace(_DIGITS, " ")
    if lang in _SPELLERS:  # before NFKC, which makes "²" a plain 2
        text = _SUPERSCRIPTS.sub(lambda m: _superscript(m.group(), lang, power), text)
        text = text.replace("±", f" {_WORDS[lang]['±']} ")
    text = unicodedata.normalize("NFKC", text).lower().translate(_LIGATURES)
    if lang in _SPELLERS:
        greek = _GREEK | _GREEK_NAMES.get(lang, {})
        text = re.sub(r"[α-ω]", lambda m: f" {greek.get(m.group(), m.group())} ", text)
        usual = lang == "en"
        text = _spell_numbers(text, lang, usual if digit_by_digit is None else digit_by_digit)
    tokens: list[_Token] = []
    clause = 0
    # Spelt numbers sit between two marks: odd parts come from digits.
    for i, part in enumerate(text.split(_DIGITS)):
        part = unicodedata.normalize("NFKD", part)
        part = "".join(c for c in part if not unicodedata.combining(c))
        for piece in _PUNCTUATION.split(_JOINERS.sub(" ", part)):
            if _PUNCTUATION.fullmatch(piece):
                clause += 1
                continue
            tokens += [_Token(word, i if i % 2 else None, clause) for word in piece.split()]
    if lang == "fr":
        # "une" is "un" ("1 fois": une fois); "au carré" is "carré" ("x²").
        tokens = [
            _Token("un", t.group, t.clause) if t.word == "une" else t
            for k, t in enumerate(tokens)
            if not (
                t.word == "au" and k + 1 < len(tokens)
                and tokens[k + 1].word in ("carre", "cube") and tokens[k + 1].clause == t.clause
            )
        ]
    return tokens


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
    """``text`` normalised with each reading of decimal parts and of "²"/"³" (one entry
    per distinct result)."""
    readings: list[list[str]] = []
    for digit_by_digit in (False, True):
        for power in (False, True):
            words = normalise(text, lang, digit_by_digit=digit_by_digit, power=power)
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
    reading of decimal parts and of "²"/"³". A clip fails when its numbers differ from
    those of every expected text (whatever the WER: see ``numbers``), when its WER is
    above ``max_wer``, when a sentence of at most three words is not heard exactly, or
    when its speaking ``rate`` is outside 0.5x-1.8x ``median_rate`` (a ``median_rate``
    of 0, with no clip measured, skips that rule).
    """
    pairs = [
        (said, got)
        for text in expected
        for said in _readings(text, lang)
        for got in _readings(heard, lang)
    ]
    closest, heard_words = min(pairs, key=lambda pair: wer(*pair))
    error = wer(closest, heard_words)
    said = [numbers(text, lang, power=power) for text in expected for power in (False, True)]
    got = [numbers(heard, lang, power=power) for power in (False, True)]
    if not any(same_numbers(s, g) for s in said for g in got):
        return error, (
            f"numbers differ: expected {_show(said[0], lang)}, heard {_show(got[0], lang)}"
        )
    if len(closest) <= 3 and closest != heard_words:
        return error, "a sentence of at most 3 words must be heard exactly"
    if error > max_wer:
        return error, f"word error rate {error:.2f} > {max_wer}"
    if median_rate > 0 and not 0.5 * median_rate <= rate <= 1.8 * median_rate:
        return error, f"speaking rate {rate / median_rate:.2f}x the median (0.5x-1.8x allowed)"
    return error, None


# --- digits and symbols in words (French and English) ----------------------------

_WORDS = {
    "fr": {
        "%": "pour cent", "‰": "pour mille", "minus": "moins", "point": "virgule",
        "±": "plus ou moins", "²": "carré", "³": "cube", "power": "puissance",
    },
    "en": {
        "%": "percent", "‰": "per mille", "minus": "minus", "point": "point",
        "±": "plus or minus", "²": "squared", "³": "cubed", "power": "to the power",
    },
}
_SUPERSCRIPTS = re.compile(r"[⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+")
_FROM_SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")


def _superscript(exponent: str, lang: str, power: bool) -> str:
    """An exponent in words: ``²`` is carré (``³`` cube), or with ``power``
    "puissance 2"; any other is a power: ``10⁻³`` is "10 puissance -3"."""
    if exponent in ("²", "³") and not power:
        return f" {_WORDS[lang][exponent]} "
    return f" {_WORDS[lang]['power']} {exponent.translate(_FROM_SUPERSCRIPT)} "


_GREEK = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "ζ": "zeta",
    "η": "eta", "θ": "theta", "ι": "iota", "κ": "kappa", "λ": "lambda", "μ": "mu",
    "ν": "nu", "ξ": "xi", "ο": "omicron", "π": "pi", "ρ": "rho", "ς": "sigma",
    "σ": "sigma", "τ": "tau", "υ": "upsilon", "φ": "phi", "χ": "chi", "ψ": "psi",
    "ω": "omega",
}
_GREEK_NAMES = {"fr": {"χ": "khi"}}
# Thousands separators between digit groups ("1 000"; NFKC made no-break spaces
# plain) and decimal separators.
_GROUPS = {"fr": " .", "en": " ,"}
_DECIMALS = {"fr": ",.", "en": "."}
_ORDINAL_SUFFIX = {"fr": r"(?:ère|ere|ème|eme|er|re|e)s?", "en": r"(?:st|nd|rd|th)"}
_LIMIT = 999_999_999


def _spell_numbers(text: str, lang: str, digit_by_digit: bool) -> str:
    words = _WORDS[lang]
    groups, decimals = re.escape(_GROUPS[lang]), re.escape(_DECIMALS[lang])

    def spelt(word: str) -> str:
        return f" {_DIGITS}{word}{_DIGITS} "

    text = re.sub(
        rf"(?<![\w.,])[1-9]\d{{0,2}}(?:[{groups}]\d{{3}})+(?!\d)",
        lambda m: re.sub(r"\D", "", m.group()), text,
    )
    for symbol in ("%", "‰"):
        text = text.replace(symbol, f" {words[symbol]} ")
    # A dash before a digit is a minus, whatever is on its left: "-3", "n-1", "n - 1",
    # "3 - 2". A hyphen between words ("écart-type", "quatre-vingt-dix") is not.
    text = re.sub(r"[-−‐‑–]\s*(?=\d)", f" {words['minus']} ", text)

    def ordinal(m: re.Match) -> str:
        n, suffix = int(m.group(1)), m.group(2)
        if n > _LIMIT:
            return m.group()
        if lang == "en":
            return spelt(ordinal_words(n, lang))
        base = suffix.rstrip("s")
        word = ordinal_words(n, lang, feminine=base in ("ère", "ere", "re"))
        return spelt(word + ("s" if suffix != base else ""))

    text = re.sub(rf"(?<![\w.,])(\d+)({_ORDINAL_SUFFIX[lang]})(?!\w)", ordinal, text)
    # A letter next to a digit is said apart from it: "x1" is "x un".
    text = re.sub(r"(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])", " ", text)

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
        return spelt(f"{number_words(int(whole), lang)} {words['point']} {' '.join(spoken)}")

    def integer(m: re.Match) -> str:
        n = int(m.group())
        return spelt(number_words(n, lang)) if n <= _LIMIT else m.group()

    text = re.sub(rf"(?<![\w.,])(\d+)[{decimals}](\d+)(?!\w)", decimal, text)
    return re.sub(r"(?<!\w)\d+(?!\w)", integer, text)


# --- the numbers of a text ------------------------------------------------------
#
# A wrong number fails the check whatever the WER, so both texts are read back into
# numbers: after normalisation, the words of each number (a run such as "deux cent
# quatre vingt onze", "zero virgule quarante cinq", "trente pour cent", "deux millions
# cinq cent mille", "vingt et unieme") give one value, and the two sequences must
# match in order. A sign is its own element, never part of the value: "moins"/"minus"
# before a number (which is also what a dash before a digit became) gives MINUS, so
# "n moins un", "n-1" and "-1" are all [MINUS, 1], and "3 - 2" is [3, MINUS, 2].
#
# The article rule: a bare "un"/"une" (English "one"/"a"), not part of a longer
# number, written as a word, not after a minus, and followed by another word of its
# clause other than et/ou (and/or), is usually an article ("un échantillon"). It is
# an *optional* 1: it matches a 1 at that place on the other side, or nothing.
# Anywhere else ("vaut un.", "un ou deux", "1 échantillon") it is the number 1 and
# must match. So "un échantillon" heard as "un échantillon" or "1 échantillon"
# passes, "une racine" heard as "2 racines" fails, and so does "vaut un." heard as
# "vaut.".

_PHRASES = {
    "fr": {
        "point": "virgule", "minus": "moins", "ones": {"un"}, "links": {"et", "ou"},
        "scales": {"mille": 1000, "million": 10**6, "millions": 10**6},
        "units": [(("pour", "cent"), "%"), (("pour", "mille"), "‰")],
    },
    "en": {
        "point": "point", "minus": "minus", "ones": {"one", "a"}, "links": {"and", "or"},
        "scales": {"thousand": 1000, "million": 10**6, "millions": 10**6},
        "units": [(("percent",), "%"), (("per", "cent"), "%"), (("per", "mille"), "‰")],
    },
}


@dataclass(frozen=True)
class Number:
    value: Decimal
    kind: str = ""  # "", "%", "‰", "ord" for an ordinal, or "-" for MINUS
    optional: bool = False  # a bare un/une/one/a: see the article rule above


MINUS = Number(Decimal(0), "-")


@functools.cache
def _number_table(lang: str) -> tuple[dict[tuple[str, ...], tuple[int, str]], int]:
    """Normalised words of every number below 1000 and ordinal up to 1000, with their
    usual variants, mapped to ``(value, kind)``; and the longest key's length."""
    table: dict[tuple[str, ...], tuple[int, str]] = {}

    def add(words: str, value: int, kind: str = "") -> None:
        table.setdefault(tuple(normalise(words, lang)), (value, kind))

    for n in range(1000):
        words = number_words(n, lang)
        add(words, n)
        if lang == "fr":
            add(words.replace("cents", "cent").replace("vingts", "vingt"), n)
        else:
            add(words.replace("hundred ", "hundred and "), n)
            if 100 <= n < 200:
                add("a" + words.removeprefix("one"), n)
                add("a" + words.removeprefix("one").replace("hundred ", "hundred and "), n)
    for n in range(1, 1001):
        words = ordinal_words(n, lang)
        add(words, n, "ord")
        if lang == "fr":
            add(words + "s", n, "ord")
            if n == 1:
                add("première", 1, "ord")
                add("premières", 1, "ord")
    if lang == "en":
        add("a", 1)
    return table, max(map(len, table))


def _together(tokens: list[_Token], i: int, j: int) -> bool:
    """Whether token ``j`` can belong to the number starting at ``i``: same clause,
    and same digit group (or both written), so "20 et 1" is two numbers."""
    return j < len(tokens) and (tokens[i].group, tokens[i].clause) == (
        tokens[j].group, tokens[j].clause
    )


def _same_clause(tokens: list[_Token], i: int, j: int) -> bool:
    return j < len(tokens) and tokens[i].clause == tokens[j].clause


def _scale(tokens: list[_Token], i: int, j: int, lang: str) -> int | None:
    """The scale (mille, million...) at ``j`` that multiplies the number at ``i``: in
    its clause, from its digits or written ("1 million")."""
    if not _same_clause(tokens, i, j) or tokens[j].group not in (tokens[i].group, None):
        return None
    return _PHRASES[lang]["scales"].get(tokens[j].word)


def _match(tokens: list[_Token], i: int, lang: str) -> tuple[int, str, int] | None:
    """The number word run starting at ``i`` below 1000 (or an ordinal):
    ``(value, kind, end)``, longest first."""
    table, longest = _number_table(lang)
    end = i
    while end < i + longest and _together(tokens, i, end):
        end += 1
    for end in range(end, i, -1):
        found = table.get(tuple(token.word for token in tokens[i:end]))
        if found:
            return found[0], found[1], end
    if tokens[i].word.isdigit():  # left as digits: beyond the speller's range
        return int(tokens[i].word), "", i + 1
    return None


def _cardinal(
    tokens: list[_Token], i: int, lang: str, below: int = 10**9
) -> tuple[int, str, int] | None:
    """The number (or ordinal) whose words start at ``i``, with scales under ``below``:
    "deux millions cinq cent mille" is 2 500 000, "mille" alone 1000."""
    found = _match(tokens, i, lang)
    if found and found[1] == "ord":
        return found
    total, k, last = 0, i, below
    while True:
        value, end = (found[0], found[2]) if found and found[1] == "" else (None, k)
        scale = _scale(tokens, i, end, lang)
        if scale and scale < last and (value is not None or tokens[end].word == "mille"):
            total += (1 if value is None else value) * scale
            last, k = scale, end + 1
            found = _match(tokens, k, lang) if _together(tokens, end, k) else None
            continue
        if value is None:
            return (total, "", k) if k > i else None
        return total + value, "", end


def numbers(text: str, lang: str, *, power: bool = False) -> list[Number]:
    """The numbers said in ``text``, in order (digits only, for other languages);
    ``power`` as in ``normalise``."""
    tokens = _tokens(text, lang, power=power)
    words = [token.word for token in tokens]
    if lang not in _PHRASES:
        return [Number(Decimal(word)) for word in words if word.isdigit()]
    phrases = _PHRASES[lang]
    found: list[Number] = []
    i = 0
    while i < len(words):
        if words[i] == phrases["minus"] and _same_clause(tokens, i, i + 1) and (
            _cardinal(tokens, i + 1, lang)
        ):
            found.append(MINUS)
            i += 1
            continue
        start = i
        parsed = _cardinal(tokens, start, lang)
        if parsed is None:
            i += 1
            continue
        whole, kind, end = parsed
        value = Decimal(whole)
        if kind == "" and _together(tokens, start, end) and words[end] == phrases["point"]:
            digits, k = "", end + 1
            while (
                _together(tokens, start, k)
                and (part := _cardinal(tokens, k, lang, below=10**6)) and part[1] == ""
            ):
                digits, k = digits + str(part[0]), part[2]
            if digits:
                value, end = Decimal(f"{whole}.{digits}"), k
                scale = _scale(tokens, start, end, lang)
                if scale:  # "2,5 millions"
                    value, end = value * scale, end + 1
        if kind == "":
            for phrase, unit in phrases["units"]:
                after = tokens[end:end + len(phrase)]
                if tuple(t.word for t in after) == phrase and all(
                    t.clause == tokens[start].clause for t in after
                ):
                    kind, end = unit, end + len(phrase)
                    break
        article = (
            end == start + 1 and kind == "" and value == 1 and words[start] in phrases["ones"]
            and tokens[start].group is None and not (found and found[-1] is MINUS)
            and _same_clause(tokens, start, end) and words[end] not in phrases["links"]
        )
        found.append(Number(value, kind, optional=article))
        i = end
    return found


def same_numbers(a: list[Number], b: list[Number]) -> bool:
    """Whether ``a`` and ``b`` say the same numbers in the same order; an optional 1
    matches a 1 on the other side, or nothing."""

    @functools.cache
    def match(i: int, j: int) -> bool:
        if i == len(a) and j == len(b):
            return True
        if i < len(a) and a[i].optional and match(i + 1, j):
            return True
        if j < len(b) and b[j].optional and match(i, j + 1):
            return True
        return (
            i < len(a) and j < len(b) and (a[i].value, a[i].kind) == (b[j].value, b[j].kind)
            and match(i + 1, j + 1)
        )

    return match(0, 0)


def _show(found: list[Number], lang: str) -> str:
    if not found:
        return "none"
    labels, sign = [], ""
    for number in found:
        if number.kind == "-":
            sign = "-"
            continue
        label = sign + f"{number.value.normalize():f}"
        sign = ""
        if lang == "fr":
            label = label.replace(".", ",")
        if number.kind in ("%", "‰"):
            label += f" {number.kind}"
        elif number.kind == "ord":
            label += _ordinal_suffix(int(number.value), lang)
        labels.append(label)
    return ", ".join(labels)


def _ordinal_suffix(n: int, lang: str) -> str:
    if lang == "fr":
        return "er" if n == 1 else "e"
    if n % 100 in (11, 12, 13):
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


# --- numbers in words, 0 to 999 999 999 ---------------------------------------------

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
    millions, rest = divmod(n, 1_000_000)
    thousands, rest = divmod(rest, 1000)
    parts = []
    if millions:  # a noun: "deux millions", "quatre-vingts millions"
        parts.append(
            "un million" if millions == 1 else _fr_below_1000(millions, last=True) + " millions"
        )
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
    millions, rest = divmod(n, 1_000_000)
    thousands, rest = divmod(rest, 1000)
    parts = [f"{_en_below_1000(millions)} million"] if millions else []
    if thousands:
        parts.append(f"{_en_below_1000(thousands)} thousand")
    if rest or not parts:
        parts.append(_en_below_1000(rest))
    return " ".join(parts)


_SPELLERS = {"fr": _french, "en": _english}


def number_words(n: int, lang: str) -> str:
    """``n`` (0 to 999 999 999) in words, in French or English."""
    if not 0 <= n <= _LIMIT:
        raise ValueError(f"{n} is outside 0..999999999")
    return _SPELLERS[lang](n)


_EN_ORDINALS = {
    "one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
    "nine": "ninth", "twelve": "twelfth",
}


def ordinal_words(n: int, lang: str, *, feminine: bool = False) -> str:
    """The ordinal of ``n`` (1 to 999 999 999) in words; ``feminine`` only changes
    French 1."""
    words = number_words(n, lang)
    if lang == "en":
        head, last = re.fullmatch(r"(.*?)([a-z]+)", words).groups()
        if last in _EN_ORDINALS:
            return head + _EN_ORDINALS[last]
        return head + (last[:-1] + "ieth" if last.endswith("y") else last + "th")
    if n == 1:
        return "première" if feminine else "premier"
    words = words.removesuffix("s") if words.endswith(("cents", "vingts", "millions")) else words
    if words.endswith("cinq"):
        return words + "uième"
    if words.endswith("neuf"):
        return words[:-1] + "vième"
    return (words[:-1] if words.endswith("e") else words) + "ième"
