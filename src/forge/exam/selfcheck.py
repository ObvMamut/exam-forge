"""``forge exam selfcheck``: the exam skill's correctness rules, checked statically.

The exam skill runs it before ``forge verify``, and ``forge verify`` runs it again,
reporting each problem as an error (so ``forge render``'s gate covers these rules).
It reads ``spec.yaml`` and ``exam.py`` and runs nothing; it reports:

- ``SEED`` in exam.py differs from ``seed`` in spec.yaml, or ``np.random`` draws that
  could change ``build()``'s values (however numpy.random is imported): in ``build()``
  and at module level all randomness comes from ``np.random.default_rng(SEED)``;
  another function may draw when it seeds itself (``None`` is no seed), and a Code
  item's reference function (same name) may draw freely, unless ``build()`` calls it
  unseeded (see ``_random_calls``). A static rule: ``forge render`` comparing
  ``build()``'s values with verify's is the backstop;
- a source of values that change between runs of ``build()``: the clock (the
  ``time`` module, ``.now()``, ``.today()``), ``os.urandom``, ``uuid``, ``secrets``,
  or iterating a set (``for x in set(...)``, ``list({...})``), whose order follows
  string hashing. ``forge render`` runs ``build()`` again and refuses other values;
- a ``<< >>`` value without a ``num(d)``, ``int`` or ``tex`` filter;
- a number typed inside ``<< >>`` (``<< 21.63 | num(2) >>``): only a filter's
  integer argument (``num(2)``), an integer index (``v.x[0]``) and an integer
  combined with a value (``v.n - 1``, ``100 * v.p``) are not reported;
- a Question that prints a value but is not ``numeric: true``;
- a printed value that no check takes as its *target*: alone on one side of a
  check (``x``, ``v.x``, ``v["x"]``, or an element of a list or tuple of these).
  An item's own checks cover its prompt, solution, ref and trap; any check of the
  exercise covers its title, intro, texts and captions;
- a check whose sides are the same expression, or one side of which reads the
  value the other side targets (``mean_x`` against ``float(mean_x)``);
- an ``expr`` of a Code item that uses nothing its code defines, an ``expect``
  that uses what a Code item's code defines (imports and libraries aside);
- a Code item defining a function without a check on the exam data and a check on
  hand-made literal inputs, or defining no function with fewer than two checks;
- a gradable item without a ``trap``, a ``marking`` or a ``hint``, a ``numeric: true``
  Question without an ``answer`` (``forge verify`` lets an exam written before these
  three keys existed pass with one warning: see ``predates_marking``);
- with the course's blueprint, an item whose pattern is ``out_of_scope``.

The ``hint`` and each ``marking[].for`` are templated text like the prompt: every rule
above on printed values applies to them.

It also *warns*, without failing, about multi-digit integers typed into a prompt, a
solution, a hint or a marking line (outside ``<< >>``, ``<% %>``, ``<# #>``, sub- and superscripts and TeX
dimensions): a count or a sample size must come from ``build()``, a constant the
statement itself sets may stay.
"""

from __future__ import annotations

import ast
import builtins
import re
from collections.abc import Iterator, Set
from pathlib import Path
from typing import TYPE_CHECKING

import jinja2
from jinja2 import nodes

from forge.exam.spec import (
    Code,
    ExamSpec,
    Figure,
    Question,
    Text,
    in_sources,
    item_numbers,
    load_spec,
    outside_sources,
)

if TYPE_CHECKING:
    from forge.blueprint import Blueprint

