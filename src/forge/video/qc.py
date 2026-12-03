"""Transcript check of a synthesised clip: what was heard against what was meant.

The narration is written the way it is spoken ("trente pour cent", "n moins un", "sigma
au carré"); the transcriber writes much of it as digits and symbols ("30 %", "n-1",
"σ²"). In French and English both texts go through the same ``tokens``, which reads a
text into words, numbers (exact values), minus signs and power signs, in three steps:

1. symbols, on the raw text. "²", "au carré" and "puissance deux" are all a power sign
   and 2 ("x²": x ^ 2), "%" is "pour cent", "±" and "+/-" are "plus ou moins", "≤" is
   "inférieur ou égal à", "=" and "égal à" are "égal", "/" is "sur", Greek letters are
   their names, and a dash is a range ("12-15": 12 à 15), a separator ("Covid-19",
   "écart-type") or a minus ("-1,96", "n-1", "x - μ", "x̄ - μ", "(a+b) - c") by what
   stands on either side of it;
2. numbers, in words or digits, become their value: "deux cent quatre-vingt-onze" and
   "291", "zéro virgule quarante-cinq" or "zéro virgule quatre cinq" and "0,45",
   "dix-neuvième" and "XIXe", "trois quarts" and "3/4" (three tokens: 3 sur 4). "Un",
   "une", "one" and "1" are always the number 1, "moins", "minus" and "negative" always
   a minus. A decimal keeps its digits as written or said: "1,20" is "un virgule
   vingt", not "un virgule deux";
3. everything else is a word: lowercase, without accents or punctuation. A one-letter
   word said as a letter is a variable ("n" in "prenons n observations", but not "a",
   "l'" or the "y" of "il y a"), and so is a letter name that is no word ("ène").

A clip passes when the numbers, minus and power signs of both texts are the same, in
order (so "sigma au carré" is not "σ2", nor "dix puissance moins trois" "10 - 3"), its
variables are heard, in order, and the word error rate over all tokens is within bounds
(see ``check_clip``). Other
languages compare digits as digits: write such a number in digits in the narration and
give its spoken form in ``pronunciation``.
"""

from __future__ import annotations

import functools
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Literal


@dataclass(frozen=True)
class Token:
    """A word, a number (``value``, exact, and its decimal ``places`` as written or
    said: "1,20" and "un virgule vingt" have 2, "1,2" has 1), a minus sign or a power
    sign (before its exponent). ``unit`` only changes how a number shows in a message:
    the 100 of "pour cent" shows as "%". ``variable`` marks a word that is one letter
    said as a letter, a maths variable ("n" in "prenons n observations", "ène"), which
    ``check_clip`` compares like a number."""

    kind: Literal["word", "num", "minus", "power"]
    word: str = ""
    value: Decimal | None = None
    places: int = 0
    unit: str = field(default="", compare=False)
    variable: bool = field(default=False, compare=False)


MINUS = Token("minus")
POWER = Token("power")


def _word(word: str) -> Token:
    return Token("word", word)


def _num(value: int | str | Decimal, unit: str = "") -> Token:
    value = Decimal(value)
    return Token("num", value=value, places=max(0, -value.as_tuple().exponent), unit=unit)


def _plain(value: Decimal) -> Decimal:
    """``value`` without the zeros a scale leaves after its point: 2,5 millions is 2500000."""
    value = value.normalize()
    return value.quantize(Decimal(1)) if value.as_tuple().exponent > 0 else value


def tokens(text: str, lang: str) -> list[Token]:
    """The words, numbers and minus signs of ``text`` (see the module's docstring)."""
    if lang not in _LANGUAGES:
        return _digits_and_words(text)
    items = _symbols(_lex(text, lang), lang)
    return _Reader(_canonical(items, lang), lang).read()


def wer(expected: Sequence, heard: Sequence) -> float:
    """Word error rate: token edits from ``expected`` to ``heard``, per expected token."""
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
    return sum(_letters(token, lang) for token in tokens(text, lang)) / seconds


def check_clip(
    expected: Sequence[str],
    heard: str,
    lang: str,
    *,
    max_wer: float,
    rate: float,
    median_rate: float,
    spelt: Sequence[str] = (),
) -> tuple[float, str | None]:
    """Check a clip; return its WER and why it fails (None when it passes).

    ``expected`` holds the texts the clip may be heard as: the written sentence and the
    spoken form its pronunciation rules give; the closest one counts. A clip fails when
    its numbers, minus and power signs differ from that text's, in value or in order (whatever
    the WER), when its WER is above ``max_wer``, when a sentence of at most three tokens
    is not heard exactly, or when its speaking ``rate`` is outside 0.5x-1.8x
    ``median_rate`` (a ``median_rate`` of 0, with no clip measured, skips that rule).

    Its variables, the letters said as letters (``Token.variable``), must be heard too,
    in order, as those letters or their names: "prenons n observations" heard "prenons
    l'observation" fails. A heard word that sounds like a letter's name ("cas" for k,
    "dé" for d) or a letter glued to an apostrophe may stand for an expected variable;
    any other heard variable must be expected.

    ``spelt`` holds the letters the narration spells out (``spelt_letters``): in every
    text, the words that spell one of them, glued, spaced or dotted ("KNN", "K N N",
    "k.n.n.", the written "k-nn"), are one word.
    """
    got = _spelt(tokens(heard, lang), spelt)
    said = [_spelt(tokens(text, lang), spelt) for text in expected]
    closest = min(said, key=lambda s: (
        _numbers(s) != _numbers(got), not _heard_as(_variables(s), got, lang), wer(s, got),
    ))
    error = wer(closest, got)
    if _numbers(closest) != _numbers(got):
        return error, (
            f"numbers differ: expected {_show(_numbers(closest), lang)}, "
            f"heard {_show(_numbers(got), lang)}"
        )
    if not _heard_as(_variables(closest), got, lang):
        return error, (
            f"variables differ: expected {', '.join(_variables(closest)) or 'none'}, "
            f"heard {', '.join(_variables(got)) or 'none'}"
        )
    if len(closest) <= 3 and closest != got:
        return error, "a sentence of at most 3 words must be heard exactly"
    if error > max_wer:
        return error, f"word error rate {error:.2f} > {max_wer}"
    if median_rate > 0 and not 0.5 * median_rate <= rate <= 1.8 * median_rate:
        return error, f"speaking rate {rate / median_rate:.2f}x the median (0.5x-1.8x allowed)"
    return error, None


