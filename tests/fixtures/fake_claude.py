"""Fake ``claude -p --output-format stream-json`` for the tests of ``forge run``.

It prints the lines of ``$FAKE_CLAUDE_STREAM`` (default: ``stream_sample.jsonl`` beside
it), one at a time, flushed, and does what the stream's ``forge history`` commands would
have done, in the current directory: ``reserve`` and ``cancel`` run the real
``forge history`` (this interpreter, ``-m forge.cli``); ``add``, which needs a verified
exam, is simulated (the entry stops being ``planned``).

``$FAKE_CLAUDE_LOG``: append ``{"argv", "cwd", "env"}`` as one JSON line.
``$FAKE_CLAUDE_STOP_AFTER=<n>``: after n lines, write the pid to ``$FAKE_CLAUDE_PIDFILE``
and sleep (a run cancelled mid-way); ``$FAKE_CLAUDE_IGNORE_TERM=1`` ignores SIGTERM then.
``$FAKE_CLAUDE_EXIT``: the exit code (default 0).
``$FAKE_CLAUDE_FILES``: a JSON file of ``{path: text}`` written (relative to the current
directory) just before the ``result`` event: the files a real run leaves in the exam folder.
``$FAKE_CLAUDE_COPY=<source>:<dest>``: a folder copied to ``<dest>`` (relative to the current
directory) at the same moment, for what a text file cannot hold (a verified exam's verify.state).
"""

import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def history_command(event: dict) -> list[str] | None:
    """The words of a ``forge history ...`` Bash call in an assistant event, if any."""
    if event.get("type") != "assistant":
        return None
    for block in event["message"]["content"]:
        if block.get("type") == "tool_use" and block.get("name") == "Bash":
            words = shlex.split(block["input"]["command"].replace("\\\n", " "))
            if words[:2] == ["forge", "history"]:
                return words[1:]
    return None


def act(words: list[str]) -> None:
    if words[1] in ("reserve", "cancel"):
        subprocess.run([sys.executable, "-m", "forge.cli", *words], check=True, stdout=subprocess.DEVNULL)
    elif words[1] == "add":
        exam_dir = Path(words[2]).resolve()
        path = exam_dir.parent / "history.json"
        entries = json.loads(path.read_text(encoding="utf-8"))
        for entry in entries:
            if entry["dir"] == exam_dir.name:
                entry["planned"] = False
        path.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")


def write_files(spec: Path) -> None:
    for name, text in json.loads(spec.read_text(encoding="utf-8")).items():
        Path(name).parent.mkdir(parents=True, exist_ok=True)
        Path(name).write_text(text, encoding="utf-8")


def main() -> int:
    log = os.environ.get("FAKE_CLAUDE_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "env": dict(os.environ)}) + "\n")
    stream = Path(os.environ.get("FAKE_CLAUDE_STREAM") or HERE / "stream_sample.jsonl")
    stop_after = int(os.environ.get("FAKE_CLAUDE_STOP_AFTER") or 0)
    for n, line in enumerate(stream.read_text(encoding="utf-8").splitlines(), 1):
        try:
            event = json.loads(line)
        except ValueError:
            event = {}
        words = history_command(event)
        if words:
            act(words)
        if os.environ.get("FAKE_CLAUDE_FILES") and event.get("type") == "result":
            write_files(Path(os.environ["FAKE_CLAUDE_FILES"]))
        if os.environ.get("FAKE_CLAUDE_COPY") and event.get("type") == "result":
            source, dest = os.environ["FAKE_CLAUDE_COPY"].rsplit(":", 1)
            shutil.copytree(source, dest, dirs_exist_ok=True)
        sys.stdout.write(line + "\n")
        sys.stdout.flush()
        if n == stop_after:
            if os.environ.get("FAKE_CLAUDE_IGNORE_TERM") == "1":
                signal.signal(signal.SIGTERM, signal.SIG_IGN)
            pidfile = Path(os.environ["FAKE_CLAUDE_PIDFILE"])
            pidfile.with_suffix(".tmp").write_text(str(os.getpid()), encoding="utf-8")
            os.replace(pidfile.with_suffix(".tmp"), pidfile)
            time.sleep(60)
            return 9
    return int(os.environ.get("FAKE_CLAUDE_EXIT") or 0)


if __name__ == "__main__":
    raise SystemExit(main())