LIBS = frozenset({"np", "pd", "plt", "v"})
MARKING_KEYS = frozenset({"marking", "hint", "answer", "answers", "answer_unit"})
PREDATES_MARKING = (
    "exam written before marking schemes and hints: no marking, hint or answer; "
    "`forge exam sit` unavailable"
)
BUILTINS = frozenset(dir(builtins))
_INTERP = re.compile(r"<<(.*?)>>", re.DOTALL)
_TEMPLATE = re.compile(r"<<(.*?)>>|<%(.*?)%>", re.DOTALL)
_FILTERED = re.compile(r"\|\s*(num\s*(\(\s*\d+\s*\))?|int|tex)\s*$")
_V_NAME = re.compile(r"\bv\.([A-Za-z_]\w*)")
_SEED_LINE = re.compile(r"^SEED\s*=\s*(-?\d+)\s*(#.*)?$", re.MULTILINE)
_SEEDING = frozenset({"seed", "default_rng", "RandomState"})  # np.random calls that seed
_PY_RANDOM = re.compile(r"^\s*(import\s+random\b|from\s+random\s+import\b)")
_SKIPPED = re.compile(r"<<.*?>>|<%.*?%>|<#.*?#>", re.DOTALL)
_SCRIPT = re.compile(r"[_^](?:\{[^{}]*\}|\d+)")  # x_{12}, 10^3: indices and exponents
_TEX_DIMENSION = re.compile(r"\d+(?:[.,]\d+)?\s*(?:pt|cm|mm|em|ex|in|bp|pc|dd|cc|sp|mu)\b")
_TEX_REF = re.compile(r"\\(?:label|ref|eqref|pageref|cite)\{[^{}]*\}")
_INTEGER = re.compile(r"(?<![\w.,])\d{2,}(?!\w|[.,]\d)")  # not part of a name or a decimal
_VARYING_MODULES = {"time": "the time module (the clock)", "uuid": "the uuid module", "secrets": "the secrets module"}
_CLOCK_CALLS = frozenset({"now", "today", "utcnow"})
# Calls whose result keeps the iteration order of their argument.
_ORDERED_FROM = frozenset({
    "list", "tuple", "enumerate", "iter", "zip", "map", "filter", "array", "asarray", "fromiter",
    "Series", "Index", "DataFrame", "Categorical", "choice", "permutation", "join",
})


def printed(text: str | None) -> set[str]:
    """Names ``x`` of the ``v.x`` used inside ``<< >>`` and ``<% %>``."""
    found: set[str] = set()
    for m in _TEMPLATE.finditer(text or ""):
        found |= set(_V_NAME.findall(m.group(1) or m.group(2) or ""))
    return found


def unfiltered(text: str | None) -> list[str]:
    return [m.group(1).strip() for m in _INTERP.finditer(text or "") if not _FILTERED.search(m.group(1))]


def typed_numbers(text: str | None) -> list[tuple[str, str]]:
    """(expression, literal) for every number typed inside a ``<< >>`` of ``text``."""
    from forge.exam.textfmt import make_env

    env = make_env()
    found: list[tuple[str, str]] = []
    for m in _INTERP.finditer(text or ""):
        try:
            tree = env.parse("<<" + m.group(1) + ">>")
        except jinja2.TemplateSyntaxError:
            continue  # forge verify reports it when it renders the text
        found += [(m.group(1).strip(), lit) for lit in _typed(tree)]
    return found


def _number(node: nodes.Node, kinds: tuple[type, ...] = (int, float)) -> bool:
    if isinstance(node, nodes.Neg):
        node = node.node
    return isinstance(node, nodes.Const) and isinstance(node.value, kinds) and not isinstance(node.value, bool)


def _reads_data(node: nodes.Node) -> bool:
    return isinstance(node, nodes.Name) or any(True for _ in node.find_all(nodes.Name))


def _typed(node: nodes.Node, allowed: bool = False) -> Iterator[str]:
    """The numeric literals of a template expression, except the legitimate ones.

    Legitimate: a filter's integer argument (``num(2)``), an integer index or slice
    bound (``v.x[0]``), an integer operand of arithmetic on a value (``v.n - 1``).
    """
    if _number(node):
        if not allowed:
            value = node.node.value if isinstance(node, nodes.Neg) else node.value  # type: ignore[attr-defined]
            yield repr(value)
        return
    if isinstance(node, nodes.Filter):
        if node.node is not None:
            yield from _typed(node.node)
        for arg in node.args:
            yield from _typed(arg, allowed=_number(arg, (int,)))
        for kw in node.kwargs:
            yield from _typed(kw.value, allowed=_number(kw.value, (int,)))
        return
    if isinstance(node, nodes.Getitem):
        yield from _typed(node.node)
        index = node.arg
        parts = [index.start, index.stop, index.step] if isinstance(index, nodes.Slice) else [index]
        for part in parts:
            if part is not None:
                yield from _typed(part, allowed=_number(part, (int,)))
        return
    if isinstance(node, nodes.BinExpr):
        for side, other in ((node.left, node.right), (node.right, node.left)):
            yield from _typed(side, allowed=_number(side, (int,)) and _reads_data(other))
        return
    for child in node.iter_child_nodes():
        yield from _typed(child)


def _typed_problems(where: str, text: str | None) -> list[str]:
    return [
        f"{where}: << {expr} >> types the number {lit}: return it from build() and print it from v"
        for expr, lit in typed_numbers(text)
    ]


def typed_integers(text: str | None) -> list[str]:
    """Multi-digit integers typed into ``text``, outside templates and LaTeX commands."""
    plain = _SKIPPED.sub(" ", text or "")
    for pattern in (_TEX_REF, _SCRIPT, _TEX_DIMENSION):
        plain = pattern.sub(" ", plain)
    return list(dict.fromkeys(_INTEGER.findall(plain)))


