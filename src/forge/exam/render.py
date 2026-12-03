"""``forge render``: compile an exam's blank paper, correction and hints with XeLaTeX.

The exam directory holds ``exam.py`` and ``spec.yaml`` (see ``forge verify``).
``render_exam`` rebuilds the values ``v`` with ``run_build``, fills
``templates/exam.tex.j2`` (``hints.tex.j2`` for the hints sheet) and runs ``latexmk``
in ``exam_dir/build/``; the PDF is copied to ``exam_dir/<which>.pdf``: ``sujet`` (the
blank paper), ``corrige`` (a solution box, with the marking scheme, under every item)
and ``indices`` (the paper's header, then each item's head and hint).

``forge render`` (the CLI) first checks that the last ``forge verify`` passed on these
very sources and course (``check_verified``), then builds once and refuses values that
differ from the ones verify checked (``verified_build``).

Spec text is LaTeX already and is rendered as is. Plain strings (course header,
labels, the ``tex`` filter on data values) are escaped.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import jinja2

from forge.course import exam_labels, load_course
from forge.exam.spec import Code, ExamSpec, Figure, Question, Text, item_numbers, load_spec
from forge.exam.textfmt import make_env, tex
from forge.exam.verify import (
    EXAM_FILES,
    LOG_NAME,
    STATE_NAME,
    BuildError,
    changed_values,
    load_state,
    run_build,
    source_hashes,
)

if TYPE_CHECKING:
    from forge.course import Course

Which = Literal["sujet", "corrige", "indices"]
LATEX_TIMEOUT = 300.0  # seconds
LOG_TAIL = 30
REFCARD = "refcard.pdf"
SPACE_CM = {"S": 3, "M": 6, "L": 10}
# babel takes language names, not ISO codes; any other code typesets as English.
BABEL = {
    "fr": "french", "en": "english", "de": "ngerman", "es": "spanish",
    "it": "italian", "pt": "portuguese", "nl": "dutch",
}
PAGES_LABEL = "LastPage"  # the lastpage package's: the sujet's last page, reference card included


class RenderError(Exception):
    """LaTeX could not produce the PDF; the message carries the end of the log."""


def academic_year(today: date) -> str:
    """The academic year starting on September 1st: 2026-12-02 gives ``2026-2027``."""
    start = today.year if today.month >= 9 else today.year - 1
    return f"{start}-{start + 1}"


def _points(x: float, language: str) -> str:
    s = f"{x:f}".rstrip("0").rstrip(".")
    return s.replace(".", ",") if language == "fr" else s


def _fill(template: str, **placeholders: str) -> str:
    """Escape a plain-text ``template`` and substitute its ``{name}`` placeholders.

    ``placeholders`` values are inserted verbatim (LaTeX), after escaping.
    """
    marks = {name: f"\x00{name}\x00" for name in placeholders}
    for name, mark in marks.items():
        template = template.replace("{" + name + "}", mark)
    out = tex(template)
    for name, mark in marks.items():
        out = out.replace(mark, placeholders[name])
    return out


def _header(
    course: Course, spec: ExamSpec, today: date, pages: str | None, which: Which = "sujet"
) -> dict[str, str]:
    """The header block; ``pages`` is the sujet's page count text (``None``: no pages line).

    The sujet states it as its own count (``pages_line``), the corrigé as the paper's
    (``corrige_pages_line``).
    """
    fmt = course.config.formats.get(spec.kind)
    if fmt is None:
        raise RenderError(
            f"course {course.config.code} has no exam format {spec.kind!r} "
            f"(known: {', '.join(course.config.formats)})"
        )
    labels = exam_labels(course.config)
    pages_key = "pages_line" if which == "sujet" else "corrige_pages_line"
    h = fmt.header
    header = {
        "course_line": tex(h["course_line"]),
        "year": _fill(h["year_label"], year=academic_year(today)),
        "title": tex(h["title"]),
        "rules": tex(h["rules"]),
        "duration_line": _fill(labels["duration_line"], d=tex(fmt.duration)),
        "pages_line": _fill(labels[pages_key], n=pages) if pages else "",
        "id_line": tex(h["id_line"]) if h.get("id_line") else "",
    }
    return header


def _blocks(
    spec: ExamSpec, labels: dict[str, str], language: str, render: Any, which: Which = "sujet"
) -> list[dict[str, Any]]:
    """The exercises as the template prints them; an item holds only what ``which`` shows.

    Every item has its head, prompt and answer space; the solution, code, ref, trap and
    marking come only with ``corrige``, the hint only with ``indices``.
    """
    numbers = {id(item): n for n, item in item_numbers(spec)}
    exercises: list[dict[str, Any]] = []
    for i, ex in enumerate(spec.exercises, start=1):
        blocks: list[dict[str, Any]] = []
        for item in ex.body:
            if isinstance(item, Text):
                blocks.append({"kind": "text", "body": render(item.body), "keep_with_next": item.keep_with_next})
            elif isinstance(item, Figure):
                blocks.append(
                    {
                        "kind": "figure",
                        "path": item.path,
                        "caption": render(item.caption),
                        "width": f"{item.width:g}",
                        "keep_with_next": item.keep_with_next,
                    }
                )
            else:
                assert isinstance(item, (Question, Code))
                word = labels["code" if isinstance(item, Code) else "question"]
                head = f"{word} {numbers[id(item)]} ({_points(item.points, language)} {labels['points']})"
                block = {
                    "kind": "item",
                    "head": head + _colon(language),
                    "prompt": render(item.prompt),
                    "space": SPACE_CM[item.space],
                }
                if which == "corrige":
                    block |= {
                        "solution": render(item.solution),
                        "code": item.code.rstrip("\n") if isinstance(item, Code) else "",
                        "ref": render(item.ref),
                        "trap": render(item.trap) if item.trap else "",
                        "marking": [
                            {"what": render(m.for_), "points": _points(m.points, language)}
                            for m in item.marking
                        ],
                    }
                elif which == "indices":
                    block["hint"] = render(item.hint) if item.hint else ""
                blocks.append(block)
        exercises.append(
            {
                "number": i,
                "title": render(ex.title),
                "points": _points(ex.points, language),
                "intro": render(ex.intro),
                "blocks": blocks,
            }
        )
    for ex in exercises:
        _chains(ex, which)
    return exercises


def _chains(ex: dict[str, Any], which: Which) -> None:
    """Mark what the template keeps on one page, measured together before it is typeset.

    A run of ``keep_with_next`` blocks and the block after it form a chain: its first
    block gets ``chain`` (the blocks) and ``chain_space`` (the answer space of a sujet item
    ending it), the others ``chained``, so that no page break falls inside. The flag on
    an exercise's last block is dropped: a chain never crosses into the next exercise.
    ``ex["lead"]`` is what the exercise heading stays with: its first chain, or its first
    item (with its answer space in the sujet, its solution box in the correction).
    """
    blocks = ex["blocks"]
    for k, b in enumerate(blocks):  # items have no flag; the last block keeps with nothing
        b["keep_with_next"] = bool(b.get("keep_with_next")) and k < len(blocks) - 1
    for k, b in enumerate(blocks):
        b["chained"] = k > 0 and blocks[k - 1]["keep_with_next"]
        b["chain"] = []
        if b["keep_with_next"] and not b["chained"]:
            end = k
            while end < len(blocks) - 1 and blocks[end]["keep_with_next"]:
                end += 1
            b["chain"] = blocks[k : end + 1]
        last = (b["chain"] or [b])[-1]
        b["chain_space"] = last.get("space", 0) if which == "sujet" and last["kind"] == "item" else 0
    first = blocks[0] if blocks else None
    if first is not None and first["chain"]:
        ex["lead"], ex["lead_space"] = first["chain"], first["chain_space"]
    elif first is not None and which != "indices" and first["kind"] == "item":
        ex["lead"], ex["lead_space"] = [first], first["space"] if which == "sujet" else 0
    else:
        ex["lead"], ex["lead_space"] = [], 0


def _colon(language: str) -> str:
    return " :" if language == "fr" else ":"


def _labels(course: Course) -> dict[str, str]:
    """The exam's words, escaped for LaTeX."""
    return {k: tex(w) for k, w in exam_labels(course.config).items()}


