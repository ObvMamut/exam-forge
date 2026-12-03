"""``forge verify``: recompute every answer of an exam before it can ship.

The exam skill writes ``exam.py`` and ``spec.yaml`` into an exam directory and
loops on ``forge verify`` until it is clean. ``exam.py`` defines ``SEED`` and
``build(out: Path) -> dict``; ``build`` generates the data, saves the figures
under ``out/"figures"`` and returns the values ``v`` used by the spec.

Everything runs in this process: ``exam.py`` is imported under a unique module
name, and every exec and eval runs under a SIGALRM time limit, so
``verify_exam`` must be called from the main thread. Figures are checked right
after ``build()``. Expected values are computed and frozen before any reference
code runs (see ``_expected_values``); each check's result is frozen the same
way before it is compared. Texts are rendered last, on a copy.
"""

from __future__ import annotations

import argparse
import ast
import builtins
import cmath
import copy
import hashlib
import importlib.machinery
import importlib.util
import math
import numbers
import os
import pickle
import re
import signal
import sys
import tempfile
import time
import traceback
import uuid
from collections.abc import Iterator, Set
from contextlib import chdir, contextmanager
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
STATE_NAME = "verify.state"  # what an OK verify checked: source hashes, course dir, values
EXAM_FILES = ("exam.py", "spec.yaml")
COURSE_FILES = ("course.yaml", "blueprint.json")
_STATE_VERSION = 1
RESERVED = ("np", "pd", "plt", "v")
_DECIMAL = re.compile(r"\d+[.,]\d+")
# Printed values and comments; ``<% %>`` statements are scanned (``<% set m = 21.63 %>``).
_TEMPLATE_SPAN = re.compile(r"<<.*?>>|<#.*?#>", re.DOTALL)
_TRACEBACK_LINES = 15
_REARM_MIN = 0.05  # seconds: an outer alarm whose deadline passed meanwhile fires this soon
_MISSING = object()
_DEFAULT_REL = Check.model_fields["rel"].default
_DEFAULT_ABS = Check.model_fields["abs"].default
_DEFAULT_TIMEOUT = Check.model_fields["timeout"].default
_PATCHED = "shared modules must not be patched; undone"


@dataclass
class VerifyReport:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    values: dict[str, str] = field(default_factory=dict)
    tolerances: list[str] = field(default_factory=list)  # checks with a non-default rel or abs

    def text(self) -> str:
        """The human-readable report: the OK/FAIL line, errors, warnings, widened tolerances,
        values, then the OK/FAIL line again (the log starts and ends with it)."""
        head = "OK" if self.ok else "FAIL"
        status = f"{head}: {_count(self.errors, 'error')}, {_count(self.warnings, 'warning')}"
        lines = [status]
        lines += [_entry("error", e) for e in self.errors]
        lines += [_entry("warning", w) for w in self.warnings]
        if self.tolerances:
            lines.append(f"tolerances other than the default (rel={_DEFAULT_REL:g}, abs={_DEFAULT_ABS:g}):")
            lines += [f"  {t}" for t in self.tolerances]
        if self.values:
            lines.append("values:")
            lines += [f"  {name} = {value}" for name, value in self.values.items()]
        if len(lines) > 1:
            lines.append(status)
        return "\n".join(lines) + "\n"


class BuildError(Exception):
    """``exam.py`` could not produce its values; the message says why."""


class _Timeout(BaseException):
    """Raised by SIGALRM; not an Exception, so ``except Exception`` in exam code cannot swallow it."""


