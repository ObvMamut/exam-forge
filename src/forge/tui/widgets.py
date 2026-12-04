"""The app's shared widgets: a yes/no question, a folder-or-file picker, a command's output."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import Button, DirectoryTree, Label, RichLog, Select, Static, Tree

from forge.sources.scan import SUFFIXES
from forge.tui.workspace import model_options


def model_select(model: str, id: str) -> Select[str]:
    """The model select: the presets, and ``model`` itself when it is another name (a full
    model name from the workspace file), wide enough to show it."""
    options = model_options(model)
    select: Select[str] = Select(options, value=model, allow_blank=False, id=id, classes="model", compact=True)
    longest = max(len(label) for label, _ in options)
    if longest > 8:  # the CSS width (14) fits "default" and the arrow
        select.styles.width = longest + 6
    return select


def live(widget: Widget) -> bool:
    """False once the app is closing: a worker that wakes up then (its command done) leaves
    the widgets, which are being removed, alone."""
    return widget.is_attached and widget.app.is_running


class ConfirmScreen(ModalScreen[bool]):
    """A question with a yes and a no button; dismissed with True for yes."""

    BINDINGS = [("escape", "dismiss(False)", "Cancel")]

    def __init__(self, title: str, text: str, yes: str, no: str = "Cancel") -> None:
        super().__init__()
        self._title, self._text, self._yes, self._no = title, text, yes, no

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(self._title, classes="dialog-title")
            yield Static(self._text, classes="dialog-text")
            with Horizontal(classes="dialog-buttons"):
                yield Button(self._yes, variant="primary", id="yes")
                yield Button(self._no, id="no")

    @on(Button.Pressed, "#yes")
    def _yes_pressed(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#no")
    def _no_pressed(self) -> None:
        self.dismiss(False)


class SourceTree(DirectoryTree):
    """Folders, PDFs and notebooks; hidden entries left out. The folder itself is not a line:
    the cursor starts on its first child (never the workspace root, which is no source)."""

    def __init__(self, path: str | Path, **kwargs: Any) -> None:
        super().__init__(path, **kwargs)
        self.show_root = False

    def on_tree_node_expanded(self, event: Tree.NodeExpanded[Any]) -> None:
        if event.node is self.root and self.cursor_line < 0 and self.root.children:  # loaded: first child
            self.cursor_line = 0

    def filter_paths(self, paths: Iterable[Path]) -> Iterable[Path]:
        return [p for p in paths if not p.name.startswith(".") and (p.is_dir() or p.suffix.lower() in SUFFIXES)]


class BrowseScreen(ModalScreen[Path | None]):
    """Pick a folder or a file; dismissed with its path, or None."""

    BINDINGS = [("escape", "dismiss(None)", "Cancel"), ("backspace", "up", "Up one folder")]

    def __init__(self, title: str, start: Path) -> None:
        super().__init__()
        self._title, self._start = title, Path(start)

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog browse"):
            yield Label(self._title, classes="dialog-title")
            yield Static(str(self._start), id="browse-where", classes="dim")
            yield SourceTree(self._start, id="browse-tree")
            yield Static("Enter opens a folder; Add takes the folder or file under the cursor.",
                         classes="dim")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Add", variant="primary", id="browse-add")
                yield Button("Up one folder", id="browse-up")
                yield Button("Cancel", id="browse-cancel")

    def on_mount(self) -> None:
        self.query_one(SourceTree).focus()

    def action_up(self) -> None:
        tree = self.query_one(SourceTree)
        parent = Path(tree.path).resolve().parent
        tree.path = parent
        self.query_one("#browse-where", Static).update(str(parent))

    @on(Button.Pressed, "#browse-up")
    def _up_pressed(self) -> None:
        self.action_up()

    @on(Button.Pressed, "#browse-add")
    def _add_pressed(self) -> None:
        node = self.query_one(SourceTree).cursor_node
        self.dismiss(node.data.path if node is not None and node.data is not None else Path(self.query_one(SourceTree).path))

    @on(Button.Pressed, "#browse-cancel")
    def _cancel_pressed(self) -> None:
        self.dismiss(None)


class OutputLog(RichLog):
    """A command's output, line by line: plain text (no markup), wrapped; ``output`` keeps the lines."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(wrap=True, markup=False, highlight=False, max_lines=5000, **kwargs)
        self.output: list[str] = []

    def add(self, line: str) -> None:
        self.output.append(line)
        self.write(Text(line))

    def reset(self) -> None:
        self.output.clear()
        self.clear()
