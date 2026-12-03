import html
import os
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import matplotlib
import pytest
import yaml

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages
from pypdf import PdfReader

from forge.cli import main
from forge.course import check_course, load_course
from forge.exam import render as render_mod
from forge.exam.render import (
    RenderError,
    academic_year,
    build_tex,
    render_exam,
    sujet_page_count,
)
from forge.exam.selfcheck import PREDATES_MARKING
from forge.exam.spec import load_spec
from forge.exam.verify import run_build, verify_exam, write_log

FIXTURES = Path(__file__).parent / "fixtures"

needs_latex = pytest.mark.skipif(
    shutil.which("latexmk") is None
    or shutil.which("xelatex") is None
    or shutil.which("pdftotext") is None,
    reason="needs latexmk, xelatex and pdftotext",
)


@pytest.fixture
def course_dir(tmp_path: Path) -> Path:
    dest = tmp_path / "course"
    shutil.copytree(FIXTURES / "course_min", dest)
    return dest


@pytest.fixture
def course(course_dir):
    return load_course(course_dir)


@pytest.fixture
def exam(tmp_path: Path) -> Path:
    dest = tmp_path / "exam"
    shutil.copytree(FIXTURES / "exam_ok", dest)
    return dest


def pdf_text(path: Path) -> str:
    return subprocess.run(
        ["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True
    ).stdout


def flat(text: str) -> str:
    """Collapse whitespace, so layout line breaks do not matter."""
    return " ".join(text.split())


def edit_spec(exam_dir: Path, change) -> None:
    path = exam_dir / "spec.yaml"
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(spec)
    path.write_text(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False), encoding="utf-8")


def word_tops(pdf: Path) -> dict[str, tuple[int, float]]:
    """``{word: (page, top in pt)}`` for every word of the PDF, from ``pdftotext -bbox``."""
    page_html = subprocess.run(
        ["pdftotext", "-bbox", str(pdf), "-"], capture_output=True, text=True, check=True
    ).stdout
    tops: dict[str, tuple[int, float]] = {}
    for page, chunk in enumerate(page_html.split("<page ")[1:], start=1):
        for y, word in re.findall(r'<word xMin="[\d.]+" yMin="([\d.]+)"[^>]*>([^<]*)</word>', chunk):
            tops.setdefault(html.unescape(word), (page, float(y)))
    return tops


def first_word_tops(pdf: Path) -> list[float]:
    """The top (pt) of the first word of each page."""
    page_html = subprocess.run(
        ["pdftotext", "-bbox", str(pdf), "-"], capture_output=True, text=True, check=True
    ).stdout
    return [float(re.search(r'<word xMin="[\d.]+" yMin="([\d.]+)"', chunk).group(1))
            for chunk in page_html.split("<page ")[1:]]


def pad_then_two_items(spec: dict, filler_cm: float) -> None:
    """Exercise 1 = a filler of ``filler_cm``, then two single-line items (space L, then S)."""
    item = {"kind": "question", "points": 1, "pattern": "p", "solution": "s", "ref": "r"}
    spec["exercises"][0]["body"] = [
        {"kind": "text", "body": rf"\noindent\rule{{0pt}}{{{filler_cm}cm}}"},
        {**item, "prompt": "ZZPROMPT un", "space": "L"},
        {**item, "prompt": "ZZNEXT deux", "space": "S"},
    ]


TEN_LINES = (
    "ZZFIRST " + " ".join(["Un énoncé assez long qui occupe plusieurs lignes de la page."] * 9) + " ZZLAST"
)
PROMPTS = {
    "plain": TEN_LINES,
    "display maths": "ZZFIRST Soit $x_1$ tel que \\[ \\int_0^1 f(u)\\,du = x_1 \\] et " + TEN_LINES[8:],
    "list": (
        "ZZFIRST On considère\\begin{itemize}\\item le premier cas\\item le deuxième cas"
        "\\item le troisième cas\\end{itemize}" + TEN_LINES[8:]
    ),
    "listing": (
        "ZZFIRST Lire ce code :\\begin{lstlisting}\nx = 1\ny = x + 1\nprint(y)\n\\end{lstlisting}"
        + TEN_LINES[8:]
    ),
}


def pad_then_long_item(spec: dict, filler_cm: float, prompt: str) -> None:
    """Exercise 1 = a filler of ``filler_cm``, then one item with a long prompt and a 3 cm space."""
    item = {"kind": "question", "points": 1, "pattern": "p", "solution": "s", "ref": "r", "space": "S"}
    spec["exercises"][0]["body"] = [
        {"kind": "text", "body": rf"\noindent\rule{{0pt}}{{{filler_cm}cm}}"},
        {**item, "prompt": prompt},
        {**item, "prompt": "ZZNEXT deux"},
    ]


def set_name(exam_dir: Path, name: str) -> None:
    """Make exam.py's build() return an extra string value ``v.name``."""
    path = exam_dir / "exam.py"
    path.write_text(
        path.read_text(encoding="utf-8").replace('"n": n,', f'"n": n,\n        "name": {name!r},'),
        encoding="utf-8",
    )


def edit_course(course_dir: Path, change) -> None:
    path = course_dir / "course.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def verified(exam_dir: Path, course_dir: Path) -> None:
    """Run forge verify's engine and write verify.log, as the CLI requires."""
    report = verify_exam(exam_dir, load_course(course_dir))
    assert report.ok, report.text()
    write_log(exam_dir, report)


def fake_refcard(path: Path, pages: int = 2) -> None:
    """A card made by matplotlib: xdvipdfmx rejects the bare pages pypdf can write."""
    with PdfPages(path) as pdf:
        for i in range(pages):
            fig = plt.figure(figsize=(8.27, 11.69))
            fig.text(0.5, 0.5, f"fake card page {i + 1}")
            pdf.savefig(fig)
            plt.close(fig)


def test_academic_year_starts_in_september():
    assert academic_year(date(2026, 12, 2)) == "2026-2027"
    assert academic_year(date(2027, 2, 1)) == "2026-2027"
    assert academic_year(date(2026, 8, 31)) == "2025-2026"
    assert academic_year(date(2026, 9, 1)) == "2026-2027"


