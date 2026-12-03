"""The look of forge videos: a near-black background, LaTeX text, colours by role.

A colour stands for one kind of object across a course's videos: the role table
``ROLES`` maps ``data``, ``param``, ``model``, ``error``, ``class0``, ``class1``,
``highlight`` and ``muted`` to a colour. A course overrides or adds roles in
``video_style.yaml`` next to its video projects (``videos/video_style.yaml`` for
``videos/NN-slug``)::

    roles:
      data: BLUE_D          # a manim colour name
      class2: "#49A88F"     # or a hex colour

``apply_style()`` sets the background, the LaTeX template and the role table.
``Lesson`` calls it, so a scene file need not. Read ``ROLES[...]`` when a
mobject is built, not in a default argument: the course file is merged in place
when the scene starts.

    eq = tex(r"\\hat\\theta = \\bar x", roles={r"\\hat\\theta": "param", r"\\bar x": "data"})
    dots = VGroup(*(Dot(p, color=ROLES["data"]) for p in points))
    label = text("Moyenne empirique", SMALL)
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from manim import (
    BLUE, GREEN, GREY, MAROON, PURPLE, RED, TEAL, YELLOW,
    ManimColor, MathTex, Table, Tex, TexTemplate, config,
)
from manim.utils.color import manim_colors
from pydantic import BaseModel, ConfigDict, field_validator

__all__ = [
    "BG", "BLUE", "BODY", "GREEN", "GREY", "MAROON", "PURPLE", "RED", "ROLES",
    "ROLES_DEFAULT", "SMALL", "TEAL", "YELLOW", "apply_style", "isolate",
    "load_roles", "tex", "text",
]

# A very dark neutral grey rather than manim's pure black: anti-aliased glyph
# edges against #000 read harsh and the frame looks like a void; a neutral
# grey keeps the hues true. Light enough to be seen as a surface, dark enough
# that every role colour keeps a contrast ratio of at least 4.5:1 against it.
BG = "#161616"

# Font sizes (manim's default is 48). Never go below SMALL: at 720p smaller
# text blurs.
BODY = 36
SMALL = 28

# One colour per role, from manim's 3Blue1Brown palette. The seven roles that
# carry a hue take seven different hue families; shades are picked so that
# every pair stays apart in lightness as well as hue. Under a simulation of
# full deuteranopia and protanopia (Machado et al. 2009) the six content roles
# stay at least 10 CIEDE2000 units apart, every role at least 8.9; on BG every
# role has a contrast ratio of 4.6:1 or more.
ROLES_DEFAULT: dict[str, str] = {
    "data": manim_colors.BLUE_C.to_hex(),       # observations: points, bars, samples
    "param": manim_colors.MAROON_B.to_hex(),    # parameters and their values: theta, a, b
    "model": manim_colors.TEAL_A.to_hex(),      # fitted curves, densities, decision rules
    "error": manim_colors.RED_C.to_hex(),       # residuals, error areas, misclassified
    "class0": manim_colors.PURPLE_C.to_hex(),   # first group / class
    "class1": manim_colors.GREEN_B.to_hex(),    # second group / class
    "highlight": manim_colors.YELLOW_C.to_hex(),  # what the narration points at now
    "muted": manim_colors.GREY_C.to_hex(),      # context: axes notes, earlier steps
}
ROLES: dict[str, str] = dict(ROLES_DEFAULT)

# T1 + lmodern: accented letters are real glyphs, and text-mode < > print as
# < > (the default OT1 encoding prints them as ¡ ¿).
_PREAMBLE = "\\usepackage[T1]{fontenc}\n\\usepackage{lmodern}"

_HEX = re.compile(r"#[0-9A-Fa-f]{6}")


class _CourseStyle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roles: dict[str, str] = {}

    @field_validator("roles")
    @classmethod
    def _colours(cls, roles: dict[str, str]) -> dict[str, str]:
        return {role: _hex(value) for role, value in roles.items()}


def _hex(value: str) -> str:
    if _HEX.fullmatch(value):
        return value.upper()
    colour = getattr(manim_colors, value, None)
    if isinstance(colour, ManimColor):
        return colour.to_hex()
    raise ValueError(f"{value!r} is neither #RRGGBB nor a manim colour name such as BLUE_D")


def load_roles(project: Path) -> dict[str, str]:
    """The default roles, merged with ``<project>/../video_style.yaml`` when present."""
    path = project.resolve().parent / "video_style.yaml"
    roles = dict(ROLES_DEFAULT)
    if path.exists():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        try:
            roles.update(_CourseStyle.model_validate(data).roles)
        except ValueError as e:  # pydantic's ValidationError; name the file
            raise ValueError(f"{path}: {e}") from e
    return roles


def apply_style() -> None:
    """Background, LaTeX template, LaTeX table entries and the course's role colours.

    Idempotent. Uses the working directory as the video project, as the
    pipeline runs manim there.
    """
    config.background_color = BG
    template = TexTemplate()
    template.add_to_preamble(_PREAMBLE)
    config.tex_template = template
    # Table entries default to Pango text; set_default() alone resets, so
    # repeated calls do not stack.
    Table.set_default()
    Table.set_default(element_to_mobject=Tex)
    roles = load_roles(Path.cwd())
    ROLES.clear()
    ROLES.update(roles)


def _inside_control_word(tex: str, start: int, end: int) -> bool:
    """Whether ``tex[start:end]`` cuts through a control word such as ``\\exp``."""
    if tex[start].isalpha() and re.search(r"\\[A-Za-z]*\Z", tex[:start]):
        return True
    return (
        end < len(tex) and tex[end].isalpha()
        and re.search(r"\\[A-Za-z]+\Z", tex[start:end]) is not None
    )


def _trim(fragment: str) -> str:
    out = fragment.strip()
    # Keep the space of a control space ("\ ") at the end.
    if out.endswith("\\") and len(out) < len(fragment.lstrip()):
        out += " "
    return out


def isolate(tex: str, substrings: list[str]) -> list[str]:
    """Split ``tex`` so that each occurrence of a substring is its own fragment.

    The longest substring wins at a position; a match inside a control word
    (``x`` in ``\\exp``) is skipped. Fragments are trimmed and empty ones
    dropped, so ``"a = b"`` and ``"a", "=", "b"`` give the same parts.
    """
    ordered = sorted(set(substrings), key=len, reverse=True)
    fragments: list[str] = []
    start = pos = 0
    while pos < len(tex):
        hit = next(
            (s for s in ordered
             if s and tex.startswith(s, pos)
             and not _inside_control_word(tex, pos, pos + len(s))),
            None,
        )
        if hit is None:
            pos += 1
            continue
        fragments += [tex[start:pos], hit]
        start = pos = pos + len(hit)
    fragments.append(tex[start:])
    return [f for f in map(_trim, fragments) if f]


def tex(*parts: str, roles: dict[str, str] | None = None, **kwargs) -> MathTex:
    """A formula whose ``roles`` substrings are coloured by role and matchable.

    ``roles`` maps a TeX substring to a role name of ``ROLES``. Each substring
    becomes a part of its own, so ``TransformMatchingTex`` carries it from one
    formula to the next::

        tex(r"\\hat\\theta", "=", r"\\bar x", roles={r"\\hat\\theta": "param", r"\\bar x": "data"})

    The parts are isolated here rather than by manim's ``tex_to_color_map``,
    which would also cut a substring out of a control word (``x`` in ``\\exp``).
    """
    roles = roles or {}
    unknown = sorted(set(roles.values()) - set(ROLES))
    if unknown:
        raise KeyError(f"unknown role {', '.join(unknown)}: roles are {', '.join(ROLES)}")
    fragments = [f for part in parts for f in isolate(part, list(roles))]
    absent = [s for s in roles if s not in fragments]
    if absent:
        raise ValueError(f"{', '.join(absent)} not found in {' '.join(parts)!r}")
    formula = MathTex(*fragments, **kwargs)
    formula.tex_to_color_map = {s: ROLES[role] for s, role in roles.items()}
    # Colour the parts themselves (manim's set_color_by_tex colours only their
    # glyphs), so that formula[i].get_color() tells the role colour.
    for part in formula.submobjects:
        if part.tex_string in formula.tex_to_color_map:
            part.set_color(formula.tex_to_color_map[part.tex_string])
    return formula


def text(s: str, size: float = BODY, **kwargs) -> Tex:
    """A line of text set by LaTeX, in the font of the formulas."""
    return Tex(s, font_size=size, **kwargs)
