"""``forge exam brief``: what the exam skill needs from the course pack, in two short printouts,
in place of ``course.yaml``, ``blueprint.md``, ``blueprint.json`` and the manifest.

The list (``brief``), read to plan: the course's code, name and language; with a level, the
course's definition of it (``level_text``); the kind's structure, the very section ``forge exam
stats`` prints (``stats.structure``); the scope; the themes in scope; the titles of the chapters
in scope; one line per candidate pattern; the docs to read whole: the latest paper of the kind
(subject and correction), the reference card, the labs by variant. The chapters in scope are
``chapters`` when given, else those of the kind's themes. The candidates (``stats.candidates``) are
the patterns of those chapters (and of ``sources`` when given) that are not ``out_of_scope``, in
``stats.scope_patterns`` order; a line gives the chapter, id, kind and title, the frequency per kind
of paper (or the source), items and mean points, ``TD: n``, a ``not in this year's slides`` mark and
``used: <dir>`` for the last exams using it. No description, pitfall, ref or notation: those are the
details'. After them, the capacity line (``stats.scope_capacity``): what the candidates can fill
against what the kind needs; ``forge exam brief`` exits 1 when they cannot fill it.

The details (``details``), read once the plan has chosen its patterns: for each pattern named,
its description, first ``PITFALLS`` pitfalls, refs and sheet exercises; then for each chapter of
those patterns, once, its notation and what is out of scope (topics, then ``out_of_scope``
patterns). A pattern the blueprint lacks, one marked ``out_of_scope``, or one outside a given
scope is an error: the skill never plans outside the scope.

Both read course.yaml, the manifest, blueprint.json (and the list the history), never the search
index.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from forge.exam.spec import in_sources, outside_sources
from forge.exam.stats import (
    candidates,
    chapters_in_scope,
    check_scope,
    kind_papers,
    last_line,
    scope_capacity,
    scope_line,
    scoped_themes,
    structure,
    theme_lines,
    used_marks,
)

if TYPE_CHECKING:
    from forge.course import Course
    from forge.exam.history import HistoryEntry

PITFALLS = 3  # pitfalls printed per pattern


def brief(
    course: Course,
    kind: str,
    level: int | None = None,
    recent: list[HistoryEntry] | None = None,
    chapters: list[int] | None = None,
    sources: list[str] | None = None,
) -> str:
    """The list ``forge exam brief`` prints; ValueError as ``stats.report`` (no blueprint, no
    paper of ``kind``, a chapter or a source the blueprint does not have) or for a level outside
    1-10."""
    check_scope(course, chapters, sources)
    bp = course.blueprint
    assert bp is not None
    papers = kind_papers(course, kind)
    out = _head(course, level)
    out += ["", *structure(course, kind)]
    scoped = bool(chapters or sources)
    out += [scope_line(chapters, sources) if scoped else "scope: the whole course", ""]
    themes = scoped_themes(course, kind, chapters)
    out += theme_lines(themes, len(papers))
    in_scope = chapters_in_scope(themes, chapters)
    titles = {c.n: c.title for c in bp.chapters}
    out += ["", "chapters in scope:", *(f"  ch{n} {titles.get(n, '')}".rstrip() for n in in_scope)]

    used, last = used_marks(recent)
    out += ["", ("patterns in scope, one per line (chapter, id, kind, title; frequency per kind of paper: "
                 "papers with it / papers of the kind, or the source of a pattern no paper asks; items, "
                 "mean points" + ("; used by the last exams" if last else "")
                 + "); their details: forge exam brief <kind> --patterns <id>,<id>:")]
    for p, freq in candidates(course, kind, in_scope, sources):
        facts = [freq]
        if p.occurrences:
            n = len(p.occurrences)
            facts.append(f"{n} item{'s' if n > 1 else ''} ~{sum(o.points for o in p.occurrences) / n:g} pt")
        if p.td_refs:
            facts.append(f"TD: {len(p.td_refs)}")
        if not p.in_slides:
            facts.append("not in this year's slides")
        if used.get(p.id):
            facts.append(f"used: {', '.join(used[p.id])}")
        out.append(f"  ch{p.chapter} {p.id} ({p.kind}) {p.title} · {' · '.join(facts)}")
    if last:
        out.append(last_line(last))
    out += ["", scope_capacity(course, kind, chapters, sources).line()]
    out += ["", *_docs_to_read(course, kind, papers)]
    return "\n".join(out) + "\n"


def details(
    course: Course,
    kind: str,
    patterns: list[str],
    level: int | None = None,
    chapters: list[int] | None = None,
    sources: list[str] | None = None,
) -> str:
    """The details ``forge exam brief --patterns`` prints for ``patterns``, in their order;
    ValueError as ``brief``, and for a pattern the blueprint lacks, one marked ``out_of_scope``,
    or one outside ``chapters`` or ``sources`` when given."""
    check_scope(course, chapters, sources)
    bp = course.blueprint
    assert bp is not None
    kind_papers(course, kind)
    by_id = {p.id: p for p in bp.patterns}
    chosen = []
    for pid in patterns:
        p = by_id.get(pid)
        if p is None:
            raise ValueError(f"unknown pattern {pid!r} (not in the blueprint)")
        if p.out_of_scope:
            raise ValueError(f"pattern {pid!r} is marked out_of_scope: the course no longer teaches it")
        if chapters and p.chapter not in chapters:
            raise ValueError(f"pattern {pid!r} is from chapter {p.chapter}, outside the scope "
                             f"(chapters {', '.join(map(str, chapters))})")
        if sources and not in_sources(p, sources):
            raise ValueError(f"pattern {pid!r} is {outside_sources(p, sources)}")
        chosen.append(p)
    out = _head(course, level)
    out += ["", "patterns (description: what a full answer contains; the first pitfalls; refs; sheet exercises):"]
    for p in chosen:
        out += [f"  ch{p.chapter} {p.id} ({p.kind}): {p.title}", f"    description: {p.description}"]
        if p.pitfalls:
            out.append(f"    pitfalls: {' | '.join(p.pitfalls[:PITFALLS])}")
        if p.refs:
            out.append(f"    refs: {'; '.join(p.refs)}")
        if p.td_refs:
            out.append(f"    TD: {', '.join(p.td_refs)}")
    info_of = {c.n: c for c in bp.chapters}
    out += ["", ("their chapters (notation: the slides' symbols; out of scope: topics the course no "
                 "longer teaches and patterns marked out_of_scope):")]
    for n in sorted({p.chapter for p in chosen}):
        info = info_of.get(n)
        out.append(f"  ch{n} {info.title if info else ''}".rstrip())
        if info and info.notation:
            out += ["    notation:", *(f"      - {item}" for item in info.notation)]
        dropped = (info.out_of_scope if info else []) + [
            f"pattern {p.id}" for p in bp.patterns if p.chapter == n and p.out_of_scope]
        if dropped:
            out.append(f"    out of scope: {'; '.join(dropped)}")
    return "\n".join(out) + "\n"


def parse_patterns(text: str) -> list[str]:
    """``"a,b"`` -> ``["a", "b"]``, order kept, duplicates dropped; ValueError for an empty id."""
    out: list[str] = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            raise ValueError("patterns: an empty id (write them like sample-mean,r-squared)")
        if part not in out:
            out.append(part)
    return out


def _head(course: Course, level: int | None) -> list[str]:
    """The course's code, name and language; with a level, the course's definition of it."""
    from forge.course import level_text

    cfg = course.config
    out = [f"course {cfg.code} ({cfg.name}), language {cfg.language}"]
    if level is not None:
        out.append(f"difficulty {level}/10: {level_text(cfg, level)}")
    return out


def _docs_to_read(course: Course, kind: str, papers: dict[str, dict[str, str]]) -> list[str]:
    """The lines naming the docs (``sources/docs/<id>.txt``) the skill reads whole: the latest
    paper of ``kind`` (highest ``meta.year``, then the last in the manifest) with its subject,
    the reference card, the labs by ``meta.variant``."""
    docs = course.manifest.docs
    latest = max(papers, key=lambda doc: (papers[doc].get("year", ""), list(papers).index(doc)))
    year = papers[latest].get("year")
    subjects = [d.id for d in docs if d.kind == "exam_subject" and year
                and (d.meta.get("exam_kind"), d.meta.get("year")) == (kind, year)]
    out = ["docs to read (sources/docs/<id>.txt):",
           f"  style example, the latest {kind} paper: " + ", ".join([*subjects, latest])]
    refcards = [d.id for d in docs if d.kind == "refcard"]
    if refcards:
        out.append(f"  reference card: {', '.join(refcards)}")
    labs: dict[str, list[str]] = {}
    for d in docs:
        if d.kind == "lab":
            labs.setdefault(d.meta.get("variant", "unknown"), []).append(d.id)
    if labs:
        out.append("  labs by variant (code style from solution and student; statement: task wording only): "
                   + "; ".join(f"{variant}: {', '.join(ids)}" for variant, ids in sorted(labs.items())))
    return out
