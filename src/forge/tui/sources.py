"""The Sources tab: where the course's files are, what is new, and building the course index.

The files of each role are listed by ``forge sources scan --json``; **Build course index**
runs ``forge run ingest`` with the roles, then ``forge index build``. A pack built before
``forge sources record`` existed has a blueprint and no ``sources/inputs.json``: every file
scans as ``new``, and a Build would read the whole course again. The tab says so and offers
**Mark the current files as indexed** (``forge sources record``) in its place.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, Any

from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, ContentSwitcher, DataTable, Input, Label, Select, Static

from forge.blueprint import Blueprint
from forge.run import summary_line
from forge.sources.scan import inputs_file
from forge.tui import runner
from forge.tui.widgets import BrowseScreen, ConfirmScreen, OutputLog, live, model_select
from forge.tui.workspace import ROLES

if TYPE_CHECKING:
    from forge.tui.app import ExamForgeApp

ROLE_LABELS = {"lectures": "Lectures", "exams": "Past exams", "td": "TD sheets"}
ROLE_HINTS = {
    "lectures": "notes, slides, labs",
    "exams": "past papers and their corrections",
    "td": "TD exercise sheets and their corrections",
}
SOURCE_NAMES = {"exams": "past exams", "slides": "lectures", "td": "TD sheets"}  # Pattern.source
SEPARATOR = ";"


def split_paths(text: str) -> list[str]:
    """The paths of an input field: separated by ``;``, blanks dropped."""
    return [part.strip() for part in text.split(SEPARATOR) if part.strip()]


def join_paths(paths: list[str]) -> str:
    return f"{SEPARATOR} ".join(paths)


def pack_line(blueprint: Blueprint) -> str:
    """``3 chapters, 12 patterns (10 from past exams, 2 from lectures)``."""
    counts = Counter(p.source for p in blueprint.patterns)
    parts = [f"{counts[s]} from {name}" for s, name in SOURCE_NAMES.items() if counts[s]]
    return (f"{len(blueprint.chapters)} chapters, {len(blueprint.patterns)} patterns"
            + (f" ({', '.join(parts)})" if parts else ""))


def pack_summary(blueprint: Blueprint) -> str:
    """The pack line, then each chapter with its title and its patterns."""
    per_chapter = Counter(p.chapter for p in blueprint.patterns)
    lines = [pack_line(blueprint)]
    lines += [f"  {c.n:>2}. {c.title} ({per_chapter[c.n]} patterns)" for c in blueprint.chapters]
    return "\n".join(lines)


def run_summary(run_file: Path | None) -> str | None:
    """The tokens line of a run's ``run.json`` (or ``run-ingest.json``), if it can be read."""
    if run_file is None:
        return None
    try:
        run = json.loads(run_file.read_text(encoding="utf-8"))
        return summary_line(run.get("tokens") or {}, run.get("seconds"))
    except (OSError, ValueError, AttributeError):
        return None


