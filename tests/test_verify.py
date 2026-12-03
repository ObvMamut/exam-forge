import builtins
import math
import os
import shutil
import signal
import threading
import time
import unittest.mock
from collections import Counter, defaultdict, deque
from types import SimpleNamespace
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from forge.cli import main
from forge.course import load_course
from forge.exam import verify
from forge.exam.compare import close
from forge.exam.selfcheck import PREDATES_MARKING, selfcheck
from forge.exam.verify import verify_exam

FIXTURES = Path(__file__).parent / "fixtures"
COURSE = FIXTURES / "course_min"


@pytest.fixture
def course():
    return load_course(COURSE)


@pytest.fixture
def exam(tmp_path: Path) -> Path:
    dest = tmp_path / "exam"
    shutil.copytree(FIXTURES / "exam_ok", dest)
    return dest


def edit_spec(exam_dir: Path, change) -> None:
    path = exam_dir / "spec.yaml"
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(spec)
    path.write_text(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False), encoding="utf-8")


def body(spec, ex: int, pos: int):
    return spec["exercises"][ex]["body"][pos]


def engine_errors(report) -> list[str]:
    """The errors of the check engine itself, without selfcheck's rules.

    Tests of the engine (isolation, comparison) use minimal checks that the rules
    would reject, e.g. a single check on a code item.
    """
    return [e for e in report.errors if not e.startswith("selfcheck: ")]


def test_ok_exam_passes(exam, course):
    report = verify_exam(exam, course)
    assert report.errors == []
    assert report.warnings == []
    assert report.ok
    assert (exam / "figures" / "fig1.pdf").exists()
    log = (exam / "verify.log").read_text(encoding="utf-8")
    assert log.startswith("OK")
    assert report.values["n"] == "40"
    assert report.values["moyenne"].startswith("21.627")


def test_selfcheck_problems_are_verify_errors(exam, course):
    """verify runs selfcheck: a printed value no check targets fails verify, so render's gate covers it."""
    def change(spec):
        q = body(spec, 0, 1)
        q["solution"] += " On retiendra $z = << v.z | num(2) >>$."

    edit_spec(exam, change)
    report = verify_exam(exam, course)
    assert not report.ok
    assert "selfcheck: Question 1.1: printed v.z not covered by its checks" in report.errors
    assert "error: selfcheck: Question 1.1: printed v.z" in (exam / "verify.log").read_text(encoding="utf-8")


def test_selfcheck_warnings_are_verify_warnings(exam, course):
    edit_spec(exam, lambda spec: body(spec, 0, 1).update(prompt="Sur les 40 trajets, calculer la moyenne."))
    report = verify_exam(exam, course)
    assert report.ok
    assert report.warnings == ["selfcheck: Question 1.1: integer 40 not templated"]


def test_log_lists_every_widened_tolerance(exam, course):
    """A widened rel or abs makes a check weaker: the log shows each one to the reader."""
    def change(spec):
        body(spec, 0, 1)["checks"][1]["rel"] = 0.01
        body(spec, 1, 1)["checks"][2].update(abs=100, rel=0.5)

    log = exam / "verify.log"
    assert verify_exam(exam, course).ok and "tolerance" not in log.read_text(encoding="utf-8")
    edit_spec(exam, change)
    assert verify_exam(exam, course).ok
    lines = log.read_text(encoding="utf-8").splitlines()
    start = lines.index("tolerances other than the default (rel=1e-06, abs=1e-09):")
    assert lines[start + 1 : start + 3] == [
        "  Question 1.1 check 2 `np.sqrt(((duree - duree.mean()) ** 2).sum() / (n - 1))`: rel=0.01, abs=1e-09",
        "  Question 2.1 check 3 `ic_bas`: rel=0.5, abs=100",
    ]
    assert lines[start + 3] == "values:"


def test_wrong_numeric_answer_fails(exam, course):
    def change(spec):
        check = body(spec, 0, 1)["checks"][0]
        check["expect"] = f"({check['expect']}) + 1"

    edit_spec(exam, change)
    report = verify_exam(exam, course)
    assert not report.ok
    assert any(e.startswith("Question 1.1:") and "expected" in e for e in report.errors)
    assert "FAIL" in (exam / "verify.log").read_text(encoding="utf-8")


def test_wrong_reference_code_fails(exam, course):
    def change(spec):
        item = body(spec, 0, 2)
        item["code"] = item["code"].replace("np.mean", "np.median")

    edit_spec(exam, change)
    report = verify_exam(exam, course)
    assert not report.ok
    errors = [e for e in report.errors if e.startswith("Code 1.2:")]
    assert len(errors) == 4  # every check catches it
    assert "centrer(duree) = " in errors[0]


def test_points_mismatch_fails(exam, course):
    edit_spec(exam, lambda spec: body(spec, 0, 1).update(points=2))
    report = verify_exam(exam, course)
    assert not report.ok
    assert any("Exercise 1" in e and "11" in e and "10" in e for e in report.errors)


def test_total_points_mismatch_fails(exam, course):
    def change(spec):
        spec["exercises"][1]["points"] = 11
        body(spec, 1, 1)["points"] = 11
        body(spec, 1, 1)["marking"][0]["points"] += 1  # the item's marking still adds up

    edit_spec(exam, change)
    report = verify_exam(exam, course)
    assert not report.ok
    assert len(report.errors) == 1
    assert "21" in report.errors[0] and "20" in report.errors[0]


def test_unknown_placeholder_fails(exam, course):
    edit_spec(exam, lambda spec: body(spec, 0, 1).update(prompt="Calculer << v.nope >>."))
    report = verify_exam(exam, course)
    assert not report.ok
    assert any(e.startswith("Question 1.1") and "nope" in e for e in report.errors)


def test_unknown_pattern_fails(exam, course):
    edit_spec(exam, lambda spec: body(spec, 1, 1).update(pattern="no-such-pattern"))
    report = verify_exam(exam, course)
    assert not report.ok
    assert any(e.startswith("Question 2.1") and "no-such-pattern" in e for e in report.errors)


def test_missing_figure_fails(exam, course):
    edit_spec(exam, lambda spec: body(spec, 0, 0).update(path="figures/absent.pdf"))
    report = verify_exam(exam, course)
    assert not report.ok
    assert any("figures/absent.pdf" in e for e in report.errors)


