from pathlib import Path

import jinja2
import pydantic
import pytest

from forge.exam.spec import ExamSpec, item_numbers, load_spec
from forge.exam.textfmt import make_env, render_text

CHECK = {"expr": "1 + 1", "expect": "2"}


def _question(**kw):
    base = {
        "kind": "question",
        "points": 1,
        "pattern": "p-sum",
        "prompt": "Compute the sum.",
        "solution": "It is 2.",
        "ref": "TEST101 ch1",
    }
    return base | kw


def _code(**kw):
    base = {
        "kind": "code",
        "points": 2,
        "pattern": "p-code",
        "prompt": "Write f.",
        "solution": "return 2",
        "code": "def f(): return 2",
        "checks": [CHECK],
        "ref": "TEST101 ch1",
    }
    return base | kw


def _spec(exercises, **kw):
    base = {
        "course": "TEST101",
        "kind": "final",
        "difficulty": 3,
        "seed": 7,
        "context_summary": "Fictional course.",
        "exercises": exercises,
    }
    return base | kw


def _exercise(body, title="Ex"):
    return {"title": title, "points": 5, "intro": "Intro.", "body": body}


def test_code_item_without_checks_rejected():
    with pytest.raises(pydantic.ValidationError):
        ExamSpec.model_validate(_spec([_exercise([_code(checks=[])])]))


def test_numeric_question_requires_checks():
    with pytest.raises(pydantic.ValidationError):
        ExamSpec.model_validate(_spec([_exercise([_question(numeric=True)])]))
    ok = ExamSpec.model_validate(
        _spec([_exercise([_question(numeric=True, checks=[CHECK])])])
    )
    assert ok.exercises[0].body[0].numeric


def test_item_numbers_skip_text_and_figures():
    spec = ExamSpec.model_validate(
        _spec(
            [
                _exercise(
                    [
                        {"kind": "text", "body": "Setup."},
                        _question(),
                        {"kind": "figure", "path": "f.png", "caption": "c"},
                        _code(),
                    ]
                ),
                _exercise([_question()], title="Ex2"),
            ]
        )
    )
    assert [n for n, _ in item_numbers(spec)] == ["1.1", "1.2", "2.1"]


def test_points_and_difficulty_bounds():
    with pytest.raises(pydantic.ValidationError):
        ExamSpec.model_validate(_spec([_exercise([_question(points=0)])]))
    with pytest.raises(pydantic.ValidationError):
        ExamSpec.model_validate(_spec([], difficulty=6))
    with pytest.raises(pydantic.ValidationError):
        ExamSpec.model_validate(_spec([], difficulty=0))


def test_load_spec_reads_yaml(tmp_path):
    p = tmp_path / "spec.yaml"
    p.write_text(
        "course: TEST101\nkind: final\ndifficulty: 2\nseed: 1\n"
        "context_summary: é fictional\nexercises: []\n",
        encoding="utf-8",
    )
    spec = load_spec(p)
    assert spec.course == "TEST101"
    assert spec.context_summary == "é fictional"


def test_render_text_placeholder():
    assert render_text("b = << v.b | num(2) >>", {"b": 0.2198}) == "b = 0.22"


def test_render_text_unknown_placeholder_raises():
    with pytest.raises(jinja2.UndefinedError):
        render_text("<< v.nope >>", {"b": 1})


def test_tex_filter_escapes():
    out = render_text("<< v.s | tex >>", {"s": "50% d_x & #1"})
    assert out == "50\\% d\\_x \\& \\#1"
    out = render_text("<< v.s | tex >>", {"s": "a\\b{c}$~^"})
    assert out == "a\\textbackslash{}b\\{c\\}\\$\\textasciitilde{}\\textasciicircum{}"


@pytest.mark.parametrize("char", ["%", "&", "#", "_"])
def test_raw_latex_special_in_interpolated_string_raises(char):
    with pytest.raises(ValueError, match=rf"LaTeX special '{char}': use \| tex"):
        render_text("<< v.name >>", {"name": f"taux 50{char} fin"})


