"""``forge exam stats``: what the real papers of one exam kind look like.

Read by the exam skill before planning: each real paper's structure, the Code
share (code items / gradable items) a generated exam must match, the exercise
themes and the question patterns with their frequency (papers containing it /
papers of that kind), then, per chapter of those themes, what this year's slides
change: skills taught but never asked, skills no slide teaches, topics out of scope.
All from the course pack. Given the history's last entries, each pattern they use is
marked with the exams using it, planned ones (``forge history reserve``) included.

With ``chapters`` and/or ``sources`` (a scoped exam) the kind's structure stays, and the
themes and patterns are those of the scoped chapters, from the papers of every kind plus the
patterns the slides and the TDs add, each with its frequency per kind. A pattern that exercise
sheets practise (``td_refs``) ends its line with ``TD: n``; the TDs never count in a frequency.
The source ``td`` takes every pattern the sheets practise (``spec.in_sources``).

``forge exam brief`` (``brief.py``) prints the same sections through the same functions:
``structure``, ``scope_line``, ``scoped_themes`` and ``theme_lines``, ``scope_patterns``; and
``candidates`` and ``scope_capacity``, whether those candidates can fill an exam of the kind.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import TYPE_CHECKING, NamedTuple

from forge.exam.spec import SOURCES, in_sources

if TYPE_CHECKING:
    from forge.blueprint import Pattern, Theme
    from forge.course import Course
    from forge.exam.history import HistoryEntry

MIX_TOLERANCE = 0.25  # accepted code share: the real mean ±25 %
RECENT = 3  # history entries whose patterns count as used
ITEM_SLACK = 2  # the exam skill's item count: the real papers' mean ±2
PER_PATTERN = 2  # the exam skill's rule: one pattern fills at most two items


def report(
    course: Course,
    kind: str,
    recent: list[HistoryEntry] | None = None,
    chapters: list[int] | None = None,
    sources: list[str] | None = None,
) -> str:
    """The text ``forge exam stats`` prints; ValueError if no paper of ``kind`` exists, or a
    chapter or source of the scope is unknown.

    ``recent``: the history's last entries, newest first (``RECENT`` of them are read).
    ``chapters``, ``sources``: the scope of the exam (none or empty: no restriction on it);
    without either, the output is the unscoped one.
    """
    check_scope(course, chapters, sources)
    bp = course.blueprint
    assert bp is not None
    scoped = bool(chapters or sources)
    papers = kind_papers(course, kind)
    n = len(papers)
    out = structure(course, kind)
    if scoped:
        out += [scope_line(chapters, sources), ""]
    themes = scoped_themes(course, kind, chapters)
    out += theme_lines(themes, n)

    used, last = used_marks(recent)
    if scoped:
        out += _scoped_patterns(course, kind, chapters, sources, used, last)
    else:
        out += ["", "patterns (papers with it / papers, kind, chapter, id, items, mean points"
                + (", used by the last exams" if last else "") + "):"]
        rows = []
        td_marks = {p.id: f"  TD: {len(p.td_refs)}" for p in bp.patterns if p.td_refs}
        for p in bp.patterns:
            occ = [o for o in p.occurrences if o.doc in papers]
            if occ:
                mean_pts = sum(o.points for o in occ) / len(occ)
                rows.append((len({o.doc for o in occ}), p.kind, p.chapter, p.id, len(occ), mean_pts))
        for k, pkind, chapter, pid, count, mean_pts in sorted(rows, key=lambda r: (-r[0], r[2], r[3])):
            mark = f"  used: {', '.join(used[pid])}" if used.get(pid) else ""
            out.append(f"  {k}/{n}  {pkind:<8}  ch{chapter:<3} {pid:<44} {count} items  ~{mean_pts:g} pt{td_marks.get(pid, '')}{mark}")
        if last:
            out.append(last_line(last))

    info_of = {c.n: c for c in bp.chapters}
    slides: list[str] = []
    for ch in sorted(set(chapters) if chapters else {c for k, t in themes for c in t.chapters}):
        info = info_of.get(ch)
        patterns = [p for p in bp.patterns if p.chapter == ch]
        taught = [p.id for p in patterns if p.source == "slides" and not p.out_of_scope]
        tds = [p.id for p in patterns if p.source == "td" and not p.out_of_scope]
        unslid = [p.id for p in patterns if not p.in_slides]
        topics = (info.out_of_scope if info else []) + [f"pattern {p.id}" for p in patterns if p.out_of_scope]
        lists = [
            ("taught this year, never asked", ", ".join(taught)),
            ("only in the TDs", ", ".join(tds)),
            ("not in this year's slides", ", ".join(unslid)),
            ("out of scope", "; ".join(topics)),
        ]
        if any(items for _, items in lists):
            slides.append(f"  ch{ch} {info.title if info else ''}".rstrip())
            slides += [f"    {label}: {items}" for label, items in lists if items]
    if slides:
        out += ["", "slides, per chapter of these themes:", *slides]
    return "\n".join(out) + "\n"


def check_scope(course: Course, chapters: list[int] | None, sources: list[str] | None) -> None:
    """ValueError when the course has no blueprint, or a chapter or a source of the scope is
    not one of the blueprint's chapters or of ``SOURCES``."""
    bp = course.blueprint
    if bp is None:
        raise ValueError(f"{course.dir / 'blueprint.json'} not found (the ingest step writes it)")
    known = sorted({c.n for c in bp.chapters})
    for n in chapters or []:
        if n not in known:
            raise ValueError(f"chapter {n} is not in the blueprint (chapters: {', '.join(map(str, known))})")
    for src in sources or []:
        if src not in SOURCES:
            raise ValueError(f"unknown source {src!r} (sources: {', '.join(SOURCES)})")


