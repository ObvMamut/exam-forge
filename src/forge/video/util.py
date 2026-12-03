"""Helpers shared by the video pipeline steps."""

from __future__ import annotations

import http.client
import shutil
import subprocess
import urllib.request
from pathlib import Path


def _fresh(output: Path, *inputs: Path) -> bool:
    """True when ``output`` exists and is at least as new as every input."""
    if not output.exists():
        return False
    mtime = output.stat().st_mtime_ns
    return all(mtime >= i.stat().st_mtime_ns for i in inputs if i.exists())


def _run(cmd: list[str], **kwargs) -> None:
    subprocess.run(cmd, check=True, **kwargs)


def _ffmpeg(*args: str) -> None:
    _run(["ffmpeg", "-y", "-loglevel", "error", "-nostdin", *args])


def _partial(path: Path) -> Path:
    """Sibling temp name keeping the extension, so ffmpeg still picks the format.

    Outputs are written there and renamed, so a killed run cannot leave a
    partial file that looks fresh.
    """
    return path.with_name(f"{path.stem}.part{path.suffix}")


def _write_if_changed(path: Path, text: str) -> None:
    """Write ``text`` to ``path``, leaving the file (and its mtime) alone if unchanged."""
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")


def _probe(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout
    return float(out.strip())


def _download(url: str, dest: Path) -> None:
    """Fetch ``url`` into ``dest`` through a ``.part`` file, so a broken download never
    looks complete. A download cut short is an ``OSError`` and leaves no ``.part``: shorter
    than the length the server announced (urllib itself returns such a body as if it were
    whole), or a chunked body that stops (``http.client.IncompleteRead``)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    try:
        with urllib.request.urlopen(url, timeout=60) as resp, tmp.open("wb") as out:
            try:
                shutil.copyfileobj(resp, out)
            except http.client.IncompleteRead as exc:
                got = out.tell() + len(exc.partial)
                raise OSError(f"{url}: the download stopped after {got} bytes") from None
            announced = resp.headers.get("Content-Length")
            written = out.tell()
        if announced is not None and written != int(announced):
            raise OSError(f"{url}: got {written} bytes of the {announced} announced")
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(dest)
