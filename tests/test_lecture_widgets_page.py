"""Every widget in the browser, through the page check of ``forge lecture check``.

Per widget, one lecture: the defaults, a few harder parameter sets, the defaults in
French with a decimal comma, and every label renamed to a marker. Then:

- no text of the widget crosses its drawing's edge (the measured clip check), before
  and after Space;
- with every label renamed, the widget prints no letter of its own: each word and
  symbol it prints can be named through ``labels``;
- with ``decimal: ","``, no number it prints has a decimal point.
"""

import json
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from forge.lecture.build import build_lecture
from forge.lecture.check import check_page, find_browser

ROOT = Path(__file__).resolve().parent.parent
WIDGETS_DIR = ROOT / "src" / "forge" / "assets" / "widgets"
WIDGETS = sorted(p.stem for p in WIDGETS_DIR.glob("*.json"))

pytestmark = pytest.mark.skipif(
    find_browser() is None or shutil.which("node") is None, reason="needs node and Chromium"
)

# harder parameter sets: long or wide numbers, many groups, values near the edges
SAMPLES: dict[str, list[dict]] = {
    "boxplot": [
        {"groups": [{"label": "Control", "values": [1200.5, 1300, 1450, 1500, 1610, 1700, 1990]},
                    {"label": "Treated", "values": [980, 1100, 1250, 1490, 1720, 1880, 2400.25]}]},
        # Q3 at the axis' last tick: its label used to run past the right edge
        {"groups": [{"label": "A", "values": [1, 2, 3, 4, 5, 5, 5]}, {"label": "B", "values": [2, 3, 4, 5, 5]}]},
        {"groups": [{"values": [0.012, 0.015, 0.02, 0.021, 0.03, 0.09]}, {"values": [0.01, 0.011, 0.05]},
                    {"values": [0.02, 0.022, 0.025]}, {"values": [0.04, 0.041, 0.043, 0.045]}]},
    ],
    "confusion-matrix": [{"tp": 99998, "fp": 1, "fn": 0, "tn": 1, "labels": ["Spam e-mail", "Legitimate e-mail"]},
                         {"tp": 3, "fp": 0, "fn": 0, "tn": 0}],
    "contingency-simpson": [
        {"strata": [{"label": "Mild cases", "a": {"success": 8, "total": 10}, "b": {"success": 30, "total": 40}},
                    {"label": "Severe cases", "a": {"success": 20, "total": 40}, "b": {"success": 4, "total": 10}},
                    {"label": "Other", "a": {"success": 5, "total": 9}, "b": {"success": 6, "total": 12}}]},
    ],
    "cross-validation": [{"mode": "kfold", "folds": 10, "n": 120}, {"mode": "holdout", "reps": 20, "p": 0.55}],
    "dichotomy": [{"f": "x^2 - 1000", "a": 0, "b": 100, "steps": 10}, {"f": "cos(x) - x", "a": 0, "b": 1}],
    "discrete-law": [{"values": [10, 20, 30, 40, 50, 60, 70, 80, 90, 100], "probs": [0.1] * 10},
                     {"values": [0, 1], "probs": [0.999, 0.001], "editable": True}],
    "gradient-descent": [{"f": "x^4 - 3*x^2 + x", "x0": -2, "gamma": 0.05, "steps": 30},
                         {"f": "x^2", "x0": 3, "gamma": 1.05, "steps": 8}],
    "histogram": [{"data": [1000 + 37 * i % 900 for i in range(60)], "bins": 12},
                  {"data": [0.001 * i for i in range(40)], "bins": 3}],
    "kmeans-stepper": [{"k": 5, "n": 90, "seed": 3}, {"k": 2, "n": 12, "seed": 1}],
    "likelihood-curve": [{"family": "poisson", "n": 150}, {"family": "normal", "n": 3}],
    "logistic-threshold": [{"threshold": 0.95, "xMin": -1000, "xMax": 1000, "a": 0.5, "b": 0.01},
                           {"threshold": 0.05}],
    "monte-carlo": [{"estimator": "mean", "n": 1500}, {"fn": "quarter-circle", "n": 2}],
    "newton-stepper": [{"f": "x^3 - 2*x + 2", "x0": 0, "steps": 6}, {"f": "x^4 - 2*x^2", "x0": 2, "mode": "min"}],
    "pdf-cdf-quantile": [{"dist": "exponential", "lambda": 0.002, "p": 0.999},
                         {"dist": "uniform", "a": -12345, "b": 98765, "p": 0.001},
                         {"dist": "normal", "mu": 1000, "sigma": 250, "p": 0.5}],
    "scatter-regression": [{"points": [[1000, -2.5], [2000, -3.1], [3000, 0.25], [4000, 9.75]]},
                           {"points": [[0.01, 100], [0.02, 300], [0.03, 200]], "showResiduals": False}],
}