def test_interpolation_guard_accepts_escaped_and_numeric_values():
    assert render_text("<< v.s | tex >>", {"s": "50% d_x"}) == "50\\% d\\_x"
    assert render_text("<< v.s >>", {"s": "50\\% d\\_x"}) == "50\\% d\\_x"  # already escaped
    assert render_text("<< v.x | num(2) >> et << v.n >>", {"x": -1.5, "n": 3}) == "-1.50 et 3"
    assert render_text("$x_1$ \\% ok << v.n >>", {"n": 3}) == "$x_1$ \\% ok 3"  # literal text


def test_guard_can_be_disabled_for_the_template_environment():
    assert make_env(guard=False).from_string("<< s >>").render(s="a_b") == "a_b"


def test_num_and_int_filters():
    assert render_text("<< v.x | num >>", {"x": -0.001}) == "0.00"
    assert render_text("<< v.x | num(1) >>", {"x": -2.34}) == "-2.3"
    assert render_text("<< v.x | int >>", {"x": 3.0}) == "3"  # a fractional float raises (R34)


def test_make_env_custom_delimiters_and_loader():
    env = make_env(jinja2.DictLoader({"t": "<% if true %>x<< 1 >><% endif %><# c #>"}))
    assert env.get_template("t").render() == "x1"


@pytest.mark.parametrize(
    "spec",
    [
        _spec([_exercise([_question(nummeric=True)])]),
        _spec([_exercise([_code(checks=[CHECK | {"timout": 1}])])]),
        _spec([_exercise([{"kind": "text", "body": "x", "bodyy": "y"}])]),
        _spec([_exercise([{"kind": "figure", "path": "f.pdf", "caption": "c", "widht": 1}])]),
        _spec([_exercise([_question()]) | {"pts": 5}]),
        _spec([], seeed=3),
    ],
    ids=["question", "check", "text", "figure", "exercise", "spec"],
)
def test_spec_rejects_unknown_keys(spec):
    with pytest.raises(pydantic.ValidationError, match="Extra inputs are not permitted"):
        ExamSpec.model_validate(spec)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
@pytest.mark.parametrize("flt", ["num", "num(1)", "int"])
def test_num_rejects_non_finite(flt, bad):
    with pytest.raises(ValueError, match="non-finite"):
        render_text(f"<< v.x | {flt} >>", {"x": bad})


@pytest.mark.parametrize(
    "bad",
    [
        {"timeout": 0},
        {"timeout": -1},
        {"timeout": 601},
        {"timeout": float("nan")},
        {"rel": -1e-6},
        {"abs": -1.0},
        {"rel": float("nan")},
        {"rel": float("inf")},
        {"abs": float("inf")},
        {"rel": 0.6},
    ],
    ids=[
        "timeout-0", "timeout-neg", "timeout-601", "timeout-nan",
        "rel-neg", "abs-neg", "rel-nan", "rel-inf", "abs-inf", "rel-0.6",
    ],
)
def test_check_bounds(bad):
    with pytest.raises(pydantic.ValidationError):
        ExamSpec.model_validate(_spec([_exercise([_code(checks=[CHECK | bad])])]))


def test_check_bounds_accept_limits():
    spec = ExamSpec.model_validate(
        _spec([_exercise([_code(checks=[CHECK | {"timeout": 600, "rel": 0, "abs": 0}])])])
    )
    assert spec.exercises[0].body[0].checks[0].timeout == 600
    spec = ExamSpec.model_validate(_spec([_exercise([_code(checks=[CHECK | {"rel": 0.5, "abs": 1e6}])])]))
    assert spec.exercises[0].body[0].checks[0].rel == 0.5


