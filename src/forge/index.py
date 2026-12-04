"""Local search over a course pack: ``forge index build`` and ``forge search``.

``forge index build`` cuts the text of every doc of the manifest (``sources/docs/<id>.txt``)
into chunks and writes them to ``<course>/index/chunks.jsonl``, one JSON object per chunk:
``id`` (``<doc>#<n>``, n from 1 in the doc's order, four digits), ``doc``, ``kind`` (the doc's),
``chapters``, ``loc`` and ``text``. ``<course>/index/meta.json`` holds ``version``, ``sha256``
(the sha256 of every ``sources/docs/*.txt``, of ``blueprint.json`` and of the manifest, by
path in the course, ``null`` for a missing one), ``chapters`` (the blueprint's, and any a chunk has) and the BM25
statistics: ``chunks`` (their count), ``avgdl`` (their mean length in tokens) and ``df`` (in
how many chunks each token is). The folder is generated output: rebuild it, never edit it.

Chunks, by the doc's kind:

- ``slides``, ``chapter``: one per page, between ``--- page N ---`` markers (``loc`` ``p. N``);
  a doc with no marker is cut like a lab.
- ``exam_subject``, ``exam_correction``, ``td``, ``td_correction``: one per item, from a
  heading at the start of a line (``Exercice 2``, ``Exercise 2``, ``Question 2.1``,
  ``Code 2.1``, ``Q 2.1``) to the next; an exercise's intro, up to its first item, is a chunk
  of its own, and the text before the first heading too (``loc`` ``header``). ``loc`` is the
  heading's word and number (``Question 2.1``).
- every other kind (``lab``, ``other``, ``refcard``): blocks between blank lines (a fenced
  code block is one block), the consecutive ones joined while they stay within ``WINDOW``
  words; ``loc`` ``l. N``, the first line in the doc's text file.

A chunk over ``MAX_WORDS`` words is cut into windows of ``WINDOW`` words, ``OVERLAP`` of them
shared with the next window. A chunk's text is the doc's with trailing spaces, runs of blank
lines and the indent all its lines share removed, runs of three spaces or more inside a line
(``pdftotext -layout`` columns) shortened to two and, except in a lab, indents cut to
``MAX_INDENT`` spaces (centred titles).

``chapters``: the doc's ``meta.chapter`` when it has one; for an item of a paper or a sheet,
the chapters of the patterns whose occurrence (or ``td_ref``) names that item (added to the
sheet's ``meta.chapter``); otherwise every chapter of the doc's patterns, those whose
occurrences or ``td_refs`` name the doc and those of the blueprint chapters listing it in
``doc_ids``. A paper's subject and its correction (same ``exam_kind`` and ``year``) count as
one doc, as do a sheet and its corrections (``meta.sheet``).

``forge search`` ranks the chunks with BM25 (``K1``, ``B``) over the query's tokens: words of
letters and digits, lower case, accents folded, French and English stop words and one-letter
Latin words left out. Ties go to the smaller chunk id. Before reading a chunk it compares the
hashes of ``meta.json`` with the files: any change, a doc added or removed included, makes the
index stale, and it stops with ``STALE`` rather than serve old text.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from forge.course import Course

VERSION = 1  # bump when the chunks or the tokens change: an index of another version is stale
K1, B = 1.5, 0.75
MAX_WORDS, WINDOW, OVERLAP = 400, 300, 50
MAX_INDENT = 8  # spaces of indent kept in a chunk of a PDF's text (see _clean)
STALE = "index missing or stale: run forge index build"
INDEX_DIR = "index"
PAGE_KINDS = ("slides", "chapter")
ITEM_KINDS = ("exam_subject", "exam_correction", "td", "td_correction")
KIND_GROUPS = {"exams": ("exam_subject", "exam_correction"), "td": ("td", "td_correction")}

_PAGE = re.compile(r"^--- page (\d+) ---[ \t]*$", re.MULTILINE)
_HEADING = re.compile(
    r"^[ \t]*(?:(?P<ex>Exercice|Exercise|EXERCICE|EXERCISE)[ \t]+(?P<exn>\d+[a-z]?)"
    r"|(?P<it>Question|Code|Q)[ \t]?(?P<itn>\d+\.\d+[a-z]?))(?P<rest>[^\n]*)$",
    re.MULTILINE,
)
_HEADING_PUNCT = "(:.-\u2013\u2014)"  # what may follow a heading's number: "(1 pt.)", " : ", " – "
_COMBINING = re.compile(r"[\u0300-\u036f]")  # combining accents, after NFKD
_WORD = re.compile(r"[^\W_]+")
_INNER_SPACES = re.compile(r"(?<=\S) {3,}")
_FOLD = str.maketrans({"œ": "oe", "æ": "ae", "ß": "ss"})

_STOP_EN = """a about above after again all also an and any are as at be because been before
being below between both but by can could did do does doing down during each few for from
further had has have having he her here hers him his how i if in into is it its itself just
me more most my no nor not now of off on once only or other our ours out over own same she
should so some such than that the their theirs them then there these they this those through
to too under until up very was we were what when where which while who whom why will with
would you your yours"""
_STOP_FR = """a ai aie au aux avait avec avoir c ca car ce ceci cela celle celles celui ces cet cette
ceux comme d dans de des donc dont du elle elles en entre est et etaient etait etant ete etre
eu eux fait font il ils j je l la le les leur leurs lors lorsque lui m ma mais me meme mes
moi mon n ne ni nos notre nous on ont or ou par pas peu peut peuvent plus pour qu quand que
quel quelle quelles quels qui s sa sans se sera ses si soit son sont sur t ta te tes toi ton
tous tout toute toutes tres tu un une unes uns vos votre vous y"""
STOP_WORDS = frozenset((_STOP_EN + " " + _STOP_FR).split())


class StaleIndex(Exception):
    """The index is missing, of another version, or older than the files it was built from."""


@dataclass
class Chunk:
    id: str
    doc: str
    kind: str
    chapters: list[int]
    loc: str
    text: str


@dataclass
class _Unit:
    """A piece of a doc before windowing: its loc, its text, the line it starts on, and for an
    item of a paper or a sheet its key, ``("ex", "2")`` or ``("item", "2.1")``."""

    loc: str
    raw: str
    line: int
    key: tuple[str, str] | None = None
    by_line: bool = False  # loc is "l. N": each window gets the line it starts on


# --- tokens ---------------------------------------------------------------------------------


def tokens(text: str) -> list[str]:
    """The searchable words of ``text``: lower case, accents folded, stop words and one-letter
    Latin words left out (``σ`` stays)."""
    folded = _COMBINING.sub("", unicodedata.normalize("NFKD", text.lower().translate(_FOLD)))
    return [t for t in _WORD.findall(folded) if t not in STOP_WORDS and (len(t) > 1 or not t.isascii())]


# --- chunking -------------------------------------------------------------------------------


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _pages(text: str) -> list[_Unit] | None:
    marks = list(_PAGE.finditer(text))
    if not marks:
        return None
    units = []
    if text[: marks[0].start()].strip():
        units.append(_Unit("l. 1", text[: marks[0].start()], 1, by_line=True))
    for mark, nxt in zip(marks, marks[1:] + [None]):
        end = nxt.start() if nxt else len(text)
        units.append(_Unit(f"p. {mark.group(1)}", text[mark.end() : end], _line_of(text, mark.end())))
    return units


def _is_heading(m: re.Match[str]) -> bool:
    """A heading's number is followed by nothing, by punctuation (``(1 pt.)``, `` : ``, `` – ``),
    or for an exercise by a capitalised title; not by a sentence going on (``Question 1.2 shows``)."""
    rest = m.group("rest")
    after = rest.lstrip()
    if not after or after[0] in _HEADING_PUNCT:
        return True
    return bool(m.group("ex")) and rest[:1] in " \t" and after[0].isupper()


def _items(text: str) -> list[_Unit]:
    heads = [m for m in _HEADING.finditer(text) if _is_heading(m)]
    units = []
    first = heads[0].start() if heads else len(text)
    if text[:first].strip():
        units.append(_Unit("header", text[:first], 1))
    for m, nxt in zip(heads, heads[1:] + [None]):
        end = nxt.start() if nxt else len(text)
        if m.group("ex"):
            loc, key = f"{m.group('ex')} {m.group('exn')}", ("ex", m.group("exn"))
        else:
            loc, key = f"{m.group('it')} {m.group('itn')}", ("item", m.group("itn"))
        units.append(_Unit(loc, text[m.start() : end], _line_of(text, m.start()), key))
    return units


def _blocks(text: str) -> list[_Unit]:
    """Blank-line blocks (a ``` fence kept whole), consecutive ones joined within WINDOW words."""
    lines = text.split("\n")
    blocks: list[tuple[int, int, int]] = []  # (first line index, last line index, words)
    start, words, fence = None, 0, False
    for i, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fence = not fence
        if not line.strip() and not fence:
            if start is not None:
                blocks.append((start, i - 1, words))
                start, words = None, 0
            continue
        if start is None:
            start = i
        words += len(line.split())
    if start is not None:
        blocks.append((start, len(lines) - 1, words))
    groups: list[list[tuple[int, int, int]]] = []
    total = 0
    for block in blocks:
        if groups and total + block[2] <= WINDOW:
            groups[-1].append(block)
            total += block[2]
        else:
            groups.append([block])
            total = block[2]
    return [
        _Unit(f"l. {g[0][0] + 1}", "\n".join(lines[g[0][0] : g[-1][1] + 1]), g[0][0] + 1, by_line=True)
        for g in groups
    ]


def _clean(raw: str, kind: str) -> str:
    """Trailing spaces, runs of blank lines and the shared indent removed; runs of three spaces
    or more inside a line shortened to two; except in a lab (a notebook, whose indents are code),
    every indent cut to ``MAX_INDENT`` spaces (a centred title of ``pdftotext -layout``)."""
    out: list[str] = []
    for line in raw.split("\n"):
        line = line.rstrip()
        if line or (out and out[-1]):
            out.append(line)
    while out and not out[-1]:
        out.pop()
    indent = min((len(ln) - len(ln.lstrip(" ")) for ln in out if ln), default=0)
    cleaned = []
    for line in out:
        body = line[indent:].lstrip(" ")
        lead = len(line) - indent - len(body)
        if kind != "lab":
            lead = min(lead, MAX_INDENT)
        cleaned.append(" " * lead + _INNER_SPACES.sub("  ", body))
    return "\n".join(cleaned)


def _windows(unit: _Unit) -> list[tuple[str, str]]:
    """(loc, raw text) of each window of ``unit``: the unit itself when it has at most
    MAX_WORDS words, else WINDOW words at a time, OVERLAP shared with the next."""
    words = list(re.finditer(r"\S+", unit.raw))
    if len(words) <= MAX_WORDS:
        return [(unit.loc, unit.raw)]
    out = []
    start = 0
    while True:
        end = min(start + WINDOW, len(words))
        first = words[start].start()
        line_start = unit.raw.rfind("\n", 0, first) + 1
        if not unit.raw[line_start:first].strip():  # the window's first word opens its line
            first = line_start
        line = unit.line + unit.raw.count("\n", 0, first)
        out.append((f"l. {line}" if unit.by_line else unit.loc, unit.raw[first : words[end - 1].end()]))
        if end == len(words):
            return out
        start += WINDOW - OVERLAP


def split_doc(text: str, kind: str) -> list[_Unit]:
    """The pieces of a doc's text, before windowing, by its kind (see the module's doc)."""
    if kind in PAGE_KINDS:
        units = _pages(text)
        if units is not None:
            return units
    if kind in ITEM_KINDS:
        return _items(text)
    return _blocks(text)


# --- chapters -------------------------------------------------------------------------------


class _Chapters:
    """The chapters of a chunk, from the manifest and the blueprint (see the module's doc)."""

    def __init__(self, course: Course) -> None:
        docs = course.manifest.docs
        self.meta = {d.id: int(d.meta["chapter"]) for d in docs if d.meta.get("chapter", "").isdecimal()}
        same: dict[str, set[str]] = {d.id: {d.id} for d in docs}

        def join(a: str, b: str) -> None:
            if a in same and b in same:
                group = same[a] | same[b]
                for doc in group:
                    same[doc] = group

        papers = [d for d in docs if d.kind == "exam_correction"]
        for d in docs:
            if d.kind == "td_correction":
                join(d.id, d.meta["sheet"])
            key = (d.meta.get("exam_kind"), d.meta.get("year"))
            if d.kind == "exam_subject" and all(key):
                for c in papers:
                    if (c.meta.get("exam_kind"), c.meta.get("year")) == key:
                        join(d.id, c.id)
        self.items: dict[tuple[str, str], set[int]] = defaultdict(set)
        self.exercises: dict[tuple[str, str], set[int]] = defaultdict(set)
        self.docs: dict[str, set[int]] = defaultdict(set)
        bp = course.blueprint
        if bp is None:
            return
        for c in bp.chapters:
            for doc in c.doc_ids:
                self.docs[doc].add(c.n)
        for p in bp.patterns:
            for o in p.occurrences:
                for doc in same.get(o.doc, {o.doc}):
                    self.items[doc, o.item].add(p.chapter)
                    self.exercises[doc, o.item.split(".")[0]].add(p.chapter)
                    self.docs[doc].add(p.chapter)
            for ref in p.td_refs:
                sheet, _, label = ref.partition("#")
                number = re.match(r"\d*", label).group()
                for doc in same.get(sheet, {sheet}):
                    self.exercises[doc, label].add(p.chapter)
                    if number and number != label:  # "4b": a part of exercise 4
                        self.exercises[doc, number].add(p.chapter)
                    self.docs[doc].add(p.chapter)

    def of(self, doc: str, kind: str, key: tuple[str, str] | None) -> list[int]:
        base = {self.meta[doc]} if doc in self.meta else set()
        found: set[int] = set()
        if key is not None and kind in ITEM_KINDS:
            what, label = key
            if what == "item":
                found |= self.items.get((doc, label), set())
            if what == "ex" or kind in KIND_GROUPS["td"]:  # a td_ref names a sheet's exercise
                found |= self.exercises.get((doc, label.split(".")[0]), set())
        if base or found:
            return sorted(base | found)
        return sorted(self.docs.get(doc, ()))


# --- build ----------------------------------------------------------------------------------


def _sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def source_hashes(course_dir: Path) -> dict[str, str | None]:
    """sha256 of every ``sources/docs/*.txt``, of ``blueprint.json`` and of the manifest, by
    path in the course (``None`` for a missing file)."""
    course_dir = Path(course_dir)
    hashes = {
        f"sources/docs/{path.name}": _sha256(path)
        for path in sorted((course_dir / "sources" / "docs").glob("*.txt"))
    }
    for name in ("blueprint.json", "sources/manifest.yaml"):
        hashes[name] = _sha256(course_dir / name)
    return hashes


def chunk_course(course: Course) -> tuple[list[Chunk], list[str]]:
    """(the chunks of every doc of the manifest whose text exists, in manifest order; the ids
    of the docs that have no text yet)."""
    chapters = _Chapters(course)
    docs_dir = course.dir / "sources" / "docs"
    chunks: list[Chunk] = []
    missing: list[str] = []
    for doc in course.manifest.docs:
        path = docs_dir / f"{doc.id}.txt"
        if not path.is_file():
            missing.append(doc.id)
            continue
        n = 0
        for unit in split_doc(path.read_text(encoding="utf-8"), doc.kind):
            for loc, raw in _windows(unit):
                text = _clean(raw, doc.kind)
                if not text:
                    continue
                n += 1
                chunks.append(Chunk(f"{doc.id}#{n:04d}", doc.id, doc.kind, chapters.of(doc.id, doc.kind, unit.key),
                                    loc, text))
    return chunks, missing


def _write(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` through a temporary file of this process: a reader never sees
    half of it, and two builds at once (exams written in parallel) never mix their writes."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def build(course_dir: Path, force: bool = False) -> tuple[int, list[str]] | None:
    """Write ``<course_dir>/index/``; None, writing nothing, when the index is up to date
    (unless ``force``). Returns (the number of chunks, the docs of the manifest without text)."""
    from forge.course import load_course

    course_dir = Path(course_dir)
    if not force:
        try:
            load_index(course_dir)
            return None
        except StaleIndex:
            pass
    hashes = source_hashes(course_dir)
    course = load_course(course_dir)
    chunks, missing = chunk_course(course)
    df: Counter[str] = Counter()
    total = 0
    for chunk in chunks:
        toks = tokens(chunk.text)
        total += len(toks)
        df.update(set(toks))
    chapters = {c.n for c in course.blueprint.chapters} if course.blueprint else set()
    meta = {
        "version": VERSION,
        "sha256": hashes,
        "chapters": sorted(chapters.union(*(chunk.chapters for chunk in chunks))),
        "chunks": len(chunks),
        "avgdl": total / len(chunks) if chunks else 0.0,
        "df": dict(sorted(df.items())),
    }
    folder = course_dir / INDEX_DIR
    folder.mkdir(exist_ok=True)
    _write(folder / "chunks.jsonl", "".join(json.dumps(asdict(c), ensure_ascii=False) + "\n" for c in chunks))
    _write(folder / "meta.json", json.dumps(meta, ensure_ascii=False, indent=1) + "\n")
    return len(chunks), missing


# --- search ---------------------------------------------------------------------------------


def load_index(course_dir: Path) -> tuple[dict[str, Any], list[Chunk]]:
    """(meta.json, the chunks); StaleIndex when either file is missing or unreadable, of another
    version, or when a hash differs from the files' (a doc added or removed included)."""
    folder = Path(course_dir) / INDEX_DIR
    try:
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        if meta.get("version") != VERSION or meta.get("sha256") != source_hashes(course_dir):
            raise StaleIndex(STALE)
        chunks = [Chunk(**json.loads(line)) for line in (folder / "chunks.jsonl").read_text(encoding="utf-8").splitlines()]
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise StaleIndex(STALE) from exc
    if len(chunks) != meta.get("chunks"):
        raise StaleIndex(STALE)
    return meta, chunks


def expand_kinds(names: list[str]) -> set[str]:
    """Doc kinds from ``--kinds`` names: a doc kind, ``exams`` (both paper kinds) or ``td`` (a
    sheet and its correction); ValueError naming an unknown one."""
    from typing import get_args

    from forge.course import DocKind

    known = sorted(set(get_args(DocKind)) | set(KIND_GROUPS))
    out: set[str] = set()
    for name in names:
        if name not in known:
            raise ValueError(f"unknown kind {name!r} (kinds: {', '.join(known)})")
        out.update(KIND_GROUPS.get(name, (name,)))
    return out


def search(
    meta: dict[str, Any],
    chunks: list[Chunk],
    query: str,
    chapters: list[int] | None = None,
    kinds: set[str] | None = None,
    k: int = 6,
) -> list[tuple[float, Chunk]]:
    """The ``k`` best chunks for ``query`` by BM25, best first, ties by chunk id; only chunks
    of one of ``chapters`` and of one of ``kinds`` when given, and only those scoring above 0."""
    n, avgdl, df = meta["chunks"], meta["avgdl"], meta["df"]
    idf = {t: math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5)) for t in sorted(set(tokens(query))) if t in df}
    wanted = set(chapters or ())
    hits = []
    for chunk in chunks:
        if (kinds and chunk.kind not in kinds) or (wanted and not wanted & set(chunk.chapters)):
            continue
        toks = tokens(chunk.text)
        tf = Counter(t for t in toks if t in idf)
        if not tf:
            continue
        norm = K1 * (1 - B + B * len(toks) / avgdl)
        score = sum(idf[t] * tf[t] * (K1 + 1) / (tf[t] + norm) for t in sorted(tf))
        hits.append((score, chunk))
    hits.sort(key=lambda hit: (-hit[0], hit[1].id))
    return hits[: max(k, 0)]


