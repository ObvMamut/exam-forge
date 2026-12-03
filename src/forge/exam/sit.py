"""``forge exam sit``: a fresh claude sits the blank paper; its answers are scored.

The solver must never see the correction. ``prepare_paper`` fills a new temporary
folder, outside the exam directory, the other exams and the course workspace, with
``paper.md`` (from the same templated text as ``sujet.pdf``: per exercise its title,
intro, text items, figure captions, then each item's head and prompt), the figures as
PNG (``pdftoppm``), ``refcard.txt`` (the text of the reference card ``forge render``
appends to the paper, when the course has one) and ``ANSWER_FORMAT.md``. ``claude -p``
runs there on the subscription login (``forge.run.child_env``) with the Read and Glob
tools only, confined to that folder (``--restricted``), with no MCP server, no skill and
no settings file, and replies with one JSON object
``{"<n.m>": {"value": number|null, "text": str, "code": str|null}}``.

``score`` compares the answers with the verified exam: a Question with an ``answer``
matches when ``value`` is within ``REL`` or ``ABS`` of it; a Code item matches when every
one of its checks passes with the solver's ``code`` in place of the reference code
(``verify.run_solver_code``: verify's runner, under verify's limits); anything else is
left for review. ``sit.json`` and ``sit.log`` carry the hashes of the verify state they
were scored against, and ``sit.json`` who answered (``claude``, or ``reply`` for a file
given with ``--reply``), so ``forge history add`` knows whether the exam as verified was
sat by the solver. An exam that ``selfcheck.predates_marking`` cannot be sat.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from forge.exam.selfcheck import predates_marking
from forge.exam.spec import Code, ExamSpec, Question, item_numbers, load_spec
from forge.exam.textfmt import render_text
from forge.exam.verify import BuildError, evaluate_answers, run_solver_code
from forge.run import child_env

if TYPE_CHECKING:
    from forge.course import Course

Source = Literal["claude", "reply"]  # who answered: the solver, or a file given with --reply
SIT_JSON = "sit.json"
SIT_LOG = "sit.log"
REPLY_NAME = "sit.reply.txt"  # the solver's raw reply, for reading and re-scoring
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
    "as ANSWER_FORMAT.md describes, and no other text."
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
        out += [f"## {words['exercise']} {ex['number']}{colon} {ex['title']} ({ex['points']} {words['points']})", ""]
        if ex["intro"]:
            out += [ex["intro"].strip(), ""]
        for block in ex["blocks"]:
            if block["kind"] == "text":
                out += [block["body"].strip(), ""]
            elif block["kind"] == "figure":
                figures.append(block["path"])
                out += [f"![{block['caption'].strip()}]({_figure_name(len(figures), block['path'])})", ""]
            else:
                out += [f"**{block['head']}** {block['prompt'].strip()}", ""]
    return "\n".join(out), figures


def _figure_name(k: int, path: str) -> str:
    suffix = Path(path).suffix.lower()
    return f"figures/fig{k}{'.png' if suffix == '.pdf' else suffix}"


def answer_format(spec: ExamSpec) -> str:
    """``ANSWER_FORMAT.md``: the JSON object to reply with, and the items to answer."""
    items = [
        f"- `{n}`: {'code to write' if isinstance(item, Code) else 'question'}" for n, item in item_numbers(spec)
    ]
    return "\n".join([
        "# Answer format",
        "",
        "Reply with one JSON object and nothing else: one key per item of the paper, its number",
        "as a string, for example",
        "",
        "```json",
        '{"1.1": {"value": 12.75, "text": "...", "code": null},',
        ' "1.2": {"value": null, "text": "...", "code": "def f(x):\\n    return x + 1\\n"}}',
        "```",
        "",
        "- `text`: your full answer, as you would write it on the paper: the method, the",
        "  computation with the values put in, the result with its unit, the justification.",
        "- `value`: the final number of your answer, as a JSON number (decimal point, no unit):",
        "  the last result the item asks for when it asks for several, the number a conclusion",
        "  rests on when it asks for a conclusion; `null` when the item involves no number.",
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
    from forge.sources.pdfsplit import _page_texts

    pdf = refcard_pdf(course)
    if pdf is None:
        return None
    try:
        pages = _page_texts(pdf)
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


def ask_solver(exam_dir: Path, course: Course, spec: ExamSpec, values: dict[str, Any]) -> str:
    """Run the solver in a fresh temporary folder (removed after) and return its reply."""
    with tempfile.TemporaryDirectory(prefix="forge-sit-") as tmp:
        folder = Path(tmp).resolve()
        _outside(folder, exam_dir, course)
        prepare_paper(exam_dir, course, spec, values, folder)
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
    return proc.stdout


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
    expected: float | None  # a Question's verified answer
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


def _match_value(value: Any, want: float) -> tuple[str, str]:
    if value is None:
        return "mismatch", f"no value given, expected {want:.6g}"
    got = _as_number(value)
    if got is None:
        return "mismatch", f"value {_shown(value)} is not a number, expected {want:.6g}"
    if not math.isfinite(got):
        return "mismatch", f"value {_shown(value)} is not finite, expected {want:.6g}"
    if math.isclose(got, want, rel_tol=REL, abs_tol=ABS):
        return "match", f"{got:.6g} against {want:.6g}"
    return "mismatch", f"{got:.6g}, expected {want:.6g} (rel {REL:g}, abs {ABS:g})"


def score(spec: ExamSpec, values: dict[str, Any], answers: dict[str, dict[str, Any]]) -> list[ItemScore]:
    """Each gradable item's status against the verified exam (see the module docstring).

    The Questions' answers are evaluated first, before any of the solver's code runs.
    """
    expected = evaluate_answers(spec, values)
    codes = {
        n: answers[n]["code"]
        for n, item in item_numbers(spec)
        if isinstance(item, Code) and isinstance(answers.get(n, {}).get("code"), str) and answers[n]["code"].strip()
    }
    failures = run_solver_code(spec, values, codes)
    scores = []
    for n, item in item_numbers(spec):
        answer = answers.get(n, {})
        want: float | None = None
        if isinstance(item, Code):
            if n not in failures:
                status, detail = "mismatch", "no code given"
            elif failures[n]:
                status, detail = "mismatch", failures[n][0]
            else:
                status, detail = "match", f"all {len(item.checks)} checks pass"
        elif item.answer is not None:
            want, err = expected[n]
            if want is None:
                status, detail = "review", f"the answer could not be evaluated: {err}"
            else:
                status, detail = _match_value(answer.get("value"), want)
        else:
            status, detail = "review", "no answer to compare with: read the text against the solution"
        scores.append(ItemScore(n, item.kind, item.points, status, answer, want, detail))
    return scores


# --- results ---------------------------------------------------------------------------


def _indent(text: str) -> list[str]:
    return [f"    {line}".rstrip() for line in text.strip("\n").splitlines()] or ["    (empty)"]


def _value_cell(s: ItemScore) -> str:
    if s.kind == "code":
        code = s.answer.get("code")
        return "code" if isinstance(code, str) and code.strip() else "-"
    value = s.answer.get("value")
    return "-" if value is None else _shown(value)


def sit_log(exam_dir: Path, spec: ExamSpec, values: dict[str, Any], hashes: dict[str, str | None], scores: list[ItemScore]) -> str:
    """The readable report: a table, then each mismatch and review item's answer next to its solution."""
    counts = {k: sum(1 for s in scores if s.status == k) for k in ("match", "mismatch", "review")}
    rows = [("item", "kind", "points", "status", "value", "expected", "detail")]
    for s in scores:
        expected = "-" if s.expected is None else f"{s.expected:.6g}"
        first = s.detail.splitlines()[0] if s.detail else ""
        rows.append((s.item, s.kind, f"{s.points:g}", s.status, _value_cell(s), expected, first))
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]) - 1)]
    lines = [
        f"forge exam sit {exam_dir}",
        f"spec.yaml sha256 {hashes.get('spec.yaml')} (the spec verify checked)",
        f"{len(scores)} items: {counts['match']} match, {counts['mismatch']} mismatch, {counts['review']} review",
        "",
    ]
    lines += ["  ".join(cell.ljust(w) for cell, w in zip(row, widths)) + "  " + row[-1] for row in rows]
    items = dict(item_numbers(spec))
    for s in scores:
        if s.status == "match":
            continue
        item = items[s.item]
        lines += ["", f"=== {s.kind.capitalize()} {s.item} ({s.points:g} pts): {s.status}", *_indent(s.detail)]
        lines += ["--- solver's text", *_indent(str(s.answer.get("text") or ""))]
        if isinstance(item, Question):
            lines.append(f"--- solver's value: {_value_cell(s)}")
        else:
            lines += ["--- solver's code", *_indent(str(s.answer.get("code") or ""))]
        lines += ["--- solution", *_indent(render_text(item.solution, values))]
        if isinstance(item, Code):
            lines += ["--- reference code", *_indent(item.code)]
        if s.expected is not None:
            lines.append(f"--- answer: {item.answer} = {s.expected:.6g}")
    return "\n".join(lines) + "\n"