def verify_exam(exam_dir: Path, course: Course) -> VerifyReport:
    """Build the exam's data, run every check and cross-check the spec.

    First the static rules of ``forge exam selfcheck`` (each problem is an error
    prefixed ``selfcheck:``), then each item's marking against its points. Order after
    ``build()``: the figures (mtimes only, before any expect or check code could save over
    them), the expected values and the Questions' answers, the checks, then the texts, on
    a copy. ``_run_checks`` states what that order leaves open.
    Always writes ``exam_dir/verify.log``; ``ok`` is false if there is any error.
    When ``ok``, also writes ``exam_dir/verify.state`` (see ``write_state``):
    ``forge render`` typesets only what this run checked.
    """
    exam_dir = Path(exam_dir).resolve()
    for name in (LOG_NAME, STATE_NAME):  # a crash must not leave a stale OK behind
        (exam_dir / name).unlink(missing_ok=True)
    hashes = source_hashes(exam_dir, course.dir)  # before anything is read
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
    values = {name: _short(value) for name, value in (v or {}).items()}

    if spec is not None:
        errors += _selfcheck(exam_dir, spec, course)
        errors += _check_points(spec, course)
        errors += _check_marking(spec)
        errors += _check_patterns(spec, course)
        warnings += _decimal_warnings(spec)
        warnings += _selfcheck_warnings(spec)
        if v is not None:
            # First: an expect or a check's code could save a stale figure over itself.
            errors += _check_figures(exam_dir, spec, stamps)
            libs = _libs()
            try:
                copy.deepcopy(v)
            except Exception as exc:  # reported: checks cannot run in isolation
                errors.append(
                    "exam.py: the values of build() cannot be deep-copied "
                    f"({type(exc).__name__}: {exc})"
                )
                expected = None
            else:
                # First, before any reference code or expr can touch v.
                expected = _expected_values(_check_groups(spec), v, libs)
                keys = evaluate_answers(spec, v, libs)
                errors += [err for item in keys.values() for _, err in item.values() if err]
                warnings += _percent_warnings(spec, keys)
                errors += _run_checks(spec, v, libs, expected)
            errors += _check_values(spec, v)
            # Last, and on a copy: Jinja is not sandboxed (``<< v.x.sort() or '' >>``).
            errors += _check_texts(spec, _copy_or_self(v))

    report = VerifyReport(
        ok=not errors,
        errors=errors,
        warnings=warnings,
        values=values,
        tolerances=_tolerances(spec) if spec is not None else [],
    )
    if report.ok and v is not None:
        write_state(exam_dir, hashes, course.dir, v)
    write_log(exam_dir, report)
    return report


def write_log(exam_dir: Path, report: VerifyReport) -> Path:
    path = Path(exam_dir) / LOG_NAME
    path.write_text(report.text(), encoding="utf-8")
    return path


# --- the state an OK verify leaves for render -------------------------------------


def _sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def source_hashes(exam_dir: Path, course_dir: Path) -> dict[str, str | None]:
    """sha256 of every file verify reads (``None`` for a missing one), by file name."""
    exam_dir, course_dir = Path(exam_dir), Path(course_dir)
    files = [exam_dir / n for n in EXAM_FILES] + [course_dir / n for n in COURSE_FILES]
    return {path.name: _sha256(path) for path in files}


def write_state(exam_dir: Path, hashes: dict[str, str | None], course_dir: Path, v: dict[str, Any]) -> Path:
    """Save what verify checked: the source hashes, the course dir and the values.

    Each value is kept as the pickle that ``_freeze`` round-trips. A value that
    cannot be pickled (a function or class defined in exam.py, say) keeps only its
    type name, so render can compare nothing more than that.
    """
    values: dict[str, bytes | None] = {}
    for name, value in v.items():
        try:
            values[name] = _pickled(value)
        except Exception:  # recorded: only its type is compared at render
            values[name] = None
    state = {
        "version": _STATE_VERSION,
        "course_dir": str(Path(course_dir).resolve()),
        "hashes": hashes,
        "values": values,
        "types": {name: type(value).__qualname__ for name, value in v.items()},
    }
    path = Path(exam_dir) / STATE_NAME
    path.write_bytes(_pickled(state))
    return path


def load_state(exam_dir: Path) -> dict[str, Any]:
    """The state of the last OK verify; FileNotFoundError or ValueError if there is none."""
    path = Path(exam_dir) / STATE_NAME
    try:
        state = pickle.loads(path.read_bytes())
    except FileNotFoundError:
        raise
    except Exception as exc:  # reported by the caller: an unreadable state verifies nothing
        raise ValueError(f"{path} is unreadable ({type(exc).__name__})") from None
    if not (isinstance(state, dict) and state.get("version") == _STATE_VERSION):
        raise ValueError(f"{path} is not a verify state of this forge version")
    return state


