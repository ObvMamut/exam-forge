"""``forge lecture check``: the checks a built lecture must pass, one line each.

``widgets`` runs each viz step's params through its widget's ``validate()``;
``sources`` looks for the people of the course in the lecture; ``refs`` resolves every
slide reference to a page the course pack keeps; ``links`` looks for links and broken
display maths; ``page`` steps through the page in headless Chromium and measures it, at
each of ``SIZES`` (or the sizes given).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

import yaml

from forge.lecture.build import _EXTERNAL_REF, LectureError, _assets, _load_lecture
from forge.lecture.katex import _node

CHECKS = ("widgets", "sources", "refs", "links", "page")
SIZES = ("1280x900", "1024x700")  # viewports the page check measures by default
BROWSERS = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome")
# step fields that hold TeX, not prose: never searched for refs
_TEX_KEYS = {"parts", "tex"}


@dataclass
class Outcome:
    """One check: problems fail it; warnings are measured defects to fix or explain; notes
    say what was measured."""

    name: str
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    texts: dict[str, str] = field(default_factory=dict)  # page check with text=True
    notes: list[str] = field(default_factory=list)
    widget_errors: list[tuple[int, str]] = field(default_factory=list)  # page: (step, message)

    def lines(self) -> list[str]:
        head = [f"{self.name}: {p}" for p in self.problems] or [f"{self.name} OK"]
        return head + [f"NOTE: {n}" for n in self.notes] + [f"WARNING: {w}" for w in self.warnings]


def _script(name: str) -> str:
    return str(resources.files("forge.lecture").joinpath(name))


def _strings(value: object, skip: set[str] = frozenset()) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item, skip)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key not in skip:
                yield from _strings(item, skip)


def _texts(data: dict, skip: set[str] = frozenset()) -> Iterator[tuple[str, str]]:
    """``(where, text)`` for every string of the lecture; ``where`` is "step N" (1-based)."""
    for key in ("title", "source_note"):
        if isinstance(data.get(key), str):
            yield key, data[key]
    for index, step in enumerate(data.get("steps", [])):
        for text in _strings(step, skip):
            yield f"step {index + 1}", text


# ------------------------------------------------------------------ widgets


def check_widgets(lecture_dir: Path, widgets_dir: Path | None = None) -> Outcome:
    out = Outcome("widgets")
    widgets = widgets_dir or Path(str(_assets().joinpath("widgets")))
    proc = subprocess.run(
        [_node(), _script("check_widgets.mjs"), str(lecture_dir / "lecture.json"), str(widgets)],
        capture_output=True, text=True, encoding="utf-8",
    )
    if proc.returncode not in (0, 1) or (proc.returncode == 1 and not proc.stdout.strip()):
        out.problems.append(f"check_widgets.mjs failed: {proc.stderr.strip()}")
    else:
        out.problems += [line for line in proc.stdout.splitlines() if line.strip()]
    return out


# ------------------------------------------------------------------ sources


def check_sources(data: dict, people: Path | None) -> Outcome:
    out = Outcome("sources")
    if people is None:
        out.problems.append("no people list (give --people <file>: one name per line)")
        return out
    names = [n.strip() for n in people.read_text(encoding="utf-8").splitlines()]
    names = [n for n in names if n and not n.startswith("#")]
    found: dict[str, list[str]] = {}
    for where, text in _texts(data):
        for name in names:
            if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.I) and where not in found.get(name, []):
                found.setdefault(name, []).append(where)
    for name, wheres in found.items():
        out.problems.append(f"{', '.join(wheres)}: names a person: {name}")
    return out


# --------------------------------------------------------------------- refs


@dataclass
class Deck:
    doc_id: str
    kept: list[int]  # pages under a "--- page N ---" marker, ascending
    first: int  # page range of the doc in its PDF
    last: int | None  # None when the PDF cannot be read
    title: str  # text of the deck's first kept page
    recap: bool = False

    def problem(self, page: int) -> str | None:
        if page in self.kept:
            return None
        if self.last is not None and self.first <= page <= self.last:
            full = next((p for p in self.kept if p > page), None)
            hint = f": cite p. {full}, the full slide" if full is not None else ""
            return f"page {page} of {self.doc_id} is an overlay build, left out of the deck{hint}"
        if self.last is not None:
            return f"{self.doc_id} has no page {page} (pages {self.first}-{self.last})"
        return f"{self.doc_id} keeps no page {page}"


_PAGE_MARK = re.compile(r"^--- page (\d+) ---$", re.M)
_SPACES = re.compile(r"[    ]")
_RANGE = r"\d+(?:\s*[-–]\s*\d+)?"
_LIST = rf"{_RANGE}(?:\s*(?:,|&|\bet\b|\band\b)\s*{_RANGE})*"
_BP_REF = re.compile(r"^\s*(?P<name>[^,]+?)\s*,\s*(?P<word>[^\W\d_]+)\s+pp?\.\s*\d")
DEFAULT_SLIDE_WORDS = ("slide", "slides", "diapo", "diapos")


def _pages(spec: str) -> list[tuple[int, int]]:
    return [
        (int(a), int(b or a))
        for a, b in re.findall(r"(\d+)(?:\s*[-–]\s*(\d+))?", spec)
    ]


def _load_decks(course_dir: Path) -> dict[str, Deck]:
    from pypdf import PdfReader  # only refs needs it

    from forge.course import load_manifest

    decks: dict[str, Deck] = {}
    for doc in load_manifest(course_dir).docs:
        if doc.kind != "slides":
            continue
        path = course_dir / "sources" / "docs" / f"{doc.id}.txt"
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        marks = list(_PAGE_MARK.finditer(text))
        kept = sorted(int(m.group(1)) for m in marks)
        title = text[marks[0].end() : marks[1].start() if len(marks) > 1 else len(text)] if marks else ""
        first, last = doc.pages if doc.pages else (1, None)
        if last is None and doc.pdf is not None:
            try:
                last = len(PdfReader(course_dir / doc.pdf).pages)
            except Exception:  # the PDF is not at hand: pages are checked against the text only
                last = None
        decks[doc.id] = Deck(doc.id, kept, first, last, title, doc.meta.get("recap") == "true")
    return decks


def _deck_names(blueprint: dict, decks: dict[str, Deck]) -> tuple[dict[str, str], set[str]]:
    """``({name: doc id}, slide words)`` learnt from the blueprint's pattern refs.

    A name ("Cours 3", "Lecture 3") is the deck whose first page prints it; failing that,
    the one slides doc of the chapters whose patterns cite it.
    """
    by_chapter = {
        c.get("n"): [d for d in c.get("doc_ids", []) if d in decks and not decks[d].recap]
        for c in blueprint.get("chapters", [])
    }
    cited: dict[str, set[int]] = {}
    words = set(DEFAULT_SLIDE_WORDS)
    for pattern in blueprint.get("patterns", []):
        for ref in pattern.get("refs", []):
            m = _BP_REF.match(_SPACES.sub(" ", ref))
            if m and m.group("name") not in decks:
                cited.setdefault(m.group("name"), set()).add(pattern.get("chapter"))
                word = m.group("word").lower()
                words |= {word, word if word.endswith("s") else word + "s"}
    names: dict[str, str] = {}
    for name, chapters in cited.items():
        pat = re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])", re.I)
        titled = [d.doc_id for d in decks.values() if pat.search(_SPACES.sub(" ", d.title))]
        if len(titled) == 1:
            names[name] = titled[0]
            continue
        own = {d for n in chapters for d in by_chapter.get(n, [])}
        if len(own) == 1:
            names[name] = own.pop()
    return names, words


def _chapter_deck(data: dict, blueprint: dict, decks: dict[str, Deck]) -> str | None:
    chapter = data.get("chapter")
    for c in blueprint.get("chapters", []):
        if c.get("n") == chapter:
            own = [d for d in c.get("doc_ids", []) if d in decks and not decks[d].recap]
            return own[0] if len(own) == 1 else None
    return None


def _alternation(names: list[str]) -> str:
    return "|".join(re.escape(n).replace(r"\ ", r"\s+") for n in sorted(names, key=len, reverse=True))


def check_refs(data: dict, course_dir: Path | None) -> Outcome:
    out = Outcome("refs")
    if course_dir is None or not (course_dir / "sources" / "manifest.yaml").is_file():
        out.problems.append("no course pack (give --course <dir>)")
        return out
    decks = _load_decks(course_dir)
    bp_path = course_dir / "blueprint.json"
    blueprint = json.loads(bp_path.read_text(encoding="utf-8")) if bp_path.is_file() else {}
    names, words = _deck_names(blueprint, decks)
    names.update({d: d for d in decks})
    lower = {n.lower(): d for n, d in names.items()}
    own = _chapter_deck(data, blueprint, decks)
    word_alt = "|".join(sorted(words, key=len, reverse=True))
    ref_re = re.compile(
        rf"(?<![\w-])(?:(?P<deck>{_alternation(list(names))})(?:\s*,\s*(?:{word_alt}))?|(?P<bare>{word_alt}))"
        rf"\s+(?:(?P<pp>pp)\.\s*(?P<list>{_LIST})|p\.\s*(?P<one>{_RANGE}))",
        re.I,
    )
    unknown_re = re.compile(
        rf"(?<![\w-])(?P<name>[A-ZÀ-Ý][\w-]*(?:\s+[\w-]+)?)\s*,\s*(?i:{word_alt})\s+pp?\.\s*\d"
    )
    deck_re = re.compile(rf"(?<![\w-])(?:{_alternation(list(names))})(?![\w-])", re.I)
    word_re = re.compile(rf"(?<![\w-])(?:{word_alt})(?![\w-])", re.I)
    # an unknown name is reported only when it looks like a deck name ("Cours 11" next to "Cours 1")
    stems = {n.split()[0].lower() for n in names if len(n.split()) > 1}
    seen: set[str] = set()

    def report(where: str, ref: str, deck_id: str | None, spans: list[tuple[int, int]]) -> None:
        if deck_id is None:
            msg = f"{where}: {ref}: no deck named, and chapter {data.get('chapter')} has no single slides doc"
            if msg not in seen:
                seen.add(msg)
                out.problems.append(msg)
            return
        for a, b in spans:
            for problem in ([f"range {a}-{b} is reversed"] if a > b else []) + [
                p for p in (decks[deck_id].problem(a), decks[deck_id].problem(b) if b != a else None) if p
            ]:
                msg = f"{where}: {ref}: {problem}"
                if msg not in seen:
                    seen.add(msg)
                    out.problems.append(msg)

    for where, raw in _texts(data, skip=_TEX_KEYS | {"params"}):
        text = _SPACES.sub(" ", raw)
        taken: list[tuple[int, int]] = []
        for m in ref_re.finditer(text):
            taken.append(m.span())
            deck_id = lower[" ".join(m.group("deck").split()).lower()] if m.group("deck") else own
            spec = m.group("list") if m.group("pp") else m.group("one")
            report(where, " ".join(m.group(0).split()), deck_id, _pages(spec))
        for m in unknown_re.finditer(text):
            name = " ".join(m.group("name").split())
            if any(a <= m.start("name") < b for a, b in taken) or name.lower() in lower:
                continue
            if any(ch.isdigit() for ch in name) and name.split()[0].lower() in stems:
                msg = f"{where}: {' '.join(m.group(0).split())}…: unknown deck {name!r} (known: {', '.join(sorted(names))})"
                if msg not in seen:
                    seen.add(msg)
                    out.problems.append(msg)
        # summary tables: a column titled for a deck holds bare page numbers
        rows = [line.strip() for line in text.splitlines() if line.strip().startswith("|")]
        if len(rows) >= 3 and re.fullmatch(r"\|?[\s:|-]+\|?", rows[1]):
            cells = lambda row: [c.strip() for c in row.strip("|").split("|")]  # noqa: E731
            for col, head in enumerate(cells(rows[0])):
                if not word_re.search(head):
                    continue  # a page column's title names the slides ("Cours 3, diapos")
                named = deck_re.search(head)
                deck_id = lower[" ".join(named.group(0).split()).lower()] if named else own
                for row in rows[2:]:
                    cell = (cells(row) + [""] * (col + 1))[col]
                    if re.search(r"\bpp?\.", cell):
                        continue  # "p. 12" in the cell: the ref forms above
                    if re.fullmatch(rf"\s*{_LIST}\s*", cell):
                        report(where, f"{head} column: {cell}", deck_id, _pages(cell))
    return out


# -------------------------------------------------------------------- links

_TEMPLATE = re.compile(r'<template id="frag-(\d+)">(.*?)</template>', re.S)
_BLOB = re.compile(r'<script type="application/json" id="lecture-data">(.*?)</script>', re.S)


def _fragment_steps(html: str) -> dict[int, int]:
    """``{fragment index: step number}`` from the page's data blob."""
    blob = _BLOB.search(html)
    if not blob:
        return {}
    steps = json.loads(blob.group(1)).get("steps", [])
    owner: dict[int, int] = {}

    def walk(value: object, n: int) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key.endswith("html"):
                    for ref in item if isinstance(item, list) else [item]:
                        if isinstance(ref, int):
                            owner[ref] = n
                elif key != "params":
                    walk(item, n)
        elif isinstance(value, list):
            for item in value:
                walk(item, n)

    for index, step in enumerate(steps):
        walk(step, index + 1)
    return owner


