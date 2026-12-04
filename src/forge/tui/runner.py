"""Running ``forge`` from the app: every action is a ``forge`` subprocess, line-streamed.

The app never runs a command in its own process: ``forge run`` installs signal handlers,
which work only on the main thread of its own process. ``forge`` runs with the app's own
interpreter (``python -m forge``), so the app and the commands it starts are one install.

``Run`` streams a long command (``forge run``) line by line, stdout and stderr together.
``cancel()`` sends SIGTERM, which ``forge run`` answers by stopping claude, cancelling a
``planned`` reservation and exiting 130; SIGKILL follows only if it is still there
``KILL_AFTER + 5`` seconds later (``forge run`` itself kills claude ``KILL_AFTER`` seconds
after its SIGTERM). The child stays in the app's process group, so a terminal that closes
reaches it too.
"""

from __future__ import annotations

import asyncio
import os
import shlex
import signal
import subprocess
import sys
from collections.abc import AsyncIterator, Callable
from pathlib import Path

from forge.run import CANCELLED, KILL_AFTER

__all__ = ["CANCELLED", "KILL_GRACE", "Run", "argv", "capture", "first_error", "open_path"]

FORGE = (sys.executable, "-m", "forge")
KILL_GRACE = KILL_AFTER + 5.0  # seconds after SIGTERM before the app kills forge run itself
LINE_LIMIT = 1 << 20  # bytes in one line of output (the result text can be long)
RUN_LINE = "run: "  # forge run's last line, after the tokens line: the run.json (or run-ingest.json) it wrote
TOKENS_LINE = "tokens: "


def argv(command: list[str]) -> list[str]:
    """The process to start for ``command`` (``["forge", ...]``): this interpreter's forge."""
    if not command or command[0] != "forge":
        raise ValueError(f"not a forge command: {shlex.join(command)}")
    return [*FORGE, *command[1:]]


def _env() -> dict[str, str]:
    return {**os.environ, "PYTHONUNBUFFERED": "1"}


class Run:
    """One ``forge`` command started in ``cwd``; ``lines()`` yields its output as it comes."""

    def __init__(self, command: list[str], cwd: Path) -> None:
        self.command = list(command)
        self.cwd = Path(cwd)
        self.proc: asyncio.subprocess.Process | None = None
        self.cancelled = False
        self.run_file: Path | None = None  # from the ``run: <path>`` line
        self._killer: asyncio.TimerHandle | None = None

    @property
    def text(self) -> str:
        return shlex.join(self.command)

    async def start(self) -> None:
        self.proc = await asyncio.create_subprocess_exec(
            *argv(self.command), cwd=self.cwd, env=_env(), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, limit=LINE_LIMIT,
        )

    async def lines(self) -> AsyncIterator[str]:
        assert self.proc is not None and self.proc.stdout is not None
        previous = ""
        while True:
            try:
                raw = await self.proc.stdout.readline()
            except ValueError:  # a line longer than LINE_LIMIT: asyncio has dropped it
                yield "… (a line too long to show)"
                continue
            if not raw:
                return
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            if line.startswith(RUN_LINE) and previous.startswith(TOKENS_LINE):  # not a line of the report
                self.run_file = Path(line[len(RUN_LINE):].strip())
            previous = line
            yield line

    async def stream(self, on_line: Callable[[str], object], on_started: Callable[[], object] | None = None) -> int:
        """Start, give each line to ``on_line``, wait: the exit code. When the task is
        cancelled (the app quits), the command is cancelled first (SIGTERM)."""
        await self.start()
        if on_started is not None:
            on_started()
        try:
            async for line in self.lines():
                on_line(line)
            return await self.wait()
        except asyncio.CancelledError:
            self.cancel()
            raise

    async def wait(self) -> int:
        assert self.proc is not None
        code = await self.proc.wait()
        if self._killer is not None:
            self._killer.cancel()
        return code

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    def cancel(self) -> None:
        """SIGTERM now; SIGKILL ``KILL_GRACE`` seconds later if it is still running."""
        if not self.running or self.cancelled:
            return
        self.cancelled = True
        self._signal(signal.SIGTERM)
        self._killer = asyncio.get_running_loop().call_later(KILL_GRACE, self._signal, signal.SIGKILL)

    def _signal(self, sig: int) -> None:
        if self.running:
            assert self.proc is not None
            try:
                self.proc.send_signal(sig)
            except ProcessLookupError:
                pass


async def capture(command: list[str], cwd: Path) -> tuple[int, str, str]:
    """Run a short ``forge`` command to its end: (exit code, stdout, stderr)."""
    proc = await asyncio.create_subprocess_exec(
        *argv(command), cwd=cwd, env=_env(), stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    out, err = await proc.communicate()
    assert proc.returncode is not None
    return proc.returncode, out.decode("utf-8", errors="replace"), err.decode("utf-8", errors="replace")


def first_error(stderr: str, fallback: str) -> str:
    """The line to show for a command that failed: its last ``error:`` line, else its last line."""
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    errors = [line for line in lines if line.startswith("error:")]
    return (errors or lines or [fallback])[-1]


def open_path(path: Path) -> None:
    """Open a file or folder with the desktop's default application (``xdg-open``, macOS ``open``).
    OSError when there is no opener."""
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    subprocess.Popen([opener, str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
