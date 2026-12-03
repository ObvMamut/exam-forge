"""``forge video kit [name]``: the kit's blocks, read from their own code.

With no name, every public block of every ``forge.video.kit`` module; with a module
name (``regression``), that module's blocks; for each, the constructor signature, the
first paragraph of its docstring, its public trackers, properties and methods. With a
block name (``FitLine``), that block's whole docstring and each method's first
docstring line. The skill points authors here rather than copying the kit's API.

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
    """The trackers and properties lines of a block."""
    props, _ = _members(cls)
    return [
        _wrapped(head, names)
        for head, names in (("    trackers: ", trackers(cls)), ("    properties: ", props))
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


def kit_doc(name: str | None = None) -> int:
    modules = kit_modules()
    if name in (None, *modules):
        chosen = modules if name is None else [name]
        pages = []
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