@pytest.mark.parametrize("bad", [0.4, 2.5, -1.0000001])
def test_int_rejects_non_integral(bad):
    with pytest.raises(ValueError, match="not an integer"):
        render_text("<< v.x | int >>", {"x": bad})


def test_int_prints_integral_values():
    import numpy as np

    assert render_text("<< v.a | int >> << v.b | int >> << v.c | int >>", {"a": 7, "b": 2228.0, "c": np.float64(-3)}) == "7 2228 -3"


def test_marking_hint_and_answer_are_optional():
    """An exam written before them still loads (selfcheck asks for them in new exams)."""
    spec = ExamSpec.model_validate(_spec([_exercise([_question(), _code()])]))
    question, code = spec.exercises[0].body
    assert (question.marking, question.hint, question.answer) == ([], None, None)
    assert (code.marking, code.hint) == ([], None)


def test_marking_hint_and_answer_load():
    marking = [{"points": 0.5, "for": "the formula"}, {"points": 0.5, "for": "the value"}]
    spec = ExamSpec.model_validate(
        _spec([_exercise([_question(marking=marking, hint="Start from the sum.", answer="total / n"),
                          _code(marking=marking[:1], hint="Loop.")])])
    )
    question, code = spec.exercises[0].body
    assert [(m.points, m.for_) for m in question.marking] == [(0.5, "the formula"), (0.5, "the value")]
    assert (question.hint, question.answer) == ("Start from the sum.", "total / n")
    assert (code.marking[0].for_, code.hint) == ("the formula", "Loop.")


@pytest.mark.parametrize(
    "mark",
    [{"points": 0, "for": "x"}, {"points": -1, "for": "x"}, {"points": 1}, {"points": 1, "for_": "x"},
     {"points": 1, "for": "x", "pts": 1}],
    ids=["zero", "negative", "no-for", "python-name", "unknown-key"],
)
def test_bad_marking_line_rejected(mark):
    with pytest.raises(pydantic.ValidationError):
        ExamSpec.model_validate(_spec([_exercise([_question(marking=[mark])])]))


def test_code_item_has_no_answer():
    """``answer`` is a Question's final number; a Code item is scored by its checks."""
    with pytest.raises(pydantic.ValidationError, match="Extra inputs are not permitted"):
        ExamSpec.model_validate(_spec([_exercise([_code(answer="1")])]))


# --- YAML traps -------------------------------------------------------------------------

SPEC_HEAD = """course: TEST101
kind: final
difficulty: 3
seed: 1
context_summary: c
exercises:
  - title: T
    points: 1
    intro: i
    body:
      - kind: question
        points: 1
        pattern: p
        prompt: Calculer.
        solution: s
"""


def test_colon_in_an_unquoted_value_names_the_key_and_line(tmp_path):
    path = tmp_path / "spec.yaml"
    path.write_text(SPEC_HEAD + "        ref: Interlude : la moyenne\n", encoding="utf-8")
    with pytest.raises(ValueError) as exc:
        load_spec(path)
    message = str(exc.value)
    assert "line 16" in message and "`ref`" in message and "quote this value" in message


def test_colon_on_a_continuation_line_names_the_key_it_belongs_to(tmp_path):
    path = tmp_path / "spec.yaml"
    text = SPEC_HEAD + "        ref: r\n        hint: Partir de\n          la définition : x\n"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError) as exc:
        load_spec(path)
    message = str(exc.value)
    assert "line 17 (continued on line 18)" in message and "`hint`" in message and "quote this value" in message


def test_quoted_or_folded_colons_load(tmp_path):
    path = tmp_path / "spec.yaml"
    text = SPEC_HEAD + "        ref: 'Interlude : la moyenne'\n        hint: >-\n          Partir de la définition : x\n"
    path.write_text(text, encoding="utf-8")
    item = load_spec(path).exercises[0].body[0]
    assert (item.ref, item.hint) == ("Interlude : la moyenne", "Partir de la définition : x")


# --- answers, answer_unit, data checks, values, keep_with_next ---------------------------


