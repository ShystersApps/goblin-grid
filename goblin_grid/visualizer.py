"""The nine sound visualizers. One Visualizer holds the shared analysis state
(smoothed bands, peaks, beat, centroid) and draws whichever mode is selected."""
from __future__ import annotations

import math
import random

from .audio import NBANDS, BeatDetector, Features
from .surface import SIZE, Canvas, gradient, hsv, lerp3

VIS_MODES = ("ember_ice", "tide", "rainbow", "fireworks",
             "cauldron", "waterfall", "lightning", "scope", "hoard")
FALL_PER_S = 2.0

EMBER = [(0.45, 0.0, 0.02), (1.0, 0.18, 0.0), (0.95, 0.04, 0.55), (0.1, 0.35, 1.0)]
RED, BLUE = (1.0, 0.08, 0.02), (0.12, 0.3, 1.0)
GOBLIN_FIRE = [(0.0, 0.0, 0.0), (0.30, 0.0, 0.50), (0.92, 0.05, 0.62), (1.0, 0.5, 0.0), (1.0, 1.0, 0.8)]
GOBLIN_GREEN = (0.30, 1.0, 0.15)
LIME_FLASH = (0.85, 1.0, 0.55)
STORM = (0.20, 0.03, 0.34)
BOLT_CORE = (0.95, 0.88, 1.0)
BOLT_GLOW = (0.55, 0.25, 1.0)
PHOSPHOR = (0.15, 1.0, 0.3)
GOLD, AMBER, GEM = (1.0, 0.76, 0.08), (1.0, 0.48, 0.04), (0.15, 1.0, 0.4)


