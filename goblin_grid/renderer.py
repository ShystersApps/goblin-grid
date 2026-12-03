"""LED renderer: device frames -> MIDI, sending only what changed."""
from __future__ import annotations

from . import hardware as hw
from .surface import SIZE

_STATE = {s: i for i, s in enumerate(hw.BUTTON_STATES)}


class LedRenderer:
    def __init__(self, out):
        self.out = out
        self.shadow: dict[int, bytes] = {}
        self.stats = {"led_msgs": 0, "send_errors": 0}
        self.buttons = hw.button_notes()
        self.led_notes = (list(range(64)) + list(hw.TRACK_BUTTONS) + list(hw.SCENE_BUTTONS))

    def _send(self, note: int, msg: bytes) -> None:
        if self.shadow.get(note) == msg:
            return
        try:
            self.out.send(msg)
            self.shadow[note] = msg
            self.stats["led_msgs"] += 1
        except Exception:
            self.stats["send_errors"] += 1

    def draw(self, dev) -> None:
        for y in range(SIZE):
            for x in range(SIZE):
                n = hw.pad_note(y, x)
                self._send(n, hw.pad_message(n, dev[y][x]))

    def button(self, name: str, state: str) -> None:
        n = self.buttons.get(name)
        if n is None or name == "shift":
            return
        self._send(n, hw.button_message(n, _STATE.get(state, 0)))

    def clear(self) -> None:
        self.shadow.clear()
        for n in range(64):
            self._send(n, bytes((0x90, n, 0)))
        for n in list(hw.TRACK_BUTTONS) + list(hw.SCENE_BUTTONS):
            self._send(n, hw.button_message(n, 0))