def changed_values(state: dict[str, Any], v: dict[str, Any]) -> list[str]:
    """Names whose value in ``v`` is not exactly the value verify checked (``state``).

    Equal pickles are equal values. Otherwise ``compare.close`` decides with no
    tolerance (a set pickles in hash order, yet compares equal). A value that verify
    could not pickle is compared by its type name only.
    """
    from forge.exam.compare import close  # numpy and pandas: not at CLI startup

    saved: dict[str, bytes | None] = state["values"]
    changed = [name for name in saved if name not in v]
    for name, value in v.items():
        if name not in saved:
            changed.append(name)
            continue
        blob = saved[name]
        if blob is None:
            if type(value).__qualname__ != state["types"].get(name):
                changed.append(name)
            continue
        try:
            same = _pickled(value) == blob or close(value, pickle.loads(blob), rel=0, abs=0)
        except Exception:  # an unpicklable or uncomparable value is not the one verified
            same = False
        if not same:
            changed.append(name)
    return changed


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
        with _time_limit(BUILD_TIMEOUT) as limit, _no_file_dates():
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
def _no_file_dates() -> Iterator[None]:
    """``SOURCE_DATE_EPOCH`` set (unless it is already) while ``build()`` runs: matplotlib
    then stamps a fixed date in a PDF, SVG or PS figure, so a build run again (by
    render, by sit) writes the same bytes and leaves the exam folder as it was."""
    if "SOURCE_DATE_EPOCH" in os.environ:
        yield
        return
    os.environ["SOURCE_DATE_EPOCH"] = "0"
    try:
        yield
    finally:
        os.environ.pop("SOURCE_DATE_EPOCH", None)


@contextmanager
def _time_limit(seconds: float) -> Iterator[float]:
    """Raise ``_Timeout`` after ``ceil(seconds)`` (at least 1); yields the cutoff.

    Main thread only: elsewhere ``signal.signal`` raises ValueError before any
    alarm is touched. Nests: an alarm already pending (an outer limit) caps
    this one, so an inner limit never runs past the outer deadline (the
    yielded cutoff is then the capped one), and is re-armed with its remaining
    time on exit.
    """
    limit = max(1, math.ceil(seconds))

    def on_alarm(signum: int, frame: FrameType | None) -> None:
        raise _Timeout

    # getitimer, not alarm()'s return value: that may round a sub-second rest to 0.
    pending = signal.getitimer(signal.ITIMER_REAL)[0]
    previous = signal.signal(signal.SIGALRM, on_alarm)
    start = time.monotonic()
    try:
        budget = min(limit, pending) if pending else limit
        signal.setitimer(signal.ITIMER_REAL, budget)
        yield limit if budget == limit else round(budget, 2)
    finally:
        try:
            signal.setitimer(signal.ITIMER_REAL, 0)
        finally:
            if previous is not None:
                signal.signal(signal.SIGALRM, previous)
            if pending:
                rest = pending - (time.monotonic() - start)
                signal.setitimer(signal.ITIMER_REAL, max(rest, _REARM_MIN))


# --- cross-checks ---------------------------------------------------------------


def _labelled(spec: ExamSpec) -> list[tuple[str, Question | Code]]:
    """Gradable items with their label as rendered: ``Question 1.2``, ``Code 2.3``."""
    return [(f"{item.kind.capitalize()} {n}", item) for n, item in item_numbers(spec)]


def _check_groups(spec: ExamSpec) -> list[tuple[str, list[Check], str | None]]:
    """(label, checks, code) of every group of checks: each item's ``checks``, run after its
    code (a Code item's), then a Code item's ``data_checks``, run without it."""
    groups: list[tuple[str, list[Check], str | None]] = []
    for label, item in _labelled(spec):
        groups.append((label, item.checks, item.code if isinstance(item, Code) else None))
        if isinstance(item, Code) and item.data_checks:
            groups.append((f"{label} data checks", item.data_checks, None))
    return groups