def printed_exercises(spec: ExamSpec, course: Course, v: dict[str, Any], which: Which) -> list[dict[str, Any]]:
    """The exercises as ``which`` prints them, every text templated with the values ``v``.

    ``forge exam sit`` builds the solver's paper from the ``sujet`` ones: what a
    student reads, nothing more (see ``_blocks``).
    """
    spec_env = make_env()  # guarded: data strings must use | tex

    def render(text: str) -> str:
        return spec_env.from_string(text).render(v=v)

    return _blocks(spec, _labels(course), course.config.language, render, which)


def build_tex(
    exam_dir: Path,
    course: Course,
    which: Which,
    today: date | None = None,
    *,
    values: dict[str, Any] | None = None,
    refcard: str | None = None,
    sujet_pages: int | None = None,
) -> str:
    """The LaTeX source of ``which``; ``values`` defaults to ``run_build(exam_dir)``.

    The pages line states the number of pages of the *sujet*, the reference card
    appended to it included: the sujet counts them itself (``\\pageref{LastPage}``);
    the corrigé and the hints print ``sujet_pages``, and have no pages line when it is
    not given, as their own page count would be wrong.
    """
    exam_dir = Path(exam_dir)
    spec = load_spec(exam_dir / "spec.yaml")
    v = run_build(exam_dir) if values is None else values
    language = course.config.language
    labels = _labels(course)
    pages = rf"\pageref{{{PAGES_LABEL}}}" if which == "sujet" else (
        str(sujet_pages) if sujet_pages is not None else None
    )
    env = make_env(jinja2.PackageLoader("forge", "templates"), guard=False)
    template = "hints.tex.j2" if which == "indices" else "exam.tex.j2"
    subtitle = {"sujet": "", "corrige": labels["correction"], "indices": labels["hints"]}[which]
    return env.get_template(template).render(
        babel=BABEL.get(language, "english"),
        corrige=which == "corrige",
        subtitle=subtitle,
        colon=_colon(language),
        header=_header(course, spec, today or date.today(), pages, which),
        labels=labels,
        exercises=printed_exercises(spec, course, v, which),
        refcard=refcard,
    )