# data names the label check sets itself: a name the data carries is not the widget's word
DATA_NAMES: dict[str, dict] = {
    "boxplot": {"groups": [{"label": "‹g1›", "values": [1, 2, 3, 4, 5, 20]}, {"label": "‹g2›", "values": [2, 3, 4]}]},
    "contingency-simpson": {
        "strata": [{"label": "‹s1›", "a": {"success": 8, "total": 10}, "b": {"success": 30, "total": 40}},
                   {"label": "‹s2›", "a": {"success": 20, "total": 40}, "b": {"success": 4, "total": 10}}]},
    "dichotomy": {"f": "x^3 - x - 2"},
}

MARKER = re.compile(r"‹\w+›")
LETTER = re.compile(r"[^\W\d_]")


def widget(name: str) -> tuple[list[str], dict]:
    """The widget's label keys, and its defaults but lang, decimal and labels."""
    script = (
        f"import {{ loadWidget }} from {json.dumps(str(ROOT / 'tests' / 'js' / 'load-widget.mjs'))};"
        f"const w = loadWidget({json.dumps(name)});"
        "console.log(JSON.stringify([w.labelKeys || null, w.defaults]));"
    )
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
    keys, defaults = json.loads(out.stdout)
    return keys, {k: v for k, v in defaults.items() if k not in ("lang", "decimal", "labels") and v is not None}


def viz(name: str, params: dict, title: str) -> dict:
    return {"type": "viz", "title": title, "widget": name, "params": params, "caption_md": "Space plays it."}


def lecture_for(name: str) -> tuple[dict, dict]:
    """The lecture of one widget, and which steps are what."""
    keys, base = widget(name)
    samples = [{**base, **p} for p in SAMPLES.get(name, [])]
    steps = [viz(name, base, "Defaults")]
    steps += [viz(name, p, f"Sample {i + 1}") for i, p in enumerate(samples)]
    comma = [viz(name, {**p, "lang": "fr", "decimal": ","}, "Virgule") for p in [base] + samples[:1]]
    roles = {"comma": list(range(len(steps) + 1, len(steps) + len(comma) + 1))}
    steps += comma
    if keys:
        markers = {k: f"‹{k}›" for k in keys}
        steps.append(viz(name, {**base, **DATA_NAMES.get(name, {}), "labels": markers}, "Markers"))
        roles["marked"] = len(steps)
    roles["keys"] = keys
    roles["count"] = len(steps)
    data = {"chapter": 1, "slug": "w", "title": "Widget", "lang": "en", "source_note": "Sample.", "steps": steps}
    return data, roles


@pytest.fixture(scope="module")
def pages(tmp_path_factory, request):
    """Every selected widget's lecture, built and checked in the browser, four at a time."""
    root = tmp_path_factory.mktemp("widgets")
    names = sorted({item.callspec.params["name"] for item in request.session.items
                    if item.module is request.module and hasattr(item, "callspec")})

    def run(name):
        data, roles = lecture_for(name)
        d = root / name
        d.mkdir()
        (d / "lecture.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        build_lecture(d)
        return name, (check_page(d, text=True), roles)

    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(run, names))


def texts_by_step(out) -> dict[int, list[str]]:
    by_step: dict[int, list[str]] = {}
    for where, text in out.texts.items():
        by_step.setdefault(int(where.lstrip("#").split(" ")[0].split(".")[0]), []).append(text)
    return by_step


@pytest.mark.parametrize("name", WIDGETS)
def test_widget_text_stays_inside_its_drawing(pages, name):
    out, roles = pages[name]
    assert out.problems == []
    assert [w for w in out.warnings if "crosses the drawing" in w] == []
    assert sorted(texts_by_step(out)) == list(range(1, roles["count"] + 1))


@pytest.mark.parametrize("name", WIDGETS)
def test_every_word_a_widget_prints_is_a_label(pages, name):
    out, roles = pages[name]
    assert roles["keys"], f"{name} lists no labelKeys"
    shown = texts_by_step(out)[roles["marked"]]
    left = {w for t in shown for w in re.findall(r"\S*[^\W\d_]\S*", MARKER.sub("", t))}
    assert left == set(), f"{name} prints words no label names"


@pytest.mark.parametrize("name", WIDGETS)
def test_every_number_a_widget_prints_follows_decimal(pages, name):
    out, roles = pages[name]
    shown = texts_by_step(out)
    points = {m for n in roles["comma"] for t in shown[n] for m in re.findall(r"\S*\d\.\d\S*", t)}
    assert points == set(), f"{name} prints decimal points with decimal ','"