def render_hits(hits: list[tuple[float, Chunk]], max_chars: int) -> str:
    """Each hit as ``== <doc> <loc> (<kind>, ch. 1, 2) score 7.31`` then its text, while the
    whole stays within ``max_chars`` characters; where it would not, the hit's text is cut and
    a last line says so."""
    cut = f"[cut at --max-chars {max_chars}]\n"
    out: list[str] = []
    used = 0
    for score, chunk in hits:
        chapters = f", ch. {', '.join(map(str, chunk.chapters))}" if chunk.chapters else ""
        head = f"== {chunk.doc} {chunk.loc} ({chunk.kind}{chapters}) score {score:.2f}\n"
        body = chunk.text + "\n"
        if used + len(head) + len(body) <= max_chars:
            out.append(head + body)
            used += len(head) + len(body)
            continue
        room = max_chars - used - len(head) - len(cut) - 1
        if room > 0:
            part = head + body[:room].rstrip() + "\n"
            out.append(part)
            used += len(part)
        if used + len(cut) <= max_chars:
            out.append(cut)
        break
    return "".join(out)


# --- CLI ------------------------------------------------------------------------------------


def _cmd_build(args: argparse.Namespace) -> int:
    import yaml

    course_dir = Path(args.course)
    started = time.perf_counter()
    try:
        result = build(course_dir, force=args.force)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    folder = course_dir / INDEX_DIR
    if result is None:
        print(f"{folder}: up to date")
        return 0
    count, missing = result
    if missing:
        print(f"note: no text yet (forge split writes it) for {', '.join(missing)}", file=sys.stderr)
    print(f"{folder}: {count} chunks in {time.perf_counter() - started:.1f} s")
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    from forge.exam.spec import parse_chapters

    course_dir = Path(args.course)
    try:
        chapters = parse_chapters(args.chapters) if args.chapters else None
        kinds = expand_kinds([k.strip() for k in args.kinds.split(",")]) if args.kinds else None
        if args.k < 1 or args.max_chars < 1:
            raise ValueError("-k and --max-chars must be at least 1")
        meta, chunks = load_index(course_dir)
        known = meta.get("chapters", [])
        for n in chapters or []:
            if n not in known:
                raise ValueError(f"chapter {n} is not in the blueprint (chapters: {', '.join(map(str, known))})")
        if not tokens(args.query):
            raise ValueError(f"no word to search in {args.query!r} (stop words and single letters are left out)")
    except (StaleIndex, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    hits = search(meta, chunks, args.query, chapters, kinds, args.k)
    if not hits:
        print(f"no match for {args.query!r}")
        return 0
    print(render_hits(hits, args.max_chars), end="")
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    index = sub.add_parser("index", help="build the course pack's search index (for forge search)")
    isub = index.add_subparsers(dest="index_command", metavar="<subcommand>", required=True)
    b = isub.add_parser(
        "build",
        help="cut every doc of the course pack into chunks (pages, items, blocks) and write "
        "<course>/index/ (chunks.jsonl, meta.json); nothing to do when it is up to date",
    )
    b.add_argument("--course", default="course", help="course directory (default: ./course)")
    b.add_argument("--force", action="store_true", help="rebuild even when the index is up to date")
    b.set_defaults(func=_cmd_build)

    s = sub.add_parser(
        "search", help="search the course pack's text (BM25 over the index of forge index build)"
    )
    s.add_argument("query", help="words to look for, e.g. \"unbiased variance estimator\"")
    s.add_argument("--course", default="course", help="course directory (default: ./course)")
    s.add_argument("--chapters", metavar="N,N", help="only chunks of these chapters, e.g. 1,2 (default: all)")
    s.add_argument(
        "--kinds", metavar="K,K",
        help="only chunks of these doc kinds, e.g. slides,td: a doc kind, exams (subjects and "
        "corrections) or td (sheets and their corrections) (default: all)",
    )
    s.add_argument("-k", type=int, default=6, metavar="N", help="at most N chunks (default: 6)")
    s.add_argument(
        "--max-chars", type=int, default=6000, metavar="N",
        help="stop printing after N characters in all (default: 6000)",
    )
    s.set_defaults(func=_cmd_search)
