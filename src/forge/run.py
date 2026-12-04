"""``forge run``: run the exam or the ingest skill headless, with ``claude -p``.

``forge run [--model NAME] exam final -d 3`` runs ``/exam-forge:exam final -d 3`` in the
current directory (the course workspace), ``forge run ingest ...`` runs
``/exam-forge:ingest ...``; ``--model`` is passed to claude only when given. A ``-h`` or
``--help`` after the skill prints this command's help, and a ``--model`` after it is refused:
both would otherwise reach the skill's prompt and start a session. An exam whose scope its
course pack cannot fill (``scope_refusal``: the capacity check of ``forge exam brief``) is
refused before claude starts. Each skill has
its allow-list in ``ALLOWED_TOOLS``: the commands its SKILL.md runs (for ingest, exactly
those, as ``tests/test_run.py`` checks). The lecture and video skills run checks (node,
ffmpeg, python3) these lists block, so they run inside Claude Code.

claude streams the session as JSON lines (``--output-format stream-json``). ``Progress``
prints one short line per tool call (``→ forge verify exams/x``, ``→ Write spec.yaml``),
then ``✓`` or ``✗`` from its result; unknown events and fields are skipped. It reads only:
an ``assistant`` message's ``tool_use`` blocks (``id``, ``name``, ``input``), a ``user``
message's ``tool_result`` blocks (``tool_use_id``, ``is_error``, ``content``), the
``system``/``init`` event's ``model``, and the ``result`` event (``result``, ``is_error``,
``subtype``, ``num_turns``, ``duration_ms``, ``usage``). The exam folder is the one the
last successful ``forge history reserve|add <dir>`` named (a ``cancel`` forgets it).

At the end it prints the result text and one line of tokens and time, and writes
``run.json`` (``skill``, ``args``, ``model``, ``started``, ``seconds``, ``turns``,
``tokens``, ``is_error``) in the exam folder (ingest: ``run-ingest.json`` in the course
pack), and copies tokens, seconds and model into the exam's history entry. When it wrote
the file, the last line is ``run: <its absolute path>`` (the terminal app reads the result
from there). An exam run whose reservation is still ``planned`` at the end (an error, the
usage limit, claude stopping before ``forge history add``) failed: its plan is cancelled
(``forge history cancel``: the folder goes only when empty), no ``run.json`` is written and
the history gets nothing; the error line says why, the exit code is non-zero. When the exam
folder still holds a verified exam (``verify.log`` current), one more line says so and names
``forge history add <dir>`` to record it. Exit code:
claude's, 1 when the result says ``is_error``. SIGTERM, SIGINT or SIGHUP stops claude (its
process group gets SIGTERM, then SIGKILL after ``KILL_AFTER`` seconds), writes nothing,
cancels the exam's reservation if it is still only ``planned`` (``Progress.reservation``: a
``reserve`` whose result had not come yet counts), and exits 130; SIGINT and
SIGHUP stay ignored when the launcher ignored them (a background job, ``nohup``). An error
while reading claude's stream (stdout closed, say) stops claude and cancels the same way.

The child is meant to run on the Claude subscription login: its environment
loses every ``ANTHROPIC_*`` variable (API keys, auth tokens, gateway URLs), every
``CLAUDE_CODE_USE_*`` provider switch and every ``CLAUDE_CODE_API_KEY_*``
setting known to claude 2.1.334. Settings files (an ``apiKeyHelper``, say) are
outside this module's reach.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path, PurePath
from typing import Any

PLUGIN = "exam-forge"
SKILLS = ("exam", "ingest")  # the skills whose every command their ALLOWED_TOOLS list permits
_ELSEWHERE = "run lecture and video inside Claude Code (/exam-forge:<skill>)"
# Rule syntax as documented by ``claude --help`` (2.1.336): ``"Bash(git *)"``; a
# ``*`` matches any text and may sit anywhere in the rule. Glob and Grep are listed so
# the read-only searches the skills use never depend on defaults.
_FILE_TOOLS = ("Read", "Write", "Edit", "Glob", "Grep")
ALLOWED_TOOLS: dict[str, tuple[str, ...]] = {
    # pdftoppm rasterises the PDFs for the exam skill's layout check.
    "exam": ("Bash(forge *)", "Bash(pdftoppm *)", *_FILE_TOOLS),
    # Exactly the commands skills/ingest/SKILL.md runs; pdftoppm renders a slide to transcribe.
    "ingest": (
        "Bash(forge pages *)",
        "Bash(forge split *)",
        "Bash(forge nb2txt *)",
        "Bash(forge course check *)",
        "Bash(forge blueprint md *)",
        "Bash(forge blueprint inventory *)",
        "Bash(forge sources scan *)",
        "Bash(forge sources record *)",
        "Bash(pdftoppm *)",
        *_FILE_TOOLS,
    ),
}
# Deny wins over allow. No recursive run. ``forge render`` has no option that skips the
# verify gate any more; the second rule stays as defence in depth should one return
# (``*--n*`` also catches the abbreviations argparse accepts, ``--no-verify``, ``--n``).
DISALLOWED_TOOLS = ("Bash(forge run *)", "Bash(forge render *--n*)")
_BILLING_PREFIXES = ("ANTHROPIC_", "CLAUDE_CODE_USE_", "CLAUDE_CODE_API_KEY_")
KILL_AFTER = 5.0  # seconds between SIGTERM and SIGKILL when a run is cancelled
CANCELLED = 130
LINE_MAX = 100  # characters of a progress line's text
TOKEN_KEYS = {  # run.json key: the key of claude's usage
    "input": "input_tokens",
    "output": "output_tokens",
    "cache_read": "cache_read_input_tokens",
    "cache_creation": "cache_creation_input_tokens",
}


def child_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """``environ`` (default ``os.environ``) without the variables that switch billing."""
    env = dict(os.environ if environ is None else environ)
    return {name: value for name, value in env.items() if not name.startswith(_BILLING_PREFIXES)}


def claude_command(skill: str, args: list[str], model: str | None = None) -> list[str]:
    prompt = f"/{PLUGIN}:{skill}" + (f" {shlex.join(args)}" if args else "")
    # Both tool flags take variadic lists: they stay last, after the prompt.
    return [
        "claude", "-p", prompt, "--output-format", "stream-json", "--verbose",
        *(["--model", model] if model else []),
        "--permission-mode", "acceptEdits",
        "--allowedTools", *ALLOWED_TOOLS[skill],
        "--disallowedTools", *DISALLOWED_TOOLS,
    ]


# --- the stream ----------------------------------------------------------------------


def _one_line(text: str) -> str:
    """``text``'s first line (shell continuations joined), spaces collapsed, at most
    ``LINE_MAX`` characters; `` …`` when something was cut."""
    lines = text.replace("\\\n", " ").strip().splitlines() or [""]
    line = " ".join(lines[0].split()) + (" …" if len(lines) > 1 else "")
    return line if len(line) <= LINE_MAX else line[: LINE_MAX - 1] + "…"


def _short(path: str, bases: list[PurePath]) -> str:
    """``path`` relative to the first of ``bases`` that holds it, else as given."""
    for base in bases:
        try:
            return str(PurePath(path).relative_to(base))
        except ValueError:
            continue
    return path


def describe(name: Any, tool_input: Any, bases: list[PurePath]) -> str:
    """The text of a tool call's progress line: a Bash command, or the tool and its target."""
    name = name if isinstance(name, str) else "tool"
    given = tool_input if isinstance(tool_input, dict) else {}
    if name == "Bash" and isinstance(given.get("command"), str):
        return _one_line(given["command"])
    path = given.get("file_path") or given.get("notebook_path")
    if isinstance(path, str):
        return _one_line(f"{name} {_short(path, bases)}")
    if isinstance(given.get("pattern"), str):  # Glob, Grep
        where = given.get("path")
        return _one_line(f"{name} {given['pattern']}" + (f" in {_short(where, bases)}" if isinstance(where, str) else ""))
    return _one_line(name)