@needs_latex
def test_render_sujet_compiles(exam, course):
    out = render_exam(exam, course, "sujet", today=date(2026, 12, 2))
    assert out == exam / "sujet.pdf" and out.is_file()
    text = flat(pdf_text(out))
    assert "Exercice 1" in text
    assert "Question 1.1 (1 pt.)" in text
    assert "Code 1.2" in text
    assert "Exercice 2" in text and "Question 2.1 (10 pt.)" in text
    assert "TEST101 - Statistique de base" in text
    assert "Année 2026-2027" in text
    assert "Examen final" in text
    assert "Durée : 2h" in text
    assert "Ce sujet comporte" in text
    assert "Calculatrice autorisée" in text
    assert "Numéro d" not in text  # no id_line configured
    # solutions never leak into the blank paper
    assert "En divisant par" not in text and "Diviser par" not in text
    assert "Oublier les étiquettes" not in text
    assert "TEST101 ch1" not in text


@needs_latex
def test_render_corrige_has_solution_ref_trap(exam, course):
    out = render_exam(exam, course, "corrige")
    assert out == exam / "corrige.pdf"
    text = flat(pdf_text(out))
    assert "Solution" in text
    assert "en divisant par" in text
    assert "Référence : TEST101 ch1" in text
    assert "⚠ Diviser par n au lieu de n − 1." in text or "(!) Diviser par n au lieu de n − 1." in text
    assert "Oublier les étiquettes d’axes" in text
    assert "def centrer(x):" in text  # the Code item's code listing
    assert "Corrigé" in text


def test_answer_space_only_in_the_blank_paper(exam, course):
    sujet, corrige = (build_tex(exam, course, w) for w in ("sujet", "corrige"))
    for cm in (3, 10, 6):  # fixture items use spaces S, L and M
        assert rf"\vspace{{{cm}cm}}" in sujet
        assert rf"\vspace{{{cm}cm}}" not in corrige
    assert "Solution" not in sujet and r"\begin{solutionbox}" in corrige


@needs_latex
def test_refcard_appended(exam, course_dir):
    fake_refcard(course_dir / "refcard.pdf", pages=2)
    course = load_course(course_dir)
    plain = render_exam(exam, load_course(FIXTURES / "course_min"), "sujet")
    body_pages = len(PdfReader(plain).pages)
    out = render_exam(exam, course, "sujet")
    assert len(PdfReader(out).pages) == body_pages + 2
    # The page count is the file's: the reference card's pages included.
    assert f"Ce sujet comporte {body_pages + 2} pages." in flat(pdf_text(out))
    corrige = render_exam(exam, course, "corrige")
    assert len(PdfReader(corrige).pages) >= 3


@needs_latex
def test_render_special_chars(exam, course):
    def change(spec):
        spec["exercises"][1]["body"].insert(
            0, {"kind": "text", "body": "Taux : 50\\% — coût 5\\,€, 30 °C, l’été"}
        )
        spec["exercises"][1]["body"].insert(
            1, {"kind": "text", "body": "Variable << v.name | tex >>."}
        )

    edit_spec(exam, change)
    set_name(exam, "d_x & #")
    out = render_exam(exam, course, "sujet")
    text = flat(pdf_text(out))
    assert "Taux : 50% — coût 5 €, 30 °C, l’été" in text
    assert "Variable d_x & #." in text


@needs_latex
def test_render_error_surfaces_log(exam, course):
    def change(spec):
        spec["exercises"][1]["body"].insert(0, {"kind": "text", "body": "\\nosuchcommand"})

    assert render_exam(exam, course, "sujet").is_file()  # an old PDF exists first
    edit_spec(exam, change)
    with pytest.raises(RenderError) as err:
        render_exam(exam, course, "sujet")
    assert "Undefined control sequence" in str(err.value)
    assert not (exam / "sujet.pdf").exists()  # a failed render leaves no stale PDF


def test_year_label_uses_injected_today(exam, course):
    tex = build_tex(exam, course, "sujet", today=date(2027, 3, 4))
    assert "Année 2026-2027" in tex
    tex = build_tex(exam, course, "sujet", today=date(2027, 10, 4))
    assert "Année 2027-2028" in tex


@needs_latex
def test_id_line_renders_box_when_configured(exam, course_dir):
    edit_course(
        course_dir,
        lambda d: d["formats"]["final"]["header"].update({"id_line": "Numéro d’anonymat :"}),
    )
    out = render_exam(exam, load_course(course_dir), "sujet")
    assert "Numéro d’anonymat :" in flat(pdf_text(out))


@needs_latex
def test_english_labels_from_course_yaml(exam, course_dir):
    edit_course(
        course_dir,
        lambda d: d.update(
            language="en",
            labels={
                "question": "Question",
                "code": "Code",
                "exercise": "Exercise",
                "points": "pts",
                "solution": "Solution",
                "reference": "Reference",
                "pages_line": "This paper has {n} pages.",
                "duration_line": "Duration: {d}",
            },
        ),
    )
    course = load_course(course_dir)
    sujet = flat(pdf_text(render_exam(exam, course, "sujet")))
    assert "Question 1.1 (1 pts)" in sujet
    assert "Exercise 1" in sujet
    assert "Duration: 2h" in sujet
    assert "pages." in sujet and "This paper has" in sujet
    assert "Ce sujet comporte" not in sujet
    corrige = flat(pdf_text(render_exam(exam, course, "corrige")))
    assert "Reference : TEST101 ch1" in corrige or "Reference: TEST101 ch1" in corrige


@pytest.mark.parametrize(
    ("language", "babel"),
    [("fr", "french"), ("en", "english"), ("de", "ngerman"), ("es", "spanish"), ("it", "italian"),
     ("pt", "portuguese"), ("nl", "dutch"), ("xx", "english")],
)
def test_babel_option_from_the_iso_code(exam, course_dir, language, babel):
    edit_course(course_dir, lambda d: d.update(language=language))
    tex = build_tex(exam, load_course(course_dir), "sujet")
    assert rf"\usepackage[{babel}]{{babel}}" in tex


def test_unknown_language_without_labels_gets_english_words(exam, course_dir):
    edit_course(course_dir, lambda d: d.update(language="de"))
    tex = build_tex(exam, load_course(course_dir), "sujet")
    assert "Exercise" in tex and "Duration: 2h" in tex and "Exercice" not in tex


GERMAN = {
    "question": "Frage",
    "code": "Code",
    "exercise": "Aufgabe",
    "points": "Pkt.",
    "solution": "Lösung",
    "reference": "Quelle",
    "correction": "Lösungen",
    "pages_line": "Diese Klausur hat {n} Seiten.",
    "corrige_pages_line": "Die Klausur hat {n} Seiten.",
    "duration_line": "Dauer: {d}",
}


