"""``forge verify``: recompute every answer of an exam before it can ship.

The exam skill writes ``exam.py`` and ``spec.yaml`` into an exam directory and
loops on ``forge verify`` until it is clean. ``exam.py`` defines ``SEED`` and
``build(out: Path) -> dict``; ``build`` generates the data, saves the figures
under ``out/"figures"`` and returns the values ``v`` used by the spec.

Everything runs in this process: ``exam.py`` is imported under a unique module
name, and every exec and eval runs under ``signal.alarm``, so ``verify_exam``
must be called from the main thread.
"""

from __future__ import annotations

import argparse
import copy
import importlib.machinery
import importlib.util
import math
import re
import signal
import sys
import time
import traceback
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import FrameType, ModuleType
from typing import TYPE_CHECKING, Any

from forge.exam.spec import Check, Code, ExamSpec, Figure, Question, Text, item_numbers, load_spec
from forge.exam.textfmt import render_text

if TYPE_CHECKING:
    from forge.course import Course

BUILD_TIMEOUT = 120.0  # seconds, for importing exam.py and running build()
LOG_NAME = "verify.log"
RESERVED = ("np", "pd", "plt", "v")
_DECIMAL = re.compile(r"\d+[.,]\d+")
# Printed values and comments; ``<% %>`` statements are scanned (``<% set m = 21.63 %>``).
_TEMPLATE_SPAN = re.compile(r"<<.*?>>|<#.*?#>", re.DOTALL)
_TRACEBACK_LINES = 15


@dataclass
class VerifyReport:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    values: dict[str, str] = field(default_factory=dict)

    def text(self) -> str:
        """The human-readable report: OK/FAIL line, errors, warnings, then values."""
        head = "OK" if self.ok else "FAIL"
        lines = [f"{head}: {_count(self.errors, 'error')}, {_count(self.warnings, 'warning')}"]
        lines += [_entry("error", e) for e in self.errors]
        lines += [_entry("warning", w) for w in self.warnings]
        if self.values:
            lines.append("values:")
            lines += [f"  {name} = {value}" for name, value in self.values.items()]
        return "\n".join(lines) + "\n"


class BuildError(Exception):
    """``exam.py`` could not produce its values; the message says why."""


class _Timeout(BaseException):
    """Raised by SIGALRM; not an Exception, so ``except Exception`` in exam code cannot swallow it."""


def verify_exam(exam_dir: Path, course: Course) -> VerifyReport:
    """Build the exam's data, run every check and cross-check the spec.

    Always writes ``exam_dir/verify.log``; ``ok`` is false if there is any error.
    """
    exam_dir = Path(exam_dir).resolve()
    (exam_dir / LOG_NAME).unlink(missing_ok=True)  # a crash must not leave a stale OK behind
    errors: list[str] = []
    warnings: list[str] = []
    try:
        spec: ExamSpec | None = load_spec(exam_dir / "spec.yaml")
    except Exception as exc:  # reported: the log must say what is wrong
        spec = None
        errors.append(f"spec.yaml: {exc}")

    stamps = {path: _mtime(exam_dir / path) for _, path in _figures(spec)} if spec else {}
    try:
        v: dict[str, Any] | None = run_build(exam_dir)
    except BuildError as exc:
        v = None
        errors.append(str(exc))

    if spec is not None:
        errors += _check_points(spec, course)
        errors += _check_patterns(spec, course)
        warnings += _decimal_warnings(spec)
        if v is not None:
            errors += _check_texts(spec, v)
            errors += _check_figures(exam_dir, spec, stamps)
            errors += _run_checks(spec, v)

    values = {name: _short(value) for name, value in (v or {}).items()}
    report = VerifyReport(ok=not errors, errors=errors, warnings=warnings, values=values)
    write_log(exam_dir, report)
    return report


def write_log(exam_dir: Path, report: VerifyReport) -> Path:
    path = Path(exam_dir) / LOG_NAME
    path.write_text(report.text(), encoding="utf-8")
    return path


# --- running exam.py ------------------------------------------------------------