def _why(content: Any) -> str:
    """The first telling line of a failed tool's result (not ``Exit code N``)."""
    if isinstance(content, list):
        content = "\n".join(b["text"] for b in content if isinstance(b, dict) and isinstance(b.get("text"), str))
    if not isinstance(content, str):
        return ""
    content = re.sub(r"</?tool_use_error>", "", content)
    lines = [ln for ln in content.splitlines() if ln.strip() and not re.fullmatch(r"\s*Exit code \d+\s*", ln)]
    return _one_line(lines[0]) if lines else ""


def history_target(command: str) -> tuple[str, str, str | None] | None:
    """``(action, exam_dir, history or None)`` of a ``forge history reserve|add|cancel <dir>``
    command, the folder written first as the exam skill writes it; else None."""
    try:
        words = shlex.split(command.replace("\\\n", " "))
    except ValueError:
        return None
    for i in range(len(words) - 3):
        if PurePath(words[i]).name == "forge" and words[i + 1] == "history" and words[i + 2] in ("reserve", "add", "cancel"):
            rest = words[i + 3 :]
            if rest[0].startswith("-"):
                return None
            history = None
            for j, word in enumerate(rest):
                if word == "--history" and j + 1 < len(rest):
                    history = rest[j + 1]
                elif word.startswith("--history="):
                    history = word.split("=", 1)[1]
            return words[i + 2], os.path.normpath(rest[0]), history
    return None


