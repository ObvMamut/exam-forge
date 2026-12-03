"""``forge exam sit``: a fresh claude sits the blank paper; its answers are scored.

The solver must never see the correction. ``prepare_paper`` fills a new temporary
folder, outside the exam directory, the other exams and the course workspace, with
``paper.md`` (from the same templated text as ``sujet.pdf``: per exercise its title,
intro, text items, figure captions, then each item's head and prompt; page-layout
commands left out), the figures as PNG (``pdftoppm``), ``refcard.txt`` (the text of the
reference card ``forge render`` appends to the paper, when the course has one) and
``ANSWER_FORMAT.md``. ``claude -p`` runs there on the subscription login
(``forge.run.child_env``) with the Read and Glob tools only, confined to that folder
(``--restricted``), with no MCP server, no skill and no settings file, and replies with
one JSON object ``{"<n.m>": {"value": number|null, "text": str, "code": str|null}}``
(plus ``"values": {"<label>": number}`` for a Question with several ``answers``).

``score`` compares the answers with the verified exam: a Question's value (or each named
value) matches when it is within ``REL`` or ``ABS`` of its key, or read as the other form
of a proportion (``_readings``: ÷100 against a fraction key, ×100 against a percent key)
within ``REL`` of it; a Code item
matches when every one of its checks passes with the solver's ``code`` in place of the
reference code (``verify.run_solver_code``: verify's runner, under verify's limits);
anything else is left for review.

Each run is kept: ``sit-<k>.reply.txt``, ``sit-<k>.json``, ``sit-<k>.log``; ``sit.json``,
``sit.log`` and ``sit.reply.txt`` are the last run's. A sit from before runs were
numbered (a ``sit.json`` without ``run``) is kept as ``sit-0.*``. Every input is checked
before any file is written (the reply, the verified exam, the course): a refused sit
changes nothing, and the last sit's files are replaced only once the new run is written.
``sit.json`` records who answered (``claude``, or ``reply`` for a file given with
``--reply``), the verify ``hashes`` and, for a ``claude`` run, its ``fingerprint`` (of
scheme ``FINGERPRINT_VERSION``): the files the solver read plus the answer keys and
checks it was scored on. ``forge history add`` counts the exam as sat when the verified
exam still has those hashes (nothing changed at all) or that fingerprint (only edits the
solver could not see: a solution, a marking line, a hint, a ref, a trap, a page break).
An exam that ``selfcheck.predates_marking`` cannot be sat.
"""

from __future__ import annotations

import ast
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from forge.exam.selfcheck import asks_for_proportion, predates_marking
from forge.exam.spec import Code, ExamSpec, Question, item_numbers, load_spec, same_label
from forge.exam.textfmt import render_text
from forge.exam.verify import BuildError, evaluate_answers, run_solver_code
from forge.run import child_env

if TYPE_CHECKING:
    from forge.course import Course

