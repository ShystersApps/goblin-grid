"""Hardware-neutral 8x8 drawing surface.

A Canvas holds float RGB (0..1, linear) per pad. The engine turns a Canvas into
8-bit device colours (gamma + brightness) in one place: `to_device`.
Coordinates: x = column 0..7 (left -> right), y = row 0..7 (top -> bottom).
"""
from __future__ import annotations

import colorsys
import re

SIZE = 8
GAMMA = 2.2

NAMED = {
    "off": (0.0, 0.0, 0.0), "white": (1.0, 1.0, 1.0), "dim_white": (0.25, 0.25, 0.25),
    "red": (1.0, 0.05, 0.02), "orange": (1.0, 0.45, 0.0), "amber": (1.0, 0.6, 0.0),
    "yellow": (1.0, 0.9, 0.1), "lime": (0.55, 1.0, 0.1), "green": (0.1, 1.0, 0.15),
    "teal": (0.0, 0.8, 0.65), "cyan": (0.0, 0.9, 1.0), "sky": (0.1, 0.55, 1.0),
    "blue": (0.1, 0.2, 1.0), "purple": (0.55, 0.1, 1.0), "magenta": (1.0, 0.1, 0.8),
    "pink": (1.0, 0.3, 0.6), "gold": (1.0, 0.75, 0.1), "dark_red": (0.4, 0.0, 0.0),
}
_HEX = re.compile(r"^#([0-9a-fA-F]{6})$")


def rgb_of(value) -> tuple[float, float, float]:
    """Name, '#rrggbb', or (r, g, b) floats 0..1 -> clamped float triple."""
    if isinstance(value, str):
        v = value.strip().lower()
        if v in NAMED:
            return NAMED[v]
        m = _HEX.match(v)
        if m:
            h = m.group(1)
            return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]
        raise ValueError(f"unknown colour {value!r}")
    if isinstance(value, (tuple, list)) and len(value) == 3:
        return tuple(max(0.0, min(1.0, float(c))) for c in value)  # type: ignore[return-value]
    raise ValueError(f"unknown colour {value!r}")


def hsv(h, s=1.0, v=1.0):
    return colorsys.hsv_to_rgb(h % 1.0, max(0.0, min(1.0, s)), max(0.0, min(1.0, v)))


def lerp3(a, b, t):
    t = max(0.0, min(1.0, t))
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def gradient(stops, t):
    t = max(0.0, min(1.0, t))
    n = len(stops) - 1
    i = min(n - 1, int(t * n))
    return lerp3(stops[i], stops[i + 1], t * n - i)


class Canvas:
    """8x8 float RGB. `g[y][x]` is a mutable [r, g, b] list."""

    def __init__(self):
        self.g = [[[0.0, 0.0, 0.0] for _ in range(SIZE)] for _ in range(SIZE)]

    def clear(self) -> "Canvas":
        for row in self.g:
            for p in row:
                p[0] = p[1] = p[2] = 0.0
        return self

    def set(self, x: int, y: int, value) -> None:
        if 0 <= x < SIZE and 0 <= y < SIZE:
            self.g[y][x][:] = rgb_of(value)

    def add(self, x: int, y: int, rgb, k: float = 1.0) -> None:
        if 0 <= x < SIZE and 0 <= y < SIZE:
            p = self.g[y][x]
            for c in range(3):
                p[c] = min(1.0, p[c] + rgb[c] * k)

    def get(self, x: int, y: int) -> tuple[float, float, float]:
        p = self.g[y][x]
        return (p[0], p[1], p[2])

    def is_valid(self) -> bool:
        return (len(self.g) == SIZE and all(len(r) == SIZE for r in self.g)
                and all(0.0 <= c <= 1.0 for r in self.g for p in r for c in p))


Device = list  # 8 rows of 8 (r, g, b) int tuples


def to_device(cv: Canvas, brightness: float = 1.0, gamma: float = GAMMA) -> list:
    """Canvas -> 8x8 grid of (r, g, b) ints 0..255 (gamma, then brightness)."""
    k = max(0.0, min(1.0, brightness))
    out = []
    for row in cv.g:
        out.append([tuple(int(round(255 * (max(0.0, min(1.0, c)) ** gamma) * k)) for c in p)
                    for p in row])
    return out


def blank_device() -> list:
    return [[(0, 0, 0)] * SIZE for _ in range(SIZE)]
