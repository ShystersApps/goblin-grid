"""Mixer: Windows per-app volume meters on the pads, faders set the volumes.

Columns 1-8 = up to 8 apps that have an audio session on the default output
(meter bar in each app's own colour, a dim marker at its volume). Faders 1-8 set
those apps' volume with soft takeover (a fader only grabs a volume once it
reaches it); fader 9 is the master volume. The provider is pluggable so the
logic is testable with a fake; the real one uses pycaw (optional).
"""
from __future__ import annotations

import math
import zlib

from .surface import Canvas, hsv, rgb_of

REFRESH_S = 1.5
STALE_SLOT_S = 10.0
PICKUP_WINDOW = 0.04


class Pickup:
    """Soft takeover on a 0..1 scale: ignore moves until the fader meets the target."""

    def __init__(self):
        self.armed = False
        self.last = None

    def reset(self) -> None:
        self.armed, self.last = False, None

    def feed(self, value: float, target) -> bool:
        if not self.armed:
            if target is None or abs(value - target) <= PICKUP_WINDOW:
                self.armed = True
            elif self.last is not None and (self.last - target) * (value - target) < 0:
                self.armed = True
        self.last = value
        return self.armed


def app_color(name: str) -> tuple[float, float, float]:
    h = (zlib.crc32(name.lower().encode("utf-8")) % 360) / 360.0
    return hsv(h, 0.85, 1.0)


class PycawProvider:
    """Real provider. All COM use happens on the thread that calls refresh()."""

    def __init__(self):
        self.status = "ready"
        self.available = True
        self._init = False
        self._master = None

    def _ensure(self) -> bool:
        if self._init:
            return self.available
        self._init = True
        try:
            import comtypes
            comtypes.CoInitialize()
            from pycaw.pycaw import AudioUtilities, IAudioMeterInformation  # noqa: F401
        except Exception as exc:
            self.available = False
            self.status = f"Mixer needs pycaw (pip install pycaw): {exc}"
        return self.available

    def refresh(self) -> list:
        if not self._ensure():
            return []
        try:
            from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
            out = []
            for s in AudioUtilities.GetAllSessions():
                try:
                    if s.Process is not None:
                        name = s.Process.name()
                        key = f"{name}#{s.ProcessId}"
                    else:
                        name = (s.DisplayName or "").strip()
                        key = f"{name}#sys"
                    if not name or name.startswith("@"):
                        name, key = "System sounds", "system"
                    if name.lower().endswith(".exe"):
                        name = name[:-4]
                    meter = s._ctl.QueryInterface(IAudioMeterInformation)
                    out.append(_PycawSession(key, name, s.SimpleAudioVolume, meter))
                except Exception:
                    continue
            self.status = "ready"
            return out
        except Exception as exc:
            self.status = f"Mixer error: {exc}"
            return []

    def _vol(self):
        if self._master is None:
            from pycaw.pycaw import AudioUtilities
            self._master = AudioUtilities.GetSpeakers().EndpointVolume
        return self._master

    def master_volume(self):
        try:
            return float(self._vol().GetMasterVolumeLevelScalar())
        except Exception:
            self._master = None
            return None

    def set_master_volume(self, v: float) -> None:
        try:
            self._vol().SetMasterVolumeLevelScalar(max(0.0, min(1.0, v)), None)
        except Exception:
            self._master = None


class _PycawSession:
    def __init__(self, key, name, vol, meter):
        self.key, self.name, self._vol, self._meter = key, name, vol, meter

    def peak(self) -> float:
        try:
            return float(self._meter.GetPeakValue())
        except Exception:
            return 0.0

    def volume(self):
        try:
            return float(self._vol.GetMasterVolume())
        except Exception:
            return None

    def set_volume(self, v: float) -> None:
        try:
            self._vol.SetMasterVolume(max(0.0, min(1.0, v)), None)
        except Exception:
            pass


