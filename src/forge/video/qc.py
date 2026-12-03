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
   word said as a letter is a variable ("n" in "prenons n observations", "x" in "l'x",
   but not the "l" of "l'", the "y" of "il y a", nor "a" outside a maths context), and
   so are a letter name that is no word ("ène"), a Greek letter and a variable's marks
   ("barre", "prime" for "'").

A clip passes when the numbers, minus and power signs of both texts are the same, in
order (so "sigma au carré" is not "σ2", nor "dix puissance moins trois" "10 - 3"), its
variables are heard, each in its place, and the word error rate over all tokens is
within bounds (see ``check_clip``). Other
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
    the 100 of "pour cent" shows as "%"; on a word, ``unit`` marks a letter that is a
    unit after a number ("5 m") or the times sign x ("10 x"). ``variable`` marks a word
    that ``check_clip`` must hear in its place: one letter said as a letter, a maths
    variable ("n" in "prenons n observations", "ène"), a Greek letter, a unit letter.
    ``optional`` marks a word that may go unheard: the « à » of « égal à x », which
    sounds as « égale a x »."""

    kind: Literal["word", "num", "minus", "power"]
    word: str = ""
    value: Decimal | None = None
    places: int = 0
    unit: str = field(default="", compare=False)
    variable: bool = field(default=False, compare=False)
    optional: bool = field(default=False, compare=False)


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
    return _marked(_Reader(_canonical(items, lang), lang).read(), _LANGUAGES[lang])


def _marked(found: list[Token], language: _Language) -> list[Token]:
    """``found`` with the marks of a variable part of it (the bar of "x barre", the
    prime of "f'"), and an index word between two variables optional ("x indice i" is
    also said "x i")."""
    out = list(found)
    for k, token in enumerate(out):
        if token.kind != "word" or not k or not out[k - 1].variable:
            continue
        if token.word in language.marks:
            out[k] = replace(token, variable=True)
        elif token.word in _INDEX_WORDS and k + 1 < len(out) and out[k + 1].variable:
            out[k] = replace(token, optional=True)
    return out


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
    opposites: Sequence[Sequence[str]] = (),
) -> tuple[float, str | None]:
    """Check a clip; return its WER and why it fails (None when it passes).

    ``expected`` holds the texts the clip may be heard as: the written sentence and the
    spoken form its pronunciation rules give; the closest one counts. A clip fails when
    its numbers, minus and power signs differ from that text's, in value or in order (whatever
    the WER), when its WER is above ``max_wer``, when a sentence of at most three tokens
    is not heard exactly, or when its speaking ``rate`` is outside 0.5x-1.8x
    ``median_rate`` (a ``median_rate`` of 0, with no clip measured, skips that rule).

    Its variables, the letters said as letters and the Greek letters
    (``Token.variable``), must be heard too, each in its place, as that letter or its
    name: "prenons n observations" heard "prenons l'observation" fails. The heard text
    is aligned to the expected one as the WER aligns them (``_align``): a heard word that
    sounds like a letter's name ("cas" for k, "dé" for d, a lone letter) stands for an
    expected variable only where that variable is, and not when the same word is said
    there ("dans ce cas k vaut 3" heard "dans ce cas vaut 3" fails); such a word counts
    as said in the WER too. Any other heard variable must be an expected variable at
    its place ("l x" for "l'x" fails). A mark is part of its variable ("x barre" is not
    "x"). Two letters heard glued ("bx", "xi") are the two letters when the expected
    text has them side by side ("b x", "x indice i"), and the other way round.

    A variable that a pronunciation entry rewrites ("thêta: téta") stays one in the
    spoken form: the words put in its place carry it, with its marks, and those words
    heard stand for it there. A unit after a number ("3 m") and the times sign x
    ("10 x") must be heard too, as the letter or as its word (« mètres », « fois »).

    ``spelt`` holds the letters the narration spells out (``spelt_letters``): in every
    text, the words that spell one of them, glued, spaced or dotted ("KNN", "K N N",
    "k.n.n.", the written "k-nn") or joined by « et », "and" or "&" ("K&N"), are one
    word.

    A word of the language's table of opposites (``_OPPOSITES``), or of the author's
    ``opposites`` groups, must not be heard as another word of its group, in its place
    or anywhere in the clip (« inférieur » heard « supérieur »); each negation (« pas »,
    « jamais », "not"...) must be heard as many times as it is written.
    """
    heard_tokens = _spelt(tokens(heard, lang), spelt)
    written = _spelt(tokens(expected[0], lang), spelt) if expected else []
    aliases: dict[str, set[str]] = {}
    forms = [written] + [
        _carried(written, _spelt(tokens(text, lang), spelt), lang, aliases) for text in expected[1:]
    ]
    ear = _Ear(lang, {word: frozenset(other) for word, other in aliases.items()})
    candidates = []
    for said in forms:
        said, got = _letter_pairs(said, heard_tokens), _letter_pairs(heard_tokens, said)
        edits, pairs = _align(said, got, ear)
        error = edits / len(said) if said else float(bool(got))
        slips = _slips(said, got, pairs, ear)
        candidates.append((
            (_numbers(said) != _numbers(got), bool(slips), error), said, got, edits, slips, pairs,
        ))
    (_, _, error), closest, got, edits, slips, pairs = min(candidates, key=lambda c: c[0])
    if _numbers(closest) != _numbers(got):
        return error, (
            f"numbers differ: expected {_show(_numbers(closest), lang)}, "
            f"heard {_show(_numbers(got), lang)}"
        )
    if slips:
        said, heard_as = ([t.word for t in side if t is not None] for side in zip(*slips))
        units = all(t.unit in _UNITS for pair in slips for t in pair if t is not None and t.variable)
        return error, (
            f"{'units' if units else 'variables'} differ: expected {', '.join(said) or 'none'}, "
            f"heard {', '.join(heard_as) or 'none'}"
        )
    groups = _opposite_groups(lang, tuple(tuple(group) for group in opposites))
    if (swap := _opposite(closest, got, pairs, lang, groups)) is not None:
        return error, f"opposite word: expected « {swap[0]} », heard « {swap[1]} »"
    if (negation := _negation(closest, got, pairs, lang)) is not None:
        word, said, heard_times = negation
        return error, f"negation differs: expected {said} « {word} », heard {heard_times}"
    if len(closest) <= 3 and edits:
        return error, "a sentence of at most 3 words must be heard exactly"
    if error > max_wer:
        return error, f"word error rate {error:.2f} > {max_wer}"
    if median_rate > 0 and not 0.5 * median_rate <= rate <= 1.8 * median_rate:
        return error, f"speaking rate {rate / median_rate:.2f}x the median (0.5x-1.8x allowed)"
    return error, None


# --- opposites and negations --------------------------------------------------

# Words that turn a sentence round when heard as one another. Each group lists words,
# each word its forms ("|"), a form may be a phrase. Some swaps fail on the numbers
# already: « premier » and "first" are the number 1, "negative" a minus sign. A video
# adds its own groups (``VideoSpec.opposites``).
_OPPOSITES: dict[str, tuple[tuple[str, ...], ...]] = {
    "fr": (
        ("inférieur|inférieure|inférieurs|inférieures",
         "supérieur|supérieure|supérieurs|supérieures"),
        ("plus petit|plus petite|plus petits|plus petites",
         "plus grand|plus grande|plus grands|plus grandes"),
        ("au moins", "au plus"),
        ("minimum|minimums|minima", "maximum|maximums|maxima"),
        ("minimal|minimale|minimaux|minimales", "maximal|maximale|maximaux|maximales"),
        ("minimise|minimiser|minimisent|minimisé|minimisée|minimisés|minimisées|minimisant"
         "|minimisation", "maximise|maximiser|maximisent|maximisé|maximisée|maximisés"
         "|maximisées|maximisant|maximisation"),
        ("croissant|croissante|croissants|croissantes",
         "décroissant|décroissante|décroissants|décroissantes"),
        ("croît|croître|croissent", "décroît|décroître|décroissent"),
        ("augmente|augmenter|augmentent|augmenté|augmentée|augmentés|augmentées|augmentation"
         "|augmentations", "diminue|diminuer|diminuent|diminué|diminuée|diminués|diminuées"
         "|diminution|diminutions"),
        ("monte|monter|montent|monté|montée|montés|montées",
         "descend|descendre|descendent|descendu|descendue|descendus|descendues"),
        ("gauche|gauches", "droite|droites"),
        ("avant", "après"),
        ("dessus", "dessous"),
        ("sur", "fois"),
        ("divise|diviser|divisent|divisé|divisée|divisés|divisées|division|divisions",
         "multiplie|multiplier|multiplient|multiplié|multipliée|multipliés|multipliées"
         "|multiplication|multiplications"),
        ("positif|positive|positifs|positives", "négatif|négative|négatifs|négatives"),
        ("pair|paire|pairs|paires", "impair|impaire|impairs|impaires"),
        ("vrai|vraie|vrais|vraies", "faux|fausse|fausses"),
        ("ligne|lignes", "colonne|colonnes"),
    ),
    "en": (
        ("less", "greater"),
        ("smaller|smallest", "larger|largest"),
        ("at least", "at most"),
        ("minimum|minimums|minima", "maximum|maximums|maxima"),
        ("minimal", "maximal"),
        ("minimize|minimizes|minimized|minimizing|minimization|minimise|minimises|minimised"
         "|minimising|minimisation", "maximize|maximizes|maximized|maximizing|maximization"
         "|maximise|maximises|maximised|maximising|maximisation"),
        ("increasing|increase|increases|increased", "decreasing|decrease|decreases|decreased"),
        ("left", "right"),
        ("before", "after"),
        ("above", "below"),
        ("over", "times"),
        ("divided|divide|divides|division", "multiplied|multiply|multiplies|multiplication"),
        ("even", "odd"),
        ("true", "false"),
        ("row|rows", "column|columns"),
    ),
}
# Opposites only between two maths tokens ("n sur 2", "x times y"): elsewhere « sur »
# and "over" are prepositions, « fois » and "times" a number of times.
_MATHS_ONLY = {"fr": frozenset({"sur", "fois"}), "en": frozenset({"over", "times"})}
# Words that open a maths token on the right of « sur »: « sigma sur racine de n ».
_FUNCTIONS = frozenset({
    "racine", "log", "ln", "exp", "logarithme", "exponentielle", "sinus", "cosinus",
    "somme", "root", "sqrt", "square", "sum", "sin", "cos", "tan",
})
# The negations, each form counted as its word: they must be heard as often as written.
_NEGATIONS = {
    "fr": {
        "pas": "pas", "jamais": "jamais", "aucun": "aucun", "aucune": "aucun", "aucuns": "aucun",
        "aucunes": "aucun", "non": "non", "ni": "ni",
    },
    "en": {
        "not": "not", "cannot": "not", "no": "no", "never": "never", "neither": "neither",
        "nor": "nor",
    },
}
# Words before « pas » that make it the noun (« le pas », « à chaque pas »).
_STEP_BEFORE = frozenset({
    "le", "un", "du", "au", "ce", "cet", "chaque", "mon", "ton", "son", "notre", "votre",
    "leur", "petit", "grand", "gros", "meme", "quel", "premier", "dernier", "nouveau", "tel",
    "seul", "second", "deuxieme", "prochain",
})


def _surface(found: list[Token], lang: str) -> list[str | None]:
    """``found`` as the words a table of opposites names: a minus sign is « moins »
    ("au moins"), a number or a power none."""
    minus = "moins" if lang == "fr" else "minus"
    return [token.word if token.kind == "word" else minus if token.kind == "minus" else None
            for token in found]


@functools.lru_cache(maxsize=64)
def _opposite_groups(
    lang: str, extra: tuple[tuple[str, ...], ...]
) -> dict[str, list[tuple[tuple[str, ...], int, int, str]]]:
    """The table of opposites of ``lang`` and the ``extra`` groups of a video, indexed by
    a form's first word: (form, group, word, the word as the table writes it). A
    one-word form of ``extra`` also matches with a plural s."""
    index: dict[str, list[tuple[tuple[str, ...], int, int, str]]] = {}
    groups = [[word.split("|") for word in group] for group in _OPPOSITES.get(lang, ())]
    groups += [[[word] for word in group] for group in extra]
    for g, group in enumerate(groups):
        for w, forms in enumerate(group):
            for form in forms:
                words = _surface(tokens(form, lang), lang)
                if not words or None in words:
                    continue
                spellings = [tuple(words)]
                if g >= len(groups) - len(extra) and len(words) == 1 and words[0][-1] not in "sx":
                    spellings.append((words[0] + "s",))
                for spelling in spellings:
                    index.setdefault(spelling[0], []).append((spelling, g, w, forms[0]))
    return index


def _opposite_words(
    found: list[Token], lang: str, index: dict[str, list[tuple[tuple[str, ...], int, int, str]]]
) -> list[tuple[int, int, int, int, str]]:
    """The words of the table of opposites in ``found``: (start, end, group, word,
    shown), the longest form first; a maths-only word between two maths tokens only."""
    words = _surface(found, lang)

    def maths(k: int) -> bool:
        return 0 <= k < len(found) and (
            found[k].kind != "word" or found[k].variable or found[k].word in _FUNCTIONS
        )

    out, i = [], 0
    while i < len(found):
        best = None
        for form, g, w, shown in index.get(words[i] or "", ()):
            if tuple(words[i:i + len(form)]) != form or (best and len(best[0]) >= len(form)):
                continue
            if form[0] in _MATHS_ONLY.get(lang, ()) and not (maths(i - 1) and maths(i + 1)):
                continue
            best = (form, g, w, shown)
        if best is None:
            i += 1
            continue
        out.append((i, i + len(best[0]), best[1], best[2], best[3]))
        i += len(best[0])
    return out


def _opposite(
    said: list[Token], got: list[Token], pairs: list[Pair], lang: str,
    index: dict[str, list[tuple[tuple[str, ...], int, int, str]]],
) -> tuple[str, str] | None:
    """The expected word of a group of opposites and the other word of its group heard
    instead: in its place in the alignment, or anywhere (one word heard fewer times than
    written, another of its group more times); None when there is none."""
    expected, heard = _opposite_words(said, lang, index), _opposite_words(got, lang, index)
    at_said = {k: found for found in expected for k in range(found[0], found[1])}
    at_got = {k: found for found in heard for k in range(found[0], found[1])}
    for i, j in pairs:
        one, other = at_said.get(i), at_got.get(j)
        if one and other and one[2] == other[2] and one[3] != other[3]:
            return one[4], other[4]
    counts: dict[tuple[int, int], int] = {}
    shown: dict[tuple[int, int], str] = {}
    for found, sign in ((expected, 1), (heard, -1)):
        for _, _, g, w, word in found:
            counts[g, w] = counts.get((g, w), 0) + sign
            shown[g, w] = word
    for (g, w), count in counts.items():
        if count > 0:
            for (h, v), other in counts.items():
                if h == g and other < 0:
                    return shown[g, w], shown[h, v]
    return None


def _negation(
    said: list[Token], got: list[Token], pairs: list[Pair], lang: str
) -> tuple[str, int, int] | None:
    """A negation heard a number of times other than written: (it, written, heard);
    None when each is heard as often. « ne » alone counts for nothing, and « pas » the
    noun (« le pas », « un pas de gradient ») is no negation: a heard « pas » in the place
    of a written one is what that one is."""
    steps = {i for i in range(len(said)) if _is_step(said, i)}
    heard_steps = {j for j in range(len(got)) if _is_step(got, j)}
    for i, j in pairs:
        if i is not None and j is not None and said[i].word == got[j].word == "pas":
            heard_steps.discard(j)
            if i in steps:
                heard_steps.add(j)
    written, heard = _negations(said, lang, steps), _negations(got, lang, heard_steps)
    for word in {**written, **heard}:
        if written.get(word, 0) != heard.get(word, 0):
            return word, written.get(word, 0), heard.get(word, 0)
    return None


def _negations(found: list[Token], lang: str, steps: set[int]) -> dict[str, int]:
    table, counts = _NEGATIONS.get(lang, {}), {}
    for k, token in enumerate(found):
        if token.kind != "word" or k in steps:
            continue
        word = token.word
        if lang == "en" and word == "t" and not token.variable and k and (
            found[k - 1].kind == "word" and found[k - 1].word.endswith("n")
        ):
            word = "not"  # "don't", "isn't": lexed "don t"
        if word in table:
            counts[table[word]] = counts.get(table[word], 0) + 1
    return counts


def _is_step(found: list[Token], k: int) -> bool:
    """Whether the « pas » at ``k`` is the noun: after a determiner (« le pas », « à
    chaque pas »), in « pas à pas », or before « de » with no « ne » just before it (« pas
    de gradient », not « il n'y a pas de »)."""
    def word(j: int) -> str:
        return found[j].word if 0 <= j < len(found) and found[j].kind == "word" else ""

    if word(k) != "pas":
        return False
    grave = ("a", _GRAVE_A)
    return (
        word(k - 1) in _STEP_BEFORE
        or (word(k + 1) in grave and word(k + 2) == "pas")
        or (word(k - 1) in grave and word(k - 2) == "pas")
        or (word(k + 1) in ("de", "d") and not any(word(j) in ("ne", "n") for j in range(k - 3, k)))
    )


_CUE_WORD = re.compile(r"\w+(?:[-\u2011.,]\w+)*")


def written_words(text: str) -> list[tuple[str, int]]:
    """The words of ``text`` that a cue can name, each with its offset in ``text``:
    letters and digits, with a hyphen, a point or a comma inside a word kept
    (« est-à-dire », « 0,25 »); an apostrophe parts them (« l'erreur » is « l » and
    « erreur »)."""
    return [(m.group(), m.start()) for m in _CUE_WORD.finditer(text)]


def word_times(
    text: str, heard: Sequence[tuple[str, float]], lang: str, duration: float
) -> list[tuple[str, float, bool]]:
    """When each word of ``text`` (``written_words``) starts in its clip, from ``heard``
    (the transcriber's words with their starts), and whether that time is estimated.

    The words are read into tokens one by one and aligned as ``check_clip`` aligns a
    clip's transcript (``_align``, without the
    pronunciation's aliases): a written word takes the start of the heard word
    its first aligned token is aligned to. A word with nothing aligned (unheard, or
    heard too differently) is placed by its offset in ``text``, between the words
    around it that are timed, or the clip's start and end (``duration``).
    """
    words = written_words(text)

    def read(found: Sequence[str]) -> tuple[list[Token], list[int]]:
        out, owner = [], []
        for k, word in enumerate(found):
            for token in tokens(word, lang):
                out.append(token)
                owner.append(k)
        return out, owner

    said, said_owner = read([w for w, _ in words])
    got, got_owner = read([w for w, _ in heard])
    timed: dict[int, float] = {}
    for i, j in _align(said, got, _Ear(lang))[1]:
        if i is not None and j is not None:
            timed.setdefault(said_owner[i], float(heard[got_owner[j]][1]))
    out = []
    for k, (word, offset) in enumerate(words):
        if k in timed:
            out.append((word, round(timed[k], 3), False))
            continue
        before = max(((words[i][1], t) for i, t in timed.items() if i < k), default=(0, 0.0))
        after = min(((words[i][1], t) for i, t in timed.items() if i > k),
                    default=(len(text), duration))
        span = after[0] - before[0]
        share = (offset - before[0]) / span if span > 0 else 0.0
        time = before[1] + share * max(after[1] - before[1], 0.0)
        out.append((word, round(time, 3), True))
    return out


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
    """``found`` with each run of words that spells one of ``spelt`` made one word, a
    variable: a spelt term must be heard in its place. The letters may be glued, spaced
    or dotted ("KNN", "K N N", "k.n.n."), or joined by « et », "and" or "&", which may
    then stand for a letter said twice ("K&N" for k-n-n)."""
    if not spelt:
        return found
    out: list[Token] = []
    i = 0
    while i < len(found):
        for letters in spelt:
            joined, joins, j, end = "", 0, i, 0
            while j < len(found) and found[j].kind == "word" and len(joined) < len(letters):
                if joined and found[j].word in _SPELT_JOINS:
                    joins += 1
                else:
                    joined += found[j].word
                j += 1
                if joined == letters or (joins and joined == _undoubled(letters)):
                    end = j
                    if joined == letters:
                        break
            if end:
                out.append(Token("word", letters, variable=True))
                i = end
                break
        else:
            out.append(found[i])
            i += 1
    return out


_SPELT_JOINS = frozenset({"et", "and"})


def _undoubled(letters: str) -> str:
    """``letters`` with a letter said twice in a row said once: "knn" is "kn"."""
    return re.sub(r"(.)\1+", r"\1", letters)


def _numbers(found: list[Token]) -> list[Token]:
    return [token for token in found if token.kind != "word"]


Pair = tuple[int | None, int | None]


def _align(expected: list[Token], heard: list[Token], ear: _Ear) -> tuple[int, list[Pair]]:
    """The edits from ``expected`` to ``heard`` and the alignment that has that few, as
    ``wer`` counts them, but for two things: a heard word that stands for an expected
    variable (``_Ear.stands_for``) in its place is no edit, and an ``optional`` word may be
    missing. Among the fewest edits, the alignment with the fewest such stand-ins wins,
    so a word is aligned to the same word when it can be. The pairs are (i, j) for
    ``expected[i]`` aligned to ``heard[j]``, (i, None) for an expected token not heard,
    (None, j) for a heard token not expected, in order."""
    n, m = len(expected), len(heard)
    cost = [[(0, 0)] * (m + 1) for _ in range(n + 1)]  # (edits, stand-ins)
    for i in range(1, n + 1):
        cost[i][0] = (cost[i - 1][0][0] + (not expected[i - 1].optional), 0)
    for j in range(1, m + 1):
        cost[0][j] = (cost[0][j - 1][0] + (not heard[j - 1].optional), 0)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            cost[i][j] = min(
                _plus(cost[i - 1][j - 1], ear.match(expected[i - 1], heard[j - 1])),
                _plus(cost[i - 1][j], (not expected[i - 1].optional, 0)),
                _plus(cost[i][j - 1], (not heard[j - 1].optional, 0)),
            )
    pairs: list[Pair] = []
    i, j = n, m
    while i or j:
        diagonal = i and j and _plus(cost[i - 1][j - 1], ear.match(expected[i - 1], heard[j - 1]))
        if diagonal and cost[i][j] == diagonal:
            i, j = i - 1, j - 1
            pairs.append((i, j))
        elif i and cost[i][j] == _plus(cost[i - 1][j], (not expected[i - 1].optional, 0)):
            i -= 1
            pairs.append((i, None))
        else:
            j -= 1
            pairs.append((None, j))
    return cost[n][m][0], pairs[::-1]


def _plus(a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int]:
    return a[0] + b[0], a[1] + b[1]


@dataclass(frozen=True)
class _Ear:
    """How one check hears a word in the place of an expected variable."""

    lang: str
    # Expected word -> heard words that say it in its place: the spoken form a
    # pronunciation entry gives a variable ("teta" for "theta") and the other way round.
    aliases: dict[str, frozenset[str]] = field(default_factory=dict)

    def match(self, expected: Token, heard: Token) -> tuple[int, int]:
        """The cost of ``heard`` in the place of ``expected``: (edits, stand-ins)."""
        if expected == heard:
            return 0, 0
        said = self.stands_for(expected, heard) or (heard.variable and self.same(expected, heard))
        return (0, 1) if said else (1, 0)

    def stands_for(self, expected: Token, heard: Token) -> bool:
        """Whether ``heard`` may be the expected variable said, in its place: a word, no
        variable, that may be that letter (``_maybe_letter``: "cas" for k, "haine" for n,
        the "l" of "l'"), a spelling of that Greek letter ("téta", "fi", "psy"), the word
        of that unit ("mètres" for the m of "5 m"), or an alias."""
        if not expected.variable or heard.kind != "word":
            return False
        if heard.word in self.aliases.get(expected.word, ()):
            return True
        if heard.variable:
            return False
        if expected.unit:
            return heard.word in _UNIT_WORDS.get(self.lang, {}).get(expected.word, ())
        if expected.word in _GREEK_NAMES:
            return heard.word in _GREEK_SOUNDS.get(self.lang, {}).get(expected.word, ()) or (
                heard.word == expected.word + "s"
            )
        return _maybe_letter(heard, self.lang) == expected.word

    def same(self, expected: Token, heard: Token) -> bool:
        """Whether a heard variable is the expected one: itself, an alias, or the letter
        of a unit said in words ("5 m" heard for "5 mètres")."""
        return heard == expected or heard.word in self.aliases.get(expected.word, ()) or (
            bool(heard.unit) and expected.word in _UNIT_WORDS.get(self.lang, {}).get(heard.word, ())
        )


def _slips(
    expected: list[Token], heard: list[Token], pairs: list[Pair], ear: _Ear,
) -> list[tuple[Token | None, Token | None]]:
    """The places of the alignment ``pairs`` where a variable is not heard as said: an
    expected variable not heard there, as itself or as a word that stands for it, or a
    heard variable that is not the expected variable there."""
    slips = []
    for i, j in pairs:
        said = expected[i] if i is not None else None
        got = heard[j] if j is not None else None
        if said is not None and said.variable and (
            got is None or (got != said and not ear.stands_for(said, got))
        ):
            slips.append((said, got))
        elif got is not None and got.variable and not (
            said is not None and (said.variable or got.unit) and ear.same(said, got)
        ):
            # a lone letter heard where the narration has the same letter as a word is
            # that word ("l ordre" for "l'ordre"), unless a variable follows it ("l x");
            # « égale a x » heard for « égal à x » is the same sound
            follows = j + 1 < len(heard) and heard[j + 1].variable
            if got != said or (follows and not said.optional):
                slips.append((said, got))
    return slips


def _carried(
    written: list[Token], spoken: list[Token], lang: str, aliases: dict[str, set[str]],
) -> list[Token]:
    """``spoken``, the tokens of a sentence's spoken form, with the variables of the
    written sentence carried onto the words a pronunciation entry puts in their place
    ("thêta: téta": the "teta" of the spoken form is the variable theta there, its marks
    with it), so that both forms ask for the variable in its place. Each such pair of
    words is recorded in ``aliases``, both ways: the one heard for the other counts."""
    _, pairs = _align(written, spoken, _Ear(lang))
    out = list(spoken)
    k = 0
    while k < len(pairs):
        if _kept(pairs[k], written, spoken):
            k += 1
            continue
        end = k
        while end < len(pairs) and not _kept(pairs[end], written, spoken):
            end += 1
        said = [written[i] for i, _ in pairs[k:end] if i is not None]
        put = [j for _, j in pairs[k:end] if j is not None and spoken[j].kind == "word"]
        if any(token.variable for token in said):
            for j in put:
                out[j] = replace(out[j], variable=True)
            if len(said) == len(put):
                for token, j in zip(said, put):
                    aliases.setdefault(token.word, set()).add(spoken[j].word)
                    aliases.setdefault(spoken[j].word, set()).add(token.word)
        k = end
    language = _LANGUAGES.get(lang)
    return _marked(out, language) if language else out


def _kept(pair: Pair, written: list[Token], spoken: list[Token]) -> bool:
    i, j = pair
    return i is not None and j is not None and written[i] == spoken[j]


def _letter_pairs(found: list[Token], other: list[Token]) -> list[Token]:
    """``found`` with each word that ``other`` says as variables side by side, two with
    an index word between them, cut in those letters: "bx" against "b x", "xi" against
    "x indice i", "IID" against "i.i.d."."""
    def letter(token: Token) -> bool:
        return token.variable and len(token.word) == 1

    pairs: dict[str, list[Token]] = {}
    for k, token in enumerate(other):
        if not letter(token):
            continue
        end = k + 1
        while end < len(other) and letter(other[end]):
            end += 1
            if end - k > 2:
                pairs.setdefault("".join(t.word for t in other[k:end]), other[k:end])
        for gap in (1, 2):
            if k + gap >= len(other):
                break
            last = other[k + gap]
            between = other[k + 1:k + gap]
            index = all(t.word in _INDEX_WORDS for t in between)
            if last.variable and len(last.word) == 1 and index:
                pairs.setdefault(token.word + last.word, [token, *between, last])
    if not pairs:
        return found
    out: list[Token] = []
    for token in found:
        if token.kind == "word" and token.word in pairs:
            out += pairs[token.word]
        else:
            out.append(token)
    return out


_INDEX_WORDS = frozenset({"indice", "sub", "index"})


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
    # One-letter words that are a variable only in a maths context (``_in_maths``): the
    # verb "a", the article "a", the pronoun "I", the constant e. An elided letter ("l'",
    # "n'"), « à » and an English "'s" are never one.
    words: frozenset[str]
    # The contexts that make one of those ``words`` a variable: the word, or two words,
    # just before it ("soit a", "on note a", "for i"), just after it ("a fois", "a au
    # carré", "i equals"); a noun before it ("le coefficient a", ``weak_after``) unless
    # the word after it is one that follows the verb (``verb_next``, or a past
    # participle: "le coefficient a été estimé", "la variable a une loi") and not one of
    # a formula (``weak_next``); the words that join two variables ("a et b") and the
    # operators said in words ("a x plus b").
    maths_after: dict[str, frozenset[str | tuple[str, str]]]
    maths_before: dict[str, frozenset[str | tuple[str, str]]]
    weak_after: dict[str, frozenset[str]]
    weak_next: frozenset[str]
    verb_next: frozenset[str]
    joins: frozenset[str]
    operators: frozenset[str]
    # Words before a verb "a" ("il a x", "on a n"), which keep it a word.
    subjects: frozenset[str]
    # Verbs after which a "y" is the pronoun, not the variable: « son erreur y paraît ».
    y_verbs: frozenset[str]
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
    def names(self) -> frozenset[tuple[str, ...]]:
        """The ``readings`` that are letter names."""
        return frozenset(self.readings.keys() - self.phrases.keys())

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
        "&": "et",
    },
    range="a",
    bar="barre",
    hat="chapeau",
    marks=frozenset({"barre", "chapeau", "tilde", "prime", "etoile"}),
    same={
        "inferieure": "inferieur", "inferieurs": "inferieur", "inferieures": "inferieur",
        "superieure": "superieur", "superieurs": "superieur", "superieures": "superieur",
        "egale": "egal", "egales": "egal", "egaux": "egal", "vaut": "egal", "chi": "khi",
        "ksi": "xi", "bar": "barre",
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
        "ce", "de", "eu", "el", "elle", "em", "en", "er", "ere", "erre", "es", "ix", "qu", "te",
    }),
    words=frozenset({"a", "e"}),
    maths_after={"a": frozenset({
        "soit", "notons", "posons", "appelons", ("on", "note"), ("on", "pose"),
        ("on", "appelle"), "egal", "egale", "egales", "vaut", "=", "_", ("somme", "sur"),
        ("sommes", "sur"), ("produit", "sur"),
    })},
    maths_before={"a": frozenset({
        "fois", "barre", "chapeau", "tilde", "prime", "etoile", "=", "egal", "egale", "vaut",
        "indice", "_", "carre", "cube", "puissance", ("au", "carre"), ("au", "cube"),
    })},
    weak_after={"a": frozenset({
        "coefficient", "coefficients", "parametre", "parametres", "constante", "constantes",
        "variable", "variables", "pente", "reel",
    })},
    weak_next=frozenset({
        "est", "vaut", "egal", "egale", "=", "et", "ou", "sont", "devient", "tend", "reste",
        "varie", "chapeau", "barre", "prime", "etoile", "tilde", "indice", "au", "puissance",
        "fois", "plus", "moins", "sur",
    }),
    verb_next=frozenset({
        "un", "une", "des", "le", "la", "les", "l", "du", "de", "d", "ce", "cette", "ces",
        "son", "sa", "ses", "leur", "leurs", "plusieurs", "beaucoup", "peu", "toujours",
        "deja", "bien", "mal", "donc", "alors", "ainsi", "aussi", "souvent", "jamais",
        "encore", "pas", "lieu", "besoin", "tendance", "raison", "tort", "droit",
    }),
    joins=frozenset({"et", "ou"}),
    operators=frozenset({"plus", "moins", "fois", "sur", "egal", "egale"}),
    subjects=frozenset({"il", "elle", "on", "qui", "y", "ca", "cela", "ceci", "ce", "tout"}),
    y_verbs=frozenset({
        "parait", "paraissent", "apparait", "apparaissent", "figure", "figurent", "intervient",
        "interviennent", "joue", "jouent", "reste", "restent", "trouve", "trouvent", "retrouve",
        "retrouvent", "voit", "voient", "va", "vont", "vient", "viennent", "arrive", "arrivent",
        "entre", "entrent", "contribue", "contribuent", "mene", "menent", "pense", "pensent",
        "ajoute", "ajoutent", "gagne", "gagnent", "perd", "perdent", "tient", "tiennent",
    }),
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
        "&": "and",
    },
    range="to",
    bar="bar",
    hat="hat",
    marks=frozenset({"bar", "hat", "tilde", "prime", "star"}),
    same={"ksi": "xi", "khi": "chi"},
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
    maths_after={
        "a": frozenset({  # "the variable a": an article never follows these nouns
            "let", "equals", "=", "_", ("denote", "by"), ("denoted", "by"), ("sum", "over"),
            ("product", "over"), "coefficient", "constant", "parameter", "variable", "slope",
        }),
        "i": frozenset({
            "let", "for", "each", "over", "index", "sub", "row", "column", "x", "y", "z", "_",
            ("denote", "by"), "variable", "parameter", "coefficient", "constant",
        }),
    },
    maths_before={  # not "a plus", "a bar", "a prime", "a star": prose
        "a": frozenset({"is", "equals", "=", "sub", "_"}),
        "i": frozenset({"equals", "=", "from", "th", "is", "goes", "runs", "_"}),
    },
    weak_after={},
    weak_next=frozenset(),
    verb_next=frozenset(),
    joins=frozenset({"and", "or"}),
    operators=frozenset({"plus", "minus", "times", "over", "equals"}),
    subjects=frozenset(),
    y_verbs=frozenset(),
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
# How a transcriber spells a Greek letter it hears, accents folded: counted as that
# letter only where the sentence has it, never as a free alias (see ``_Ear``).
_GREEK_SOUNDS: dict[str, dict[str, frozenset[str]]] = {
    "fr": {
        "theta": frozenset({"teta", "tetha"}), "rho": frozenset({"ro"}), "phi": frozenset({"fi"}),
        "psi": frozenset({"psy"}), "khi": frozenset({"ki", "qui"}), "tau": frozenset({"to"}),
        "nu": frozenset({"nue", "new"}), "mu": frozenset({"mue"}), "xi": frozenset({"csi", "qsi"}),
        "lambda": frozenset({"lamda"}), "alpha": frozenset({"alfa"}), "gamma": frozenset({"gama"}),
        "epsilon": frozenset({"epsilone"}), "kappa": frozenset({"capa"}), "pi": frozenset({"pie"}),
    },
    "en": {
        "theta": frozenset({"teta", "tetha"}), "rho": frozenset({"ro", "row"}),
        "phi": frozenset({"fi", "fee"}), "psi": frozenset({"psy", "sigh"}),
        "chi": frozenset({"ki", "kai", "kye"}), "tau": frozenset({"to", "tow", "taw"}),
        "nu": frozenset({"new", "nue"}), "mu": frozenset({"mew", "mue"}),
        "xi": frozenset({"csi", "ksee"}), "lambda": frozenset({"lamda"}),
        "alpha": frozenset({"alfa"}), "gamma": frozenset({"gama"}), "pi": frozenset({"pie", "pye"}),
    },
}
# A unit letter after a number said in words: "5 m" heard "5 mètres", and back; the x
# of "10 x" or "2x3" is "fois" or "par".
_UNIT_WORDS: dict[str, dict[str, frozenset[str]]] = {
    "fr": {
        "x": frozenset({"fois", "par"}),
        "h": frozenset({"heure", "heures"}), "s": frozenset({"seconde", "secondes"}),
        "m": frozenset({"metre", "metres", "minute", "minutes"}),
        "g": frozenset({"gramme", "grammes"}), "l": frozenset({"litre", "litres"}),
    },
    "en": {
        "x": frozenset({"times", "by"}),
        "h": frozenset({"hour", "hours"}), "s": frozenset({"second", "seconds"}),
        "m": frozenset({"metre", "metres", "meter", "meters", "minute", "minutes"}),
        "g": frozenset({"gram", "grams", "gramme", "grammes"}),
        "l": frozenset({"litre", "litres", "liter", "liters"}),
    },
}