def _check_values(spec: ExamSpec, v: dict[str, Any]) -> list[str]:
    """A Code item's ``values`` are build values (selfcheck saw that a check targets each)."""
    return [
        f"{label}: values lists {name}, which build() does not return"
        for label, item in _labelled(spec)
        if isinstance(item, Code)
        for name in item.values
        if name not in v
    ]


def _percent_warnings(spec: ExamSpec, keys: dict[str, dict[str | None, tuple[float | None, str | None]]]) -> list[str]:
    from forge.exam.selfcheck import percent_warnings

    values = {n: {label: value for label, (value, _) in item.items()} for n, item in keys.items()}
    return [f"selfcheck: {w}" for w in percent_warnings(spec, values)]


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


def _selfcheck(exam_dir: Path, spec: ExamSpec, course: Course) -> list[str]:
    """The exam skill's static rules (``forge exam selfcheck``), as errors: verify OK implies them.

    But for an exam that ``predates_marking``: its missing markings, hints and answers
    are one warning (``_selfcheck_warnings``), so that it still verifies and renders.
    The out-of-scope rule needs the blueprint; without one ``_check_patterns`` reports it.
    """
    from forge.exam.selfcheck import check_exam_py, check_spec, code_functions, predates_marking

    problems = check_exam_py(exam_dir, spec.seed, code_functions(spec))
    problems += check_spec(spec, course.blueprint, presence=not predates_marking(spec))
    return [f"selfcheck: {p}" for p in problems]


def _selfcheck_warnings(spec: ExamSpec) -> list[str]:
    from forge.exam.selfcheck import PREDATES_MARKING, integer_warnings, kept_with_nothing_warnings, predates_marking

    old = [PREDATES_MARKING] if predates_marking(spec) else []
    return old + [f"selfcheck: {w}" for w in integer_warnings(spec) + kept_with_nothing_warnings(spec)]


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


def _check_marking(spec: ExamSpec) -> list[str]:
    """An item's marking scheme, when it has one, awards exactly the item's points."""
    errors = []
    for label, item in _labelled(spec):
        total = sum(mark.points for mark in item.marking)
        if item.marking and not math.isclose(total, item.points, rel_tol=0, abs_tol=1e-9):
            errors.append(f"{label}: marking sums to {total:g} points, but the item is worth {item.points:g}")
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


def _tolerances(spec: ExamSpec) -> list[str]:
    """Every check whose ``rel`` or ``abs`` is not the default: a wider one checks less."""
    return [
        f"{label} check {k} `{check.expr}`: rel={check.rel:g}, abs={check.abs:g}"
        for label, checks, _ in _check_groups(spec)
        for k, check in enumerate(checks, start=1)
        if (check.rel, check.abs) != (_DEFAULT_REL, _DEFAULT_ABS)
    ]


def _decimal_warnings(spec: ExamSpec) -> list[str]:
    """Decimal literals typed into a prompt, solution, hint or marking line instead of templated."""
    from forge.exam.selfcheck import worded

    warnings = []
    for label, item in _labelled(spec):
        literals: list[str] = []
        for text in worded(item):
            for match in _DECIMAL.finditer(_TEMPLATE_SPAN.sub(" ", text or "")):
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
                for name in ("prompt", "solution", "ref", "trap", "hint"):
                    text = getattr(item, name)
                    if text is not None:
                        yield f"{labels[id(item)]} {name}", text
                for k, mark in enumerate(item.marking, start=1):
                    yield f"{labels[id(item)]} marking {k}", mark.for_


def _check_texts(spec: ExamSpec, v: dict[str, Any]) -> list[str]:
    errors = []
    for where, text in _texts(spec):
        try:
            render_text(text, v)
        except Exception as exc:  # reported: any rendering failure is an error
            errors.append(f"{where}: {type(exc).__name__}: {exc}")
    return errors


