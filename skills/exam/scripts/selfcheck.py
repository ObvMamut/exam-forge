"""The exam skill's correctness rules that ``forge verify`` cannot see, checked statically.

    uv run --no-project --with pyyaml python selfcheck.py <exam_dir>

Run it before ``forge verify``; it reads ``spec.yaml`` and ``exam.py`` and runs
nothing. It reports, one problem per line (exit 1 if any):

- ``SEED`` in exam.py differs from ``seed`` in spec.yaml, or randomness that does
  not come from ``np.random.default_rng(SEED)``;
- a ``<< >>`` value without a ``num(d)``, ``int`` or ``tex`` filter;
- a Question that prints a value but is not ``numeric: true``;
- a printed value that no check covers (an item's own checks for its prompt and
  solution; any check of the exercise for its title, intro, texts and captions);
- a check whose ``expr`` and ``expect`` are identical, an ``expr`` of a Code item
  that uses nothing its code defines, an ``expect`` that uses what a Code item's
  code defines (it must be computed independently);
- a Code item defining a function without a check on the exam data and a check on
  hand-made literal inputs, or defining no function with fewer than two checks;
- a gradable item without a ``trap``.
"""

from __future__ import annotations

import ast
import builtins
import re
import sys
from pathlib import Path

import yaml

LIBS = {"np", "pd", "plt", "v"}
BUILTINS = set(dir(builtins))
INTERP = re.compile(r"<<(.*?)>>", re.DOTALL)
TEMPLATE = re.compile(r"<<(.*?)>>|<%(.*?)%>", re.DOTALL)
FILTERED = re.compile(r"\|\s*(num\s*(\(\s*\d+\s*\))?|int|tex)\s*$")
V_NAME = re.compile(r"\bv\.([A-Za-z_]\w*)")
SEED_LINE = re.compile(r"^SEED\s*=\s*(-?\d+)\s*(#.*)?$", re.MULTILINE)
NP_RANDOM = re.compile(r"np\.random\.(\w+)\s*\(([^)]*)\)")
PY_RANDOM = re.compile(r"^\s*(import\s+random\b|from\s+random\s+import\b)")


def printed(text: str | None) -> set[str]:
    """Names ``x`` of the ``v.x`` used inside ``<< >>`` and ``<% %>``."""
    found: set[str] = set()
    for m in TEMPLATE.finditer(text or ""):
        found |= set(V_NAME.findall(m.group(1) or m.group(2) or ""))
    return found


def unfiltered(text: str | None) -> list[str]:
    return [m.group(1).strip() for m in INTERP.finditer(text or "") if not FILTERED.search(m.group(1))]


class Expr:
    """Names an expression uses: free names (minus lambda and comprehension
    variables) and the ``v.x`` / ``v["x"]`` it reads."""

    def __init__(self, source: str) -> None:
        tree = ast.parse(source.strip(), mode="eval")
        loads, bound, self.v = set(), set(), set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                (bound if isinstance(node.ctx, ast.Store) else loads).add(node.id)
            elif isinstance(node, ast.Lambda):
                bound |= {a.arg for a in node.args.args + node.args.kwonlyargs}
            elif isinstance(node, ast.Attribute) and _is_v(node.value):
                self.v.add(node.attr)
            elif isinstance(node, ast.Subscript) and _is_v(node.value):
                if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
                    self.v.add(node.slice.value)
        self.free = loads - bound

    def covers(self) -> set[str]:
        return self.free | self.v