Source = Literal["claude", "reply"]  # who answered: the solver, or a file given with --reply
SIT_JSON = "sit.json"
SIT_LOG = "sit.log"
REPLY_NAME = "sit.reply.txt"  # the solver's raw reply, for reading and re-scoring
# What ``fingerprint`` hashes; a record of another scheme (none: the first one) is
# judged by its verify hashes alone.
FINGERPRINT_VERSION = 2
REL, ABS = 0.02, 0.006  # a value matches the answer within either
SIT_TIMEOUT = 540.0  # seconds: under the 10 minutes a Claude Code Bash call may last
SOLVER_TOOLS = ("Read", "Glob")
FIGURE_DPI = "150"
PROMPT = (
    "You are a student sitting a written exam. The paper is paper.md in the current folder; "
    "the figures it shows are in figures/ and, when there is one, refcard.txt is the reference "
    "card you may use. Read paper.md, every figure and ANSWER_FORMAT.md, then answer every item "
    "as a well-prepared student would, from the paper and the reference card only. Reply with "
    'only one JSON object, {"<n.m>": {"value": number|null, "text": string, "code": string|null}}, '
    'with "values": {"<name>": number} for the items ANSWER_FORMAT.md lists with named values, '
    "as ANSWER_FORMAT.md describes, and no other text."
)
# Page layout: no meaning for the solver, and no reason to sit the paper again.
_DIMENSION = (
    r"\s*-?(?:\d+(?:[.,]\d+)?\s*(?:pt|cm|mm|em|ex|in|bp|pc|dd|cc|sp|mu)"
    r"|(?:\d+(?:[.,]\d+)?\s*)?\\(?:baselineskip|textheight|textwidth|linewidth|columnwidth|parskip))\s*"
)
_LAYOUT = re.compile(
    r"\\(?:newpage|clearpage|cleardoublepage|pagebreak|nopagebreak|linebreak|nolinebreak|goodbreak|"
    r"filbreak|smallskip|medskip|bigskip|vfill|noindent)(?![A-Za-z])(?:\[[^\]]*\])?"
    r"|\\(?:vspace|enlargethispage|needspace|Needspace)\*?\{[^{}]*\}"
    # any command whose arguments are all lengths: \hspace{1cm}, \rule{0pt}{2cm}, an author's \gap{12cm}
    rf"|\\[A-Za-z]+\*?(?:\{{{_DIMENSION}\}})+"
    rf"|(?<=\\\\)\[{_DIMENSION}\]"  # \\[6pt]: the line break stays, its space goes
)
_TAIL = 20  # lines of claude's output quoted when it fails


class SitError(Exception):
    """The sit could not run; the message says why."""


# --- the solver's folder -----------------------------------------------------------


def paper_markdown(spec: ExamSpec, course: Course, values: dict[str, Any]) -> tuple[str, list[str]]:
    """``paper.md`` and the spec paths of its figures, in order (``figures/fig<k>.png``).

    Built from ``render.printed_exercises(..., "sujet")``: the text a student reads,
    values filled in, never a solution, code, check, ref, trap, marking, hint or answer.
    """
    from forge.course import exam_labels
    from forge.exam.render import printed_exercises

    words = exam_labels(course.config)
    header = course.config.formats[spec.kind].header
    duration = words["duration_line"].replace("{d}", course.config.formats[spec.kind].duration)
    colon = " :" if course.config.language == "fr" else ":"
    out = [f"# {header['title']}", "", duration, "", header["rules"], ""]
    figures: list[str] = []
    for ex in printed_exercises(spec, course, values, "sujet"):
        title = strip_layout(ex["title"]).strip()
        out += [f"## {words['exercise']} {ex['number']}{colon} {title} ({ex['points']} {words['points']})", ""]
        if intro := strip_layout(ex["intro"]).strip():
            out += [intro, ""]
        for block in ex["blocks"]:
            if block["kind"] == "text":
                if body := strip_layout(block["body"]).strip():
                    out += [body, ""]
            elif block["kind"] == "figure":
                figures.append(block["path"])
                caption = strip_layout(block["caption"]).strip()
                out += [f"![{caption}]({_figure_name(len(figures), block['path'])})", ""]
            else:
                out += [f"**{block['head']}** {strip_layout(block['prompt']).strip()}", ""]
    return "\n".join(out), figures


def strip_layout(text: str) -> str:
    """``text`` without page-layout commands (``\\newpage``, ``\\vspace{..}``, ``\\medskip``...,
    and any command whose arguments are all lengths, an author's own included): a line
    holding nothing else goes, every line loses its trailing spaces."""
    lines = []
    for line in text.splitlines():
        kept = _LAYOUT.sub("", line)
        if kept.strip() or not _LAYOUT.search(line):
            lines.append(re.sub(r"(?<=\S)[ \t]{2,}", " ", kept).rstrip() if kept != line else line.rstrip())
    return "\n".join(lines)


def _figure_name(k: int, path: str) -> str:
    suffix = Path(path).suffix.lower()
    return f"figures/fig{k}{'.png' if suffix == '.pdf' else suffix}"


