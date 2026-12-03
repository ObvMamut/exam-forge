"""``forge exam selfcheck --course``: the exam against the course's past papers and docs."""

import shutil
from pathlib import Path

import pytest
import yaml

from forge.cli import main
from forge.course import load_course
from forge.exam import material
from forge.exam.spec import load_spec

ROOT = Path(__file__).parent.parent
TOY = ROOT / "examples" / "toy-course" / "course"
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def exam(tmp_path: Path) -> Path:
    dest = tmp_path / "exams" / "x"
    shutil.copytree(FIXTURES / "exam_ok", dest)
    return dest


@pytest.fixture
def toy(tmp_path: Path) -> Path:
    dest = tmp_path / "course"
    shutil.copytree(TOY, dest)
    return dest


def edit_spec(exam_dir: Path, change) -> None:
    path = exam_dir / "spec.yaml"
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(spec)
    path.write_text(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False), encoding="utf-8")


def warnings(exam_dir: Path, course_dir: Path) -> list[str]:
    return material.material_warnings(load_spec(exam_dir / "spec.yaml"), load_course(course_dir))


# Against the toy course's 2025 final (sources/docs/2025-final-subject.txt).
PROMPTS = {
    # copied: warns
    "copied": ("Give a 95\\% confidence interval for $p$, after checking that the approximation is valid.", 1.0),
    "copied, nouns swapped": (
        "A bakery asks $n = << v.n | int >>$ randomly chosen customers whether they would choose rye bread "
        "for their breakfast.", 0.36),
    # rewritten: silent
    "paraphrase": (
        "Check that the normal approximation can be used, then build a 95\\% confidence interval for the "
        "proportion of rye-bread buyers.", 0.0),
    "stock phrase": (
        "The data are in the NumPy arrays \\texttt{temp} and \\texttt{sales}. Fit a line by least squares "
        "and give its slope.", 0.27),
}


@pytest.mark.parametrize("case", PROMPTS)
def test_a_copied_prompt_warns_and_a_rewritten_one_does_not(exam, case):
    prompt, share = PROMPTS[case]
    edit_spec(exam, lambda spec: spec["exercises"][1]["body"][1].update(prompt=prompt))
    found = [w for w in warnings(exam, TOY) if w.startswith("Question 2.1:")]
    if case.startswith("copied"):
        assert found == [
            f"Question 2.1: {share:.0%} of its wording (6-word runs) is in the past paper 2025-final-subject "
            "(sources/docs/2025-final-subject.txt): reuse the pattern, never the wording, names or data"
        ]
    else:
        assert found == []


def test_shares_behind_the_threshold():
    """The shares the threshold was chosen from (``material`` docstring)."""
    papers = {p.stem: material.grams(material.words(p.read_text(encoding="utf-8")))
              for p in (TOY / "sources" / "docs").glob("20*-final-*.txt")}
    for prompt, share in PROMPTS.values():
        runs = material.grams(material.words(prompt))
        assert round(max(len(runs & g) for g in papers.values()) / len(runs), 2) == share


LONG_WITH_ONE_SENTENCE = (
    "Une enquête téléphonique interroge chaque semaine des habitants tirés au sort sur leurs trajets "
    "quotidiens, leur mode de transport et le temps passé dans les bouchons. Les réponses servent à "
    "estimer la part des trajets faits à vélo dans chaque quartier de la ville. Before a new survey, "
    "the café wants a margin of error below two points for that share. Combien de personnes faut-il "
    "interroger au minimum, sans rien supposer sur la vraie proportion ?"
)


@pytest.mark.parametrize(
    ("prompt", "warning"),
    [
        # one 11-word sentence of the 2025 paper in a long prompt: share 0.11, warns by its run
        (LONG_WITH_ONE_SENTENCE, "11 consecutive words of its wording are in the past paper 2025-final-subject"),
        # a short canonical statement: share 1.0 (7 words), never warns by its share alone
        ("Compute $R^2$ and say what it means.", None),
    ],
    ids=["copied-sentence-in-a-long-prompt", "short-canonical-statement"],
)
def test_a_long_copied_run_warns_and_a_short_statement_does_not(exam, prompt, warning):
    edit_spec(exam, lambda spec: spec["exercises"][1]["body"][1].update(prompt=prompt))
    found = [w for w in warnings(exam, TOY) if w.startswith("Question 2.1:")]
    papers = {p.stem: material.grams(material.words(p.read_text(encoding="utf-8")))
              for p in (TOY / "sources" / "docs").glob("20*-final-*.txt")}
    runs = material.grams(material.words(prompt))
    share = max(len(runs & g) for g in papers.values()) / len(runs)
    if warning:
        assert share < material.REUSE
        assert found == [f"Question 2.1: {warning} (sources/docs/2025-final-subject.txt): reuse the pattern, "
                         "never the wording, names or data"]
    else:
        assert share == 1.0 and len(material.words(prompt)) < material.MIN_WORDS
        assert found == []


