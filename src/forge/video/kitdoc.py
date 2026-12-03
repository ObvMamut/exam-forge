"""``forge video kit [name]``: the kit's blocks, read from their own code.

With no name, every public block of every ``forge.video.kit`` module; with a module
name (``regression``), that module's blocks; for each, the constructor signature, the
first paragraph of its docstring, its public trackers, its parts (public mobject
attributes, with their other names, their class, whether they are a coordinate system
with ``c2p``, and the roles the code colours them with), properties and methods. With a
block name (``FitLine``), that block's whole docstring and each method's first docstring
line. The skill points authors here rather than copying the kit's API.

Importing a kit module imports manim, so this module imports them only when asked.
"""

from __future__ import annotations

import argparse
import ast
import importlib
import inspect
import pkgutil
import sys
import textwrap
from types import ModuleType

import forge.video.kit as kit_package  # its __init__ imports nothing
from forge.video.setup import _VIDEO_EXTRA

KIT = "forge.video.kit"


class _Code(str):
    """Text shown as is in a signature: inspect prints an annotation or a default
    through ``repr``, which would quote a postponed annotation."""

    def __repr__(self) -> str:
        return str(self)


def kit_modules() -> list[str]:
    """Names of the kit's modules, without importing them."""
    return sorted(m.name for m in pkgutil.iter_modules(kit_package.__path__)
                  if not m.name.startswith("_"))


def _import(module: str) -> ModuleType | None:
    """The kit module, or None after saying how to install manim when it is missing."""
    try:
        return importlib.import_module(f"{KIT}.{module}")
    except ModuleNotFoundError as e:
        if e.name != "manim" and not (e.name or "").startswith("manim."):
            raise
        print(f"forge video kit needs manim, from the `video` extra: {_VIDEO_EXTRA}",
              file=sys.stderr)
        return None


def blocks(module: ModuleType) -> list[type]:
    """The module's public mobject classes, in source order."""
    from manim import Mobject

    found = [
        obj for name, obj in vars(module).items()
        if inspect.isclass(obj) and obj.__module__ == module.__name__
        and not name.startswith("_") and issubclass(obj, Mobject)
    ]
    return sorted(found, key=lambda cls: inspect.getsourcelines(cls)[1])


def _shown(value: object) -> object:
    if isinstance(value, str) and "\\" in value and "'" not in value:
        return _Code(f"r'{value}'")
    return value


def _parameters(func, annotations: bool = True) -> list[str]:
    """The parameters of a method or constructor as written, without ``self``; a bare
    ``*`` before the first keyword-only one."""
    out = []
    params = list(inspect.signature(func).parameters.values())[1:]
    for i, p in enumerate(params):
        if p.kind is p.KEYWORD_ONLY and (i == 0 or params[i - 1].kind is p.POSITIONAL_OR_KEYWORD):
            out.append("*")
        shown = p.replace(
            annotation=(
                p.empty if not annotations or p.annotation is p.empty else _Code(str(p.annotation))
            ),
            default=p.default if p.default is p.empty else _shown(p.default),
        )
        out.append(str(shown))
    return out


def signature(func, name: str, annotations: bool = True) -> str:
    """``name(params)`` for a method or constructor, without ``self`` and the return type."""
    return f"{name}({', '.join(_parameters(func, annotations))})"


def _wrapped(head: str, items: list[str], close: str = "", width: int = 96) -> str:
    """``head`` then ``items`` joined by commas, broken between items only."""
    lines, line = [], head
    for i, item in enumerate(items):
        piece = item + (", " if i < len(items) - 1 else close)
        if len(line) + len(piece.rstrip()) > width and line.strip() != head.strip():
            lines.append(line.rstrip())
            line = " " * len(head)
        line += piece
    return "\n".join([*lines, line.rstrip()])


def _constructor(cls: type) -> str:
    return _wrapped(f"  {cls.__name__}(", _parameters(cls.__init__), close=")")


