"""The transcript check against a corpus of written sentences and what a recogniser heard.

``fixtures/qc_corpus.tsv`` holds, per row, the narration's language, the sentence as
written, the text heard, whether the clip must pass (PASS) or fail (FAIL), a note, and
the ``pronunciation`` entries the sentence is synthesised with (JSON, often empty): the
clip is checked as ``forge video tts`` checks it, against the written and the spoken form.
A FAIL row whose note says "(numbers)" must fail on its numbers. A row whose note starts
with "known gap" is a pair the rules still get wrong: it is expected to fail its verdict
(strictly, so a fix shows up), and ``qc_accept`` in video.yaml is the way out for it.

The property tests spell numbers with their own small speller, independent of qc.py.
"""

from __future__ import annotations

import csv
import json
import random
import re
from decimal import Decimal
from pathlib import Path

import pytest

from forge.video import qc
from forge.video.tts import spoken_text

CORPUS = Path(__file__).parent / "fixtures" / "qc_corpus.tsv"
_NO_RATE = dict(rate=1.0, median_rate=0.0)


def _rows() -> list[dict[str, str]]:
    with CORPUS.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE, restval=""))


ROWS = _rows()


def _check(row: dict[str, str], heard: str | None = None, max_wer: float = 0.2):
    """``check_clip`` on the row as ``forge video tts`` runs it."""
    rules = json.loads(row["pronunciation"] or "{}")
    lang = row["lang"]
    return qc.check_clip(
        [row["expected"], spoken_text(row["expected"], rules)],
        row["heard"] if heard is None else heard, lang, max_wer=max_wer,
        spelt=qc.spelt_letters(rules, lang), **_NO_RATE,
    )


def _param(row: dict[str, str]):
    marks = []
    if row["note"].startswith("known gap"):
        marks.append(pytest.mark.xfail(strict=True, reason=row["note"]))
    return pytest.param(row, marks=marks, id=f"{row['verdict']}|{row['expected'][:40]}|{row['heard'][:40]}")


def test_corpus_is_large_and_well_formed():
    assert len(ROWS) >= 180
    assert {row["verdict"] for row in ROWS} == {"PASS", "FAIL"}
    assert {row["lang"] for row in ROWS} == {"fr", "en"}
    keys = [(row["lang"], row["expected"], row["heard"], row["pronunciation"]) for row in ROWS]
    assert len(keys) == len(set(keys))
    for row in ROWS:
        assert isinstance(json.loads(row["pronunciation"] or "{}"), dict)


@pytest.mark.parametrize("row", [_param(row) for row in ROWS])
def test_corpus_verdict(row):
    _, reason = _check(row)
    assert (reason is None) == (row["verdict"] == "PASS"), reason


@pytest.mark.parametrize("row", [
    _param(row) for row in ROWS if row["verdict"] == "FAIL" and "(numbers)" in row["note"]
])
def test_corpus_wrong_numbers_fail_on_numbers(row):
    _, reason = _check(row)
    assert reason is not None and reason.startswith("numbers differ: expected "), reason


def test_a_sentence_compared_with_itself_passes():
    for row in ROWS:
        for text in (row["expected"], row["heard"]):
            assert qc.check_clip([text], text, row["lang"], max_wer=0.0, **_NO_RATE) == (0.0, None)


def test_changing_one_number_of_a_heard_sentence_fails():
    """Each digit run of each correct heard text, raised by 1 to 8 (zero-padded, so the
    value always changes), makes the clip fail on its numbers."""
    rng = random.Random(7)
    checked = 0
    for row in ROWS:
        if row["verdict"] != "PASS" or row["note"].startswith("known gap"):
            continue
        for m in re.finditer(r"[0-9]+", row["heard"]):
            run = m.group()
            other = str(int(run) + rng.randint(1, 8)).zfill(len(run))
            heard = row["heard"][:m.start()] + other + row["heard"][m.end():]
            _, reason = _check(row, heard)
            assert reason is not None and reason.startswith("numbers differ"), (row, heard)
            checked += 1
    assert checked > 200


# --- numbers in words, spelt here independently of qc.py ---------------------------

_FR_UNITS = (
    "zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze "
    "quinze seize"
).split()
_FR_TENS = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}


def _fr_below_100(n: int, final: bool, dash: str) -> str:
    if n < 17:
        return _FR_UNITS[n]
    if n < 20:
        return f"dix{dash}{_FR_UNITS[n - 10]}"
    tens, unit = divmod(n, 10)
    if tens == 7:
        rest = n - 60
        return "soixante" + (" et " if rest == 11 else dash) + _fr_below_100(rest, final, dash)
    if tens == 8 and unit == 0:
        return f"quatre{dash}vingts" if final else f"quatre{dash}vingt"
    if tens in (8, 9):
        return f"quatre{dash}vingt{dash}" + _fr_below_100(n - 80, final, dash)
    if unit == 0:
        return _FR_TENS[tens]
    if unit == 1:
        return f"{_FR_TENS[tens]} et un"
    return f"{_FR_TENS[tens]}{dash}{_FR_UNITS[unit]}"


def _fr_below_1000(n: int, final: bool, dash: str) -> str:
    hundreds, rest = divmod(n, 100)
    if not hundreds:
        return _fr_below_100(rest, final, dash)
    head = "cent" if hundreds == 1 else f"{_FR_UNITS[hundreds]} cent"
    if not rest:
        return head + ("s" if hundreds > 1 and final else "")
    return f"{head} {_fr_below_100(rest, final, dash)}"