def check_verified(exam_dir: Path, course_dir: Path | None = None) -> dict[str, Any]:
    """The state of the last verify; ``RenderError`` unless it is OK and still holds.

    ``verify.log`` must report OK, and ``verify.state`` (written only by an OK verify)
    must exist. Every source verify read (exam.py, spec.yaml, then course.yaml and
    blueprint.json of the course it checked) must hash as it did then, and
    ``course_dir``, when given, must be that course.
    """
    exam_dir = Path(exam_dir)
    log = exam_dir / LOG_NAME
    if not log.is_file():
        raise RenderError(f"{log} not found: run forge verify first")
    lines = log.read_text(encoding="utf-8").splitlines()
    if not (lines and lines[0].startswith("OK:")):
        raise RenderError(f"{log} reports errors: fix them and run forge verify first")
    try:
        state = load_state(exam_dir)
    except FileNotFoundError:
        raise RenderError(
            f"{exam_dir / STATE_NAME} not found: {LOG_NAME} was not written by an OK "
            "forge verify; run forge verify first"
        ) from None
    except ValueError as exc:
        raise RenderError(f"{exc}: run forge verify first") from None
    checked = Path(state["course_dir"])
    if course_dir is not None and Path(course_dir).resolve() != checked:
        raise RenderError(
            f"{exam_dir} was verified against the course {checked}, not {Path(course_dir).resolve()}: "
            "run forge verify with this --course first"
        )
    now = source_hashes(exam_dir, checked)
    for name, digest in state["hashes"].items():
        if now.get(name) != digest:
            src = (exam_dir if name in EXAM_FILES else checked) / name
            raise RenderError(f"{src} changed after {LOG_NAME}: run forge verify first")
    return state


def verified_build(exam_dir: Path, course_dir: Path) -> tuple[dict[str, Any], Course, dict[str, Any]]:
    """The verify state, the course and a fresh build's values of a verified exam.

    ``RenderError`` unless the last verify still holds (``check_verified``) and
    ``build()`` gives exactly the values it checked.
    """
    state = check_verified(exam_dir, course_dir)
    course = load_course(Path(course_dir))
    values = run_build(exam_dir)
    changed = changed_values(state, values)
    if changed:
        raise RenderError(
            "build() is not deterministic: it gave other values than at verify for "
            f"{', '.join(changed)}. Draw all randomness from np.random.default_rng(SEED), "
            "read no clock, never iterate a set; then run forge verify again"
        )
    return state, course, values


def refcard_pdf(course: Course) -> Path | None:
    """The reference card students get with the paper (``forge split`` writes it), if any."""
    card = course.dir / REFCARD
    return card if card.is_file() else None


