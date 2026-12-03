"""An exam against the course material: what ``forge exam selfcheck --course`` warns about.

- **Reused wording.** A prompt, an exercise intro or a text item whose wording is mostly
  a past paper's, or that copies a long passage of one: the texts are normalised
  (templates and LaTeX command names dropped, accents stripped, lower case, letters only,
  so numbers and punctuation do not count) and cut into runs of ``GRAM`` words; the share
  of a text's runs found in one ``exam_subject`` or ``exam_correction`` doc of the pack
  is its reuse. ``REUSE`` is the share that warns: on the toy course a copied sentence
  scores 1.0 and a context sentence copied with its nouns swapped 0.36, while
  paraphrases of the same questions score 0 to 0.12 and a fresh prompt opening with a
  stock phrase ("The data are in the NumPy arrays ...") 0.27; on 84 items of real exams
  every share was 0.04 or less. The share applies to texts of ``MIN_WORDS`` words or
  more: a short canonical statement (« Montrer que T est un estimateur sans biais de
  θ ») is everybody's wording and scores 1.0. Whatever the share, ``SPAN`` consecutive
  words in one past paper warn: one copied sentence in a long prompt scores only 0.13.
- **Past function names.** A Code item's function named as a function a past paper asks
  for (``def name(`` or ``name(`` in its text).
- **Untaught library functions.** A Code item whose reference code, solution, hint or
  marking calls ``np.<name>`` (or another module's) when ``<name>`` appears nowhere in
  the pack's docs (slides, labs, corrections, reference card) nor in the item's prompt.
  The checks are not read: ``expr`` and ``expect`` are the verifier's plumbing, never
  what the student writes.

Each doc's words and runs are read once per process (keyed by path, size and mtime).
"""

from __future__ import annotations

import ast
import builtins
import os
import re
import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING

from forge.exam.spec import Code, ExamSpec, item_numbers

if TYPE_CHECKING:
    from forge.course import Course

GRAM = 6  # words per run
REUSE = 0.3  # share of a text's runs found in one past paper that warns (see the docstring)
MIN_WORDS = 12  # a shorter text never warns by its share alone
SPAN = 10  # consecutive words found in one past paper that warn, whatever the share
PAST_PAPERS = ("exam_subject", "exam_correction")
MODULES = frozenset({"np", "pd", "plt"})  # the code's library prefixes, besides its own imports

_TEMPLATE = re.compile(r"<<.*?>>|<%.*?%>|<#.*?#>", re.DOTALL)
_COMMAND = re.compile(r"\\[A-Za-z]+")
_ASKED = re.compile(r"(?:\bdef\s+|(?<![\w.]))([A-Za-z_]\w{2,})\(")
_MODULE_NAME = re.compile(r"(?<![\w.])(np|pd|plt)((?:\.[A-Za-z_]\w*)+)")
_cache: dict[tuple[str, int, int], tuple[set[tuple[str, ...]], set[str], set[str], list[str], dict[tuple[str, ...], list[int]]]] = {}


def words(text: str | None) -> list[str]:
    """``text`` as compared: templates and LaTeX command names out, no accents, lower case,
    letters only."""
    text = _COMMAND.sub(" ", _TEMPLATE.sub(" ", text or ""))
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.findall(r"[a-z]+", text.casefold())


def grams(ws: list[str]) -> set[tuple[str, ...]]:
    return {tuple(ws[i : i + GRAM]) for i in range(len(ws) - GRAM + 1)}


def _read(path: Path) -> tuple[set[tuple[str, ...]], set[str], set[str], list[str], dict[tuple[str, ...], list[int]]]:
    """(runs, identifiers, functions asked, words, where each run of ``SPAN`` words starts)
    of a doc's text, cached."""
    st = path.stat()
    key = (str(path.resolve()), st.st_size, st.st_mtime_ns)
    if key not in _cache:
        text = path.read_text(encoding="utf-8", errors="replace")
        asked = {m.group(1) for m in _ASKED.finditer(text)} - set(dir(builtins))
        ws = words(text)
        starts: dict[tuple[str, ...], list[int]] = {}
        for i in range(len(ws) - SPAN + 1):
            starts.setdefault(tuple(ws[i : i + SPAN]), []).append(i)
        _cache[key] = (grams(ws), set(re.findall(r"[A-Za-z_]\w*", text)), asked, ws, starts)
    return _cache[key]


def _docs(course: Course, kinds: tuple[str, ...] | None = None) -> dict[str, Path]:
    """The text of each doc of the pack (of ``kinds``, in that order of kinds) that has one,
    by doc id."""
    folder = Path(course.dir) / "sources" / "docs"
    docs = [d for d in course.manifest.docs if (kinds is None or d.kind in kinds) and (folder / f"{d.id}.txt").is_file()]
    if kinds is not None:
        docs.sort(key=lambda d: (kinds.index(d.kind), d.id))
    return {d.id: folder / f"{d.id}.txt" for d in docs}


def _texts(spec: ExamSpec) -> list[tuple[str, str]]:
    """(where, text) of every prompt, exercise intro and text item."""
    out: list[tuple[str, str]] = []
    numbers = {id(item): n for n, item in item_numbers(spec)}
    for i, ex in enumerate(spec.exercises, start=1):
        out.append((f"exercise {i} intro", ex.intro))
        k = 0
        for item in ex.body:
            if item.kind == "text":
                k += 1
                out.append((f"exercise {i} text {k}", item.body))
            elif item.kind in ("question", "code"):
                out.append((f"{item.kind.capitalize()} {numbers[id(item)]}", item.prompt))
    return out