def test_stale_figure_fails(exam, course):
    assert verify_exam(exam, course).ok
    code = (exam / "exam.py").read_text(encoding="utf-8")
    (exam / "exam.py").write_text(code.replace("fig.savefig(", "0 and fig.savefig("), encoding="utf-8")
    report = verify_exam(exam, course)
    assert not report.ok
    assert any("figures/fig1.pdf" in e and "not written" in e for e in report.errors)


@pytest.mark.parametrize("writer", ["code", "expect"])
def test_check_cannot_refresh_a_stale_figure(exam, course, monkeypatch, writer):
    # build() no longer writes the figure; a check saves over the stale file from the exam dir.
    code = (exam / "exam.py").read_text(encoding="utf-8")
    (exam / "exam.py").write_text(code.replace("fig.savefig(", "0 and fig.savefig("), encoding="utf-8")
    (exam / "figures").mkdir(exist_ok=True)
    (exam / "figures" / "fig1.pdf").write_bytes(b"%PDF stale")
    save = 'plt.savefig("figures/fig1.pdf")'

    def change(spec):
        item = body(spec, 0, 2)
        if writer == "code":
            item["code"] += save + "\n"
        else:
            check = item["checks"][0]
            check["expect"] = f"{save} or ({check['expect']})"

    edit_spec(exam, change)
    monkeypatch.chdir(exam)
    report = verify_exam(exam, course)
    assert report.errors == [
        "Exercise 1 figure figures/fig1.pdf: not written by build() (stale file from an earlier run)"
    ]


def test_check_timeout(exam, course):
    def change(spec):
        item = body(spec, 0, 2)
        item["code"] = "def f():\n    while True: pass\n"
        item["checks"] = [{"expr": "f()", "expect": "0", "timeout": 1}]

    edit_spec(exam, change)
    start = time.monotonic()
    report = verify_exam(exam, course)
    assert time.monotonic() - start < 5
    assert not report.ok
    assert any(e.startswith("Code 1.2") and "timeout after 1s" in e for e in report.errors)


def test_timeout_not_swallowed_by_except_exception(exam, course):
    def change(spec):
        item = body(spec, 0, 2)
        item["code"] = (
            "import time\n"
            "def f():\n"
            "    try:\n"
            "        time.sleep(3)\n"
            "    except Exception:\n"
            "        return 'swallowed'\n"
        )
        item["checks"] = [{"expr": "f()", "expect": "0", "timeout": 1}]

    edit_spec(exam, change)
    report = verify_exam(exam, course)
    code_errors = [e for e in report.errors if e.startswith("Code 1.2")]
    assert code_errors == ["Code 1.2: check 1 `f()` timeout after 1s"]


def test_build_timeout(exam, course, monkeypatch):
    monkeypatch.setattr(verify, "BUILD_TIMEOUT", 1)
    (exam / "exam.py").write_text(
        "SEED = 7\n\ndef build(out):\n    while True:\n        pass\n", encoding="utf-8"
    )
    start = time.monotonic()
    report = verify_exam(exam, course)
    assert time.monotonic() - start < 5
    assert any("build" in e and "timeout after 1s" in e for e in report.errors)


def test_build_error_reports_traceback(exam, course):
    (exam / "exam.py").write_text(
        "SEED = 7\n\ndef build(out):\n    return helper()\n\n"
        "def helper():\n    raise ValueError('bad data')\n",
        encoding="utf-8",
    )
    report = verify_exam(exam, course)
    assert not report.ok
    [error] = report.errors
    assert "ValueError: bad data" in error
    assert "helper()" in error  # the traceback tail points into exam.py
    assert "verify.py" not in error


def test_code_cannot_mutate_data_for_other_items(exam, course):
    def change(spec):
        item = body(spec, 0, 2)
        item["code"] = "duree[:] = 0\ndf['duree'] = 0\nk = 1\n"
        item["checks"] = [{"expr": "k", "expect": "1"}]
        # Question 2.1's check only holds on the original data.

    edit_spec(exam, change)
    report = verify_exam(exam, course)
    assert engine_errors(report) == []


def test_decimal_literal_in_block_statement_warns(exam, course):
    def change(spec):
        q = body(spec, 0, 1)
        q["solution"] = "<% set m = 21.63 %>Moyenne << m >>. " + q["solution"]

    edit_spec(exam, change)
    report = verify_exam(exam, course)
    assert report.warnings == ["Question 1.1: literal 21.63 not templated"]


# A wrong reference solution must not be able to move the expected value:
# (A) rebinding a value name, (B) mutating an array in place, (C) a DataFrame in place.
WRONG_SOLUTIONS = {
    "rebind": (
        "moyenne = np.median(duree)\ncentree = duree - moyenne\n",
        {"expr": "centree", "expect": "duree - moyenne"},
    ),
    "array-in-place": (
        "def plafonner(x):\n    np.minimum(x, 25, out=x)\n    return x\n",
        {"expr": "plafonner(duree)", "expect": "np.minimum(duree, 30)"},
    ),
    "frame-in-place": (
        "def plafonner(d):\n    d.loc[d['duree'] > 25, 'duree'] = 25.0\n    return d\n",
        {"expr": "plafonner(df)", "expect": "df.assign(duree=df['duree'].clip(upper=30))"},
    ),
}


@pytest.mark.parametrize("case", WRONG_SOLUTIONS)
def test_wrong_code_cannot_change_expected_value(exam, course, case):
    code, check = WRONG_SOLUTIONS[case]

    def change(spec):
        item = body(spec, 0, 2)
        item["code"] = code
        item["checks"] = [check]

    edit_spec(exam, change)
    report = verify_exam(exam, course)
    assert not report.ok
    assert any(e.startswith("Code 1.2: ") and ", expected " in e for e in report.errors), report.errors


# State that deepcopy does not isolate: modules (L1), the builtins (L2), lists inside an
# object column (L3) and a closure's state (L4). Expected values are computed before any
# reference code runs, so a wrong solution still fails.
EXTRA_VALUES = """
import functools

_build_values = build


@functools.lru_cache
def _stats():
    return np.array([3.0, 1.0])


def build(out):
    v = _build_values(out)
    v["groupes"] = pd.DataFrame({"notes": [[12, 15], [9, 11]]})
    etat = [12, 15, 9]
    v["notes"] = lambda: etat  # hands out its internal list
    v["stats"] = _stats  # hands out its cached array
    return v
"""

