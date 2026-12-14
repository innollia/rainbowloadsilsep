"""The Walzer engine for music drafts: a song file (JavaScript that imports from "walzerjs") to a WAV.

Walzer runs a song's code with `new Function`, which is no sandbox, so every render is its own Node process under
Node's permission model: it may read the Walzer checkout and its own temp folder and write only that folder, and it
cannot start processes or workers. tools/setup_walzer.py makes the checkout. Its errors come back as
nkido.RenderError, so asset_generate handles both engines the same way.

A looping song is rendered twice over and its second pass is kept: notes, echoes and reverb that ring past the
loop's end are then in its start, the way Walzer plays it in a game. A song that plays once keeps its tail.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

from asset_engine.nkido import Rendered, RenderError

HOME = Path(__file__).resolve().parent / "walzer"
ENTRY = HOME / "scripts" / "olmuse-render.mjs"
GUIDE = HOME / "docs" / "API.md"
EXAMPLE = HOME / "examples" / "kanal-fable.music.js"
NODE = os.environ.get("OLMUSE_NODE", "node")
TIME_LIMIT = 120      # seconds one render may take
MEMORY_MB = 768       # the render's JavaScript heap
MAX_SECONDS = 180     # the longest loop a song may be
MAX_SOURCE = 20000
RATE = 48000
SOURCE = {"name": "Walzer", "license": "MIT", "holder": "Dominik Scholz"}
USE = {"en": "Music engine and bundled instrument samples (CC0, Unlicense)",
       "ko": "음악 엔진과 함께 든 악기 소리(CC0, Unlicense)"}


def ready() -> bool:
    return ENTRY.is_file()


def guide() -> str:
    """The system prompt of a Walzer draft: the language reference, then one example song."""
    return ("You write songs in Walzer, following its language reference below exactly. Use only what it lists, and "
            "only the bundled sounds (nothing loaded on demand, no samples()).\n\n" + GUIDE.read_text(encoding="utf-8")
            + "\n\nAn example song:\n```js\n" + EXAMPLE.read_text(encoding="utf-8") + "\n```")


def is_walzer(source: str) -> bool:
    return isinstance(source, str) and "walzerjs" in source


def _second_pass(data: bytes, seconds: float) -> bytes:
    """The last `seconds` of a WAV: the second pass of a loop rendered twice."""
    with wave.open(io.BytesIO(data)) as w:
        params, frames = w.getparams(), w.readframes(w.getnframes())
    keep = int(round(seconds * params.framerate)) * params.nchannels * params.sampwidth
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams(params)
        w.writeframes(frames[-keep:] if 0 < keep <= len(frames) else frames)
    return out.getvalue()


def render(source: str, loop: bool = False, time_limit: float = TIME_LIMIT) -> Rendered:
    if not ready():
        raise RenderError("missing-engine", "Walzer is not set up (tools/setup_walzer.py)")
    if not isinstance(source, str) or not source.strip():
        raise RenderError("compile", "empty source")
    if len(source) > MAX_SOURCE:
        raise RenderError("limit", f"source is longer than {MAX_SOURCE} characters")
    folder = Path(tempfile.mkdtemp(prefix="olmuse-nkido-walzer-"))
    try:
        song, out = folder / "song.music.js", folder / "out.wav"
        song.write_text(source, encoding="utf-8")
        args = [NODE, f"--max-old-space-size={MEMORY_MB}", "--permission",
                f"--allow-fs-read={HOME.as_posix()}/*", f"--allow-fs-read={folder.as_posix()}/*",
                f"--allow-fs-write={folder.as_posix()}/*", str(ENTRY), str(song), str(out),
                "2" if loop else "1", "0" if loop else "auto"]
        try:
            done = subprocess.run(args, cwd=str(folder), capture_output=True, timeout=time_limit,
                                  stdin=subprocess.DEVNULL, env={k: v for k, v in os.environ.items()
                                                                 if k.upper() in ("PATH", "SYSTEMROOT", "TEMP", "TMP")},
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except FileNotFoundError:
            raise RenderError("missing-engine", "node is not installed") from None
        except subprocess.TimeoutExpired:
            raise RenderError("timeout", f"the render took over {time_limit:g} seconds") from None
        if done.returncode != 0 or not out.is_file():
            said = done.stderr.decode("utf-8", "replace").strip().splitlines()
            try:
                info = json.loads(said[-1]) if said else {}
            except ValueError:
                info = {}
            if not isinstance(info, dict) or "error" not in info:
                raise RenderError("crashed", (said[-1] if said else f"exit {done.returncode}")[:300])
            raise RenderError("compile", str(info["error"]), int(info.get("line") or 0))
        try:
            seconds = float(json.loads(done.stdout.decode("utf-8", "replace").strip().splitlines()[-1])["seconds"])
        except (ValueError, KeyError, IndexError, TypeError):
            raise RenderError("crashed", "the render said nothing about its length") from None
        if not 0 < seconds <= MAX_SECONDS:
            raise RenderError("limit", f"the song's loop is {seconds:g} seconds; keep it within {MAX_SECONDS}")
        data = out.read_bytes()
        if loop:
            data = _second_pass(data, seconds)
        with wave.open(io.BytesIO(data)) as w:
            length, channels = w.getnframes() / w.getframerate(), w.getnchannels()
        return Rendered(wav=data, stems={}, rate=RATE, channels=channels, seconds=length)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