def answer_format(spec: ExamSpec) -> str:
    """``ANSWER_FORMAT.md``: the JSON object to reply with, and the items to answer."""
    items = []
    for n, item in item_numbers(spec):
        if isinstance(item, Code):
            items.append(f"- `{n}`: code to write")
        elif item.answers:
            items.append(f"- `{n}`: question; give `values`: {', '.join(f'`{a.label}`' for a in item.answers)}")
        else:
            items.append(f"- `{n}`: question")
    return "\n".join([
        "# Answer format",
        "",
        "Reply with one JSON object and nothing else: one key per item of the paper, its number",
        "as a string, for example",
        "",
        "```json",
        '{"1.1": {"value": 12.75, "text": "...", "code": null},',
        ' "1.2": {"value": null, "values": {"mean": 4.5, "variance": 2.25}, "text": "...", "code": null},',
        ' "1.3": {"value": null, "text": "...", "code": "def f(x):\\n    return x + 1\\n"}}',
        "```",
        "",
        "- `text`: your full answer, as you would write it on the paper: the method, the",
        "  computation with the values put in, the result with its unit, the justification.",
        "- `value`: the last value the item asks you to give, as a JSON number (decimal point,",
        "  no unit): a yes/no as 1 (yes) or 0 (no), a class by its number, a proportion in the",
        "  form the item asks for (12.5 for 12.5 %, 0.125 as a fraction); `null` when the item",
        "  asks for no number, or names several values.",
        "- `values`: for an item listed below with named values, an object giving each of them,",
        "  under the name listed, as a JSON number. Leave it out for the other items.",
        "- `code`: for an item that asks for code, the complete Python code you would write,",
        "  with the names the item gives; `null` otherwise. It runs with the paper's data",
        "  already defined under the names the paper gives, and with `np` (NumPy), `pd`",
        "  (pandas) and `plt` (matplotlib.pyplot) imported.",
        "",
        "Items:",
        "",
        *items,
        "",
    ])


def prepare_paper(exam_dir: Path, course: Course, spec: ExamSpec, values: dict[str, Any], dest: Path) -> None:
    """Write the solver's folder ``dest``: paper.md, figures/, refcard.txt, ANSWER_FORMAT.md."""
    paper, figures = paper_markdown(spec, course, values)
    (dest / "paper.md").write_text(paper, encoding="utf-8")
    (dest / "ANSWER_FORMAT.md").write_text(answer_format(spec), encoding="utf-8")
    if figures:
        (dest / "figures").mkdir()
    for k, path in enumerate(figures, start=1):
        _copy_figure(Path(exam_dir) / path, dest / _figure_name(k, path))
    card = refcard_text(course)
    if card is not None:
        (dest / "refcard.txt").write_text(card, encoding="utf-8")


def refcard_text(course: Course) -> str | None:
    """The text of the reference card the students get (``render.refcard_pdf``), if any.

    Extracted like every course PDF (``forge.sources.pdfsplit``: ``pdftotext -layout``),
    one page after the other.
    """
    from pypdf.errors import PyPdfError

    from forge.exam.render import refcard_pdf
    from forge.sources.pdfsplit import page_texts

    pdf = refcard_pdf(course)
    if pdf is None:
        return None
    try:
        pages = page_texts(pdf)
    except (RuntimeError, subprocess.CalledProcessError, PyPdfError) as exc:
        raise SitError(f"{pdf}: cannot extract the reference card's text ({exc})") from exc
    return "\n\n".join(page.strip("\n") for page in pages) + "\n"


def _copy_figure(src: Path, dest: Path) -> None:
    """A PDF figure as a PNG (pdftoppm), any other image as is."""
    if dest.suffix != ".png" or src.suffix.lower() != ".pdf":
        shutil.copyfile(src, dest)
        return
    cmd = ["pdftoppm", "-png", "-r", FIGURE_DPI, "-singlefile", str(src), str(dest.with_suffix(""))]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except FileNotFoundError as exc:
        raise SitError("pdftoppm not found: install poppler") from exc
    if proc.returncode != 0 or not dest.is_file():
        raise SitError(f"pdftoppm failed on {src}: {proc.stderr.strip()}")


# --- the solver ----------------------------------------------------------------------