def _fresh(v: dict[str, Any], libs: dict[str, Any]) -> dict[str, Any]:
    """A namespace on a fresh deep copy of ``v``, with a private builtins dict."""
    values = copy.deepcopy(v)
    return {**values, **libs, "v": values, "__builtins__": dict(vars(builtins))}


def _copy_or_self(v: dict[str, Any]) -> dict[str, Any]:
    try:
        return copy.deepcopy(v)
    except Exception:  # already reported as an error by verify_exam
        return v


def _watched(libs: dict[str, Any]) -> dict[str, ModuleType]:
    """The modules verify and ``compare.close`` rely on: np, pd, plt and these."""
    return {**libs, "builtins": builtins, "math": math, "cmath": cmath}


def _snapshot(modules: dict[str, ModuleType]) -> dict[str, dict[str, Any]]:
    """The public top-level attributes of the shared modules."""
    return {
        name: {key: value for key, value in vars(mod).items() if not key.startswith("_")}
        for name, mod in modules.items()
    }


def _undo_patches(modules: dict[str, ModuleType], before: dict[str, dict[str, Any]]) -> list[str]:
    """Put back every attribute changed or deleted since ``before``; their dotted names."""
    changed = []
    for name, attrs in before.items():
        mod = modules[name]
        for key, value in attrs.items():
            if vars(mod).get(key, _MISSING) is not value:
                setattr(mod, key, value)
                changed.append(f"{name}.{key}")
    return changed


def _expected_values(
    groups: list[tuple[str, list[Check], str | None]], v: dict[str, Any], libs: dict[str, Any]
) -> dict[tuple[str, int], tuple[Any, str | None]]:
    """The ``expect`` of every check of the labelled ``groups`` (``_check_groups``), each in its
    own fresh namespace.

    Called before any reference ``code`` or ``expr`` runs (and before any text
    is rendered). Each value is snapshotted at once by a pickle round trip: a
    deep copy would still share closure state, ``lru_cache`` results and the
    objects inside pandas object columns, and the code under test could then
    mutate the expected value in place. An unpicklable expected value is an
    error. Keyed by (label, check number): (value, error).
    """
    modules = _watched(libs)
    expected: dict[tuple[str, int], tuple[Any, str | None]] = {}
    for label, checks, _ in groups:
        for k, check in enumerate(checks, start=1):
            before = _snapshot(modules)
            what = f"check {k} expect `{check.expect}`"
            try:
                result = _run(check.expect, "eval", _fresh(v, libs), check.timeout, label, what)
            finally:
                libs["plt"].close("all")
            changed = _undo_patches(modules, before)
            if changed:
                result = (None, f"{label}: {what} changed {', '.join(changed)} ({_PATCHED})")
            elif result[1] is None:
                result = _snapshot_value(result[0], label, k)
            expected[label, k] = result
    return expected


def _pickled(value: Any) -> bytes:
    return pickle.dumps(value, protocol=pickle.HIGHEST_PROTOCOL)


def _freeze(value: Any) -> Any:
    """An independent copy by pickle round trip; only importable types survive it."""
    return pickle.loads(_pickled(value))


def _snapshot_value(value: Any, label: str, k: int) -> tuple[Any, str | None]:
    """An independent copy of an expected value (pickle round trip), or the error."""
    try:
        return _freeze(value), None
    except Exception as exc:  # reported: a value we cannot freeze cannot be trusted
        return None, (
            f"{label}: expected value of check {k} is not picklable "
            f"({type(exc).__name__}: {exc}); return plain data"
        )