def worded(it: Question | Code) -> list[str | None]:
    """The texts of an item a student or a marker reads as prose: prompt, solution, hint, marking."""
    return [it.prompt, it.solution, it.hint, *(m.for_ for m in it.marking)]


def integer_warnings(spec: ExamSpec) -> list[str]:
    """One warning per integer typed into a prompt, solution, hint or marking line, per item."""
    warnings = []
    for n, it in item_numbers(spec):
        found = list(dict.fromkeys(lit for text in worded(it) for lit in typed_integers(text)))
        warnings += [f"{it.kind.capitalize()} {n}: integer {lit} not templated" for lit in found]
    return warnings


def kept_with_nothing_warnings(spec: ExamSpec) -> list[str]:
    """An exercise whose last block is a text or a figure with ``keep_with_next``: a chain
    never crosses into the next exercise, so render drops the flag there."""
    warnings = []
    for i, ex in enumerate(spec.exercises, start=1):
        last = ex.body[-1] if ex.body else None
        if not isinstance(last, Text | Figure) or not last.keep_with_next:
            continue
        where = (f"Exercise {i} text (body item {len(ex.body)})" if isinstance(last, Text)
                 else f"Exercise {i} figure {last.path}")
        warnings.append(f"{where}: keep_with_next on the exercise's last item keeps it with nothing (the next "
                        "exercise is never held to it): remove the flag, or move the item before the one it goes with")
    return warnings


def _v_key(node: ast.AST) -> str | None:
    """``x`` for ``v.x`` or ``v["x"]``, else None."""
    if isinstance(node, ast.Attribute) and _is_v(node.value):
        return node.attr
    if isinstance(node, ast.Subscript) and _is_v(node.value):
        if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
            return node.slice.value
    return None