class Progress:
    """claude's stream-json, fed one line at a time: the progress lines to print, the
    session's model, the exam folder the run reserved and the ``result`` event."""

    def __init__(self, cwd: Path) -> None:
        self.cwd = PurePath(cwd)
        self.model = ""
        self.result: dict[str, Any] | None = None
        self.exam_dir: str | None = None  # as the history command names it (relative to cwd)
        self.history: str | None = None  # the --history that command gave, if any
        self._calls: dict[str, tuple[str, tuple[str, str, str | None] | None]] = {}
        self._open: str | None = None  # the call whose → line is the last line printed

    def feed(self, line: str) -> list[str]:
        line = line.strip()
        if not line:
            return []
        try:
            event = json.loads(line)
        except ValueError:
            self._open = None
            return [line]  # not an event: claude's own words (an error), as they are
        if not isinstance(event, dict):
            return []
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init" and isinstance(event.get("model"), str):
            self.model = event["model"]
        elif kind == "result":
            self.result = event
        elif kind in ("assistant", "user") and isinstance(event.get("message"), dict):
            content = event["message"].get("content")
            if isinstance(content, list):
                return [out for block in content if isinstance(block, dict) for out in self._block(block)]
        return []

    def _block(self, block: dict[str, Any]) -> list[str]:
        if block.get("type") == "tool_use" and isinstance(block.get("id"), str):
            given = block.get("input")
            bases = [self.cwd / self.exam_dir] if self.exam_dir else []
            text = describe(block.get("name"), given, [*bases, self.cwd])
            command = given.get("command") if block.get("name") == "Bash" and isinstance(given, dict) else None
            self._calls[block["id"]] = (text, history_target(command) if isinstance(command, str) else None)
            self._open = block["id"]
            return [f"→ {text}"]
        if block.get("type") == "tool_result" and block.get("tool_use_id") in self._calls:
            call = block["tool_use_id"]
            text, target = self._calls.pop(call)
            failed = block.get("is_error") is True
            named = call != self._open  # another line came between: say which call
            out = ("  ✗" if failed else "  ✓") + (f" {text}" if named else "")
            why = _why(block.get("content")) if failed else ""
            if why:
                out += (": " if named else " ") + why
            self._open = None
            if target and not failed:
                self._follow(*target)
            return [out]
        return []

    def reservation(self) -> tuple[str, str | None] | None:
        """(exam folder, ``--history`` or None) of the run's exam: the one the last successful
        ``forge history reserve|add`` named, else one a ``reserve`` names whose result has not
        come (a signal, or the end of the stream, cut it short): that reserve may have run."""
        if self.exam_dir is not None:
            return self.exam_dir, self.history
        pending = [target for _, target in self._calls.values() if target and target[0] == "reserve"]
        return (pending[-1][1], pending[-1][2]) if pending else None

    def _follow(self, action: str, exam_dir: str, history: str | None) -> None:
        if action in ("reserve", "add"):
            self.exam_dir, self.history = exam_dir, history
        elif exam_dir == self.exam_dir:  # cancel
            self.exam_dir = self.history = None


# --- what a run used ------------------------------------------------------------------


def short_count(n: int) -> str:
    """A token count as the tokens line writes it: ``999``, ``41.2k``, ``3.5M``."""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


