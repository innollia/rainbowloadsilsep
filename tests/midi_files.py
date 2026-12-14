"""Small Standard MIDI Files for tests, written here so no file of anyone else's is needed."""
import struct


def _var(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


def track(events, name: str = "") -> bytes:
    """events: (tick, bytes) in any order."""
    body, last = b"", 0
    if name:
        body += b"\x00\xff\x03" + _var(len(name)) + name.encode()
    for tick, data in sorted(events, key=lambda e: e[0]):
        body += _var(tick - last) + data
        last = tick
    body += b"\x00\xff\x2f\x00"
    return b"MTrk" + struct.pack(">I", len(body)) + body


def notes(channel, spans, velocity=100, program=None):
    """spans: (start tick, end tick, pitch)."""
    events = [(0, bytes([0xC0 | channel, program]))] if program is not None else []
    for start, end, pitch in spans:
        events += [(start, bytes([0x90 | channel, pitch, velocity])), (end, bytes([0x80 | channel, pitch, 0]))]
    return events


def smf(tracks, division=480, bpm=None) -> bytes:
    head = b"MThd" + struct.pack(">IHHH", 6, 1, len(tracks) + (1 if bpm else 0), division)
    tempo = [track([(0, b"\xff\x51\x03" + int(60_000_000 / bpm).to_bytes(3, "big"))])] if bpm else []
    return head + b"".join(tempo + list(tracks))


def demo() -> bytes:
    """Two bars at 90 bpm: a piano melody that holds a note across the bar line, a chord, and drums."""
    q = 480
    melody = notes(0, [(0, q, 67), (q, 2 * q, 69), (2 * q, 5 * q, 72), (5 * q, 6 * q, 74), (6 * q, 8 * q, 72)],
                   program=0)
    chords = notes(1, [(0, 4 * q, 48), (0, 4 * q, 52), (0, 4 * q, 55), (4 * q, 8 * q, 53)], velocity=70, program=48)
    drums = notes(9, [(i * q, i * q + 60, 36) for i in range(0, 8, 2)] + [(i * q, i * q + 60, 38) for i in range(1, 8, 2)]
                  + [(i * q // 2, i * q // 2 + 30, 42) for i in range(16)])
    return smf([track(melody, "Melody"), track(chords, "Strings"), track(drums, "Kit")], bpm=90)