def _is_v(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id == "v"


class Side:
    """One side of a check: its structure, the names it reads and its targets."""

    def __init__(self, source: str) -> None:
        tree = ast.parse(source.strip(), mode="eval").body
        self.dump = ast.dump(tree)
        loads: set[str] = set()
        bound: set[str] = set()
        self.v: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                (bound if isinstance(node.ctx, ast.Store) else loads).add(node.id)
            elif isinstance(node, ast.Lambda):
                args = node.args
                bound |= {a.arg for a in args.posonlyargs + args.args + args.kwonlyargs}
            elif (key := _v_key(node)) is not None:
                self.v.add(key)
        self.free = loads - bound  # lambda and comprehension variables are bound
        self.reads = (self.free - LIBS) | self.v
        self.targets = _targets(tree)


def _targets(node: ast.AST) -> set[str]:
    """The values this side states directly: ``x``, ``v.x``, ``v["x"]``, or a list of them."""
    if isinstance(node, ast.Name) and node.id not in LIBS:
        return {node.id}
    if (key := _v_key(node)) is not None:
        return {key}
    if isinstance(node, (ast.List, ast.Tuple)):
        return {t for elt in node.elts for t in _targets(elt) if not isinstance(elt, (ast.List, ast.Tuple))}
    return set()


def _stores(target: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(target) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}


def defined(code: str) -> tuple[set[str], set[str], set[str]]:
    """(functions, every other name, imported names) that ``code`` binds at module level.

    Library names (``np``, ``pd``, ``plt``, ``v``) and builtins never count as the
    code's own, even when the code rebinds them.
    """
    funcs: set[str] = set()
    names: set[str] = set()
    imported: set[str] = set()

    def visit(stmts: list[ast.stmt]) -> None:
        for s in stmts:
            if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                funcs.add(s.name)
            elif isinstance(s, (ast.Import, ast.ImportFrom)):
                imported.update((a.asname or a.name).split(".")[0] for a in s.names)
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
    reserved = LIBS | BUILTINS
    return funcs - reserved, (names | funcs) - reserved, imported


def _fmt(names: set[str], prefix: str = "v.") -> str:
    return ", ".join(prefix + n for n in sorted(names))


def check_exam_py(exam_dir: Path, seed: int, references: Set[str] = frozenset()) -> list[str]:
    """The rules on ``exam.py``; ``references`` are the functions the Code items define
    (``build()`` may define its own versions of them, see ``_random_calls``)."""
    path = Path(exam_dir) / "exam.py"
    if not path.is_file():
        return ["exam.py: not found"]
    text = path.read_text(encoding="utf-8")
    problems = []
    m = _SEED_LINE.search(text)
    if m is None:
        problems.append("exam.py: no `SEED = <integer>` line at module level")
    elif int(m.group(1)) != seed:
        problems.append(f"exam.py: SEED = {m.group(1)} but spec.yaml seed = {seed}")
    problems += [
        f"exam.py line {lineno}: {what}: build() would give other values between runs, "
        "and forge render runs it again"
        for lineno, what in _varying(text)
    ]
    for lineno, line in enumerate(text.splitlines(), start=1):
        code = line.split("#", 1)[0]
        if _PY_RANDOM.search(code):
            problems.append(f"exam.py line {lineno}: the random module: use np.random.default_rng(SEED)")
    problems += [f"exam.py line {lineno}: {what}" for lineno, what in _random_calls(text, references)]
    return problems


_Aliases = tuple[frozenset[str], dict[str, str]]


def _random_aliases(tree: ast.Module) -> _Aliases:
    """The names ``exam.py`` gives numpy.random (``import numpy.random as npr``, ``from numpy
    import random``) and its functions (``from numpy.random import default_rng``)."""
    modules: set[str] = set()
    functions: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "numpy.random":
            functions.update({a.asname or a.name: a.name for a in node.names})
        elif isinstance(node, ast.ImportFrom) and node.module == "numpy":
            modules.update(a.asname or a.name for a in node.names if a.name == "random")
        elif isinstance(node, ast.Import):
            modules.update(a.asname for a in node.names if a.name == "numpy.random" and a.asname)
    return frozenset(modules), functions


def _np_random(node: ast.AST, aliases: _Aliases = (frozenset(), {})) -> str | None:
    """``f`` for a call ``np.random.f(...)`` (``numpy.random.f``, or ``f`` reached through
    ``aliases``), else None."""
    if not isinstance(node, ast.Call):
        return None
    if isinstance(node.func, ast.Name):
        return aliases[1].get(node.func.id)
    if not isinstance(node.func, ast.Attribute):
        return None
    owner = node.func.value
    if isinstance(owner, ast.Attribute) and owner.attr == "random" and isinstance(owner.value, ast.Name):
        return node.func.attr if owner.value.id in ("np", "numpy") else None
    if isinstance(owner, ast.Name) and owner.id in aliases[0]:
        return node.func.attr
    return None


def _is_none(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _seed_arg(call: ast.Call) -> ast.AST | None:
    """The seed (or generator) a seeding call is given: its first argument or ``seed=``."""
    if call.args:
        return call.args[0]
    return next((k.value for k in call.keywords if k.arg == "seed"), None)


def _seeds(node: ast.AST, aliases: _Aliases = (frozenset(), {})) -> bool:
    """``np.random.seed(x)``, ``default_rng(x)`` or ``RandomState(x)``: a seed or generator
    given (``None`` is none)."""
    if _np_random(node, aliases) not in _SEEDING:
        return False
    arg = _seed_arg(node)  # type: ignore[arg-type]
    return arg is not None and not _is_none(arg)


def _is_seed(arg: ast.AST | None) -> bool:
    return isinstance(arg, ast.Name) and arg.id == "SEED"


def _seed_parameters(tree: ast.Module, aliases: _Aliases) -> dict[str, tuple[int | None, str, bool]]:
    """Module-level functions (``build`` aside) that seed from one of their parameters:
    name -> (its position, or None when keyword-only; the parameter; whether it defaults
    to None)."""
    found: dict[str, tuple[int | None, str, bool]] = {}
    for fn in tree.body:
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or fn.name == "build":
            continue
        names = [a.arg for a in fn.args.posonlyargs + fn.args.args]
        defaults = dict(zip(names[len(names) - len(fn.args.defaults):], fn.args.defaults))
        defaults |= {a.arg: d for a, d in zip(fn.args.kwonlyargs, fn.args.kw_defaults) if d is not None}
        parameters = set(names) | {a.arg for a in fn.args.kwonlyargs}
        for node in _own_nodes(fn):
            arg = _seed_arg(node) if _np_random(node, aliases) in _SEEDING else None  # type: ignore[arg-type]
            if isinstance(arg, ast.Name) and arg.id in parameters:
                position = names.index(arg.id) if arg.id in names else None
                found[fn.name] = (position, arg.id, _is_none(defaults.get(arg.id)))
    return found


def _passes(call: ast.Call, position: int | None, parameter: str) -> ast.AST | None:
    """What ``call`` passes for ``parameter`` (at ``position``), if anything."""
    if position is not None and len(call.args) > position:
        return call.args[position]
    return next((k.value for k in call.keywords if k.arg == parameter), None)


def _random_calls(text: str, references: Set[str]) -> list[tuple[int, str]]:
    """(line, problem) for every ``np.random`` call that could change ``build()``'s values.

    Allowed: ``np.random.default_rng(SEED)`` (or ``seed=SEED``) anywhere; any call inside
    a function (other than ``build``) that seeds itself (``np.random.seed(x)``,
    ``default_rng(x)`` with ``x`` a parameter, say; never ``None``) or inside a function
    named like one a Code item defines: a reference solution, which the checks call and
    seed (``build()`` may define it at module level or inside itself, and return it).
    Refused: any other call, at module level, in ``build()`` or in another function, and
    ``build()`` (or module-level code) calling such an unseeded reference function, or a
    function seeding from a parameter without it (``seed=None``) or with ``None``.
    ``from numpy.random import default_rng`` and ``import numpy.random as npr`` are
    followed.
    """
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []  # forge verify reports it when it imports exam.py
    aliases = _random_aliases(tree)
    found: list[tuple[int, str]] = []
    unseeded: set[str] = set()  # reference functions drawing without a seed
    calls: list[tuple[ast.Call, list[ast.AST]]] = []

    def scope_seeds(fn: ast.AST) -> bool:
        return any(_seeds(n, aliases) for n in _own_nodes(fn))

    def visit(node: ast.AST, chain: list[ast.AST]) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            chain = [node, *chain]
        elif isinstance(node, ast.Call):
            calls.append((node, chain))
        for child in ast.iter_child_nodes(node):
            visit(child, chain)

    visit(tree, [])
    for call, chain in calls:
        name = _np_random(call, aliases)
        if name is None:
            continue
        if name == "default_rng" and len(call.args) + len(call.keywords) == 1 and _is_seed(_seed_arg(call)):
            continue
        functions = [fn for fn in chain if not _is_build(fn, tree)]
        if any(scope_seeds(fn) for fn in functions):
            continue
        refs = [fn.name for fn in functions if fn.name in references]  # type: ignore[attr-defined]
        if refs:
            unseeded.add(refs[-1])
            continue
        src = " ".join((ast.get_source_segment(text, call) or f"np.random.{name}(...)").split())
        found.append((
            call.lineno,
            f"{src}: draw build()'s randomness from np.random.default_rng(SEED); in another "
            "function, seed it inside or pass it a seed or a generator",
        ))
    seeded_by = _seed_parameters(tree, aliases)
    for call, chain in calls:
        if not (isinstance(call.func, ast.Name) and all(_is_build(fn, tree) for fn in chain)):
            continue
        if call.func.id in unseeded:
            found.append((
                call.lineno,
                f"build() calls {call.func.id}(), whose np.random calls are not seeded: its values would "
                "change between runs (seed it inside, or pass it a generator from default_rng(SEED))",
            ))
        elif call.func.id in seeded_by:
            position, parameter, none_default = seeded_by[call.func.id]
            given = _passes(call, position, parameter)
            if (given is None and none_default) or _is_none(given):
                found.append((
                    call.lineno,
                    f"build() calls {call.func.id}() with {parameter}=None: its np.random calls are not "
                    f"seeded and its values would change between runs (pass it SEED or a generator from "
                    "default_rng(SEED))",
                ))
    return sorted(set(found))


def _is_build(fn: ast.AST, tree: ast.Module) -> bool:
    return fn in tree.body and getattr(fn, "name", None) == "build"


def _own_nodes(fn: ast.AST) -> Iterator[ast.AST]:
    """The nodes of ``fn``'s own body: nested functions excluded (lambdas included)."""
    stack = list(ast.iter_child_nodes(fn))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            stack.extend(ast.iter_child_nodes(node))


def _is_set(node: ast.AST) -> bool:
    if isinstance(node, (ast.Set, ast.SetComp)):
        return True
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("set", "frozenset")


def _call_name(node: ast.Call) -> str | None:
    func = node.func
    return func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None


def _varying(text: str) -> list[tuple[int, str]]:
    """(line, what) for every source in ``text`` of values that change between runs."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []  # forge verify reports it when it imports exam.py
    found: list[tuple[int, str]] = []
    set_order = "iterating a set (its order follows string hashing: use sorted(...) or a list)"
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots = [a.name.split(".")[0] for a in node.names]
            found += [(node.lineno, _VARYING_MODULES[r]) for r in roots if r in _VARYING_MODULES]
        elif isinstance(node, ast.ImportFrom) and node.module:
            root = node.module.split(".")[0]
            if root in _VARYING_MODULES:
                found.append((node.lineno, _VARYING_MODULES[root]))
            elif root == "os" and any(a.name == "urandom" for a in node.names):
                found.append((node.lineno, "os.urandom"))
        elif isinstance(node, ast.Attribute) and node.attr == "urandom":
            found.append((node.lineno, "os.urandom"))
        elif isinstance(node, ast.Attribute) and node.attr in _CLOCK_CALLS:
            found.append((node.lineno, f".{node.attr}() (the clock)"))
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) and _is_set(node.iter):
            found.append((node.iter.lineno, set_order))
        elif isinstance(node, ast.Call) and _call_name(node) in _ORDERED_FROM:
            found += [(arg.lineno, set_order) for arg in node.args if _is_set(arg)]
    return sorted(set(found))


def code_functions(spec: ExamSpec) -> set[str]:
    """The functions the Code items' reference code defines (code that does not parse: none)."""
    names: set[str] = set()
    for _, it in item_numbers(spec):
        if isinstance(it, Code):
            try:
                names |= defined(it.code)[0]
            except SyntaxError:
                pass  # reported by check_spec
    return names


_PROPORTION = re.compile(r"%|\b(?:pourcentages?|pour\s+cent|taux|proportions?|percent|percentages?|rates?)\b")
_GIVEN_PERCENT = re.compile(r"\d[\d.,]*\s*(?:\\,|~|\\ )?\s*\\?%")  # 95 %, 12,5\,\%: a datum


def asks_for_proportion(text: str | None) -> bool:
    """Whether the last sentence of ``text`` (templates aside) asks for a rate, a proportion
    or a percentage (« en % », « taux », « proportion », « pourcentage »..., as words:
    "percentile" is not one); a number followed by « % » is a datum, not what is asked.
    The sit reads a key in [0, 1] in both forms then, and verify warns without ``answer_unit``."""
    plain = _SKIPPED.sub(" ", text or "").casefold().strip()
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", plain) if s.strip()]
    return bool(sentences) and bool(_PROPORTION.search(_GIVEN_PERCENT.sub(" ", sentences[-1])))


def percent_warnings(spec: ExamSpec, keys: dict[str, dict[str | None, float | None]]) -> list[str]:
    """Questions whose prompt asks for a proportion (``asks_for_proportion``, the rule the sit
    scores by), with a key in [0, 1] and no ``answer_unit``.

    ``keys`` are the verified values of the answer keys (``verify.evaluate_answers``): only
    ``forge verify`` knows them, so it is the one that reports this.
    """
    warnings = []
    for n, it in item_numbers(spec):
        if not isinstance(it, Question) or "answer_unit" in it.model_fields_set or not asks_for_proportion(it.prompt):
            continue
        if any(value is not None and 0 <= value <= 1 for value in keys.get(n, {}).values()):
            warnings.append(
                f"Question {n}: its prompt asks for a rate, a proportion or a percentage and its answer is in "
                "[0, 1]: say in the "
                "prompt which form is expected (0.125 or 12.5 %) and set answer_unit (fraction, percent "
                "or either)"
            )
    return warnings


def predates_marking(spec: ExamSpec) -> bool:
    """True when no item of ``spec`` sets ``marking``, ``hint`` or ``answer``: an exam
    written before they existed. As soon as one item sets one, every item needs them."""
    return not any(MARKING_KEYS & it.model_fields_set for _, it in item_numbers(spec))


def check_spec(spec: ExamSpec, blueprint: Blueprint | None = None, *, presence: bool = True) -> list[str]:
    """The rules on ``spec``; with ``blueprint``, also no pattern it marks ``out_of_scope``.

    ``presence=False`` leaves out the rules that each item has a marking, a hint and,
    numeric, an answer (``forge verify`` on an exam that ``predates_marking``).
    """
    problems: list[str] = []
    labelled = [(f"{it.kind.capitalize()} {n}", int(n.split(".")[0]), it) for n, it in item_numbers(spec)]
    if blueprint is not None:
        dropped = {p.id for p in blueprint.patterns if p.out_of_scope}
        problems += [
            f"{label}: pattern {it.pattern!r} is out of scope in the blueprint (the course no longer covers it)"
            for label, _, it in labelled
            if it.pattern in dropped
        ]
        problems += _scope_problems(spec, blueprint, labelled)
    code_funcs: dict[str, str] = {}  # function name -> the Code item defining it
    for label, _, it in labelled:
        if isinstance(it, Code):
            try:
                for f in defined(it.code)[0]:
                    code_funcs.setdefault(f, label)
            except SyntaxError as exc:
                problems.append(f"{label}: code is not valid Python ({exc.msg}, line {exc.lineno})")

    covered: dict[int, set[str]] = {i: set() for i in range(1, len(spec.exercises) + 1)}
    for label, i, it in labelled:
        problems += _check_item(label, it, code_funcs, covered[i], presence)
    checked = set().union(*covered.values())  # every value some check of the exam targets
    for label, _, it in labelled:
        if isinstance(it, Code):
            shown = set().union(*(printed(text) for text in _item_texts(it).values()))
            for name in it.values:
                if name not in shown:
                    problems.append(f"{label}: values lists v.{name}, which it does not print")
                elif name not in checked:
                    problems.append(f"{label}: values lists v.{name}, which no check of the exam targets")

    for i, ex in enumerate(spec.exercises, start=1):
        fields = [(f"Exercise {i} title", ex.title), (f"Exercise {i} intro", ex.intro)]
        for pos, it in enumerate(ex.body, start=1):
            if isinstance(it, Text):
                fields.append((f"Exercise {i} text (body item {pos})", it.body))
            elif isinstance(it, Figure):
                fields.append((f"Exercise {i} figure {it.path} caption", it.caption))
        for where, text in fields:
            problems += [f"{where}: << {s} >> has no | num(d), | int or | tex filter" for s in unfiltered(text)]
            problems += _typed_problems(where, text)
            missing = printed(text) - covered[i]
            if missing:
                problems.append(f"{where}: printed {_fmt(missing)} not covered by any check of exercise {i}")
    return problems


def _scope_problems(spec: ExamSpec, blueprint: Blueprint, labelled: list) -> list[str]:
    """The rules of ``spec.scope`` (none without one): each scope chapter is in the blueprint,
    and each item's pattern is from a scoped chapter and a scoped source (``spec.in_sources``:
    ``td`` takes every pattern the TD sheets practise)."""
    scope = spec.scope
    if scope is None:
        return []
    known = sorted({c.n for c in blueprint.chapters})
    problems = [
        f"scope: chapter {n} is not in the blueprint (chapters: {', '.join(map(str, known))})"
        for n in dict.fromkeys(scope.chapters)
        if n not in known
    ]
    patterns = {p.id: p for p in blueprint.patterns}
    for label, _, it in labelled:
        pattern = patterns.get(it.pattern)
        if pattern is None:
            continue
        if scope.chapters and pattern.chapter not in scope.chapters:
            problems.append(
                f"{label}: pattern {it.pattern!r} is from chapter {pattern.chapter}, outside the scope "
                f"(chapters {', '.join(map(str, scope.chapters))})"
            )
        if scope.sources and not in_sources(pattern, scope.sources):
            problems.append(f"{label}: pattern {it.pattern!r} is {outside_sources(pattern, scope.sources)}")
    return problems


def _item_texts(it: Question | Code) -> dict[str, str | None]:
    """The templated texts of an item, by name: prompt, solution, ref, trap, hint, marking lines."""
    texts = {"prompt": it.prompt, "solution": it.solution, "ref": it.ref, "trap": it.trap, "hint": it.hint}
    return texts | {f"marking {k}": m.for_ for k, m in enumerate(it.marking, start=1)}


def _check_item(
    label: str, it: Question | Code, code_funcs: dict[str, str], covered: set[str], presence: bool = True
) -> list[str]:
    problems: list[str] = []
    texts = _item_texts(it)
    for name, text in texts.items():
        problems += [f"{label} {name}: << {s} >> has no | num(d), | int or | tex filter" for s in unfiltered(text)]
        problems += _typed_problems(f"{label} {name}", text)
    if not (it.trap or "").strip():
        problems.append(f"{label}: no trap")
    if presence and not it.marking:
        problems.append(f"{label}: no marking (one line per point a marker awards)")
    if presence and not (it.hint or "").strip():
        problems.append(f"{label}: no hint")
    if presence and isinstance(it, Question) and it.numeric and not ((it.answer or "").strip() or it.answers):
        problems.append(
            f"{label}: numeric but no answer (the last value it asks for) "
            "nor answers (one per value, when it asks for several)"
        )

    funcs: set[str] = set()
    names: set[str] = set()
    imported: set[str] = set()
    if isinstance(it, Code):
        try:
            funcs, names, imported = defined(it.code)
        except SyntaxError:
            pass  # reported once in check_spec

    shown = set().union(*(printed(t) for t in texts.values()))
    if shown and isinstance(it, Question) and not it.numeric:
        problems.append(f"{label}: prints {_fmt(shown)} but numeric is not true")

    targets: set[str] = set()
    on_data = hand_made = False
    checks = [(f"{label} check {k}", check, True) for k, check in enumerate(it.checks, start=1)]
    if isinstance(it, Code):  # run by verify alone, without the code
        checks += [(f"{label} data check {k}", check, False) for k, check in enumerate(it.data_checks, start=1)]
    for where, check, with_code in checks:
        try:
            expr, expect = Side(check.expr), Side(check.expect)
        except SyntaxError as exc:
            problems.append(f"{where}: not a Python expression ({exc.msg})")
            continue
        expr_targets, expect_targets = expr.targets - names, expect.targets - names
        targets |= expr_targets | expect_targets
        if expr.dump == expect.dump:
            problems.append(f"{where}: expr and expect are identical")
        else:
            for t in sorted(expr_targets & expect.reads):
                problems.append(f"{where}: expect reads {t}, the value under check")
            for t in sorted(expect_targets & expr.reads):
                problems.append(f"{where}: expr reads {t}, the value under check")
        own = expect.free & names
        if own:
            problems.append(f"{where}: expect uses {_fmt(own, '')}, which the code defines")
        for f in sorted((expect.free & set(code_funcs)) - own):
            problems.append(f"{where}: expect uses {f}, defined by {code_funcs[f]}")
        if isinstance(it, Code) and not with_code:
            for f in sorted(expr.free & names):
                problems.append(f"{where}: expr uses {f}, which the code defines: data checks run without it")
        elif isinstance(it, Code):
            calls = expr.free & names
            if not calls:
                what = _fmt(names, "") or "the code defines nothing: write it as a function"
                problems.append(f"{where}: expr uses nothing the code defines ({what})")
            data = expr.free - names - imported - LIBS - BUILTINS
            if calls and (data or expr.v):
                on_data = True
            if calls and not (data or expr.v):
                hand_made = True
    covered |= targets

    missing = shown - targets - set(it.values if isinstance(it, Code) else ())
    if missing:
        problems.append(f"{label}: printed {_fmt(missing)} not covered by its checks")
    if isinstance(it, Code) and funcs:
        if not on_data:
            problems.append(f"{label}: no check on the exam data (a check calling the code on build values)")
        if not hand_made:
            problems.append(f"{label}: no hand-made edge case (a check calling the code on literal inputs only)")
    elif isinstance(it, Code) and len(it.checks) < 2:
        problems.append(f"{label}: defines no function: needs at least 2 independent checks")
    return problems


def selfcheck(exam_dir: Path, course_dir: Path | None = None) -> list[str]:
    """Every problem found in ``exam_dir``'s spec.yaml and exam.py; empty when clean.

    With ``course_dir``, its ``blueprint.json`` also rules out the patterns it marks
    ``out_of_scope`` (``forge verify`` always checks them).
    """
    import yaml

    exam_dir = Path(exam_dir)
    try:
        spec = load_spec(exam_dir / "spec.yaml")
    except (OSError, ValueError, yaml.YAMLError) as exc:  # the spec must load before the rest
        return [f"spec.yaml: {exc}"]
    blueprint = None
    if course_dir is not None:
        from forge.course import load_course

        try:
            blueprint = load_course(Path(course_dir)).blueprint
        except (OSError, ValueError, yaml.YAMLError) as exc:  # the course must load to check scope
            return [f"course {course_dir}: {exc}"]
        if blueprint is None:
            return [f"{Path(course_dir) / 'blueprint.json'} not found: cannot check out-of-scope patterns"]
    return check_exam_py(exam_dir, spec.seed, code_functions(spec)) + check_spec(spec, blueprint)


def selfcheck_warnings(exam_dir: Path, course_dir: Path | None = None) -> list[str]:
    """What selfcheck lists for confirmation without failing: typed integers
    (``integer_warnings``), a ``keep_with_next`` that keeps with nothing
    (``kept_with_nothing_warnings``), Code function names of other exams of the history next to
    ``exam_dir``, and with ``course_dir`` what ``forge.exam.material`` finds against the
    course's docs (reused wording, past function names, untaught library functions)."""
    import yaml

    from forge.exam.material import history_function_warnings, material_warnings

    exam_dir = Path(exam_dir)
    try:
        spec = load_spec(exam_dir / "spec.yaml")
    except (OSError, ValueError, yaml.YAMLError):
        return []  # selfcheck reports it
    warnings = integer_warnings(spec) + kept_with_nothing_warnings(spec)
    try:
        warnings += history_function_warnings(spec, exam_dir, exam_dir.resolve().parent / "history.json")
    except (OSError, ValueError) as exc:  # a broken history: say so, the rest still runs
        warnings.append(f"history: {exc}")
    if course_dir is not None:
        from forge.course import load_course

        try:
            warnings += material_warnings(spec, load_course(Path(course_dir)))
        except (OSError, ValueError, yaml.YAMLError):
            pass  # selfcheck reports a course that does not load
    return warnings
