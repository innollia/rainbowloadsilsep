"""A Standard MIDI File to a Walzer song (asset_engine/walzer.py renders it).

Each (track, channel) that plays notes becomes one Walzer track. Notes are put on a grid of steps per bar (16, or
12/24/32/48 when the file's notes sit better on those), and every track is written as one sequence over the whole
song (`note("c4@2 ~@6 ...").slow(bars)`), so a note may ring across bar lines. Notes that start together and end
together are one chord step; notes that overlap otherwise go to another voice of the same track (`stack()`).
Instruments are General MIDI programs mapped to Walzer's bundled sounds; channel 10 is the drum kit.

A Walzer bar is four beats: a file in another metre plays the same, only cut into four-beat bars.
"""
from __future__ import annotations

import math
import re
import struct
from dataclasses import dataclass, field

MAX_BYTES = 256 * 1024
MAX_BARS = 256
MAX_SECONDS = 120
MAX_SOURCE = 20000
MAX_NOTES = 20000
GRIDS = (16, 12, 24, 32, 48)
NAMES = ("c", "c#", "d", "d#", "e", "f", "f#", "g", "g#", "a", "a#", "b")


class MidiError(Exception):
    """A file that is not a MIDI file Walzer can play. The message is for the user (English)."""


@dataclass
class Note:
    start: int
    end: int
    pitch: int
    velocity: int


@dataclass
class Part:
    track: int
    channel: int
    name: str = ""
    program: int | None = None
    notes: list[Note] = field(default_factory=list)


def _program_sound(program: int) -> str:
    """A General MIDI program (0-127) to a bundled Walzer sound."""
    p = program
    table = [
        (range(0, 8), "grand"), (range(8, 10), "bell"), (range(10, 11), "kalimba"), (range(11, 12), "vibraphone"),
        (range(12, 14), "marimba"), (range(14, 15), "tubularBells"), (range(15, 16), "harp"), (range(16, 24), "keys"),
        (range(24, 32), "pluck"), (range(32, 40), "bass"), (range(46, 47), "harp"), (range(47, 48), "timpani"),
        (range(40, 52), "warmPad"), (range(52, 55), "voxAh"), (range(55, 56), "brassChord"), (range(56, 64), "brassLead"),
        (range(64, 80), "lead"), (range(80, 88), "lead"), (range(88, 104), "pad"), (range(104, 108), "harp"),
        (range(108, 109), "kalimba_tanzania"), (range(109, 112), "lead"), (range(112, 113), "bell"),
        (range(113, 114), "cb"), (range(114, 115), "marimba"), (range(115, 116), "rim"), (range(116, 117), "bassDrum"),
        (range(117, 118), "lt"), (range(118, 119), "kickSynth"), (range(119, 120), "cymbalSwell"),
    ]
    for span, sound in table:
        if p in span:
            return sound
    return "pad"


DRUMS = {35: "bd", 36: "bd", 37: "rim", 38: "sd", 40: "sd", 39: "cp", 42: "hh", 44: "hh", 46: "oh", 41: "lt",
         43: "lt", 45: "mt", 47: "mt", 48: "ht", 50: "ht", 49: "cr", 52: "cr", 55: "cr", 57: "cr", 51: "rd", 53: "rd",
         59: "rd", 56: "cb", 54: "sh", 69: "sh", 70: "sh", 82: "sh", 75: "rim", 76: "rim", 77: "rim"}


def _varlen(data: bytes, at: int) -> tuple[int, int]:
    value = 0
    for _ in range(4):
        if at >= len(data):
            raise MidiError("the file ends in the middle of a number")
        byte = data[at]
        at += 1
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return value, at
    raise MidiError("a number in the file is too long")