def check_links(lecture_dir: Path, data: dict) -> Outcome:
    out = Outcome("links")
    source, page = lecture_dir / "lecture.json", lecture_dir / "index.html"
    for where, text in _texts(data):
        if re.search("http", text, re.I):
            out.problems.append(f"{where}: contains 'http' (a lecture has no links)")
    if not page.is_file():
        out.problems.append("no index.html (run forge lecture build)")
        return out
    if page.stat().st_mtime < source.stat().st_mtime:
        out.problems.append("index.html is older than lecture.json (run forge lecture build)")
    html = page.read_text(encoding="utf-8")
    for m in _EXTERNAL_REF.finditer(html):
        out.problems.append(f"the page loads {m.group(1)} from the network")
    owner = _fragment_steps(html)
    for m in _TEMPLATE.finditer(html):
        if "</span>$" in m.group(2):
            where = f"step {owner[int(m.group(1))]}" if int(m.group(1)) in owner else "a step"
            out.problems.append(f"{where}: $$ inside a paragraph (a blank line before and after it)")
    return out


# --------------------------------------------------------------------- page


def find_browser() -> str | None:
    if os.environ.get("CHROME"):
        return os.environ["CHROME"]
    return next((path for name in BROWSERS if (path := shutil.which(name))), None)


def _size(size: str) -> str:
    if not re.fullmatch(r"[1-9]\d{2,4}x[1-9]\d{2,4}", size):
        raise ValueError(f"a size is WIDTHxHEIGHT in px, e.g. 1280x900, not {size!r}")
    return size


