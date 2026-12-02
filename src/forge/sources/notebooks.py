"""Jupyter notebook to plain text, outputs dropped."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

FENCE = "```"


def _source(cell: dict) -> str:
    src = cell.get("source", "")
    return src if isinstance(src, str) else "".join(src)


def nb_to_text(nb: Path) -> str:
    """Markdown cells verbatim, code cells fenced as python, outputs dropped."""
    data = json.loads(Path(nb).read_text(encoding="utf-8"))
    parts: list[str] = []
    for cell in data.get("cells", []):
        text = _source(cell).rstrip("\n")
        kind = cell.get("cell_type")
        if kind == "code":
            parts.append(f"{FENCE}python\n{text}\n{FENCE}")
        elif kind in ("markdown", "raw"):
            parts.append(text)
    return "\n\n".join(parts) + "\n"


def _cmd_nb2txt(args: argparse.Namespace) -> int:
    text = nb_to_text(args.ipynb)
    if args.output is None:
        print(text, end="")
    else:
        args.output.write_text(text, encoding="utf-8")
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("nb2txt", help="convert a notebook to text (outputs dropped)")
    p.add_argument("ipynb", type=Path)
    p.add_argument("-o", "--output", type=Path, default=None, help="write here instead of stdout")
    p.set_defaults(func=_cmd_nb2txt)