def letter_names(spoken: str, lang: str) -> str | None:
    """The letters ``spoken`` spells, when it is only letter names, two at least ("ka-ène-
    ène": "knn"; "i, i, dé": "iid"; "eye eye dee": "iid"); None otherwise."""
    language = _LANGUAGES.get(lang)
    found = tokens(spoken, lang) if language else []
    if any(token.kind != "word" for token in found):
        return None
    words, letters, i = [token.word for token in found], "", 0
    while i < len(words):
        two = " ".join(words[i:i + 2])
        if i + 1 < len(words) and two in language.letters:
            letters, i = letters + language.letters[two], i + 2
        elif words[i] in language.letters or len(words[i]) == 1:
            letters, i = letters + language.letters.get(words[i], words[i]), i + 1
        else:
            return None
    return letters if len(letters) >= 2 else None


def spelt_letters(pronunciation: dict[str, str], lang: str) -> list[str]:
    """The letters spelt by the ``pronunciation`` entries whose spoken form is letter
    names (``k-nn: ka-ène-ène`` spells "knn"), for ``check_clip``'s ``spelt``."""
    return [letters for value in pronunciation.values() if (letters := letter_names(value, lang))]


def _spelt(found: list[Token], spelt: Sequence[str]) -> list[Token]:
    """``found`` with each run of words that spells one of ``spelt`` made one word."""
    if not spelt:
        return found
    out: list[Token] = []
    i = 0
    while i < len(found):
        for letters in spelt:
            joined, j = "", i
            while j < len(found) and found[j].kind == "word" and len(joined) < len(letters):
                joined, j = joined + found[j].word, j + 1
            if joined == letters:
                out.append(_word(letters))
                i = j
                break
        else:
            out.append(found[i])
            i += 1
    return out


def _numbers(found: list[Token]) -> list[Token]:
    return [token for token in found if token.kind != "word"]


def _variables(found: list[Token]) -> list[str]:
    return [token.word for token in found if token.variable]


def _heard_as(variables: list[str], heard: list[Token], lang: str) -> bool:
    """Whether ``heard`` says ``variables``, in order: each heard variable is the next
    one, and a heard word that may be a letter (``_maybe_letter``) is the next one or
    nothing."""
    reachable = {0}  # how many of ``variables`` the heard tokens so far can have said
    for token in heard:
        letter = token.word if token.variable else _maybe_letter(token, lang)
        if not letter:
            continue
        said = {j + 1 for j in reachable if j < len(variables) and variables[j] == letter}
        reachable = said if token.variable else said | reachable
        if not reachable:
            return False
    return len(variables) in reachable


def _maybe_letter(token: Token, lang: str) -> str:
    """The letter a heard word that is no variable may stand for: a lone letter ("l'",
    the "t" of "t'écompare"), a letter name that is also a word ("dé", "elle"), or a
    word that sounds like one ("cas" for k)."""
    language = _LANGUAGES.get(lang)
    if token.kind != "word" or language is None:
        return ""
    if len(token.word) == 1:
        return token.word
    return language.sounds.get(token.word) or (
        language.letters[token.word] if token.word in language.common else ""
    )


def _show(found: list[Token], lang: str) -> str:
    """Numbers for a message: "-1,96", "30 %", "^-3" for a power, "minus" for a sign
    before no number."""
    labels: list[str] = []
    signs = ""  # the signs before the next number: "-", "^", "^-"
    for token in found:
        if token.kind != "num":
            sign = "-" if token.kind == "minus" else "^"
            if sign in signs:
                labels.append({"-": "minus"}.get(signs, signs))
                signs = ""
            signs += sign
            continue
        label = f"{token.value:f}"
        if lang == "fr":
            label = label.replace(".", ",")
        if token.unit and labels and not signs:
            labels[-1] += f" {token.unit}"
            continue
        labels.append(signs + (token.unit or label))
        signs = ""
    if signs:
        labels.append({"-": "minus"}.get(signs, signs))
    return ", ".join(labels) or "none"


# --- the two languages ---------------------------------------------------------------


@dataclass(frozen=True)
class _Language:
    groups: str  # thousands separators between digit groups ("1 000", "1,000")
    decimals: str  # decimal marks
    ordinal: str  # regex: the suffix that makes digits an ordinal ("1er", "21st")
    symbols: dict[str, str]  # how a symbol reads
    range: str  # the word between the two numbers of "12-15"
    bar: str  # how the bar of "x̄" reads
    hat: str  # how the hat of "θ̂" reads
    marks: frozenset[str]  # words that end a letter as an operand: "x barre", "theta hat"
    same: dict[str, str]  # spellings of one word: "égale" is "égal"
    phrases: dict[tuple[str, ...], tuple[str | Token, ...]]  # longest first at each place
    point: str  # the decimal word
    minus: str
    units: dict[str, int]
    tens: dict[str, int]
    hundred: frozenset[str]
    thousand: frozenset[str]
    scales: dict[str, int]  # million and above
    ordinals: dict[str, str]  # irregular ordinals: their cardinal word
    denominators: dict[str, int]  # fraction words that are not ordinals
    least_denominator: int  # the smallest ordinal that is a fraction after a cardinal
    # Values the transcriber may write in digits inside a compound number it writes apart
    # ("20 et 1", "4 20"): the number word each stands for.
    apart: dict[int, str]
    letters: dict[str, str]  # letter names, one or two words: "ka" is k, "i grec" y
    # Letter names that are also words ("de", "elle"): a letter only inside a spelling,
    # or heard where a variable is expected. The others ("ène", "ixe", "i grec") are
    # always that letter, said as a variable.
    common: frozenset[str]
    # One-letter words that are never a variable: "a" and "à", the "a" of "a hundred",
    # the pronoun "I", the constant e. A letter glued to an apostrophe ("l'", "n'y",
    # "'s") is never one either.
    words: frozenset[str]
    # Letters that are a word before or after these words: the "y" of "il y a",
    # "y compris".
    word_before: dict[str, frozenset[str]]
    word_after: dict[str, frozenset[str]]
    # Words that sound like a letter's name, which the transcriber writes for that letter
    # said as a variable: "cas" for k (heard so in "k plus proches voisins").
    sounds: dict[str, str]

    @functools.cached_property
    def readings(self) -> dict[tuple[str, ...], tuple[str | Token, ...]]:
        """``phrases``, and each letter name that is not a word read as its letter, a
        variable: "ixe" is x, "i grec" y."""
        names = {
            tuple(name.split()): (Token("word", letter, variable=True),)
            for name, letter in self.letters.items()
            if name not in self.common and len(name) > 1
        }
        return names | self.phrases

    @functools.cached_property
    def vocabulary(self) -> frozenset[str]:
        """Every cardinal number word."""
        return frozenset(
            self.units.keys() | self.tens.keys() | self.hundred | self.thousand | self.scales.keys()
        )

    @functools.cached_property
    def digits(self) -> str:
        """Regex: a number in digits, its whole part in group 1, its decimals in group 2.
        Groups of three digits after a separator are thousands ("1.000" in French);
        otherwise a mark before digits is a decimal one ("1.5", "0,975")."""
        groups, decimals = re.escape(self.groups), re.escape(self.decimals)
        return (
            rf"([1-9][0-9]{{0,2}}(?:[{groups}][0-9]{{3}})+(?![0-9])|[0-9]+)"
            rf"(?:[{decimals}]([0-9]+))?"
        )