@needs_latex
def test_german_course_renders(exam, course_dir):
    edit_course(course_dir, lambda d: d.update(language="de", labels=GERMAN))
    course = load_course(course_dir)
    assert check_course(course) == []
    sujet = flat(pdf_text(render_exam(exam, course, "sujet")))
    assert "Aufgabe 1" in sujet and "Frage 1.1 (1 Pkt.):" in sujet
    assert "Dauer: 2h" in sujet and "Diese Klausur hat" in sujet
    corrige = flat(pdf_text(render_exam(exam, course, "corrige")))
    assert "Lösungen" in corrige and "Quelle: TEST101 ch1" in corrige


def test_unknown_label_key_is_a_course_error(course_dir):
    edit_course(course_dir, lambda d: d.update(labels={"questoin": "Q"}))
    errors = check_course(load_course(course_dir))
    assert any("questoin" in e for e in errors)


def test_unknown_kind_is_a_render_error(exam, course):
    edit_spec(exam, lambda s: s.update(kind="oral"))
    with pytest.raises(RenderError, match="oral"):
        render_exam(exam, course, "sujet")


@needs_latex
@pytest.mark.parametrize("filler_cm", [11.5, 13.0, 14.5])
def test_prompt_keeps_its_answer_space_across_a_page_break(exam, course, filler_cm):
    # The filler leaves room for the prompt at the foot of page 1 but not for its 10 cm
    # of answer space. LaTeX would drop that space at the break and the next item would
    # start on a fresh page: the student would get no room to write.
    edit_spec(exam, lambda s: pad_then_two_items(s, filler_cm))
    tops = word_tops(render_exam(exam, course, "sujet"))
    (p_page, p_top), (n_page, n_top) = tops["ZZPROMPT"], tops["ZZNEXT"]
    assert p_page == n_page, "prompt and the next item are split: the answer space was dropped"
    assert n_top - p_top >= 10 * 28.35, "less than the 10 cm of the L answer space"


@needs_latex
@pytest.mark.parametrize("filler_cm", [9.0, 11.0, 13.0, 15.0])
@pytest.mark.parametrize("kind", PROMPTS)
def test_whole_prompt_stays_on_one_page(exam, course, kind, filler_cm):
    # Whatever the filler, a prompt that fits on a page is never split by a page break.
    edit_spec(exam, lambda s: pad_then_long_item(s, filler_cm, PROMPTS[kind]))
    tops = word_tops(render_exam(exam, course, "sujet"))
    assert tops["ZZFIRST"][0] == tops["ZZLAST"][0], "the prompt straddles a page break"
    # ... and its 3 cm answer space still fits below the last line (A4 is 842 pt tall,
    # the bottom margin 2 cm = 57 pt), whether or not the next item shares the page.
    assert tops["ZZLAST"][1] + 3 * 28.35 <= 842 - 57, "no room left for the answer space"


def heading_then_long_item(spec: dict, filler_cm: float) -> None:
    """Exercise 1 is only a filler; exercise 2 (title ZZHEADING) opens with a long prompt."""
    item = {"kind": "question", "points": 1, "pattern": "p", "solution": "s", "ref": "r", "space": "S"}
    spec["exercises"][0]["body"] = [{"kind": "text", "body": rf"\noindent\rule{{0pt}}{{{filler_cm}cm}}"}]
    spec["exercises"][1]["title"] = "ZZHEADING"
    spec["exercises"][1]["body"] = [{**item, "prompt": PROMPTS["plain"]}]


@needs_latex
@pytest.mark.parametrize("filler_cm", [7.0, 9.0, 11.0, 13.0, 15.0])
def test_exercise_heading_stays_with_its_first_item(exam, course, filler_cm):
    # When the first item does not fit, it moves to the next page: the heading and the
    # intro must follow instead of being stranded at the foot of the previous page.
    edit_spec(exam, lambda s: heading_then_long_item(s, filler_cm))
    tops = word_tops(render_exam(exam, course, "sujet"))
    assert tops["ZZHEADING"][0] == tops["ZZFIRST"][0], "the heading is stranded from its item"


def own_figure(exam_dir: Path) -> dict:
    """A figure item whose image reads ZZTOP at its top and ZZFOOT at its foot."""
    fig, ax = plt.subplots(figsize=(5, 3))
    ax.plot([0, 1])
    ax.set_title("ZZTOP")
    ax.set_xlabel("ZZFOOT")
    fig.tight_layout()
    (exam_dir / "figures").mkdir(exist_ok=True)
    fig.savefig(exam_dir / "figures" / "zz.pdf")
    plt.close(fig)
    return {"kind": "figure", "path": "figures/zz.pdf", "caption": "ZZCAPTION légende.", "width": 0.7}


LAYOUT_ITEM = {"kind": "question", "points": 1, "pattern": "p", "solution": "s", "ref": "r", "space": "L"}


def filler(cm: float) -> dict:
    return {"kind": "text", "body": rf"\noindent\rule{{0pt}}{{{cm}cm}}"}


@needs_latex
@pytest.mark.parametrize("filler_cm", [10.0, 11.25, 11.5, 12.0])
def test_a_figure_and_its_caption_stay_on_one_page(exam, course, filler_cm):
    # 11.25 and 11.5 cm used to put the image at the foot of page 1 and its caption on page 2.
    edit_spec(exam, lambda s: s["exercises"][0].update(
        body=[filler(filler_cm), own_figure(exam), {**LAYOUT_ITEM, "prompt": "ZZNEXT deux"}]))
    tops = word_tops(render_exam(exam, course, "sujet"))
    assert tops["ZZTOP"][0] == tops["ZZFOOT"][0] == tops["ZZCAPTION"][0], "the figure or its caption is split"


TABLE_TEXT = "ZZTEXT " + "Un tableau de données. " * 12


@needs_latex
@pytest.mark.parametrize(("kept", "filler_cm"), [("text", 5.0), ("text", 14.0), ("text", 16.0), ("text", 18.0),
                                                ("figure", 1.0), ("figure", 4.0), ("figure", 6.0), ("figure", 8.0)])