def render_exam(
    exam_dir: Path,
    course: Course,
    which: Which,
    today: date | None = None,
    *,
    values: dict[str, Any] | None = None,
    sujet_pages: int | None = None,
) -> Path:
    """Compile ``exam_dir/<which>.pdf`` and return its path.

    ``values`` are the exam values (``run_build`` is called if omitted); pass
    them to render several PDFs from a single build.

    The corrigé and the hints state the page count of the sujet. Pass ``sujet_pages``
    (see ``sujet_page_count``); if it is omitted the sujet is rendered first, with the
    same values, and its count is used (so ``sujet.pdf`` is rewritten as a side effect).
    The reference card is appended to the sujet and the corrigé.
    """
    exam_dir = Path(exam_dir).resolve()
    if which != "sujet" and sujet_pages is None:
        if values is None:
            values = run_build(exam_dir)
        render_exam(exam_dir, course, "sujet", today, values=values)
        sujet_pages = sujet_page_count(exam_dir)
    (exam_dir / f"{which}.pdf").unlink(missing_ok=True)  # a failed render leaves no old PDF
    build = exam_dir / "build"
    build.mkdir(exist_ok=True)
    card_src = refcard_pdf(course)
    card_name = None
    if card_src is not None and which != "indices":
        shutil.copyfile(card_src, build / REFCARD)
        card_name = REFCARD
    source = build_tex(
        exam_dir, course, which, today, values=values, refcard=card_name, sujet_pages=sujet_pages
    )
    (build / f"{which}.tex").write_text(source, encoding="utf-8")
    log = build / f"{which}.log"
    log.unlink(missing_ok=True)
    cmd = ["latexmk", "-xelatex", "-interaction=nonstopmode", "-halt-on-error", f"{which}.tex"]
    try:
        proc = subprocess.run(
            cmd, cwd=build, capture_output=True, text=True, timeout=LATEX_TIMEOUT
        )
    except FileNotFoundError as exc:
        raise RenderError("latexmk not found: install TeX Live (xelatex, latexmk)") from exc
    except subprocess.TimeoutExpired as exc:
        raise RenderError(f"{which}: latexmk timeout after {LATEX_TIMEOUT:g}s") from exc
    pdf = build / f"{which}.pdf"
    if proc.returncode != 0 or not pdf.is_file():
        raise RenderError(f"{which}: latexmk failed\n{_tail(log, proc)}")
    out = exam_dir / f"{which}.pdf"
    shutil.copyfile(pdf, out)
    return out


def sujet_page_count(exam_dir: Path) -> int:
    """Pages of the last compiled sujet, the reference card included, from its ``.aux``."""
    aux = Path(exam_dir) / "build" / "sujet.aux"
    text = aux.read_text(encoding="utf-8", errors="replace") if aux.is_file() else ""
    m = re.search(rf"\\newlabel\{{{PAGES_LABEL}\}}\{{\{{[^}}]*\}}\{{(\d+)\}}", text)
    if m is None:
        raise RenderError(f"{aux}: no {PAGES_LABEL} label: render the sujet first")
    return int(m.group(1))


def _tail(log: Path, proc: subprocess.CompletedProcess[str]) -> str:
    """Last lines of the TeX log; of latexmk's output if the log shows no TeX error.

    A failure of ``xdvipdfmx`` (the PDF step) never reaches the TeX log.
    """
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines() if log.is_file() else []
    if not any(line.startswith("!") for line in lines):
        lines = (proc.stdout + proc.stderr).splitlines()
    return "\n".join(lines[-LOG_TAIL:])


def _cmd_render(args: argparse.Namespace) -> int:
    import yaml

    exam_dir = Path(args.exam_dir)
    if not exam_dir.is_dir():
        print(f"error: {exam_dir} is not a directory", file=sys.stderr)
        return 1
    try:
        _, course, values = verified_build(exam_dir, Path(args.course))  # one build for every PDF
        print(render_exam(exam_dir, course, "sujet", values=values))
        pages = sujet_page_count(exam_dir)  # the corrigé and the hints state the sujet's count
        print(render_exam(exam_dir, course, "corrige", values=values, sujet_pages=pages))
        spec = load_spec(exam_dir / "spec.yaml")
        if any(item.hint for _, item in item_numbers(spec)):
            print(render_exam(exam_dir, course, "indices", values=values, sujet_pages=pages))
        else:  # an exam written before hints existed
            (exam_dir / "indices.pdf").unlink(missing_ok=True)
            print("note: spec.yaml has no hint: indices.pdf not written", file=sys.stderr)
    except (OSError, ValueError, yaml.YAMLError, BuildError, RenderError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser(
        "render", help="compile sujet.pdf, corrige.pdf and indices.pdf (hints) of an exam with XeLaTeX"
    )
    p.add_argument("exam_dir", help="exam directory holding exam.py and spec.yaml")
    p.add_argument("--course", default="course", help="course directory (default: ./course)")
    p.set_defaults(func=_cmd_render)
