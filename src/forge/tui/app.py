"""The terminal app: ``exam-forge`` (or ``forge tui``) in a course workspace.

Three tabs: Sources (the course's files and the course index), Exams (the form, Generate,
the result) and History. One ``forge run`` at a time: ``running`` is true while one goes,
and every button that would start another is disabled. The app reads ``course.yaml``,
``blueprint.json``, ``history.json`` and an exam's logs for display; everything it does is a
``forge`` subprocess (``runner``).
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.reactive import reactive
from textual.theme import Theme
from textual.widgets import Footer, Header, Select, TabbedContent, TabPane, Tabs

from forge.course import Course, load_course
from forge.tui import runner
from forge.tui.exams import ExamsPane
from forge.tui.history import HistoryPane
from forge.tui.sources import SourcesPane
from forge.tui.widgets import ConfirmScreen
from forge.tui.workspace import Workspace

# Textual's dark theme with one accent: the blue of its primary everywhere it would use orange
# or green for decoration (footer keys, a switch that is on); warnings and errors keep theirs.
THEME = Theme(name="exam-forge", primary="#0178D4", secondary="#004578", accent="#0178D4", success="#0178D4",
              warning="#ffa62b", error="#ba3c5b", dark=True)


class ExamForgeApp(App[None]):
    CSS_PATH = Path(__file__).with_name("app.tcss")
    TITLE = "exam-forge"
    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit", priority=True),
        Binding("f1", "tab('sources')", "Sources"),
        Binding("f2", "tab('exams')", "Exams"),
        Binding("f3", "tab('history')", "History"),
        Binding("ctrl+g", "generate", "Generate"),
    ]

    running: reactive[bool] = reactive(False)

    def __init__(self, workspace: Workspace) -> None:
        super().__init__()
        self.register_theme(THEME)
        self.theme = THEME.name
        self.workspace = workspace
        self.course: Course | None = None
        self.course_error: str | None = None
        self.load_course()

    def load_course(self) -> None:
        """Read the course pack again (after a build)."""
        self.course, self.course_error = None, None
        course_dir = self.workspace.course_dir
        if not (course_dir / "course.yaml").is_file():
            return
        try:
            self.course = load_course(course_dir)
        except (OSError, ValueError, yaml.YAMLError) as exc:
            self.course_error = f"cannot be read: {' '.join(str(exc).split())[:300]}"

    def compose(self) -> ComposeResult:
        yield Header()
        ready = self.course is not None and self.course.blueprint is not None
        with TabbedContent(initial="exams" if ready else "sources", id="tabs"):
            with TabPane("Sources", id="sources"):
                yield SourcesPane(id="sources-pane")
            with TabPane("Exams", id="exams"):
                yield ExamsPane(id="exams-pane")
            with TabPane("History", id="history"):
                yield HistoryPane(id="history-pane")
        yield Footer()

    def on_mount(self) -> None:
        self.sub_title = str(self.workspace.root)

    # --- shared by the tabs -----------------------------------------------------------

    def save_workspace(self) -> None:
        try:
            self.workspace.save()
        except OSError as exc:
            self.notify(f"{self.workspace.file} not saved: {exc}", severity="error")

    def set_model(self, model: str) -> None:
        """The model both tabs show; saved in the workspace."""
        if model == self.workspace.model:
            return
        self.workspace.model = model
        self.save_workspace()
        for select in self.query("#sources-model, #exam-model").results(Select):
            if select.value != model:
                select.value = model

    def open(self, path: Path) -> None:
        if not path.exists():
            self.notify(f"{path} does not exist", severity="warning")
            return
        try:
            runner.open_path(path)
        except OSError as exc:
            self.notify(f"cannot open {path}: {exc}", severity="error")

    async def course_built(self) -> None:
        """After a build: the Exams tab's kinds, chapters and sources again."""
        self.load_course()
        await self.query_one(ExamsPane).refresh_course()

    def exam_finished(self) -> None:
        self.query_one(HistoryPane).reload()

    # --- actions ----------------------------------------------------------------------

    def action_tab(self, tab: str) -> None:
        tabs = self.query_one(TabbedContent)
        # The tab row takes the focus first: a widget of the old tab that kept it would, once
        # hidden, hand it to its neighbour there, and that tab would come back.
        tabs.query_one(Tabs).focus()
        tabs.active = tab

    def action_generate(self) -> None:
        """Generate from the Exams tab's form, wherever the form is scrolled (at 80x24 the
        button is below the fold)."""
        self.action_tab("exams")
        self.query_one(ExamsPane).start()

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        if event.pane.id == "history":
            self.query_one(HistoryPane).reload()

    def _active_run(self) -> runner.Run | None:
        for pane in (self.query_one(ExamsPane), self.query_one(SourcesPane)):
            if pane.run is not None and pane.run.running:
                return pane.run
        return None

    async def action_quit(self) -> None:
        run = self._active_run()
        if run is None:
            self.exit()
            return

        async def answered(yes: bool | None) -> None:
            if yes and run.running:
                run.cancel()
                self.notify("Cancelling the run before quitting…")
                await run.wait()
            if yes:
                self.exit()

        self.push_screen(
            ConfirmScreen("A run is going", "Quitting cancels it: claude is stopped and the exam's reservation "
                          "removed. Quit anyway?", "Cancel the run and quit", "Keep running"),
            answered,
        )


def run(root: Path) -> int:
    """Open the app in ``root``; 1 (one line on stderr) when its workspace file is not one."""
    try:
        workspace = Workspace.load(root)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    ExamForgeApp(workspace).run()
    return 0