def _power(n: int) -> tuple[Token, ...]:
    return (POWER, _num(n))


_FRENCH = _Language(
    groups=" .",
    decimals=",.",
    ordinal=r"(?:ere|re|er|eme|e|nde|nd)s?",
    symbols={
        "%": "pour cent", "‰": "pour mille", "±": "plus ou moins", "+": "plus",
        "=": "egal", "×": "fois", "·": "fois", "÷": "divise par", "/": "sur",
        "≤": "inferieur ou egal a", "≥": "superieur ou egal a", "<": "inferieur a",
        ">": "superieur a", "≠": "different de", "√": "racine de", "^": "puissance",
    },
    range="a",
    bar="barre",
    hat="chapeau",
    marks=frozenset({"barre", "chapeau", "tilde", "prime", "etoile"}),
    same={
        "inferieure": "inferieur", "inferieurs": "inferieur", "inferieures": "inferieur",
        "superieure": "superieur", "superieurs": "superieur", "superieures": "superieur",
        "egale": "egal", "egales": "egal", "egaux": "egal", "vaut": "egal", "chi": "khi",
    },
    phrases={
        ("inferieur", "ou", "egal", "a"): ("inferieur", "ou", "egal", "a"),
        ("superieur", "ou", "egal", "a"): ("superieur", "ou", "egal", "a"),
        ("plus", "petit", "ou", "egal", "a"): ("inferieur", "ou", "egal", "a"),
        ("plus", "grand", "ou", "egal", "a"): ("superieur", "ou", "egal", "a"),
        ("plus", "petit", "que"): ("inferieur", "a"),
        ("plus", "grand", "que"): ("superieur", "a"),
        ("est", "egal", "a"): ("egal",),
        ("egal", "a"): ("egal",),
        ("au", "carre"): _power(2),
        ("carre",): _power(2),
        ("au", "cube"): _power(3),
        ("cube",): _power(3),
        ("a", "la", "puissance"): (POWER,),
        ("puissance",): (POWER,),
        ("exponentielle", "de"): ("e", POWER),  # exp(x) is e^x
        ("exp",): ("e", POWER),
        # The khi-deux test: its 2 is part of the name, also written χ² and khi carré.
        ("khi", "au", "carre"): ("khi", _num(2)),
        ("khi", "carre"): ("khi", _num(2)),
        ("khi", "puissance"): ("khi",),
        ("pour", "cent"): ("pour", _num(100, "%")),
        ("pourcent",): ("pour", _num(100, "%")),
        ("pour", "mille"): ("pour", _num(1000, "‰")),
        ("moins",): (MINUS,),
    },
    point="virgule",
    minus="moins",
    units={
        word: n for n, word in enumerate(
            "zero un deux trois quatre cinq six sept huit neuf dix onze douze treize "
            "quatorze quinze seize".split()
        )
    } | {"une": 1},
    tens={
        "vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50,
        "soixante": 60, "septante": 70, "huitante": 80, "octante": 80, "nonante": 90,
    },
    hundred=frozenset({"cent", "cents"}),
    thousand=frozenset({"mille"}),
    scales={"million": 10**6, "millions": 10**6, "milliard": 10**9, "milliards": 10**9},
    ordinals={
        "premier": "un", "premiere": "un", "premiers": "un", "premieres": "un",
        "second": "deux", "seconde": "deux",
    },
    denominators={
        "demi": 2, "demie": 2, "demis": 2, "demies": 2, "tiers": 3, "quart": 4, "quarts": 4,
    },
    least_denominator=5,
    apart={
        **{n: word for n, word in enumerate(
            "zero un deux trois quatre cinq six sept huit neuf dix onze douze treize "
            "quatorze quinze seize".split()
        )},
        20: "vingt", 30: "trente", 40: "quarante", 50: "cinquante", 60: "soixante",
        100: "cent", 1000: "mille",
    },
    letters={
        "a": "a", "be": "b", "ce": "c", "de": "d", "e": "e", "eu": "e", "ef": "f", "effe": "f",
        "ge": "g", "ache": "h", "hache": "h", "i": "i", "ji": "j", "ka": "k", "el": "l",
        "elle": "l", "em": "m", "eme": "m", "emme": "m", "en": "n", "ene": "n", "enne": "n",
        "o": "o", "pe": "p", "ku": "q", "qu": "q", "cu": "q", "er": "r", "ere": "r",
        "erre": "r", "es": "s", "esse": "s", "te": "t", "u": "u", "ve": "v",
        "double ve": "w", "doubleve": "w", "ix": "x", "ixe": "x", "iks": "x",
        "i grec": "y", "igrec": "y", "zed": "z", "zede": "z",
    },
    # "ère" is a noun, "IX" a Roman nine, "er" a hesitation, "qu" an elision.
    common=frozenset({
        "ce", "de", "eu", "el", "elle", "em", "en", "er", "ere", "es", "ix", "qu", "te",
    }),
    words=frozenset({"a", "e"}),
    word_before={
        "y": frozenset({
            "a", "avait", "aura", "aurait", "ait", "eut", "ayant", "avoir", "en", "compris",
        }),
        "t": frozenset({"il", "ils", "elle", "elles", "on"}),  # a-t-il
    },
    word_after={"y": frozenset({"il", "ils", "elle", "elles", "on", "je", "tu", "nous", "vous"})},
    sounds={
        "cas": "k", "haine": "n", "aine": "n", "aime": "m", "air": "r", "aire": "r",
        "the": "t", "paie": "p", "pet": "p",  # "the" is "thé" unaccented
    },
)