def _duration(seconds: float) -> str:
    s = round(seconds)
    if s < 60:
        return f"{s} s"
    m, s = divmod(s, 60)
    if m < 60:
        return f"{m} min {s} s"
    h, m = divmod(m, 60)
    return f"{h} h {m} min"


def summary_line(tokens: Mapping[str, int], seconds: float | None) -> str:
    """``tokens: 41.2k input (35.0k cached), 6.1k output · 12 min 47 s``: input counts the
    cached tokens, read and written."""
    total = tokens.get("input", 0) + tokens.get("cache_read", 0) + tokens.get("cache_creation", 0)
    line = (f"tokens: {short_count(total)} input ({short_count(tokens.get('cache_read', 0))} cached), "
            f"{short_count(tokens.get('output', 0))} output")
    return line + (f" · {_duration(seconds)}" if seconds is not None else "")


def _int(value: Any) -> int:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def run_record(skill: str, args: list[str], model: str, started: str, result: Mapping[str, Any],
               wall: float) -> dict[str, Any]:
    """The ``run.json`` of a run whose ``result`` event is ``result`` (``wall``: seconds
    measured, used when the event has no ``duration_ms``)."""
    usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
    ms = result.get("duration_ms")
    return {
        "skill": skill,
        "args": list(args),
        "model": model,
        "started": started,
        "seconds": round(ms / 1000 if _int(ms) else wall, 1),
        "turns": _int(result.get("num_turns")),
        "tokens": {key: _int(usage.get(name)) for key, name in TOKEN_KEYS.items()},
        "is_error": result.get("is_error") is True,
    }


def _course_arg(args: list[str]) -> str:
    """The ``--course`` an ingest run names; ``course`` by default, as the skill."""
    for i, arg in enumerate(args):
        if arg == "--course" and i + 1 < len(args):
            return args[i + 1]
        if arg.startswith("--course="):
            return arg.split("=", 1)[1]
    return "course"


def _history_file(cwd: Path, exam_dir: str, history: str | None) -> Path:
    if history:
        return cwd / history
    return (cwd / exam_dir).resolve().parent / "history.json"