def test_a_block_kept_with_the_next_item_never_ends_a_page_before_it(exam, course, kept, filler_cm):
    # Without keep_with_next the item and its 10 cm answer space go to page 2 and leave
    # the block it reads (a table, a figure) alone at the foot of page 1 (text at 5 cm:
    # all of it fits on page 1).
    def change(spec):
        block = {"kind": "text", "body": TABLE_TEXT} if kept == "text" else own_figure(exam)
        spec["exercises"][0]["body"] = [filler(filler_cm),
                                        {**block, "keep_with_next": True},
                                        {**LAYOUT_ITEM, "prompt": "ZZPROMPT un"}]

    edit_spec(exam, change)
    for which in ("sujet", "corrige"):
        tops = word_tops(render_exam(exam, course, which))
        first = tops["ZZTEXT" if kept == "text" else "ZZTOP"]
        assert first[0] == tops["ZZPROMPT"][0], f"{which}: the kept {kept} and the next item are split"


def q(name: str) -> dict:
    return {**LAYOUT_ITEM, "prompt": f"{name} énoncé", "space": "S"}


def code(name: str) -> dict:
    return {"kind": "code", "points": 1, "pattern": "p", "prompt": f"{name} écrire", "solution": "s",
            "code": "def f(x):\n    return x\n", "checks": [{"expr": "f(1)", "expect": "1"}], "ref": "r"}


def text(name: str, keep: bool = False) -> dict:
    return {"kind": "text", "body": f"{name} texte", **({"keep_with_next": True} if keep else {})}


def figure(name: str, keep: bool = False) -> dict:
    return {"kind": "figure", "path": "figures/fig1.pdf", "caption": f"{name} légende",
            **({"keep_with_next": True} if keep else {})}


# Chains in every position: (exercise 1 body, exercise 2 body), then what each block is
# chained to ([] when it starts no chain) and whether a page break may follow it.
CHAINS = {
    "text-question first": ([text("A", True), q("B"), q("C"), q("D")], [q("E")]),
    "text-question middle": ([q("B"), text("A", True), q("C"), q("D")], [q("E")]),
    "text-question last": ([q("B"), q("C"), text("A", True), q("D")], [q("E")]),
    "text-code": ([q("B"), text("A", True), code("C"), q("D")], [q("E")]),
    "figure-question": ([q("B"), figure("A", True), q("C"), q("D")], [q("E")]),
    "table-question-question": ([text("A", True), q("B"), q("C")], [q("E")]),
    "two chains in a row": ([text("A", True), q("B"), text("C", True), q("D"), q("F")], [q("E")]),
    "three kept in a row": ([q("B"), text("A", True), figure("C", True), text("D", True), q("F"), q("G")], [q("E")]),
    "kept last block": ([q("B"), text("A", True)], [q("E")]),
    "kept last, next exercise": ([q("B"), q("C"), figure("A", True)], [text("E", True), q("F")]),
}


def chain_marks(exercises: list[dict]) -> list[list[tuple[str, list[str], bool]]]:
    """Per exercise, per block: (name, names of the chain it starts, a break may follow it)."""
    def name(b):
        return (b.get("prompt") or b.get("body") or b.get("caption")).split()[0]
    return [[(name(b), [name(c) for c in b["chain"]], not b["keep_with_next"]) for b in ex["blocks"]]
            for ex in exercises]


@pytest.mark.parametrize("case", CHAINS)
@pytest.mark.parametrize("which", ["sujet", "corrige"])
def test_a_chain_forms_in_any_position_and_never_across_exercises(exam, course, case, which):
    first, second = CHAINS[case]
    edit_spec(exam, lambda s: (s["exercises"][0].update(body=first), s["exercises"][1].update(body=second)))
    exercises = render_mod.printed_exercises(load_spec(exam / "spec.yaml"), course, run_build(exam), which)
    marks = chain_marks(exercises)
    expected = {
        "text-question first": [[("A", ["A", "B"], False), ("B", [], True), ("C", [], True), ("D", [], True)]],
        "text-question middle": [[("B", [], True), ("A", ["A", "C"], False), ("C", [], True), ("D", [], True)]],
        "text-question last": [[("B", [], True), ("C", [], True), ("A", ["A", "D"], False), ("D", [], True)]],
        "text-code": [[("B", [], True), ("A", ["A", "C"], False), ("C", [], True), ("D", [], True)]],
        "figure-question": [[("B", [], True), ("A", ["A", "C"], False), ("C", [], True), ("D", [], True)]],
        "table-question-question": [[("A", ["A", "B"], False), ("B", [], True), ("C", [], True)]],
        "two chains in a row": [[("A", ["A", "B"], False), ("B", [], True), ("C", ["C", "D"], False),
                                 ("D", [], True), ("F", [], True)]],
        "three kept in a row": [[("B", [], True), ("A", ["A", "C", "D", "F"], False), ("C", [], False),
                                 ("D", [], False), ("F", [], True), ("G", [], True)]],
        # The flag on an exercise's last block has no next block: ignored.
        "kept last block": [[("B", [], True), ("A", [], True)]],
        "kept last, next exercise": [[("B", [], True), ("C", [], True), ("A", [], True)]],
    }[case]
    second_marks = [("E", ["E", "F"], False), ("F", [], True)] if case == "kept last, next exercise" else [
        ("E", [], True)]
    assert marks == [*expected, second_marks]
    # Nothing ties exercise 1's last block to exercise 2: up to what measures exercise 2's
    # opening (or its heading), no penalty follows that block.
    tex = build_tex(exam, course, which)
    last = first[-1].get("prompt") or first[-1].get("body") or first[-1]["caption"]
    after = tex.rindex(last, 0, tex.index(second[0].get("prompt") or second[0]["body"]))
    if first[-1]["kind"] not in ("text", "figure"):
        after = tex.index(r"\end{solutionbox}" if which == "corrige" else r"\penalty0", after)
    between = tex[after:]
    between = between[: min(between.index(r"\bigskip"), between.find(r"\savecounters") % len(between))]
    assert "nopagebreak" not in between and "nobreakafter" not in between