_ENGLISH = _Language(
    groups=", ",
    decimals=".",
    ordinal=r"(?:st|nd|rd|th)s?",
    symbols={
        "%": "percent", "‰": "per mille", "±": "plus or minus", "+": "plus",
        "=": "equals", "×": "times", "·": "times", "÷": "divided by", "/": "over",
        "≤": "less than or equal to", "≥": "greater than or equal to", "<": "less than",
        ">": "greater than", "≠": "not equal to", "√": "square root of", "^": "power",
    },
    range="to",
    bar="bar",
    hat="hat",
    marks=frozenset({"bar", "hat", "tilde", "prime", "star"}),
    same={},
    phrases={
        ("less", "than", "or", "equal", "to"): ("less", "than", "or", "equal", "to"),
        ("greater", "than", "or", "equal", "to"): ("greater", "than", "or", "equal", "to"),
        ("smaller", "than", "or", "equal", "to"): ("less", "than", "or", "equal", "to"),
        ("larger", "than", "or", "equal", "to"): ("greater", "than", "or", "equal", "to"),
        ("smaller", "than"): ("less", "than"),
        ("larger", "than"): ("greater", "than"),
        ("is", "equal", "to"): ("equals",),
        ("equal", "to"): ("equals",),
        ("squared",): _power(2),
        ("cubed",): _power(3),
        ("raised", "to", "the", "power", "of"): (POWER,),
        ("raised", "to", "the", "power"): (POWER,),
        ("to", "the", "power", "of"): (POWER,),
        ("to", "the", "power"): (POWER,),
        ("power",): (POWER,),
        ("exponential", "of"): ("e", POWER),
        ("exp",): ("e", POWER),
        ("chi", "square"): ("chi", *_power(2)),  # the chi-squared test
        ("percent",): ("per", _num(100, "%")),
        ("per", "cent"): ("per", _num(100, "%")),
        ("per", "mille"): ("per", _num(1000, "‰")),
        ("minus",): (MINUS,),
        ("negative",): (MINUS,),
    },
    point="point",
    minus="minus",
    units={
        word: n for n, word in enumerate(
            "zero one two three four five six seven eight nine ten eleven twelve thirteen "
            "fourteen fifteen sixteen seventeen eighteen nineteen".split()
        )
    },
    tens={
        word: 10 * n for n, word in enumerate(
            "twenty thirty forty fifty sixty seventy eighty ninety".split(), 2
        )
    },
    hundred=frozenset({"hundred"}),
    thousand=frozenset({"thousand"}),
    scales={"million": 10**6, "billion": 10**9},
    ordinals={
        "first": "one", "second": "two", "third": "three", "fifth": "five",
        "eighth": "eight", "ninth": "nine", "twelfth": "twelve",
    },
    denominators={"half": 2, "halves": 2, "quarter": 4, "quarters": 4},
    least_denominator=3,
    apart={},
    letters={
        "a": "a", "ay": "a", "bee": "b", "be": "b", "cee": "c", "see": "c", "sea": "c",
        "dee": "d", "ee": "e", "ef": "f", "eff": "f", "gee": "g", "aitch": "h", "haitch": "h",
        "i": "i", "eye": "i", "jay": "j", "kay": "k", "el": "l", "ell": "l", "em": "m",
        "en": "n", "o": "o", "oh": "o", "pee": "p", "cue": "q", "queue": "q", "ar": "r",
        "are": "r", "es": "s", "ess": "s", "tee": "t", "tea": "t", "u": "u", "you": "u",
        "vee": "v", "double u": "w", "double you": "w", "ex": "x", "why": "y", "wye": "y",
        "zed": "z", "zee": "z",
    },
    common=frozenset({
        "ay", "bee", "be", "see", "sea", "eye", "el", "em", "en", "oh", "cue", "queue", "are",
        "es", "tea", "you", "ex", "why",
    }),
    words=frozenset({"a", "e", "i"}),
    word_before={},
    word_after={},
    sounds={},
)

_LANGUAGES = {"fr": _FRENCH, "en": _ENGLISH}

_GREEK = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "ζ": "zeta",
    "η": "eta", "θ": "theta", "ι": "iota", "κ": "kappa", "λ": "lambda", "μ": "mu",
    "ν": "nu", "ξ": "xi", "ο": "omicron", "π": "pi", "ρ": "rho", "ς": "sigma",
    "σ": "sigma", "τ": "tau", "υ": "upsilon", "φ": "phi", "χ": "chi", "ψ": "psi",
    "ω": "omega",
}
_GREEK_NAMES = frozenset(_GREEK.values()) | {"khi"}


# --- 1. symbols ------------------------------------------------------------------------

_SPACES = str.maketrans(dict.fromkeys(
    "\u00a0\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f\u3000", " "
))
_SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_FROM_SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
_LIGATURES = str.maketrans({"œ": "oe", "Œ": "OE", "æ": "ae", "Æ": "AE", "ß": "ss", "µ": "μ"})
_BAR, _HAT = "\u0304\u0305", "\u0302"  # combining marks: the bar of x̄, the hat of θ̂
_DASHES = "-−–‐‑‒"
_PLUS_MINUS = re.compile("[+]/?[-\u2212]")  # +/- and +- are ±


def _fold(text: str) -> str:
    """``text`` without accents, but for a bar over a letter and a hat over a letter
    that takes no circumflex in French ("ŷ", "θ̂", not "ê"): those are kept."""
    kept: list[str] = []
    for c in unicodedata.normalize("NFD", text.translate(_LIGATURES)):
        hat = c == _HAT and kept and kept[-1].lower() not in "aeiou"
        if not unicodedata.combining(c) or c in _BAR or hat:
            kept.append(c)
    return "".join(kept)