class MixerApp:
    name = "mixer"

    def __init__(self, provider=None, log=print):
        self.provider = provider if provider is not None else PycawProvider()
        self.log = log
        self.sessions: dict[str, object] = {}
        self.slots: list = [None] * 8              # slot -> session key
        self.last_active: dict[str, float] = {}
        self.pickups = [Pickup() for _ in range(9)]
        self.peaks = [0.0] * 8
        self.next_refresh = 0.0
        self.refresh_s = REFRESH_S
        self.now = 0.0

    @property
    def status(self) -> str:
        return getattr(self.provider, "status", "ready")

    # ---- session bookkeeping
    def refresh(self, now: float) -> None:
        sessions = {s.key: s for s in self.provider.refresh()}
        self.sessions = sessions
        for k, s in sessions.items():
            if s.peak() > 0.002:
                self.last_active[k] = now
        for i, k in enumerate(self.slots):          # forget vanished apps
            if k is not None and k not in sessions:
                self.slots[i] = None
                self.pickups[i].reset()
        newcomers = sorted((k for k in sessions if k not in self.slots),
                           key=lambda k: -self.last_active.get(k, -1e9))
        for k in newcomers:
            if k in self.slots:
                continue
            free = next((i for i, v in enumerate(self.slots) if v is None), None)
            if free is None:
                if self.last_active.get(k) is None or now - self.last_active[k] > 1.0:
                    continue                          # only active apps may displace someone
                stale = [i for i, v in enumerate(self.slots)
                         if now - self.last_active.get(v, -1e9) > STALE_SLOT_S]
                if not stale:
                    continue
                free = max(stale, key=lambda i: now - self.last_active.get(self.slots[i], -1e9))
            self.slots[free] = k
            self.pickups[free].reset()

    def update(self, now: float, dt: float) -> None:
        self.now = now
        if now >= self.next_refresh:
            self.next_refresh = now + self.refresh_s
            try:
                self.refresh(now)
            except Exception as exc:
                self.log(f"[mixer] refresh failed: {exc}")
        for i, k in enumerate(self.slots):
            s = self.sessions.get(k) if k else None
            p = s.peak() if s else 0.0
            if p > 0.002:
                self.last_active[k] = now
            self.peaks[i] = max(p, self.peaks[i] - 3.0 * dt)

    # ---- faders (always active, in every mode)
    def on_fader(self, index: int, value: float) -> None:
        value = max(0.0, min(1.0, value))
        if index == 8:
            cur = self.provider.master_volume() if hasattr(self.provider, "master_volume") else None
            if self.pickups[8].feed(value, cur):
                self.provider.set_master_volume(value)
            return
        if not (0 <= index < 8):
            return
        k = self.slots[index]
        s = self.sessions.get(k) if k else None
        if s is None:
            return
        if self.pickups[index].feed(value, s.volume()):
            s.set_volume(value)

    # ---- display
    def render(self) -> Canvas:
        cv = Canvas()
        for x, k in enumerate(self.slots):
            s = self.sessions.get(k) if k else None
            if s is None:
                continue
            col = app_color(s.name)
            level = math.sqrt(max(0.0, min(1.0, self.peaks[x])))
            n = math.ceil(level * 8 - 0.05) if level > 0.01 else 0
            for i in range(n):
                cv.set(x, 7 - i, col)
            vol = s.volume()
            if vol is not None:
                y = 7 - int(round(max(0.0, min(1.0, vol)) * 7))
                if n <= 7 - y:
                    cv.set(x, y, (0.25, 0.25, 0.25))
            if n == 0 and (vol is None or 7 - int(round(vol * 7)) != 7):
                cv.set(x, 7, tuple(c * 0.2 for c in col))
        return cv

    def column_names(self) -> list:
        return [self.sessions[k].name if k in self.sessions else "" for k in
                [v if v is not None else "" for v in self.slots]]