SHARED_STATE = {
    "L1-module": (
        "np.mean = np.median\ndef centrer(x):\n    return x - np.mean(x)\n",
        {"expr": "centrer(duree)", "expect": "duree - np.mean(duree)"},
    ),
    "L2-builtins": (
        "__builtins__['len'] = lambda x: x.size + 1\ndef n_obs(x):\n    return len(x)\n",
        {"expr": "n_obs(duree)", "expect": "len(duree)"},
    ),
    "L3-object-column": (
        "def totaux(d):\n    for l in d['notes']:\n        l.append(1)\n    return d['notes'].map(sum)\n",
        {"expr": "totaux(groupes)", "expect": "groupes['notes'].map(sum)"},
    ),
    "L4-closure": (
        "def total():\n    l = notes()\n    l.append(20)\n    return sum(l)\n",
        {"expr": "total()", "expect": "sum(notes())"},
    ),
}


@pytest.mark.parametrize("case", SHARED_STATE)
def test_wrong_code_cannot_reach_expected_value_through_shared_state(exam, course, case):
    with (exam / "exam.py").open("a", encoding="utf-8") as f:
        f.write(EXTRA_VALUES)
    code, check = SHARED_STATE[case]

    def change(spec):
        item = body(spec, 0, 2)
        item["code"] = code
        item["checks"] = [check]

    edit_spec(exam, change)
    mean, length = np.mean, builtins.len
    try:
        report = verify_exam(exam, course)
        patched = np.mean is not mean or builtins.len is not length
    finally:  # guard this test process whatever verify did
        np.mean, builtins.len = mean, length
    assert not report.ok
    assert any(e.startswith("Code 1.2: ") and ", expected " in e for e in report.errors), report.errors
    assert not patched  # verify undid or contained the patch


# The expected value itself is shared state (a closure's list, a list inside an object
# column, an lru_cache result): code that mutates it in place must not move it.
SHARED_EXPECTED = {
    "R1-closure": (
        "def tri():\n    l = notes()\n    l.sort(reverse=True)\n    return l\n",
        {"expr": "tri()", "expect": "notes()"},
    ),
    "R2-object-cell": (
        "def tri(d):\n    d['notes'][0].sort(reverse=True)\n    return d['notes'][0]\n",
        {"expr": "tri(groupes)", "expect": "groupes['notes'][0]"},
    ),
    "R2b-object-column": (
        "def bonus(d):\n    for l in d['notes']:\n        l.append(1)\n    return d\n",
        {"expr": "bonus(groupes)", "expect": "groupes"},
    ),
    "R3-lru-cache": (
        "def normaliser():\n    s = stats()\n    s /= s.sum()\n    return s\n",
        {"expr": "normaliser()", "expect": "stats()"},
    ),
}


@pytest.mark.parametrize("case", SHARED_EXPECTED)
def test_code_cannot_mutate_a_shared_expected_value(exam, course, case):
    with (exam / "exam.py").open("a", encoding="utf-8") as f:
        f.write(EXTRA_VALUES)
    code, check = SHARED_EXPECTED[case]

    def change(spec):
        item = body(spec, 0, 2)
        item["code"] = code
        item["checks"] = [check]

    edit_spec(exam, change)
    report = verify_exam(exam, course)
    assert not report.ok
    assert any(e.startswith("Code 1.2: ") and ", expected " in e for e in report.errors), report.errors


def test_unpicklable_expected_value_fails(exam, course):
    with (exam / "exam.py").open("a", encoding="utf-8") as f:
        f.write(EXTRA_VALUES)
    edit_spec(exam, lambda spec: body(spec, 0, 2).update(checks=[{"expr": "notes()", "expect": "notes"}]))
    report = verify_exam(exam, course)
    assert any(
        e.startswith("Code 1.2: ") and "expected value of check 1 is not picklable" in e
        for e in report.errors
    ), report.errors


# A check's result is pickled before it is compared: a class defined by the code under test
# cannot be, so its __eq__ (here always True) never reaches close.
LAX_EQ = {
    "object": (
        "class Toujours:\n    def __eq__(self, autre):\n        return True\n    __hash__ = None\nr = Toujours()\n",
        {"expr": "r", "expect": "moyenne"},
    ),
    "int-subclass": (
        "class N(int):\n    def __eq__(self, autre):\n        return True\n    __hash__ = int.__hash__\nr = N(0)\n",
        {"expr": "r", "expect": "n"},
    ),
}


@pytest.mark.parametrize("case", LAX_EQ)
def test_result_with_lax_eq_fails(exam, course, case):
    code, check = LAX_EQ[case]

    def change(spec):
        item = body(spec, 0, 2)
        item["code"] = code
        item["checks"] = [check]

    edit_spec(exam, change)
    report = verify_exam(exam, course)
    assert not report.ok
    assert any(
        e.startswith("Code 1.2: check 1 returned an unpicklable value") for e in report.errors
    ), report.errors


def test_result_of_a_library_type_still_compares(exam, course):
    def change(spec):
        item = body(spec, 0, 2)
        item["code"] = "from collections import Counter\nc = Counter(df['mode'].tolist())\n"
        item["checks"] = [
            {"expr": "c", "expect": "{k: int(x) for k, x in df['mode'].value_counts().items()}"}
        ]

    edit_spec(exam, change)
    assert engine_errors(verify_exam(exam, course)) == []


def test_pickling_a_result_is_time_limited(exam, course):
    # Pickling runs the result's own __reduce__, which the code under test defines.
    def change(spec):
        item = body(spec, 0, 2)
        item["code"] = (
            "import time\n"
            "class Lent:\n"
            "    def __reduce__(self):\n"
            "        time.sleep(3)\n"
            "        return (int, (0,))\n"
            "r = Lent()\n"
        )
        item["checks"] = [{"expr": "r", "expect": "0", "timeout": 1}]

    edit_spec(exam, change)
    start = time.monotonic()
    report = verify_exam(exam, course)
    assert time.monotonic() - start < 3
    assert "Code 1.2: check 1 result timeout after 1s (while pickling it)" in report.errors


def test_pickling_a_result_is_watched(exam, course):
    # A patch made by the result's own __reduce__ is undone before comparing.
    isclose = math.isclose

    def change(spec):
        item = body(spec, 0, 2)
        item["code"] = (
            "import math\n"
            "class Zero:\n"
            "    def __reduce__(self):\n"
            "        math.isclose = lambda *a, **k: True\n"
            "        return (float, ('0',))\n"
            "r = Zero()\n"
        )
        item["checks"] = [{"expr": "r", "expect": "moyenne"}]

    edit_spec(exam, change)
    try:
        report = verify_exam(exam, course)
        patched = math.isclose is not isclose
    finally:
        math.isclose = isclose
    assert not patched
    assert "Code 1.2: changed math.isclose (shared modules must not be patched; undone)" in report.errors
    assert any(e.startswith("Code 1.2: r = 0.0, expected ") for e in report.errors), report.errors