def french(n: int, dash: str = "-") -> str:
    """``n`` in French words; ``dash`` joins compound numbers ("-", or " " as a
    transcriber may write them)."""
    if n == 0:
        return "zéro"
    parts = []
    for scale, name in ((10**9, "milliard"), (10**6, "million")):
        count, n = divmod(n, scale)
        if count:
            parts.append(f"un {name}" if count == 1 else f"{_fr_below_1000(count, True, dash)} {name}s")
    thousands, n = divmod(n, 1000)
    if thousands:
        parts.append("mille" if thousands == 1 else f"{_fr_below_1000(thousands, False, dash)} mille")
    if n:
        parts.append(_fr_below_1000(n, True, dash))
    return " ".join(parts)


_EN_UNITS = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen"
).split()
_EN_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def _en_below_1000(n: int, british: bool) -> str:
    hundreds, rest = divmod(n, 100)
    words = [f"{_EN_UNITS[hundreds]} hundred"] if hundreds else []
    if rest:
        if hundreds and british:
            words.append("and")
        tens, unit = divmod(rest, 10)
        words.append(_EN_UNITS[rest] if rest < 20 else _EN_TENS[tens] + (f"-{_EN_UNITS[unit]}" if unit else ""))
    return " ".join(words)


def english(n: int, british: bool = False) -> str:
    if n == 0:
        return "zero"
    parts = []
    for scale, name in ((10**9, "billion"), (10**6, "million"), (1000, "thousand")):
        count, n = divmod(n, scale)
        if count:
            parts.append(f"{_en_below_1000(count, british)} {name}")
    if n:
        parts.append(_en_below_1000(n, british))
    return " ".join(parts)


def test_the_test_speller():
    assert french(80) == "quatre-vingts" and french(80_000) == "quatre-vingt mille"
    assert french(71) == "soixante et onze" and french(91) == "quatre-vingt-onze"
    assert french(2_500_000) == "deux millions cinq cent mille"
    assert french(200, " ") == "deux cents" and french(1001) == "mille un"
    assert english(120_005) == "one hundred twenty thousand five"
    assert english(123, british=True) == "one hundred and twenty-three"


def _num(value: str | int) -> list[qc.Token]:
    """The number as one token; its decimal places as written ("7.30" has 2)."""
    value = Decimal(value)
    return [qc.Token("num", value=value, places=max(0, -value.as_tuple().exponent))]


_RANGES = [(0, 20), (21, 99), (100, 999), (1000, 999_999), (10**6, 10**9 - 1), (10**9, 10**12 - 1)]


def _grouped(n: int, sep: str) -> str:
    return f"{n:,}".replace(",", sep)


@pytest.mark.parametrize("low, high", _RANGES)
def test_integers_in_words_read_as_their_digits(low, high):
    rng = random.Random(low)
    for _ in range(60):
        n = rng.randint(low, high)
        dash = rng.choice(["-", " "])
        for text in (french(n, dash), str(n), _grouped(n, " "), _grouped(n, " ")):
            assert qc.tokens(text, "fr") == _num(n), text
        for text in (english(n, rng.random() < 0.5), str(n), _grouped(n, ",")):
            assert qc.tokens(text, "en") == _num(n), text


def test_decimals_in_words_read_as_their_digits():
    rng = random.Random(3)
    for _ in range(300):
        whole = rng.choice([rng.randint(0, 20), rng.randint(21, 999), rng.randint(1000, 99_999)])
        part = "".join(rng.choice("0123456789") for _ in range(rng.randint(1, 3)))
        value = Decimal(f"{whole}.{part}")
        rest = part.lstrip("0")
        as_number = ["zéro"] * (len(part) - len(rest)) + ([french(int(rest))] if rest else [])
        by_digit = [french(int(d)) for d in part]
        for spoken in (as_number, by_digit):
            text = f"{french(whole)} virgule {' '.join(spoken)}"
            assert qc.tokens(text, "fr") == _num(value), text
        assert qc.tokens(f"{whole},{part}", "fr") == _num(value)
        assert qc.tokens(f"{_grouped(whole, ' ')},{part}", "fr") == _num(value)
        text = f"{english(whole)} point {' '.join(english(int(d)) for d in part)}"
        assert qc.tokens(text, "en") == _num(value), text
        assert qc.tokens(f"{whole}.{part}", "en") == _num(value)


_TEMPLATES = {
    "fr": "Le groupe {} compte {} individus, soit {} pour cent du total.",
    "en": "Group {} has {} members, that is {} percent of the total.",
}


@pytest.mark.parametrize("lang", ["fr", "en"])
def test_changing_one_number_said_in_words_fails(lang):
    rng = random.Random(11)
    spell = french if lang == "fr" else english
    for _ in range(100):
        values = [rng.randint(0, 10**6) for _ in range(3)]
        written = _TEMPLATES[lang].format(*map(spell, values))
        assert qc.check_clip([written], written, lang, max_wer=0.2, **_NO_RATE)[1] is None
        slot = rng.randrange(3)
        other = list(values)
        while other[slot] == values[slot]:
            other[slot] = rng.choice([values[slot] + rng.randint(1, 3), rng.randint(0, 10**6)])
        heard = _TEMPLATES[lang].format(*(spell(v) if rng.random() < 0.5 else str(v) for v in other))
        _, reason = qc.check_clip([written], heard, lang, max_wer=0.2, **_NO_RATE)
        assert reason is not None and reason.startswith("numbers differ"), (written, heard)