def _run_checks(
    spec: ExamSpec,
    v: dict[str, Any],
    libs: dict[str, Any],
    expected: dict[tuple[str, int], tuple[Any, str | None]],
) -> list[str]:
    """Run each check's ``code`` (Code items) and ``expr`` against its expected value; a
    Code item's ``data_checks`` without its code.

    The expected values were computed and snapshotted beforehand, so nothing
    run here can reach them. Each check gets a fresh deep copy of ``v`` and a
    private builtins dict, and the code is re-run into it. Each result goes
    through the same pickle round trip as the expected values (under the
    check's time limit, since pickling runs the result's own ``__reduce__``):
    an instance of a class defined by the code under test, whose ``__eq__``
    could accept anything, cannot be pickled and is an error. Changes to the
    public top-level attributes of the watched modules (``_watched``) are
    undone before comparing, and reported as errors.

    Limits:

    - A deep copy shares closure state, ``lru_cache`` results and the objects
      inside pandas object columns, so code that mutates those changes what
      later checks' and items' ``code``/``expr`` see (a false failure), and
      what the texts, rendered after the checks, see: a template error such as
      ``<< v.notes()[3] >>`` goes unreported once a check appended to that
      closure's list. Rendering the texts first would be worse: a template
      could then change what the checks see and make a wrong answer pass.
    - Monkeypatching anything else (``np.random.normal = ...``, a submodule,
      any unwatched module) is not defended against: it persists in this
      process. Nor is a result of an importable type whose ``__eq__`` accepts
      anything (``unittest.mock.ANY``), returned as is or rebuilt by a
      crafted ``__reduce__``.
    """
    errors: list[str] = []
    for label, checks, code in _check_groups(spec):
        errors += _item_checks(label, checks, code, v, libs, expected)
    return errors


def _item_checks(
    label: str,
    checks: list[Check],
    code: str | None,
    v: dict[str, Any],
    libs: dict[str, Any],
    expected: dict[tuple[str, int], tuple[Any, str | None]],
    functions: Set[str] = frozenset(),
    names: Set[str] = frozenset(),
) -> list[str]:
    """Run ``checks`` (labelled ``label``), each after ``code`` in the same fresh namespace.

    ``code`` is the item's reference code at verify and a solver's code in ``forge exam
    sit``: both run under the same limits. For a solver's code, ``functions`` and
    ``names`` are what the reference code defines and the checks' ``expr`` read (its
    functions, its other names): taken out of each namespace before ``code`` runs
    (``build()`` may return the same names), ``code`` must define them. The errors, in
    check order.
    """
    modules = _watched(libs)
    errors: list[str] = []
    patched: list[str] = []
    for k, check in enumerate(checks, start=1):
        before = _snapshot(modules)
        code_err = err = None
        try:
            ns = _fresh(v, libs)
            for name in (*functions, *names):
                ns.pop(name, None)
            if code is not None:
                timeout = max(c.timeout for c in checks)
                _, code_err = _run(code, "exec", ns, timeout, label, "code")
            missing = sorted(f for f in functions if f not in ns)
            if code_err is None and missing:
                code_err = f"{label}: function{'s' if len(missing) > 1 else ''} {', '.join(missing)} not defined"
            unset = sorted(n for n in names if n not in ns)
            if code_err is None and unset:
                code_err = f"{label}: {', '.join(unset)} not defined"
            if code_err is None:
                got, err = _run(check.expr, "eval", ns, check.timeout, label, f"check {k} `{check.expr}`")
            if code_err is None and err is None:  # watched: pickling runs exam code
                got, err = _frozen_result(got, check.timeout, label, k)
        finally:
            libs["plt"].close("all")
            patched += [n for n in _undo_patches(modules, before) if n not in patched]
        if code_err:
            errors.append(code_err)
            break  # the same code would fail the same way for every check
        if err is None:
            want, err = expected[label, k]
        if err is None:
            err = _compare(got, want, check, label)
        if err:
            errors.append(err)
    if patched:
        errors.append(f"{label}: changed {', '.join(patched)} ({_PATCHED})")
    return errors