def _libs() -> dict[str, Any]:
    """numpy, pandas and pyplot on the non-interactive Agg backend."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd

    return {"np": np, "pd": pd, "plt": plt}


class _FreshSourceLoader(importlib.machinery.SourceFileLoader):
    """Compile ``exam.py`` from source every time, never through ``__pycache__``.

    A bytecode cache is keyed on the source's mtime in whole seconds and its size,
    so an edit within the same second could otherwise run the previous code.
    """

    def get_code(self, fullname: str) -> Any:
        return self.source_to_code(self.get_data(self.path), self.path)


def run_build(exam_dir: Path) -> dict[str, Any]:
    """Import ``exam_dir/exam.py`` and return ``build(exam_dir)``.

    Raises ``BuildError`` if exam.py is missing, raises, runs longer than
    ``BUILD_TIMEOUT`` or returns something other than a dict of values.
    """
    exam_dir = Path(exam_dir).resolve()
    path = exam_dir / "exam.py"
    if not path.is_file():
        raise BuildError(f"exam.py: not found in {exam_dir}")
    plt = _libs()["plt"]
    name = f"forge_exam_{uuid.uuid4().hex}"
    module_spec = importlib.util.spec_from_file_location(
        name, path, loader=_FreshSourceLoader(name, str(path))
    )
    assert module_spec is not None and module_spec.loader is not None
    module = importlib.util.module_from_spec(module_spec)
    sys.modules[name] = module  # dataclasses and pickling look the module up
    try:
        with _time_limit(BUILD_TIMEOUT) as limit:
            module_spec.loader.exec_module(module)
            values = _call_build(module, exam_dir)
    except _Timeout:
        raise BuildError(f"exam.py: build() timeout after {limit}s") from None
    except BuildError:
        raise
    except (Exception, SystemExit) as exc:
        raise BuildError(f"exam.py: build failed\n{_traceback_tail(exc, str(path))}") from None
    finally:
        sys.modules.pop(name, None)
        plt.close("all")
    return values


def _call_build(module: ModuleType, exam_dir: Path) -> dict[str, Any]:
    build = getattr(module, "build", None)
    if not callable(build):
        raise BuildError("exam.py: defines no build(out) function")
    values = build(exam_dir)
    if not isinstance(values, dict):
        raise BuildError(f"exam.py: build() returned {type(values).__name__}, expected a dict")
    bad = [repr(k) for k in values if not isinstance(k, str)]
    if bad:
        raise BuildError(f"exam.py: build() returned non-string names {', '.join(bad)}")
    clash = [k for k in RESERVED if k in values]
    if clash:
        raise BuildError(f"exam.py: build() returned reserved names {', '.join(clash)}")
    return values


def _traceback_tail(exc: BaseException, filename: str) -> str:
    """The traceback from the first frame in ``filename`` on (forge's frames dropped)."""
    tb = exc.__traceback__
    while tb is not None and tb.tb_frame.f_code.co_filename != filename:
        tb = tb.tb_next
    lines = "".join(traceback.format_exception(type(exc), exc, tb)).rstrip().splitlines()
    if tb is None:  # e.g. a SyntaxError: no frame inside exam.py
        lines = "".join(traceback.format_exception_only(exc)).rstrip().splitlines()
    return "\n".join(lines[-_TRACEBACK_LINES:])


@contextmanager
def _time_limit(seconds: float) -> Iterator[int]:
    """Raise ``_Timeout`` after ``ceil(seconds)`` (at least 1); yields that limit.

    Nests: an alarm already pending (an outer limit) is suspended meanwhile,
    then re-armed with its remaining time (at least 1 s) on exit.
    """
    limit = max(1, math.ceil(seconds))

    def on_alarm(signum: int, frame: FrameType | None) -> None:
        raise _Timeout

    previous = signal.getsignal(signal.SIGALRM)
    pending = 0.0
    start = time.monotonic()
    try:
        # getitimer, not alarm()'s return value: that may round a sub-second rest to 0.
        pending = signal.getitimer(signal.ITIMER_REAL)[0]
        signal.signal(signal.SIGALRM, on_alarm)
        signal.alarm(limit)
        yield limit
    finally:
        try:
            signal.alarm(0)
        finally:
            if previous is not None:
                signal.signal(signal.SIGALRM, previous)
            if pending:
                signal.alarm(max(1, math.ceil(pending - (time.monotonic() - start))))


# --- cross-checks ---------------------------------------------------------------


def _labelled(spec: ExamSpec) -> list[tuple[str, Question | Code]]:
    """Gradable items with their label as rendered: ``Question 1.2``, ``Code 2.3``."""
    return [(f"{item.kind.capitalize()} {n}", item) for n, item in item_numbers(spec)]


def _figures(spec: ExamSpec) -> Iterator[tuple[str, str]]:
    for i, ex in enumerate(spec.exercises, start=1):
        for item in ex.body:
            if isinstance(item, Figure):
                yield f"Exercise {i} figure {item.path}", item.path


def _mtime(path: Path) -> int | None:
    try:
        return path.stat().st_mtime_ns
    except FileNotFoundError:
        return None


def _check_figures(exam_dir: Path, spec: ExamSpec, before: dict[str, int | None]) -> list[str]:
    errors = []
    for where, path in _figures(spec):
        now = _mtime(exam_dir / path)
        if now is None:
            errors.append(f"{where}: file not found (build() must write it)")
        elif now == before.get(path):
            errors.append(f"{where}: not written by build() (stale file from an earlier run)")
    return errors


def _check_points(spec: ExamSpec, course: Course) -> list[str]:
    errors = []
    for i, ex in enumerate(spec.exercises, start=1):
        items = sum(item.points for item in ex.body if isinstance(item, (Question, Code)))
        if not math.isclose(items, ex.points, abs_tol=1e-6):
            errors.append(
                f"Exercise {i}: items sum to {items:g} points, "
                f"but the exercise is worth {ex.points:g}"
            )
    total = sum(ex.points for ex in spec.exercises)
    fmt = course.config.formats.get(spec.kind)
    if fmt is None:
        known = ", ".join(course.config.formats)
        errors.append(f"spec.yaml: exam kind {spec.kind!r} is not a course format ({known})")
    elif not math.isclose(total, fmt.total_points, abs_tol=1e-6):
        errors.append(
            f"exercises sum to {total:g} points, but a {spec.kind} exam "
            f"is worth {fmt.total_points:g}"
        )
    return errors


def _check_patterns(spec: ExamSpec, course: Course) -> list[str]:
    if course.blueprint is None:
        return [f"{course.dir / 'blueprint.json'} not found: cannot check patterns"]
    known = {p.id for p in course.blueprint.patterns}
    return [
        f"{label}: pattern {item.pattern!r} is not in the blueprint"
        for label, item in _labelled(spec)
        if item.pattern not in known
    ]


def _decimal_warnings(spec: ExamSpec) -> list[str]:
    """Decimal literals typed into a prompt or solution instead of templated."""
    warnings = []
    for label, item in _labelled(spec):
        literals: list[str] = []
        for text in (item.prompt, item.solution):
            for match in _DECIMAL.finditer(_TEMPLATE_SPAN.sub(" ", text)):
                if match.group() not in literals:
                    literals.append(match.group())
        warnings += [f"{label}: literal {lit} not templated" for lit in literals]
    return warnings


def _texts(spec: ExamSpec) -> Iterator[tuple[str, str]]:
    """(where, text) for every templated field of the spec."""
    labels = {id(item): label for label, item in _labelled(spec)}
    for i, ex in enumerate(spec.exercises, start=1):
        yield f"Exercise {i} title", ex.title
        yield f"Exercise {i} intro", ex.intro
        for pos, item in enumerate(ex.body, start=1):
            if isinstance(item, Text):
                yield f"Exercise {i} text (body item {pos})", item.body
            elif isinstance(item, Figure):
                yield f"Exercise {i} figure {item.path} caption", item.caption
            else:
                for name in ("prompt", "solution", "ref", "trap"):
                    text = getattr(item, name)
                    if text is not None:
                        yield f"{labels[id(item)]} {name}", text


def _check_texts(spec: ExamSpec, v: dict[str, Any]) -> list[str]:
    errors = []
    for where, text in _texts(spec):
        try:
            render_text(text, v)
        except Exception as exc:  # reported: any rendering failure is an error
            errors.append(f"{where}: {type(exc).__name__}: {exc}")
    return errors


def _run_checks(spec: ExamSpec, v: dict[str, Any]) -> list[str]:
    """Evaluate every check in isolation, on fresh deep copies of the values.

    For each check, a Code item's ``code`` runs and ``expr`` is evaluated in one
    fresh namespace, and ``expect`` in another that never saw them. So code
    under test cannot move the expected value (rebinding ``moyenne``, mutating
    ``duree`` or ``df`` in place), nor reach the next check, the next item or
    the rendered exam.
    """
    libs = _libs()
    try:
        copy.deepcopy(v)
    except Exception as exc:  # reported: checks cannot run in isolation
        return [f"exam.py: the values of build() cannot be deep-copied ({type(exc).__name__}: {exc})"]

    def fresh() -> dict[str, Any]:
        values = copy.deepcopy(v)
        return {**values, **libs, "v": values}

    errors: list[str] = []
    for label, item in _labelled(spec):
        for k, check in enumerate(item.checks, start=1):
            try:
                ns = fresh()
                if isinstance(item, Code):
                    timeout = max(c.timeout for c in item.checks)
                    _, err = _run(item.code, "exec", ns, timeout, label, "code")
                    if err:
                        errors.append(err)
                        break  # the same code would fail the same way for every check
                what = f"check {k} `{check.expr}`"
                got, err = _run(check.expr, "eval", ns, check.timeout, label, what)
                if err is None:
                    what = f"check {k} expect `{check.expect}`"
                    want, err = _run(check.expect, "eval", fresh(), check.timeout, label, what)
                if err is None:
                    err = _compare(got, want, check, label)
                if err:
                    errors.append(err)
            finally:
                libs["plt"].close("all")
    return errors


def _compare(got: Any, want: Any, check: Check, label: str) -> str | None:
    """None if ``got`` matches ``want``, else the error naming the check."""
    from forge.exam.compare import close  # numpy and pandas: not at CLI startup

    try:
        if close(got, want, rel=check.rel, abs=check.abs):
            return None
    except Exception as exc:  # reported: an uncomparable pair is a failed check
        return f"{label}: cannot compare {check.expr} = {_short(got)} with {_short(want)} ({exc})"
    msg = f"{label}: {check.expr} = {_short(got)}, expected {_short(want)}"
    if check.expect.strip() != _short(want):
        msg += f" (expect: {check.expect})"
    return msg


def _run(
    source: str, mode: str, ns: dict[str, Any], timeout: float, label: str, what: str
) -> tuple[Any, str | None]:
    """Exec or eval ``source`` in ``ns`` under a time limit: (value, error message)."""
    filename = f"<{label} {what}>"
    try:
        code = compile(source, filename, mode)
        with _time_limit(timeout) as limit:
            value = eval(code, ns)  # an "exec" code object runs and yields None
    except _Timeout:
        return None, f"{label}: {what} timeout after {limit}s"
    except (Exception, SystemExit) as exc:
        lines = [f.lineno for f in traceback.extract_tb(exc.__traceback__) if f.filename == filename]
        where = f" (line {lines[-1]})" if lines and mode == "exec" else ""
        detail = "".join(traceback.format_exception_only(exc)).strip()
        return None, f"{label}: {what} raised {detail}{where}"
    return value, None


# --- report formatting ----------------------------------------------------------


def _short(value: Any, width: int = 100) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= width else text[: width - 1] + "…"


def _count(items: list[str], noun: str) -> str:
    return f"{len(items)} {noun}{'' if len(items) == 1 else 's'}"


def _entry(kind: str, message: str) -> str:
    first, *rest = message.splitlines() or [""]
    return "\n".join([f"{kind}: {first}", *(f"    {line}" for line in rest)])


# --- CLI ------------------------------------------------------------------------


def _cmd_verify(args: argparse.Namespace) -> int:
    import yaml

    from forge.course import load_course

    exam_dir = Path(args.exam_dir)
    if not exam_dir.is_dir():
        print(f"error: {exam_dir} is not a directory", file=sys.stderr)
        return 1
    try:
        course = load_course(Path(args.course))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        report = VerifyReport(ok=False, errors=[f"course {args.course}: {exc}"])
        write_log(exam_dir, report)
    else:
        report = verify_exam(exam_dir, course)
    print(report.text(), end="")
    return 0 if report.ok else 1


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser(
        "verify", help="run every check of an exam and write verify.log (exit 1 on errors)"
    )
    p.add_argument("exam_dir", help="exam directory holding exam.py and spec.yaml")
    p.add_argument(
        "--course", default="course", help="course directory (default: ./course)"
    )
    p.set_defaults(func=_cmd_verify)