@needs_latex
@pytest.mark.parametrize("which", ["sujet", "corrige"])
def test_every_chain_position_renders(exam, course, which):
    def change(spec):
        spec["exercises"][0]["body"] = [text("A", True), q("B"), q("C"), text("D", True), code("F"),
                                        figure("G", True), q("H"), text("I", True), figure("J", True),
                                        text("K", True), q("L"), q("M"), text("N", True)]
        spec["exercises"][1]["body"] = [text("O", True), q("P"), q("R"), figure("S", True)]

    edit_spec(exam, change)
    tops = word_tops(render_exam(exam, course, which))
    for kept, nxt in [("A", "B"), ("D", "F"), ("G", "H"), ("I", "L"), ("O", "P")]:
        assert tops[kept][0] == tops[nxt][0], f"{kept} and {nxt} are split"


@needs_latex
@pytest.mark.parametrize("filler_cm", [11.0, 13.0, 15.0])
def test_an_exercise_heading_stays_with_a_chain_it_opens_with(exam, course, filler_cm):
    def change(spec):
        spec["exercises"][0]["body"] = [filler(filler_cm)]
        spec["exercises"][1]["title"] = "ZZHEADING"
        spec["exercises"][1]["body"] = [{"kind": "text", "body": TABLE_TEXT, "keep_with_next": True},
                                        {**LAYOUT_ITEM, "prompt": "ZZPROMPT un"}]

    edit_spec(exam, change)
    tops = word_tops(render_exam(exam, course, "sujet"))
    assert tops["ZZHEADING"][0] == tops["ZZTEXT"][0] == tops["ZZPROMPT"][0]


@needs_latex
@pytest.mark.parametrize("filler_cm", [17.5, 20.0, 20.5, 21.0, 22.0])
def test_a_short_listing_in_the_correction_is_never_split(exam, course, filler_cm):
    # The solution box of Code 1.2 breaks across the pages; its listing used to break too,
    # leaving its last lines (21-22 cm) or only a sliver of its frame (20.5 cm) on the next
    # page. Now it moves whole, and a page that the box continues on starts with text.
    edit_spec(exam, lambda s: s["exercises"][0]["body"].insert(2, filler(filler_cm)))
    pdf = render_exam(exam, course, "corrige")
    tops = word_tops(pdf)
    page = tops['plt.ylabel("effectif")'][0]
    assert tops["centrer(x):"][0] == page, "the listing is split"
    # The first line of the next page sits at the top margin (2 cm = 56.7 pt; a line in
    # the box: 63 pt), not below a leftover piece of frame (75 pt at 20.5 cm).
    first = first_word_tops(pdf)
    assert page == len(first) or first[page] < 66, "a sliver of the listing's frame tops the page"


def box_item(segments: int, *more: int) -> dict:
    """A question whose solution is ``segments`` runs of 12 words (ZW000, ZW001...: two make
    about a line), then a paragraph of each of ``more`` runs (numbered on), with two marking
    lines (ZZMARKA, ZZMARKB), a ref (ZZREF) and a trap (ZZTRAP)."""
    starts = [0, segments]
    for runs in more:
        starts.append(starts[-1] + runs)
    paragraphs = [" ".join(f"ZW{k:03d}" + " mot" * 11 for k in range(a, b)) for a, b in zip(starts, starts[1:])]
    return {"kind": "question", "points": 1, "pattern": "p", "prompt": "ZZPROMPT énoncé", "space": "S",
            "solution": "\n\n".join(paragraphs),
            "ref": "ZZREF r", "trap": "ZZTRAP piège",
            "marking": [{"for": "ZZMARKA a", "points": 0.5}, {"for": "ZZMARKB b", "points": 0.5}]}


def correction_with_box(exam: Path, course, segments: int, filler_cm: float, figure: bool = False,
                        more: tuple[int, ...] = ()) -> Path:
    """The correction with exercise 1 = a filler, [a figure kept with the next,] the box item
    (``box_item(segments, *more)``), one more item."""
    def change(spec):
        kept = [{**own_figure(exam), "keep_with_next": True}] if figure else []
        spec["exercises"][0]["body"] = [filler(filler_cm), *kept, box_item(segments, *more),
                                        {**LAYOUT_ITEM, "prompt": "ZZNEXT énoncé", "space": "S"}]

    edit_spec(exam, change)
    return render_exam(exam, course, "corrige")


def lines_by_page(pdf: Path, prefix: str | tuple[str, ...]) -> dict[int, int]:
    """How many lines of the PDF hold a word starting with ``prefix`` (or one of them), page by page."""
    page_html = subprocess.run(["pdftotext", "-bbox", str(pdf), "-"], capture_output=True, text=True,
                               check=True).stdout
    tops: dict[int, set[int]] = {}
    for page, chunk in enumerate(page_html.split("<page ")[1:], start=1):
        for y, word in re.findall(r'<word xMin="[\d.]+" yMin="([\d.]+)"[^>]*>([^<]*)</word>', chunk):
            if word.startswith(prefix):
                tops.setdefault(page, set()).add(round(float(y)))
    return {page: len(lines) for page, lines in sorted(tops.items())}


TAIL = ["Barème", "ZZMARKA", "ZZMARKB", "ZZREF", "ZZTRAP"]


@needs_latex
@pytest.mark.parametrize(("segments", "filler_cm", "pages"), [(3, 21.0, 3), (10, 21.0, 3), (10, 22.0, 3)])
def test_a_short_solution_box_moves_whole_with_its_prompt(exam, course, segments, filler_cm, pages):
    # Under a third of a page, a box is unbreakable and its prompt goes with it: these
    # used to put the reference (3 segments), the marking (10 at 21 cm, « Barème : » left
    # alone) or the box's last lines (10 at 22 cm) on the next page.
    pdf = correction_with_box(exam, course, segments, filler_cm)
    tops = word_tops(pdf)
    page = tops["ZZPROMPT"][0]
    assert [w for w in ["ZW000", f"ZW{segments - 1:03d}", *TAIL] if tops[w][0] != page] == [], "the box is split"
    assert len(PdfReader(pdf).pages) == pages


@needs_latex
@pytest.mark.parametrize(("filler_cm", "pages"), [(8.5, 2), (9.0, 2), (9.5, 2), (20.0, 3), (22.0, 3)])
def test_a_long_solution_box_breaks_with_three_lines_on_either_side(exam, course, filler_cm, pages):
    # 30 segments: about 18 lines, over a third of a page. At 8.5 cm « Barème : » used to
    # end page 1 without its lines, at 9 cm all the marking went to page 2 alone, at 9.5
    # cm two lines of the solution went with it.
    pdf = correction_with_box(exam, course, 30, filler_cm)
    tops = word_tops(pdf)
    assert tops["ZZPROMPT"][0] == tops["ZW000"][0], "the prompt ends a page"
    by_page = lines_by_page(pdf, "ZW")
    assert min(by_page.values()) >= 3, f"fewer than three lines on one side: {by_page}"
    assert {tops[w][0] for w in TAIL} == {max(by_page)}, "the marking or the ref left the solution's end"
    assert len(PdfReader(pdf).pages) == pages


