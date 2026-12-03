"""Audio sources -> Features (8 log bands, loudness, tiny waveform).

Sources (chosen in the GUI, saved in settings):
  default      WASAPI loopback of the default output device (follows changes)
  device:NAME  loopback of one named device
  voicemeeter  optional: spectrum from loopback of the virtual strips routed to a
               bus, loudness from that bus's meter (one shared Voicemeeter session)

numpy / pyaudiowpatch / Voicemeeter are all optional: anything missing turns into
a plain status message (`AudioSource.status`), never an exception.
Capture callbacks only copy samples into a ring; analysis runs in poll().
"""
from __future__ import annotations

import math
import threading
import time

# PortAudio's init/terminate are not thread-safe: two threads creating
# PyAudio() at once crashes the process (seen on Windows). Serialize them.
_PA_LOCK = threading.RLock()


def _new_pa(pw):
    with _PA_LOCK:
        return pw.PyAudio()


def _end_pa(pa):
    with _PA_LOCK:
        pa.terminate()
from dataclasses import dataclass, field

NBANDS = 8
FFT_N = 2048
SILENCE_DB = -60.0
WAVE_POINTS = 32
WAVE_SECONDS = 0.02
RECHECK_S = 3.0

# Names Voicemeeter gives its virtual devices, by product kind: {strip index: endpoint name}
VM_ENDPOINTS = {
    1: {2: "Voicemeeter Input"},
    2: {3: "Voicemeeter Input", 4: "Voicemeeter AUX Input"},
    3: {5: "Voicemeeter Input", 6: "Voicemeeter AUX Input", 7: "VAIO3 Input"},
}
BUS_NAMES = ["A1", "A2", "A3", "A4", "A5", "B1", "B2", "B3"]


@dataclass
class Features:
    bands: list = field(default_factory=lambda: [0.0] * NBANDS)   # 0..1, auto-gained
    level: float = 0.0                                             # 0..1 overall intensity
    db: float = -200.0
    source: str = "silent"
    wave: list = field(default_factory=lambda: [0.0] * WAVE_POINTS)  # -1..1, latest ~20 ms


def band_edges(rate: float, n: int = FFT_N) -> list[tuple[int, int]]:
    """8 log-spaced FFT bin ranges ~40 Hz .. 14 kHz (bass first)."""
    lo, hi = 40.0, min(14000.0, rate / 2 * 0.95)
    edges = [lo * (hi / lo) ** (i / NBANDS) for i in range(NBANDS + 1)]
    out, prev = [], 1
    for i in range(NBANDS):
        a = max(prev, int(edges[i] * n / rate))
        b = max(a + 1, int(edges[i + 1] * n / rate))
        out.append((a, b))
        prev = b
    return out


class BeatDetector:
    """Spectral flux on bands 0-2 against a short moving average."""

    def __init__(self, refractory: float = 0.12):
        self.prev = [0.0, 0.0, 0.0]
        self.avg = 0.0
        self.last = -1e9
        self.refractory = refractory

    def feed(self, bands: list[float], now: float, dt: float) -> float:
        cur = bands[:3]
        flux = sum(max(0.0, c - p) for c, p in zip(cur, self.prev))
        self.prev = list(cur)
        thr = max(0.12, self.avg * 1.6 + 0.04)
        self.avg += (flux - self.avg) * min(1.0, dt / 0.4)
        if flux > thr and now - self.last >= self.refractory:
            self.last = now
            return min(1.0, flux / 0.5 + 0.35)
        return 0.0