def write_results(
    exam_dir: Path,
    spec: ExamSpec,
    values: dict[str, Any],
    hashes: dict[str, str | None],
    scores: list[ItemScore],
    source: Source,
) -> str:
    """Write ``sit.json`` and ``sit.log``, both bound to the verified sources by ``hashes``; the log.

    ``source`` says who answered: ``claude`` (the solver) or ``reply`` (a file given with
    ``--reply``). Only a ``claude`` sit counts as sat in the history.
    """
    data = {
        "source": source,
        "hashes": hashes,
        "counts": {k: sum(1 for s in scores if s.status == k) for k in ("match", "mismatch", "review")},
        "items": [asdict(s) for s in scores],
    }
    (exam_dir / SIT_JSON).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log = sit_log(exam_dir, spec, values, hashes, scores)
    (exam_dir / SIT_LOG).write_text(log, encoding="utf-8")
    return log


def sit_matches(exam_dir: Path, hashes: dict[str, str | None]) -> bool:
    """True when ``exam_dir`` holds the ``sit.json`` of a ``claude`` sit scored against
    these verify ``hashes``; false when it is missing or unreadable."""
    try:
        data = json.loads((Path(exam_dir) / SIT_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):  # missing, unreadable, not UTF-8 or not JSON: not sat
        return False
    return isinstance(data, dict) and data.get("source") == "claude" and data.get("hashes") == hashes


# --- CLI -------------------------------------------------------------------------------


def run_sit(exam_dir: Path, course_dir: Path, reply: Path | None = None) -> int:
    """``forge exam sit``: 0 when the reply was scored, 1 otherwise (the error on stderr)."""
    import yaml

    from forge.exam.render import RenderError, verified_build

    exam_dir = Path(exam_dir)
    if not exam_dir.is_dir():
        print(f"error: {exam_dir} is not a directory", file=sys.stderr)
        return 1
    saved = exam_dir / REPLY_NAME
    for name in (SIT_JSON, SIT_LOG):  # a failed sit must not leave an old result behind
        (exam_dir / name).unlink(missing_ok=True)
    try:
        # Read before the last sit's reply goes: --reply may name it, to score it again.
        given = None if reply is None else Path(reply).read_text(encoding="utf-8")
        saved.unlink(missing_ok=True)
        state, course, values = verified_build(exam_dir, course_dir)
        spec = load_spec(exam_dir / "spec.yaml")
        if predates_marking(spec):
            raise SitError(
                "spec.yaml was written before marking schemes and hints: no item has a marking, "
                "a hint or an answer to score against; add them to every item, run forge verify, "
                "then sit it"
            )
        text = ask_solver(exam_dir, course, spec, values) if given is None else given
    except (OSError, ValueError, yaml.YAMLError, BuildError, RenderError, SitError) as exc:
        saved.unlink(missing_ok=True)
        print(f"error: {exc}", file=sys.stderr)
        return 1
    saved.write_text(text, encoding="utf-8")
    answers = parse_reply(text, [n for n, _ in item_numbers(spec)])
    if answers is None:
        print(f"error: no JSON object of answers in the solver's reply (saved in {saved})", file=sys.stderr)
        return 1
    source: Source = "claude" if given is None else "reply"
    print(write_results(exam_dir, spec, values, state["hashes"], score(spec, values, answers), source), end="")
    return 0