# --- 1. symbols ------------------------------------------------------------------------

_SPACES = str.maketrans(dict.fromkeys(
    "\u00a0\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f\u3000", " "
))
_SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
# Letters written as an index, "xᵢ": the letter, apart, as in "x i"
_INDICES = str.maketrans({
    c: f" {letter}" for c, letter in zip("ᵢⱼₖₙₜₘₚₛₓₐₗₕᵣᵤᵥₑₒ", "ijkntmpsxalhruveo")
})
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
    elided: bool = False  # an elision ("l'", "n'"), the "s" of an English "'s"


@dataclass(frozen=True)
class _Item:
    kind: Literal["word", "digits", "ordinal", "token", "break"]
    word: str = ""
    value: Decimal | None = None
    token: Token | None = None  # kind "token": a finished token (a minus, an exponent)
    variable: bool = False  # a word that is a letter said as a letter (``Token.variable``)
    # A written letter that may be a unit after a number: not an elision (the s' of
    # « H0 s'oppose »), nor the plural s of "the 1990s".
    unit: bool = False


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
    """``text`` cut into lexemes, case kept, accents folded (but « à » is kept apart from
    the letter a, as ``_GRAVE_A``), ``⁺`` and spaces dropped; apostrophes read
    (``_apostrophes``)."""
    text = _PLUS_MINUS.sub("±", text.translate(_SPACES).translate(_SUBSCRIPTS).translate(_INDICES))
    text = _fold(_A_GRAVE.sub(_GRAVE_A, text)).replace("⁺", "")
    language = _LANGUAGES[lang]
    text = re.sub(
        f"[{_BAR}{_HAT}]", lambda m: f" {language.hat if m.group() == _HAT else language.bar} ", text
    )
    found: list[_Lexeme] = []
    spaced = True
    for m in _LEXERS[lang].finditer(text):
        kind, raw = m.lastgroup, m.group()
        if kind == "space":
            if not raw.isspace():  # an apostrophe, read once its neighbours are known
                found.append(_Lexeme("apostrophe", raw, spaced))
            spaced = raw.isspace()  # what follows an apostrophe is glued to it, for now
            continue
        value = None
        if kind == "number":
            value = _digits_value(raw, lang)
        elif kind == "ordinal":
            value = Decimal(re.match(r"[0-9]+", raw).group())
        found.append(_Lexeme(kind, raw, spaced, value))
        spaced = False
    return _apostrophes(found, lang)


