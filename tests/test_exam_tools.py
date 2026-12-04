"""``forge exam stats`` and ``forge exam selfcheck``: the exam skill's helpers."""

import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

from forge.cli import main
from forge.course import load_course
from forge.exam.selfcheck import selfcheck, selfcheck_warnings

ROOT = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / "fixtures"
TOY = ROOT / "examples" / "toy-course" / "course"


# --- forge exam stats -----------------------------------------------------------


def test_stats_reports_frequencies_and_mix(capsys):
    assert main(["exam", "stats", "final", "--course", str(TOY)]) == 0
    out = capsys.readouterr().out
    assert "2 final papers" in out
    # 2024: 3 code items out of 8; 2025: 2 out of 8.
    assert re.search(r"code share.*0\.38.*0\.25.*mean 0\.31, accepted 0\.23-0\.39", out)
    assert re.search(r"regression-bike-share\s+2/2", out)
    assert re.search(r"describe-a-sample\s+1/2", out)
    assert re.search(r"2/2\s+question\s+ch2\s+least-squares-coefficients", out)
    assert re.search(r"1/2\s+code\s+ch1\s+code-groupby-statistics", out)


def test_stats_lists_what_the_slides_change_per_theme_chapter(tmp_path, capsys):
    course = tmp_path / "course"
    shutil.copytree(FIXTURES / "course_min", course)
    assert main(["exam", "stats", "final", "--course", str(course)]) == 0
    assert "slides" not in capsys.readouterr().out  # nothing to say without slides

    path = course / "blueprint.json"
    bp = json.loads(path.read_text(encoding="utf-8"))
    bp["chapters"][0]["out_of_scope"] = ["Loi de Student"]
    bp["patterns"][0]["in_slides"] = False  # histogram-code
    new = {"kind": "question", "title": "T", "description": "D", "source": "slides"}
    bp["patterns"] += [
        {**new, "id": "trimmed-mean", "chapter": 1},
        {**new, "id": "weighted-mean", "chapter": 1, "out_of_scope": True},
        {**new, "id": "bootstrap-interval", "chapter": 2},  # chapter 2 is in no final theme
    ]
    path.write_text(json.dumps(bp), encoding="utf-8")
    assert main(["exam", "stats", "final", "--course", str(course)]) == 0
    out = capsys.readouterr().out
    assert out.endswith(
        "\n\nslides, per chapter of these themes:\n"
        "  ch1 Statistiques descriptives\n"
        "    taught this year, never asked: trimmed-mean\n"
        "    not in this year's slides: histogram-code\n"
        "    out of scope: Loi de Student; pattern weighted-mean\n"
    )
    assert "bootstrap-interval" not in out


def test_stats_unknown_kind_fails(capsys):
    assert main(["exam", "stats", "midterm", "--course", str(TOY)]) == 1
    assert "no exam_correction" in capsys.readouterr().err


def test_stats_difficulty_prints_the_level_definition_first(capsys):
    assert main(["exam", "stats", "final", "--course", str(TOY)]) == 0
    plain = capsys.readouterr().out
    assert not plain.startswith("difficulty")
    assert main(["exam", "stats", "final", "--course", str(TOY), "-d", "8"]) == 0
    out = capsys.readouterr().out
    first, rest = out.split("\n", 1)
    assert first == f"difficulty 8/10: {load_course(TOY).config.difficulty[8]}"
    assert rest == plain


def test_stats_difficulty_outside_the_scale_fails(capsys):
    assert main(["exam", "stats", "final", "--course", str(TOY), "-d", "11"]) == 1
    assert "not a level of scale 10" in capsys.readouterr().err


# --- forge exam selfcheck -------------------------------------------------------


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


def item(spec, ex: int, pos: int):
    return spec["exercises"][ex]["body"][pos]


def test_selfcheck_clean_exam_passes(exam, capsys):
    assert selfcheck(exam) == []
    assert main(["exam", "selfcheck", str(exam)]) == 0
    assert capsys.readouterr().out.startswith("selfcheck OK")


def test_selfcheck_cli_reports_problems(exam, capsys):
    edit_spec(exam, plant_gaps)
    assert main(["exam", "selfcheck", str(exam)]) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[-1].startswith("selfcheck: ") and out[-1].endswith("problems")


def test_fixture_passes_selfcheck():
    """Every fixture that renders also passes selfcheck (verify runs it)."""
    assert selfcheck(FIXTURES / "exam_ok") == []


