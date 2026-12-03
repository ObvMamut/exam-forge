"""``forge exam stats``: what the real papers of one exam kind look like.

Read by the exam skill before planning: each real paper's structure, the Code
share (code items / gradable items) a generated exam must match, the exercise
themes and the question patterns with their frequency (papers containing it /
papers of that kind), then, per chapter of those themes, what this year's slides
change: skills taught but never asked, skills no slide teaches, topics out of scope.
All from the course pack. Given the history's last entries, each pattern they use is
marked with the exams using it, planned ones (``forge history reserve``) included.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from forge.course import Course
    from forge.exam.history import HistoryEntry

MIX_TOLERANCE = 0.25  # accepted code share: the real mean ±25 %
RECENT = 3  # history entries whose patterns count as used


def report(course: Course, kind: str, recent: list[HistoryEntry] | None = None) -> str:
    """The text ``forge exam stats`` prints; ValueError if no paper of ``kind`` exists.

    ``recent``: the history's last entries, newest first (``RECENT`` of them are read).
    """
    bp = course.blueprint
    if bp is None:
        raise ValueError(f"{course.dir / 'blueprint.json'} not found (the ingest step writes it)")
    papers = {
        d.id: d.meta
        for d in course.manifest.docs
        if d.kind == "exam_correction" and d.meta.get("exam_kind") == kind
    }
    if not papers:
        raise ValueError(f"no exam_correction doc with exam_kind {kind!r} in the manifest")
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
    shares, counts = [], []
    for doc in order:
        total = papers[doc].get("total")
        scale = fmt.total_points / float(total) if fmt is not None and total else 1.0
        rows = [row for ex in items[doc].values() for row in ex]
        code = sum(1 for row in rows if row[0] == "code")
        shares.append(code / len(rows) if rows else 0.0)
        counts.append(len(rows))
        out.append(f"  {doc}: {len(rows)} items, {code} code")
        for ex in sorted(items[doc]):
            ex_rows = items[doc][ex]
            q = sum(1 for row in ex_rows if row[0] == "question")
            chapters = ",".join(str(c) for c in sorted({row[2] for row in ex_rows}))
            out.append(
                f"    exercise {ex}: {len(ex_rows)} items, {sum(r[1] for r in ex_rows) * scale:g} pt, "
                f"{q} Q / {len(ex_rows) - q} C, chapters {chapters}"
            )
    mean = sum(shares) / n
    out += [
        "",
        "code share (code items / items): "
        + ", ".join(f"{s:.2f}" for s in shares)
        + f" -> mean {mean:.2f}, accepted {(1 - MIX_TOLERANCE) * mean:.2f}-{(1 + MIX_TOLERANCE) * mean:.2f}",
        f"items per paper: {', '.join(map(str, counts))} -> mean {sum(counts) / n:.1f}",
        "",
        "themes (papers with it / papers, points range, chapters):",
    ]
    themes = [(len(set(t.occurrences) & set(papers)), t) for t in bp.exercise_themes]
    for k, t in sorted((row for row in themes if row[0]), key=lambda row: -row[0]):
        lo, hi = t.points_range
        out.append(f"  {t.id:<28} {k}/{n}  points {lo:g}-{hi:g}  chapters {','.join(map(str, t.chapters))}")

    last = (recent or [])[:RECENT]
    used: dict[str, list[str]] = defaultdict(list)
    for e in last:
        for pid in dict.fromkeys(e.patterns):
            used[pid].append(e.dir + (" (planned)" if e.planned else ""))
    out += ["", "patterns (papers with it / papers, kind, chapter, id, items, mean points"
            + (", used by the last exams" if last else "") + "):"]
    rows = []
    for p in bp.patterns:
        occ = [o for o in p.occurrences if o.doc in papers]
        if occ:
            mean_pts = sum(o.points for o in occ) / len(occ)
            rows.append((len({o.doc for o in occ}), p.kind, p.chapter, p.id, len(occ), mean_pts))
    for k, pkind, chapter, pid, count, mean_pts in sorted(rows, key=lambda r: (-r[0], r[2], r[3])):
        mark = f"  used: {', '.join(used[pid])}" if used.get(pid) else ""
        out.append(f"  {k}/{n}  {pkind:<8}  ch{chapter:<3} {pid:<44} {count} items  ~{mean_pts:g} pt{mark}")
    if last:
        out.append("  last exams (newest first): " + ", ".join(
            e.dir + (" (planned)" if e.planned else "") for e in last))

    chapters = {c.n: c for c in bp.chapters}
    slides: list[str] = []
    for ch in sorted({c for k, t in themes if k for c in t.chapters}):
        info = chapters.get(ch)
        patterns = [p for p in bp.patterns if p.chapter == ch]
        taught = [p.id for p in patterns if p.source == "slides" and not p.out_of_scope]
        unslid = [p.id for p in patterns if not p.in_slides]
        topics = (info.out_of_scope if info else []) + [f"pattern {p.id}" for p in patterns if p.out_of_scope]
        lists = [
            ("taught this year, never asked", ", ".join(taught)),
            ("not in this year's slides", ", ".join(unslid)),
            ("out of scope", "; ".join(topics)),
        ]
        if any(items for _, items in lists):
            slides.append(f"  ch{ch} {info.title if info else ''}".rstrip())
            slides += [f"    {label}: {items}" for label, items in lists if items]
    if slides:
        out += ["", "slides, per chapter of these themes:", *slides]
    return "\n".join(out) + "\n"