@needs_latex
@pytest.mark.parametrize(("paragraphs", "filler_cm"), [((3, 25), 22.0), ((3, 25), 21.75), ((3, 3, 25), 22.25)])
def test_a_long_box_opening_with_short_paragraphs_starts_with_three_lines(exam, course, paragraphs, filler_cm):
    # Three segments make a two-line paragraph, which no page break splits. At 22 cm the
    # box used to start with that paragraph alone at the foot of the page: the three
    # lines held within a paragraph, not for the box.
    pdf = correction_with_box(exam, course, paragraphs[0], filler_cm, more=paragraphs[1:])
    tops = word_tops(pdf)
    assert tops["ZZPROMPT"][0] == tops["ZW000"][0], "the prompt ends a page"
    by_page = lines_by_page(pdf, ("ZW", "mot"))
    assert min(by_page.values()) >= 3, f"fewer than three lines on one side: {by_page}"


@needs_latex
@pytest.mark.parametrize(("segments", "filler_cm"), [(3, 4.0), (10, 2.0), (10, 4.0), (30, 2.0), (30, 4.0)])
def test_a_figure_kept_with_a_question_stays_with_its_solution_box(exam, course, segments, filler_cm):
    # The figure used to stay with the prompt only, the box (or its end) going to the next page.
    pdf = correction_with_box(exam, course, segments, filler_cm, figure=True)
    tops = word_tops(pdf)
    assert tops["ZZCAPTION"][0] == tops["ZZPROMPT"][0] == tops["ZW000"][0], "the figure and the box are split"
    if segments < 30:
        assert {tops[w][0] for w in TAIL} == {tops["ZZPROMPT"][0]}, "the short box is split"
    else:
        assert min(lines_by_page(pdf, "ZW").values()) >= 3


def skill_example_of_length(exam_dir: Path, copies: int) -> None:
    """The exam skill's example with its exercise ``copies`` times over."""
    example = Path(__file__).parent.parent / "skills" / "exam" / "example"
    exam_dir.mkdir(parents=True)
    shutil.copyfile(example / "exam.py", exam_dir / "exam.py")
    spec = yaml.safe_load((example / "spec.yaml").read_text(encoding="utf-8"))
    spec["exercises"] = spec["exercises"] * copies
    (exam_dir / "spec.yaml").write_text(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False), encoding="utf-8")


@needs_latex
@pytest.mark.parametrize("copies", [1, 3, 6])
def test_the_skill_example_lays_out_cleanly_at_several_lengths(tmp_path, copies):
    example_course = load_course(Path(__file__).parent.parent / "skills" / "exam" / "example" / "course")
    exam_dir = tmp_path / "exam"
    skill_example_of_length(exam_dir, copies)
    pages = {}
    for which in ("sujet", "corrige"):
        pdf = render_exam(exam_dir, example_course, which, sujet_pages=None if which == "sujet" else pages["sujet"])
        pages[which] = len(PdfReader(pdf).pages)
        log = (exam_dir / "build" / f"{which}.log").read_text(encoding="utf-8", errors="replace")
        assert re.findall(r"^Overfull \\[hv]box.*$", log, re.M) == [], which
    assert pages_stated(exam_dir / "sujet.pdf") == pages["sujet"]
    assert pages["sujet"] >= copies and pages["corrige"] >= copies


@needs_latex
def test_measuring_a_prompt_does_not_step_counters(exam, course):
    # The prompt is typeset once to measure it, then for real: equation numbers must
    # not count the measuring pass.
    def change(spec):
        item = {"kind": "question", "points": 5, "pattern": "p", "solution": "s", "ref": "r"}
        spec["exercises"][0]["body"] = [
            {**item, "prompt": r"Soit \begin{equation} a = 1 \end{equation} Calculer $a$."},
            {**item, "prompt": r"Soit \begin{align} b &= 2 \\ c &= 3 \end{align} Calculer $b$."},
        ]

    edit_spec(exam, change)
    text = flat(pdf_text(render_exam(exam, course, "sujet")))
    assert re.findall(r"\((\d+)\)", text) == ["1", "2", "3"]  # equation (1), align (2) and (3)


def many_answer_spaces(spec: dict) -> None:
    """Five 10 cm answer spaces: the sujet runs to more pages than its short correction."""
    item = {
        "kind": "question", "points": 2, "pattern": "mean-variance", "solution": "s", "ref": "r", "trap": "t",
        "space": "L", "marking": [{"points": 2, "for": "m"}], "hint": "h",
    }
    spec["exercises"][0]["intro"] = "Cinq questions."
    spec["exercises"][0]["body"] = [{**item, "prompt": f"Question numéro {i}"} for i in range(5)]


def pages_stated(pdf: Path) -> int:
    m = re.search(r"(?:Ce|Le) sujet comporte (\d+) pages", flat(pdf_text(pdf)))
    assert m, "no pages line"
    return int(m.group(1))


@needs_latex
def test_corrige_states_the_sujet_page_count_via_cli(exam, course_dir):
    edit_spec(exam, many_answer_spaces)
    verified(exam, course_dir)
    assert main(["render", str(exam), "--course", str(course_dir)]) == 0
    sujet_pages = len(PdfReader(exam / "sujet.pdf").pages)  # no reference card in course_min
    corrige_pages = len(PdfReader(exam / "corrige.pdf").pages)
    assert sujet_pages > corrige_pages, "the exam must have different page counts"
    assert pages_stated(exam / "sujet.pdf") == sujet_pages
    assert pages_stated(exam / "corrige.pdf") == sujet_pages
    assert sujet_page_count(exam) == sujet_pages


@needs_latex
def test_corrige_alone_renders_the_sujet_first(exam, course):
    edit_spec(exam, many_answer_spaces)
    out = render_exam(exam, course, "corrige")
    sujet_pages = len(PdfReader(exam / "sujet.pdf").pages)
    assert sujet_pages > len(PdfReader(out).pages)
    assert pages_stated(out) == sujet_pages