def _numeric(**kw):
    return _question(numeric=True, checks=[CHECK], **kw)


def test_answers_name_each_value_of_a_question():
    two = [{"label": "moyenne", "expr": "m"}, {"label": "écart-type", "expr": "s"}]
    q = ExamSpec.model_validate(_spec([_exercise([_numeric(answers=two)])])).exercises[0].body[0]
    assert q.keys() == [("moyenne", "m"), ("écart-type", "s")]
    one = ExamSpec.model_validate(_spec([_exercise([_numeric(answer="s")])])).exercises[0].body[0]
    assert one.keys() == [(None, "s")] and one.answer_unit == "fraction"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"answer": "s", "answers": [{"label": "a", "expr": "m"}, {"label": "b", "expr": "s"}]},
         "answer or answers, not both"),
        ({"answers": [{"label": "a", "expr": "m"}]}, "one value: use answer"),
        ({"answers": [{"label": "Moyenne", "expr": "m"}, {"label": " moyenne", "expr": "s"}]},
         "labels must differ"),
        ({"answers": [{"label": " ", "expr": "m"}, {"label": "b", "expr": "s"}]}, "label"),
        ({"answer": "s", "answer_unit": "percentage"}, "answer_unit"),
    ],
    ids=["both", "one", "same-label", "blank-label", "bad-unit"],
)
def test_bad_answers_rejected(change, message):
    with pytest.raises(pydantic.ValidationError, match=message):
        ExamSpec.model_validate(_spec([_exercise([_numeric(**change)])]))


def test_code_items_carry_data_checks_and_values():
    code = _code(data_checks=[CHECK], values=["late_a"])
    item = ExamSpec.model_validate(_spec([_exercise([code])])).exercises[0].body[0]
    assert item.data_checks[0].expr == "1 + 1" and item.values == ["late_a"]
    with pytest.raises(pydantic.ValidationError):
        ExamSpec.model_validate(_spec([_exercise([_question(data_checks=[CHECK])])]))


def test_text_and_figures_may_keep_with_the_next_item():
    body = [
        {"kind": "text", "body": "Le tableau :", "keep_with_next": True},
        {"kind": "figure", "path": "f.pdf", "caption": "c", "keep_with_next": True},
        _question(),
    ]
    spec = ExamSpec.model_validate(_spec([_exercise(body)]))
    assert [getattr(b, "keep_with_next", None) for b in spec.exercises[0].body] == [True, True, None]
    with pytest.raises(pydantic.ValidationError):
        ExamSpec.model_validate(_spec([_exercise([_question(keep_with_next=True)])]))


def test_spec_without_scale_is_old_scale():
    spec = load_spec(Path(__file__).parent / "fixtures" / "exam_ok" / "spec.yaml")
    assert spec.scale == 5 and spec.difficulty == 3


def test_scale5_refuses_difficulty_above_5():
    ExamSpec.model_validate(_spec([], difficulty=5, scale=5))
    with pytest.raises(pydantic.ValidationError, match=r"difficulty 6.*scale is 5"):
        ExamSpec.model_validate(_spec([], difficulty=6, scale=5))
    with pytest.raises(pydantic.ValidationError, match="scale is 5"):
        ExamSpec.model_validate(_spec([], difficulty=8))  # no scale: the old one


def test_scale10_accepts_1_to_10_refuses_11():
    for level in range(1, 11):
        assert ExamSpec.model_validate(_spec([], difficulty=level, scale=10)).difficulty == level
    with pytest.raises(pydantic.ValidationError):
        ExamSpec.model_validate(_spec([], difficulty=11, scale=10))
    with pytest.raises(pydantic.ValidationError):
        ExamSpec.model_validate(_spec([], difficulty=0, scale=10))
    with pytest.raises(pydantic.ValidationError):
        ExamSpec.model_validate(_spec([], difficulty=3, scale=7))