def plant_gaps(spec) -> None:
    """Break the rules the fixture follows: an unfiltered value, uncovered values, no edge case, no trap."""
    ex1 = spec["exercises"][0]
    ex1["intro"] = ex1["intro"].replace("<< v.n | int >>", "<< v.n >>")
    code = item(spec, 0, 2)
    code["checks"] = [c for c in code["checks"] if "np.array" not in c["expr"]]
    ci = item(spec, 1, 1)
    ci["numeric"] = False
    ci["trap"] = None
    ci["checks"] = [c for c in ci["checks"] if c["expr"] not in ("ic_bas", "ic_haut")]


def test_selfcheck_flags_rule_gaps(exam):
    edit_spec(exam, plant_gaps)
    out = selfcheck(exam)
    assert "Exercise 1 intro: << v.n >> has no | num(d), | int or | tex filter" in out
    assert "Question 2.1: prints v.ic_bas, v.ic_haut, v.niveau, v.seuil but numeric is not true" in out
    assert "Question 2.1: printed v.ic_bas, v.ic_haut not covered by its checks" in out
    assert "Code 1.2: no hand-made edge case (a check calling the code on literal inputs only)" in out
    assert "Question 2.1: no trap" in out


def test_selfcheck_seed_mismatch(exam):
    path = exam / "exam.py"
    path.write_text(path.read_text(encoding="utf-8").replace("SEED = 7", "SEED = 8"), encoding="utf-8")
    assert "exam.py: SEED = 8 but spec.yaml seed = 7" in selfcheck(exam)


def test_selfcheck_unseeded_randomness(exam):
    path = exam / "exam.py"
    text = path.read_text(encoding="utf-8").replace(
        "    n = len(duree)", "    np.random.seed(3)\n    n = len(duree)"
    )
    path.write_text(text, encoding="utf-8")
    out = selfcheck(exam)
    assert any(p.startswith("exam.py line") and "np.random.seed" in p for p in out), out


def write_exam_py(exam: Path, in_build: str = "", after: str = "") -> None:
    """exam.py with ``in_build`` lines at the start of build() and ``after`` appended."""
    path = exam / "exam.py"
    text = path.read_text(encoding="utf-8").replace("    n = len(duree)", f"{in_build}    n = len(duree)")
    path.write_text(text + after, encoding="utf-8")


def random_problems(exam: Path) -> list[str]:
    return [p for p in selfcheck(exam) if p.startswith("exam.py line")]


@pytest.mark.parametrize(
    ("in_build", "after"),
    [
        ("", "\n\ndef centrer(x):\n    return x - np.mean(x) + 0 * np.random.normal(size=len(x))\n"),
        ("    def centrer(x):\n        return np.random.permutation(x) - np.mean(x)\n\n", ""),
        ("", "\n\ndef centrer(x):\n    def bruit():\n        return np.random.normal()\n    return x - np.mean(x) + 0 * bruit()\n"),
        ("", "\n\ndef tirage(seed):\n    np.random.seed(seed)\n    return np.random.normal()\n"),
        ("", "\n\ndef tirage(n, seed):\n    gen = np.random.default_rng(seed)\n    return gen.normal(size=n)\n"),
        ("    tirer = lambda: np.random.default_rng(SEED).normal()\n", ""),
        ("    gen = np.random.default_rng(seed=SEED)\n", ""),
        ("    gen = default_rng(SEED)\n", "\nfrom numpy.random import default_rng\n"),
        ("    x0 = tirage(3, SEED)\n    x1 = tirage(3, seed=SEED + 1)\n",
         "\n\ndef tirage(n, seed=None):\n    return np.random.default_rng(seed).normal(size=n)\n"),
    ],
    ids=["reference-function", "reference-nested-in-build", "helper-inside-a-reference",
         "seeded-inside", "generator-from-a-parameter", "default-rng-seed", "seed-keyword",
         "imported-default-rng", "helper-given-its-seed"],
)
def test_selfcheck_allows_randomness_that_cannot_change_build_values(exam, in_build, after):
    """A Code item's reference function (centrer) may draw freely; any function may seed itself."""
    write_exam_py(exam, in_build, after)
    assert random_problems(exam) == []


