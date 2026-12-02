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


def test_num_and_int_filters():
    assert render_text("<< v.x | num >>", {"x": -0.001}) == "0.00"
    assert render_text("<< v.x | num(1) >>", {"x": -2.34}) == "-2.3"
    assert render_text("<< v.x | int >>", {"x": 2.6}) == "3"


def test_make_env_custom_delimiters_and_loader():
    env = make_env(jinja2.DictLoader({"t": "<% if true %>x<< 1 >><% endif %><# c #>"}))
    assert env.get_template("t").render() == "x1"