def _write_json(path: Path, data: Mapping[str, Any]) -> None:
    """Write ``path`` whole or not at all (temporary file, then rename)."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _record(skill: str, args: list[str], cwd: Path, progress: Progress, run: dict[str, Any]) -> Path | None:
    """Write ``run.json`` (ingest: ``run-ingest.json``) and the history entry's run fields;
    the absolute path of the file written, None when there was nowhere to write it."""
    from forge.exam import history

    if skill == "exam":
        if progress.exam_dir is None:
            return None
        folder, name = cwd / progress.exam_dir, "run.json"
    else:
        folder, name = cwd / _course_arg(args), "run-ingest.json"
    if not folder.is_dir():
        return None
    target = Path(os.path.abspath(folder / name))
    try:
        _write_json(target, run)
    except OSError as exc:
        print(f"warning: {exc}", file=sys.stderr)
        return None
    if skill == "exam":
        try:
            history.set_run(_history_file(cwd, str(progress.exam_dir), progress.history), folder, run)
        except (OSError, ValueError) as exc:
            print(f"warning: {exc}", file=sys.stderr)
    return target


def _cancel(cwd: Path, progress: Progress) -> bool:
    """Cancel the exam's reservation (``Progress.reservation``) if it is still only ``planned``:
    whether it was."""
    from forge.exam import history

    reserved = progress.reservation()
    if reserved is None:
        return False
    exam_dir, history_arg = reserved
    folder, path = cwd / exam_dir, _history_file(cwd, exam_dir, history_arg)
    try:
        entry = history.find_entry(path, folder)
        if entry is not None and entry.planned:  # said with the folder as the run named it
            print(history.cancel(path, folder).replace(str(folder), exam_dir, 1), flush=True)
            return True
    except (OSError, ValueError) as exc:
        print(f"warning: {exc}", file=sys.stderr)
    return False


def _recovery_line(cwd: Path, progress: Progress) -> str | None:
    """For an exam run cut off after its exam was verified (the folder still holds a spec whose
    verify.log is current): the one line saying how to record it; else None."""
    from forge.exam.render import RenderError, check_verified

    reserved = progress.reservation()
    if reserved is None:
        return None
    exam_dir = reserved[0]
    try:
        check_verified(cwd / exam_dir)
    except (RenderError, OSError, ValueError):
        return None
    return f"the exam in {exam_dir} is verified: forge history add {exam_dir} records it (local, free)"


# --- the child ------------------------------------------------------------------------


class _Stop:
    """SIGTERM, SIGINT or SIGHUP during a run: SIGTERM to claude's process group, SIGKILL
    ``KILL_AFTER`` seconds later if it is still there; a second signal kills at once."""

    def __init__(self) -> None:
        self.requested = False
        self.proc: subprocess.Popen[str] | None = None
        self._timer: threading.Timer | None = None

    def __call__(self, signum: int, frame: Any) -> None:
        if self.requested:
            self._send(getattr(signal, "SIGKILL", signal.SIGTERM))
            return
        self.requested = True
        self.stop()

    def stop(self) -> None:
        """SIGTERM now, SIGKILL after ``KILL_AFTER`` (once a child runs)."""
        if self.proc is None or self._timer is not None:
            return
        self._send(signal.SIGTERM)
        self._timer = threading.Timer(KILL_AFTER, self._send, (getattr(signal, "SIGKILL", signal.SIGTERM),))
        self._timer.daemon = True
        self._timer.start()

    def _send(self, sig: int) -> None:
        proc = self.proc
        if proc is None or proc.returncode is not None:
            return
        try:
            if hasattr(os, "killpg"):
                os.killpg(proc.pid, sig)  # claude and the commands it runs
            else:
                proc.send_signal(sig)
        except (ProcessLookupError, PermissionError):
            pass

    @contextmanager
    def handling(self) -> Iterator[_Stop]:
        """SIGTERM, SIGINT and SIGHUP (the terminal closed; where it exists) call this object
        inside the block (main thread only). The terminal's signals, SIGINT and SIGHUP, stay
        ignored when the launcher ignored them (a background job, ``nohup``)."""
        terminal = [signal.SIGINT] + ([signal.SIGHUP] if hasattr(signal, "SIGHUP") else [])
        handled = [signal.SIGTERM] + [sig for sig in terminal if signal.getsignal(sig) is not signal.SIG_IGN]
        main = threading.current_thread() is threading.main_thread()
        old = {sig: signal.signal(sig, self) for sig in handled} if main else {}
        try:
            yield self
        finally:
            for sig, handler in old.items():
                signal.signal(sig, handler)
            if self._timer is not None:
                self._timer.cancel()


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def run_skill(skill: str, args: list[str], cwd: Path, model: str | None = None) -> int:
    """Run ``/exam-forge:<skill> <args>`` with ``claude -p`` in ``cwd``, printing its
    progress; claude's exit code, 1 when its result is an error, 130 when cancelled."""
    cwd = Path(cwd)
    started, clock = _now(), time.monotonic()
    progress = Progress(cwd)
    stop = _Stop()
    with stop.handling():
        proc = subprocess.Popen(
            claude_command(skill, args, model), cwd=cwd, env=child_env(), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", start_new_session=True,
        )
        stop.proc = proc
        try:
            if stop.requested:  # a signal came before the child started
                stop.stop()
            assert proc.stdout is not None
            with proc.stdout:
                for line in proc.stdout:
                    for out in progress.feed(line):
                        print(out, flush=True)
        except BaseException:  # left early (stdout closed, say): never leave claude running
            stop.requested = True
            stop.stop()
            proc.wait()
            try:
                _cancel(cwd, progress)
            except Exception:  # stdout may be gone: the first error is the one to raise
                pass
            raise
        code = proc.wait()
    if stop.requested:
        _cancel(cwd, progress)
        print("error: cancelled: claude was stopped, no run.json written", file=sys.stderr)
        return CANCELLED
    result = progress.result
    run = None
    if result is not None:
        text = result.get("result")
        if isinstance(text, str) and text.strip():
            print(text.rstrip(), flush=True)
        run = run_record(skill, args, progress.model or model or "", started, result, time.monotonic() - clock)
    if run is None:
        failure, exit_code = f"claude ended without a result (exit code {code})", code or 1
    elif run["is_error"]:
        failure, exit_code = f"claude ended the run with an error ({result.get('subtype', 'error')})", 1
    else:
        failure, exit_code = None, code
    if skill == "exam" and _cancel(cwd, progress):  # still planned: forge history add never ran
        if run is not None:
            print(summary_line(run["tokens"], run["seconds"]), flush=True)
        why = failure or (f"claude exited with code {code}" if code else "claude stopped before forge history add")
        recovery = _recovery_line(cwd, progress)
        if recovery:
            print(recovery, flush=True)
        print(f"error: {why}: the exam was not recorded, its plan is cancelled and no run.json is written",
              file=sys.stderr)
        return exit_code or 1
    if run is not None:
        written = _record(skill, args, cwd, progress, run)
        print(summary_line(run["tokens"], run["seconds"]), flush=True)
        if written is not None:  # right after the tokens line: the app reads it there
            print(f"run: {written}", flush=True)
    if failure:
        print(f"error: {failure}", file=sys.stderr)
    return exit_code


