"""The History tab: the exams of ``exams/history.json``, newest first; Enter opens the folder."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from textual import on
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import DataTable, Static

from forge.exam.history import DEFAULT_HISTORY, HistoryEntry, load_entries
from forge.run import short_count

if TYPE_CHECKING:
    from forge.tui.app import ExamForgeApp

COLUMNS = ("Date", "Kind", "Difficulty", "Chapters", "Sat", "Tokens in/out", "Minutes")


def _date(created: str) -> str:
    try:
        return datetime.fromisoformat(created).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return created


def history_row(entry: HistoryEntry) -> tuple[str, ...]:
    """One row: date, kind, ``dN/scale``, chapters, sat, tokens, minutes ("" when unknown)."""
    tokens = entry.tokens
    total_in = tokens.get("input", 0) + tokens.get("cache_read", 0) + tokens.get("cache_creation", 0)
    return (
        _date(entry.created),
        entry.kind,
        f"d{entry.difficulty}/{entry.scale}",
        ",".join(map(str, entry.chapters)) or "all",
        "planned" if entry.planned else "yes" if entry.sat else "no",
        f"{short_count(total_in)} / {short_count(tokens.get('output', 0))}" if tokens else "",
        f"{entry.seconds / 60:.1f}" if entry.seconds is not None else "",
    )


class HistoryPane(Vertical):
    """The history table."""

    app: ExamForgeApp

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.dirs: list[str] = []

    def compose(self) -> ComposeResult:
        yield Static(id="history-status")
        yield DataTable(id="history-table", cursor_type="row")

    def on_mount(self) -> None:
        self.query_one(DataTable).add_columns(*COLUMNS)
        self.reload()

    @property
    def path(self) -> Path:
        return self.app.workspace.root / DEFAULT_HISTORY

    def reload(self) -> None:
        table = self.query_one(DataTable)
        table.clear()
        status = self.query_one("#history-status", Static)
        try:
            entries = load_entries(self.path)
        except (OSError, ValueError) as exc:
            status.update(f"{DEFAULT_HISTORY}: {' '.join(str(exc).split())}")
            return
        self.dirs = [entry.dir for entry in reversed(entries)]  # by row
        for entry in reversed(entries):
            table.add_row(*history_row(entry))
        status.update(f"{len(entries)} exams in {DEFAULT_HISTORY} · Enter opens the exam's folder" if entries
                      else f"No exam yet in {DEFAULT_HISTORY}: generate one in the Exams tab.")

    @on(DataTable.RowSelected)
    def _open(self, event: DataTable.RowSelected) -> None:
        if 0 <= event.cursor_row < len(self.dirs):
            self.app.open(self.path.parent / self.dirs[event.cursor_row])