_A_GRAVE = re.compile(r"(?<![^\W\d_])[àÀ](?![^\W\d_])")
_GRAVE_A = "ª"  # « à » through folding and lexing: a word, never the variable a
_ELIDING = frozenset("cdjlmnst")  # French letters elided before a vowel: l', n', d', c'
_ELIDED_BEFORE = frozenset("aefhilmnorsuxyª1")  # « l'erreur », « d'un », « l'x », « d'n », « d'1 »
_CONTRACTIONS = frozenset({"s", "t", "d", "m", "ll", "re", "ve"})  # it's, don't, I'm


def _apostrophes(found: list[_Lexeme], lang: str) -> list[_Lexeme]:
    """The lexemes with their apostrophes read and dropped. An apostrophe glued after a
    word is a French elision when a word starting with a vowel or h, or a letter whose
    name does ("l'erreur", "n'est", "l'x", "d'n"), follows it glued: the elided word is
    marked ``elided`` (the letter after it is a variable as anywhere else). In English,
    "'s", "'t", "'m", "'d", "'ll", "'re" and "'ve" are contractions: those are marked.
    Otherwise an apostrophe after a letter is a prime ("f'(x)", "x'"): the word "prime",
    as said."""
    out: list[_Lexeme] = []
    for k, lexeme in enumerate(found):
        if lexeme.kind != "apostrophe":
            out.append(lexeme)
            continue
        prev = out[-1] if out and not lexeme.spaced else None
        nxt = found[k + 1] if k + 1 < len(found) and not found[k + 1].spaced else None
        if nxt is not None:  # an apostrophe parts words as a space does
            found[k + 1] = nxt = replace(nxt, spaced=True)
        prev_word = prev.text.lower() if prev is not None and prev.kind in ("word", "greek") else ""
        next_word = nxt.text.lower() if nxt is not None and nxt.kind == "word" else ""
        if nxt is not None and nxt.kind == "number":
            next_word = "1"  # « d'1 », as « d'un »
        if not next_word and lang == "fr" and prev_word in _ELIDING and k + 1 < len(found):
            following = found[k + 1]  # « l' erreur », an elision with a space
            if following.kind == "word" and following.text.lower()[0] in _ELIDED_BEFORE:
                next_word = following.text.lower()
        if lang == "fr" and next_word and (
            prev_word in _ELIDING or prev_word.endswith("qu") or len(prev_word) > 1
        ) and (next_word[0] in _ELIDED_BEFORE):
            if prev_word in _ELIDING or prev_word.endswith("qu"):
                out[-1] = replace(prev, elided=True)
        elif lang == "en" and prev_word and next_word in _CONTRACTIONS:
            found[k + 1] = replace(nxt, elided=True)
        elif len(prev_word) == 1 or prev_word in _GREEK_NAMES or (
            prev is not None and prev.kind == "greek"
        ):
            out.append(_Lexeme("word", "prime", True))
    return out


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
            lower = text.lower()
            roman = _roman(lexemes, k) if lang == "fr" else None
            ordinal = _letter_ordinal(lexemes, k) if lang == "fr" else None
            if roman:
                items.append(_Item("ordinal", value=Decimal(roman)))
            elif lower == _GRAVE_A:
                items.append(_Item("word", "a"))
            elif ordinal is not None:
                items += ordinal
            elif (split := _glued(lower, language)) is not None:
                items += split
            elif (_INDEXED.fullmatch(lower) and lower not in _GREEK_NAMES) or _product(lexemes, k, lang):
                # a letter and its index read apart (yt, y t), a product (a + bx); not "xi"
                items += [_Item("word", c, variable=c != "e") for c in lower]
            else:  # the s glued to a number in "the 1990s" is a plural
                plural = lang == "en" and lower == "s" and not lexeme.spaced and k > 0 and (
                    lexemes[k - 1].kind == "number"
                )
                items.append(_Item(
                    "word", lower, variable=not plural and _variable(lexemes, k, language),
                    unit=not (lexeme.elided or plural),
                ))
        elif kind == "greek":
            name = _GREEK.get(text.lower(), text.lower())
            name = "khi" if name == "chi" and lang == "fr" else name
            items.append(_Item("word", name, variable=True))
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
        elif text == "*" and _starred(lexemes, k):
            items.append(_Item("word", _STAR[lang]))
        else:
            items.append(_BREAK)
    return items


