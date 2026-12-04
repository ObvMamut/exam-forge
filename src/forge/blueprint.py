"""Exam blueprint: recurring question patterns and exercise themes per chapter.

The blueprint is written by the ingest skill as ``blueprint.json`` next to
``course.yaml``. This module defines its schema, cross-checks it against the
source manifest, computes how often a pattern shows up in past exams, and renders
the human-readable ``blueprint.md``. ``forge blueprint inventory`` checks the ingest
skill's item inventory (a TSV it writes while reading the corrections) on its own, then
against the blueprint's occurrences.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NamedTuple

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from forge.course import Course

_KEBAB = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
TD_KINDS = ("td", "td_correction")  # an exercise sheet and its correction: what a td_ref names


class Occurrence(BaseModel):
    """One appearance of a pattern: item ``item`` of the correction ``doc``."""

    doc: str
    item: str
    points: float


class Pattern(BaseModel):
    """One skill a student must have.

    ``source`` is ``exams`` for a skill the past papers ask (its ``occurrences``),
    ``slides`` for one this year's slides teach but no paper asks (no occurrences) and ``td``
    for one only the exercise sheets practise (no occurrences, at least one ``td_ref``).
    ``td_refs`` are the sheet exercises that practise the skill, whatever its source:
    ``"<doc id>#<exercise number as printed>"``, e.g. ``"td-03#2"`` or ``"td-03#4b"``, the doc
    a ``td`` or ``td_correction`` of the manifest. They never count in a paper frequency.
    ``in_slides`` is false when no slide teaches it; ``out_of_scope`` marks a skill the
    course no longer covers.
    """

    id: str
    kind: Literal["question", "code"]
    chapter: int
    title: str
    description: str
    examples: list[str] = Field(default_factory=list)
    occurrences: list[Occurrence] = Field(default_factory=list)
    pitfalls: list[str] = Field(default_factory=list)
    refs: list[str] = Field(default_factory=list)
    source: Literal["exams", "slides", "td"] = "exams"
    td_refs: list[str] = Field(default_factory=list)
    in_slides: bool = True
    out_of_scope: bool = False


class ChapterInfo(BaseModel):
    """A chapter; ``notation`` lists the slides' symbols, ``out_of_scope`` the topics
    they mark as outside the syllabus."""

    n: int
    title: str
    doc_ids: list[str] = Field(default_factory=list)
    notation: list[str] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)


class Theme(BaseModel):
    """A recurring exercise theme; ``occurrences`` are exam_correction doc ids."""

    id: str
    title: str
    kinds: list[str] = Field(default_factory=list)
    points_range: tuple[float, float]
    chapters: list[int] = Field(default_factory=list)
    occurrences: list[str] = Field(default_factory=list)


class Blueprint(BaseModel):
    course: str
    chapters: list[ChapterInfo]
    exercise_themes: list[Theme] = Field(default_factory=list)
    patterns: list[Pattern] = Field(default_factory=list)


def _corrections(course: Course) -> dict[str, str | None]:
    """Map each exam_correction doc id to its ``meta['exam_kind']`` (or None)."""
    return {
        d.id: d.meta.get("exam_kind")
        for d in course.manifest.docs
        if d.kind == "exam_correction"
    }


def validate_blueprint(bp: Blueprint, course: Course) -> list[str]:
    """Return human-readable errors; an empty list means the blueprint is sound."""
    errors: list[str] = []
    kinds = {d.id: d.kind for d in course.manifest.docs}
    corrections = _corrections(course)

    def check_doc(doc: str, where: str) -> None:
        if doc not in kinds:
            errors.append(f"{where}: unknown doc id {doc!r}")
        elif kinds[doc] != "exam_correction":
            errors.append(
                f"{where}: doc {doc!r} is a {kinds[doc]!r}, expected 'exam_correction'"
            )

    seen: set[str] = set()
    for p in bp.patterns:
        if p.id in seen:
            errors.append(f"duplicate pattern id {p.id!r}")
        seen.add(p.id)
        if not _KEBAB.match(p.id):
            errors.append(f"pattern id {p.id!r} is not kebab-case")
        if p.source == "slides" and p.occurrences:
            errors.append(
                f"pattern {p.id!r} has source 'slides' but lists occurrences: "
                "a slides pattern is one no paper asks"
            )
        if p.source == "td":
            if p.occurrences:
                errors.append(
                    f"pattern {p.id!r} has source 'td' but lists occurrences: "
                    "a td pattern is one no paper asks"
                )
            if not p.td_refs:
                errors.append(f"pattern {p.id!r} has source 'td' but no td_ref (an exercise of a sheet)")
        for occ in p.occurrences:
            check_doc(occ.doc, f"pattern {p.id!r} occurrence {occ.item}")
        for ref in p.td_refs:
            where = f"pattern {p.id!r} td_ref {ref!r}"
            doc, sep, label = ref.partition("#")
            if not sep or not doc:
                errors.append(f"{where}: write '<doc id>#<exercise number>' (a doc id, then '#')")
            elif doc not in kinds:
                errors.append(f"{where}: unknown doc id {doc!r}")
            elif kinds[doc] not in TD_KINDS:
                errors.append(f"{where}: doc {doc!r} is a {kinds[doc]!r}, expected a td or td_correction")
            if sep and (not label or " " in label):
                errors.append(f"{where}: the exercise label must be non-empty and have no space")
    for t in bp.exercise_themes:
        for doc in t.occurrences:
            check_doc(doc, f"theme {t.id!r}")

    defined = {c.n for c in bp.chapters}
    referenced: dict[int, list[str]] = defaultdict(list)
    for p in bp.patterns:
        referenced[p.chapter].append(f"pattern {p.id!r}")
    for t in bp.exercise_themes:
        for n in t.chapters:
            referenced[n].append(f"theme {t.id!r}")
    for n in sorted(referenced):
        if n not in defined:
            errors.append(
                f"chapter {n} is referenced by {', '.join(referenced[n])} "
                "but not defined in 'chapters'"
            )
    for c in bp.chapters:
        for doc in c.doc_ids:
            if doc not in kinds:
                errors.append(f"chapter {c.n}: unknown doc id {doc!r}")

    used = {o.doc for p in bp.patterns for o in p.occurrences}
    used.update(doc for t in bp.exercise_themes for doc in t.occurrences)
    for doc, exam_kind in corrections.items():
        if doc not in used:
            errors.append(f"correction doc {doc!r} has no occurrence in the blueprint")
        if not exam_kind:
            errors.append(
                f"correction doc {doc!r} has no meta 'exam_kind' "
                "(needed to count exam frequencies)"
            )
    return errors


def frequency(
    bp: Blueprint, course: Course, pattern_id: str, exam_kind: str
) -> tuple[int, int]:
    """(# exams of ``exam_kind`` containing the pattern, # exams of that kind).

    An exam is an exam_correction doc whose ``meta['exam_kind']`` equals
    ``exam_kind``; several occurrences in one exam count once. A ``slides`` or ``td``
    pattern is in none; ``td_refs`` count for nothing.
    """
    pattern = next((p for p in bp.patterns if p.id == pattern_id), None)
    if pattern is None:
        raise ValueError(f"unknown pattern id {pattern_id!r}")
    exams = {doc for doc, k in _corrections(course).items() if k == exam_kind}
    if pattern.source != "exams":
        return 0, len(exams)
    hits = {o.doc for o in pattern.occurrences} & exams
    return len(hits), len(exams)


def _fmt_points(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".")


def exam_kinds(course: Course) -> list[str]:
    """The ``exam_kind`` values of the corrections: most papers first, then manifest order."""
    kinds = [k for k in _corrections(course).values() if k]
    return sorted(dict.fromkeys(kinds), key=lambda k: -kinds.count(k))


def render_markdown(bp: Blueprint, course: Course) -> str:
    """Patterns grouped by chapter, with a column per exam kind of the manifest.

    Within a chapter, patterns are ranked by their frequency in the kind with the
    most papers (``exam_kinds``). After them come, each only when non-empty, the
    chapter's "Notation", "Taught, never asked" (its ``slides`` and ``td`` patterns) and "Out of
    scope" (its ``out_of_scope`` topics, then its ``out_of_scope`` patterns).
    """
    chapters = {c.n: c for c in bp.chapters}
    by_chapter: dict[int, list[Pattern]] = defaultdict(list)
    for p in bp.patterns:
        by_chapter[p.chapter].append(p)
    kinds = exam_kinds(course)

    out = [f"# Blueprint — {bp.course}", ""]
    for n in sorted(set(chapters) | set(by_chapter)):
        chapter = chapters.get(n)
        patterns = by_chapter.get(n, [])
        heading = f"## Chapter {n}" + (f" — {chapter.title}" if chapter else "")
        out += [heading, ""]
        counts = {p.id: [frequency(bp, course, p.id, k) for k in kinds] for p in patterns}
        asked = [p for p in patterns if p.source == "exams" and not p.out_of_scope]
        taught = [p for p in patterns if p.source != "exams" and not p.out_of_scope]
        dropped = [p for p in patterns if p.out_of_scope]
        notation = chapter.notation if chapter else []
        topics = chapter.out_of_scope if chapter else []
        asked_lines = _ranked_lines(asked, kinds, counts)
        if asked_lines:
            out += [*asked_lines, ""]
        sections = {
            "Notation": [f"- {item}" for item in notation],
            "Taught, never asked": _ranked_lines(taught, kinds, counts),
            "Out of scope": [f"- {topic}" for topic in topics] + _ranked_lines(dropped, kinds, counts),
        }
        for title, lines in sections.items():
            if lines:
                out += [f"### {title}", "", *lines, ""]
    return "\n".join(out).rstrip("\n") + "\n"


def _ranked_lines(
    group: list[Pattern], kinds: list[str], counts: dict[str, list[tuple[int, int]]]
) -> list[str]:
    """``group``'s lines, most frequent in the first exam kind first."""
    order = sorted(group, key=lambda p: (-counts[p.id][0][0] if kinds else 0, p.id))
    return [_pattern_line(p, kinds, counts[p.id]) for p in order]


def _pattern_line(p: Pattern, kinds: list[str], counts: list[tuple[int, int]]) -> str:
    """``- **title** (Kind)``, the per-kind frequencies of an exam pattern, its mean
    points, a "not in this year's slides" tag, then its pitfalls."""
    line = f"- **{p.title}** ({p.kind.capitalize()})"
    if p.source == "exams" and kinds:
        line += " " + " · ".join(f"{k} {hits}/{total}" for k, (hits, total) in zip(kinds, counts))
    if p.source == "td":
        line += " · td"
    if p.occurrences:
        mean = sum(o.points for o in p.occurrences) / len(p.occurrences)
        line += f" · ~{_fmt_points(mean)} pt"
    if p.td_refs:
        line += f" · TD: {len(p.td_refs)}"
    if not p.in_slides:
        line += " · not in this year's slides"
    if p.pitfalls:
        line += " — " + "; ".join(p.pitfalls)
    return line


# --- the ingest skill's item inventory -----------------------------------------------


class InventoryRow(NamedTuple):
    """One numbered item of a past-paper correction, as the ingest skill lists it."""

    doc: str
    item: str
    points: float
    kind: str


def read_inventory(path: Path) -> list[InventoryRow]:
    """The rows of an inventory file: ``doc  item  points  kind``, tab-separated, one item
    per line (points may use a decimal comma; kind is ``question`` or ``code``)."""
    rows = []
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        cells = [cell.strip() for cell in line.split("\t")]
        if len(cells) != 4:
            raise ValueError(f"{path}:{n}: expected 4 tab-separated fields (doc, item, points, kind), got {len(cells)}")
        doc, item, points, kind = cells
        try:
            value = float(points.replace(",", "."))
        except ValueError:
            raise ValueError(f"{path}:{n}: points {points!r} is not a number") from None
        if kind not in ("question", "code"):
            raise ValueError(f"{path}:{n}: kind {kind!r} is not question or code")
        rows.append(InventoryRow(doc, item, value, kind))
    if not rows:
        raise ValueError(f"{path}: no item")
    return rows


def _number(text: str) -> tuple[int, str]:
    return (int(text), "") if text.isdigit() else (sys.maxsize, text)


def inventory_report(rows: list[InventoryRow]) -> tuple[list[str], list[str]]:
    """(one line per doc and exercise: its items, points and the item numbers missing from
    its sequence, an ``n.m`` item being item m of exercise n; the errors: rows given twice)."""
    exercises: dict[tuple[str, str], list[InventoryRow]] = defaultdict(list)
    for row in rows:
        exercises[row.doc, row.item.split(".", 1)[0]].append(row)
    lines = []
    for doc, ex in sorted(exercises, key=lambda key: (key[0], _number(key[1]))):
        items = exercises[doc, ex]
        points = sum(row.points for row in items)
        line = f"{doc} exercise {ex}: {len(items)} item{'s' if len(items) > 1 else ''}, {_fmt_points(points)} pt"
        numbers = {int(m) for _, _, m in (row.item.partition(".") for row in items) if m.isdigit()}
        gaps = sorted(set(range(1, max(numbers, default=0) + 1)) - numbers)
        if gaps:
            line += ", missing: " + ", ".join(f"{ex}.{m}" for m in gaps)
        lines.append(line)
    keys = [(row.doc, row.item) for row in rows]
    twice = sorted({key for key in keys if keys.count(key) > 1})
    return lines, ([f"given twice: {', '.join(f'{d} {i}' for d, i in twice)}"] if twice else [])


def coverage_errors(bp: Blueprint, rows: list[InventoryRow]) -> list[str]:
    """How the blueprint's occurrences differ from the inventory: every inventory row must
    be exactly one occurrence of a pattern of the same kind, and nothing else."""
    kinds = {(row.doc, row.item): row.kind for row in rows}
    occurrences = [(o.doc, o.item, p.kind) for p in bp.patterns for o in p.occurrences]
    keys = [(doc, item) for doc, item, _ in occurrences]
    lists = {
        "missing from the blueprint": set(kinds) - set(keys),
        "not in the inventory": set(keys) - set(kinds),
        "in more than one occurrence": {key for key in keys if keys.count(key) > 1},
        "of another kind than in the inventory": {
            (doc, item) for doc, item, kind in occurrences if kinds.get((doc, item), kind) != kind
        },
    }
    return [f"{what}: {', '.join(f'{d} {i}' for d, i in sorted(found))}" for what, found in lists.items() if found]


def _cmd_blueprint_inventory(args: argparse.Namespace) -> int:
    try:
        rows = read_inventory(Path(args.inventory))
        bp = None
        if args.course:
            path = Path(args.course) / "blueprint.json"
            bp = Blueprint.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    lines, errors = inventory_report(rows)
    if bp is not None:
        errors += coverage_errors(bp, rows)
    for line in lines:
        print(line)
    for err in errors:
        print(f"error: {err}", file=sys.stderr)
    if errors:
        return 1
    if bp is not None:
        print(f"coverage OK: {len(rows)} items, each one occurrence of a pattern of its kind")
    return 0


def _cmd_blueprint_md(args: argparse.Namespace) -> int:
    from forge.course import load_course

    course_dir = Path(args.course_dir)
    try:
        course = load_course(course_dir)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if course.blueprint is None:
        print(f"error: {course_dir / 'blueprint.json'} not found", file=sys.stderr)
        return 1
    target = course_dir / "blueprint.md"
    target.write_text(render_markdown(course.blueprint, course), encoding="utf-8")
    print(target)
    return 0


def _cmd_course_check(args: argparse.Namespace) -> int:
    from forge.course import check_course, course_warnings, load_course

    warnings: list[str] = []
    try:
        course = load_course(Path(args.course_dir))
        errors = check_course(course)
        warnings = course_warnings(course)
    except (OSError, ValueError) as exc:
        errors = [str(exc)]
    for warning in warnings:
        print(f"warning: {warning}", file=sys.stderr)
    for err in errors:
        print(f"error: {err}", file=sys.stderr)
    if errors:
        return 1
    print("course OK")
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    course = sub.add_parser("course", help="course configuration commands")
    course_sub = course.add_subparsers(dest="course_command", metavar="<subcommand>", required=True)
    check = course_sub.add_parser(
        "check", help="validate course.yaml, the manifest and blueprint.json"
    )
    check.add_argument("course_dir", help="course directory")
    check.set_defaults(func=_cmd_course_check)

    blueprint = sub.add_parser("blueprint", help="blueprint commands")
    bp_sub = blueprint.add_subparsers(dest="blueprint_command", metavar="<subcommand>", required=True)
    md = bp_sub.add_parser("md", help="write blueprint.md from blueprint.json")
    md.add_argument("course_dir", help="course directory")
    md.set_defaults(func=_cmd_blueprint_md)
    inv = bp_sub.add_parser(
        "inventory",
        help="check the ingest skill's item inventory: points and missing numbers per exercise; "
        "with --course, that it matches the blueprint's occurrences",
    )
    inv.add_argument("inventory", help="tab-separated file: doc, item, points, kind (question or code)")
    inv.add_argument(
        "--course", metavar="DIR",
        help="also check that each item is exactly one occurrence, of its kind, in DIR/blueprint.json",
    )
    inv.set_defaults(func=_cmd_blueprint_inventory)