def analyze_window(np, x, rate: float):
    """x: mono float32 array (>= FFT_N). Returns (rms, peak, raw bands, wave list)."""
    x = x[-FFT_N:]
    rms = float(np.sqrt(np.mean(x * x)))
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    win = np.hanning(len(x)).astype(np.float32)
    mag = np.abs(np.fft.rfft(x * win)) / (len(x) / 4.0)
    raw = []
    for a, b in band_edges(rate, len(x)):
        seg = mag[a:b]
        raw.append(float(np.sqrt(np.mean(seg * seg))) if len(seg) else 0.0)
    # scope window: start at a rising zero crossing so a steady tone holds still
    n = max(WAVE_POINTS * 2, int(rate * WAVE_SECONDS))
    tail = x[-(n + 600):]
    start = 0
    lim = max(1, len(tail) - n)
    neg = np.nonzero((tail[: lim - 1] < 0) & (tail[1:lim] >= 0))[0]
    if len(neg):
        start = int(neg[0]) + 1
    seg = tail[start:start + n]
    if len(seg) < WAVE_POINTS:
        seg = np.pad(seg, (0, WAVE_POINTS - len(seg)))
    idx = np.linspace(0, len(seg) - 1, WAVE_POINTS).astype(int)
    wave = [float(max(-1.0, min(1.0, v))) for v in seg[idx]]
    return rms, peak, raw, wave