_INDEXED = re.compile("[xyz][ijknt]")  # a variable and its index: "yi", "xn"
_STAR = {"fr": "etoile", "en": "star"}


def _starred(lexemes: list[_Lexeme], k: int) -> bool:
    """Whether the "*" at ``k`` is the star of a letter ("t*", "θ*"): glued after it,
    with no operand glued after it."""
    before = lexemes[k - 1] if k and not lexemes[k].spaced else None
    after = lexemes[k + 1] if k + 1 < len(lexemes) and not lexemes[k + 1].spaced else None
    letter = before is not None and (
        before.kind == "greek" or (before.kind == "word" and (
            len(before.text) == 1 or before.text.lower() in _GREEK_NAMES
        ))
    )
    return letter and (after is None or after.kind not in ("word", "number", "greek"))


def _glued(word: str, language: _Language) -> list[_Item] | None:
    """A letter (or Greek name) and a mark written as one word, "xbar", « xbarre »,
    "yhat"; in English a letter's ordinal, "nth", "ith", "kth". None for any other
    word."""
    if language is _ENGLISH and (m := re.fullmatch("([ijkmnpqrt])th", word)):
        return [_Item("word", m.group(1), variable=True), _Item("word", "th")]
    if word in _NOT_GLUED:
        return None
    for mark in language.marks | {spelling for spelling, mark in language.same.items() if mark in language.marks}:
        head = word[:-len(mark)]
        if word.endswith(mark) and (len(head) == 1 or head in _GREEK_NAMES):
            return [_Item("word", head, variable=True), _Item("word", language.same.get(mark, mark))]
    return None


