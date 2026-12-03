"""Clock: local time on 8x8 in three styles (settings: clock_style).

digits: hours (orange) and minutes (cyan) alternate every 2 s in a 3x5 font;
        the bottom row fills with the seconds.
binary: BCD columns H H : M M : S S, bottom = 1.
ring:   minutes run clockwise around the edge; the hour fills the centre.
"""
from __future__ import annotations

import time

from .surface import Canvas

FONT = {
    "0": ["###", "#.#", "#.#", "#.#", "###"], "1": [".#.", "##.", ".#.", ".#.", "###"],
    "2": ["###", "..#", "###", "#..", "###"], "3": ["###", "..#", ".##", "..#", "###"],
    "4": ["#.#", "#.#", "###", "..#", "..#"], "5": ["###", "#..", "###", "..#", "###"],
    "6": ["###", "#..", "###", "#.#", "###"], "7": ["###", "..#", ".#.", ".#.", ".#."],
    "8": ["###", "#.#", "###", "#.#", "###"], "9": ["###", "#.#", "###", "..#", "###"],
}
STYLES = ("digits", "binary", "ring")


def ring_cells() -> list[tuple[int, int]]:
    top = [(x, 0) for x in range(8)]
    right = [(7, y) for y in range(1, 8)]
    bottom = [(x, 7) for x in range(6, -1, -1)]
    left = [(0, y) for y in range(6, 0, -1)]
    return top + right + bottom + left


class ClockApp:
    name = "clock"

    def __init__(self, style: str = "digits", now_fn=time.localtime):
        self.style = style if style in STYLES else "digits"
        self.now_fn = now_fn

    def update(self, now: float, dt: float) -> None:
        pass

    def render(self) -> Canvas:
        t = self.now_fn()
        return getattr(self, f"_{self.style}")(t.tm_hour, t.tm_min, t.tm_sec)

    @staticmethod
    def _digits(h, m, s) -> Canvas:
        cv = Canvas()
        show_hours = (s // 2) % 2 == 0
        text, col = (f"{h:02d}", "orange") if show_hours else (f"{m:02d}", "cyan")
        for i, ch in enumerate(text):
            for y, row in enumerate(FONT[ch]):
                for x, c in enumerate(row):
                    if c == "#":
                        cv.set(i * 4 + x, y, col)
        cv.set(0 if show_hours else 7, 6, col)
        for x in range(min(8, s * 8 // 60 + 1)):
            cv.set(x, 7, "dim_white")
        return cv

    @staticmethod
    def _binary(h, m, s) -> Canvas:
        cv = Canvas()
        digits = [h // 10, h % 10, m // 10, m % 10, s // 10, s % 10]
        for d, x, c in zip(digits, [0, 1, 3, 4, 6, 7],
                           ["orange", "orange", "cyan", "cyan", "purple", "purple"]):
            for bit in range(4):
                if d >> bit & 1:
                    cv.set(x, 7 - bit, c)
        return cv

    @staticmethod
    def _ring(h, m, s) -> Canvas:
        cv = Canvas()
        cells = ring_cells()
        lit = round(m / 60 * 28)
        for i, (x, y) in enumerate(cells):
            if i < lit:
                cv.set(x, y, "cyan")
        cv.set(*cells[s * 28 // 60], "white")
        hr = h % 12 or 12
        inner = sorted(((x, y) for y in range(1, 7) for x in range(1, 7)),
                       key=lambda p: abs(p[0] - 3.5) + abs(p[1] - 3.5))
        for x, y in inner[:hr]:
            cv.set(x, y, "orange")
        return cv