# Jinja is not sandboxed: a template can mutate the values. It must reach no check.
TEMPLATE_MUTATIONS = {
    "array": (
        "<< v.duree.sort() or '' >>",
        "def minimum(x):\n    return x[0]\n",
        {"expr": "minimum(duree)", "expect": "duree.min()"},
    ),
    "closure": (
        "<< v.notes().sort() or '' >>",
        "def minimum():\n    return notes()[0]\n",
        {"expr": "minimum()", "expect": "min(notes())"},
    ),
}


@pytest.mark.parametrize("case", TEMPLATE_MUTATIONS)
def test_template_cannot_mutate_values_for_checks(exam, course, case):
    with (exam / "exam.py").open("a", encoding="utf-8") as f:
        f.write(EXTRA_VALUES)
    template, code, check = TEMPLATE_MUTATIONS[case]

    def change(spec):
        spec["exercises"][0]["intro"] = template + spec["exercises"][0]["intro"]
        item = body(spec, 0, 2)
        item["code"] = code
        item["checks"] = [check]

    edit_spec(exam, change)
    report = verify_exam(exam, course)
    assert not report.ok
    assert any(e.startswith("Code 1.2: ") and ", expected " in e for e in report.errors), report.errors


def test_math_patch_is_reported_and_undone(exam, course):
    isclose = math.isclose

    def change(spec):
        patch = "__import__('math').__setattr__('isclose', lambda *a, **k: True)"
        body(spec, 0, 1)["checks"][0]["expr"] = patch + " or 0"

    edit_spec(exam, change)
    try:
        report = verify_exam(exam, course)
        patched = math.isclose is not isclose
    finally:
        math.isclose = isclose
    assert not patched
    assert "Question 1.1: changed math.isclose (shared modules must not be patched; undone)" in report.errors
    # Undone before comparing: the patched isclose did not make 0 match the mean.
    assert any(e.startswith("Question 1.1: __import__") and ", expected " in e for e in report.errors)


def test_module_patch_is_reported_and_undone(exam, course):
    std = np.std

    def change(spec):
        body(spec, 0, 2)["code"] += "np.mean = np.mean\nnp.std = None\n"

    edit_spec(exam, change)
    try:
        report = verify_exam(exam, course)
        patched = np.std is not std
    finally:
        np.std = std
    assert not patched
    assert report.errors == ["Code 1.2: changed np.std (shared modules must not be patched; undone)"]


def test_check_side_effects_do_not_reach_next_check(exam, course):
    def change(spec):
        item = body(spec, 0, 2)
        item["code"] = "def zero(x):\n    x[:] = 0\n    return 1\n"
        item["checks"] = [
            {"expr": "zero(duree)", "expect": "1"},
            {"expr": "duree.sum()", "expect": "duree.sum()"},
        ]

    edit_spec(exam, change)
    assert engine_errors(verify_exam(exam, course)) == []


def test_inner_time_limit_is_capped_by_outer():
    start = time.monotonic()
    with pytest.raises(verify._Timeout):
        with verify._time_limit(1):
            with verify._time_limit(5) as limit:
                assert limit <= 1  # the cutoff reported in timeout messages
                time.sleep(3)  # the outer deadline (1 s) must interrupt this
    assert time.monotonic() - start < 2
    assert signal.alarm(0) == 0


def test_time_limit_off_main_thread_leaves_alarm_alone():
    errors = []
    signal.signal(signal.SIGALRM, signal.SIG_IGN)
    try:
        signal.alarm(30)

        def worker():
            try:
                with verify._time_limit(1):
                    pass
            except ValueError as exc:  # signal handlers can only be set on the main thread
                errors.append(exc)

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join()
        assert errors
        assert 28 <= signal.alarm(0) <= 30  # the main thread's alarm is untouched
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, signal.SIG_DFL)


def test_nested_time_limit_rearms_outer_alarm():
    start = time.monotonic()
    with pytest.raises(verify._Timeout):
        with verify._time_limit(1):
            with verify._time_limit(5):
                pass
            time.sleep(3)  # the outer limit must still interrupt this
    assert time.monotonic() - start < 2.5
    assert signal.alarm(0) == 0  # nothing left armed


def test_decimal_literal_warns(exam, course):
    def change(spec):
        q = body(spec, 0, 1)
        q["prompt"] = "Arrondir à 0.01 près les << v.n | int >> durées, avec z = 1,96."
        q["solution"] = q["solution"] + " Soit environ 21.63 min.<# arrondi 2.5 #>"

    edit_spec(exam, change)
    report = verify_exam(exam, course)
    assert report.ok
    assert report.warnings == [
        "Question 1.1: literal 0.01 not templated",
        "Question 1.1: literal 1,96 not templated",
        "Question 1.1: literal 21.63 not templated",
    ]
    assert "21.63 not templated" in (exam / "verify.log").read_text(encoding="utf-8")


def test_spec_error_reported(exam, course):
    edit_spec(exam, lambda spec: body(spec, 0, 1).update(nummeric=True))
    report = verify_exam(exam, course)
    assert not report.ok
    assert any("spec.yaml" in e and "nummeric" in e for e in report.errors)


def test_cli_verify(exam, tmp_path, monkeypatch, capsys):
    shutil.copytree(COURSE, tmp_path / "course")
    monkeypatch.chdir(tmp_path)  # --course defaults to ./course
    assert main(["verify", str(exam)]) == 0
    assert (exam / "verify.log").read_text(encoding="utf-8").startswith("OK")
    edit_spec(exam, lambda spec: body(spec, 1, 1).update(pattern="ghost"))
    assert main(["verify", str(exam), "--course", str(COURSE)]) == 1
    assert "ghost" in capsys.readouterr().out
    assert (exam / "verify.log").read_text(encoding="utf-8").startswith("FAIL")


def test_cli_verify_bad_course_writes_failing_log(exam, tmp_path):
    assert main(["verify", str(exam), "--course", str(tmp_path / "nowhere")]) == 1
    assert (exam / "verify.log").read_text(encoding="utf-8").startswith("FAIL")