_NOT_GLUED = frozenset({"that", "what", "chat", "ghat"})  # words, not "t hat"
_SUFFIXES = frozenset({"eme", "emes", "ieme", "iemes"})
_ORDINAL_LETTER = re.compile("(en|ix|[a-z])(i?)emes?")  # nième, nème, énième, ième


def _letter_ordinal(lexemes: list[_Lexeme], k: int) -> list[_Item] | None:
    """A French ordinal of a letter, read as the letter (a variable) and the word
    "ieme" in any spelling: « n-ème », « n-ième », « ène-ième », « n ième », « n ème »,
    « nième », « nème », « énième », « ième » (i). None for any other word: "ème" alone
    is m."""
    lower = lexemes[k].text.lower()
    j, dashed = k - 1, False
    if j >= 0 and lexemes[j].kind == "dash" and not lexemes[k].spaced and not lexemes[j].spaced:
        j, dashed = j - 1, True
    before = lexemes[j].text.lower() if j >= 0 and lexemes[j].kind == "word" else ""
    after = lexemes[k + 1].text.lower() if k + 1 < len(lexemes) else ""
    letters = _LANGUAGES["fr"].letters
    if lower in _SUFFIXES and (
        (dashed and (len(before) == 1 or before in letters))
        # « n ième », « n ème », but not the m of a spelling: « i ème cé »
        or (len(before) == 1 and (lower.startswith("ieme") or (
            len(after) != 1 and after not in letters
        )))
    ):
        return [_Item("word", "ieme")]  # the letter before it is read already
    m = _ORDINAL_LETTER.fullmatch(lower)
    if m and (m.group(2) or m.group(1) in ("n", "k", "i")):
        letter = {"en": "n", "ix": "x"}.get(m.group(1), m.group(1))
        return [_Item("word", letter, variable=True), _Item("word", "ieme")]
    return None