def trackers(cls: type) -> list[str]:
    """Public attributes the class sets to a ``ValueTracker``, in the order set.

    Read from the source: ``self.a = ValueTracker(...)``, ``self.lo, self.hi =
    ValueTracker(a), ValueTracker(b)``, ``self.lo, self.hi = (ValueTracker(v) for
    ...)`` and an alias of one of them, ``self.t = self.hi``.
    """
    tree = ast.parse(textwrap.dedent(inspect.getsource(cls)))
    found: list[str] = []
    aliases: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        makes_tracker = any(
            isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "ValueTracker"
            for n in ast.walk(node.value)
        )
        for target in node.targets:
            for t in target.elts if isinstance(target, ast.Tuple) else [target]:
                if not (isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name)
                        and t.value.id == "self" and not t.attr.startswith("_")):
                    continue
                if makes_tracker:
                    found.append(t.attr)
                elif (isinstance(node.value, ast.Attribute)
                      and isinstance(node.value.value, ast.Name) and node.value.value.id == "self"):
                    aliases.append((t.attr, node.value.attr))
    found += [name for name, of in aliases if of in found]
    return list(dict.fromkeys(found))


def _roles_in(node: ast.AST, names: dict[str, list[str]], funcs: dict[str, ast.AST],
              seen: frozenset[str] = frozenset()) -> list[str]:
    """The roles ``node`` colours with: each ``ROLES["r"]`` in it, each local name set from
    one, and those of each local function it names (a function given to
    ``always_redraw``)."""
    found: list[str] = []
    for n in ast.walk(node):
        if (isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name)
                and n.value.id == "ROLES" and isinstance(n.slice, ast.Constant)
                and isinstance(n.slice.value, str)):
            found.append(n.slice.value)
        elif isinstance(n, ast.Name):
            found += names.get(n.id, [])
            if n.id in funcs and n.id not in seen:
                found += _roles_in(funcs[n.id], names, funcs, seen | {n.id})
    return list(dict.fromkeys(found))


def _locals(
    method: ast.AST,
) -> tuple[dict[str, list[str]], dict[str, ast.AST], dict[str, ast.AST]]:
    """A method's local names set from roles (``c0, c1 = ROLES["class0"], ...``), its
    local functions, and the expression each local name was last set to."""
    names: dict[str, list[str]] = {}
    values: dict[str, ast.AST] = {}
    funcs = {n.name: n for n in ast.walk(method)
             if isinstance(n, ast.FunctionDef) and n is not method}
    for node in ast.walk(method):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name):
                names[target.id] = _roles_in(node.value, names, {})
                values[target.id] = node.value
            elif (isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple)
                  and len(target.elts) == len(node.value.elts)):
                for t, v in zip(target.elts, node.value.elts):
                    if isinstance(t, ast.Name):
                        names[t.id] = _roles_in(v, names, {})
                        values[t.id] = v
    return names, funcs, values


def _resolve(name: str, namespace: dict) -> type | None:
    """The class ``name`` stands for in ``namespace``: a class, or the class a function
    is annotated to return; a mobject, or a coordinate system (``c2p``)."""
    from manim import Mobject

    obj = namespace.get(name)
    if inspect.isfunction(obj):
        returned = inspect.signature(obj).return_annotation
        if isinstance(returned, str):
            head = returned.split("[")[0].split("|")[0].strip()
            returned = obj.__globals__.get(head)
        obj = returned
    if inspect.isclass(obj) and (issubclass(obj, Mobject) or hasattr(obj, "c2p")):
        return obj
    return None


# Mobject methods that return the mobject itself: ``_axes(...).set_stroke(opacity=0)``
# is still the ``Axes`` that ``_axes`` builds.
_CHAINED = {"move_to", "shift", "scale", "next_to", "to_edge", "align_to", "rotate",
            "center", "add", "stretch_to_fit_width", "stretch_to_fit_height"}