def kind_papers(course: Course, kind: str) -> dict[str, dict[str, str]]:
    """The real papers of ``kind``: each exam_correction doc's id and meta, in manifest order;
    ValueError when there is none."""
    papers = {
        d.id: d.meta
        for d in course.manifest.docs
        if d.kind == "exam_correction" and d.meta.get("exam_kind") == kind
    }
    if not papers:
        raise ValueError(f"no exam_correction doc with exam_kind {kind!r} in the manifest")
    return papers


def structure(course: Course, kind: str) -> list[str]:
    """The structure section: the papers of ``kind``, its format, each paper's items, points,
    Question/Code split and chapters per exercise, the code share with its accepted range and
    the items per paper, then a blank line."""
    bp = course.blueprint
    assert bp is not None
    papers = kind_papers(course, kind)
    fmt = course.config.formats.get(kind)
    n = len(papers)
    order = sorted(papers)

    # items[paper][exercise] = [(kind, points, chapter)]
    items: dict[str, dict[int, list[tuple[str, float, int]]]] = {doc: defaultdict(list) for doc in order}
    for p in bp.patterns:
        for o in p.occurrences:
            if o.doc in papers:
                ex = int(o.item.split(".")[0]) if "." in o.item else 0
                items[o.doc][ex].append((p.kind, o.points, p.chapter))

    out = [f"{n} {kind} papers: {', '.join(order)}"]
    if fmt is not None:
        out.append(f"format: {fmt.exercises} exercises, {fmt.total_points:g} points, {fmt.duration}")
    out += ["", "structure (per exercise: items, points on the format's scale, Q/C, chapters):"]
    for doc in order:
        total = papers[doc].get("total")
        scale = fmt.total_points / float(total) if fmt is not None and total else 1.0
        rows = [row for ex in items[doc].values() for row in ex]
        code = sum(1 for row in rows if row[0] == "code")
        out.append(f"  {doc}: {len(rows)} items, {code} code")
        for ex in sorted(items[doc]):
            ex_rows = items[doc][ex]
            q = sum(1 for row in ex_rows if row[0] == "question")
            chs = ",".join(str(c) for c in sorted({row[2] for row in ex_rows}))
            out.append(
                f"    exercise {ex}: {len(ex_rows)} items, {sum(r[1] for r in ex_rows) * scale:g} pt, "
                f"{q} Q / {len(ex_rows) - q} C, chapters {chs}"
            )
    shares, counts = paper_mix(course, kind)
    mean = sum(shares) / n
    return out + [
        "",
        "code share (code items / items): "
        + ", ".join(f"{s:.2f}" for s in shares)
        + f" -> mean {mean:.2f}, accepted {(1 - MIX_TOLERANCE) * mean:.2f}-{(1 + MIX_TOLERANCE) * mean:.2f}",
        f"items per paper: {', '.join(map(str, counts))} -> mean {sum(counts) / n:.1f}",
        "",
    ]