class SourcesPane(Vertical):
    """The three roles, the scan table, Build and its log."""

    app: ExamForgeApp

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.entries: list[dict[str, str]] = []
        self.scan_error: str | None = None
        self.run: runner.Run | None = None

    def compose(self) -> ComposeResult:
        ws = self.app.workspace
        for role in ROLES:
            with Horizontal(classes="field role"):
                yield Label(ROLE_LABELS[role], classes="field-label")
                yield Input(join_paths(getattr(ws, role)), placeholder=ROLE_HINTS[role], id=f"in-{role}",
                            compact=True)
                yield Button("Browse", id=f"browse-{role}", classes="browse", compact=True)
        with Horizontal(classes="field pack"):
            yield Label("Course pack", classes="field-label")
            yield Static(id="pack-line", classes="grow")
        with Horizontal(classes="field"):
            yield Label("Model", classes="field-label")
            yield model_select(ws.model, "sources-model")
            yield Static("the model Build course index runs on", classes="dim grow note")
        yield Static(id="scan-status")
        with Horizontal(classes="buttons"):
            yield Button("Build course index", variant="primary", id="build", compact=True)
            yield Button("Mark the current files as indexed", id="mark", compact=True)
            yield Button("Rescan", id="rescan", compact=True)
            yield Button("Show files", id="show-files", compact=True)
            yield Button("Cancel", id="cancel-build", compact=True)
        with ContentSwitcher(initial="scan-table", id="sources-switcher"):
            yield DataTable(id="scan-table", cursor_type="row")
            with Vertical(id="build-panel"):
                yield OutputLog(id="build-log")
                yield Static(id="build-summary")

    def on_mount(self) -> None:
        table = self.query_one("#scan-table", DataTable)
        table.add_columns("Status", "Role", "File")
        self.watch(self.app, "running", lambda _: self.update_state())
        self.refresh_pack()
        self.scan()

    # --- state ------------------------------------------------------------------------

    @property
    def legacy(self) -> bool:
        """A pack built before its inputs were recorded: blueprint, no inputs.json."""
        course_dir = self.app.workspace.course_dir
        return (course_dir / "blueprint.json").is_file() and not inputs_file(course_dir).is_file()

    def counts(self) -> Counter[str]:
        return Counter(e["status"] for e in self.entries)

    def refresh_pack(self) -> None:
        ws, course = self.app.workspace, self.app.course
        where = f"{ws.course}/:"
        if self.app.course_error:
            text = f"{where} {self.app.course_error}"
        elif course is None:
            text = f"{where} none yet: Build makes it"
        elif course.blueprint is None:
            text = f"{where} no blueprint yet: Build makes it"
        else:
            text = f"{where} {pack_line(course.blueprint)}"
        self.query_one("#pack-line", Static).update(text)

    def update_state(self) -> None:
        """The status line and which buttons show, from the scan and the run state."""
        running = self.app.running
        mine = self.run is not None and self.run.running
        counts = self.counts()
        pending = counts["new"] + counts["changed"] + counts["removed"]
        has_pack = (self.app.workspace.course_dir / "blueprint.json").is_file()
        if not self.app.workspace.roles():
            status = ("Give the folders or files of your lectures, past exams and TD sheets: Browse adds one, "
                      "or type them, separated by ;")
        elif self.scan_error:
            status = self.scan_error
        elif self.legacy and self.entries:
            status = (f"This course pack was built before exam-forge recorded its files, so its {len(self.entries)} "
                      "files show as new. If it was built from these files, mark them as indexed: a Build would read the "
                      "whole course again (a large part of a weekly usage limit).")
        elif has_pack and not pending:
            status = f"Up to date: the course index covers these {len(self.entries)} files."
        else:
            status = ", ".join(f"{counts[s]} {s}" for s in ("new", "changed", "unchanged", "removed") if counts[s])
            status = (status or "No PDF or notebook found") + (": Build course index reads the new and changed files."
                                                              if pending else ".")
        self.query_one("#scan-status", Static).update(status)
        legacy = self.legacy and bool(self.entries)
        build = self.query_one("#build", Button)
        build.disabled = running or not pending or bool(self.scan_error)
        build.variant = "default" if legacy else "primary"
        mark = self.query_one("#mark", Button)
        mark.display = legacy
        mark.disabled = running
        mark.variant = "primary" if legacy else "default"
        self.query_one("#rescan", Button).disabled = running
        self.query_one("#cancel-build", Button).display = mine
        switcher = self.query_one("#sources-switcher", ContentSwitcher)
        self.query_one("#show-files", Button).display = switcher.current == "build-panel" and not mine
        for role in ROLES:
            self.query_one(f"#browse-{role}", Button).disabled = running
            self.query_one(f"#in-{role}", Input).disabled = running

    # --- the roles --------------------------------------------------------------------

    def set_paths(self, role: str, paths: list[str]) -> None:
        """The role's paths become ``paths``, but those the workspace refuses (``refusal``: the
        workspace itself, the course pack, the generated exams), each with a notice."""
        ws = self.app.workspace
        kept = []
        for path in paths:
            why = ws.refusal(path)
            if why:
                self.app.notify(why, title="Not a source", severity="warning")
            else:
                kept.append(path)
        self.query_one(f"#in-{role}", Input).value = join_paths(kept)
        if kept == getattr(ws, role):
            return
        setattr(ws, role, kept)
        self.app.save_workspace()
        self.scan()

    @on(Input.Submitted)
    @on(Input.Blurred)
    def _paths_entered(self, event: Input.Submitted | Input.Blurred) -> None:
        if event.input.id and event.input.id.startswith("in-"):
            self.set_paths(event.input.id[3:], split_paths(event.input.value))

    @on(Button.Pressed, ".browse")
    def _browse(self, event: Button.Pressed) -> None:
        role = (event.button.id or "")[len("browse-"):]
        if role not in ROLES:
            return

        def picked(path: Path | None) -> None:
            if path is not None:
                shown = self.app.workspace.shown(path)
                current = split_paths(self.query_one(f"#in-{role}", Input).value)
                self.set_paths(role, current + ([shown] if shown not in current else []))

        self.app.push_screen(BrowseScreen(f"Add to {ROLE_LABELS[role]}", self.app.workspace.root), picked)

    @on(Select.Changed, "#sources-model")
    def _model_changed(self, event: Select.Changed) -> None:
        if isinstance(event.value, str):
            self.app.set_model(event.value)

    # --- scan -------------------------------------------------------------------------

    @work(exclusive=True, group="scan")
    async def scan(self) -> None:
        ws = self.app.workspace
        self.entries, self.scan_error = [], None
        if ws.roles():
            command = ["forge", "sources", "scan", "--course", ws.course, *ws.role_args(), "--json"]
            code, out, err = await runner.capture(command, ws.root)
            if code == 0:
                try:
                    self.entries = json.loads(out)
                except ValueError:
                    self.scan_error = "forge sources scan printed no JSON"
            else:
                self.scan_error = runner.first_error(err, f"forge sources scan failed (exit {code})")
            if not live(self):
                return
        table = self.query_one("#scan-table", DataTable)
        table.clear()
        for e in self.entries:
            table.add_row(e["status"], ROLE_LABELS.get(e["role"], e["role"]), e["path"])
        self.update_state()

    @on(Button.Pressed, "#rescan")
    def _rescan(self) -> None:
        self.scan()

    @on(Button.Pressed, "#show-files")
    def _show_files(self) -> None:
        self.query_one("#sources-switcher", ContentSwitcher).current = "scan-table"
        self.update_state()

    # --- mark as indexed --------------------------------------------------------------

    @on(Button.Pressed, "#mark")
    def _mark(self) -> None:
        text = (f"Record the {len(self.entries)} files listed as the ones the course pack in "
                f"{self.app.workspace.course}/ was built from (forge sources record). The next Build then reads only "
                "the files added or changed after today. Nothing is sent to Claude.")
        self.app.push_screen(ConfirmScreen("Mark the current files as indexed?", text, "Mark as indexed"),
                             lambda yes: self.mark() if yes else None)

    @work(group="run")
    async def mark(self) -> None:
        ws = self.app.workspace
        command = ["forge", "sources", "record", "--course", ws.course, *ws.role_args()]
        self.app.running = True
        try:
            code, _, err = await runner.capture(command, ws.root)
        finally:
            self.app.running = False
        if not live(self):
            return
        if code == 0:
            self.app.notify("The current files are marked as indexed.")
        else:
            self.app.notify(runner.first_error(err, f"forge sources record failed (exit {code})"), severity="error")
        self.scan()

    # --- build ------------------------------------------------------------------------

    @on(Button.Pressed, "#build")
    def _build(self) -> None:
        counts = self.counts()
        text = (f"Claude reads the {counts['new']} new and {counts['changed']} changed files"
                + (f" and drops the {counts['removed']} removed ones" if counts["removed"] else "")
                + " and updates the course pack (a headless ingest), then the search index is rebuilt. "
                "This runs on your Claude Code subscription: a whole course takes a large part of a weekly "
                "usage limit, and can take an hour.")
        self.app.push_screen(ConfirmScreen("Build the course index?", text, "Build"),
                             lambda yes: self.build() if yes else None)

    def _log(self, line: str) -> None:
        if live(self):
            self.query_one("#build-log", OutputLog).add(line)

    @work(group="run")
    async def build(self) -> None:
        ws = self.app.workspace
        self.query_one("#sources-switcher", ContentSwitcher).current = "build-panel"
        self.query_one("#build-log", OutputLog).reset()
        summary = self.query_one("#build-summary", Static)
        summary.update("")
        ingest = ["forge", "run", *([f"--model={ws.model}"] if ws.model else []), "ingest", *ws.role_args(),
                  *ws.course_args()]
        self.app.running = True
        run_file: Path | None = None
        try:
            code, run_file = await self._stream(ingest)
            if code == 0:
                code, _ = await self._stream(["forge", "index", "build", "--course", ws.course])
        except OSError as exc:  # forge could not start
            self._log(f"error: {exc}")
            code = 1
        finally:
            self.app.running = False
        if not live(self):
            return
        await self.app.course_built()
        self.refresh_pack()
        tokens = run_summary(run_file)
        course = self.app.course
        if code == 0 and course is not None and course.blueprint is not None:
            text = "Course index built: " + pack_summary(course.blueprint)
        elif code == runner.CANCELLED:
            text = "Cancelled: claude was stopped; the pack keeps what the ingest had written."
        else:
            text = f"The build stopped (exit {code}): see the log above."
        summary.update(text + (f"\n{tokens}" if tokens else ""))
        self.scan()

    async def _stream(self, command: list[str]) -> tuple[int, Path | None]:
        run = runner.Run(command, self.app.workspace.root)
        self.run = run
        self._log(f"$ {run.text}")
        code = await run.stream(self._log, self.update_state)
        if live(self):
            self.update_state()
        return code, run.run_file

    @on(Button.Pressed, "#cancel-build")
    def _cancel(self) -> None:
        if self.run is not None:
            self.run.cancel()
            self._log("Cancelling: forge run stops claude (this can take a few seconds)…")