@dataclass(frozen=True)
class _Lexeme:
    kind: str  # word, greek, number, ordinal, sup, dash, sym, other
    text: str
    spaced: bool  # a space (or an apostrophe) before it
    value: Decimal | None = None
    elided: bool = False  # glued to an apostrophe: the "l" of "l'", the "s" of "'s"


@dataclass(frozen=True)
class _Item:
    kind: Literal["word", "digits", "ordinal", "token", "break"]
    word: str = ""
    value: Decimal | None = None
    token: Token | None = None  # kind "token": a finished token (a minus, an exponent)
    variable: bool = False  # a word that is a letter said as a letter (``Token.variable``)


_BREAK = _Item("break")


def _lexer(language: _Language) -> re.Pattern:
    return re.compile(rf"""
        (?P<space>\s+|['’ʼ‘`´])
        |(?P<ordinal>[0-9]+(?:{language.ordinal})(?![^\W_])(?![{_DASHES}+][0-9]))
        |(?P<number>{language.digits})
        |(?P<sup>⁻?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)
        |(?P<dash>[{_DASHES}])
        |(?P<greek>[α-ωΑ-Ω])
        |(?P<word>(?:(?![α-ωΑ-Ω⁰¹²³⁴⁵⁶⁷⁸⁹⁻])[^\W\d_])+)
        |(?P<sym>[{re.escape(''.join(language.symbols))}])
        |(?P<other>.)
    """, re.VERBOSE)


_LEXERS = {lang: _lexer(language) for lang, language in _LANGUAGES.items()}


def _lex(text: str, lang: str) -> list[_Lexeme]:
    """``text`` cut into lexemes, case kept, accents folded, ``⁺`` and spaces dropped."""
    text = _PLUS_MINUS.sub("±", text.translate(_SPACES).translate(_SUBSCRIPTS))
    text = _fold(text).replace("⁺", "")
    language = _LANGUAGES[lang]
    text = re.sub(
        f"[{_BAR}{_HAT}]", lambda m: f" {language.hat if m.group() == _HAT else language.bar} ", text
    )
    found: list[_Lexeme] = []
    spaced, quoted = True, False  # quoted: an apostrophe right before the next lexeme
    for m in _LEXERS[lang].finditer(text):
        kind, raw = m.lastgroup, m.group()
        if kind == "space":
            quoted = not raw.isspace()
            if quoted and found and not spaced:
                found[-1] = replace(found[-1], elided=True)
            spaced = True
            continue
        value = None
        if kind == "number":
            value = _digits_value(raw, lang)
        elif kind == "ordinal":
            value = Decimal(re.match(r"[0-9]+", raw).group())
        found.append(_Lexeme(kind, raw, spaced, value, elided=quoted))
        spaced = quoted = False
    return found


def _digits_value(raw: str, lang: str) -> Decimal:
    """The value of digits as written: "1 000,5" (French) or "1,000.5" (English)."""
    whole, part = re.fullmatch(_LANGUAGES[lang].digits, raw).groups()
    whole = re.sub("[^0-9]", "", whole)
    return Decimal(f"{whole}.{part}" if part else whole)


def _symbols(lexemes: list[_Lexeme], lang: str) -> list[_Item]:
    """The lexemes as items: symbols read in words, dashes resolved, Roman ordinals."""
    language = _LANGUAGES[lang]
    items: list[_Item] = []
    for k, lexeme in enumerate(lexemes):
        kind, text = lexeme.kind, lexeme.text
        if kind == "word":
            roman = _roman(lexemes, k) if lang == "fr" else None
            if roman:
                items.append(_Item("ordinal", value=Decimal(roman)))
            elif _INDEXED.fullmatch(text.lower()) or _product(lexemes, k):
                # a letter and its index read apart (yt, y t), a product (a + bx)
                items += [
                    _Item("word", c, variable=c not in language.words) for c in text.lower()
                ]
            else:
                items.append(_Item("word", text.lower(), variable=_variable(lexemes, k, language)))
        elif kind == "greek":
            name = _GREEK.get(text.lower(), text.lower())
            items.append(_Item("word", "khi" if name == "chi" and lang == "fr" else name))
        elif kind in ("number", "ordinal"):
            items.append(_Item("digits" if kind == "number" else "ordinal", value=lexeme.value))
        elif kind == "sup":
            items.append(_Item("word", language.symbols["^"]))
            if text.startswith("⁻"):
                items.append(_Item("token", token=MINUS))
            items.append(_Item("token", token=_num(text.lstrip("⁻").translate(_FROM_SUPERSCRIPT))))
        elif kind == "dash":
            items += _dash(lexemes, k, language)
        elif kind == "sym" and text == "·" and not _between_operands(lexemes, k, language):
            items.append(_BREAK)
        elif kind == "sym":
            items += [_Item("word", w) for w in language.symbols[text].split()]
        else:
            items.append(_BREAK)
    return items


_INDEXED = re.compile("[xyz][ijknt]")  # a variable and its index: "yi", "xn"
# Letters that are a times sign or a unit right after a number, not a variable.
_UNITS = frozenset("xhmsgl")
_PRODUCT = re.compile("[a-z][xyz]")  # a coefficient and a variable: "bx", "ay"


def _product(lexemes: list[_Lexeme], k: int) -> bool:
    """Whether the word at ``k`` is two letters multiplied ("bx" in "a + bx", "-ax"):
    next to a sign of a formula or a dash with a space before it, so "by 2" and
    "ex-post" stay words."""
    if not _PRODUCT.fullmatch(lexemes[k].text.lower()):
        return False

    def sign(j: int) -> bool:
        lexeme = lexemes[j] if 0 <= j < len(lexemes) else None
        return lexeme is not None and (
            lexeme.kind in ("sym", "sup") or (lexeme.kind == "dash" and lexeme.spaced)
        )

    return sign(k - 1) or sign(k + 1)