def _made(expr: ast.AST, namespace: dict, funcs: dict[str, ast.AST]) -> tuple[type | None, bool]:
    """The mobject class an expression builds, and whether it is redrawn every frame."""
    if (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute)
            and isinstance(expr.func.value, ast.Call)
            and (expr.func.attr.startswith("set_") or expr.func.attr in _CHAINED)):
        return _made(expr.func.value, namespace, funcs)
    if not (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)):
        return None, False
    if expr.func.id == "always_redraw" and expr.args:
        made = expr.args[0]
        if isinstance(made, ast.Name) and made.id in funcs:
            returns = [n for n in ast.walk(funcs[made.id]) if isinstance(n, ast.Return)]
            made = returns[-1].value if returns and returns[-1].value else None
        elif isinstance(made, ast.Lambda):
            made = made.body
        return (_made(made, namespace, funcs)[0] if made is not None else None), True
    return _resolve(expr.func.id, namespace), False


def parts(cls: type) -> list[tuple[str, str, bool, list[str], list[str]]]:
    """The block's public mobject attributes, in the order set: name, class (the first
    public one of its bases), whether it is a coordinate system (has ``c2p``), the roles
    it is coloured with when the code names them, and its other names.

    Read from the source, like ``trackers``: ``self.curve = always_redraw(lambda:
    _graph(..., ROLES["model"]))`` is a redrawn ``VMobject`` in ``model``. An attribute
    whose class the code does not show (``plane.plot(...)``) is left out. A second name
    for a part (``self.axes = self.plane = _Plane(...)``, or ``self.axes =
    self.density_plane`` anywhere in the class) is listed with it, and ``axes`` is the
    name shown.
    """
    namespace = vars(sys.modules[cls.__module__])
    skip = set(trackers(cls))
    found: dict[str, list] = {}  # first name -> [name, kind, coords, roles, aliases]
    named: dict[str, str] = {}  # every name -> its part's first name
    renames: list[tuple[list[str], str]] = []  # self.x = self.y: ([x], y), resolved last
    tree = ast.parse(textwrap.dedent(inspect.getsource(cls)))
    for method in (n for n in tree.body[0].body if isinstance(n, ast.FunctionDef)):
        names, funcs, values = _locals(method)
        assigns = [n for n in ast.walk(method) if isinstance(n, ast.Assign)]
        for node in sorted(assigns, key=lambda n: (n.lineno, n.col_offset)):  # source order
            targets = [t.attr for t in node.targets
                       if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name)
                       and t.value.id == "self" and not t.attr.startswith("_")
                       and t.attr not in skip]
            value = node.value
            if (targets and isinstance(value, ast.Attribute)
                    and isinstance(value.value, ast.Name) and value.value.id == "self"):
                renames.append((targets, value.attr))
                continue
            new = [t for t in targets if t not in named]
            if not new:
                continue
            if isinstance(value, ast.Name):  # self.plane = low, with low = _Plane(...)
                value = values.get(value.id, value)
            made, redrawn = _made(value, namespace, funcs)
            if made is None:
                continue
            public = next((c for c in made.__mro__ if not c.__name__.startswith("_")
                           and c is not object), made)
            kind = public.__name__.lstrip("_")
            found[new[0]] = [new[0], f"{kind}, redrawn" if redrawn else kind,
                             hasattr(made, "c2p"), _roles_in(value, names, funcs), new[1:]]
            named.update(dict.fromkeys(new, new[0]))
    # Second names given later, wherever they stand (a part set in an ``if`` or in a
    # method defined further down): until none names a part not yet resolved.
    while any(of in named and set(targets) - named.keys() for targets, of in renames):
        for targets, of in renames:
            if of in named:
                for name in (t for t in targets if t not in named):
                    named[name] = named[of]
                    found[named[of]][4].append(name)
    for part in found.values():  # axes is the name shown
        if "axes" in part[4]:
            part[4] = [part[0]] + [a for a in part[4] if a != "axes"]
            part[0] = "axes"
    return [tuple(p) for p in found.values()]


def _part(name: str, kind: str, coords: bool, roles: list[str], aliases: list[str]) -> str:
    shown = f"{name} ("
    if aliases:
        shown += f"alias{'es' if len(aliases) > 1 else ''}: {', '.join(aliases)}; "
    shown += kind
    if coords:
        shown += ", coordinates: c2p"
    if roles:
        shown += "; " + ", ".join(roles)
    return shown + ")"