def test_intros_and_text_items_are_compared_too(exam):
    context = ("A café asks n = 250 randomly chosen customers whether they would choose oat milk for their "
               "coffee. Of them, k = 160 answer yes.")
    edit_spec(exam, lambda spec: spec["exercises"][0].update(intro=context))
    edit_spec(exam, lambda spec: spec["exercises"][1]["body"].insert(0, {"kind": "text", "body": context}))
    found = [w.split(":")[0] for w in warnings(exam, TOY) if "wording" in w]
    assert found == ["exercise 1 intro", "exercise 2 text 1"]


def test_wording_is_normalised_before_comparing():
    assert material.words("L'Écart-type \\texttt{x\\_1} vaut << v.s | num(2) >> ; 12,5 \\%") == [
        "l", "ecart", "type", "x", "vaut"]


def test_a_function_named_as_in_a_past_paper_warns(exam, toy):
    doc = toy / "sources" / "docs" / "2024-final-subject.txt"
    doc.write_text(doc.read_text(encoding="utf-8")
                   + "\nCode 2.5 (2 pts). Write a function centrer(x) that subtracts the mean.\n", encoding="utf-8")
    assert "Code 1.2: function centrer is asked in the past paper 2024-final-subject: name it differently" in (
        warnings(exam, toy))
    assert not [w for w in warnings(exam, TOY) if "asked in the past paper" in w]


def test_names_asked_in_a_past_paper(toy):
    doc = toy / "sources" / "docs" / "2024-final-subject.txt"
    doc.write_text("Write def share_late(t, limit): and then plot(x) with len(t), np.sqrt(x), oat.mean().",
                   encoding="utf-8")
    assert material._read(doc)[2] == {"share_late", "plot"}


UNTAUGHT = "def rang(x):\n    return np.argsort(np.argsort(x))\n"


def code_item(spec: dict, code: str = UNTAUGHT, prompt: str = "Écrire \\texttt{rang(x)}.", **extra) -> None:
    item = spec["exercises"][0]["body"][2]
    checks = [{"expr": "rang(duree)", "expect": "duree.argsort().argsort()"},
              {"expr": "rang(np.array([3.0, 1.0]))", "expect": "[1, 0]"}]
    item.update(code=code, prompt=prompt,
                **{"checks": checks, "hint": "Trier les valeurs.", "solution": "On trie deux fois.", **extra})


@pytest.mark.parametrize(
    ("change", "found"),
    [
        (lambda s: code_item(s), ["np.argsort"]),
        (lambda s: code_item(s, prompt="Écrire \\texttt{rang(x)} avec \\texttt{np.argsort}."), []),
        (lambda s: code_item(s, code="def rang(x):\n    return np.sqrt(x)\n"), []),  # np.sqrt: in the docs
        (lambda s: code_item(s, code="import math\n\ndef rang(x):\n    return math.prod(x)\n"), ["math.prod"]),
        (lambda s: code_item(s, code="def rang(x):\n    return x\n", hint="Penser à \\texttt{np.lexsort}."),
         ["np.lexsort"]),
        (lambda s: code_item(s, code="def rang(x):\n    return x\n",
                             marking=[{"points": 9, "for": "le tri par \\texttt{np.partition}"}]), ["np.partition"]),
        (lambda s: code_item(s, code="def rang(x):\n    return np.linalg.norm(x)\n"), ["np.linalg.norm"]),
        (lambda s: code_item(s, code="def rang(x):\n    return x\n"), []),  # the expect's argsort: verify's route
        (lambda s: code_item(s, code="def rang(x):\n    return x\n",
                             checks=[{"expr": "(rang(duree), plt.close('all'))[0]", "expect": "duree"},
                                     {"expr": "np.lexsort([rang(duree)])", "expect": "np.arange(len(duree))"}]),
         []),  # the checks' expr: verifier plumbing as well
        (lambda s: code_item(s, code="def rang(x):\n    return x\n",
                             solution="On trie avec \\texttt{np.lexsort}."), ["np.lexsort"]),
    ],
    ids=["code", "named-in-prompt", "taught", "imported-module", "hint", "marking", "submodule", "expect-only",
         "expr-only", "solution"],
)
def test_a_library_function_the_docs_never_name_warns(exam, change, found):
    edit_spec(exam, change)
    assert [w for w in warnings(exam, TOY) if "course material" in w] == [
        f"Code 1.2: {call} is not in the course material: name it in the prompt or use taught tools" for call in found
    ]


def test_without_doc_texts_nothing_is_looked_up(exam, toy):
    edit_spec(exam, code_item)
    shutil.rmtree(toy / "sources" / "docs")
    assert warnings(exam, toy) == []


def test_selfcheck_prints_the_material_warnings_with_course(exam, capsys):
    edit_spec(exam, code_item)
    assert main(["exam", "selfcheck", str(exam), "--course", str(TOY)]) == 0
    out = capsys.readouterr().out
    assert "warning: Code 1.2: np.argsort is not in the course material" in out
    assert main(["exam", "selfcheck", str(exam)]) == 0
    assert "course material" not in capsys.readouterr().out