def check_page(
    lecture_dir: Path,
    shots: Path | None = None,
    size: str | Sequence[str] = SIZES,
    play: bool = True,
    text: bool = False,
) -> Outcome:
    """Step through the page at each size (one browser each, at once). Shots go to
    ``shots/<WxH>/``; ``texts`` come from the first size."""
    out = Outcome("page")
    sizes = [_size(size)] if isinstance(size, str) else [_size(s) for s in size]
    browser = find_browser()
    if browser is None:
        out.problems.append("no Chromium found (set CHROME to the browser's path)")
        return out
    runs = []
    for wxh in sizes:
        cmd = [_node(), _script("check_page.mjs"), str(lecture_dir / "index.html"), "--size", wxh]
        if shots is not None:
            cmd += ["--shots", str(Path(shots) / wxh)]
        if not play:
            cmd.append("--no-play")
        if text and wxh == sizes[0]:
            cmd.append("--text")
        runs.append(subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
            env={**os.environ, "CHROME": browser},
        ))
    at = " and ".join(wxh.replace("x", "×") for wxh in sizes)
    out.notes.append(f"measured at {at}")
    errors: dict[tuple[int, str], None] = {}
    for wxh, proc in zip(sizes, runs):
        stdout, stderr = proc.communicate()
        lines = stdout.strip().splitlines()
        if proc.returncode != 0 or not lines:
            out.problems.append(f"the browser run at {wxh} failed: {stderr.strip() or proc.returncode}")
            continue
        result = json.loads(lines[-1])
        out.problems += [p for p in result["problems"] if p not in out.problems]
        out.warnings += result["warnings"]
        errors.update(dict.fromkeys((step, msg) for step, msg in result["widgetErrors"]))
        if result["scrolling"]:
            n = len(result["scrolling"])
            out.notes.append(
                f"at {wxh.replace('x', '×')}, {n} step{'s' if n > 1 else ''} between one and two "
                f"screens tall scroll{'' if n > 1 else 's'} with the ↓ cue: "
                + ", ".join(map(str, result["scrolling"]))
            )
        if "texts" in result:
            out.texts = result["texts"]
    out.widget_errors = list(errors)
    out.problems = [f"step {step}: widget error: {msg}" for step, msg in out.widget_errors] + out.problems
    return out