def _members(cls: type) -> tuple[list[str], list[tuple[str, object]]]:
    """The class's own public properties and methods, in source order."""
    props, methods = [], []
    for name, value in vars(cls).items():
        if name.startswith("_"):
            continue
        if isinstance(value, property):
            props.append(name)
        elif inspect.isfunction(value):
            methods.append((name, value))
    return props, methods


def _first_paragraph(doc: str | None) -> str:
    return " ".join((doc or "").strip().split("\n\n")[0].split())


def _state(cls: type) -> list[str]:
    """The trackers, parts (with their coordinate systems and roles) and properties
    lines of a block."""
    props, _ = _members(cls)
    shown = [_part(*p) for p in parts(cls)]
    return [
        _wrapped(head, names)
        for head, names in (("    trackers: ", trackers(cls)), ("    parts: ", shown),
                            ("    properties: ", props))
        if names
    ]


def _summary(cls: type) -> list[str]:
    lines = [_constructor(cls)]
    lines += textwrap.wrap(_first_paragraph(inspect.getdoc(cls)), width=92,
                           initial_indent="    ", subsequent_indent="    ")
    lines += _state(cls)
    if methods := _members(cls)[1]:
        lines.append(_wrapped(
            "    methods: ", [signature(f, n, annotations=False) for n, f in methods]
        ))
    return lines


def _module_header(module: ModuleType) -> str:
    return f"{module.__name__}: {_first_paragraph(module.__doc__)}"


def _block_page(module: ModuleType, cls: type) -> list[str]:
    lines = [_module_header(module), "", _constructor(cls), ""]
    lines += [textwrap.indent(inspect.getdoc(cls) or "", "    "), "", *_state(cls)]
    if methods := _members(cls)[1]:
        lines.append("    methods:")
        for name, func in methods:
            lines.append(f"      {signature(func, name)}")
            if doc := (inspect.getdoc(func) or "").split("\n")[0]:
                lines.append(f"          {doc}")
    return lines


# Printed before a listing: what every block shares.
HEADER = textwrap.fill(
    "Every block method that returns an animation is played in a beat. A scene that "
    "continues the previous picture rebuilds its blocks and applies the animations that "
    "brought them there with self.settle(*animations) (Lesson), before its first beat: "
    "they run to their end state with no frame written and no time spent, so the first "
    "frame shows the picture as the last scene left it (methods that exist only as "
    "animations included: to_proportions(), grow(k), reveal_*(), reshuffle(rng)). Name a "
    "block not added yet among them, self.settle(knn, knn.grow(3)), to fade it in after. "
    "A block's parts drawn by updaters (circles, rings, curves, markers) are redrawn on "
    "every frame: never make one, or the block, the target of a plain Transform, which "
    "folds them into a blob; use the block's own morph (KnnPlot.morph_to) or FadeOut and "
    "FadeIn.",
    width=92,
)


def kit_doc(name: str | None = None) -> int:
    modules = kit_modules()
    if name in (None, *modules):
        chosen = modules if name is None else [name]
        pages = [HEADER]
        for module_name in chosen:
            module = _import(module_name)
            if module is None:
                return 1
            pages.append("\n".join([_module_header(module), "", *(
                line for cls in blocks(module) for line in [*_summary(cls), ""]
            )]))
        print("\n".join(pages).rstrip())
        return 0
    for module_name in modules:
        module = _import(module_name)
        if module is None:
            return 1
        for cls in blocks(module):
            if cls.__name__ == name:
                print("\n".join(_block_page(module, cls)).rstrip())
                return 0
    print(f"forge video kit: no kit module or block named {name!r}; modules: "
          f"{', '.join(modules)} (`forge video kit` lists every block)", file=sys.stderr)
    return 1


def register(steps: argparse._SubParsersAction) -> None:
    p = steps.add_parser("kit", help="the kit's blocks: signatures, trackers, methods, docstrings")
    p.add_argument("name", nargs="?",
                   help="a kit module (e.g. regression) or a block (e.g. FitLine); default: all")
    p.set_defaults(func=lambda a: kit_doc(a.name))