# --- CLI ------------------------------------------------------------------------------


def _skill(name: str) -> str:
    if name not in SKILLS:
        raise argparse.ArgumentTypeError(f"forge run takes exam or ingest, not {name!r}: {_ELSEWHERE}")
    return name


class _Parser(argparse.ArgumentParser):
    """An argparse parser whose errors raise ValueError (no usage printed, no exit)."""

    def error(self, message: str) -> Any:
        raise ValueError(message)


def scope_refusal(args: list[str], cwd: Path) -> str | None:
    """Why the exam skill arguments ``args`` ask for a scope its course pack cannot fill (the
    capacity check ``forge exam brief`` makes, ``stats.scope_capacity``), or None: also when
    they cannot be parsed or the pack cannot be read, which the skill then reports."""
    import yaml

    from forge.course import load_course
    from forge.exam.spec import parse_chapters, parse_sources
    from forge.exam.stats import scope_capacity

    parser = _Parser(add_help=False)
    parser.add_argument("kind")
    for option in ("--course", "--chapters", "--sources", "--seed", "--instructions"):
        parser.add_argument(option)
    parser.add_argument("-d", type=int)
    parser.add_argument("--no-sit", action="store_true")
    try:
        known, _ = parser.parse_known_args(args)
        chapters = parse_chapters(known.chapters) if known.chapters is not None else None
        sources = parse_sources(known.sources) if known.sources is not None else None
        course = load_course(cwd / (known.course or "course"))
        return scope_capacity(course, known.kind, chapters, sources).short()
    except (OSError, ValueError, yaml.YAMLError):
        return None


def _model(name: str) -> str:
    if name.startswith("-"):
        raise argparse.ArgumentTypeError(f"a model name never starts with '-': {name!r}")
    return name


def _cmd_run(args: argparse.Namespace) -> int:
    # Every argument after the skill goes to its prompt: a help flag or a --model there
    # would start a session the user did not mean (or on a model they did not choose).
    if any(arg in ("-h", "--help") for arg in args.args):
        args.run_parser.print_help()
        return 0
    if any(arg == "--model" or arg.startswith("--model=") for arg in args.args):
        print(f"error: --model goes before the skill: forge run --model NAME {args.skill} ...", file=sys.stderr)
        return 1
    if args.skill == "exam":  # a scope that cannot work costs no session
        short = scope_refusal(args.args, Path.cwd())
        if short:
            print(f"error: {short}", file=sys.stderr)
            return 1
    try:
        return run_skill(args.skill, args.args, Path.cwd(), model=args.model)
    except FileNotFoundError:
        print("error: claude not found on PATH (install Claude Code and log in)", file=sys.stderr)
        return 127


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser(
        "run",
        help="run the exam or ingest skill headless with claude -p (e.g. forge run exam final -d 3)",
        description=(
            "Run the exam or ingest skill headless with claude -p, one line per tool call, then "
            f"the tokens and time (also in run.json); {_ELSEWHERE}."
        ),
    )
    p.add_argument(
        "--model", metavar="NAME", type=_model,
        help="the model claude uses: an alias (sonnet, opus) or a full name (default: your Claude Code default); "
        "it goes before the skill",
    )
    p.add_argument("skill", type=_skill, choices=SKILLS, help=f"exam or ingest; {_ELSEWHERE}")
    p.add_argument("args", nargs=argparse.REMAINDER,
                   help="arguments passed to the skill (-h or --help among them prints this help)")
    p.set_defaults(func=_cmd_run, run_parser=p)
