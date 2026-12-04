"""``forge exam brief``: what the exam skill needs from the course pack to plan an exam, in one
printout, in place of ``course.yaml``, ``blueprint.md``, ``blueprint.json`` and the manifest.

In order: the course's code, name and language; with a level, the course's definition of it
(``level_text``); the kind's structure, the very section ``forge exam stats`` prints
(``stats.structure``); the scope; the themes in scope; the candidate patterns; per chapter in
scope, its title, notation and what is out of scope; then the docs to read: the latest paper of
the kind (subject and correction), the reference card, the labs by variant.

The chapters in scope are ``chapters`` when given, else those of the kind's themes. The
candidates are the patterns of those chapters (and of ``sources`` when given) that are not
``out_of_scope``, in ``stats.scope_patterns`` order; each gives its id, kind, chapter, title,
frequency per kind of paper (or its source), items and mean points, ``TD: n`` with the sheet
exercises, a ``not in this year's slides`` mark, ``used: <dir>`` for the last exams using it,
its description, its first ``PITFALLS`` pitfalls and its refs. An ``out_of_scope`` pattern is
listed with its chapter's out-of-scope topics instead.

It reads course.yaml, the manifest, blueprint.json and the history, never the search index.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from forge.exam.stats import (
    check_scope,
    kind_papers,
    last_line,
    scope_line,
    scope_patterns,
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
    """The text ``forge exam brief`` prints; ValueError as ``stats.report`` (no blueprint, no
    paper of ``kind``, a chapter or a source the blueprint does not have) or for a level outside
    1-10."""
    from forge.course import level_text

    check_scope(course, chapters, sources)
    bp = course.blueprint
    assert bp is not None
    cfg = course.config
    papers = kind_papers(course, kind)
    out = [f"course {cfg.code} ({cfg.name}), language {cfg.language}"]
    if level is not None:
        out.append(f"difficulty {level}/10: {level_text(cfg, level)}")
    out += ["", *structure(course, kind)]
    scoped = bool(chapters or sources)
    out += [scope_line(chapters, sources) if scoped else "scope: the whole course", ""]
    themes = scoped_themes(course, kind, chapters)
    out += theme_lines(themes, len(papers))
    in_scope = sorted(set(chapters) if chapters else {c for _, t in themes for c in t.chapters})

    used, last = used_marks(recent)
    out += ["", ("patterns in scope (chapter, id, kind: title; frequency per kind of paper: papers with "
                 "it / papers of the kind, or the source of a pattern no paper asks; items, mean points"
                 + ("; used by the last exams" if last else "") + "):")]
    for p, freq in scope_patterns(course, kind, in_scope, sources):
        if p.out_of_scope:
            continue
        facts = [freq]
        if p.occurrences:
            n = len(p.occurrences)
            facts.append(f"{n} item{'s' if n > 1 else ''} ~{sum(o.points for o in p.occurrences) / n:g} pt")
        if p.td_refs:
            facts.append(f"TD: {len(p.td_refs)} ({', '.join(p.td_refs)})")
        if not p.in_slides:
            facts.append("not in this year's slides")
        if used.get(p.id):
            facts.append(f"used: {', '.join(used[p.id])}")
        out += [f"  ch{p.chapter} {p.id} ({p.kind}): {p.title}", f"    {' · '.join(facts)}",
                f"    description: {p.description}"]
        if p.pitfalls:
            out.append(f"    pitfalls: {' | '.join(p.pitfalls[:PITFALLS])}")
        if p.refs:
            out.append(f"    refs: {'; '.join(p.refs)}")
    if last:
        out.append(last_line(last))

    info_of = {c.n: c for c in bp.chapters}
    out += ["", ("chapters in scope (notation: the slides' symbols; out of scope: topics the course no "
                 "longer teaches and patterns marked out_of_scope):")]
    for n in in_scope:
        info = info_of.get(n)
        out.append(f"  ch{n} {info.title if info else ''}".rstrip())
        if info and info.notation:
            out += ["    notation:", *(f"      - {item}" for item in info.notation)]
        dropped = (info.out_of_scope if info else []) + [
            f"pattern {p.id}" for p in bp.patterns if p.chapter == n and p.out_of_scope]
        if dropped:
            out.append(f"    out of scope: {'; '.join(dropped)}")

    out += ["", *_docs_to_read(course, kind, papers)]
    return "\n".join(out) + "\n"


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
