"""Build a self-contained ``index.html`` from ``lecture.json``."""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path

from jinja2 import Environment, PackageLoader, StrictUndefined
from pydantic import ValidationError

from forge.lecture.katex import MathBatch, TexError, _node
from forge.lecture.typography import plain
from forge.lecture.spec import (
    DerivationStep,
    ExamStep,
    FormulaStep,
    Lecture,
    TextStep,
    TitleStep,
    TrapStep,
    VizStep,
)


class LectureError(Exception):
    """The lecture cannot be built; the message says why and where."""


_WIDGET_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_EXTERNAL_REF = re.compile(r"""\b(?:src|href)\s*=\s*["']?((?:https?:)?//[^\s"'>]+)""", re.I)
_FONT_FACE_SRC = re.compile(
    r"src:url\(fonts/([^)]+\.woff2)\) format\(\"woff2\"\)(?:,url\([^)]*\) format\(\"[^\"]*\"\))*"
)


def _assets() -> Traversable:
    return resources.files("forge").joinpath("assets")


def _katex_css() -> str:
    """KaTeX's stylesheet with its woff2 fonts inlined as ``data:`` URLs."""
    katex = _assets().joinpath("katex")

    def inline(match: re.Match[str]) -> str:
        font = katex.joinpath("fonts", match.group(1)).read_bytes()
        encoded = base64.b64encode(font).decode("ascii")
        return f'src:url(data:font/woff2;base64,{encoded}) format("woff2")'

    css = _FONT_FACE_SRC.sub(inline, katex.joinpath("katex.min.css").read_text(encoding="utf-8"))
    if "url(fonts/" in css:
        raise LectureError("katex.min.css still references an external font")
    return css


def _json_for_script(data: object) -> str:
    """JSON safe inside ``<script>``: no ``</script>``, no ``<!--``, no line separators."""
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    for char, escape in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), (" ", "\\u2028"), (" ", "\\u2029")):
        blob = blob.replace(char, escape)
    return blob


def _load_lecture(lecture_dir: Path) -> Lecture:
    path = lecture_dir / "lecture.json"
    if not path.is_file():
        raise LectureError(f"{path} not found")
    try:
        return Lecture.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError as exc:
        raise LectureError(f"{path} is invalid:\n{exc}") from exc


def _check_widgets(lecture: Lecture, widgets_dir: Path | Traversable) -> dict[str, str]:
    """Validate every viz step against its sidecar; return ``{name: js source}`` in first-use order."""
    used: dict[str, str] = {}
    for index, step in enumerate(lecture.steps):
        if not isinstance(step, VizStep):
            continue
        name = step.widget
        sidecar = widgets_dir.joinpath(f"{name}.json") if _WIDGET_NAME.match(name) else None
        if sidecar is None or not sidecar.is_file():
            raise LectureError(f"step {index}: unknown widget {name!r}")
        try:
            required = json.loads(sidecar.read_text(encoding="utf-8"))["required"]
        except (ValueError, KeyError, TypeError) as exc:
            raise LectureError(f"widget {name!r}: {name}.json is malformed ({exc})") from exc
        missing = [key for key in required if key not in step.params]
        if missing:
            # a gallery written before forge wrote the defaults into it (params {}) is rewritten
            hint = " (a gallery from an older forge: run forge lecture gallery again)" if lecture.slug == GALLERY_SLUG else ""
            raise LectureError(
                f"step {index}: widget {name!r} is missing required params: {', '.join(missing)}{hint}"
            )
        if name not in used:
            source = widgets_dir.joinpath(f"{name}.js")
            if not source.is_file():
                raise LectureError(f"widget {name!r}: {name}.js not found next to {name}.json")
            code = source.read_text(encoding="utf-8")
            for marker in ("</script", "<!--"):
                if marker in code.lower():
                    raise LectureError(f"widget {name!r}: {name}.js contains {marker!r}")
            used[name] = code
    return used


