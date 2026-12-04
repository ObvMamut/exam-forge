"""The Exams tab: the form, the exact ``forge run exam`` command it makes, the run and its result.

**Generate** runs ``exam_command(form)`` and streams its lines; **Cancel** sends SIGTERM to
``forge run`` (``runner.Run.cancel``). At the end the result card reads the ``run.json`` the
run named on its last line (``run: <path>``), the first line of ``verify.log`` and the counts
line of ``sit.log``.
"""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Checkbox, ContentSwitcher, Input, Label, Select, Static, Switch, TextArea

from forge.course import Course, course_warnings, level_text
from forge.exam.spec import in_sources
from forge.run import summary_line
from forge.tui import runner
from forge.tui.widgets import OutputLog, live, model_select
from forge.tui.workspace import DEFAULT_COURSE

if TYPE_CHECKING:
    from forge.tui.app import ExamForgeApp

SOURCES = ("exams", "td", "slides")  # Pattern.source, in the order the form shows them
SOURCE_LABELS = {"exams": "Past exams", "td": "TD sheets: patterns practised in the TD sheets", "slides": "Lectures"}
SCALE = 10
DEFAULT_DIFFICULTY = 5
SIT_NOTE = "(writing; the blind sit is not counted)"
_SIT_COUNTS = re.compile(r"^\d+ items?: ")
PDFS = (("sujet", "sujet.pdf"), ("corrigé", "corrige.pdf"), ("indices", "indices.pdf"))


@dataclass
class ExamForm:
    """What the Exams tab asks; ``chapters`` and ``sources`` empty mean all of them."""

    kind: str
    difficulty: int = DEFAULT_DIFFICULTY
    chapters: list[int] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    instructions: str = ""
    sit: bool = True
    model: str = ""
    seed: int | None = None
    course: str = DEFAULT_COURSE


def exam_command(form: ExamForm) -> list[str]:
    """``forge run [--model=M] exam <kind> -d N [--course DIR] [--chapters 1,2]
    [--sources exams,td] [--instructions TEXT] [--seed S] [--no-sit]``, one argument per
    item (no shell: the instructions stay one argument whatever they hold; their lines and
    spaces are joined into one line)."""
    if not 1 <= form.difficulty <= SCALE:
        raise ValueError(f"difficulty {form.difficulty} is not in 1..{SCALE}")
    command = ["forge", "run", *([f"--model={form.model}"] if form.model else []),
               "exam", form.kind, "-d", str(form.difficulty)]
    if form.course != DEFAULT_COURSE:
        command += ["--course", form.course]
    if form.chapters:
        command += ["--chapters", ",".join(str(n) for n in sorted(set(form.chapters)))]
    if form.sources:
        command += ["--sources", ",".join(s for s in SOURCES if s in form.sources)]
    instructions = " ".join(form.instructions.split())
    if instructions:
        command += ["--instructions", instructions]
    if form.seed is not None:
        command += ["--seed", str(form.seed)]
    if not form.sit:
        command.append("--no-sit")
    return command


def failed_title(code: int, log: list[str]) -> str:
    """The title of a run that wrote no ``run.json``: when claude ended well (exit 0), that no
    exam was written; else why the run failed, from forge run's last ``error:`` line, and
    its line on recovering a verified exam (``forge history add``) when it printed one."""
    if code == 0:
        return "No exam was written: the skill's report above says why."
    errors = [line[len("error: "):] for line in log if line.startswith("error: ")]
    title = f"The run failed: {errors[-1]}" if errors else f"The run failed (exit {code}): see the log."
    recovery = [line for line in log if line.startswith("the exam in ") and " is verified: " in line]
    return f"{title}\n{recovery[-1]}" if recovery else title


def first_line(path: Path) -> str | None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    return lines[0].strip() if lines else ""


