"""Text templating for exam specs and the LaTeX template.

Spec text is LaTeX, so Jinja uses ``<< >>``, ``<% %>`` and ``<# #>`` delimiters
to avoid clashing with braces and percent signs. Undefined names raise.
"""

from __future__ import annotations

import math
import re

import jinja2

_TEX_ESCAPES = {
    "\\": r"\textbackslash{}",
    "%": r"\%",
    "_": r"\_",
    "&": r"\&",
    "#": r"\#",
    "$": r"\$",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_TEX_SPECIAL = re.compile("[" + re.escape("".join(_TEX_ESCAPES)) + "]")
_NEG_ZERO = re.compile(r"^-(0(\.0+)?)$")


def _finite(x: object) -> float:
    """``float(x)``, refusing nan and infinities: they must never reach an exam."""
    f = float(x)  # type: ignore[arg-type]
    if not math.isfinite(f):
        raise ValueError(f"non-finite value {f!r} cannot be printed")
    return f


def num(x: object, d: int = 2) -> str:
    """Fixed ``d`` decimals, ASCII minus, and never ``-0.00``."""
    s = f"{_finite(x):.{d}f}"
    return _NEG_ZERO.sub(r"\1", s)


def int_(x: object) -> str:
    return str(int(round(_finite(x))))


def tex(x: object) -> str:
    """Escape LaTeX special characters in a plain string coming from data.

    A single pass, so the backslash replacement is never re-escaped.
    """
    return _TEX_SPECIAL.sub(lambda m: _TEX_ESCAPES[m.group()], str(x))


def make_env(loader: jinja2.BaseLoader | None = None) -> jinja2.Environment:
    env = jinja2.Environment(
        loader=loader,
        variable_start_string="<<",
        variable_end_string=">>",
        block_start_string="<%",
        block_end_string="%>",
        comment_start_string="<#",
        comment_end_string="#>",
        undefined=jinja2.StrictUndefined,
        autoescape=False,
        keep_trailing_newline=True,
    )
    env.filters["num"] = num
    env.filters["int"] = int_
    env.filters["tex"] = tex
    return env


def render_text(s: str, v: dict[str, object]) -> str:
    """Render the placeholders of ``s`` against the exam values ``v``."""
    return make_env().from_string(s).render(v=v)