def paper_mix(course: Course, kind: str) -> tuple[list[float], list[int]]:
    """Each real paper of ``kind``'s code share (code items / items) and item count, papers by id."""
    bp = course.blueprint
    assert bp is not None
    papers = kind_papers(course, kind)
    kinds: dict[str, list[str]] = {doc: [] for doc in sorted(papers)}
    for p in bp.patterns:
        for o in p.occurrences:
            if o.doc in papers:
                kinds[o.doc].append(p.kind)
    shares = [rows.count("code") / len(rows) if rows else 0.0 for rows in kinds.values()]
    return shares, [len(rows) for rows in kinds.values()]


def scope_line(chapters: list[int] | None, sources: list[str] | None) -> str:
    """``scope: chapters 1, 2; sources: exams, slides`` (a scoped exam's restrictions)."""
    return "scope: " + "; ".join(
        ([f"chapters {', '.join(map(str, chapters))}"] if chapters else [])
        + ([f"sources: {', '.join(sources)}"] if sources else [])
    )


def scoped_themes(course: Course, kind: str, chapters: list[int] | None) -> list[tuple[int, Theme]]:
    """The themes of the papers of ``kind`` (those sharing a chapter with ``chapters`` when
    given), each with the number of papers of ``kind`` having it, most frequent first."""
    bp = course.blueprint
    assert bp is not None
    papers = kind_papers(course, kind)
    themes = [(len(set(t.occurrences) & set(papers)), t) for t in bp.exercise_themes]
    if chapters:  # only the themes touching the scope
        themes = [(k, t) for k, t in themes if set(t.chapters) & set(chapters)]
    return sorted((row for row in themes if row[0]), key=lambda row: -row[0])


def theme_lines(themes: list[tuple[int, Theme]], n: int) -> list[str]:
    """The themes section: one line per theme, ``k/n``, its points range and chapters."""
    out = ["themes (papers with it / papers, points range, chapters):"]
    for k, t in themes:
        lo, hi = t.points_range
        out.append(f"  {t.id:<28} {k}/{n}  points {lo:g}-{hi:g}  chapters {','.join(map(str, t.chapters))}")
    return out


def used_marks(recent: list[HistoryEntry] | None) -> tuple[dict[str, list[str]], list[HistoryEntry]]:
    """({pattern id: the dirs of the last ``RECENT`` exams using it, planned ones marked}, those
    entries, newest first)."""
    last = (recent or [])[:RECENT]
    used: dict[str, list[str]] = defaultdict(list)
    for e in last:
        for pid in dict.fromkeys(e.patterns):
            used[pid].append(e.dir + (" (planned)" if e.planned else ""))
    return used, last


def last_line(last: list[HistoryEntry]) -> str:
    return "  last exams (newest first): " + ", ".join(e.dir + (" (planned)" if e.planned else "") for e in last)


def _scoped_patterns(
    course: Course,
    kind: str,
    chapters: list[int] | None,
    sources: list[str] | None,
    used: dict[str, list[str]],
    last: list[HistoryEntry],
) -> list[str]:
    """The patterns section of a scoped exam: the patterns of the scoped chapters and sources,
    from the papers of every kind, each with its frequency per kind (``final 2/3, midterm 1/4``);
    the patterns the slides or the TDs add carry their source in place of a frequency."""
    out = ["", "patterns of the scope (chapter, kind, id, frequency per kind of paper: papers with it / "
           "papers of the kind, items, mean points" + (", used by the last exams" if last else "") + "):"]
    for p, freq in scope_patterns(course, kind, chapters, sources):
        occ = p.occurrences
        extra = f"  {len(occ)} items  ~{sum(o.points for o in occ) / len(occ):g} pt" if occ else ""
        td = f"  TD: {len(p.td_refs)}" if p.td_refs else ""
        mark = f"  used: {', '.join(used[p.id])}" if used.get(p.id) else ""
        out.append(f"  ch{p.chapter:<3} {p.kind:<8}  {p.id:<44} {freq}{extra}{td}{mark}")
    if last:
        out.append(last_line(last))
    return out