def _is_v(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id == "v"


def _stores(target: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(target) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}


def defined(code: str) -> tuple[set[str], set[str]]:
    """(functions, every name) that ``code`` binds at module level."""
    funcs: set[str] = set()
    names: set[str] = set()

    def visit(stmts: list[ast.stmt]) -> None:
        for s in stmts:
            if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                funcs.add(s.name)
                names.add(s.name)
            elif isinstance(s, (ast.Import, ast.ImportFrom)):
                names.update((a.asname or a.name).split(".")[0] for a in s.names)
            elif isinstance(s, ast.Assign):
                for t in s.targets:
                    names.update(_stores(t))
            elif isinstance(s, (ast.AugAssign, ast.AnnAssign)):
                names.update(_stores(s.target))
            elif isinstance(s, (ast.For, ast.AsyncFor)):
                names.update(_stores(s.target))
                visit(s.body + s.orelse)
            elif isinstance(s, (ast.While, ast.If)):
                visit(s.body + s.orelse)
            elif isinstance(s, (ast.With, ast.AsyncWith)):
                for w in s.items:
                    if w.optional_vars is not None:
                        names.update(_stores(w.optional_vars))
                visit(s.body)
            elif isinstance(s, ast.Try):
                visit(s.body + s.orelse + s.finalbody)
                for h in s.handlers:
                    visit(h.body)

    visit(ast.parse(code).body)
    return funcs, names


def _fmt(names: set[str], prefix: str = "v.") -> str:
    return ", ".join(prefix + n for n in sorted(names))


def check_exam_py(exam_dir: Path, seed: object) -> list[str]:
    path = exam_dir / "exam.py"
    if not path.is_file():
        return ["exam.py: not found"]
    text = path.read_text(encoding="utf-8")
    problems = []
    m = SEED_LINE.search(text)
    if m is None:
        problems.append("exam.py: no `SEED = <integer>` line at module level")
    elif int(m.group(1)) != seed:
        problems.append(f"exam.py: SEED = {m.group(1)} but spec.yaml seed = {seed}")
    for lineno, line in enumerate(text.splitlines(), start=1):
        code = line.split("#", 1)[0]
        if PY_RANDOM.search(code):
            problems.append(f"exam.py line {lineno}: the random module: use np.random.default_rng(SEED)")
        for call in NP_RANDOM.finditer(code):
            if not (call.group(1) == "default_rng" and call.group(2).strip() == "SEED"):
                problems.append(
                    f"exam.py line {lineno}: {call.group(0)}: draw all randomness from "
                    "np.random.default_rng(SEED)"
                )
    return problems


def check_spec(spec: dict) -> list[str]:
    problems: list[str] = []
    exercises = spec.get("exercises") or []
    # Functions defined by any Code item: an expect must never call one.
    code_funcs: dict[str, str] = {}
    labelled: list[tuple[int, str, dict]] = []
    for i, ex in enumerate(exercises, start=1):
        k = 0
        for it in ex.get("body") or []:
            if it.get("kind") in ("question", "code"):
                k += 1
                label = f"{it['kind'].capitalize()} {i}.{k}"
                labelled.append((i, label, it))
                if it["kind"] == "code":
                    try:
                        for f in defined(it.get("code", ""))[0]:
                            code_funcs.setdefault(f, label)
                    except SyntaxError as exc:
                        problems.append(f"{label}: code is not valid Python ({exc.msg}, line {exc.lineno})")

    exercise_covered: dict[int, set[str]] = {i: set() for i in range(1, len(exercises) + 1)}
    for i, label, it in labelled:
        problems += _check_item(label, it, code_funcs, exercise_covered[i])

    for i, ex in enumerate(exercises, start=1):
        fields = [(f"Exercise {i} title", ex.get("title")), (f"Exercise {i} intro", ex.get("intro"))]
        for pos, it in enumerate(ex.get("body") or [], start=1):
            if it.get("kind") == "text":
                fields.append((f"Exercise {i} text (body item {pos})", it.get("body")))
            elif it.get("kind") == "figure":
                fields.append((f"Exercise {i} figure {it.get('path')} caption", it.get("caption")))
        for where, text in fields:
            problems += [f"{where}: << {s} >> has no | num(d), | int or | tex filter" for s in unfiltered(text)]
            missing = printed(text) - exercise_covered[i]
            if missing:
                problems.append(f"{where}: printed {_fmt(missing)} not covered by any check of exercise {i}")
    return problems


def _check_item(label: str, it: dict, code_funcs: dict[str, str], exercise_covered: set[str]) -> list[str]:
    problems: list[str] = []
    for name in ("prompt", "solution", "ref", "trap"):
        problems += [f"{label} {name}: << {s} >> has no | num(d), | int or | tex filter" for s in unfiltered(it.get(name))]
    if not (it.get("trap") or "").strip():
        problems.append(f"{label}: no trap")

    is_code = it["kind"] == "code"
    funcs: set[str] = set()
    names: set[str] = set()
    if is_code:
        try:
            funcs, names = defined(it.get("code", ""))
        except SyntaxError:
            pass  # reported once in check_spec

    shown = printed(it.get("prompt")) | printed(it.get("solution"))
    if shown and not is_code and not it.get("numeric"):
        problems.append(f"{label}: prints {_fmt(shown)} but numeric is not true")

    covered: set[str] = set()
    on_data = hand_made = False
    checks = it.get("checks") or []
    for k, check in enumerate(checks, start=1):
        where = f"{label} check {k}"
        try:
            expr, expect = Expr(str(check.get("expr", ""))), Expr(str(check.get("expect", "")))
        except SyntaxError as exc:
            problems.append(f"{where}: not a Python expression ({exc.msg})")
            continue
        covered |= expr.covers() | expect.covers()
        if " ".join(str(check.get("expr", "")).split()) == " ".join(str(check.get("expect", "")).split()):
            problems.append(f"{where}: expr and expect are identical")
        own = expect.free & names
        if own:
            problems.append(f"{where}: expect uses {_fmt(own, '')}, which the code defines")
        foreign = {f for f in expect.free & set(code_funcs) if f not in own}
        for f in sorted(foreign):
            problems.append(f"{where}: expect uses {f}, defined by {code_funcs[f]}")
        if is_code:
            calls = expr.free & names
            if not calls:
                problems.append(f"{where}: expr uses nothing the code defines ({_fmt(names, '')})")
            data = expr.free - names - LIBS - BUILTINS
            if calls and (data or expr.v):
                on_data = True
            if calls and not (data or expr.v):
                hand_made = True
    exercise_covered |= covered

    missing = shown - covered
    if missing:
        problems.append(f"{label}: printed {_fmt(missing)} not covered by its checks")
    if is_code and funcs:
        if not on_data:
            problems.append(f"{label}: no check on the exam data (a check calling the code on build values)")
        if not hand_made:
            problems.append(f"{label}: no hand-made edge case (a check calling the code on literal inputs only)")
    elif is_code and len(checks) < 2:
        problems.append(f"{label}: defines no function: needs at least 2 independent checks")
    return problems


def main(exam_dir: Path) -> int:
    try:
        spec = yaml.safe_load((exam_dir / "spec.yaml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        print(f"spec.yaml: {exc}")
        return 1
    if not isinstance(spec, dict):
        print("spec.yaml: expected a mapping")
        return 1
    problems = check_exam_py(exam_dir, spec.get("seed")) + check_spec(spec)
    for p in problems:
        print(p)
    if problems:
        print(f"selfcheck: {len(problems)} problem{'s' if len(problems) != 1 else ''}")
        return 1
    print("selfcheck OK")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        raise SystemExit(2)
    raise SystemExit(main(Path(sys.argv[1])))