def test_corrige_source_without_a_known_sujet_count_has_no_pages_line(exam, course):
    tex = build_tex(exam, course, "corrige")
    assert "sujet comporte" not in tex
    corrige = build_tex(exam, course, "corrige", sujet_pages=7)
    assert "Le sujet comporte 7 pages." in corrige and "Ce sujet" not in corrige
    assert r"\pageref{LastPage}" in build_tex(exam, course, "sujet")


def test_corrige_pages_line_names_the_exam_paper_in_english(exam, course_dir):
    """The correction states the paper's page count, not its own: say so."""
    edit_course(course_dir, lambda d: d.update(language="en"))
    course = load_course(course_dir)
    corrige = build_tex(exam, course, "corrige", sujet_pages=4)
    assert "The exam paper has 4 pages." in corrige and "This paper has" not in corrige
    assert "This paper has" in build_tex(exam, course, "sujet")


@needs_latex
def test_prompt_longer_than_a_page_still_renders(exam, course):
    long_prompt = " ".join(["Un très long énoncé qui occupe beaucoup de place."] * 400)

    def change(spec):
        pad_then_two_items(spec, 1)
        spec["exercises"][0]["body"][1]["prompt"] = "ZZPROMPT " + long_prompt

    edit_spec(exam, change)
    out = render_exam(exam, course, "sujet")
    assert len(PdfReader(out).pages) >= 3
    assert "ZZNEXT" in word_tops(out)


@needs_latex
def test_cli_render_writes_both(exam, course_dir):
    verified(exam, course_dir)
    assert main(["render", str(exam), "--course", str(course_dir)]) == 0
    assert (exam / "sujet.pdf").is_file() and (exam / "corrige.pdf").is_file()


@needs_latex
def test_cli_render_reports_failure(exam, course_dir, capsys):
    edit_spec(exam, lambda s: s["exercises"][1]["body"].insert(0, {"kind": "text", "body": "\\nope"}))
    verified(exam, course_dir)  # verify compiles no LaTeX: the error shows at render
    assert main(["render", str(exam), "--course", str(course_dir)]) == 1
    assert "Undefined control sequence" in capsys.readouterr().err


@needs_latex
def test_cli_render_builds_once_for_both_pdfs(exam, course_dir, monkeypatch):
    verified(exam, course_dir)
    calls = []
    real = render_mod.run_build
    monkeypatch.setattr(render_mod, "run_build", lambda d: calls.append(d) or real(d))
    assert main(["render", str(exam), "--course", str(course_dir)]) == 0
    assert len(calls) == 1


def test_cli_render_has_no_verify_bypass(exam, course_dir, capsys):
    with pytest.raises(SystemExit):
        main(["render", str(exam), "--course", str(course_dir), "--no-verify-check"])
    assert "unrecognized arguments" in capsys.readouterr().err


def test_cli_render_refuses_without_verify_log(exam, course_dir, capsys):
    assert main(["render", str(exam), "--course", str(course_dir)]) == 1
    err = capsys.readouterr().err
    assert "forge verify" in err and "verify.log" in err
    assert not [p for p in ("sujet.pdf", "corrige.pdf", "indices.pdf") if (exam / p).exists()]


@pytest.mark.parametrize("name", ["spec.yaml", "exam.py"])
def test_cli_render_refuses_stale_verify_log(exam, course_dir, capsys, name):
    verified(exam, course_dir)
    with (exam / name).open("a", encoding="utf-8") as f:
        f.write("\n# edited after verify\n")
    assert main(["render", str(exam), "--course", str(course_dir)]) == 1
    err = capsys.readouterr().err
    assert f"{name} changed after verify.log" in err and "run forge verify first" in err


def test_cli_render_ignores_a_touch_without_an_edit(exam, course_dir, monkeypatch):
    """The log is bound to the sources' content, not to their mtimes."""
    verified(exam, course_dir)
    later = (exam / "verify.log").stat().st_mtime + 10
    os.utime(exam / "spec.yaml", (later, later))
    monkeypatch.setattr(render_mod, "render_exam", lambda *a, **k: exam / "x.pdf")
    monkeypatch.setattr(render_mod, "sujet_page_count", lambda d: 1)
    assert main(["render", str(exam), "--course", str(course_dir)]) == 0


def test_cli_render_refuses_values_other_than_verified(exam, course_dir, monkeypatch, capsys):
    """render typesets a second build(): it must give exactly the values verify checked."""
    verified(exam, course_dir)
    real = render_mod.run_build

    def shifted(d):
        v = real(d)
        return {**v, "moyenne": v["moyenne"] + 1e-12}

    monkeypatch.setattr(render_mod, "run_build", shifted)
    assert main(["render", str(exam), "--course", str(course_dir)]) == 1
    err = capsys.readouterr().err
    assert "build() is not deterministic" in err and "moyenne" in err
    assert not (exam / "sujet.pdf").exists()


@pytest.mark.parametrize("name", ["course.yaml", "blueprint.json"])
def test_cli_render_refuses_course_changed_after_verify(exam, course_dir, capsys, name):
    verified(exam, course_dir)
    with (course_dir / name).open("a", encoding="utf-8") as f:
        f.write("\n")
    assert main(["render", str(exam), "--course", str(course_dir)]) == 1
    err = capsys.readouterr().err
    assert f"{name} changed after verify.log" in err and "run forge verify first" in err


def test_cli_render_refuses_another_course(exam, course_dir, tmp_path, capsys):
    verified(exam, course_dir)
    other = tmp_path / "other-course"
    shutil.copytree(course_dir, other)
    assert main(["render", str(exam), "--course", str(other)]) == 1
    err = capsys.readouterr().err
    assert "verified against" in err and str(course_dir.resolve()) in err


def test_cli_render_refuses_a_hand_written_verify_log(exam, course_dir, capsys):
    (exam / "verify.log").write_text("OK: 0 errors, 0 warnings\n", encoding="utf-8")
    assert main(["render", str(exam), "--course", str(course_dir)]) == 1
    err = capsys.readouterr().err
    assert "verify.state" in err and "run forge verify first" in err


def test_cli_render_refuses_failing_verify_log(exam, course_dir, capsys):
    (exam / "verify.log").write_text("FAIL: 1 error, 0 warnings\nerror: boom\n", encoding="utf-8")
    assert main(["render", str(exam), "--course", str(course_dir)]) == 1
    assert "run forge verify first" in capsys.readouterr().err


