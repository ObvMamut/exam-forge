"""French spacing in prose, and punctuation kept with the formula before it."""

import json
import re
from pathlib import Path

import pytest

from forge.lecture.build import build_lecture
from forge.lecture.katex import MathBatch, md_to_html
from forge.lecture.typography import NNBSP, french_spacing, plain

FIXTURE_WIDGETS = Path(__file__).parent / "fixtures" / "widgets"


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Soit x : alors", f"Soit x{NNBSP}: alors"),
        ("Note: ok", f"Note{NNBSP}: ok"),
        ("Pourquoi ? Parce que ; enfin !", f"Pourquoi{NNBSP}? Parce que{NNBSP}; enfin{NNBSP}!"),
        ("« oui »", f"«{NNBSP}oui{NNBSP}»"),
        ("(pourquoi?)", f"(pourquoi{NNBSP}?)"),
        ("Cours 3, diapo p. 12: la suite", f"Cours 3, diapo p. 12{NNBSP}: la suite"),
        # not punctuation: infix colons, a URL, a time, a factorial
        ("a:b, 12:30, http://x, x[1:3]", "a:b, 12:30, http://x, x[1:3]"),
        ("3! façons", "3! façons"),
        # no doubling: a no-break space already there stays
        ("Déjà : rien ?", "Déjà : rien ?"),
        (f"«{NNBSP}cité{NNBSP}»", f"«{NNBSP}cité{NNBSP}»"),
        ("?!", "?!"),
    ],
)
def test_french_spacing(text, expected):
    assert french_spacing(text) == expected


def test_french_spacing_after_and_before_an_inline_element():
    assert french_spacing(": suite", after_inline=True) == f"{NNBSP}: suite"
    assert french_spacing(": suite") == ": suite"  # the very start of a paragraph
    assert french_spacing("dit «", before_inline=True) == f"dit «{NNBSP}"


def test_plain_fields_follow_the_language():
    assert plain("Bayes : énoncé", "fr") == f"Bayes{NNBSP}: énoncé"
    assert plain("Bayes : énoncé", "fr-FR") == f"Bayes{NNBSP}: énoncé"
    assert plain("Bayes : énoncé", "en") == "Bayes : énoncé"


def test_markdown_prose_only_code_and_maths_untouched():
    html = md_to_html("Soit $x : y$ et `d = {a: 1}` : **R**: fin ?", "fr")
    assert f"et <code>d = {{a: 1}}</code>{NNBSP}: <strong>R</strong>{NNBSP}: fin{NNBSP}?" in html
    assert NNBSP not in re.search(r'<span class="katex">.*?</span></span></span>', html).group(0)
    fence = md_to_html("```python\nd = {'a': 1} ; print(d)\n```", "fr")
    assert NNBSP not in fence


def test_a_mark_at_the_start_of_a_source_line_keeps_to_the_word_before():
    """A soft line break before « : » (or after « « ») is a space the line may break at."""
    html = md_to_html("La moyenne\n: suite, et «\noui\n» enfin\n? Fin", "fr")
    assert f"La moyenne{NNBSP}: suite" in html
    assert f"«{NNBSP}oui{NNBSP}» enfin{NNBSP}? Fin" in html
    assert "\n:" not in html and "«\n" not in html
    assert md_to_html("a\n: b", "en") == md_to_html("a\n: b", "en").replace(NNBSP, "")  # English untouched


def test_english_prose_keeps_its_spaces():
    html = md_to_html("Note: a « b » ; c ?", "en")
    assert NNBSP not in html


def glued(md: str, lang: str) -> list[str]:
    """The punctuation wrapped with each formula (maths left as the batch's placeholders)."""
    html = MathBatch(lang).md(md)
    return re.findall("<span class=\"nobr\"><span class=\"math inline\">\ue000\\d+\ue001</span>([^<]*)</span>", html)


def test_punctuation_after_an_inline_formula_stays_with_it():
    assert glued("on a $a$, puis $b$ : donc $c$). Et $d$ seul.", "fr") == [",", f"{NNBSP}:", ")."]
    assert glued("with $a$, then $b$.", "en") == [",", "."]
    assert glued("$a$ and more", "en") == []
    html = md_to_html("on a $a$, puis", "fr")
    assert re.search(r'<span class="nobr"><span class="math inline"><span class="katex">.*</span>,</span> puis', html)


def test_built_french_page_spaces_titles_sources_and_prose(tmp_path):
    data = {
        "chapter": 1, "slug": "s", "title": "Moyenne : rappels", "lang": "fr", "source_note": "Notes : fiche",
        "steps": [
            {"type": "title", "title": "Moyenne : rappels", "subtitle": "Pourquoi ?"},
            {"type": "text", "kind": "definition", "title": "Définition : moyenne", "md": "La moyenne : $\\bar x$."},
            {"type": "exam", "source": "Cours 1, diapo p. 3 — enseigné : pas encore demandé", "prompt_md": "Q ?", "steps_md": ["R !"]},
        ],
    }
    d = tmp_path / "lec"
    d.mkdir()
    (d / "lecture.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    html = build_lecture(d, widgets_dir=FIXTURE_WIDGETS).read_text(encoding="utf-8")
    blob = json.loads(re.search(r'id="lecture-data">(.*?)</script>', html, re.S).group(1))
    assert blob["title"] == f"Moyenne{NNBSP}: rappels" and blob["source_note"] == f"Notes{NNBSP}: fiche"
    assert [s.get("title") for s in blob["steps"][:2]] == [f"Moyenne{NNBSP}: rappels", f"Définition{NNBSP}: moyenne"]
    assert blob["steps"][0]["subtitle"] == f"Pourquoi{NNBSP}?"
    assert blob["steps"][2]["source"] == f"Cours 1, diapo p. 3 — enseigné{NNBSP}: pas encore demandé"
    assert f"<title>Moyenne{NNBSP}: rappels</title>" in html
    assert f"La moyenne{NNBSP}: " in html
    assert blob["decimal"] == "."