def run_solver_code(spec: ExamSpec, v: dict[str, Any], codes: dict[str, str]) -> dict[str, list[str]]:
    """Each Code item's checks, run with ``codes[<n.m>]`` in place of its reference code
    (its ``data_checks`` are verify's alone: they never see a solver's code).

    ``forge exam sit`` scores a solver's code this way: the runner and the limits of
    ``_run_checks``, and every expected value computed and frozen before any of this
    code runs. What the item's reference code defines and its checks read is out of its
    namespace, so that a function or a name the solver did not write (or misnamed) is not
    found in the values of ``build()``; a later item still sees the reference one there.
    Any other name the reference code binds stays: a build value of that name is the
    solver's to use too.
    Everything runs in a
    new temporary working directory, removed after: a relative path (``plt.savefig("x.png")``)
    writes nothing into the workspace. Code items missing from ``codes`` are skipped.
    The errors per item number; an empty list means every check passed.
    """
    from forge.exam.selfcheck import defined

    libs = _libs()
    items = [(n, f"Code {n}", item) for n, item in item_numbers(spec) if isinstance(item, Code) and n in codes]
    with tempfile.TemporaryDirectory(prefix="forge-sit-code-") as tmp, chdir(tmp):
        expected = _expected_values([(label, item.checks, None) for _, label, item in items], v, libs)
        failures: dict[str, list[str]] = {}
        for n, label, item in items:
            functions, bound, _ = defined(item.code)
            read = _names_used([c.expr for c in item.checks])
            failures[n] = _item_checks(
                label, item.checks, codes[n], v, libs, expected, functions & read, (bound - functions) & read
            )
    return failures


def _names_used(exprs: list[str]) -> set[str]:
    """The names the expressions read (call, pass on or use); none for one that does not parse."""
    names: set[str] = set()
    for expr in exprs:
        try:
            tree = ast.parse(expr, mode="eval")
        except SyntaxError:
            continue
        names.update(node.id for node in ast.walk(tree) if isinstance(node, ast.Name))
    return names


def evaluate_answers(
    spec: ExamSpec, v: dict[str, Any], libs: dict[str, Any] | None = None
) -> dict[str, dict[str | None, tuple[float | None, str | None]]]:
    """Each Question's answer keys, evaluated like an ``expect``: per item number, per label
    (``None`` for a one-value ``answer``), (value, error).

    Each runs in its own fresh check namespace, under the default check time limit. The
    value must be a finite real number (a bool is not one); it is returned as a float.
    """
    libs = _libs() if libs is None else libs
    modules = _watched(libs)
    out: dict[str, dict[str | None, tuple[float | None, str | None]]] = {}
    for n, item in item_numbers(spec):
        if not isinstance(item, Question) or not item.keys():
            continue
        out[n] = {}
        for name, expr in item.keys():
            label, what = f"Question {n}", f"answer `{expr}`" if name is None else f"answer {name} `{expr}`"
            before = _snapshot(modules)
            try:
                value, err = _run(expr, "eval", _fresh(v, libs), _DEFAULT_TIMEOUT, label, what)
            finally:
                libs["plt"].close("all")
            changed = _undo_patches(modules, before)
            if changed:
                out[n][name] = None, f"{label}: {what} changed {', '.join(changed)} ({_PATCHED})"
            elif err is not None:
                out[n][name] = None, err
            elif isinstance(value, bool) or not isinstance(value, numbers.Real):
                out[n][name] = None, f"{label}: {what} gives {_short(value)} ({type(value).__name__}), not a number"
            elif not math.isfinite(number := _as_float(value)):
                out[n][name] = None, f"{label}: {what} gives {_short(value)}, not a finite number"
            else:
                out[n][name] = number, None
    return out


def _as_float(value: numbers.Real) -> float:
    """``float(value)``; an integer too large for a float is infinite."""
    try:
        return float(value)
    except OverflowError:
        return math.inf


def _frozen_result(value: Any, timeout: float, label: str, k: int) -> tuple[Any, str | None]:
    """A check's result after the pickle round trip, under a time limit, or the error."""
    try:
        with _time_limit(timeout) as limit:
            return _freeze(value), None
    except _Timeout:
        return None, f"{label}: check {k} result timeout after {limit}s (while pickling it)"
    except (Exception, SystemExit) as exc:  # reported: a false FAIL, never a false PASS
        return None, (
            f"{label}: check {k} returned an unpicklable value "
            f"({type(exc).__name__}: {exc}); return plain data"
        )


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
