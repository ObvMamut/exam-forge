"""The look of forge videos: a near-black background, LaTeX text, colours by role.

A colour stands for one kind of object across a course's videos: the role table
``ROLES`` maps ``data``, ``param``, ``model``, ``error``, ``class0``, ``class1``,
``highlight`` and ``muted`` to a colour. A course overrides or adds roles in
``video_style.yaml`` next to its video projects (``videos/video_style.yaml`` for
``videos/NN-slug``)::

    roles:
      data: BLUE_D          # a manim colour name
      class2: "#49A88F"     # or a hex colour
    decimal: ","            # the decimal separator: "." (the default) or ","

``apply_style()`` sets the background, the LaTeX template, the role table and
the decimal separator ``DECIMAL``; ``tex``, ``text`` and ``table`` build
formulas, text and tables in LaTeX, ``number`` a number that can change and
``fmt`` the TeX of a fixed one, both with the course's separator. ``Lesson``
calls it, so a scene file need not. Read ``ROLES[...]`` (and ``DECIMAL``) when
a mobject is built, not in a default argument: the course file is merged in
place when the scene starts.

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
    Animation, AnimationGroup, DecimalNumber, FadeIn, FadeOut, FadeTransform, ManimColor,
    MathTex, Table, Tex, TexTemplate, Transform, TransformMatchingTex, VGroup, config,
)
from manim.utils.color import manim_colors
from pydantic import BaseModel, ConfigDict, field_validator

__all__ = [
    "BG", "BLUE", "BODY", "DECIMAL", "GREEN", "GREY", "MAROON", "PURPLE", "RED", "ROLES",
    "ROLES_DEFAULT", "SMALL", "TEAL", "YELLOW", "apply_style", "fmt", "isolate",
    "load_roles", "number", "table", "tex", "text",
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

# The decimal separator of every number the kit prints: "." or "," (the course's
# ``decimal``, set by ``apply_style``). With "," numbers have no thousands separator.
DECIMAL = "."

# T1 + lmodern: accented letters are real glyphs, and text-mode < > print as
# < > (the default OT1 encoding prints them as ¡ ¿).
_PREAMBLE = "\\usepackage[T1]{fontenc}\n\\usepackage{lmodern}"

_HEX = re.compile(r"#[0-9A-Fa-f]{6}")


class _CourseStyle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roles: dict[str, str] = {}
    decimal: str = "."

    @field_validator("roles")
    @classmethod
    def _colours(cls, roles: dict[str, str]) -> dict[str, str]:
        return {role: _hex(value) for role, value in roles.items()}

    @field_validator("decimal")
    @classmethod
    def _separator(cls, decimal: str) -> str:
        if decimal not in (".", ","):
            raise ValueError(f'decimal is "." or ",", not {decimal!r}')
        return decimal


def _hex(value: str) -> str:
    if _HEX.fullmatch(value):
        return value.upper()
    colour = getattr(manim_colors, value, None)
    if isinstance(colour, ManimColor):
        return colour.to_hex()
    raise ValueError(f"{value!r} is neither #RRGGBB nor a manim colour name such as BLUE_D")


def _course_style(project: Path) -> _CourseStyle:
    """``<project>/../video_style.yaml``, or the defaults when there is none."""
    path = project.resolve().parent / "video_style.yaml"
    if not path.exists():
        return _CourseStyle()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    try:
        return _CourseStyle.model_validate(data)
    except ValueError as e:  # pydantic's ValidationError; name the file
        raise ValueError(f"{path}: {e}") from e


def load_roles(project: Path) -> dict[str, str]:
    """The default roles, merged with ``<project>/../video_style.yaml`` when present."""
    return {**ROLES_DEFAULT, **_course_style(project).roles}


def apply_style() -> None:
    """Background, LaTeX template, the course's role colours and decimal separator.

    Idempotent. Uses the working directory as the video project, as the
    pipeline runs manim there. manim's own ``Table`` keeps its Pango cells
    (old scenes put ``%`` or ``_`` in them); ``table()`` builds LaTeX ones.
    """
    global DECIMAL
    config.background_color = BG
    template = TexTemplate()
    template.add_to_preamble(_PREAMBLE)
    config.tex_template = template
    course = _course_style(Path.cwd())
    ROLES.clear()
    ROLES.update({**ROLES_DEFAULT, **course.roles})
    DECIMAL = course.decimal


def fmt(value: float, places: int) -> str:
    """``value`` rounded to ``places`` decimals, as TeX with the separator ``DECIMAL``:
    ``1.42``, or ``1{,}42`` (the braces keep TeX from spacing a comma as punctuation).
    No thousands separator."""
    out = f"{value:.{places}f}"
    if out.startswith("-") and float(out) == 0:
        out = out[1:]  # not "-0.00"
    return out.replace(".", "{,}") if DECIMAL == "," else out


class _Number(DecimalNumber):
    """A ``DecimalNumber`` whose decimal separator is ``separator``."""

    def __init__(self, *args, separator: str = ".", **kwargs):
        self.separator = separator  # before DecimalNumber draws the digits
        super().__init__(*args, **kwargs)

    def _get_num_string(self, number: float) -> str:
        out = super()._get_num_string(number)
        return out.replace(".", ",") if self.separator == "," else out


def _digit_bottom(n: DecimalNumber) -> float:
    """The bottom of ``n``'s first digit: the line to align numbers on, since a decimal
    comma hangs below the digits."""
    digit = next((m for m in n.submobjects if getattr(m, "tex_string", "")[:1].isdigit()), n)
    return float(digit.get_bottom()[1])


def number(value: float, places: int = 2, **kwargs) -> DecimalNumber:
    """A ``DecimalNumber`` of ``value`` with ``places`` decimals and the separator
    ``DECIMAL`` (read now), for a number that changes: ``set_value`` and updaters work
    as on any ``DecimalNumber``. Other keywords go to ``DecimalNumber``. No thousands
    separator, as ``fmt``."""
    kwargs["group_with_commas"] = False
    return _Number(value, num_decimal_places=places, separator=DECIMAL, **kwargs)


# Control words that take the next token or group as their one argument:
# a role substring right after one stays with it (``\bar x``), or LaTeX would
# get the part boundary as the argument.
_ONE_ARGUMENT = frozenset("""
    hat widehat check widecheck tilde widetilde acute grave dot ddot dddot ddddot
    breve bar vec mathring overline underline overrightarrow overleftarrow
    overleftrightarrow underrightarrow underleftarrow underleftrightarrow
    overbrace underbrace boldsymbol bm pmb mathbf mathrm mathit mathsf mathtt
    mathcal mathbb mathfrak mathscr mathnormal operatorname text textrm textbf
    textit textsf texttt textnormal mbox sqrt cancel bcancel xcancel boxed