# Letters that may be a unit right after a number ("20 h", "5 m"); x never is one.
_UNITS = frozenset("hmsgl")
_PRODUCT = re.compile("[a-z][xyz]")  # a coefficient and a variable: "bx", "ay"


def _product(lexemes: list[_Lexeme], k: int, lang: str) -> bool:
    """Whether the word at ``k`` is two letters multiplied ("bx" in "a + bx", "-ax",
    "ab" in "ab égale 5"): next to a sign of a formula, a dash with a space before it or
    an operator said in words, and no two-letter word or letter name of the language,
    so "by 2", "ex-post", "de plus" and "ka plus" stay words."""
    word = lexemes[k].text.lower()
    if not re.fullmatch("[a-z]{2}", word) or word in _TWO_LETTER_WORDS[lang] or (
        word in _LANGUAGES[lang].letters  # a letter's name: "ka plus proche"
    ):
        return False

    def sign(j: int) -> bool:
        lexeme = lexemes[j] if 0 <= j < len(lexemes) else None
        return lexeme is not None and (
            lexeme.kind in ("sym", "sup") or (lexeme.kind == "dash" and lexeme.spaced)
            or (lexeme.kind == "word" and lexeme.text.lower() in _SPOKEN_SIGNS[lang])
        )

    return sign(k - 1) or sign(k + 1)