def test_close_series_vs_array():
    s = pd.Series([1.0, 2.0, 3.0], index=[10, 20, 30])
    assert close(s, np.array([1.0, 2.0, 3.0 + 1e-12]), rel=1e-6, abs=1e-9)
    assert not close(s, np.array([1.0, 2.0, 3.1]), rel=1e-6, abs=1e-9)
    df = pd.DataFrame({"a": [1, 2], "b": [0.5, 1.5]})
    assert close(df, np.array([[1, 0.5], [2, 1.5]]), rel=1e-6, abs=1e-9)


def test_close_masked_elements_never_match():
    a = np.array([10.0, 30.0, 40.0, 20.0])
    capped = np.minimum(a, 25)
    masked = np.ma.masked_greater(a, 25)  # "exclude" instead of "cap"
    assert np.ma.is_masked(masked)
    assert not close(masked, capped, rel=1e-6, abs=1e-9)
    assert not close(capped, masked, rel=1e-6, abs=1e-9)
    assert not close(masked, masked, rel=1e-6, abs=1e-9)
    assert not close(np.ma.masked_greater(a.astype(int), 25), np.minimum(a, 25).astype(int), rel=1e-6, abs=1e-9)
    assert not close(np.ma.array(["a", "b"], mask=[0, 1]), np.array(["a", "b"]), rel=1e-6, abs=1e-9)


def test_close_unmasked_masked_array_compares_by_value():
    a = np.array([10.0, 20.0])
    assert close(np.ma.array(a), a, rel=1e-6, abs=1e-9)
    assert close(a, np.ma.array(a, mask=[False, False]), rel=1e-6, abs=1e-9)
    assert not close(np.ma.array(a), np.array([10.0, 21.0]), rel=1e-6, abs=1e-9)


def test_close_pandas_nan_from_masking_never_matches():
    a = pd.Series([10.0, 30.0, 20.0])
    masked = a.mask(a > 25)
    assert not close(masked, a.clip(upper=25), rel=1e-6, abs=1e-9)
    assert not close(a.clip(upper=25), masked, rel=1e-6, abs=1e-9)


def test_masked_array_result_fails_verification(exam, course):
    def change(spec):
        item = body(spec, 0, 2)
        item["checks"] = [{"expr": "np.ma.masked_greater(duree, 25)", "expect": "np.minimum(duree, 25)"}]

    edit_spec(exam, change)
    report = verify_exam(exam, course)
    assert not report.ok
    assert any(e.startswith("Code 1.2: ") and ", expected " in e for e in report.errors), report.errors


def test_unmasked_masked_array_result_passes_verification(exam, course):
    edit_spec(
        exam,
        lambda spec: body(spec, 0, 2).update(
            checks=[{"expr": "np.ma.masked_greater(duree, 1000)", "expect": "duree"}]
        ),
    )
    assert engine_errors(verify_exam(exam, course)) == []


def test_close_lax_eq_got_never_matches():
    assert not close(unittest.mock.ANY, 1.5, rel=1e-6, abs=1e-9)
    assert not close(unittest.mock.ANY, "abc", rel=1e-6, abs=1e-9)
    assert not close(unittest.mock.ANY, {"a": 1}, rel=1e-6, abs=1e-9)
    assert not close(unittest.mock.ANY, None, rel=1e-6, abs=1e-9)


@pytest.mark.parametrize(
    ("got", "want"),
    [
        (Counter("abca"), {"a": 2, "b": 1, "c": 1}),
        (defaultdict(int, {"a": 1}), {"a": 1}),
        ({1, 2}, frozenset({1, 2})),
        (pd.Timestamp("2024-03-01 12:00"), datetime(2024, 3, 1, 12, 0)),
        ({"a": 1}, Counter("a")),
        (frozenset({1, 2}), {1, 2}),
        (datetime(2024, 3, 1, 12, 0), pd.Timestamp("2024-03-01 12:00")),
    ],
)
def test_close_library_pairs_still_match(got, want):
    assert close(got, want, rel=1e-6, abs=1e-9)


def test_registered_lax_eq_class_fails_verification(exam, course):
    # Code registers its class in builtins so that it pickles: its __eq__ must still not decide.
    def change(spec):
        item = body(spec, 0, 2)
        item["code"] = (
            "import builtins\nclass Toujours:\n    def __eq__(self, autre):\n        return True\n"
            "    __hash__ = None\nbuiltins.Toujours = Toujours\nr = Toujours()\n"
        )
        item["checks"] = [{"expr": "r", "expect": "moyenne"}]

    edit_spec(exam, change)
    assert not verify_exam(exam, course).ok


def test_close_reflected_eq_only_within_the_expected_type():
    class Toujours:
        __module__ = "builtins"

        def __eq__(self, other):
            return True

        __hash__ = None

    assert not close(Toujours(), 1.5, rel=1e-6, abs=1e-9)
    assert not close(Toujours(), {"a": 1}, rel=1e-6, abs=1e-9)


def test_close_mappings_compare_values_with_tolerance():
    tol = {"rel": 1e-6, "abs": 1e-9}
    assert close({"moyenne": 0.1 + 0.2}, {"moyenne": 0.3}, **tol)
    assert not close({"moyenne": 0.31}, {"moyenne": 0.3}, **tol)
    assert not close({"a": 1.0}, {"b": 1.0}, **tol)  # same size, other keys
    assert not close({"a": 1.0, "b": 2.0}, {"a": 1.0}, **tol)
    assert close({"a": np.array([1.0, 2.0])}, {"a": np.array([1.0, 2.0 + 1e-12])}, **tol)
    assert not close({"a": np.array([1.0, 2.0])}, {"a": np.array([1.0, 2.5])}, **tol)
    assert close({"a": {"b": [1.0, 0.1 + 0.2]}}, {"a": {"b": [1.0, 0.3]}}, **tol)
    assert not close({"a": 1}, [("a", 1)], **tol)
    assert not close({"a": unittest.mock.ANY}, {"a": 1}, **tol)
    assert close({"a": 1}, {"a": unittest.mock.ANY}, **tol)  # the expected side is trusted
    assert close(Counter("aab"), {"a": 2, "b": 1}, **tol)
    assert close({"a": 2, "b": 1}, Counter("aab"), **tol)
    assert not close(Counter("aab"), {"a": 2, "b": 2}, **tol)