@pytest.mark.parametrize(
    ("in_build", "after", "found"),
    [
        ("    x0 = np.random.normal()\n", "", "np.random.normal()"),
        ("", "\nnp.random.seed(3)\n", "np.random.seed(3)"),
        ("", "\n\ndef bruit(n):\n    return np.random.normal(size=n)\n", "np.random.normal(size=n)"),
        ("    gen = np.random.default_rng(SEED + 1)\n", "", "np.random.default_rng(SEED + 1)"),
        ("", "\n\ndef bruit(n):\n    return np.random.default_rng(None).normal(size=n)\n", "default_rng(None)"),
        ("    gen = np.random.default_rng(seed=None)\n", "", "default_rng(seed=None)"),
        ("    gen = default_rng()\n", "\nfrom numpy.random import default_rng\n", "default_rng()"),
        ("    x0 = npr.normal()\n", "\nimport numpy.random as npr\n", "npr.normal()"),
        ("    x0 = tirage(3)\n",
         "\n\ndef tirage(n, seed=None):\n    return np.random.default_rng(seed).normal(size=n)\n",
         "build() calls tirage() with seed=None"),
        ("    x0 = tirage(3, None)\n",
         "\n\ndef tirage(n, seed):\n    return np.random.default_rng(seed).normal(size=n)\n",
         "build() calls tirage() with seed=None"),
    ],
    ids=["in-build", "module-level", "unseeded-helper", "other-seed-in-build", "default-rng-none",
         "seed-keyword-none", "imported-default-rng", "imported-module", "helper-left-unseeded",
         "helper-given-none"],
)
def test_selfcheck_refuses_unseeded_randomness(exam, in_build, after, found):
    write_exam_py(exam, in_build, after)
    [problem] = random_problems(exam)
    assert found in problem and "default_rng(SEED)" in problem


def test_selfcheck_refuses_build_calling_an_unseeded_reference_function(exam):
    after = "\n\ndef centrer(x):\n    return np.random.permutation(x) - np.mean(x)\n"
    write_exam_py(exam, "    x0 = centrer(duree)\n", after)
    [problem] = random_problems(exam)
    assert problem.startswith("exam.py line 15: build() calls centrer()") and "not seeded" in problem


@pytest.mark.parametrize(
    ("code", "word"),
    [
        ("import time\n    t0 = time.time()", "clock"),
        ("from datetime import datetime\n    t0 = datetime.now()", "clock"),
        ("import os\n    t0 = os.urandom(4)", "os.urandom"),
        ("import uuid\n    t0 = uuid.uuid4()", "uuid"),
        ("t0 = [x for x in set(duree.tolist())]", "set"),
        ("t0 = list({'bus', 'vélo'})", "set"),
        ("for t0 in {1, 2}:\n        pass", "set"),
    ],
    ids=["time", "datetime-now", "urandom", "uuid", "set-call", "set-literal", "for-set"],
)
def test_selfcheck_flags_nondeterminism(exam, code, word):
    """build() runs again at render: anything that changes between runs is refused."""
    path = exam / "exam.py"
    text = path.read_text(encoding="utf-8").replace("    n = len(duree)", f"    {code}\n    n = len(duree)")
    path.write_text(text, encoding="utf-8")
    out = [p for p in selfcheck(exam) if p.startswith("exam.py line")]
    assert len(out) == 1 and word in out[0] and "between runs" in out[0], out


def test_selfcheck_allows_sorted_sets_and_membership(exam):
    path = exam / "exam.py"
    text = path.read_text(encoding="utf-8").replace(
        "    n = len(duree)", "    modes = sorted(set(['bus', 'vélo']))\n    ok = 'bus' in {'bus'}\n    n = len(duree)"
    )
    path.write_text(text, encoding="utf-8")
    assert selfcheck(exam) == []


@pytest.mark.parametrize(
    ("expr", "literal"),
    [
        ("21.63 | num(2)", "21.63"),
        ("37 | int", "37"),
        ("(v.moyenne + 0.5) | num(2)", "0.5"),
        ("(21 + 16) | int", "21"),
        ("'oui' if v.moyenne > 20 else 'non'", "20"),
    ],
    ids=["decimal", "integer", "float-in-arithmetic", "literal-arithmetic", "threshold"],
)
def test_selfcheck_flags_a_number_typed_inside_a_template(exam, expr, literal):
    def change(spec):
        item(spec, 0, 1)["solution"] += f" Soit << {expr} >>."

    edit_spec(exam, change)
    out = [p for p in selfcheck(exam) if "types the number" in p]
    assert f"Question 1.1 solution: << {expr} >> types the number {literal}: return it from build()" in out[0], out


