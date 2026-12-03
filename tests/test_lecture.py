import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from forge.cli import main
from forge.lecture.build import LectureError, build_lecture
from forge.lecture.katex import TexError, md_to_html, render_tex
from forge.lecture.spec import Lecture

FIXTURE_WIDGETS = Path(__file__).parent / "fixtures" / "widgets"


def minimal(**over) -> dict:
    data = {
        "chapter": 1,
        "slug": "ch1-demo",
        "title": "Moyennes fictives",
        "lang": "fr",
        "source_note": "Cours fictif, chapitre 1",
        "steps": [
            {"type": "title", "title": "Moyennes", "subtitle": "Un cours imaginaire"},
            {"type": "text", "kind": "definition", "title": "Moyenne", "md": "La moyenne vaut $\\bar{x} = \\frac{1}{n}\\sum x_i$."},
            {"type": "formula", "title": "Variance", "parts": ["s^2", "= \\frac{1}{n}\\sum (x_i-\\bar x)^2"], "caption_md": "Écart quadratique moyen."},
            {"type": "derivation", "title": "Dérivation", "lines": [{"tex": "a+b", "why_md": "on part de $a$"}, {"tex": "b+a"}]},
            {"type": "viz", "title": "Démo", "widget": "demo", "params": {"n": 4}, "caption_md": "Un widget."},
            {"type": "trap", "md": "Ne pas confondre $s$ et $\\sigma$."},
            {"type": "exam", "source": "Annale fictive 2099", "prompt_md": "Calculer $2+2$.", "steps_md": ["On additionne.", "Donc $4$."]},
        ],
    }
    data.update(over)
    return data


def write_lecture(tmp_path: Path, data: dict) -> Path:
    d = tmp_path / "lec"
    d.mkdir()
    (d / "lecture.json").write_text(json.dumps(data), encoding="utf-8")
    return d


def build(tmp_path: Path, data: dict) -> str:
    d = write_lecture(tmp_path, data)
    out = build_lecture(d, widgets_dir=FIXTURE_WIDGETS)
    assert out == d / "index.html"
    return out.read_text(encoding="utf-8")


def test_build_minimal_lecture_is_self_contained(tmp_path):
    html = build(tmp_path, minimal())
    assert 'src="http' not in html
    assert 'href="http' not in html
    assert not re.search(r"""(?:src|href)\s*=\s*["']?(?:https?:)?//""", html)
    assert "url(http" not in html
    assert 'class="katex"' in html
    assert "Écart quadratique moyen" in html
    assert "data:font/woff2;base64," in html
    assert "ForgeWidgets" in html
    assert 'type="application/json"' in html
    assert "Cours fictif, chapitre 1" in html


@pytest.mark.parametrize("lang", ["fr", "en"])
def test_built_page_passes_lecture_lang_to_player(tmp_path, lang):
    html = build(tmp_path, minimal(lang=lang))
    blob = re.search(r'<script type="application/json" id="lecture-data">(.*?)</script>', html, re.S)
    assert blob, "player config blob missing"
    assert json.loads(blob.group(1))["lang"] == lang
    assert f'<html lang="{lang}"' in html


def test_only_used_widgets_are_inlined(tmp_path):
    data = minimal()
    data["steps"] = [s for s in data["steps"] if s["type"] != "viz"]
    assert 'register("demo"' not in build(tmp_path, data)


def test_used_widget_is_inlined_with_params(tmp_path):
    html = build(tmp_path, minimal())
    assert html.count('register("demo"') == 1
    blob = re.search(r'<script type="application/json" id="lecture-data">(.*?)</script>', html, re.S)
    data = json.loads(blob.group(1))
    viz = [s for s in data["steps"] if s["type"] == "viz"][0]
    assert viz["widget"] == "demo" and viz["params"] == {"n": 4}
    assert data["title"] == "Moyennes fictives"


def test_json_blob_cannot_close_script(tmp_path):
    data = minimal()
    data["steps"][5]["md"] = "a </script><b>x</b>"
    html = build(tmp_path, data)
    blob = re.search(r'id="lecture-data">(.*?)</script>', html, re.S).group(1)
    assert "</" not in blob
    json.loads(blob)


def test_bad_tex_reports_step_index(tmp_path):
    data = minimal()
    data["steps"] = [
        {"type": "title", "title": "T", "subtitle": "s"},
        {"type": "text", "kind": "intuition", "title": None, "md": "ok $x$"},
        {"type": "trap", "md": "fine"},
        {"type": "formula", "title": "F", "parts": ["\\frac{1}{"]},
    ]
    d = write_lecture(tmp_path, data)
    with pytest.raises(LectureError) as exc:
        build_lecture(d, widgets_dir=FIXTURE_WIDGETS)
    assert "step 3" in str(exc.value)


def test_bad_tex_in_markdown_reports_step_index(tmp_path):
    data = minimal()
    data["steps"][1]["md"] = "cassé $\\frac{1}{$ fin"
    d = write_lecture(tmp_path, data)
    with pytest.raises(LectureError) as exc:
        build_lecture(d, widgets_dir=FIXTURE_WIDGETS)
    assert "step 1" in str(exc.value)