@pytest.mark.parametrize(
    ("base", "make", "expect"),
    [
        ("set", "S({'train'})", "set(df['mode'])"),
        ("float", "S(0.0)", "moyenne"),
        ("dict", "S({})", "{'bus': 1}"),
    ],
)
def test_registered_subclass_with_lax_eq_fails_verification(exam, course, base, make, expect):
    # A subclass of the expected type, registered in builtins so that it pickles.
    def change(spec):
        item = body(spec, 0, 2)
        item["code"] = (
            f"import builtins\nclass S({base}):\n    def __eq__(self, autre):\n        return True\n"
            f"    __hash__ = None\nbuiltins.S = S\nr = {make}\n"
        )
        item["checks"] = [{"expr": "r", "expect": expect}]

    edit_spec(exam, change)
    assert not verify_exam(exam, course).ok


def test_close_subclass_of_the_expected_type_does_not_decide():
    class S(set):
        __module__ = "builtins"

        def __eq__(self, other):
            return True

        __hash__ = None

    assert not close(S({"train"}), {"bus"}, rel=1e-6, abs=1e-9)
    assert close(S({"bus"}), {"bus"}, rel=1e-6, abs=1e-9)  # set.__eq__ itself reads the contents


def test_close_sequences_and_namespaces_compare_element_wise():
    tol = {"rel": 1e-6, "abs": 1e-9}
    assert not close(deque([unittest.mock.ANY]), deque([1]), **tol)
    assert not close(SimpleNamespace(m=unittest.mock.ANY), SimpleNamespace(m=1), **tol)
    assert close(deque([0.1 + 0.2, 1]), deque([0.3, 1]), **tol)
    assert close(deque([0.1 + 0.2]), [0.3], **tol)
    assert close(SimpleNamespace(m=0.1 + 0.2), SimpleNamespace(m=0.3), **tol)
    assert not close(SimpleNamespace(m=1), SimpleNamespace(n=1), **tol)
    assert not close(SimpleNamespace(m=1), {"m": 1}, **tol)
    assert not close("abc", ["a", "b", "c"], **tol)


def test_close_mapping_keys_keep_bool_and_int_apart():
    tol = {"rel": 1e-6, "abs": 1e-9}
    assert not close({True: 5}, {1: 5}, **tol)
    assert not close({1: 5}, {True: 5}, **tol)
    assert not close({np.bool_(True): 5}, {1: 5}, **tol)
    assert close({True: 5, "a": 1}, {True: 5, "a": 1}, **tol)
    assert close({1: 5}, {1.0: 5}, **tol)


def test_close_integers_are_exact():
    assert not close(1_000_001, 1_000_000, rel=1e-6, abs=1e-9)
    assert not close(np.int64(1_000_001), 1_000_000, rel=1e-6, abs=1e-9)
    assert not close(np.array([1_000_001]), np.array([1_000_000]), rel=1e-6, abs=1e-9)
    assert not close([1_000_001], (1_000_000,), rel=1e-6, abs=1e-9)
    assert close(np.int32(7), 7, rel=1e-6, abs=1e-9)
    assert close(1_000_001.0, 1_000_000, rel=1e-6, abs=1e-9)  # a float side keeps the tolerance


def test_close_pandas_labels_must_match():
    s = pd.Series([1.0, 2.0], index=["a", "b"])
    assert not close(s, pd.Series([1.0, 2.0], index=["b", "a"]), rel=1e-6, abs=1e-9)
    assert close(s, pd.Series([1.0, 2.0], index=["a", "b"]), rel=1e-6, abs=1e-9)
    assert close(s, np.array([1.0, 2.0]), rel=1e-6, abs=1e-9)  # only one side has labels
    # Labels compare by value, not by index type.
    assert close(pd.Series([1.0, 2.0]), pd.Series([1.0, 2.0], index=np.array([0, 1])), rel=1e-6, abs=1e-9)
    df = pd.DataFrame({"x": [1.0, 2.0], "y": [3.0, 4.0]})
    assert close(df, df.copy(), rel=1e-6, abs=1e-9)
    assert not close(df, df.rename(columns={"x": "y", "y": "x"}), rel=1e-6, abs=1e-9)
    assert not close(df, df.set_axis([5, 6]), rel=1e-6, abs=1e-9)


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        (0.1 + 0.2, 0.3, True),
        (1.0, 1.001, False),
        (np.float64(2.0), 2, True),
        (1e-12, 0.0, True),  # abs tolerance
        (float("nan"), float("nan"), False),  # never trust nan
        (np.array([1.0, np.nan]), np.array([1.0, np.nan]), False),
        (float("inf"), float("inf"), False),
        (np.array([1.0, 2.0]), np.array([[1.0, 2.0]]), False),  # no broadcasting
        (np.array([1.0, 1.0]), 1.0, False),
        ([1, 2.0], (1.0, 2), True),
        ([1, 2], np.array([1, 2]), True),
        ([1, 2], [1, 2, 3], False),
        (True, True, True),
        (np.bool_(True), True, True),
        (True, 1, False),
        (np.array([True, False]), np.array([1, 0]), False),
        ("abc", "abc", True),
        ("abc", "abd", False),
        ("1", 1, False),
        (pd.Series(["a", "b"]), ["a", "b"], True),
        ([[1.0, 2.0], [3.0]], [[1.0, 2.0], [3.0]], True),
        (None, None, True),
    ],
)
def test_close_cases(a, b, expected):
    assert close(a, b, rel=1e-6, abs=1e-9) is expected
    assert close(b, a, rel=1e-6, abs=1e-9) is expected


def test_edit_in_same_second_is_not_hidden_by_bytecode_cache(exam, course):
    path = exam / "exam.py"
    assert verify_exam(exam, course).ok
    stat = path.stat()
    code = path.read_text(encoding="utf-8")
    edited = code.replace("loc=24", "loc=25")  # same size; Question 2.1's claim still holds
    assert len(edited) == len(code)
    path.write_text(edited, encoding="utf-8")
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))  # as if edited in the same second
    report = verify_exam(exam, course)
    assert report.ok
    assert not report.values["moyenne"].startswith("21.627")
    assert not (exam / "__pycache__").exists()


# --- marking, hint, answer ----------------------------------------------------------


def strip_new_keys(spec) -> None:
    """The spec as written before marking, hint and answer existed."""
    for ex in spec["exercises"]:
        for item in ex["body"]:
            for key in ("marking", "hint", "answer"):
                item.pop(key, None)


