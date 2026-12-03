"""Prose typography: French spacing, and punctuation kept next to the formula it follows.

Only prose is touched: markdown text tokens and plain-text titles. Code, maths and link
targets are other token types and never reach these functions.
"""

from __future__ import annotations

import re

from markdown_it import MarkdownIt
from markdown_it.rules_core import StateCore
from markdown_it.token import Token

NNBSP = " "  # narrow no-break space
_NBSP = (" ", NNBSP)
_HIGH = ";:!?"  # French "high" punctuation: a narrow no-break space before it
# after a punctuation mark, what makes it punctuation rather than part of a word
# ("a:b", "12:30", "http://" keep their colon tight)
_AFTER = set(")]}»”’\"'.,;:!?…*_")
_TRAILING = re.compile(rf"^[{NNBSP} ]?[,.;:!?)\]»…]+")


def _is_lang(lang: str | None, code: str) -> bool:
    return str(lang or "").split("-")[0].split("_")[0].lower() == code


def french_spacing(text: str, after_inline: bool = False, before_inline: bool = False) -> str:
    """Narrow no-break spaces before ``; : ! ?`` and ``»``, after ``«``.

    A space already there becomes the narrow no-break space; a no-break space already
    there is kept (no doubling). ``after_inline``: the text follows a formula, code or
    emphasis, so punctuation at its very start is preceded by a word. ``before_inline``:
    the text is followed by one, so a ``«`` at its very end gets its space.
    """
    out: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if ch in _HIGH or ch == "»":
            nxt = text[i + 1] if i + 1 < n else ""
            infix = ch != "»" and nxt != "" and not nxt.isspace() and nxt not in _AFTER
            prev = out[-1] if out else ("x" if after_inline else "")
            if infix or prev == "" or prev in _NBSP or prev in _HIGH or prev in "(«\n":
                out.append(ch)
            elif prev == " ":
                out[-1] = NNBSP
                out.append(ch)
            elif ch == "!" and prev.isdigit():  # 3! is a factorial
                out.append(ch)
            else:
                out += [NNBSP, ch]
            i += 1
            continue
        if ch == "«":
            out.append(ch)
            nxt = text[i + 1] if i + 1 < n else ""
            if nxt == " ":
                out.append(NNBSP)
                i += 2
                continue
            if nxt not in _NBSP and (nxt != "" or before_inline):
                out.append(NNBSP)
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def plain(text: str, lang: str | None) -> str:
    """A plain-text field (title, subtitle, source) with the language's typography."""
    return french_spacing(text) if _is_lang(lang, "fr") else text


def _html(content: str) -> Token:
    token = Token("html_inline", "", 0)
    token.content = content
    return token


def _join_soft_breaks(children: list[Token]) -> list[Token]:
    """A soft line break (a newline in the source) is a space the line may break at: before
    ``; : ! ?`` or ``»``, or after ``«``, it becomes the narrow no-break space instead."""
    out: list[Token] = []
    for k, tok in enumerate(children):
        if tok.type == "softbreak":
            nxt = children[k + 1] if k + 1 < len(children) else None
            prev = out[-1] if out else None
            if nxt is not None and nxt.type == "text" and nxt.content[:1] in (*_HIGH, "»"):
                nxt.content = NNBSP + nxt.content
                continue
            if prev is not None and prev.type == "text" and prev.content.endswith("«"):
                prev.content += NNBSP
                continue
        out.append(tok)
    return out


def typography_plugin(md: MarkdownIt, lang: str | None) -> None:
    """Add a core rule: French spacing in text tokens (``lang`` fr), and every inline
    formula wrapped with the punctuation right after it in a ``nobr`` span."""
    french = _is_lang(lang, "fr")

    def rule(state: StateCore) -> None:
        for block in state.tokens:
            if block.type != "inline" or not block.children:
                continue
            children = block.children
            if french:
                children = block.children = _join_soft_breaks(children)
                for k, tok in enumerate(children):
                    if tok.type != "text":
                        continue
                    before = children[k - 1].type if k else None
                    after = children[k + 1].type if k + 1 < len(children) else None
                    tok.content = french_spacing(
                        tok.content,
                        after_inline=before not in (None, "text", "softbreak", "hardbreak"),
                        before_inline=after not in (None, "softbreak", "hardbreak"),
                    )
            out: list[Token] = []
            k = 0
            while k < len(children):
                tok = children[k]
                nxt = children[k + 1] if k + 1 < len(children) else None
                tail = _TRAILING.match(nxt.content) if nxt is not None and nxt.type == "text" else None
                if tok.type.startswith("math_inline") and tail:
                    rest = Token("text", "", 0)
                    rest.content = nxt.content[tail.end() :]
                    glued = Token("text", "", 0)
                    glued.content = tail.group(0)
                    out += [_html('<span class="nobr">'), tok, glued, _html("</span>")]
                    if rest.content:
                        out.append(rest)
                    k += 2
                    continue
                out.append(tok)
                k += 1
            block.children = out

    md.core.ruler.push("forge_typography", rule)