def _render_steps(lecture: Lecture) -> tuple[list[dict], list[str]]:
    """Turn steps into player payloads; all maths goes through one KaTeX call."""
    batch = MathBatch(lecture.lang)
    payload: list[dict] = []

    def text(value: str | None) -> str | None:  # a plain-text field
        return None if value is None else plain(value, lecture.lang)

    for index, step in enumerate(lecture.steps):
        batch.origin = index
        match step:
            case TitleStep():
                payload.append({"type": "title", "title": text(step.title), "subtitle": text(step.subtitle)})
            case TextStep():
                payload.append(
                    {"type": "text", "kind": step.kind, "title": text(step.title), "html": batch.md(step.md)}
                )
            case FormulaStep():
                tex = "".join(f"\\htmlClass{{fw-p{k}}}{{{part}}}" for k, part in enumerate(step.parts))
                payload.append(
                    {
                        "type": "formula",
                        "title": text(step.title),
                        "html": batch.tex(tex, True),
                        "parts": len(step.parts),
                        "caption_html": batch.md(step.caption_md) if step.caption_md else "",
                    }
                )
            case DerivationStep():
                payload.append(
                    {
                        "type": "derivation",
                        "title": text(step.title),
                        "lines": [
                            {
                                "html": batch.tex(line.tex, True),
                                "why_html": batch.md(line.why_md) if line.why_md else "",
                            }
                            for line in step.lines
                        ],
                    }
                )
            case VizStep():
                payload.append(
                    {
                        "type": "viz",
                        "title": text(step.title),
                        "widget": step.widget,
                        "params": step.params,
                        "caption_html": batch.md(step.caption_md) if step.caption_md else "",
                    }
                )
            case TrapStep():
                payload.append({"type": "trap", "html": batch.md(step.md)})
            case ExamStep():
                payload.append(
                    {
                        "type": "exam",
                        "source": text(step.source),
                        "prompt_html": batch.md(step.prompt_md),
                        "steps_html": [batch.md(md) for md in step.steps_md],
                    }
                )
    try:
        batch.render()
    except TexError as exc:
        raise LectureError(f"step {batch.origins[exc.index]}: bad TeX: {exc.message}") from exc
    fragments: list[str] = []
    return [_externalize(step, batch, fragments) for step in payload], fragments


_HTML_KEYS = {"html", "why_html", "caption_html", "prompt_html", "steps_html"}


def _externalize(value, batch: MathBatch, fragments: list[str]):
    """Move every html field out of the JSON into ``fragments``, leaving its index (None if empty).

    The html lands in ``<template>`` elements, so the document holds it verbatim
    instead of as an escaped JSON string.
    """

    def ref(html: str) -> int | None:
        if not html:
            return None
        fragments.append(batch.resolve(html))
        return len(fragments) - 1

    if isinstance(value, list):
        return [_externalize(v, batch, fragments) for v in value]
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in _HTML_KEYS:
                out[key] = [ref(h) for h in item] if isinstance(item, list) else ref(item)
            elif key == "params":  # the lecturer's data for the widget, never html
                out[key] = item
            else:
                out[key] = _externalize(item, batch, fragments)
        return out
    return value


def build_lecture(lecture_dir: Path, widgets_dir: Path | None = None) -> Path:
    """Write ``<lecture_dir>/index.html``: one file, no network, widgets inlined."""
    lecture_dir = Path(lecture_dir)
    lecture = _load_lecture(lecture_dir)
    widget_sources = _check_widgets(lecture, widgets_dir or _assets().joinpath("widgets"))
    steps, fragments = _render_steps(lecture)

    title, source_note = plain(lecture.title, lecture.lang), plain(lecture.source_note, lecture.lang)
    data = {
        "chapter": lecture.chapter,
        "slug": lecture.slug,
        "title": title,
        "lang": lecture.lang,
        "decimal": lecture.decimal,
        "source_note": source_note,
        "steps": steps,
    }
    env = Environment(
        loader=PackageLoader("forge", "templates"), autoescape=True, undefined=StrictUndefined
    )
    html = env.get_template("lecture.html.j2").render(
        lang=lecture.lang,
        title=title,
        source_note=source_note,
        katex_css=_katex_css(),
        lecture_css=_assets().joinpath("lecture.css").read_text(encoding="utf-8"),
        player_js=_assets().joinpath("player.js").read_text(encoding="utf-8"),
        widgets=list(widget_sources.items()),
        data_json=_json_for_script(data),
        fragments=fragments,
    )
    external = _EXTERNAL_REF.search(html)
    if external:
        raise LectureError(
            f"the page would load {external.group(1)!r} from the network; "
            "lectures must be self-contained (remove that link or image)"
        )
    out = lecture_dir / "index.html"
    out.write_text(html, encoding="utf-8")
    return out