class Visualizer:
    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.mode = "rainbow"
        self.feats = Features()
        self.disp = [0.0] * NBANDS
        self.peak = [0.0] * NBANDS
        self.peak_hold = [0.0] * NBANDS
        self.beat = BeatDetector()
        self.beat_env = 0.0
        self.beat_strength = 0.0
        self.centroid = 0.0
        self.now = 0.0
        self.cv = Canvas()
        self._reset()

    # ---- mode handling
    def set_mode(self, name: str) -> None:
        if name not in VIS_MODES:
            raise ValueError(f"unknown visualizer {name!r}")
        if name != self.mode:
            self.mode = name
            self._reset()

    def _reset(self) -> None:
        self.rings, self.rockets, self.particles, self.sparkles = [], [], [], []
        self.hue0, self.flash = 0.0, 0.0
        # cauldron
        self.bubbles, self.pops, self.spawn_acc, self.liquid = [], [], 0.0, 1.0
        # waterfall
        self.hist = [[0.0] * NBANDS for _ in range(SIZE)]
        self.wf_acc = [0.0] * NBANDS
        self.wf_t = 0.0
        # lightning
        self.bolts, self.storm_flash, self.prev_treb, self.bolt_t = [], 0.0, 0.0, -1.0
        # scope
        self.phos = [[0.0] * SIZE for _ in range(SIZE)]
        self.scope_peak = 0.05
        # hoard
        self.coins = []
        self.stacks = [[] for _ in range(SIZE)]
        self.decay_t = [0.0] * SIZE
        self.hop = [0.0] * SIZE
        self.coin_acc = [0.0] * SIZE

    # ---- per frame
    def step(self, feats: Features, dt: float, now: float) -> None:
        dt = max(0.001, min(0.2, dt))
        self.now, self.feats = now, feats
        bands = (list(feats.bands) + [0.0] * NBANDS)[:NBANDS]
        fall = FALL_PER_S * dt
        for i, b in enumerate(bands):
            self.disp[i] = max(b, self.disp[i] - fall)
            if self.disp[i] >= self.peak[i]:
                self.peak[i] = self.disp[i]
                self.peak_hold[i] = now + 0.25
            elif now > self.peak_hold[i]:
                self.peak[i] = max(self.disp[i], self.peak[i] - 0.55 * dt)
        tot = sum(bands)
        if tot > 0.02:
            c = sum(i * b for i, b in enumerate(bands)) / tot / (NBANDS - 1)
            self.centroid += (c - self.centroid) * min(1.0, dt * 6)
        strength = self.beat.feed(bands, now, dt) if feats.level > 0.02 else 0.0
        self.beat_env = max(0.0, self.beat_env - dt / 0.18)
        self.beat_strength = strength
        if strength:
            self.beat_env = 1.0
            self._on_beat(strength, bands)
        self.cv.clear()
        getattr(self, "_draw_" + self.mode)(self.cv, dt, now, bands)
        if self.mode in VIS_MODES[:4]:
            self._idle(self.cv, now)

    def render(self) -> Canvas:
        return self.cv

    # ---- shared bits
    def _idle(self, g, now: float) -> None:
        """Very dim shimmer that fades in as the sound fades out."""
        k = 1.0 - min(1.0, self.feats.level * 4)
        if k <= 0.01:
            return
        tint = gradient(EMBER, (math.sin(now * 0.13) + 1) / 2)
        for y in range(SIZE):
            for x in range(SIZE):
                s = 0.5 + 0.5 * math.sin(now * 0.9 + x * 0.7 + y * 1.1)
                v = 0.26 * s * s * k
                p = g.g[y][x]
                for c in range(3):
                    p[c] = max(p[c], tint[c] * v)

    def _on_beat(self, strength: float, bands: list[float]) -> None:
        mode = self.mode
        if mode == "tide":
            self.rings.append((self.now, lerp3(RED, BLUE, self.centroid), strength))
            self.rings = self.rings[-6:]
        elif mode == "rainbow":
            self.flash = 1.0
            self.hue0 += 0.12
        elif mode == "fireworks":
            col = max(range(NBANDS), key=lambda i: bands[i])
            top = self.rng.uniform(1.0, 4.0)
            self.rockets.append({"x": col, "y": 7.0, "vy": -(7.0 - top) / 0.3, "age": 0.0,
                                 "hue": col / (NBANDS - 1) * 0.78, "s": strength})
            self.rockets = self.rockets[-6:]
        elif mode == "cauldron":
            keep = []
            for b in self.bubbles:
                if b["y"] < 3.6:
                    self.pops.append({"x": b["x"], "y": b["y"], "age": 0.0})
                else:
                    keep.append(b)
            self.bubbles = keep
        elif mode == "lightning" and strength >= 0.75:
            self.storm_flash = 1.0
        elif mode == "hoard":
            self.hop = [0.0001] * SIZE      # >0 = a hop is running (progress 0..1)

    # ---- 1 ember_ice
    def _draw_ember_ice(self, cv, dt, now, bands) -> None:
        punch = 1.0 + 0.55 * self.beat_env
        for x in range(SIZE):
            h = self.disp[x] * SIZE
            for r in range(SIZE):
                cov = max(0.0, min(1.0, h - r))
                if cov > 0:
                    cv.add(x, 7 - r, gradient(EMBER, r / 7.0), cov * punch)
            cap = int(self.peak[x] * SIZE - 0.001)
            if self.peak[x] > 0.05 and cap >= int(h) and 0 <= cap < SIZE:
                cv.g[7 - cap][x][:] = [0.75, 0.9, 1.0]

    # ---- 2 tide
    def _draw_tide(self, cv, dt, now, bands) -> None:
        life = 0.4
        self.rings = [r for r in self.rings if now - r[0] < life]
        lvl = max(self.feats.level, sum(self.disp) / NBANDS)
        core = lerp3(RED, BLUE, self.centroid)
        rad = 0.7 + 2.0 * lvl + 0.5 * self.beat_env
        for y in range(SIZE):
            for x in range(SIZE):
                d = math.hypot(x - 3.5, y - 3.5)
                if lvl > 0.01:
                    v = math.exp(-(d / rad) ** 2) * min(1.0, 0.25 + lvl * 1.1)
                    cv.add(x, y, core, v)
                for t0, col, st in self.rings:
                    age = (now - t0) / life
                    v = math.exp(-((d - age * 5.8) / 0.85) ** 2) * (1.0 - age) * (0.6 + 0.4 * st)
                    cv.add(x, y, col, v)

    # ---- 3 rainbow
    def _draw_rainbow(self, cv, dt, now, bands) -> None:
        self.hue0 += dt * (0.04 + 0.5 * self.feats.level)
        self.flash = max(0.0, self.flash - dt / 0.22)
        sat = 0.8 + 0.2 * self.flash
        for x in range(SIZE):
            hue = self.hue0 + x / SIZE * 0.75
            h = self.disp[x] * 4.0
            for d in range(4):
                cov = max(0.0, min(1.0, h - d))
                if cov <= 0:
                    continue
                rgb = hsv(hue, sat, 0.55 + 0.45 * cov + 0.2 * self.flash)
                for y in (3 - d, 4 + d):
                    cv.add(x, y, rgb, cov)
        if self.flash > 0.01:
            for y in range(SIZE):
                for x in range(SIZE):
                    cv.add(x, y, hsv(self.hue0 + x / SIZE * 0.75 + y * 0.03, 1.0, 1.0), 0.3 * self.flash)

    # ---- 4 fireworks
    def _draw_fireworks(self, cv, dt, now, bands) -> None:
        rng = self.rng
        if self.feats.level > 0.02:
            for y in range(SIZE):
                for x in range(SIZE):
                    s = 0.5 + 0.5 * math.sin(now * 0.8 + x * 0.9 - y * 0.6)
                    cv.add(x, y, hsv(0.72, 0.8, 1.0), 0.22 * (0.5 + 0.5 * s) * self.feats.level ** 0.5)
        live = []
        for r in self.rockets:
            r["age"] += dt
            r["y"] += r["vy"] * dt
            if r["age"] >= 0.3:
                for _ in range(rng.randint(6, 10)):
                    a = rng.uniform(0, 2 * math.pi)
                    sp = rng.uniform(2.5, 5.0)
                    self.particles.append({"x": float(r["x"]), "y": max(0.0, r["y"]),
                                           "vx": math.cos(a) * sp, "vy": math.sin(a) * sp - 1.0,
                                           "life": rng.uniform(0.6, 1.0), "age": 0.0,
                                           "hue": r["hue"] + rng.uniform(-0.04, 0.04)})
                continue
            live.append(r)
            col = hsv(r["hue"], 0.5, 1.0)
            cv.add(int(round(r["x"])), int(round(r["y"])), col, 1.0)
            cv.add(int(round(r["x"])), int(round(r["y"])) + 1, col, 0.4)
        self.rockets = live
        alive = []
        for p in self.particles:
            p["age"] += dt
            if p["age"] >= p["life"]:
                continue
            p["vy"] += 6.0 * dt
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
            if p["y"] > 8.5 or p["x"] < -1 or p["x"] > 8:
                continue
            cv.add(int(round(p["x"])), int(round(p["y"])), hsv(p["hue"], 0.85, 1.0), 1.0 - p["age"] / p["life"])
            alive.append(p)
        self.particles = alive[-80:]
        treble = sum(self.disp[5:]) / 3
        if treble > 0.08 and rng.random() < min(1.0, treble * 14 * dt * 3):
            self.sparkles.append({"x": rng.randrange(SIZE), "y": rng.randrange(SIZE), "age": 0.0,
                                  "hue": rng.uniform(0.45, 0.8)})
        keep = []
        for s in self.sparkles:
            s["age"] += dt
            if s["age"] < 0.18:
                cv.add(s["x"], s["y"], hsv(s["hue"], 0.4, 1.0), 1.0 - s["age"] / 0.18)
                keep.append(s)
        self.sparkles = keep

    # ---- 5 cauldron
    def _draw_cauldron(self, cv, dt, now, bands) -> None:
        rng = self.rng
        bass = sum(self.disp[:2]) / 2
        mids = sum(self.disp[2:5]) / 3
        target = 1.0 + self.feats.level * 2.6
        self.liquid += (target - self.liquid) * min(1.0, dt * 5)
        self.spawn_acc += bass * 14.0 * dt
        speed = 1.2 + mids * 5.5
        while self.spawn_acc >= 1.0:
            self.spawn_acc -= 1.0
            self.bubbles.append({"x": rng.uniform(0.2, 6.8), "y": 7.0 - self.liquid + 0.5,
                                 "vy": -speed * rng.uniform(0.8, 1.2),
                                 "big": bass > 0.45 and rng.random() < bass, "wob": rng.uniform(0, 6.3)})
        self.bubbles = self.bubbles[-40:]
        alive = []
        for b in self.bubbles:
            b["y"] += b["vy"] * dt
            b["x"] += math.sin(now * 3 + b["wob"]) * 0.4 * dt
            if b["y"] < -0.5:
                continue
            xi, yi = int(round(b["x"])), int(round(b["y"]))
            cv.add(xi, yi, GOBLIN_GREEN, 0.9)
            if b["big"]:
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    cv.add(xi + dx, yi + dy, GOBLIN_GREEN, 0.35)
            alive.append(b)
        self.bubbles = alive
        # liquid: dark green glow, brighter at the surface
        top = 8.0 - self.liquid
        for y in range(SIZE):
            cov = max(0.0, min(1.0, y + 1 - top))
            if cov <= 0:
                continue
            for x in range(SIZE):
                shimmer = 0.75 + 0.25 * math.sin(now * 2.2 + x * 0.9 + y)
                surf = 1.0 if y - top < 1.0 else 0.6
                cv.add(x, y, (0.03, 0.30 * surf, 0.04), cov * shimmer)
        livep = []
        for p in self.pops:
            p["age"] += dt
            if p["age"] >= 0.25:
                continue
            f = 1.0 - p["age"] / 0.25
            xi, yi = int(round(p["x"])), int(round(p["y"]))
            cv.add(xi, yi, (1.0, 1.0, 0.9), f)
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                cv.add(xi + dx, yi + dy, LIME_FLASH, f * 0.7 * (0.5 + p["age"] * 2))
            livep.append(p)
        self.pops = livep

    # ---- 6 waterfall
    def _draw_waterfall(self, cv, dt, now, bands) -> None:
        self.wf_acc = [max(a, b) for a, b in zip(self.wf_acc, bands)]
        self.wf_t += dt
        while self.wf_t >= 0.07:
            self.wf_t -= 0.07
            self.hist = [list(self.wf_acc)] + self.hist[:-1]
            self.wf_acc = [0.0] * NBANDS
        for y in range(SIZE):
            for x in range(SIZE):
                v = self.hist[y][x]
                if v > 0.02:
                    cv.g[y][x][:] = gradient(GOBLIN_FIRE, v ** 0.9)

    # ---- 7 lightning
    def _bolt_path(self, col: int, y0: int):
        path, c = [], col
        for y in range(y0, SIZE):
            path.append((c, y))
            c = max(0, min(SIZE - 1, c + self.rng.choice((-1, 0, 1)) if self.rng.random() < 0.75 else c))
        return path

    def _draw_lightning(self, cv, dt, now, bands) -> None:
        rng = self.rng
        lvl = self.feats.level
        breathe = 0.5 + 0.5 * math.sin(now * 1.3)
        bg = 0.10 + lvl * 0.55 * (0.6 + 0.4 * breathe)
        for y in range(SIZE):
            for x in range(SIZE):
                cv.add(x, y, STORM, bg * (0.8 + 0.2 * math.sin(x * 0.8 + y * 0.5 + now)))
        treb = sum(bands[4:]) / 4
        flux = treb - self.prev_treb
        self.prev_treb = treb
        trig = (flux > 0.16 and treb > 0.2) or (self.beat_strength >= 0.5 and treb > 0.12)
        if trig and now - self.bolt_t > 0.07:
            self.bolt_t = now
            path = self._bolt_path(rng.randrange(SIZE), 0)
            paths = [path]
            if rng.random() < 0.5 and len(path) > 3:
                fy = rng.randrange(2, 6)
                fc = path[fy][0]
                paths.append(self._bolt_path(max(0, min(SIZE - 1, fc + rng.choice((-1, 1)))), fy))
            self.bolts.append({"paths": paths, "age": 0.0})
        self.storm_flash = max(0.0, self.storm_flash - dt / 0.12)
        if self.storm_flash > 0:
            for y in range(SIZE):
                for x in range(SIZE):
                    cv.add(x, y, (0.7, 0.55, 1.0), 0.45 * self.storm_flash)
        live = []
        for b in self.bolts:
            b["age"] += dt
            if b["age"] >= 0.15:
                continue
            f = 1.0 - b["age"] / 0.15
            for path in b["paths"]:
                for (x, y) in path:
                    for dx in (-1, 1):
                        cv.add(x + dx, y, BOLT_GLOW, 0.35 * f)
                    cv.add(x, y, BOLT_CORE, f)
            live.append(b)
        self.bolts = live[-6:]

    # ---- 8 scope
    def _draw_scope(self, cv, dt, now, bands) -> None:
        w = (list(self.feats.wave) + [0.0] * 32)[:32]
        cols = [sum(w[i * 4:(i + 1) * 4]) / 4 for i in range(SIZE)]
        pk = max(abs(v) for v in cols)
        self.scope_peak = max(pk, self.scope_peak * math.exp(-dt / 1.5), 0.02)
        decay = math.exp(-dt / 0.12)
        self.phos = [[v * decay for v in row] for row in self.phos]
        quiet = self.feats.level < 0.02
        ys = [max(0, min(7, int(3.5 - (v / self.scope_peak) * 3.5 + 0.5))) for v in cols]
        if quiet:
            ys = [4] * SIZE
        for x in range(SIZE):
            lo = hi = ys[x]
            if x > 0:
                m = (ys[x - 1] + ys[x]) // 2
                lo, hi = min(lo, m), max(hi, m)
            if x < SIZE - 1:
                m = (ys[x + 1] + ys[x] + 1) // 2
                lo, hi = min(lo, m), max(hi, m)
            for y in range(lo, hi + 1):
                self.phos[y][x] = max(self.phos[y][x], 0.35 if quiet else 1.0)
        for y in range(SIZE):
            for x in range(SIZE):
                v = self.phos[y][x]
                if v > 0.02:
                    col = lerp3(PHOSPHOR, (0.8, 1.0, 0.85), max(0.0, v - 0.85) / 0.15)
                    cv.add(x, y, col, v)

    # ---- 9 hoard
    def _draw_hoard(self, cv, dt, now, bands) -> None:
        rng = self.rng
        for x in range(SIZE):
            self.coin_acc[x] += self.disp[x] * 7.0 * dt
            if self.coin_acc[x] >= 1.0 and len(self.coins) < 30:
                self.coin_acc[x] -= 1.0
                self.coins.append({"x": x, "y": -0.5, "vy": rng.uniform(3.0, 5.0),
                                   "gem": rng.random() < 0.05, "tone": rng.random() < 0.4})
            self.coin_acc[x] = min(self.coin_acc[x], 1.5)
        alive = []
        for c in self.coins:
            c["vy"] += 14.0 * dt
            c["y"] += c["vy"] * dt
            x = c["x"]
            floor = 7 - len(self.stacks[x])
            if c["y"] >= floor:
                if len(self.stacks[x]) < 7:
                    self.stacks[x].append("gem" if c["gem"] else ("amber" if c["tone"] else "gold"))
                continue
            col = GEM if c["gem"] else GOLD
            cv.add(x, int(round(c["y"])), col, 1.0)
            cv.add(x, int(round(c["y"])) - 1, col, 0.25)
            alive.append(c)
        self.coins = alive
        for x in range(SIZE):
            st = self.stacks[x]
            if st:
                self.decay_t[x] += dt
                if self.decay_t[x] >= 1.8 + 0.25 * x % 1.0:
                    self.decay_t[x] = 0.0
                    st.pop()
            if self.hop[x] > 0:
                self.hop[x] += dt / 0.28
                if self.hop[x] >= 1.0:
                    self.hop[x] = 0.0
            for i, kind in enumerate(st):
                y = 7 - i
                if i == len(st) - 1 and self.hop[x] > 0:
                    y -= math.sin(math.pi * self.hop[x]) * 1.6
                col = GEM if kind == "gem" else (AMBER if kind == "amber" else GOLD)
                shade = 0.55 + 0.45 * (i / 6.0)
                yi = int(round(y))
                cv.add(x, yi, col, shade)
                if i == len(st) - 1 and yi < 7 - i:
                    cv.add(x, yi + 1, col, 0.2)