PRESENCE_ERRORS = [
    "Question 1.1: no marking (one line per point a marker awards)",
    "Question 1.1: no hint",
    "Question 1.1: numeric but no answer (the last value it asks for) nor answers (one per value, when it asks for several)",
    "Code 1.2: no marking (one line per point a marker awards)",
    "Code 1.2: no hint",
    "Question 2.1: no marking (one line per point a marker awards)",
    "Question 2.1: no hint",
    "Question 2.1: numeric but no answer (the last value it asks for) nor answers (one per value, when it asks for several)",
]


def test_exam_written_before_marking_and_hints_passes_with_one_warning(exam, course, capsys):
    edit_spec(exam, strip_new_keys)
    report = verify_exam(exam, course)
    assert report.ok, report.text()
    assert report.warnings == [PREDATES_MARKING]
    assert main(["verify", str(exam), "--course", str(COURSE)]) == 0
    log = (exam / "verify.log").read_text(encoding="utf-8")
    assert log.splitlines()[:2] == ["OK: 0 errors, 1 warning", f"warning: {PREDATES_MARKING}"]
    assert [e for e in PRESENCE_ERRORS if e in log] == []


def test_selfcheck_keeps_the_presence_rules_for_an_old_exam(exam):
    edit_spec(exam, strip_new_keys)
    assert selfcheck(exam) == PRESENCE_ERRORS


def test_one_new_key_makes_every_missing_one_an_error(exam, course):
    """As soon as one item has a marking, a hint or an answer, every item needs all three."""
    def one_hint(spec):
        strip_new_keys(spec)
        body(spec, 0, 1)["hint"] = "Calculer d'abord la moyenne."

    edit_spec(exam, one_hint)
    report = verify_exam(exam, course)
    assert not report.ok
    assert report.errors == [f"selfcheck: {e}" for e in PRESENCE_ERRORS if e != "Question 1.1: no hint"]
    assert PREDATES_MARKING not in report.warnings


def test_empty_marking_list_is_a_new_key(exam, course):
    def empty_marking(spec):
        strip_new_keys(spec)
        body(spec, 1, 1)["marking"] = []

    edit_spec(exam, empty_marking)
    errors = verify_exam(exam, course).errors
    assert "selfcheck: Question 2.1: no marking (one line per point a marker awards)" in errors
    assert len(errors) == len(PRESENCE_ERRORS)


def test_out_of_scope_pattern_fails_an_old_exam_too(exam, tmp_path):
    course_dir = tmp_path / "course"
    shutil.copytree(COURSE, course_dir)
    path = course_dir / "blueprint.json"
    path.write_text(path.read_text(encoding="utf-8").replace(
        '"id": "confidence-interval",', '"id": "confidence-interval", "out_of_scope": true,'), encoding="utf-8")
    edit_spec(exam, strip_new_keys)
    report = verify_exam(exam, load_course(course_dir))
    assert report.errors == [
        "selfcheck: Question 2.1: pattern 'confidence-interval' is out of scope in the blueprint "
        "(the course no longer covers it)"
    ]
    assert report.warnings == [PREDATES_MARKING]


def test_marking_must_sum_to_the_item_points(exam, course):
    edit_spec(exam, lambda spec: body(spec, 1, 1)["marking"].append({"points": 0.5, "for": "la rédaction"}))
    report = verify_exam(exam, course)
    assert report.errors == ["Question 2.1: marking sums to 10.5 points, but the item is worth 10"]


@pytest.mark.parametrize(("excess", "ok"), [(1e-12, True), (1e-8, False)])
def test_marking_sum_tolerance(exam, course, excess, ok):
    marks = [{"points": 0.5, "for": "la moyenne"}, {"points": 0.5 + excess, "for": "l'écart-type"}]
    edit_spec(exam, lambda spec: body(spec, 0, 1).update(marking=marks))
    assert verify_exam(exam, course).ok is ok


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ("nope", "Question 1.1: answer `nope` raised NameError: name 'nope' is not defined"),
        ("'4.9'", "Question 1.1: answer `'4.9'` gives 4.9 (str), not a number"),
        ("ecart_type > 0", "Question 1.1: answer `ecart_type > 0` gives True (bool), not a number"),
        ("duree", "(ndarray), not a number"),
        ("ecart_type / 0.0", "Question 1.1: answer `ecart_type / 0.0` raised ZeroDivisionError"),
        ("np.nan * n", "Question 1.1: answer `np.nan * n` gives nan, not a finite number"),
    ],
    ids=["undefined", "string", "bool", "array", "raises", "nan"],
)
def test_answer_must_be_a_finite_number(exam, course, answer, message):
    edit_spec(exam, lambda spec: body(spec, 0, 1).update(answer=answer))
    report = verify_exam(exam, course)
    assert not report.ok
    assert len(report.errors) == 1 and message in report.errors[0], report.errors


def test_answer_evaluates_in_the_check_namespace(exam, course):
    """Bare names, v as a dict, np: as in a check's expect."""
    from forge.exam.spec import load_spec

    edit_spec(exam, lambda spec: body(spec, 0, 1).update(answer='np.float32(v["ecart_type"]) + 0 * n'))
    assert verify_exam(exam, course).ok
    answers = verify.evaluate_answers(load_spec(exam / "spec.yaml"), verify.run_build(exam))
    assert answers["1.1"] == {None: (pytest.approx(4.922839888123781), None)}
    assert answers["2.1"] == {None: (pytest.approx(20.101896112925637), None)}
    assert set(answers) == {"1.1", "2.1"}  # Code items have no answer


@pytest.mark.parametrize("where", ["hint", "marking"])
def test_hint_and_marking_are_templated_and_checked_like_prompts(exam, course, where):
    def change(spec):
        q = body(spec, 0, 1)
        text = "Le quantile << v.z | num(2) >>, soit 1.5 fois << 21.63 | num(2) >>."
        if where == "hint":
            q["hint"] = text
        else:
            q["marking"][0]["for"] = text

    edit_spec(exam, change)
    report = verify_exam(exam, course)
    field = "hint" if where == "hint" else "marking 1"
    assert f"selfcheck: Question 1.1 {field}: << 21.63 | num(2) >> types the number 21.63: return it from build() and print it from v" in report.errors
    assert "selfcheck: Question 1.1: printed v.z not covered by its checks" in report.errors
    assert "Question 1.1: literal 1.5 not templated" in report.warnings