def solver_command() -> list[str]:
    """``claude -p`` with the Read and Glob tools only, confined to its working folder."""
    return [
        "claude", "-p", PROMPT,
        "--restricted",  # file tools confined to the working folder; no settings file
        "--strict-mcp-config",  # and no --mcp-config: no MCP server
        "--disable-slash-commands",  # no skill
        "--no-session-persistence",
        "--permission-mode", "dontAsk",  # anything not allowed below is denied
        "--tools", ",".join(SOLVER_TOOLS),  # the only built-in tools it has
        # Variadic: stays last, after the prompt.
        "--allowedTools", *SOLVER_TOOLS,
    ]


def _outside(folder: Path, exam_dir: Path, course: Course) -> None:
    """``SitError`` when ``folder`` lies in the exams folder or the course's workspace."""
    for root in (exam_dir.resolve().parent, course.dir.resolve().parent):
        if root.parent != root and folder.is_relative_to(root):
            raise SitError(
                f"the temporary folder {folder} is inside {root}, where the solver could find "
                "the correction: set TMPDIR to a folder outside it"
            )


def folder_digest(folder: Path) -> str:
    """sha256 of every file of ``folder``: its path and its bytes, in path order."""
    digest = hashlib.sha256()
    for path in sorted(p for p in Path(folder).rglob("*") if p.is_file()):
        name = path.relative_to(folder).as_posix().encode("utf-8")
        data = path.read_bytes()
        digest.update(len(name).to_bytes(8, "big") + name + len(data).to_bytes(8, "big") + data)
    return digest.hexdigest()


def _scored_code(code: str) -> dict[str, Any]:
    """What a Code item's reference code is to the scoring of a solver's code: the
    signatures of its functions and the names it binds (``verify.run_solver_code`` takes
    them out of the solver's namespace), never its body, which the solver does not see and
    no expected value comes from."""
    from forge.exam.selfcheck import defined

    try:
        tree = ast.parse(code)
        functions, names, _ = defined(code)
    except SyntaxError:
        return {"code": code}
    signatures = sorted(
        f"{node.name}({ast.unparse(node.args)})"
        for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    )
    return {"signatures": signatures, "functions": sorted(functions), "names": sorted(names)}