_UNIT_PAIRS = frozenset({  # "5 km + 3 km"
    "km", "cm", "mm", "kg", "mg", "ml", "cl", "dl", "ms", "hz", "kw", "mw", "gb", "mb", "kb",
})
_TWO_LETTER_WORDS = {
    "fr": frozenset({
        "de", "le", "la", "en", "et", "ou", "un", "du", "au", "ce", "se", "ne", "il", "on",
        "si", "ni", "sa", "ta", "ma", "me", "te", "tu", "va", "vu", "su", "eu", "lu", "pu",
        "an", "os", "us", "as", "es", "je", "ai", "ci", "ca", "nu", "mu", "pi", "xi", "ah",
        "oh", "ok", "eh", "ex", "do", "re", "mi", "fa", "or", "ut", "bu", "ne", "vs",
    }) | _UNIT_PAIRS,
    "en": frozenset({
        "of", "to", "in", "is", "it", "as", "at", "be", "by", "do", "go", "he", "if", "me",
        "my", "no", "on", "or", "so", "up", "us", "we", "an", "am", "ok", "oh", "ah", "pi",
        "mu", "nu", "xi", "ex", "hi", "lo", "id", "ye", "yo", "vs", "eg", "ie",
    }) | _UNIT_PAIRS,
}
_SPOKEN_SIGNS = {  # operators said in words, around a product: "a plus bx", "ab égale 5"
    "fr": frozenset({"plus", "moins", "fois", "egal", "egale", "vaut"}),
    "en": frozenset({"plus", "minus", "times", "equals"}),
}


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
    """Whether the word at ``k`` is a variable: a Greek letter's name, or one letter
    said as a letter: any letter but an elided one ("l'", "n'"), « à », the "n" of
    "n°", one that is a word by its neighbours, dashes skipped (the "y" of "il y a" or
    "n'y", the "t" of "a-t-il"), and the language's one-letter ``words`` outside a
    maths context (``_in_maths``)."""
    lexeme = lexemes[k]
    letter = lexeme.text.lower()
    if letter in _GREEK_NAMES or language.same.get(letter) in _GREEK_NAMES:
        return True
    if len(letter) != 1 or lexeme.elided or letter == _GRAVE_A:
        return False
    if letter in language.words:
        return _in_maths(lexemes, k, letter, language)
    if k + 1 < len(lexemes) and lexemes[k + 1].text == "°" and not lexemes[k + 1].spaced:
        return False
    after = next((x.text.lower() for x in lexemes[k + 1:] if x.kind != "dash"), "")
    previous = next((x for x in reversed(lexemes[:k]) if x.kind != "dash"), None)
    before = previous.text.lower() if previous is not None else ""
    if letter == "y" and previous is not None and previous.elided and (
        before in _ELIDING or before.endswith("qu")
    ):
        return False  # « n'y », « s'y », « qu'y »
    if letter == "y" and after in language.y_verbs and before not in _Y_CUES:
        return False  # « son erreur y paraît », but « la variable y dépend »
    word_before, word_after = language.word_before.get(letter, ()), language.word_after.get(letter, ())
    return not (after in word_before or before in word_after)