# title, subtitle (takes {n}) and source note of the gallery, per language
GALLERY_WORDS = {
    "en": ("Widget gallery", "{n} widgets, default parameters", "Widget gallery"),
    "fr": ("Galerie des widgets", "{n} widgets, paramètres par défaut", "Galerie de développement"),
}


def widget_defaults(widgets_dir: Path) -> dict[str, dict]:
    """``{name: defaults}`` of every widget in ``widgets_dir``, read from its ``.js`` by node."""
    script = _assets().joinpath("widget_defaults.mjs")
    proc = subprocess.run(
        [_node(), str(script), str(widgets_dir)], capture_output=True, text=True, encoding="utf-8"
    )
    if proc.returncode != 0:
        raise LectureError(f"cannot read the widget defaults:\n{proc.stderr.strip()}")
    return json.loads(proc.stdout)


GALLERY_SLUG = "widget-gallery"


def build_gallery(out_dir: Path, widgets_dir: Path | None = None, lang: str = "en") -> Path:
    """Build a lecture showing every widget with its defaults; return ``<out_dir>/index.html``.

    Each step's ``params`` are the widget's defaults (but ``lang`` and ``decimal``, which
    the lecture sets), so ``forge lecture build`` rebuilds the directory as it is.
    """
    out_dir = Path(out_dir)
    widgets = widgets_dir or _assets().joinpath("widgets")
    sidecars = sorted(
        (f for f in widgets.iterdir() if f.name.endswith(".json")), key=lambda f: f.name
    )
    defaults = widget_defaults(Path(str(widgets)))
    title, subtitle, note = GALLERY_WORDS[lang]
    steps: list[dict] = [{"type": "title", "title": title, "subtitle": subtitle.format(n=len(sidecars))}]
    for sidecar in sidecars:
        name = sidecar.name.removesuffix(".json")
        try:
            description = json.loads(sidecar.read_text(encoding="utf-8"))["description"]
        except (ValueError, KeyError, TypeError) as exc:
            raise LectureError(f"widget {name!r}: {sidecar.name} is malformed ({exc})") from exc
        params = {k: v for k, v in defaults.get(name, {}).items() if k not in ("lang", "decimal") and v is not None}
        steps.append(
            {"type": "viz", "title": name, "widget": name, "params": params, "caption_md": description}
        )
    lecture = {
        "chapter": 0,
        "slug": GALLERY_SLUG,
        "title": title,
        "lang": lang,
        "source_note": note,
        "steps": steps,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "lecture.json").write_text(json.dumps(lecture, ensure_ascii=False, indent=1), encoding="utf-8")
    return build_lecture(out_dir, widgets_dir)


def _cmd_lecture_gallery(args: argparse.Namespace) -> int:
    try:
        out = build_gallery(Path(args.outdir), lang=args.lang)
    except (LectureError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(out)
    return 0


def _cmd_lecture_build(args: argparse.Namespace) -> int:
    try:
        out = build_lecture(Path(args.lecture_dir))
    except (LectureError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"built {out}")
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    lecture = sub.add_parser("lecture", help="lecture commands")
    lec_sub = lecture.add_subparsers(dest="lecture_command", metavar="<subcommand>", required=True)
    build = lec_sub.add_parser("build", help="build index.html from lecture.json")
    build.add_argument("lecture_dir", help="directory holding lecture.json")
    build.set_defaults(func=_cmd_lecture_build)
    gallery = lec_sub.add_parser("gallery", help="build a page showing every widget with its defaults")
    gallery.add_argument("outdir", help="directory to write lecture.json and index.html into")
    gallery.add_argument(
        "--lang", choices=sorted(GALLERY_WORDS), default="en", help="page and widget language (default: en)"
    )
    gallery.set_defaults(func=_cmd_lecture_gallery)
    from forge.lecture.check import register_check  # check imports this module

    register_check(lec_sub)