def parse(data: bytes) -> tuple[int, float, list[Part]]:
    """(ticks per quarter note, bpm of the first tempo, the parts that play notes)."""
    if len(data) > MAX_BYTES:
        raise MidiError(f"the file is over {MAX_BYTES // 1024} KB")
    if data[:4] != b"MThd" or len(data) < 14:
        raise MidiError("this is not a MIDI file")
    size, = struct.unpack(">I", data[4:8])
    fmt, count, division = struct.unpack(">HHH", data[8:14])
    if fmt > 2 or division & 0x8000 or division == 0:
        raise MidiError("this MIDI file keeps time in frames (SMPTE), which is not supported")
    at, tempo, parts = 8 + size, None, {}
    for track in range(count):
        if data[at:at + 4] != b"MTrk":
            break
        length, = struct.unpack(">I", data[at + 4:at + 8])
        at += 8
        end, tick, status, name = min(at + length, len(data)), 0, 0, ""
        held: dict[tuple[int, int], list[tuple[int, int]]] = {}
        programs: dict[int, int] = {}
        while at < end:
            delta, at = _varlen(data, at)
            tick += delta
            byte = data[at]
            if byte == 0xFF:
                kind = data[at + 1]
                size_, at = _varlen(data, at + 2)
                body = data[at:at + size_]
                at += size_
                if kind == 0x51 and size_ == 3 and tempo is None:
                    tempo = 60_000_000 / int.from_bytes(body, "big")
                elif kind == 0x03 and not name:
                    name = body.decode("latin-1", "replace")
                continue
            if byte in (0xF0, 0xF7):
                size_, at = _varlen(data, at + 1)
                at += size_
                continue
            if byte & 0x80:
                status, at = byte, at + 1
            elif not status:
                raise MidiError("the file has a channel message without a status")
            kind, channel = status & 0xF0, status & 0x0F
            take = 1 if kind in (0xC0, 0xD0) else 2
            a = data[at] if at < end else 0
            b = data[at + 1] if take == 2 and at + 1 < end else 0
            at += take
            part = parts.get((track, channel))
            if kind == 0xC0:
                programs.setdefault(channel, a)
            elif kind == 0x90 and b > 0:
                held.setdefault((channel, a), []).append((tick, b))
            elif kind == 0x80 or (kind == 0x90 and b == 0):
                started = held.get((channel, a))
                if started:
                    begin, velocity = started.pop(0)
                    if part is None:
                        part = parts[(track, channel)] = Part(track, channel)
                    part.notes.append(Note(begin, max(tick, begin + 1), a, velocity))
        for (track_, channel), part in parts.items():
            if track_ == track:
                part.name = part.name or name
                if part.program is None:
                    part.program = programs.get(channel)
        at = end
    found = [p for p in parts.values() if p.notes]
    if not found:
        raise MidiError("the file has no notes")
    if sum(len(p.notes) for p in found) > MAX_NOTES:
        raise MidiError(f"the file has over {MAX_NOTES} notes")
    return division, round(tempo or 120.0, 2), found


def _grid(division: int, parts: list[Part]) -> int:
    starts = [n.start for p in parts for n in p.notes]
    for steps in GRIDS:
        step = 4 * division / steps
        off = sum(1 for t in starts if abs(t / step - round(t / step)) > 0.2)
        if off <= len(starts) * 0.05:
            return steps
    return 16


def _name(pitch: int) -> str:
    return f"{NAMES[pitch % 12]}{pitch // 12 - 1}"


def _tokens(events: list[tuple[int, int, str]], total: int) -> str:
    """events: (step, length in steps, what plays), in order and not overlapping -> one notation string."""
    out, at = [], 0
    for step, length, what in events:
        if step > at:
            out.append("~" if step - at == 1 else f"~@{step - at}")
        out.append(what if length == 1 else f"{what}@{length}")
        at = step + length
    if total > at:
        out.append("~" if total - at == 1 else f"~@{total - at}")
    return " ".join(out)


def _voices(chords: list[tuple[int, int, list[int]]]) -> list[list[tuple[int, int, list[int]]]]:
    voices: list[list] = []
    for chord in chords:
        for voice in voices:
            if voice[-1][1] <= chord[0]:
                voice.append(chord)
                break
        else:
            voices.append([chord])
    return voices