def _operand(
    lexemes: list[_Lexeme], k: int, side: Literal["left", "right"], language: _Language
) -> bool:
    """Whether lexeme ``k`` can stand on that side of an operator in a formula: a
    number, a single letter, one with its index ("yi") or two multiplied ("bx"), a
    Greek letter or name, a closing (left) or opening (right) bracket, on the left a
    mark after a letter ("x barre", "theta hat"), on the right a function applied
    ("exp(")."""
    if not 0 <= k < len(lexemes):
        return False
    lexeme = lexemes[k]
    if lexeme.kind in ("number", "greek") or (side == "left" and lexeme.kind in ("sup", "ordinal")):
        return True
    if lexeme.kind == "word":
        word = lexeme.text.lower()
        if side == "left":
            marked = word in language.marks
        else:
            marked = k + 1 < len(lexemes) and lexemes[k + 1].text == "(" and not lexemes[k + 1].spaced
        indexed = _INDEXED.fullmatch(word) or _PRODUCT.fullmatch(word)
        return len(word) == 1 or word in _GREEK_NAMES or bool(indexed) or marked
    return lexeme.kind == "other" and lexeme.text in (")]" if side == "left" else "([")


def _variable(lexemes: list[_Lexeme], k: int, language: _Language) -> bool:
    """Whether the word at ``k`` is one letter said as a letter, a variable: any letter
    but the language's one-letter ``words``, one glued to an apostrophe ("l'", "n'y",
    "'s"), the "n" of "n°", and one that is a word by its neighbours, dashes skipped
    (the "y" of "il y a", the "t" of "a-t-il")."""
    lexeme = lexemes[k]
    letter = lexeme.text.lower()
    if len(letter) != 1 or lexeme.elided or letter in language.words:
        return False
    if k + 1 < len(lexemes) and lexemes[k + 1].text == "°" and not lexemes[k + 1].spaced:
        return False
    after = next((x.text.lower() for x in lexemes[k + 1:] if x.kind != "dash"), "")
    before = next((x.text.lower() for x in reversed(lexemes[:k]) if x.kind != "dash"), "")
    word_before, word_after = language.word_before.get(letter, ()), language.word_after.get(letter, ())
    return not (after in word_before or before in word_after)


def _between_operands(lexemes: list[_Lexeme], k: int, language: _Language) -> bool:
    return _operand(lexemes, k - 1, "left", language) and _operand(lexemes, k + 1, "right", language)


def _dash(lexemes: list[_Lexeme], k: int, language: _Language) -> list[_Item]:
    """A dash read by its neighbours: a range, a separator or a minus."""
    dash = lexemes[k]
    left = lexemes[k - 1] if k else None
    right = lexemes[k + 1] if k + 1 < len(lexemes) else None
    glued_left = left is not None and not dash.spaced
    glued_right = right is not None and not right.spaced
    if glued_left and glued_right and left.kind == right.kind == "number":  # 12-15
        return [_Item("word", language.range)]
    if glued_left and glued_right and left.kind == "word" and len(left.text) >= 2 and (
        right.kind == "number" and not _INDEXED.fullmatch(left.text.lower())
    ):  # Covid-19, but not yt-1
        return []
    after = [lexeme.text.lower() for lexeme in lexemes[k + 1:k + 4] if lexeme.kind != "dash"]
    euphonic = after[:1] == ["t"] and after[1:2] in (["il"], ["ils"], ["elle"], ["elles"], ["on"])
    if glued_right and not euphonic and _operand(lexemes, k + 1, "right", language) and (
        left is None or dash.spaced or left.kind == "sym"
        or _operand(lexemes, k - 1, "left", language) or (left.kind == "other" and left.text in "([{")
    ):  # -1,96  n-1  e^-2  (-λx)  x-μ  x barre-μ  x-(y)  (euphonic: the t of a-t-il)
        return [_Item("token", token=MINUS)]
    if dash.spaced and right is not None and right.spaced and (
        _operand(lexemes, k - 1, "left", language) and _operand(lexemes, k + 1, "right", language)
    ):  # n - 1  x - μ  1 - exp(  x̄ - μ  (a+b) - c
        return [_Item("token", token=MINUS)]
    return [] if glued_left and glued_right else [_BREAK]


_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}


def _roman(lexemes: list[_Lexeme], k: int) -> int | None:
    """The value of a Roman ordinal: two numerals or more with an ordinal suffix ("XIXe",
    "IIe"), or a century before "siècle" ("Ve siècle", "XIX siècle"; not "Le siècle")."""
    m = re.fullmatch(r"([IVXLCDM]+)((?:ere|er|re|eme|e)s?)?", lexemes[k].text)
    if not m:
        return None
    digits = [_ROMAN[c] for c in m.group(1)]
    value = sum(-d if d < e else d for d, e in zip(digits, digits[1:] + [0]))
    if _to_roman(value) != m.group(1):
        return None
    century = value <= 30 and k + 1 < len(lexemes) and lexemes[k + 1].text.lower() in (
        "siecle", "siecles",
    )
    return value if century or (m.group(2) and len(m.group(1)) >= 2) else None