class LoopbackStream:
    """One WASAPI capture (loopback of an output, or a normal input) feeding a ring buffer."""

    def __init__(self, np, pa, pw, dev: dict):
        self.np, self.pa, self.pw = np, pa, pw
        self.name = dev["name"]
        self.index = int(dev["index"])
        self.rate = float(dev["defaultSampleRate"])
        ch = max(1, int(dev["maxInputChannels"]))
        self.buf = np.zeros(8192, dtype=np.float32)
        self.pos = 0
        self.last_t = 0.0
        self.lock = threading.Lock()

        def cb(in_data, frame_count, time_info, status):
            try:
                x = np.frombuffer(in_data, dtype=np.float32)
                if ch > 1:
                    x = x[: len(x) // ch * ch].reshape(-1, ch).mean(axis=1)
                n = len(x)
                with self.lock:
                    b, pos = self.buf, self.pos
                    if n >= len(b):
                        b[:] = x[-len(b):]
                        pos = 0
                    else:
                        end = pos + n
                        if end <= len(b):
                            b[pos:end] = x
                        else:
                            k = len(b) - pos
                            b[pos:] = x[:k]
                            b[: n - k] = x[k:]
                        pos = end % len(b)
                    self.pos = pos
                    self.last_t = time.monotonic()
            except Exception:
                pass
            return (None, pw.paContinue)

        self.stream = pa.open(format=pw.paFloat32, channels=ch, rate=int(self.rate), input=True,
                              input_device_index=self.index, frames_per_buffer=1024,
                              stream_callback=cb)

    def window(self, now_m: float):
        """Freshest FFT_N samples, or None when the stream has been quiet > 0.2 s."""
        with self.lock:
            if now_m - self.last_t > 0.2:
                return None
            return self.np.concatenate((self.buf[self.pos:], self.buf[:self.pos]))[-FFT_N:].copy()

    def close(self) -> None:
        for fn in (lambda: self.stream.stop_stream(), lambda: self.stream.close(),
                   lambda: _end_pa(self.pa)):
            try:
                fn()
            except Exception:
                pass


def list_loopback_devices() -> list[str]:
    """Names of output devices that can be captured (loopback), or [] without pyaudiowpatch."""
    try:
        import pyaudiowpatch as pw
        pa = _new_pa(pw)
        try:
            return [d["name"] for d in pa.get_loopback_device_info_generator()]
        finally:
            _end_pa(pa)
    except Exception:
        return []


def _wasapi_inputs(pa, pw) -> list[dict]:
    api = pa.get_host_api_info_by_type(pw.paWASAPI)
    out = []
    for i in range(pa.get_host_api_info_by_type(pw.paWASAPI)["deviceCount"]):
        d = pa.get_device_info_by_host_api_device_index(api["index"], i)
        if d["maxInputChannels"] > 0 and not d.get("isLoopbackDevice", False):
            out.append(d)
    return out


def list_input_devices() -> list[str]:
    """Names of recording devices (mic, line-in...), or [] without pyaudiowpatch."""
    try:
        import pyaudiowpatch as pw
        pa = _new_pa(pw)
        try:
            return [d["name"] for d in _wasapi_inputs(pa, pw)]
        finally:
            _end_pa(pa)
    except Exception:
        return []


class Agc:
    """Slow automatic gain on a raw signal: remembers its loudest recent RMS."""

    FLOOR = 2e-3        # never boost room noise more than ~54 dB
    TARGET = 0.2

    def __init__(self):
        self.level = self.FLOOR

    def gain(self, rms: float, dt: float) -> float:
        self.level = max(rms, self.level * math.exp(-dt / 6.0), self.FLOOR)
        return self.TARGET / self.level


def combine(np, signals: dict, agcs: dict, dt: float):
    """Mix several mono signals, each auto-gained separately, so a quiet mic still
    shows next to loud music. signals: key -> array or None (None = silent/absent).
    Returns the summed array or None when nothing is present."""
    n = FFT_N
    total, live = None, 0
    for key, x in signals.items():
        if x is None:
            continue
        x = x[-n:]
        if len(x) < n:
            x = np.pad(x, (n - len(x), 0))
        rms = float(np.sqrt(np.mean(x * x)))
        agc = agcs.setdefault(key, Agc())
        if rms < 1e-5:
            agc.gain(0.0, dt)
            continue
        y = x * np.float32(agc.gain(rms, dt))
        total = y if total is None else total + y
        live += 1
    return total


class AudioSource:
    """react_to: outputs | inputs | both.  source (outputs side): windows | voicemeeter.
    output_device / input_device: "" = Windows default, else a device name."""

    def __init__(self, react_to: str = "outputs", source: str = "windows", output_device: str = "",
                 input_device: str = "", vm_bus: str = "A1", sensitivity: float = 1.0, log=print):
        self.react_to, self.source = react_to, source
        self.output_device, self.input_device, self.vm_bus = output_device, input_device, vm_bus
        self.sens, self.log = sensitivity, log
        self.np = None
        self.streams: dict[str, LoopbackStream] = {}
        self.lock = threading.Lock()
        self.run_max = [1e-3] * NBANDS
        self.agcs: dict[str, Agc] = {}
        self.fast, self.slow, self.base_max = [0.0, 0.0], [0.0, 0.0], 1e-3
        self.vm = None
        self._status = "Audio not started"
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self.rate = 48000.0
        self._msgs: dict[str, str] = {}

    @property
    def status(self) -> str:
        return self._status

    def configure(self, react_to=None, source=None, output_device=None, input_device=None,
                  vm_bus=None, sensitivity=None) -> None:
        if sensitivity is not None:
            self.sens = sensitivity
        changed = False
        for attr, val in (("react_to", react_to), ("source", source), ("output_device", output_device),
                          ("input_device", input_device), ("vm_bus", vm_bus)):
            if val is not None and val != getattr(self, attr):
                setattr(self, attr, val)
                changed = True
        if changed:
            self._wake.set()

    def start(self) -> None:
        try:
            import numpy
            self.np = numpy
        except ImportError:
            self._status = "numpy is not installed (pip install numpy): no audio analysis"
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._manage, name="goblin-audio", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=3)
        with self.lock:
            streams, self.streams = self.streams, {}
        for s in streams.values():
            s.close()

    # ---- stream management (background thread; capture only, never plays or routes audio)
    def _manage(self) -> None:
        while not self._stop.is_set():
            try:
                self._sync()
            except Exception as exc:
                self._status = f"Audio capture problem: {exc}"
            self._wake.wait(RECHECK_S)
            self._wake.clear()

    def _sync(self) -> None:
        try:
            import pyaudiowpatch as pw
        except ImportError:
            self._status = "PyAudioWPatch is not installed (pip install PyAudioWPatch): no audio capture"
            return
        wanted: dict[str, tuple] = {}
        self._msgs = {}
        if self.react_to in ("outputs", "both"):
            wanted.update(self._want_outputs(pw))
        if self.react_to in ("inputs", "both"):
            wanted.update(self._want_inputs(pw))
        self._swap(wanted)
        self._compose_status()

    def _swap(self, wanted: dict) -> None:
        """wanted: key -> (pa, pw, dev). Close streams not wanted, open the missing ones."""
        with self.lock:
            have = dict(self.streams)
        for k in list(have):
            if k not in wanted:
                have.pop(k).close()
        for k, (pa, pw, dev) in wanted.items():
            if k in have and have[k].name == dev["name"]:
                try:
                    _end_pa(pa)
                except Exception:
                    pass
                continue
            if k in have:
                have.pop(k).close()
            try:
                have[k] = LoopbackStream(self.np, pa, pw, dev)
                self.rate = have[k].rate
            except Exception as exc:
                self._msgs[k] = f"Could not open {dev['name']}: {exc}"
                try:
                    _end_pa(pa)
                except Exception:
                    pass
        with self.lock:
            self.streams = have

    def _want_outputs(self, pw) -> dict:
        if self.source == "voicemeeter":
            return self._want_voicemeeter(pw)
        pa = _new_pa(pw)
        try:
            if self.output_device:
                dev = next((d for d in pa.get_loopback_device_info_generator()
                            if d["name"] == self.output_device), None)
                if dev is None:
                    raise LookupError(f"Output device not found: {self.output_device}")
            else:
                dev = pa.get_default_wasapi_loopback()
        except Exception as exc:
            _end_pa(pa)
            self._msgs["out"] = f"No output device to capture ({exc})"
            return {}
        return {"out": (pa, pw, dev)}

    def _want_inputs(self, pw) -> dict:
        pa = _new_pa(pw)
        try:
            inputs = _wasapi_inputs(pa, pw)
            if self.input_device:
                dev = next((d for d in inputs if d["name"] == self.input_device), None)
                if dev is None:
                    raise LookupError(f"Input device not found: {self.input_device}")
            else:
                api = pa.get_host_api_info_by_type(pw.paWASAPI)
                dev = pa.get_device_info_by_index(api["defaultInputDevice"])
                if dev["maxInputChannels"] <= 0:
                    raise LookupError("no default recording device")
        except Exception as exc:
            _end_pa(pa)
            self._msgs["in"] = f"No input device to capture ({exc})"
            return {}
        return {"in": (pa, pw, dev)}

    def _vm_session(self):
        from . import voicemeeter
        if self.vm is None or not self.vm.logged_in:
            self.vm = voicemeeter.shared_session()
        return self.vm

    def _want_voicemeeter(self, pw) -> dict:
        from . import voicemeeter
        if not voicemeeter.dll_available():
            self._msgs["out"] = "Voicemeeter not found on this PC"
            return {}
        try:
            vm = self._vm_session()
        except Exception as exc:
            self._msgs["out"] = f"Voicemeeter unavailable: {exc}"
            return {}
        try:
            vm.dirty()
        except Exception:
            pass
        bus = self.vm_bus
        ends = VM_ENDPOINTS.get(vm.kind, {})
        routed = []
        for s in ends:
            try:
                if vm.get(f"Strip[{s}].{bus}") >= 0.5 and vm.get(f"Strip[{s}].Mute") < 0.5:
                    routed.append(s)
            except Exception:
                pass
        pa = _new_pa(pw)
        devs = list(pa.get_loopback_device_info_generator())
        _end_pa(pa)
        wanted = {}
        for s in routed:
            want = ends[s].lower()
            dev = next((d for d in devs if want in d["name"].lower()
                        and ("aux" in want or "aux" not in d["name"].lower())), None)
            if dev is not None:
                wanted[f"out_strip{s}"] = (_new_pa(pw), pw, dev)
        if not wanted:
            self._msgs["out"] = f"Voicemeeter bus {bus}: no routed virtual strips (using the bus meter only)"
        return wanted

    def _compose_status(self) -> None:
        with self.lock:
            names = {k: s.name for k, s in self.streams.items()}
        parts = []
        outs = [n for k, n in names.items() if k.startswith("out")]
        if self.react_to in ("outputs", "both"):
            if outs:
                label = (f"Voicemeeter bus {self.vm_bus}" if self.source == "voicemeeter"
                         else outs[0])
                parts.append(f"Capturing output: {label}")
            elif "out" in self._msgs:
                parts.append(self._msgs["out"])
        if self.react_to in ("inputs", "both"):
            if "in" in names:
                parts.append(f"Capturing input: {names['in']}")
            elif "in" in self._msgs:
                parts.append(self._msgs["in"])
        extra = [m for k, m in self._msgs.items() if k not in ("out", "in")]
        parts += extra
        msg = " | ".join(parts) if parts else "No audio device"
        if names:
            msg += f" - {self.rate / 1000:g} kHz"
        self._status = msg

    # ---- analysis (caller's thread)
    def _groups(self, now_m: float) -> dict:
        """key group ('out' / 'in') -> mixed raw mono window or None."""
        with self.lock:
            streams = list(self.streams.items())
        groups: dict[str, object] = {}
        if self.react_to in ("outputs", "both"):
            groups["out"] = None
        if self.react_to in ("inputs", "both"):
            groups["in"] = None
        for k, s in streams:
            g = "in" if k == "in" else "out"
            w = s.window(now_m)
            if w is None or g not in groups:
                continue
            groups[g] = w if groups[g] is None else groups[g] + w
        return groups

    def _bus_peak(self):
        if self.source != "voicemeeter" or self.vm is None or not getattr(self.vm, "logged_in", False):
            return None
        try:
            idx = BUS_NAMES.index(self.vm_bus)
            return max(self.vm._level(3, idx * 8 + c) for c in range(8))
        except Exception:
            return None

    def poll(self, dt: float) -> Features:
        np = self.np
        if np is None:
            return Features()
        groups = self._groups(time.monotonic())
        return self.features_from(groups, dt)

    def features_from(self, groups: dict, dt: float) -> Features:
        """groups: {'out': array|None, 'in': array|None}. Pure given the arrays (testable)."""
        np = self.np
        both = len(groups) > 1
        if both:
            x = combine(np, groups, self.agcs, dt)
        else:
            x = next(iter(groups.values()), None)
        raw, wave, rms = None, [0.0] * WAVE_POINTS, 0.0
        if x is not None:
            rms, _peak, r, w = analyze_window(np, x, self.rate)
            if rms > 1e-5:
                raw, wave = r, w
        db = 20.0 * math.log10(max(rms, 1e-6)) + 12.0 if raw is not None else -200.0
        if both and raw is not None:
            db = -20.0                 # each side is auto-gained: loudness follows the combined shape
        bp = self._bus_peak()
        if bp is not None and not both and self.react_to == "outputs":
            db = -200.0 if bp <= 1e-10 else 20.0 * math.log10(bp)
        if db < SILENCE_DB or (raw is None and bp is None):
            k = math.exp(-dt / 4.0)
            self.run_max = [max(1e-3, m * k) for m in self.run_max]
            return Features([0.0] * NBANDS, 0.0, db, "silent", wave)
        scale = max(0.0, min(1.0, (db - SILENCE_DB) / 32.0)) ** 0.5
        if raw is not None:
            bands, src = self._autogain(raw, dt), "capture"
        else:
            bands, src = self._pseudo(dt), "bus-meter"
        s = max(0.0, self.sens)
        bands = [min(1.0, b * scale * s) for b in bands]
        return Features(bands, min(1.0, scale * s), db, src, wave)

    def _autogain(self, raw, dt):
        k = math.exp(-dt / 4.0)
        out = []
        for i, v in enumerate(raw):
            self.run_max[i] = max(v, self.run_max[i] * k, 1e-3)
            out.append(min(1.0, v / self.run_max[i]) ** 1.3)
        return out

    def _pseudo(self, dt):
        """No spectrum (Voicemeeter bus meter only): a pleasant shape from the bus level."""
        bp = self._bus_peak() or 0.0
        self.fast[0] += (bp - self.fast[0]) * min(1.0, dt * 20)
        self.slow[0] += (bp - self.slow[0]) * min(1.0, dt * 2)
        self.base_max = max(self.fast[0], self.base_max * math.exp(-dt / 4.0), 1e-3)
        b = min(1.0, self.fast[0] / self.base_max)
        p = min(1.0, max(0.0, self.fast[0] - self.slow[0]) / self.base_max * 3)
        t = time.monotonic()
        out = []
        for i in range(NBANDS):
            f = i / (NBANDS - 1)
            wob = 0.75 + 0.25 * math.sin(t * (1.3 + i * 0.37) + i)
            out.append(max(0.0, min(1.0, b * (1.0 - 0.55 * f) * wob + p * (1.0 - f) * 0.9)))
        return out
