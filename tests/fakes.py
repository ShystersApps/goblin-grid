"""Fakes for offline tests: no MIDI, no audio, no processes."""
import math
import queue

from goblin_grid.audio import NBANDS, WAVE_POINTS, Features


class FakeAudio:
    def __init__(self):
        self.feats = Features()
        self.status = "fake audio"
        self.configured = []
        self.started = self.stopped = 0

    def start(self): self.started += 1
    def stop(self): self.stopped += 1
    def configure(self, *a, **k): self.configured.append((a, k))
    def poll(self, dt): return self.feats


class FakeDevice:
    """Same interface as device.ApcDevice."""

    def __init__(self, fail_times=0):
        self.events = queue.Queue()
        self.connected = False
        self.fail_times = fail_times
        self.connect_calls = 0
        self.close_calls = 0
        self.plugged = True
        self.draws = 0
        self.buttons = {}
        self.renderer = None

    def present(self): return self.plugged

    def connect(self):
        self.connect_calls += 1
        if self.fail_times > 0:
            self.fail_times -= 1
            return False, "Could not open the APC (in use)"
        if not self.plugged:
            return False, "APC mini mk2 not found"
        self.connected = True
        return True, "connected"

    def close(self):
        if self.connected:
            self.close_calls += 1
        self.connected = False

    def draw(self, dev): self.draws += 1
    def button(self, name, state): self.buttons[name] = state
    def clear(self): pass


class FakeSession:
    def __init__(self, key, name, peak=0.0, vol=0.5):
        self.key, self.name, self.peak_value, self.vol = key, name, peak, vol

    def peak(self): return self.peak_value
    def volume(self): return self.vol
    def set_volume(self, v): self.vol = v


class FakeProvider:
    def __init__(self, sessions=None):
        self.sessions = sessions or []
        self.master = 0.3
        self.status = "ready"

    def refresh(self): return list(self.sessions)
    def master_volume(self): return self.master
    def set_master_volume(self, v): self.master = v


def silent():
    return Features([0.0] * NBANDS, 0.0, -90.0, "silent", [0.0] * WAVE_POINTS)


def loud(t, level=0.9):
    """Synthetic signal: pulsing bass, shimmering treble, a sine wave for the scope."""
    pulse = 1.0 if (int(t * 4) % 2 == 0) else 0.15
    bands = [min(1.0, level * pulse * (1 - i * 0.08) + 0.05 * math.sin(t * 3 + i)) for i in range(NBANDS)]
    bands = [max(0.0, b) for b in bands]
    wave = [0.8 * math.sin(2 * math.pi * (i / WAVE_POINTS) * 2 + t * 5) for i in range(WAVE_POINTS)]
    return Features(bands, level, -18.0, "capture", wave)