def _to_roman(n: int) -> str:
    out = ""
    for value, numeral in (
        (1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
        (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"),
    ):
        count, n = divmod(n, value)
        out += numeral * count
    return out


def _canonical(items: list[_Item], lang: str) -> list[_Item]:
    """Words in one spelling, and the language's phrases replaced (longest first at each
    place, never across punctuation): "au carré" is "puissance 2", "moins" a minus, the
    letter name "ixe" the variable x."""
    language = _LANGUAGES[lang]
    items = [
        replace(item, word=language.same.get(item.word, item.word)) if item.kind == "word" else item
        for item in items
    ]
    readings = language.readings
    longest = max(map(len, readings))
    out: list[_Item] = []
    i = 0
    while i < len(items):
        for size in range(longest, 0, -1):
            words = tuple(item.word for item in items[i:i + size] if item.kind == "word")
            if len(words) == size and words in readings:
                out += [
                    _Item("word", part) if isinstance(part, str) else _Item("token", token=part)
                    for part in readings[words]
                ]
                i += size
                break
        else:
            out.append(items[i])
            i += 1
    return out


# --- 2. numbers ------------------------------------------------------------------------


class _Reader:
    """Reads the number words and digits of one text's items into numbers.

    A number word stands for its cardinal ("dix-neuvième": dix, neuf), and an ordinal
    word ("neuvième", "ninth") ends the number it is in, which is then an ordinal.
    """

    def __init__(self, items: list[_Item], lang: str):
        self.items = items
        self.lang = lang
        self.language = _LANGUAGES[lang]
        self.bases = [
            self._base(item.word) if item.kind == "word"
            else self._apart(item) if item.kind == "digits" else None
            for item in items
        ]

    # The item at ``i``: its word, the number word it stands for, whether it is an ordinal.

    def word(self, i: int) -> str | None:
        return self.items[i].word if i < len(self.items) and self.items[i].kind == "word" else None

    def base(self, i: int) -> str | None:
        return self.bases[i][0] if i < len(self.bases) and self.bases[i] else None

    def ordinal(self, i: int) -> bool:
        return i < len(self.bases) and self.bases[i] is not None and self.bases[i][1]

    def multiplies(self, count: tuple[int, int] | None, scale: frozenset[str] | set[str]) -> bool:
        """Whether the scale word after ``count`` multiplies it: "deux cents", "dix-neuf
        cent", "deux centième" (200th), but not the plural ordinal of "deux centièmes"
        (a fraction: 2 sur 100)."""
        if not count or self.ordinal(count[1] - 1) or self.base(count[1]) not in scale:
            return False
        return not (self.ordinal(count[1]) and self.word(count[1]).endswith("s"))

    def _apart(self, item: _Item) -> tuple[str, bool] | None:
        """The number word digits stand for inside a number written apart ("20" in
        "20 et 1" is "vingt"), in a language whose transcriber writes them so."""
        value = item.value
        if value == value.to_integral_value() and int(value) in self.language.apart:
            return self.language.apart[int(value)], False
        return None

    def written(self, k: int, limit: int) -> tuple[int, int] | None:
        """Digits at ``k`` that complete a number written apart, below ``limit``: the
        "200" of "1000 200" (mille deux cents), the "17" of "4 20 17"."""
        item = self.items[k] if k < len(self.items) else None
        if not (self.language.apart and item and item.kind == "digits"):
            return None
        value = item.value
        if value == value.to_integral_value() and 0 < value < limit:
            return int(value), k + 1
        return None

    def _base(self, word: str) -> tuple[str, bool] | None:
        """The number word ``word`` is ("dix-neuvième": "neuf", True), if any."""
        lang = self.language
        numbers = lang.vocabulary
        if word in numbers:
            return word, False
        if word in lang.ordinals:
            return lang.ordinals[word], True
        if self.lang == "fr":
            if word.endswith(("ieme", "iemes")):
                stem = word[:word.rindex("ieme")]
                for base in (stem, stem + "e", {"cinqu": "cinq", "neuv": "neuf"}.get(stem)):
                    if base in numbers:
                        return base, True
            return None
        singular = word[:-1] if word.endswith("s") and word != "seconds" else word
        for w in (word, singular):
            if w in lang.ordinals:
                return lang.ordinals[w], True
            if w.endswith("ieth") and w[:-4] + "y" in lang.tens:
                return w[:-4] + "y", True
            if w.endswith("th") and w[:-2] in numbers:
                return w[:-2], True
        return None

    # Cardinals in words: (value, end), the parse ending after its last item.

    def below_20(self, i: int) -> tuple[int, int] | None:
        units = self.language.units
        if self.base(i) == "dix" and not self.ordinal(i) and self.base(i + 1) in ("sept", "huit", "neuf"):
            return 10 + units[self.base(i + 1)], i + 2
        if self.base(i) in units:
            return units[self.base(i)], i + 1
        return None

    def below_100(self, i: int) -> tuple[int, int] | None:
        word, tens = self.base(i), self.language.tens
        if self.lang == "fr" and word == "quatre" and not self.ordinal(i) and (
            self.base(i + 1) in ("vingt", "vingts")
        ):
            value, j, most = 80, i + 2, 19
        elif word in tens:
            value, j, most = tens[word], i + 1, 19 if word == "soixante" else 9
        else:
            return self.below_20(i)
        if self.ordinal(j - 1):
            return value, j
        # "vingt et un", "soixante et onze"
        k = j + 1 if self.word(j) == "et" and self.base(j + 1) in ("un", "une", "onze") else j
        rest = self.below_20(k) or self.written(k, most + 1)
        if rest and 0 < rest[0] <= most and (k == j or rest[0] in (1, 11)):
            return value + rest[0], rest[1]
        return value, j

    def _plus(
        self, value: int, j: int, part, scale: frozenset[str], limit: int
    ) -> tuple[int, int]:
        """``value`` plus the number ``part`` reads at ``j`` (after "and" in English,
        unless that number is followed by the same ``scale``: "one hundred and two
        hundred" is two numbers)."""
        if self.ordinal(j - 1):
            return value, j
        k = j + 1 if self.lang == "en" and self.word(j) == "and" else j
        rest = part(k) or self.written(k, limit)
        if rest and not (k > j and self.base(rest[1]) in scale):
            return value + rest[0], rest[1]
        return value, j

    def below_1000(self, i: int) -> tuple[int, int] | None:
        hundred = self.language.hundred
        if self.lang == "fr" and self.base(i) in hundred:  # cent
            value, j = 100, i + 1
        elif self.lang == "en" and self.word(i) in ("a", "an") and self.base(i + 1) in hundred:
            value, j = 100, i + 2
        else:
            count = self.below_100(i)
            # "deux cents", "dix-neuf cent" (French years), "one hundred"
            if not self.multiplies(count, hundred) or not (
                (2 if self.lang == "fr" else 1) <= count[0] <= 99
            ):
                return count
            value, j = count[0] * 100, count[1] + 1
        return self._plus(value, j, self.below_100, hundred, 100)

    def below_million(self, i: int) -> tuple[int, int] | None:
        thousand = self.language.thousand
        if self.lang == "fr" and self.base(i) in thousand:  # mille
            value, j = 1000, i + 1
            one = self.base(j + 1) in ("un", "une") and not self.ordinal(j + 1)
            if self.word(j) == "et" and one:
                return 1001, j + 2  # « mille et une nuits »
        elif self.lang == "en" and self.word(i) in ("a", "an") and self.base(i + 1) in thousand:
            value, j = 1000, i + 2
        else:
            count = self.below_1000(i)
            if not self.multiplies(count, thousand) or count[0] < (2 if self.lang == "fr" else 1):
                return count
            value, j = count[0] * 1000, count[1] + 1
        return self._plus(value, j, self.below_1000, thousand, 1000)

    def cardinal(self, i: int) -> tuple[int, int] | None:
        """The number whose words start at ``i``: "deux millions cinq cent mille"."""
        total, j = 0, i
        for scale in sorted(set(self.language.scales.values()), reverse=True):
            names = {w for w, v in self.language.scales.items() if v == scale}
            if self.lang == "en" and self.word(j) in ("a", "an") and self.base(j + 1) in names:
                count = (1, j + 1)
            else:
                count = self.below_1000(j)
            if self.multiplies(count, names):
                total, j = total + count[0] * scale, count[1] + 1
                if self.ordinal(j - 1):
                    return total, j
        if j > i:
            return self._plus(total, j, self.below_million, frozenset(self.language.scales), 10**6)
        return self.below_million(i)

    # Numbers: cardinals with a decimal part or a scale, fractions, ordinals.

    def scale(self, j: int) -> int | None:
        """The multiplier a scale word at ``j`` gives a number: "2,5 millions"."""
        if self.ordinal(j):
            return None
        word = self.base(j)
        if word in self.language.thousand:
            return 1000
        return self.language.scales.get(word)

    def number(self, i: int) -> tuple[Decimal, int, bool] | None:
        """The number starting at ``i``: (value, end, whether it is an ordinal)."""
        item = self.items[i]
        if item.kind == "ordinal":
            return item.value, i + 1, True
        found = self.cardinal(i) if item.kind == "word" or self.bases[i] else None
        if item.kind == "digits" and not (found and found[1] > i + 1):
            value, end, scalable = item.value, i + 1, True
            # Thousands with the rest written apart: "2000 20" (deux mille vingt),
            # "2000 20 et 1".
            if value % 1000 == 0 and 1000 < value < 10**6 and self.items[end:end + 1] and (
                self.items[end].kind == "digits"
            ) and (rest := self.below_1000(end) or self.written(end, 1000)) and 0 < rest[0] < 1000:
                value, end = value + rest[0], rest[1]
        else:  # words, or digits written apart: "20 et 1", "4 20 10"
            if found is None:
                return None
            value, end, scalable = Decimal(found[0]), found[1], False
            if self.ordinal(end - 1):
                return value, end, True
        if value == value.to_integral_value() and self.word(end) == self.language.point:
            digits, k = "", end + 1
            while (part := self.decimal_part(k)) is not None:
                digits, k = digits + part[0], part[1]
            if digits:
                value, end, scalable = Decimal(f"{int(value)}.{digits}"), k, True
        if scalable and value < 1000 and (scale := self.scale(end)):
            value, end = _plain(value * scale), end + 1
        return value, end, False

    def decimal_part(self, k: int) -> tuple[str, int] | None:
        """Digits of a decimal part at ``k``: a cardinal said as one number ("quarante-
        cinq": "45") or a digit ("quatre", "cinq"), or digits ("45", "4 20 10")."""
        found = self.below_1000(k) if k < len(self.items) else None
        if k < len(self.items) and self.items[k].kind == "digits" and not (found and found[1] > k + 1):
            value = self.items[k].value
            return (str(value), k + 1) if value == value.to_integral_value() else None
        if found and not self.ordinal(found[1] - 1):
            return str(found[0]), found[1]
        return None

    def denominator(self, j: int) -> tuple[int, int] | None:
        """The denominator of a fraction whose numerator ends at ``j``: "tiers",
        "sixièmes", "5e", "halves"."""
        if self.word(j) in self.language.denominators:
            return self.language.denominators[self.word(j)], j + 1
        found = self.number(j) if j < len(self.items) else None
        if found and found[2] and found[0] >= self.language.least_denominator:
            return int(found[0]), found[1]
        return None

    def read(self) -> list[Token]:
        out: list[Token] = []
        over = self.language.symbols["/"]
        i = number_end = 0
        while i < len(self.items):
            item = self.items[i]
            if item.kind == "break":
                i += 1
                continue
            if item.kind == "token":
                out.append(item.token)
                i += 1
                continue
            found = self.number(i)
            if found is None and self.lang == "en" and self.word(i) in ("a", "an"):
                found = (Decimal(1), i + 1, False) if self.denominator(i + 1) else None
            if found is None:  # "10 x", "2x3", "20 h", "5 m": a times sign, a unit
                unit = i == number_end > 0 and item.word in _UNITS
                out.append(Token("word", item.word, variable=item.variable and not unit))
                i += 1
                continue
            value, end, ordinal = found
            fraction = None if ordinal or value != int(value) else self.denominator(end)
            if fraction:  # trois quarts, 3/4: 3 sur 4
                out += [_num(value), _word(over), _num(fraction[0])]
                end = fraction[1]
            else:
                out.append(_num(value))
            i = number_end = end
        return out


# --- other languages, and letters said -------------------------------------------------


def _digits_and_words(text: str) -> list[Token]:
    """Words, and digits as numbers: the reading of a language without number words."""
    text = _fold(unicodedata.normalize("NFKC", text)).lower()
    return [
        _num(part) if part.isdigit() else _word(part)
        for part in re.findall(r"[0-9]+|[^\W\d_]+", text)
    ]


def _letters(token: Token, lang: str) -> int:
    """How many letters a token is said with."""
    if token.kind == "word":
        return len(token.word)
    if lang not in _SPELLERS:
        return len(f"{abs(token.value):f}") if token.kind == "num" else 1
    if token.kind == "minus":
        return len(_LANGUAGES[lang].minus)
    if token.kind == "power":
        return len(_LANGUAGES[lang].symbols["^"])
    whole, _, part = f"{abs(token.value.normalize()):f}".partition(".")
    said = number_words(int(whole), lang) if int(whole) <= _LIMIT else whole
    if part:
        said += " " + _LANGUAGES[lang].point + " " + " ".join(number_words(int(d), lang) for d in part)
    return sum(c.isalpha() for c in said)


# --- numbers in words, 0 to 999 999 999 (the speaking rate's letters) --------------------

_FR_UNITS = (
    "zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize "
    "quatorze quinze seize"
).split()
_FR_TENS = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}
_LIMIT = 999_999_999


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
