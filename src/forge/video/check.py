"""``forge video check``: which scenes move, read from their files without running them.

Each scene is read from its file: ``scenes.py``, or the scene's ``file`` in
``video.yaml``.

A scene "moves" when its class uses any of: a transform (``Transform``,
``ReplacementTransform``, ``TransformMatchingTex``, ``FadeTransform``, ...),
``.animate``, a ``ValueTracker``, ``always_redraw``, ``add_updater``, a block
of ``forge.video.kit``, or the camera frame. A scene with none of them is
"static": a slide that builds up line by line.

Helpers count for the scene that uses them: module-level functions and classes
it calls, and base classes defined in the same file. So do the functions and
classes it takes from the project's shared modules (``common.py``: every
``.py`` file of the project folder that no scene names as its ``file``),
imported by name, by ``*`` or through the module, and the helpers those call
in their own module; a kit block a shared module imports and a scene file
takes through its ``*`` counts too. One level only: what a shared module
takes from another module of the project is not looked at. Nothing is run, so
a block reached through a variable the code computes (``getattr``, a dict of
classes) is not seen either.

A scene whose file is not written yet, or whose class is not in its file yet,
is named in one line and skipped; the others are checked.
"""

from __future__ import annotations

import ast
import sys
from dataclasses import dataclass, field
from pathlib import Path

from forge.video.render import shared_modules
from forge.video.spec import load_spec, pick_scenes, read_timings

_KIT_MODULE = "forge.video.kit"
_KIT_DIR = Path(__file__).parent / "kit"


@dataclass
class SceneMotion:
    plays: int = 0  # play() and beat() calls
    features: set[str] = field(default_factory=set)


def kit_exports() -> set[str]:
    """Public top-level names of the kit modules, for ``from forge.video.kit import *``."""
    names: set[str] = set()
    for path in sorted(_KIT_DIR.glob("*.py")):
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(node, (ast.ClassDef, ast.FunctionDef)) and not node.name.startswith("_"):
                names.add(node.name)
    return names


def _kit_bindings(tree: ast.Module, kit_names: set[str]) -> tuple[set[str], set[str]]:
    """Names bound to kit objects, and names bound to kit modules (or ``forge``)."""
    objects: set[str] = set()
    modules: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == _KIT_MODULE or alias.name.startswith(_KIT_MODULE + "."):
                    if alias.asname:
                        modules.add(alias.asname)
                    else:  # `import forge.video.kit` binds `forge`
                        modules.add("forge")
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module == _KIT_MODULE or node.module.startswith(_KIT_MODULE + "."):
                for alias in node.names:
                    if alias.name == "*":
                        objects |= kit_names
                    else:
                        objects.add(alias.asname or alias.name)
            elif node.module == "forge.video":
                modules |= {a.asname or a.name for a in node.names if a.name == "kit"}
    return objects, modules


def _dotted(node: ast.AST) -> str | None:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return ".".join([node.id, *reversed(parts)])


def _is_super_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id == "super"
    )