def fingerprint(digest: str, spec: ExamSpec, values: dict[str, Any]) -> str:
    """What a sit was scored on: the solver's files (``folder_digest``: the paper as the
    solver reads it, layout stripped), then per item the checks and the verified values of
    the answer keys with their ``answer_unit``, or a Code item's signatures (``_scored_code``).
    Nothing else of the spec: a solution, a marking line, a hint, a ref, a trap, a pattern,
    a data check, the reference code's body or the wording of an answer expression that
    keeps its value can change without making the sit stale."""
    keys = evaluate_answers(spec, values)
    scored = []
    for n, item in item_numbers(spec):
        entry: dict[str, Any] = {"item": n, "kind": item.kind, "checks": [c.model_dump() for c in item.checks]}
        if isinstance(item, Code):
            entry |= {"code": _scored_code(item.code)}
        else:
            entry |= {
                "keys": [[label, keys.get(n, {}).get(label, (None, None))[0]] for label, _ in item.keys()],
                "answer_unit": item.answer_unit,
            }
        scored.append(entry)
    text = json.dumps({"paper": digest, "scored": scored}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def paper_fingerprint(exam_dir: Path, course: Course, spec: ExamSpec, values: dict[str, Any]) -> str:
    """The ``fingerprint`` a sit of the exam would have now (the solver's folder rebuilt)."""
    with tempfile.TemporaryDirectory(prefix="forge-sit-") as tmp:
        prepare_paper(exam_dir, course, spec, values, Path(tmp))
        return fingerprint(folder_digest(Path(tmp)), spec, values)


def ask_solver(exam_dir: Path, course: Course, spec: ExamSpec, values: dict[str, Any]) -> tuple[str, str]:
    """Run the solver in a fresh temporary folder (removed after): its reply and the folder's digest."""
    with tempfile.TemporaryDirectory(prefix="forge-sit-") as tmp:
        folder = Path(tmp).resolve()
        _outside(folder, exam_dir, course)
        prepare_paper(exam_dir, course, spec, values, folder)
        digest = folder_digest(folder)
        env = child_env()
        env["PWD"] = str(folder)
        env.pop("OLDPWD", None)
        try:
            proc = subprocess.run(
                solver_command(), cwd=folder, env=env, stdin=subprocess.DEVNULL,
                capture_output=True, text=True, encoding="utf-8", timeout=SIT_TIMEOUT,
            )
        except FileNotFoundError as exc:
            raise SitError("claude not found on PATH (install Claude Code and log in)") from exc
        except subprocess.TimeoutExpired as exc:
            raise SitError(f"claude timeout after {SIT_TIMEOUT:g}s") from exc
    if proc.returncode != 0:
        tail = "\n".join((proc.stdout + proc.stderr).splitlines()[-_TAIL:])
        raise SitError(f"claude exited with code {proc.returncode}\n{tail}")
    return proc.stdout, digest


# --- the reply -------------------------------------------------------------------------


def parse_reply(text: str, numbers: list[str]) -> dict[str, dict[str, Any]] | None:
    """The answers in ``text``, or None when it holds no valid JSON object of answers.

    The object may be fenced (```json) or surrounded by prose. Valid: a JSON object
    with at least one key among the item ``numbers`` and an object under each of
    them. When several are valid, the one answering the most items wins, the last on
    a tie. Keys that are not item numbers are dropped.
    """
    decoder = json.JSONDecoder()
    best: dict[str, dict[str, Any]] | None = None
    for match in re.finditer(r"\{", text):
        try:
            obj, _ = decoder.raw_decode(text, match.start())
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        answers = {n: obj[n] for n in numbers if n in obj}
        if answers and all(isinstance(a, dict) for a in answers.values()):
            if best is None or len(answers) >= len(best):
                best = answers
    return best


# --- scoring ---------------------------------------------------------------------------


@dataclass
class ItemScore:
    item: str  # "<n.m>"
    kind: str  # question | code
    points: float
    status: str  # match | mismatch | review
    answer: dict[str, Any]  # the solver's, as replied
    expected: float | dict[str, float] | None  # a Question's verified key, or its named keys
    detail: str


def _as_number(value: Any) -> float | None:
    """A JSON number as a float (an integer too large for one is infinite); else None."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        return float(value)
    except OverflowError:
        return math.inf


def _shown(value: Any) -> str:
    """A solver's value for the table and the details: a number in 6 digits, else its repr."""
    number = _as_number(value)
    text = repr(value) if number is None else f"{number:.6g}"
    return text if len(text) <= 24 else text[:23] + "…"


def _readings(item: Question, want: float) -> tuple[float, ...]:
    """The factors a solver's value may be read with, besides as given, before it is compared
    with the key ``want``: 1/100 (a percentage given for a fraction key), 100 (a fraction given
    for a percent key). From ``answer_unit`` when the spec sets it (``either``: both); when it
    does not, only a key in [0, 1] of a question whose last sentence asks for a rate, a
    proportion or a percentage is a fraction. A key of 0 has no other reading."""
    if want == 0:
        return ()
    if "answer_unit" in item.model_fields_set:
        unit = item.answer_unit
    elif 0 <= want <= 1 and asks_for_proportion(item.prompt):
        unit = "fraction"
    else:
        return ()
    return {"fraction": (0.01,), "percent": (100.0,), "either": (0.01, 100.0)}[unit]


def _match_value(value: Any, want: float, readings: tuple[float, ...] = ()) -> tuple[str, str]:
    """A solver's value against a key: as given (within ``REL`` or ``ABS``), else read with one
    of ``readings`` (``_readings``) within ``REL`` only: an absolute margin on a rescaled value
    would let any small value match a small key."""
    if value is None:
        return "mismatch", f"no value given, expected {want:.6g}"
    got = _as_number(value)
    if got is None:
        return "mismatch", f"value {_shown(value)} is not a number, expected {want:.6g}"
    if not math.isfinite(got):
        return "mismatch", f"value {_shown(value)} is not finite, expected {want:.6g}"
    if math.isclose(got, want, rel_tol=REL, abs_tol=ABS):
        return "match", f"{got:.6g} against {want:.6g}"
    for factor in readings:  # compared on the key's scale
        if math.isclose(got * factor, want, rel_tol=REL, abs_tol=0.0):
            form = "a percentage" if factor < 1 else "a fraction"
            return "match", f"{got:.6g} against {want:.6g}: same value as {form}"
    return "mismatch", f"{got:.6g}, expected {want:.6g} (rel {REL:g}, abs {ABS:g})"


def _given_values(answer: dict[str, Any]) -> dict[str, Any]:
    """The solver's named values, by label as compared (``spec.same_label``)."""
    given = answer.get("values")
    if not isinstance(given, dict):
        return {}
    return {same_label(str(label)): value for label, value in given.items()}


def _score_question(
    item: Question, answer: dict[str, Any], keys: dict[str | None, tuple[float | None, str | None]]
) -> tuple[str, float | dict[str, float] | None, str]:
    """(status, expected, detail) of a Question with answer keys."""
    failed = [err for _, err in keys.values() if err]
    if failed:
        return "review", None, f"the answer could not be evaluated: {failed[0]}"
    if item.answer is not None:
        want = keys[None][0]
        assert want is not None
        status, detail = _match_value(answer.get("value"), want, _readings(item, want))
        return status, want, detail
    given = _given_values(answer)
    expected: dict[str, float] = {}
    statuses, details = [], []
    for label, _ in item.keys():
        assert label is not None
        want = keys[label][0]
        assert want is not None
        expected[label] = want
        status, detail = _match_value(given.get(same_label(label)), want, _readings(item, want))
        statuses.append(status)
        details.append(f"{label}: {detail}")
    return ("match" if all(s == "match" for s in statuses) else "mismatch"), expected, "; ".join(details)


def score(spec: ExamSpec, values: dict[str, Any], answers: dict[str, dict[str, Any]]) -> list[ItemScore]:
    """Each gradable item's status against the verified exam (see the module docstring).

    The Questions' answer keys are evaluated first, before any of the solver's code runs.
    """
    keys = evaluate_answers(spec, values)
    codes = {
        n: answers[n]["code"]
        for n, item in item_numbers(spec)
        if isinstance(item, Code) and isinstance(answers.get(n, {}).get("code"), str) and answers[n]["code"].strip()
    }
    failures = run_solver_code(spec, values, codes)
    scores = []
    for n, item in item_numbers(spec):
        answer = answers.get(n, {})
        want: float | dict[str, float] | None = None
        if isinstance(item, Code):
            if n not in failures:
                status, detail = "mismatch", "no code given"
            elif failures[n]:
                status, detail = "mismatch", failures[n][0]
            else:
                status, detail = "match", f"all {len(item.checks)} checks pass"
        elif item.keys():
            status, want, detail = _score_question(item, answer, keys[n])
        else:
            status, detail = "review", "no answer to compare with: read the text against the solution"
        scores.append(ItemScore(n, item.kind, item.points, status, answer, want, detail))
    return scores


# --- results ---------------------------------------------------------------------------


def _indent(text: str) -> list[str]:
    return [f"    {line}".rstrip() for line in text.strip("\n").splitlines()] or ["    (empty)"]


def _value_cell(s: ItemScore, item: Question | Code) -> str:
    """The solver's value as the table shows it: none for an item that asks for no value."""
    if isinstance(item, Code):
        code = s.answer.get("code")
        return "code" if isinstance(code, str) and code.strip() else "-"
    if not item.keys():
        return "-"
    if item.answers:
        given = _given_values(s.answer)
        labels = [same_label(a.label) for a in item.answers]
        return "; ".join(_shown(given[label]) if label in given else "-" for label in labels)
    value = s.answer.get("value")
    return "-" if value is None else _shown(value)


def _expected_cell(s: ItemScore) -> str:
    if s.expected is None:
        return "-"
    if isinstance(s.expected, dict):
        return "; ".join(f"{x:.6g}" for x in s.expected.values())
    return f"{s.expected:.6g}"


def sit_log(
    exam_dir: Path,
    spec: ExamSpec,
    values: dict[str, Any],
    hashes: dict[str, str | None],
    scores: list[ItemScore],
    run: int = 1,
) -> str:
    """The readable report: a table, then each mismatch and review item's answer next to its solution."""
    counts = {k: sum(1 for s in scores if s.status == k) for k in ("match", "mismatch", "review")}
    items = dict(item_numbers(spec))
    rows = [("item", "kind", "points", "status", "value", "expected", "detail")]
    for s in scores:
        first = s.detail.splitlines()[0] if s.detail else ""
        rows.append((s.item, s.kind, f"{s.points:g}", s.status, _value_cell(s, items[s.item]), _expected_cell(s), first))
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]) - 1)]
    lines = [
        f"forge exam sit {exam_dir} (run {run})",
        f"spec.yaml sha256 {hashes.get('spec.yaml')} (the spec verify checked)",
        f"{len(scores)} items: {counts['match']} match, {counts['mismatch']} mismatch, {counts['review']} review",
        "",
    ]
    lines += ["  ".join(cell.ljust(w) for cell, w in zip(row, widths)) + "  " + row[-1] for row in rows]
    for s in scores:
        if s.status == "match":
            continue
        item = items[s.item]
        lines += ["", f"=== {s.kind.capitalize()} {s.item} ({s.points:g} pts): {s.status}", *_indent(s.detail)]
        lines += ["--- solver's text", *_indent(str(s.answer.get("text") or ""))]
        if isinstance(item, Question) and item.keys():
            lines.append(f"--- solver's value{'s' if item.answers else ''}: {_value_cell(s, item)}")
        else:
            lines += ["--- solver's code", *_indent(str(s.answer.get("code") or ""))]
        lines += ["--- solution", *_indent(render_text(item.solution, values))]
        if isinstance(item, Code):
            lines += ["--- reference code", *_indent(item.code)]
        if isinstance(s.expected, dict) and isinstance(item, Question):
            lines.append("--- answers: " + "; ".join(
                f"{a.label}: {a.expr} = {s.expected[a.label]:.6g}" for a in item.answers))
        elif s.expected is not None and isinstance(item, Question):
            lines.append(f"--- answer: {item.answer} = {s.expected:.6g}")
    return "\n".join(lines) + "\n"