def scope_patterns(
    course: Course, kind: str, chapters: list[int] | None, sources: list[str] | None
) -> list[tuple[Pattern, str]]:
    """The patterns of ``chapters`` and ``sources`` (none: no restriction), by chapter, then the
    most frequent in the papers of ``kind`` first, then in all papers, then by id; each with its
    frequency per kind of paper, ``kind`` first (``final 2/3, midterm 1/4``), ``no paper``, or its
    source (``slides``, ``td``) for a pattern no paper asks."""
    bp = course.blueprint
    assert bp is not None
    docs: dict[str, str] = {
        d.id: str(d.meta["exam_kind"])
        for d in course.manifest.docs
        if d.kind == "exam_correction" and d.meta.get("exam_kind")
    }
    kinds = sorted(set(docs.values()), key=lambda k: (k != kind, k))  # the exam's own kind first
    papers = {k: sum(1 for v in docs.values() if v == k) for k in kinds}
    rows = []
    for p in bp.patterns:
        if (chapters and p.chapter not in chapters) or not in_sources(p, sources):
            continue
        hits = {k: len({o.doc for o in p.occurrences if docs.get(o.doc) == k}) for k in kinds}
        rows.append((p, hits))
    rows.sort(key=lambda r: (r[0].chapter, -r[1].get(kind, 0), -sum(r[1].values()), r[0].id))
    out = []
    for p, hits in rows:
        freq = ", ".join(f"{k} {hits[k]}/{papers[k]}" for k in kinds if hits[k])
        if p.source != "exams":
            freq = p.source
        elif not freq:
            freq = "no paper"
        out.append((p, freq))
    return out


def chapters_in_scope(themes: list[tuple[int, Theme]], chapters: list[int] | None) -> list[int]:
    """The chapters an exam draws from: ``chapters`` when given, else those of the kind's themes."""
    return sorted(set(chapters) if chapters else {c for _, t in themes for c in t.chapters})


def candidates(
    course: Course, kind: str, chapters: list[int], sources: list[str] | None
) -> list[tuple[Pattern, str]]:
    """The patterns an exam of ``kind`` may draw from: ``scope_patterns`` of the chapters in scope
    (``chapters_in_scope``) and of ``sources``, those marked ``out_of_scope`` left out."""
    return [(p, freq) for p, freq in scope_patterns(course, kind, chapters, sources) if not p.out_of_scope]


class Capacity(NamedTuple):
    """What a scope's candidates can fill against what an exam of ``kind`` needs."""

    kind: str
    candidates: int  # candidate patterns
    code: int  # of them, code patterns
    items: int  # the fewest items the kind takes: the real papers' mean - ITEM_SLACK
    code_items: int  # the fewest Code items those take: the lower bound of the code share
    sources_given: bool = True  # False: no ``--sources`` narrowed the scope, so more sources cannot help

    def line(self) -> str:
        """``capacity: 4 candidate patterns (1 code) fill at most 8 items (2 Code); a final needs
        at least 6 items (2 Code)``."""
        return (f"capacity: {_count(self.candidates, 'candidate pattern')} ({self.code} code) fill at most "
                f"{self.candidates * PER_PATTERN} items ({self.code * PER_PATTERN} Code); a {self.kind} needs at "
                f"least {self.items} items ({self.code_items} Code)")

    def short(self) -> str | None:
        """Why the candidates cannot fill an exam of the kind (one line), or None when they can."""
        reasons = []
        if self.candidates * PER_PATTERN < self.items:
            reasons.append(f"{_count(self.candidates, 'candidate pattern')} fill at most "
                           f"{self.candidates * PER_PATTERN} items, it needs {self.items}")
        if self.code * PER_PATTERN < self.code_items:
            reasons.append(f"{_count(self.code, 'code pattern')} fill at most {self.code * PER_PATTERN} Code "
                           f"items, it needs {self.code_items}")
        if not reasons:
            return None
        more = "more chapters or sources" if self.sources_given else "more chapters"
        return f"scope too thin for a {self.kind}: {'; '.join(reasons)}: widen the scope ({more})"


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def scope_capacity(course: Course, kind: str, chapters: list[int] | None, sources: list[str] | None) -> Capacity:
    """The capacity of the scope ``chapters`` and ``sources`` (none: the whole course) for an exam
    of ``kind``: its ``candidates`` (the brief's list), each filling at most ``PER_PATTERN`` items,
    against the fewest items the exam skill accepts (the real papers' mean - ``ITEM_SLACK``) and
    the Code items those need (the lower bound of the code share). ValueError as ``check_scope``
    and ``kind_papers``."""
    check_scope(course, chapters, sources)
    shares, counts = paper_mix(course, kind)
    items = max(1, math.ceil(sum(counts) / len(counts) - ITEM_SLACK - 1e-9))
    code_items = max(0, math.ceil((1 - MIX_TOLERANCE) * sum(shares) / len(shares) * items - 1e-9))
    chosen = [p for p, _ in candidates(course, kind, chapters_in_scope(scoped_themes(course, kind, chapters),
                                                                        chapters), sources)]
    return Capacity(kind, len(chosen), sum(1 for p in chosen if p.kind == "code"), items, code_items,
                    sources is not None)
