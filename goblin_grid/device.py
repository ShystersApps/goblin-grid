"""The real APC mini mk2 link over WinMM. Opening a port is the only place the
app takes the device, so connect() is called only when we mean to use it."""
from __future__ import annotations

import queue

from . import hardware as hw
from .renderer import LedRenderer


class ApcDevice:
    """Interface the engine uses (tests substitute a fake with the same methods)."""

    def __init__(self):
        self.events: "queue.Queue[tuple]" = queue.Queue()
        self.mi = self.mo = None
        self.renderer: LedRenderer | None = None
        self.connected = False

    # -- discovery (does NOT open ports)
    def present(self) -> bool:
        try:
            from . import winmidi
            return hw.find_ports(winmidi.list_inputs(), winmidi.list_outputs()) is not None
        except Exception:
            return False

    # -- connection
    def connect(self) -> tuple[bool, str]:
        if self.connected:
            return True, "connected"
        try:
            from . import winmidi
            ins, outs = winmidi.list_inputs(), winmidi.list_outputs()
            found = hw.find_ports(ins, outs)
            if found is None:
                return False, "APC mini mk2 not found (is it plugged in?)"
            i, o = found
            mo = winmidi.MidiOut(o, outs[o])
            try:
                mi = winmidi.MidiIn(i, self._on_midi, ins[i])
            except Exception:
                mo.close()
                raise
        except Exception as exc:
            return False, f"Could not open the APC ({exc}). Another program may be using it."
        self.mi, self.mo = mi, mo
        self.renderer = LedRenderer(mo)
        self.connected = True
        try:
            mo.send(hw.fader_dump_request())
        except Exception:
            pass
        return True, "connected"

    def close(self) -> None:
        if self.renderer is not None and self.connected:
            try:
                self.renderer.clear()
            except Exception:
                pass
        for p in (self.mi, self.mo):
            try:
                if p is not None:
                    p.close()
            except Exception:
                pass
        self.mi = self.mo = self.renderer = None
        self.connected = False

    # -- output
    def draw(self, dev) -> None:
        if self.renderer:
            self.renderer.draw(dev)

    def button(self, name: str, state: str) -> None:
        if self.renderer:
            self.renderer.button(name, state)

    def clear(self) -> None:
        if self.renderer:
            self.renderer.clear()

    # -- input (WinMM thread -> queue)
    def _on_midi(self, msg: bytes) -> None:
        ev = parse_midi(msg)
        if ev:
            self.events.put(ev)


def parse_midi(msg: bytes):
    """-> ('pad', x, y, pressed) | ('button', name, pressed) | ('fader', index, raw) | ('faders', [..]) | None"""
    if not msg:
        return None
    st = msg[0]
    if st == 0xF0:
        vals = hw.parse_fader_dump(msg)
        return ("faders", vals) if vals else None
    kind = st & 0xF0
    if kind in (0x90, 0x80) and len(msg) >= 3:
        note, vel = msg[1], msg[2]
        pressed = kind == 0x90 and vel > 0
        pad = hw.note_to_pad(note)
        if pad is not None:
            return ("pad", pad[1], pad[0], pressed)
        name = hw.button_name(note)
        if name:
            return ("button", name, pressed)
    elif kind == 0xB0 and len(msg) >= 3 and msg[1] in hw.FADER_CCS:
        return ("fader", msg[1] - hw.FADER_CCS[0], msg[2])
    return None