def sit_counts(path: Path) -> str | None:
    """``20 items: 19 match, 0 mismatch, 1 review`` from a ``sit.log``."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    return next((line.strip() for line in text.splitlines() if _SIT_COUNTS.match(line)), None)


def result_lines(run_file: Path, sit: bool, shown: str) -> list[str]:
    """The result card's text for the exam whose ``run.json`` is ``run_file`` (its folder
    written ``shown``)."""
    folder = run_file.parent
    try:
        run = json.loads(run_file.read_text(encoding="utf-8"))
        model = f" ({run['model']})" if run.get("model") else ""
        tokens = f"{summary_line(run.get('tokens') or {}, run.get('seconds'))} {SIT_NOTE}"
    except (OSError, ValueError, AttributeError) as exc:
        model, tokens = "", f"tokens: unknown ({run_file.name}: {exc})"
    verify = first_line(folder / "verify.log")
    counts = sit_counts(folder / "sit.log")
    return [
        f"Exam folder: {shown}{model}",
        f"verify: {verify}" if verify else "verify: no verify.log",
        f"blind sit: {counts}" if counts else "blind sit: " + ("no sit.log" if sit else "skipped"),
        tokens,
    ]


class ExamsPane(Vertical):
    """The form, or the run's log and result card."""

    app: ExamForgeApp

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.difficulty = DEFAULT_DIFFICULTY
        self.run: runner.Run | None = None
        self.result_folder: Path | None = None

    def compose(self) -> ComposeResult:
        with ContentSwitcher(initial="exam-form", id="exam-switcher"):
            with VerticalScroll(id="exam-form"):
                yield Static(id="exam-notice")
                with Horizontal(classes="field"):
                    yield Label("Kind", classes="field-label")
                    yield Select([], allow_blank=True, prompt="no course pack", id="kind", compact=True)
                with Horizontal(classes="field top"):
                    yield Label("Chapters", classes="field-label")
                    with Vertical(id="chapters", classes="checks"):
                        yield Static("None ticked: every chapter.", classes="dim")
                with Horizontal(classes="field top"):
                    yield Label("Draw from", classes="field-label")
                    with Vertical(id="sources", classes="checks"):
                        yield Static("None ticked: every source.", classes="dim")
                with Horizontal(classes="field"):
                    yield Label("Difficulty", classes="field-label")
                    yield Button("−", id="d-minus", classes="step", compact=True)
                    yield Label(f"{self.difficulty}/{SCALE}", id="d-value")
                    yield Button("+", id="d-plus", classes="step", compact=True)
                    yield Static(id="d-text", classes="grow")
                with Horizontal(classes="field top"):
                    yield Label("Instructions", classes="field-label")
                    yield TextArea(id="instructions", placeholder="e.g. more code; no figure in exercise 2",
                                   compact=True)
                with Horizontal(classes="field"):
                    yield Label("Blind sit", classes="field-label")
                    yield Switch(value=True, id="sit")
                    yield Label("Model ", classes="inline-label")
                    yield model_select(self.app.workspace.model, "exam-model")
                with Horizontal(classes="field"):
                    yield Label("Seed", classes="field-label")
                    yield Input(placeholder="random", type="integer", id="seed", compact=True)
                yield Static(id="command", classes="dim")
                with Horizontal(classes="buttons"):
                    yield Button("Generate", variant="primary", id="generate", compact=True)
            with Vertical(id="exam-run"):
                with Horizontal(classes="buttons"):
                    yield Static(id="run-title", classes="grow")
                    yield Button("Cancel", id="exam-cancel", compact=True)
                    yield Button("Back to the form", id="exam-back", compact=True)
                yield OutputLog(id="exam-log")
                with Vertical(id="result-card"):
                    yield Static(id="result-text")
                    with Horizontal(classes="buttons"):
                        for label, name in PDFS:
                            yield Button(f"Open {label}", id=f"open-{name.split('.')[0]}", compact=True)
                        yield Button("Open folder", id="open-folder", compact=True)

    async def on_mount(self) -> None:
        self.query_one("#result-card").display = False
        self.watch(self.app, "running", lambda _: self.update_state())
        await self.refresh_course()

    # --- the course -------------------------------------------------------------------

    async def refresh_course(self) -> None:
        """Kinds, chapters and sources from the course pack."""
        course: Course | None = self.app.course
        notice = self.query_one("#exam-notice", Static)
        kind = self.query_one("#kind", Select)
        chapters = self.query_one("#chapters", Vertical)
        sources = self.query_one("#sources", Vertical)
        await chapters.remove_children(Checkbox)
        await sources.remove_children(Checkbox)
        if course is None or course.blueprint is None:
            notice.update(self.app.course_error or
                          f"No course pack with a blueprint in {self.app.workspace.course}/ yet: "
                          "build it in the Sources tab.")
            notice.display = True
            kind.set_options([])
        else:
            warnings = course_warnings(course)  # an old 1-5 difficulty map still works, mapped
            notice.update("\n".join(f"course.yaml: {w}" for w in warnings))
            notice.display = bool(warnings)
            kinds = list(course.config.formats)
            previous = kind.value
            kind.set_options([(k, k) for k in kinds])
            kind.value = previous if previous in kinds else ("final" if "final" in kinds else kinds[0])
            await chapters.mount_all(Checkbox(f"{c.n}. {c.title}", name=str(c.n), compact=True)
                                     for c in course.blueprint.chapters)
            patterns = course.blueprint.patterns
            await sources.mount_all(Checkbox(SOURCE_LABELS[s], name=s, compact=True)
                                    for s in SOURCES if any(in_sources(p, [s]) for p in patterns))
        self.show_level()
        self.update_state()

    def show_level(self) -> None:
        self.query_one("#d-value", Label).update(f"{self.difficulty}/{SCALE}")
        course = self.app.course
        text = ""
        if course is not None:
            try:
                text = level_text(course.config, self.difficulty, SCALE)
            except ValueError as exc:
                text = str(exc)
        self.query_one("#d-text", Static).update(text)
        self.query_one("#d-minus", Button).disabled = self.difficulty <= 1
        self.query_one("#d-plus", Button).disabled = self.difficulty >= SCALE

    # --- the form ---------------------------------------------------------------------

    def form(self) -> ExamForm | None:
        """The form's values, or None when there is no kind to write."""
        kind = self.query_one("#kind", Select).value
        if not isinstance(kind, str):
            return None
        seed_text = self.query_one("#seed", Input).value.strip()
        model = self.query_one("#exam-model", Select).value
        return ExamForm(
            kind=kind,
            difficulty=self.difficulty,
            chapters=[int(c.name or 0) for c in self.query("#chapters Checkbox").results(Checkbox) if c.value],
            sources=[c.name or "" for c in self.query("#sources Checkbox").results(Checkbox) if c.value],
            instructions=self.query_one("#instructions", TextArea).text,
            sit=self.query_one("#sit", Switch).value,
            model=model if isinstance(model, str) else "",
            seed=int(seed_text) if seed_text.isdigit() else None,
            course=self.app.workspace.course,
        )

    def update_state(self) -> None:
        form = self.form()
        self.query_one("#command", Static).update(f"$ {shlex.join(exam_command(form))}" if form else "")
        self.query_one("#generate", Button).disabled = form is None or self.app.running
        mine = self.run is not None and self.run.running
        self.query_one("#exam-cancel", Button).display = mine
        self.query_one("#exam-back", Button).display = not mine

    @on(Button.Pressed, "#d-minus")
    def _easier(self) -> None:
        self.difficulty = max(1, self.difficulty - 1)
        self.show_level()
        self.update_state()

    @on(Button.Pressed, "#d-plus")
    def _harder(self) -> None:
        self.difficulty = min(SCALE, self.difficulty + 1)
        self.show_level()
        self.update_state()

    @on(Checkbox.Changed)
    @on(Switch.Changed)
    @on(Input.Changed, "#seed")
    @on(TextArea.Changed)
    @on(Select.Changed, "#kind")
    def _form_changed(self) -> None:
        self.update_state()

    @on(Select.Changed, "#exam-model")
    def _model_changed(self, event: Select.Changed) -> None:
        if isinstance(event.value, str):
            self.app.set_model(event.value)
        self.update_state()

    # --- the run ----------------------------------------------------------------------

    @on(Button.Pressed, "#generate")
    def start(self) -> None:
        """Generate, unless there is no kind to write or a run is going."""
        form = self.form()
        if form is not None and not self.app.running:
            self.generate(form)

    @work(group="run")
    async def generate(self, form: ExamForm) -> None:
        self.query_one("#exam-switcher", ContentSwitcher).current = "exam-run"
        self.query_one("#result-card").display = False
        log = self.query_one("#exam-log", OutputLog)
        log.reset()
        scope = f", chapters {','.join(map(str, sorted(form.chapters)))}" if form.chapters else ""
        self.query_one("#run-title", Static).update(f"Writing a {form.kind}, difficulty {form.difficulty}/{SCALE}{scope}…")
        run = runner.Run(exam_command(form), self.app.workspace.root)
        self.run = run
        log.add(f"$ {run.text}")
        self.app.running = True
        try:
            code = await run.stream(log.add, self.update_state)
        except OSError as exc:  # forge could not start
            log.add(f"error: {exc}")
            code = 1
        finally:
            self.app.running = False
        if not live(self):
            return
        self.show_result(run, code, form.sit)
        self.update_state()
        self.app.exam_finished()

    def show_result(self, run: runner.Run, code: int, sit: bool) -> None:
        title = self.query_one("#run-title", Static)
        card = self.query_one("#result-card")
        self.result_folder = None
        if code == runner.CANCELLED or (run.cancelled and code != 0):
            title.update("Cancelled: claude was stopped. The log says what forge run removed.")
            return
        if run.run_file is None:
            title.update(failed_title(code, self.query_one("#exam-log", OutputLog).output))
            return
        self.result_folder = run.run_file.parent
        title.update("The exam is ready." if code == 0 else f"claude ended with an error (exit {code}): see the log.")
        lines = result_lines(run.run_file, sit, self.app.workspace.shown(self.result_folder))
        self.query_one("#result-text", Static).update("\n".join(lines))
        for _, name in PDFS:
            self.query_one(f"#open-{name.split('.')[0]}", Button).disabled = not (self.result_folder / name).is_file()
        card.display = True
        log = self.query_one("#exam-log", OutputLog)
        self.call_after_refresh(log.scroll_end, animate=False)  # the card took room: the last lines again

    @on(Button.Pressed, "#exam-cancel")
    def _cancel(self) -> None:
        if self.run is not None and self.run.running:
            self.run.cancel()
            self.query_one("#exam-log", OutputLog).add(
                "Cancelling: forge run stops claude and cancels the exam's plan; its folder goes if nothing was "
                "written in it yet (a few seconds)…")

    @on(Button.Pressed, "#exam-back")
    def _back(self) -> None:
        self.query_one("#exam-switcher", ContentSwitcher).current = "exam-form"

    @on(Button.Pressed, "#result-card Button")
    def _open(self, event: Button.Pressed) -> None:
        if self.result_folder is None:
            return
        name = (event.button.id or "")[len("open-"):]
        target = self.result_folder if name == "folder" else self.result_folder / f"{name}.pdf"
        self.app.open(target)