def _in_maths(lexemes: list[_Lexeme], k: int, letter: str, language: _Language) -> bool:
    """Whether a one-letter word that is usually a word ("a", "i") is a variable here:
    after or before the words of ``maths_after`` / ``maths_before`` ("soit a", "on note
    a", "a fois", "a au carré", "for i from", "i-th"), after a noun of ``weak_after``
    before a maths word ("le coefficient a est"), joined to a variable ("a et b", "b and a"), before a variable
    and an operator ("a x plus b"), an operator away from a variable or a number ("a
    plus b", "b - a", "a > 0"), or with an exponent ("a²"); never after a subject ("il a
    x", "il y a plus") nor the constant e."""
    def text(j: int) -> str:
        return lexemes[j].text.lower() if 0 <= j < len(lexemes) else ""

    def single(j: int) -> bool:  # a letter, or two multiplied ("bx")
        return 0 <= j < len(lexemes) and lexemes[j].kind == "word" and (
            (len(text(j)) == 1 and text(j) not in language.words and text(j) != _GRAVE_A)
            or _PRODUCT.fullmatch(text(j)) is not None
        ) and not lexemes[j].elided

    def operand(j: int) -> bool:  # a letter or a number
        return single(j) or (0 <= j < len(lexemes) and lexemes[j].kind == "number")

    def operator(j: int) -> bool:
        lexeme = lexemes[j] if 0 <= j < len(lexemes) else None
        return lexeme is not None and (
            lexeme.kind == "sym" or (lexeme.kind == "dash" and lexeme.spaced)
            or text(j) in language.operators
        )

    def goes_on(j: int) -> bool:  # what follows is no verb's: "la pente a est", "a,"
        lexeme = lexemes[j] if 0 <= j < len(lexemes) else None
        if lexeme is None or lexeme.kind not in ("word", "number") or single(j):
            return True
        word = text(j)
        if word in language.weak_next:
            return True
        return lexeme.kind == "word" and word not in language.verb_next and not (
            _PARTICIPLE.search(word)
        )

    words = [j for j in range(len(lexemes)) if lexemes[j].kind != "dash"]
    at = words.index(k)
    before, before2 = (text(words[at - d]) if at >= d else "" for d in (1, 2))
    after, after2 = (text(words[at + d]) if at + d < len(words) else "" for d in (1, 2))
    if before in language.subjects or letter == "e" or after in _LATIN:
        return False
    after_cues, before_cues = language.maths_after.get(letter, ()), language.maths_before.get(letter, ())
    return (
        before in after_cues or (before2, before) in after_cues
        or after in before_cues or (after, after2) in before_cues
        or (before in language.weak_after.get(letter, ()) and goes_on(k + 1))
        or (text(k + 1) in language.joins and single(k + 2))
        or (text(k - 1) in language.joins and single(k - 2))
        or (single(k + 1) and operator(k + 2))
        or (operator(k + 1) and operand(k + 2)) or (operator(k - 1) and operand(k - 2))
        or (k + 1 < len(lexemes) and lexemes[k + 1].kind == "sup" and not lexemes[k + 1].spaced)
    )


_LATIN = frozenset({"priori", "posteriori", "fortiori"})
# Words before a "y" that make it the variable whatever follows: « la variable y vient ».
_Y_CUES = frozenset({
    "variable", "variables", "valeur", "valeurs", "axe", "coordonnee", "reponse", "de", "en",
    "par", "sur", "et", "ou", "soit", "notons", "posons", "pour", "avec", "le", "la", "les",
    "des", "du", "egal", "egale", "=",
})  # "a priori" is no variable
# French past participles, accents folded: "estime", "ete", "eu", "pris", "dit", "ouvert".
_PARTICIPLE = re.compile(r"(?:e|i|u)(?:e|s|es)?$|(?:it|is|ert|int)e?s?$")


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
    readings, names = language.readings, language.names
    longest = max(map(len, readings))
    out: list[_Item] = []
    i = 0
    while i < len(items):
        for size in range(longest, 0, -1):
            window = items[i:i + size]
            words = tuple(item.word for item in window if item.kind == "word")
            if len(words) != size or words not in readings:
                continue
            kept = {item.word for item in window if item.variable}
            if words not in names and not kept <= set(readings[words]):
                continue  # « égale a x »: the coefficient a is no « à »
            out += [
                _Item("word", part, variable=part in kept) if isinstance(part, str)
                else _Item("token", token=part)
                for part in readings[words]
            ]
            # « égal à x » keeps its « à », optional: « égale a x » sounds the same
            follows = items[i + size] if i + size < len(items) else None
            if words[-1] == "a" and readings[words][-1:] != ("a",) and follows is not None and (
                follows.kind == "word" and len(follows.word) == 1
            ):
                out.append(_Item("token", token=Token("word", "a", optional=True)))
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

    def maths_follows(self, i: int) -> bool:
        """Whether the item at ``i`` goes on a formula: a sign, an operator said in
        words, a variable ("2 m plus 3", "3 h = x"); not a number ("2 h 30"), a word or
        the end of a clause ("5 m de haut")."""
        if i >= len(self.items):
            return False
        item = self.items[i]
        if item.kind == "token":
            return True
        return item.kind == "word" and (
            item.variable or item.word in self.language.operators
            or item.word in self.language.symbols.values()
        )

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
            if found is None:
                # After a number and before no formula: x is a times sign ("10 x",
                # "2x3"), h, m, s, g and l a unit ("20 h", "5 m"); each must be heard.
                unit = i == number_end > 0 and item.unit and item.word in _UNIT_WORDS[self.lang]
                if unit and not self.maths_follows(i + 1):
                    out.append(Token("word", item.word, unit=item.word, variable=True))
                else:
                    out.append(Token("word", item.word, variable=item.variable))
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