def _ident(text: str, taken: set) -> str:
    base = re.sub(r"[^a-z0-9]", "", text.lower()) or "part"
    if base[0].isdigit():
        base = "t" + base
    base = base[:16]
    name, n = base, 2
    reserved = {"song", "note", "sound", "stack", "chord", "degree", "seq", "cat", "euclid", "sine", "saw", "tri",
                "square", "rand", "perlin", "curve", "samples", "var", "let", "const", "new", "function", "return",
                "default", "export", "import", "this", "class", "delete", "in", "of", "do", "if", "for", "while"}
    while name in taken or name in reserved:
        name, n = f"{base}{n}", n + 1
    taken.add(name)
    return name


def to_song(data: bytes, loop: bool = False, title: str = "") -> dict:
    """{source, bpm, bars, seconds, tracks, dropped}: the Walzer song of a MIDI file. dropped counts the notes past
    the length a song may have."""
    division, bpm, parts = parse(data)
    bpm = min(max(bpm, 20.0), 400.0)
    steps = _grid(division, parts)
    tick_step = 4 * division / steps
    bar_seconds = 4 * 60 / bpm
    limit = min(MAX_BARS, int(MAX_SECONDS // bar_seconds) or 1)
    last = max(n.end for p in parts for n in p.notes)
    bars = max(1, min(limit, math.ceil(last / tick_step / steps - 1e-9)))
    total, dropped = bars * steps, 0
    taken: set = set()
    lines, tracks = [], []
    for part in sorted(parts, key=lambda p: (p.channel == 9, p.track, p.channel)):
        drums = part.channel == 9
        placed: dict[tuple[int, int], list[int]] = {}
        for note in part.notes:
            s = round(note.start / tick_step)
            if s >= total:
                dropped += 1
                continue
            e = 1 if drums else max(1, round(note.end / tick_step) - s)
            placed.setdefault((s, min(e, total - s)), []).append(note.pitch)
        if not placed:
            continue
        sound = "drums" if drums else _program_sound(part.program or 0)
        name = _ident(part.name or (sound if not drums else "drums"), taken)
        velocity = sum(n.velocity for n in part.notes) / len(part.notes) / 127
        gain = round(0.25 + 0.55 * velocity, 2)
        if drums:
            hits: dict[int, set] = {}
            for (s, _), pitches in placed.items():
                hits.setdefault(s, set()).update(DRUMS.get(p, "rim") for p in pitches)
            order = sorted(hits)
            events = []
            for i, s in enumerate(order):
                length = (order[i + 1] if i + 1 < len(order) else total) - s
                kit = sorted(hits[s])
                events.append((s, length, kit[0] if len(kit) == 1 else "[" + ",".join(kit) + "]"))
            text = _tokens(events, total)
            lines.append(f'const {name} = sound("{text}").slow({bars}).gain({gain});')
        else:
            chords = sorted((s, s + e, sorted(set(p))) for (s, e), p in placed.items())
            voices = []
            for voice in _voices(chords):
                events = [(s, e - s, _name(p[0]) if len(p) == 1 else "[" + ",".join(map(_name, p)) + "]")
                          for s, e, p in voice]
                voices.append(f'note("{_tokens(events, total)}").slow({bars})')
            body = voices[0] if len(voices) == 1 else "stack(\n  " + ",\n  ".join(voices) + "\n)"
            lines.append(f'const {name} = {body}.sound("{sound}").gain({gain});')
        tracks.append(name)
    head = f"// From a MIDI file{': ' + title if title else ''}. {len(tracks)} tracks, {steps} steps a bar.\n"
    options = f"bpm: {bpm:g}, bars: {bars}" + ("" if loop else ", loop: false, tail: 4")
    source = (head + 'import { note, sound, stack, song } from "walzerjs";\n\n' + "\n".join(lines)
              + f"\n\nexport default song({{ {options} }}, {{ {', '.join(tracks)} }});\n")
    if len(source) > MAX_SOURCE:
        raise MidiError("the file has too many notes for one song; try a shorter part of it")
    return {"source": source, "bpm": bpm, "bars": bars, "seconds": bars * bar_seconds, "tracks": tracks,
            "dropped": dropped}
