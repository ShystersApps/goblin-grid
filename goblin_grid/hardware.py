"""Akai APC mini mk2: MIDI knowledge in one place (Akai's published protocol).

Pads: notes 0-63, bottom-left = 0. True RGB per pad via SysEx
F0 47 7F 4F 24 <len> <start> <end> R(msb,lsb) G B F7.
Track buttons (below the grid) and scene buttons (right column) are single
colour: velocity 0 off / 1 on / 2 blink. Faders send absolute CC 48..56.
"""
from __future__ import annotations

PORT_HINT = "APC mini mk2"
PORT_EXCLUDE = ("MIDIIN2", "MIDIOUT2")
GRID = 8
FADER_CCS = tuple(range(0x30, 0x39))        # 48..56, 56 = master
TRACK_BUTTONS = tuple(range(0x64, 0x6C))    # 100..107
SCENE_BUTTONS = tuple(range(0x70, 0x78))    # 112..119
SHIFT_NOTE = 0x7A                           # 122
BUTTON_STATES = ("off", "on", "blink")


def pad_note(row: int, col: int) -> int:
    """row 0 = top."""
    return (GRID - 1 - row) * GRID + col


def note_to_pad(note: int):
    if 0 <= note < GRID * GRID:
        return (GRID - 1 - note // GRID, note % GRID)
    return None


def rgb_sysex(start: int, end: int, rgb) -> bytes:
    body = [start, end]
    for c in rgb:
        c = max(0, min(255, int(c)))
        body += [c >> 7, c & 0x7F]
    n = len(body)
    return bytes([0xF0, 0x47, 0x7F, 0x4F, 0x24, n >> 7, n & 0x7F, *body, 0xF7])


def pad_message(note: int, rgb) -> bytes:
    if not any(rgb):
        return bytes((0x90, note, 0))
    return rgb_sysex(note, note, rgb)


def button_message(note: int, state: int) -> bytes:
    return bytes((0x90, note & 0x7F, max(0, min(2, state))))


def button_notes() -> dict[str, int]:
    d = {f"track{i + 1}": n for i, n in enumerate(TRACK_BUTTONS)}
    d.update({f"scene{i + 1}": n for i, n in enumerate(SCENE_BUTTONS)})
    d["shift"] = SHIFT_NOTE
    return d


def button_name(note: int):
    for k, v in button_notes().items():
        if v == note:
            return k
    return None


def fader_dump_request() -> bytes:
    return bytes((0xF0, 0x47, 0x7F, 0x4F, 0x60, 0x00, 0x04, 0x00, 0x01, 0x00, 0x00, 0xF7))


def parse_fader_dump(msg: bytes):
    if msg[:5] == bytes((0xF0, 0x47, 0x7F, 0x4F, 0x61)) and len(msg) >= 17:
        return list(msg[7:16])
    return None


def find_ports(inputs: list[str], outputs: list[str]):
    """(in_index, out_index) of the mk2 main ports, or None."""
    def pick(names):
        for i, n in enumerate(names):
            nl = n.lower()
            if PORT_HINT.lower() in nl and not any(e.lower() in nl for e in PORT_EXCLUDE):
                return i
        return None
    i, o = pick(inputs), pick(outputs)
    if i is None or o is None:
        return None
    return i, o