def _replace(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` through a temporary file renamed over it."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_results(
    exam_dir: Path,
    spec: ExamSpec,
    values: dict[str, Any],
    hashes: dict[str, str | None],
    scores: list[ItemScore],
    source: Source,
    run: int = 1,
    print_: str | None = None,
    reply: str = "",
) -> str:
    """Write the run (``sit-<run>.reply.txt``, ``sit-<run>.json``, ``sit-<run>.log``), then
    keep an unnumbered last sit as run 0, then replace ``sit.reply.txt``, ``sit.json`` and
    ``sit.log`` with the run's; the log.

    ``source`` says who answered: ``claude`` (the solver) or ``reply`` (a file given with
    ``--reply``); ``print_`` is the ``fingerprint`` of a ``claude`` run. Only a ``claude``
    sit counts as sat in the history (``sit_matches``).
    """
    exam_dir = Path(exam_dir)
    data = {
        "source": source,
        "run": run,
        "fingerprint": print_,
        "fingerprint_version": FINGERPRINT_VERSION,
        "hashes": hashes,
        "counts": {k: sum(1 for s in scores if s.status == k) for k in ("match", "mismatch", "review")},
        "items": [asdict(s) for s in scores],
    }
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    log = sit_log(exam_dir, spec, values, hashes, scores, run)
    files = ((REPLY_NAME, f"sit-{run}.reply.txt", reply), (SIT_JSON, f"sit-{run}.json", text),
             (SIT_LOG, f"sit-{run}.log", log))
    for _, kept, content in files:
        (exam_dir / kept).write_text(content, encoding="utf-8")
    keep_unnumbered_run(exam_dir)
    for live, _, content in files:
        _replace(exam_dir / live, content)
    return log


def keep_unnumbered_run(exam_dir: Path) -> None:
    """Copy a sit of the engine that did not number its runs (``sit.json`` without
    ``run``) to ``sit-0.*``, before a new run replaces it; nothing when ``sit-0.json``
    exists or the last sit is numbered."""
    exam_dir = Path(exam_dir)
    last = exam_dir / SIT_JSON
    if not last.is_file() or (exam_dir / "sit-0.json").exists():
        return
    try:
        numbered = "run" in json.loads(last.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        numbered = False  # unreadable: kept as run 0 too
    if numbered:
        return
    for name, kept in ((SIT_JSON, "sit-0.json"), (SIT_LOG, "sit-0.log"), (REPLY_NAME, "sit-0.reply.txt")):
        if (exam_dir / name).is_file():
            shutil.copyfile(exam_dir / name, exam_dir / kept)


def next_run(exam_dir: Path) -> int:
    """The number of the next sit of ``exam_dir``: one more than any ``sit-<k>.*`` kept."""
    runs = [int(m.group(1)) for p in Path(exam_dir).glob("sit-*.*") if (m := re.fullmatch(r"sit-(\d+)\..+", p.name))]
    return max(runs, default=0) + 1


def sit_matches(exam_dir: Path, course_dir: Path) -> bool:
    """True when ``exam_dir`` holds the ``sit.json`` of a ``claude`` sit of the verified exam:
    its verify hashes are the exam's now (the exam and the course are byte for byte the
    ones it sat), or its fingerprint, of the current ``FINGERPRINT_VERSION``, is the exam's
    now (``verified_build``, then the solver's folder rebuilt). False when it is missing,
    unreadable, from ``--reply`` or of other content; a record of another fingerprint
    scheme (or of none) is judged by its hashes alone."""
    from forge.exam.render import check_verified, verified_build

    try:
        data = json.loads((Path(exam_dir) / SIT_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):  # missing, unreadable, not UTF-8 or not JSON: not sat
        return False
    if not (isinstance(data, dict) and data.get("source") == "claude"):
        return False
    if data.get("hashes") == check_verified(exam_dir, course_dir)["hashes"]:
        return True
    if data.get("fingerprint_version") != FINGERPRINT_VERSION or not data.get("fingerprint"):
        return False
    _, course, values = verified_build(exam_dir, course_dir)
    spec = load_spec(Path(exam_dir) / "spec.yaml")
    return data["fingerprint"] == paper_fingerprint(Path(exam_dir), course, spec, values)


# --- CLI -------------------------------------------------------------------------------


def run_sit(exam_dir: Path, course_dir: Path, reply: Path | None = None) -> int:
    """``forge exam sit``: 0 when the reply was scored, 1 otherwise (the error on stderr)."""
    import yaml

    from forge.exam.render import RenderError, check_verified, verified_build

    exam_dir = Path(exam_dir)
    if not exam_dir.is_dir():
        print(f"error: {exam_dir} is not a directory", file=sys.stderr)
        return 1
    try:
        # Every input before any file changes (and before build() runs): a refused sit
        # leaves the folder as it was.
        given = None if reply is None else Path(reply).read_text(encoding="utf-8")
        check_verified(exam_dir, course_dir)  # verified, unchanged since, with this course
        spec = load_spec(exam_dir / "spec.yaml")
        if predates_marking(spec):
            raise SitError(
                "spec.yaml was written before marking schemes and hints: no item has a marking, "
                "a hint or an answer to score against; add them to every item, run forge verify, "
                "then sit it"
            )
        numbers = [n for n, _ in item_numbers(spec)]
        answers = None if given is None else parse_reply(given, numbers)
        if given is not None and answers is None:
            raise SitError(f"no JSON object of answers in {reply}")
        state, course, values = verified_build(exam_dir, course_dir)
        if given is not None:
            text, print_ = given, None
        else:
            text, digest = ask_solver(exam_dir, course, spec, values)
            print_ = fingerprint(digest, spec, values)
            answers = parse_reply(text, numbers)
    except (OSError, ValueError, yaml.YAMLError, BuildError, RenderError, SitError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    run = next_run(exam_dir)
    if answers is None:  # the solver's reply is kept; the last sit stays the last one
        kept = exam_dir / f"sit-{run}.reply.txt"
        kept.write_text(text, encoding="utf-8")
        print(f"error: no JSON object of answers in the solver's reply (saved in {kept})", file=sys.stderr)
        return 1
    source: Source = "claude" if given is None else "reply"
    scores = score(spec, values, answers)
    log = write_results(exam_dir, spec, values, state["hashes"], scores, source, run, print_, text)
    print(log, end="")
    return 0