def test_render_tex_errors_carry_item_index():
    with pytest.raises(TexError) as exc:
        render_tex([("x", False), ("\\frac{1}{", True)])
    assert exc.value.index == 1


def test_render_tex_display_mode():
    out = render_tex([("x^2", False), ("x^2", True)])
    assert "katex-display" not in out[0]
    assert "katex-display" in out[1]
    assert render_tex([]) == []


def test_markdown_math_no_emphasis():
    html = md_to_html("$x_1$ et $x_2$ coûtent 5 €")
    assert html.count('class="katex"') == 2
    assert "<em>" not in html
    assert "5 €" in html


def test_markdown_display_math_and_inline_markup():
    html = md_to_html("**gras** et *italique*\n\n$$\\int_0^1 x\\,dx$$")
    assert "<strong>gras</strong>" in html
    assert "<em>italique</em>" in html
    assert "katex-display" in html


def test_markdown_raw_html_is_escaped():
    assert "<script>" not in md_to_html("a <script>alert(1)</script>")


def test_unknown_widget_rejected(tmp_path):
    data = minimal()
    data["steps"][4]["widget"] = "nope"
    d = write_lecture(tmp_path, data)
    with pytest.raises(LectureError, match=r"step 4: unknown widget 'nope'"):
        build_lecture(d, widgets_dir=FIXTURE_WIDGETS)


def test_missing_required_widget_param_rejected(tmp_path):
    data = minimal()
    data["steps"][4]["params"] = {}
    d = write_lecture(tmp_path, data)
    with pytest.raises(LectureError, match=r"step 4: widget 'demo' is missing required params: n$"):
        build_lecture(d, widgets_dir=FIXTURE_WIDGETS)


def test_widget_without_js_rejected(tmp_path):
    wd = tmp_path / "w"
    wd.mkdir()
    (wd / "demo.json").write_text('{"required": [], "description": "x"}')
    d = write_lecture(tmp_path, minimal())
    with pytest.raises(LectureError, match=r"widget 'demo': demo\.js not found"):
        build_lecture(d, widgets_dir=wd)


def test_spec_rejects_unknown_step_type_and_kind():
    with pytest.raises(ValidationError):
        Lecture.model_validate(minimal(steps=[{"type": "bogus"}]))
    bad = minimal()
    bad["steps"][1]["kind"] = "poem"
    with pytest.raises(ValidationError):
        Lecture.model_validate(bad)


def test_spec_rejects_empty_steps():
    with pytest.raises(ValidationError):
        Lecture.model_validate(minimal(steps=[]))


def test_cli_lecture_build(tmp_path, capsys):
    d = write_lecture(tmp_path, {**minimal(), "steps": minimal()["steps"][:3]})
    assert main(["lecture", "build", str(d)]) == 0
    assert (d / "index.html").exists()
    assert "index.html" in capsys.readouterr().out


def test_cli_lecture_build_reports_error(tmp_path, capsys):
    data = minimal()
    data["steps"] = data["steps"][:3]
    data["steps"][2]["parts"] = ["\\frac{1}{"]
    d = write_lecture(tmp_path, data)
    assert main(["lecture", "build", str(d)]) == 1
    assert "step 2" in capsys.readouterr().err


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_player_js_parses_and_defines_registry():
    player = Path(__file__).parents[1] / "src" / "forge" / "assets" / "player.js"
    script = (
        "const vm=require('vm'),fs=require('fs');"
        "const ctx=vm.createContext({window:{},document:{addEventListener(){},readyState:'loading'}});"
        f"vm.runInContext(fs.readFileSync({json.dumps(str(player))},'utf8'),ctx);"
        "const W=ctx.window.ForgeWidgets;"
        "W.register('x',{});console.log(JSON.stringify(Object.keys(W.registry)));"
    )
    r = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == ["x"]


def test_external_link_in_markdown_rejected(tmp_path):
    data = minimal()
    data["steps"][5]["md"] = "Voir [le site](https://example.invalid/page)."
    d = write_lecture(tmp_path, data)
    with pytest.raises(LectureError, match=r"https://example\.invalid/page"):
        build_lecture(d, widgets_dir=FIXTURE_WIDGETS)