def longest_shared_run(ws: list[str], paper: list[str], starts: dict[tuple[str, ...], list[int]]) -> int:
    """The most consecutive words of ``ws`` found together in ``paper`` (``starts``: where
    each of its runs of ``SPAN`` words starts), when ``SPAN`` or more; else 0."""
    best = 0
    for i in range(len(ws) - SPAN + 1):
        for j in starts.get(tuple(ws[i : i + SPAN]), ()):
            k = SPAN
            while i + k < len(ws) and j + k < len(paper) and ws[i + k] == paper[j + k]:
                k += 1
            best = max(best, k)
    return best


def reused_wording(spec: ExamSpec, course: Course) -> list[str]:
    """A warning per text of ``MIN_WORDS`` words or more whose runs of ``GRAM`` words are at
    least ``REUSE`` one past paper's, or that shares ``SPAN`` consecutive words with one."""
    papers = {doc: _read(path) for doc, path in _docs(course, PAST_PAPERS).items()}
    warnings = []
    advice = "reuse the pattern, never the wording, names or data"
    for where, text in _texts(spec):
        ws = words(text)
        runs = grams(ws)
        if not runs or not papers:
            continue
        doc = max(papers, key=lambda d: len(runs & papers[d][0]))  # a tie: the subject, the earlier paper
        share = len(runs & papers[doc][0]) / len(runs)
        if len(ws) >= MIN_WORDS and share >= REUSE:
            warnings.append(
                f"{where}: {share:.0%} of its wording ({GRAM}-word runs) is in the past paper {doc} "
                f"(sources/docs/{doc}.txt): {advice}"
            )
            continue
        spans = {d: longest_shared_run(ws, papers[d][3], papers[d][4]) for d in papers}
        doc = max(spans, key=lambda d: spans[d])
        if spans[doc] >= SPAN:
            warnings.append(
                f"{where}: {spans[doc]} consecutive words of its wording are in the past paper {doc} "
                f"(sources/docs/{doc}.txt): {advice}"
            )
    return warnings


def past_function_names(spec: ExamSpec, course: Course) -> list[str]:
    """A warning per Code item function named as a function a past paper asks for."""
    from forge.exam.selfcheck import defined

    asked = {doc: _read(path)[2] for doc, path in _docs(course, PAST_PAPERS).items()}
    warnings = []
    for n, item in item_numbers(spec):
        if not isinstance(item, Code):
            continue
        try:
            functions = defined(item.code)[0]
        except SyntaxError:
            continue  # selfcheck reports it
        for f in sorted(functions):
            docs = sorted(doc for doc, names in asked.items() if f in names)
            if docs:
                warnings.append(f"Code {n}: function {f} is asked in the past paper {docs[0]}: name it differently")
    return warnings


def _code_calls(source: str) -> set[str]:
    """``np.argsort``-like calls in Python ``source``: a module (np, pd, plt or one it
    imports) then attributes; none when it does not parse."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    imported = {(a.asname or a.name).split(".")[0] for node in ast.walk(tree)
                if isinstance(node, (ast.Import, ast.ImportFrom)) for a in node.names}
    calls = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            parts, target = [], node.func
            while isinstance(target, ast.Attribute):
                parts.append(target.attr)
                target = target.value
            if isinstance(target, ast.Name) and target.id in MODULES | imported:
                calls.add(".".join([target.id, *reversed(parts)]))
    return calls


def _text_calls(text: str | None) -> set[str]:
    """``np.argsort``-like names written in a hint or a marking line (``\\_`` read as ``_``)."""
    text = (text or "").replace("\\_", "_")
    return {m.group(1) + m.group(2) for m in _MODULE_NAME.finditer(text)}


def untaught_functions(spec: ExamSpec, course: Course) -> list[str]:
    """A warning per library function a Code item uses that the pack's docs never name."""
    taught: set[str] = set()
    for path in _docs(course).values():
        taught |= _read(path)[1]
    if not taught:
        return []  # no doc text to look in
    warnings = []
    for n, item in item_numbers(spec):
        if not isinstance(item, Code):
            continue
        calls = _code_calls(item.code) | _text_calls(item.solution) | _text_calls(item.hint)
        for mark in item.marking:
            calls |= _text_calls(mark.for_)
        named = set(re.findall(r"[A-Za-z_]\w*", item.prompt.replace("\\_", "_")))
        for call in sorted(calls):
            name = call.rsplit(".", 1)[1]
            if name not in taught and name not in named:
                warnings.append(
                    f"Code {n}: {call} is not in the course material: name it in the prompt or use taught tools"
                )
    return warnings


def material_warnings(spec: ExamSpec, course: Course) -> list[str]:
    """Every warning of this module, for ``spec`` against ``course``'s docs."""
    return reused_wording(spec, course) + past_function_names(spec, course) + untaught_functions(spec, course)


def history_function_warnings(spec: ExamSpec, exam_dir: Path, history_path: Path) -> list[str]:
    """A warning per Code item function named as one of another exam of the history (a plan
    marked so; an abandoned one, ``history.is_abandoned``, left out)."""
    from forge.exam.history import live_entries
    from forge.exam.selfcheck import defined

    own = os.path.relpath(Path(exam_dir).resolve(), Path(history_path).parent.resolve())
    used: dict[str, str] = {}
    for entry in live_entries(history_path)[0]:  # abandoned plans aside
        if entry.dir != own:
            for f in entry.functions:
                used[f] = entry.dir + (" (planned)" if entry.planned else "")
    warnings = []
    for n, item in item_numbers(spec):
        if not isinstance(item, Code):
            continue
        try:
            functions = defined(item.code)[0]
        except SyntaxError:
            continue
        warnings += [
            f"Code {n}: function {f} is also in {used[f]} (history): name it differently"
            for f in sorted(functions) if f in used
        ]
    return warnings