def _project_imports(
    tree: ast.Module, modules: set[str]
) -> tuple[dict[str, tuple[str, str]], dict[str, str], list[str]]:
    """What ``tree`` takes from the project's modules: names imported by name (local
    name -> (module, name)), module aliases (alias -> module) and modules imported
    with ``*``."""
    names: dict[str, tuple[str, str]] = {}
    aliases: dict[str, str] = {}
    stars: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in modules:
                    aliases[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module in modules and not node.level:
            for alias in node.names:
                if alias.name == "*":
                    stars.append(node.module)
                else:
                    names[alias.asname or alias.name] = (node.module, alias.name)
    return names, aliases, stars


class _Scan(ast.NodeVisitor):
    def __init__(self, kit_objects: set[str], kit_modules: set[str]):
        self.motion = SceneMotion()
        self.called: set[str] = set()
        self.dotted_calls: set[str] = set()  # module.function(...)
        self._kit_objects = kit_objects
        self._kit_modules = kit_modules

    def _identifier(self, name: str) -> None:
        found = self.motion.features
        if "Transform" in name:
            found.add("transform")
        if "ValueTracker" in name:
            found.add("tracker")
        if name == "animate":
            found.add("animate")
        if name == "always_redraw":
            found.add("redraw")
        if name == "add_updater":
            found.add("updater")

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if (
            isinstance(func, ast.Attribute) and func.attr in ("play", "beat")
            and not _is_super_call(func.value)  # inside an override of play()
        ):
            self.motion.plays += 1
        if isinstance(node.func, ast.Name):
            self.called.add(node.func.id)
        elif isinstance(node.func, ast.Attribute) and (dotted := _dotted(node.func)):
            self.dotted_calls.add(dotted)
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        self._identifier(node.id)
        if node.id in self._kit_objects:
            self.motion.features.add("kit")

    def visit_Attribute(self, node: ast.Attribute) -> None:
        self._identifier(node.attr)
        dotted = _dotted(node) or ""
        if node.attr == "frame" and dotted.endswith("camera.frame"):
            self.motion.features.add("camera")
        root = dotted.split(".")[0]
        if root in self._kit_modules and (root != "forge" or dotted.startswith(_KIT_MODULE)):
            self.motion.features.add("kit")
        self.generic_visit(node)


def analyse(
    source: str, kit_names: set[str] | None = None, modules: dict[str, str] | None = None,
) -> dict[str, SceneMotion]:
    """``SceneMotion`` of every class defined at the top level of ``source``.

    ``modules`` holds the source of the project's shared modules by module name
    (``{"common": ...}``): the functions and classes ``source`` takes from them count
    for the scenes that use them, with the helpers they call in their own module.
    """
    kit_names = kit_exports() if kit_names is None else kit_names
    return {n: m for n, (m, is_class) in _motions(source, kit_names, modules or {}).items()
            if is_class}


def _motions(
    source: str, kit_names: set[str], modules: dict[str, str]
) -> dict[str, tuple[SceneMotion, bool]]:
    """``SceneMotion`` of every top-level function and class of ``source``, and
    whether it is a class."""
    tree = ast.parse(source)
    kit_objects, kit_modules = _kit_bindings(tree, kit_names)
    defs = {
        n.name: n for n in tree.body if isinstance(n, (ast.ClassDef, ast.FunctionDef))
    }
    # What comes from the project's own modules: one level, so those are read alone.
    names, aliases, stars = _project_imports(tree, set(modules))
    outside: dict[str, SceneMotion] = {}  # name (or module.name) -> its motion
    read: dict[str, tuple[dict[str, tuple[SceneMotion, bool]], set[str]]] = {}

    def module(name: str) -> tuple[dict[str, tuple[SceneMotion, bool]], set[str]]:
        if name not in read:
            try:
                sub = ast.parse(modules[name])
            except SyntaxError:
                read[name] = ({}, set())
            else:
                read[name] = (_motions(modules[name], kit_names, {}),
                              _kit_bindings(sub, kit_names)[0])
        return read[name]

    for mod in stars:
        found, kit = module(mod)
        outside.update({n: m for n, (m, _) in found.items() if not n.startswith("_")})
        kit_objects |= {n for n in kit if not n.startswith("_")}
    for local, (mod, name) in names.items():
        found, kit = module(mod)
        if name in found:
            outside[local] = found[name][0]
        elif name in kit:
            kit_objects.add(local)
    for alias, mod in aliases.items():
        outside.update({f"{alias}.{n}": m for n, (m, _) in module(mod)[0].items()})

    def scan(name: str) -> SceneMotion:
        total = SceneMotion()
        todo, seen = [name], set()
        while todo:
            current = todo.pop()
            if current in seen:  # reached by two paths before being scanned
                continue
            seen.add(current)
            node = defs[current]
            visitor = _Scan(kit_objects, kit_modules)
            for stmt in node.body:
                visitor.visit(stmt)
            total.plays += visitor.motion.plays
            total.features |= visitor.motion.features
            bases = {_dotted(b) for b in getattr(node, "bases", [])} - {None}
            todo += [n for n in (visitor.called | bases) & defs.keys() if n not in seen]
            for used in (visitor.called | visitor.dotted_calls | bases) - defs.keys():
                if used in outside and used not in seen:
                    seen.add(used)
                    total.plays += outside[used].plays
                    total.features |= outside[used].features
        return total

    return {n: (scan(n), isinstance(node, ast.ClassDef)) for n, node in defs.items()}


def check(project: Path, only: str | list[str] | None = None) -> int:
    """Print each scene's plays, seconds and motion (of ``only``, one id or several: of
    those scenes); 1 when a file does not parse, or a scene asked for by name is not
    written yet."""
    project = project.resolve()
    spec = load_spec(project)
    scenes = pick_scenes(spec, only)
    if scenes is None:
        return 1
    modules = {Path(n).stem: (project / n).read_text(encoding="utf-8")
               for n in shared_modules(project, spec)}
    failed = False
    by_file: dict[str, dict[str, SceneMotion] | None] = {}
    for f in dict.fromkeys(s.file for s in scenes):
        path = project / f
        if not path.exists():
            by_file[f] = None
            continue
        try:
            by_file[f] = analyse(path.read_text(encoding="utf-8"), modules=modules)
        except SyntaxError as e:
            print(f"{path}:{e.lineno}: {e.msg}", file=sys.stderr)
            failed = True
    checked, skipped = [], []
    for s in scenes:
        if s.file not in by_file:  # does not parse: said above
            continue
        found = by_file[s.file]
        if found is None:
            skipped.append(f"{s.id}: {s.file} not written yet")
        elif s.cls not in found:
            skipped.append(f"{s.id}: {s.cls} not defined in {s.file} yet")
        else:
            checked.append((s, found[s.cls]))
    if only is not None and skipped:
        # Asked for by name: not written yet is a finding.
        for line in skipped:
            print(line, file=sys.stderr)
        return 1
    for line in skipped:
        print(line)
    durations = None
    if (project / "timings.json").exists():
        timings = read_timings(project).scenes
        durations = {s.id: timings[s.id].duration for s in scenes if s.id in timings}

    if checked:
        header = ["scene", "class", "plays"] + (["seconds"] if durations is not None else []) + ["motion"]
        rows = []
        for s, motion in checked:
            row = [s.id, s.cls, str(motion.plays)]
            if durations is not None:
                row.append(f"{durations[s.id]:.1f}" if s.id in durations else "-")
            row.append(", ".join(sorted(motion.features)) or "static")
            rows.append(row)
        widths = [max(len(r[i]) for r in [header, *rows]) for i in range(len(header))]
        for r in [header, *rows]:
            print("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip())
        static = sum(not motion.features for _, motion in checked)
        print(f"static: {static}/{len(checked)} scenes")
    if durations:
        total = sum(durations.values())
        print(f"total: {total:.1f} s ({total / 60:.1f} min)")
    if skipped:
        print(f"skipped: {len(skipped)} of {len(scenes)} scenes, not written yet")
    return 1 if failed else 0