def test_selfcheck_allows_format_arguments_and_arithmetic_on_values(exam):
    def change(spec):
        item(spec, 0, 1)["solution"] += (
            " << v.moyenne | num(3) >>, << (v.n - 1) | int >>, << (100 * v.moyenne) | num(1) >>,"
            " << v.duree[0] | num(1) >>, << v.duree[:2] | length >>, << (v.n ** 2) | int >>."
        )

    edit_spec(exam, change)
    assert not [p for p in selfcheck(exam) if "types the number" in p]


def test_selfcheck_warns_about_integers_typed_by_hand(exam, capsys):
    """Integers typed into a prompt or solution are listed for confirmation, not refused."""
    def change(spec):
        q = item(spec, 0, 1)
        q["prompt"] += (
            " Sur 40 trajets, 12 durent plus de << v.moyenne | num(0) >> min"
            " ($x_{12}$, \\vspace{12pt}, \\texttt{fig12}, 21.63, 1,96, 3 fois)."
        )
        q["solution"] += " Soit 37 retards sur 200<# 99 #><% if 77 %><% endif %>."

    edit_spec(exam, change)
    assert selfcheck(exam) == []
    expected = [f"Question 1.1: integer {n} not templated" for n in ("40", "12", "37", "200")]
    assert selfcheck_warnings(exam) == expected
    assert main(["exam", "selfcheck", str(exam)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [f"warning: {w}" for w in expected] + ["selfcheck OK (4 warnings)"]


def test_selfcheck_expect_must_not_use_the_code(exam):
    def change(spec):
        item(spec, 0, 2)["checks"][0]["expect"] = "centrer(duree)"

    edit_spec(exam, change)
    assert "Code 1.2 check 1: expect uses centrer, which the code defines" in selfcheck(exam)


def test_selfcheck_check_must_call_the_code(exam):
    def change(spec):
        item(spec, 0, 2)["checks"][0]["expr"] = "duree - np.mean(duree)"

    edit_spec(exam, change)
    assert "Code 1.2 check 1: expr uses nothing the code defines (centrer)" in selfcheck(exam)


def test_selfcheck_needs_exam_data_check(exam):
    def change(spec):
        code = item(spec, 0, 2)
        code["checks"] = [c for c in code["checks"] if "np.array" in c["expr"]]

    edit_spec(exam, change)
    out = selfcheck(exam)
    assert "Code 1.2: no check on the exam data (a check calling the code on build values)" in out


# Review cases: each one passed the first selfcheck.


def test_selfcheck_imports_are_not_code_definitions(exam):
    """(a) An import in the code neither counts as calling the code nor taints expect."""

    def change(spec):
        code = item(spec, 0, 2)
        code["code"] = "import numpy as np\n" + code["code"]
        code["checks"][0]["expr"] = "np.mean(duree) * 0 + duree - moyenne"

    edit_spec(exam, change)
    out = selfcheck(exam)
    assert "Code 1.2 check 1: expr uses nothing the code defines (centrer)" in out
    assert not [p for p in out if "expect uses np" in p], out


@pytest.mark.parametrize(
    ("expect", "message"),
    [
        ("float(moyenne)", "Question 1.1 check 1: expect reads moyenne, the value under check"),
        ('v["moyenne"]', "Question 1.1 check 1: expect reads moyenne, the value under check"),
        ("(moyenne)", "Question 1.1 check 1: expr and expect are identical"),
    ],
    ids=["call", "v-subscript", "parentheses"],
)
def test_selfcheck_flags_tautologies(exam, expect, message):
    """(b) Comparing the printed value with itself, however it is written."""

    def change(spec):
        q = item(spec, 0, 1)
        q["checks"][0] = {"expr": "moyenne", "expect": expect}

    edit_spec(exam, change)
    assert message in selfcheck(exam)


@pytest.mark.parametrize(
    "check",
    [
        {"expr": "moyenne * n", "expect": "duree.sum()"},  # only an input
        {"expr": "moyenne > 20", "expect": "True"},  # only inside a comparison
    ],
    ids=["input", "comparison"],
)
def test_selfcheck_coverage_needs_the_value_as_target(exam, check):
    """(c) A printed value is covered only when it is what a check compares."""

    def change(spec):
        item(spec, 0, 1)["checks"][0] = check

    edit_spec(exam, change)
    assert "Question 1.1: printed v.moyenne not covered by its checks" in selfcheck(exam)


@pytest.mark.parametrize("field", ["trap", "ref"])
def test_selfcheck_values_in_trap_and_ref_need_checks(exam, field):
    """(d) Values printed in a trap or a ref are checked like the rest."""

    def change(spec):
        q = item(spec, 0, 1)
        q[field] = "Oublier le facteur << v.z | num(2) >>."

    edit_spec(exam, change)
    assert "Question 1.1: printed v.z not covered by its checks" in selfcheck(exam)


# --- marking, hint, answer, scope ------------------------------------------------------


@pytest.mark.parametrize(
    ("pos", "key", "message"),
    [
        (1, "hint", "Question 1.1: no hint"),
        (2, "hint", "Code 1.2: no hint"),
        (1, "marking", "Question 1.1: no marking (one line per point a marker awards)"),
        (2, "marking", "Code 1.2: no marking (one line per point a marker awards)"),
        (1, "answer", "Question 1.1: numeric but no answer (the last value it asks for) "
                      "nor answers (one per value, when it asks for several)"),
    ],
)
def test_selfcheck_needs_marking_hint_and_answer(exam, pos, key, message):
    edit_spec(exam, lambda spec: item(spec, 0, pos).pop(key))
    assert selfcheck(exam) == [message]


def test_selfcheck_blank_hint_is_missing(exam):
    edit_spec(exam, lambda spec: item(spec, 0, 1).update(hint="  "))
    assert selfcheck(exam) == ["Question 1.1: no hint"]


def test_selfcheck_answer_only_for_numeric_questions(exam):
    """A Question that prints nothing needs no answer: forge exam sit leaves it for review."""
    def change(spec):
        q = item(spec, 1, 1)
        q.pop("answer")
        q["checks"] = [c for c in q["checks"] if c["expr"] == "z"]  # the exercise text prints z
        q.update(numeric=False, prompt="Que signifie le niveau de confiance ?",
                 solution="La proportion d'intervalles contenant la moyenne.", trap="Une probabilité.")

    edit_spec(exam, change)
    assert selfcheck(exam) == []


def out_of_scope_course(tmp_path: Path, pattern: str) -> Path:
    course = tmp_path / "course"
    shutil.copytree(FIXTURES / "course_min", course)
    path = course / "blueprint.json"
    bp = json.loads(path.read_text(encoding="utf-8"))
    next(p for p in bp["patterns"] if p["id"] == pattern)["out_of_scope"] = True
    path.write_text(json.dumps(bp), encoding="utf-8")
    return course


def test_selfcheck_rejects_an_out_of_scope_pattern(exam, tmp_path, capsys):
    course = out_of_scope_course(tmp_path, "histogram-code")
    message = "Code 1.2: pattern 'histogram-code' is out of scope in the blueprint (the course no longer covers it)"
    assert selfcheck(exam, course) == [message]
    assert selfcheck(exam) == []  # without the course, verify alone checks it
    assert main(["exam", "selfcheck", str(exam), "--course", str(course)]) == 1
    assert capsys.readouterr().out.splitlines() == [message, "selfcheck: 1 problem"]
    assert main(["exam", "selfcheck", str(exam), "--course", str(FIXTURES / "course_min")]) == 0


def test_selfcheck_course_without_blueprint_is_a_problem(exam, tmp_path):
    course = tmp_path / "course"
    shutil.copytree(FIXTURES / "course_min", course)
    (course / "blueprint.json").unlink()
    assert selfcheck(exam, course) == [f"{course / 'blueprint.json'} not found: cannot check out-of-scope patterns"]


def test_selfcheck_warns_about_integers_typed_into_hints_and_marking(exam):
    def change(spec):
        q = item(spec, 0, 1)
        q["hint"] = "Sur 40 trajets."
        q["marking"][0]["for"] = "la moyenne sur 40 trajets, à 12 près"

    edit_spec(exam, change)
    assert selfcheck(exam) == []
    assert selfcheck_warnings(exam) == ["Question 1.1: integer 40 not templated", "Question 1.1: integer 12 not templated"]


@pytest.mark.parametrize(
    ("last", "named"),
    [({"kind": "text", "body": "Fin.", "keep_with_next": True}, "Exercise 1 text (body item 4)"),
     ({"kind": "figure", "path": "figures/fig1.pdf", "caption": "c", "keep_with_next": True},
      "Exercise 1 figure figures/fig1.pdf")],
    ids=["text", "figure"],
)
def test_selfcheck_warns_about_keep_with_next_on_an_exercises_last_item(exam, last, named):
    # render drops the flag there (a chain never runs into the next exercise): it used to be silent.
    edit_spec(exam, lambda spec: spec["exercises"][0]["body"].append(last))
    assert selfcheck(exam) == []
    assert selfcheck_warnings(exam) == [
        f"{named}: keep_with_next on the exercise's last item keeps it with nothing (the next exercise is "
        "never held to it): remove the flag, or move the item before the one it goes with"
    ]
    edit_spec(exam, lambda spec: spec["exercises"][0]["body"].insert(-1, spec["exercises"][0]["body"].pop()))
    assert selfcheck_warnings(exam) == []  # before an item: it keeps with it


# --- Code items: data checks and values --------------------------------------------------


def without_padded_check(spec) -> dict:
    """Code 1.2 loses the check that pads the printed moyenne next to a call of centrer."""
    code = item(spec, 0, 2)
    code["checks"] = [c for c in code["checks"] if "moyenne" not in c["expr"]]
    return code


def test_selfcheck_printed_value_of_a_code_item_needs_a_check(exam):
    edit_spec(exam, without_padded_check)
    assert "Code 1.2: printed v.moyenne not covered by its checks" in selfcheck(exam)


def test_selfcheck_a_data_check_covers_a_printed_value_without_calling_the_code(exam):
    edit_spec(exam, lambda s: without_padded_check(s).update(
        data_checks=[{"expr": "moyenne", "expect": "np.sum(duree) / len(duree)"}]))
    assert selfcheck(exam) == []


def test_selfcheck_values_covers_a_value_checked_elsewhere(exam):
    """Question 1.1 already targets moyenne: Code 1.2 names it in values instead of padding."""
    edit_spec(exam, lambda s: without_padded_check(s).update(values=["moyenne"]))
    assert selfcheck(exam) == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda code: code.update(values=["moyenne", "z"]), "Code 1.2: values lists v.z, which it does not print"),
        (lambda code: (code.update(values=["moyenne", "duree"]),
                       code.update(solution=code["solution"] + " Premier : $<< v.duree[0] | num(1) >>$.")),
         "Code 1.2: values lists v.duree, which no check of the exam targets"),
        (lambda code: code.update(data_checks=[{"expr": "centrer(duree)[0]", "expect": "duree[0] - np.mean(duree)"}]),
         "Code 1.2 data check 1: expr uses centrer, which the code defines: data checks run without it"),
        (lambda code: code.update(data_checks=[{"expr": "moyenne", "expect": "(moyenne)"}]),
         "Code 1.2 data check 1: expr and expect are identical"),
    ],
    ids=["not-printed", "checked-nowhere", "data-check-calls-the-code", "data-check-tautology"],
)
def test_selfcheck_rules_on_values_and_data_checks(exam, change, message):
    edit_spec(exam, lambda s: change(without_padded_check(s)))
    assert message in selfcheck(exam)