# ---------------------------------------------------------------------- cli


def default_course(lecture_dir: Path) -> Path | None:
    """``<course>/../lectures/NN-slug`` is where the skill writes a lecture."""
    candidate = lecture_dir.resolve().parent.parent / "course"
    return candidate if (candidate / "course.yaml").is_file() else None


def run_checks(
    lecture_dir: Path,
    course_dir: Path | None = None,
    people: Path | None = None,
    shots: Path | None = None,
    sizes: Sequence[str] = SIZES,
) -> list[Outcome]:
    lecture_dir = Path(lecture_dir)
    _load_lecture(lecture_dir)  # a lecture.json that does not validate stops here
    data = json.loads((lecture_dir / "lecture.json").read_text(encoding="utf-8"))
    widgets = check_widgets(lecture_dir)
    page = check_page(lecture_dir, shots, sizes)
    # a widget error the widgets check gave already is not repeated by the page check
    for step, msg in page.widget_errors:
        if any(p.startswith(f"step {step} (") and p.endswith(msg) for p in widgets.problems):
            page.problems.remove(f"step {step}: widget error: {msg}")
    return [
        widgets,
        check_sources(data, people),
        check_refs(data, course_dir),
        check_links(lecture_dir, data),
        page,
    ]


def _cmd_lecture_check(args: argparse.Namespace) -> int:
    lecture_dir = Path(args.lecture_dir)
    course = Path(args.course) if args.course else default_course(lecture_dir)
    try:
        outcomes = run_checks(
            lecture_dir,
            course,
            Path(args.people) if args.people else None,
            Path(args.shots) if args.shots else None,
            args.size or SIZES,
        )
    except (LectureError, RuntimeError, OSError, ValueError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for outcome in outcomes:
        for line in outcome.lines():
            print(line)
    return 1 if any(o.problems for o in outcomes) else 0


def register_check(lec_sub: argparse._SubParsersAction) -> None:
    check = lec_sub.add_parser(
        "check", help="check a built lecture: widgets, sources, refs, links, page"
    )
    check.add_argument("lecture_dir", help="directory holding lecture.json and index.html")
    check.add_argument(
        "--course", help="course pack (default: ../../course from the lecture directory)"
    )
    check.add_argument(
        "--people", help="file listing the people of the course, one per line (kept out of the lecture)"
    )
    check.add_argument(
        "--shots", help="directory for a screenshot of every state of the page, one folder per size"
    )
    check.add_argument(
        "--size",
        action="append",
        metavar="WxH",
        help="viewport to measure the page at, repeatable (default: " + " and ".join(SIZES) + ")",
    )
    check.set_defaults(func=_cmd_lecture_check)