def test_raw_percent_in_interpolated_value_fails_at_render(exam, course):
    edit_spec(exam, lambda s: s["exercises"][1]["body"].insert(
        0, {"kind": "text", "body": "<< v.name >>"}))
    set_name(exam, "taux 50% fin de ligne")
    with pytest.raises(ValueError, match=r"LaTeX special '%': use \| tex"):
        build_tex(exam, course, "sujet")


def test_tex_filter_value_renders_escaped_percent(exam, course):
    edit_spec(exam, lambda s: s["exercises"][1]["body"].insert(
        0, {"kind": "text", "body": "<< v.name | tex >>"}))
    set_name(exam, "taux 50% fin de ligne")
    assert r"taux 50\% fin de ligne" in build_tex(exam, course, "sujet")


@needs_latex
def test_english_course_without_labels_gets_english_words(exam, course_dir):
    edit_course(course_dir, lambda d: d.update(language="en"))
    course = load_course(course_dir)
    sujet = flat(pdf_text(render_exam(exam, course, "sujet")))
    assert "Duration: 2h" in sujet and "This paper has" in sujet
    assert "Exercise 1: " in sujet and "Question 1.1 (1 pts):" in sujet
    corrige = flat(pdf_text(render_exam(exam, course, "corrige")))
    assert "The exam paper has" in corrige
    assert "Solutions" in corrige and "Solution:" in corrige and "Reference:" in corrige
    for french in ("Durée :", "Corrigé", "Référence", "Ce sujet", "Exercice"):  # title "Durées de trajet" is spec text
        assert french not in sujet + corrige


# --- marking scheme and hints ----------------------------------------------------------

HINTS = [
    "Calculer d'abord la moyenne, puis les écarts à la moyenne.",
    "Soustraire à chaque durée la moyenne de la série, puis appeler \\texttt{plt.hist}.",
    "Partir de la moyenne et de l'écart-type corrigé de l'exercice 1.",
]
# Only in the correction: a solution, a ref, a trap, a marking line, the code.
CORRECTION_ONLY = ["n - 1 = 39", "TEST101 ch", "Diviser par", "les étiquettes des deux axes", "return x - np.mean(x)"]


def printed(tex: str) -> str:
    """``tex`` without what is only measured (between \\savecounters and \\restorecounters)."""
    return re.sub(r"\\savecounters.*?\\restorecounters", "", tex, flags=re.DOTALL)


def test_corrige_prints_the_marking_scheme_under_each_solution(exam, course):
    corrige = printed(build_tex(exam, course, "corrige"))
    assert corrige.count(r"\textbf{Barème :}") == 3
    box = corrige.split(r"\begin{solutionbox}")[2].split(r"\end{solutionbox}")[0]  # Code 1.2
    assert box.index(r"\end{lstlisting}") < box.index("Barème") < box.index("Référence")
    assert r"\item \texttt{centrer} renvoie les écarts à la moyenne\hfill 4~pt." in box
    assert r"\item l'histogramme de \texttt{centrer(duree)}\hfill 3~pt." in box
    first = corrige.split(r"\begin{solutionbox}")[1]
    assert r"\item la moyenne $\bar{x}$\hfill 0,5~pt." in first  # French decimal comma
    assert "Barème" not in build_tex(exam, course, "sujet")


def test_hints_source_holds_the_hints_and_no_correction(exam, course):
    tex = build_tex(exam, course, "indices", sujet_pages=3)
    assert "Examen final --- Indices" in tex
    assert "Le sujet comporte 3 pages." in tex
    for hint in HINTS:
        assert hint in tex
    assert r"\textbf{\color{navy}Code 1.2 (9 pt.) :} Soustraire" in tex
    assert [s for s in CORRECTION_ONLY + ["Solution", "Barème", r"\begin{solutionbox}", "Calculer la moyenne"] if s in tex] == []
    assert r"\vspace{3cm}" not in tex and r"\includepdf" not in tex


def test_marking_and_hints_labels_in_english(exam, course_dir):
    edit_course(course_dir, lambda d: d.update(language="en"))
    course = load_course(course_dir)
    assert r"\textbf{Marking scheme:}" in build_tex(exam, course, "corrige")
    assert "Examen final --- Hints" in build_tex(exam, course, "indices")
    assert r"\item la moyenne $\bar{x}$\hfill 0.5~pts" in build_tex(exam, course, "corrige")


@needs_latex
def test_cli_render_writes_the_hints_sheet(exam, course_dir):
    fake_refcard(course_dir / "refcard.pdf", pages=2)
    verified(exam, course_dir)
    assert main(["render", str(exam), "--course", str(course_dir)]) == 0
    text = flat(pdf_text(exam / "indices.pdf"))
    assert "Examen final — Indices" in text
    assert "Question 1.1 (1 pt.) : Calculer d’abord la moyenne, puis les écarts à la moyenne." in text
    assert "Code 1.2 (9 pt.) : Soustraire à chaque durée" in text
    assert "fake card" not in text  # the reference card goes with the paper and the correction
    assert [s for s in ("en divisant par", "TEST101 ch", "Diviser par", "étiquettes des deux axes") if s in text] == []
    assert pages_stated(exam / "indices.pdf") == len(PdfReader(exam / "sujet.pdf").pages)  # card included
    corrige = flat(pdf_text(exam / "corrige.pdf"))
    assert "Barème :" in corrige and "les étiquettes des deux axes 2 pt." in corrige


@needs_latex
def test_exam_written_before_marking_and_hints_verifies_and_renders(exam, course_dir, capsys):
    """An exam from before marking, hint and answer: one warning at verify, then sujet and corrigé."""
    def strip(spec):
        for ex in spec["exercises"]:
            for item in ex["body"]:
                for key in ("marking", "hint", "answer"):
                    item.pop(key, None)

    edit_spec(exam, strip)
    report = verify_exam(exam, load_course(course_dir))
    assert report.ok, report.text()
    assert PREDATES_MARKING in report.warnings
    write_log(exam, report)
    assert main(["render", str(exam), "--course", str(course_dir)]) == 0
    assert (exam / "sujet.pdf").is_file() and (exam / "corrige.pdf").is_file()
    assert not (exam / "indices.pdf").exists()
    assert "no hint: indices.pdf not written" in capsys.readouterr().err
    assert "Barème" not in flat(pdf_text(exam / "corrige.pdf"))