@pytest.mark.parametrize("marker", ["</script>", "<!--"])
def test_widget_js_with_html_markers_rejected(tmp_path, marker):
    wd = tmp_path / "w"
    wd.mkdir()
    (wd / "demo.json").write_text('{"required": ["n"], "description": "x"}')
    (wd / "demo.js").write_text(f'ForgeWidgets.register("demo", {{}}); // {marker}')
    d = write_lecture(tmp_path, minimal())
    with pytest.raises(LectureError, match=r"demo\.js contains"):
        build_lecture(d, widgets_dir=wd)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_player_keys_ignore_buttons_but_not_text_entry():
    harness = Path(__file__).parent / "fixtures" / "player_keys.cjs"
    player = Path(__file__).parents[1] / "src" / "forge" / "assets" / "player.js"
    r = subprocess.run(["node", str(harness), str(player)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["after_button"] == "#1.1"  # ArrowRight on a focused BUTTON navigates
    assert out["after_page_button"] == "#1.2"
    assert out["after_text_input"] == "#1.2"  # typing in a text field does not
    assert out["after_range_arrow"] == "#1.2"  # arrows belong to a slider...
    assert out["after_range_page"] == "#1.1"  # ...PageUp still navigates
    assert out["after_space_on_button"] == "#1.1"  # Space activates the button
    assert out["after_aria_slider_arrow"] == "#1.1"  # arrows belong to a role="slider" element...
    assert out["after_aria_slider_page"] == "#1"  # ...PageUp navigates
    assert out["broken_widget_survives"] is True
    assert out["broken_widget_message"] == "demo: boom"
    assert out["chrome_de"] == "Previous"  # no German words: English, like the widgets
    assert out["chrome_fr_FR"] == "Précédent"
    assert out["chrome_missing"] == "Previous"
    assert out["lang_inherited"] == "fr"  # params.lang defaults to the lecture language...
    assert out["lang_explicit_wins"] == "en"  # ...but an explicit params.lang is kept
    assert out["lang_inherited_en"] == "en"
    assert out["lang_fr_FR"] == "fr"  # region tag is cut
    assert out["lang_FR_upper"] == "fr"
    assert out["lang_de"] == "en"  # unsupported language: widgets only know en/fr, so they must not throw
    assert out["lang_missing"] == "en"


REAL_WIDGETS = Path(__file__).parent.parent / "src" / "forge" / "assets" / "widgets"


def test_gallery_builds_every_widget_self_contained(tmp_path, capsys):
    out_dir = tmp_path / "gallery"
    assert main(["lecture", "gallery", str(out_dir)]) == 0
    assert "index.html" in capsys.readouterr().out
    html = (out_dir / "index.html").read_text(encoding="utf-8")
    names = sorted(p.stem for p in REAL_WIDGETS.glob("*.json"))
    assert len(names) == 15
    for name in names:
        assert f'"widget":"{name}"' in html
        description = json.loads((REAL_WIDGETS / f"{name}.json").read_text(encoding="utf-8"))["description"]
        assert description[:30] in html
    assert 'src="http' not in html
    assert 'href="http' not in html
    assert not re.search(r"""(?:src|href)\s*=\s*["']?(?:https?:)?//""", html)


def test_gallery_is_english_by_default_and_french_on_request(tmp_path):
    assert main(["lecture", "gallery", str(tmp_path / "en")]) == 0
    en = json.loads((tmp_path / "en" / "lecture.json").read_text(encoding="utf-8"))
    assert (en["lang"], en["title"], en["steps"][0]["subtitle"]) == ("en", "Widget gallery", "15 widgets, default parameters")
    assert main(["lecture", "gallery", str(tmp_path / "fr"), "--lang", "fr"]) == 0
    fr = json.loads((tmp_path / "fr" / "lecture.json").read_text(encoding="utf-8"))
    assert (fr["lang"], fr["title"]) == ("fr", "Galerie des widgets")


def test_gallery_lecture_json_rebuilds_with_lecture_build(tmp_path):
    """The gallery writes each widget's defaults into its params: a normal build accepts it."""
    out = tmp_path / "gallery"
    assert main(["lecture", "gallery", str(out)]) == 0
    steps = json.loads((out / "lecture.json").read_text(encoding="utf-8"))["steps"]
    params = {s["widget"]: s["params"] for s in steps if s["type"] == "viz"}
    assert params["histogram"]["data"][:3] == [2.1, 2.8, 3.0] and params["histogram"]["bins"] == 6
    assert params["confusion-matrix"] == {"tp": 40, "fp": 10, "fn": 20, "tn": 130, "seed": 1}
    assert not [name for name, p in params.items() if "lang" in p]  # the lecture's lang applies
    assert main(["lecture", "build", str(out)]) == 0


def test_a_gallery_from_an_older_forge_says_how_to_rewrite_it(tmp_path):
    """Before forge wrote the defaults into the gallery, its params were {}."""
    out = tmp_path / "gallery"
    assert main(["lecture", "gallery", str(out), "--lang", "fr"]) == 0
    data = json.loads((out / "lecture.json").read_text(encoding="utf-8"))
    for step in data["steps"]:
        if step["type"] == "viz":
            step["params"] = {}
    (out / "lecture.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(LectureError, match=r"missing required params: groups \(a gallery from an older forge: run forge lecture gallery again\)"):
        build_lecture(out)
    assert main(["lecture", "gallery", str(out), "--lang", "fr"]) == 0
    assert main(["lecture", "build", str(out)]) == 0


def test_gallery_does_not_weaken_normal_required_check(tmp_path):
    main(["lecture", "gallery", str(tmp_path / "gallery")])
    data = minimal()
    data["steps"] = [{"type": "viz", "title": "H", "widget": "histogram", "params": {}}]
    d = write_lecture(tmp_path, data)
    with pytest.raises(LectureError, match="missing required params: data"):
        build_lecture(d)