""".split())
# Control words with two arguments: an unbraced argument cannot be cut out, so
# such an occurrence is not isolated.
_TWO_ARGUMENTS = frozenset(
    "frac dfrac tfrac cfrac binom dbinom tbinom overset underset stackrel".split()
)
_WORD_BEFORE = re.compile(r"\\([A-Za-z]+)\s*\Z")
_WORD_BRACE_BEFORE = re.compile(r"\\([A-Za-z]+)\s*\{\s*\Z")
_BRACE_AFTER = re.compile(r"\s*\}")


def _after_first_argument(tex: str) -> bool:
    """Whether ``tex`` ends with a two-argument control word and its first argument, so
    that what follows is the second argument: ``\\frac x``, ``\\frac{a}``, ``\\binom\\alpha``."""
    head = tex.rstrip()
    if head.endswith("}"):  # a braced argument: back to its opening brace
        depth = 0
        for i in range(len(head) - 1, -1, -1):
            depth += {"}": 1, "{": -1}.get(head[i], 0)
            if depth == 0:
                head = head[:i]
                break
        else:
            return False
    elif word := re.search(r"\\[A-Za-z]+\Z", head):
        head = head[:word.start()]
    else:
        head = head[:-1]
    word = _WORD_BEFORE.search(head)
    return word is not None and word[1] in _TWO_ARGUMENTS


def _inside_control_word(tex: str, start: int, end: int) -> bool:
    """Whether ``tex[start:end]`` cuts through a control word such as ``\\exp``."""
    if tex[start].isalpha() and re.search(r"\\[A-Za-z]*\Z", tex[:start]):
        return True
    return (
        end < len(tex) and tex[end].isalpha()
        and re.search(r"\\[A-Za-z]+\Z", tex[start:end]) is not None
    )


# A number key ("1", "0.393", "2{,}5"): it matches whole numbers only.
_NUMBER = re.compile(r"\d+(?:(?:\.|\{,\})\d+)?")
_DIGIT_BEFORE = re.compile(r"(?:\d|\d\.|\d\{,\})\Z")
_DIGIT_AFTER = re.compile(r"\d|\.\d|\{,\}\d")


def _script_groups(tex: str) -> list[tuple[int, int]]:
    """The braces of each braced subscript or superscript: ``_{...}``, ``^{...}``."""
    groups, stack = [], []
    for i, c in enumerate(tex):
        if c in "{}" and i and tex[i - 1] == "\\":
            continue  # \{ and \}
        if c == "{":
            stack.append((i, tex[:i].rstrip().endswith(("_", "^"))))
        elif c == "}" and stack:
            start, script = stack.pop()
            if script:
                groups.append((start, i))
    return groups


def _inside_a_number(tex: str, start: int, end: int, groups: list[tuple[int, int]]) -> bool:
    """Whether the number ``tex[start:end]`` is part of a longer number (1 of 11, 0.1,
    1.5) or an index in a subscript it is not the whole of (1 of ``f_{X\\mid Y=1}``)."""
    if _DIGIT_BEFORE.search(tex, 0, start) or _DIGIT_AFTER.match(tex, end):
        return True
    inner = [(a, b) for a, b in groups if a < start and end <= b]
    if inner:
        a, b = max(inner)  # the innermost: it opens last
        return tex[a + 1:b].strip() != tex[start:end]
    return False


def _trim(fragment: str) -> str:
    out = fragment.strip()
    # Keep the space of a control space ("\ ") at the end.
    if out.endswith("\\") and len(out) < len(fragment.lstrip()):
        out += " "
    return out


def _split(tex: str, substrings: list[str]) -> tuple[list[tuple[str, str | None]], set[str]]:
    """Fragments of ``tex``, each with the substring it isolates (or None).

    Also returns the substrings seen only where they cannot be isolated: as a
    subscript or superscript, as an unbraced argument of ``\\frac``, or inside
    the span of a longer substring (``\\sigma_1`` in ``\\widehat\\sigma_1^2``).
    """
    ordered = sorted({s for s in substrings if s}, key=len, reverse=True)
    groups = _script_groups(tex)
    out: list[tuple[str, str | None]] = []
    kept: set[str] = set()
    start = pos = 0
    while pos < len(tex):
        hit = next(
            (s for s in ordered
             if tex.startswith(s, pos) and not _inside_control_word(tex, pos, pos + len(s))
             and not (_NUMBER.fullmatch(s) and _inside_a_number(tex, pos, pos + len(s), groups))),
            None,
        )
        if hit is None:
            pos += 1
            continue
        # The span is the longest key's: a shorter key inside it is not cut out of it.
        kept |= {s for s in ordered if len(s) < len(hit) and s in hit}
        begin, end = pos, pos + len(hit)
        word = _WORD_BEFORE.search(tex, start, begin)
        before = tex[:begin].rstrip()
        if (
            tex[start:begin].rstrip().endswith(("_", "^"))
            or (word and word[1] in _TWO_ARGUMENTS)
            or (not before.endswith("{") and _after_first_argument(before))
        ):
            kept.add(hit)  # stays inside its neighbour part
            pos = end
            continue
        # Take in the accents that apply to it: \hat\theta, \hat{\theta}, \hat\bar x.
        while True:
            if (word := _WORD_BEFORE.search(tex, start, begin)) and word[1] in _ONE_ARGUMENT:
                begin = word.start()
            elif (
                (word := _WORD_BRACE_BEFORE.search(tex, start, begin)) and word[1] in _ONE_ARGUMENT
                and (close := _BRACE_AFTER.match(tex, end))
            ):
                begin, end = word.start(), close.end()
            else:
                break
        out += [(tex[start:begin], None), (tex[begin:end], hit)]
        start = pos = end
    out.append((tex[start:], None))
    return [(f, s) for f, s in ((_trim(f), s) for f, s in out) if f], kept


def isolate(tex: str, substrings: list[str]) -> list[str]:
    """Split ``tex`` so that each occurrence of a substring is its own fragment.

    The longest substring wins at a position, and a shorter one is not looked
    for inside its span. A match inside a control word (``x`` in ``\\exp``) is
    skipped, and so is a number inside another number (``1`` in ``11``, ``0.1``)
    or inside a subscript it is not the whole of (``1`` in ``f_{X\\mid Y=1}``). An accent or font command right before a
    match goes with it (``\\bar x``, ``\\hat{\\theta}``), since LaTeX needs its
    argument in the same part. A match right after ``_`` or ``^``, or as an
    unbraced argument of ``\\frac`` (first or second), stays in its neighbour
    fragment.
    Fragments are trimmed and empty ones dropped, so ``"a = b"`` and
    ``"a", "=", "b"`` give the same parts.
    """
    return [f for f, _ in _split(tex, substrings)[0]]


def tex(*parts: str, roles: dict[str, str] | None = None, **kwargs) -> MathTex:
    """A formula whose ``roles`` substrings are coloured by role and matchable.

    ``roles`` maps a TeX substring to a role name of ``ROLES``. Each occurrence
    becomes a part of its own, with any accent on it (see ``isolate``), so
    ``TransformMatchingTex`` carries it from one formula to the next::

        tex(r"\\hat\\theta", "=", r"\\bar x", roles={r"\\hat\\theta": "param", r"\\bar x": "data"})

    ``formula.tex_to_color_map`` maps each coloured part's TeX to its colour.
    The parts are isolated here rather than by manim's ``tex_to_color_map``,
    which would also cut a substring out of a control word (``x`` in ``\\exp``).
    """
    roles = roles or {}
    unknown = sorted(set(roles.values()) - set(ROLES))
    if unknown:
        raise KeyError(f"unknown role {', '.join(unknown)}: roles are {', '.join(ROLES)}")
    fragments: list[str] = []
    colours: dict[str, str] = {}
    found: set[str] = set()
    for part in parts:
        split, kept = _split(part, list(roles))
        found |= kept
        for fragment, sub in split:
            fragments.append(fragment)
            if sub is not None:
                colours[fragment] = ROLES[roles[sub]]
                found.add(sub)
    absent = [s for s in roles if s not in found]
    if absent:
        formula = " ".join(parts)
        raise ValueError("; ".join(
            f"role key {s!r} does not occur in {formula!r} as a whole: "
            + ("only inside another number or a subscript"
               if _NUMBER.fullmatch(s) and s in formula
               else "only inside a control word" if s in formula else "not at all")
            for s in absent))
    formula = MathTex(*fragments, **kwargs)
    formula.tex_to_color_map = colours
    # Colour the parts themselves (manim's set_color_by_tex colours only their
    # glyphs), so that formula[i].get_color() tells the role colour.
    for part in formula.submobjects:
        if part.tex_string in colours:
            part.set_color(colours[part.tex_string])
    return formula


def morph(source: MathTex, target: MathTex, *, key_map: dict[str, str] | None = None,
          transform_mismatches: bool = False, **kwargs) -> Animation:
    """The step from one formula to the next: ``TransformMatchingTex`` with what works on
    ``tex`` formulas, coloured and in several parts.

    A part with the same TeX in both formulas flies to its place (write each piece
    that survives as its own part, same TeX and ``roles``). ``key_map``
    (``{TeX of a part of source: TeX of a part of target}``) turns one part into
    another: the two cross-fade as they move, whatever their glyphs (manim
    0.22.1's ``TransformMatchingTex(key_map=...)`` fails when their numbers of
    glyphs differ). A part that goes fades out where it is, one that comes fades
    in where it goes (``TransformMatchingTex`` slides the parts that go toward
    those that come, or toward the frame's centre when none come);
    ``transform_mismatches=True`` turns the ones into the others instead. Other
    keyword arguments (``run_time``...) go to each piece's animation. At the end
    ``target`` is on screen in place of ``source``, which is left as it was::

        self.play(morph(line0, line1, key_map={"x_i": r"\\bar x"}), run_time=1.5)
    """
    return _Morph(source, target, dict(key_map or {}), transform_mismatches, **kwargs)


class _Morph(AnimationGroup):
    """``morph``'s animation: one per kind of piece, as ``TransformMatchingTex`` builds
    them, but a ``FadeTransform`` of whole parts for ``key_map``."""

    def __init__(self, source: MathTex, target: MathTex, key_map: dict[str, str],
                 transform_mismatches: bool, **kwargs):
        src, dst = _parts_by_tex(source), _parts_by_tex(target)
        for name, keys, parts in (("source", key_map, src), ("target", key_map.values(), dst)):
            unknown = [k for k in keys if k not in parts]
            if unknown:
                raise KeyError(f"key_map: {', '.join(map(repr, unknown))} is not a part of the "
                               f"{name} formula, whose parts are {', '.join(map(repr, parts))}")
        mapped = [(src.pop(a), dst.pop(b)) for a, b in key_map.items()]
        shared = [k for k in src if k in dst]
        gone = VGroup(*(p for k, p in src.items() if k not in dst))
        new = VGroup(*(p for k, p in dst.items() if k not in src))
        animations: list[Animation] = []
        if shared:
            animations.append(Transform(VGroup(*(src[k] for k in shared)),
                                        VGroup(*(dst[k] for k in shared)), **kwargs))
        animations += [FadeTransform(a, b, **kwargs) for a, b in mapped]
        self._added = []
        if transform_mismatches and len(gone) and len(new):
            animations.append(Transform(gone, new, **kwargs))
        else:
            if len(gone):
                animations.append(FadeOut(gone, **kwargs))
            if len(new):
                self._added.append(arriving := new.copy())
                animations.append(FadeIn(arriving, **kwargs))
        super().__init__(*animations)
        self._source, self._target = source, target

    def clean_up_from_scene(self, scene) -> None:
        # As TransformMatchingTex: the source formula back as it was, the target in its place.
        for animation in self.animations:
            animation.interpolate(0)
        scene.remove(self.mobject, self._source, *self._added)
        scene.add(self._target)


def _parts_by_tex(formula: MathTex) -> dict[str, VGroup]:
    """The parts of ``formula`` by TeX string, as ``TransformMatchingTex`` matches them."""
    found: dict[str, VGroup] = {}
    for part in TransformMatchingTex.get_mobject_parts(formula):
        found.setdefault(TransformMatchingTex.get_mobject_key(part), VGroup()).add(part)
    return found


def text(s: str, size: float = BODY, **kwargs) -> Tex:
    """A line of text set by LaTeX, in the font of the formulas."""
    return Tex(s, font_size=size, **kwargs)


def table(rows: list[list], **kwargs) -> Table:
    """A manim ``Table`` whose cells and string labels are LaTeX text (``text()``).

    ``row_labels``/``col_labels`` given as strings are set the same way;
    other ``Table`` keywords pass through (``element_to_mobject_config`` goes
    to ``text``, e.g. ``{"size": SMALL}``).
    """
    for key in ("row_labels", "col_labels"):
        if kwargs.get(key) is not None:
            kwargs[key] = [text(x) if isinstance(x, str) else x for x in kwargs[key]]
    return Table(rows, element_to_mobject=text, **kwargs)