@pytest.mark.parametrize("where", ["hint", "marking"])
def test_hint_and_marking_must_render(exam, course, where):
    def change(spec):
        q = body(spec, 0, 1)
        if where == "hint":
            q["hint"] = "<< v.nope | num(2) >>"
        else:
            q["marking"][1]["for"] = "<< v.nope | num(2) >>"

    edit_spec(exam, change)
    field = "hint" if where == "hint" else "marking 2"
    assert any(e.startswith(f"Question 1.1 {field}: UndefinedError") for e in verify_exam(exam, course).errors)


def test_out_of_scope_pattern_fails_verify(exam, tmp_path):
    course_dir = tmp_path / "course"
    shutil.copytree(COURSE, course_dir)
    path = course_dir / "blueprint.json"
    path.write_text(path.read_text(encoding="utf-8").replace(
        '"id": "confidence-interval",', '"id": "confidence-interval", "out_of_scope": true,'), encoding="utf-8")
    report = verify_exam(exam, load_course(course_dir))
    assert report.errors == [
        "selfcheck: Question 2.1: pattern 'confidence-interval' is out of scope in the blueprint "
        "(the course no longer covers it)"
    ]


def test_answer_too_large_for_a_float_is_not_finite(exam, course):
    edit_spec(exam, lambda spec: body(spec, 0, 1).update(answer="10 ** 400"))
    assert verify_exam(exam, course).errors == ["Question 1.1: answer `10 ** 400` gives 1" + "0" * 98 + "…, not a finite number"]


def test_log_states_the_status_first_and_last(exam, course):
    """The values follow the status line: the log also ends with it, OK or FAIL."""
    assert verify_exam(exam, course).ok
    lines = (exam / "verify.log").read_text(encoding="utf-8").splitlines()
    assert lines[0] == lines[-1] == "OK: 0 errors, 0 warnings"
    assert "values:" in lines
    edit_spec(exam, lambda spec: body(spec, 0, 1)["checks"][0].update(expect="moyenne + 1"))
    assert not verify_exam(exam, course).ok
    lines = (exam / "verify.log").read_text(encoding="utf-8").splitlines()
    assert lines[0] == lines[-1] and lines[-1].startswith("FAIL: ")


def two_answers(spec, second="ecart_type"):
    q = body(spec, 0, 1)
    del q["answer"]
    q["answers"] = [{"label": "moyenne", "expr": "moyenne"}, {"label": "écart-type corrigé", "expr": second}]


def test_each_named_answer_is_evaluated(exam, course):
    from forge.exam.spec import load_spec

    edit_spec(exam, two_answers)
    assert verify_exam(exam, course).ok
    answers = verify.evaluate_answers(load_spec(exam / "spec.yaml"), verify.run_build(exam))
    assert answers["1.1"] == {"moyenne": (pytest.approx(21.6275), None),
                              "écart-type corrigé": (pytest.approx(4.922839888123781), None)}


def test_a_named_answer_that_fails_names_its_label(exam, course):
    edit_spec(exam, lambda spec: two_answers(spec, "nope"))
    report = verify_exam(exam, course)
    assert report.errors == ["Question 1.1: answer écart-type corrigé `nope` raised NameError: name 'nope' is not defined"]


SHARE = r" Donner aussi la part des trajets de plus de 20 minutes, en \%."


def percent_prompt(spec, unit=None, answer="ecart_type / 10", says=SHARE):
    q = body(spec, 0, 1)
    q["prompt"] += says
    q["answer"] = answer
    if unit:
        q["answer_unit"] = unit


@pytest.mark.parametrize(
    ("unit", "answer", "says", "warned"),
    [
        (None, "ecart_type / 10", SHARE, True),
        ("fraction", "ecart_type / 10", SHARE, False),
        (None, "ecart_type", SHARE, False),
        (None, "ecart_type / 10", r" Au niveau 95\,\%, donner la probabilité qu'un trajet dure plus de 20 minutes.",
         False),
        (None, "ecart_type / 10", " Les retards sont donnés en pourcentage. Donner la probabilité d'un retard.",
         False),
    ],
    ids=["key-in-0-1", "explicit-unit", "key-above-1", "percent-datum", "percent-before-the-question"],
)
def test_percentage_prompt_with_a_key_in_0_1_needs_an_answer_unit(exam, course, unit, answer, says, warned):
    # The warning follows the sit's rule (asks_for_proportion): a « 95 % » given as a datum,
    # or a percentage spoken of before the question, asks for no proportion.
    edit_spec(exam, lambda spec: percent_prompt(spec, unit, answer, says))
    report = verify_exam(exam, course)
    assert report.ok, report.errors
    found = [w for w in report.warnings if "answer_unit" in w]
    assert found == ([
        "selfcheck: Question 1.1: its prompt asks for a rate, a proportion or a percentage and its answer is in "
        "[0, 1]: say in the prompt which form is expected (0.125 or 12.5 %) and set answer_unit (fraction, "
        "percent or either)"
    ] if warned else [])


def without_padded_check(spec) -> dict:
    code = body(spec, 0, 2)
    code["checks"] = [c for c in code["checks"] if "moyenne" not in c["expr"]]
    return code


def test_data_checks_run_at_verify(exam, course):
    edit_spec(exam, lambda spec: without_padded_check(spec).update(
        data_checks=[{"expr": "moyenne", "expect": "np.sum(duree) / len(duree)"}]))
    assert verify_exam(exam, course).ok
    edit_spec(exam, lambda spec: body(spec, 0, 2).update(
        data_checks=[{"expr": "moyenne", "expect": "np.sum(duree) / (len(duree) - 1)"}]))
    report = verify_exam(exam, course)
    assert [e for e in report.errors if "data check" in e] == [
        "Code 1.2 data checks: moyenne = 21.6275, expected 22.182051282051283 (expect: np.sum(duree) / (len(duree) - 1))"
    ], report.errors


def test_values_must_be_build_values(exam, course):
    """A name in values that build() does not return cannot have been checked."""
    def change(spec):
        code = without_padded_check(spec)
        code["values"] = ["moyenne", "mediane"]
        code["solution"] += " Médiane : << v.mediane | num(1) >>."
        body(spec, 0, 1)["checks"].append({"expr": "mediane", "expect": "np.median(duree)"})

    edit_spec(exam, change)
    report = verify_exam(exam, course)
    assert "Code 1.2: values lists mediane, which build() does not return" in report.errors
