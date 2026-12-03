"""``forge video check``: which scenes move, read from their files without running them.

Each scene is read from its file: ``scenes.py``, or the scene's ``file`` in
``video.yaml``.

A scene "moves" when its class uses any of: a transform (``Transform``,
``ReplacementTransform``, ``TransformMatchingTex``, ``FadeTransform``, ...),
``.animate``, a ``ValueTracker``, ``always_redraw``, ``add_updater``, a block
of ``forge.video.kit``, or the camera frame. A scene with none of them is
"static": a slide that builds up line by line.

Helpers count for the scene that uses them: module-level functions and classes
it calls, and base classes defined in the same file.
"""

from __future__ import annotations

import ast
import sys
from dataclasses import dataclass, field
from pathlib import Path

from forge.video.spec import load_spec, read_timings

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


class _Scan(ast.NodeVisitor):
    def __init__(self, kit_objects: set[str], kit_modules: set[str]):
        self.motion = SceneMotion()
        self.called: set[str] = set()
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


def analyse(source: str, kit_names: set[str] | None = None) -> dict[str, SceneMotion]:
    """``SceneMotion`` of every class defined at the top level of ``source``."""
    tree = ast.parse(source)
    kit_objects, kit_modules = _kit_bindings(
        tree, kit_exports() if kit_names is None else kit_names
    )
    defs = {
        n.name: n for n in tree.body if isinstance(n, (ast.ClassDef, ast.FunctionDef))
    }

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
            bases = {b.id for b in getattr(node, "bases", []) if isinstance(b, ast.Name)}
            todo += [n for n in (visitor.called | bases) & defs.keys() if n not in seen]
        return total

    return {n: scan(n) for n, node in defs.items() if isinstance(node, ast.ClassDef)}


def check(project: Path) -> int:
    project = project.resolve()
    spec = load_spec(project)
    files = list(dict.fromkeys(s.file for s in spec.scenes)) or ["scenes.py"]
    absent = [f for f in files if not (project / f).exists()]
    for f in absent:
        print(f"no {f} in {project}: write the scenes before checking them", file=sys.stderr)
    if absent:
        return 1
    by_file = {}
    for f in files:
        path = project / f
        try:
            by_file[f] = analyse(path.read_text(encoding="utf-8"))
        except SyntaxError as e:
            print(f"{path}:{e.lineno}: {e.msg}", file=sys.stderr)
            return 1
    failed = False
    for f in files:
        missing = [s.cls for s in spec.scenes if s.file == f and s.cls not in by_file[f]]
        if missing:
            print(f"{', '.join(missing)} not defined in {f}", file=sys.stderr)
            failed = True
    if failed:
        return 1
    found = {s.cls: by_file[s.file][s.cls] for s in spec.scenes}
    durations = None
    if (project / "timings.json").exists():
        timings = read_timings(project).scenes
        durations = {s.id: timings[s.id].duration for s in spec.scenes if s.id in timings}

    header = ["scene", "class", "plays"] + (["seconds"] if durations is not None else []) + ["motion"]
    rows = []
    for s in spec.scenes:
        motion = found[s.cls]
        row = [s.id, s.cls, str(motion.plays)]
        if durations is not None:
            row.append(f"{durations[s.id]:.1f}" if s.id in durations else "-")
        row.append(", ".join(sorted(motion.features)) or "static")
        rows.append(row)
    widths = [max(len(r[i]) for r in [header, *rows]) for i in range(len(header))]
    for r in [header, *rows]:
        print("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip())
    static = sum(not found[s.cls].features for s in spec.scenes)
    print(f"static: {static}/{len(spec.scenes)} scenes")
    if durations:
        total = sum(durations.values())
        print(f"total: {total:.1f} s ({total / 60:.1f} min)")
    return 0
