"""Server-side KaTeX through node, and markdown with math rendered by it."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from importlib import resources

from markdown_it import MarkdownIt
from mdit_py_plugins.dollarmath import dollarmath_plugin

from forge.lecture.typography import typography_plugin


class TexError(ValueError):
    """KaTeX rejected item ``index`` of a ``render_tex`` batch."""

    def __init__(self, index: int, message: str) -> None:
        super().__init__(f"item {index}: {message}")
        self.index = index
        self.message = message


def _node() -> str:
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("node is required to render maths (install Node.js)")
    return node


def render_tex(items: list[tuple[str, bool]]) -> list[str]:
    """Render ``(tex, display)`` items with one node call; raise ``TexError`` on the first bad one."""
    if not items:
        return []
    script = resources.files("forge").joinpath("assets", "katex_render.mjs")
    payload = json.dumps([{"tex": tex, "display": display} for tex, display in items])
    proc = subprocess.run(
        [_node(), str(script)], input=payload, capture_output=True, text=True, encoding="utf-8"
    )
    if proc.returncode != 0:
        raise RuntimeError(f"katex_render.mjs failed: {proc.stderr.strip()}")
    out = json.loads(proc.stdout)
    if "error" in out:
        raise TexError(out["error"]["index"], out["error"]["message"])
    return out["results"]


_PLACEHOLDER = re.compile("(\\d+)")


class MathBatch:
    """Collects maths while markdown is rendered, so one node call serves a whole lecture.

    ``md``/``tex`` return html holding placeholders; ``render`` renders everything
    collected; ``resolve`` swaps the placeholders for KaTeX html.
    """

    def __init__(self, lang: str | None = None) -> None:
        self.items: list[tuple[str, bool]] = []
        self.origins: list[object] = []
        self.origin: object = None
        self._rendered: list[str] | None = None
        self._md = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
        self._md.disable("image")
        dollarmath_plugin(self._md, allow_labels=False, renderer=self._math)
        typography_plugin(self._md, lang)

    def _math(self, tex: str, opts: dict) -> str:
        return self.tex(tex, bool(opts.get("display_mode")))

    def tex(self, tex: str, display: bool) -> str:
        self.items.append((tex, display))
        self.origins.append(self.origin)
        self._rendered = None
        return f"{len(self.items) - 1}"

    def md(self, text: str) -> str:
        return self._md.render(text)

    def render(self) -> None:
        self._rendered = render_tex(self.items)

    def resolve(self, html: str) -> str:
        if self._rendered is None:
            raise RuntimeError("MathBatch.render() must run before resolve()")
        rendered = self._rendered
        return _PLACEHOLDER.sub(lambda m: rendered[int(m.group(1))], html)


def md_to_html(md: str, lang: str | None = None) -> str:
    """Markdown to html; ``$..$`` and ``$$..$$`` become server-rendered KaTeX."""
    batch = MathBatch(lang)
    html = batch.md(md)
    batch.render()
    return batch.resolve(html)