# --- answers -------------------------------------------------------------------------


def test_selfcheck_answers_satisfy_a_numeric_question(exam):
    def change(spec):
        q = item(spec, 0, 1)
        del q["answer"]
        q["answers"] = [{"label": "moyenne", "expr": "moyenne"}, {"label": "écart-type corrigé", "expr": "ecart_type"}]

    edit_spec(exam, change)
    assert selfcheck(exam) == []


@pytest.mark.parametrize(
    ("text", "asks"),
    [
        (r"Donner la part en \%.", True),
        ("Exprimer ce pourcentage.", True),
        ("the percentage of late rides", True),
        ("Exprimer la part en pour cent.", True),
        ("Give it as a percent.", True),
        ("Donner la proportion.", True),
        ("Quel est le taux de retard ?", True),
        ("Donner le 90e percentile de la durée.", False),
        ("the 90th percentile", False),
        (r"Au niveau 95\,\%, donner la probabilité.", False),  # a datum
        ("Le tableau donne des pourcentages. Calculer la probabilité.", False),  # not the last sentence
        ("<% for r in v.rows %><< r.x | num(1) >><% endfor %>", False),
        ("<< (100 * v.p) | num(1) >>", False),
    ],
)
def test_asks_for_proportion(text, asks):
    from forge.exam.selfcheck import asks_for_proportion

    assert asks_for_proportion(text) is asks
