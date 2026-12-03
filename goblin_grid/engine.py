"""The engine: modes, rotation, buttons, faders, and the APC link (DAW guard,
auto-reconnect). Runs on background threads; the GUI only reads state and calls
small methods. Everything hardware-, audio- and process-related is injectable,
so the whole thing is testable offline."""
from __future__ import annotations

import queue
import threading
import time

from . import hardware as hw
from .audio import AudioSource, Features
from .clock import ClockApp
from .mixer import MixerApp
from .pcstats import PcStatsApp
from .procs import friendly, list_processes, match_running
from .settings import ALL_MODES, Settings
from .surface import SIZE, Canvas, blank_device, to_device
from .visualizer import VIS_MODES, Visualizer

FPS = 30
GUARD_INTERVAL_S = 2.0
RETRY_INTERVAL_S = 3.0

LINK_OFF = "off"              # no APC support in this run (preview only)
LINK_CONNECTED = "connected"
LINK_ASIDE = "aside"          # yielded to a music app
LINK_ASIDE_MANUAL = "aside_manual"   # music app closed, waiting for the button
LINK_SEARCHING = "searching"  # not found / lost, retrying quietly
LINK_LOST_MANUAL = "lost_manual"     # not found and auto-reconnect is off


class DawGuard:
    """Polls running processes every ~2 s on its own thread."""

    def __init__(self, patterns, lister=list_processes, interval: float = GUARD_INTERVAL_S):
        self.patterns = list(patterns)
        self.lister = lister
        self.interval = interval
        self.running: str | None = None     # matching exe name, or None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def check_once(self) -> str | None:
        try:
            self.running = match_running(self.patterns, self.lister())
        except Exception:
            self.running = None
        return self.running

    def start(self) -> None:
        self.check_once()
        self._thread = threading.Thread(target=self._loop, name="goblin-guard", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            self.check_once()

    def stop(self) -> None:
        self._stop.set()


class Engine:
    def __init__(self, settings: Settings | None = None, audio=None, device=None, lister=None,
                 mixer_provider=None, stats_sampler=None, use_midi: bool = True, log=print,
                 clock_fn=None, guard_interval: float = GUARD_INTERVAL_S,
                 retry_interval: float = RETRY_INTERVAL_S, rng=None):
        self.settings = (settings or Settings()).sanitize()
        self.log = log
        s = self.settings
        self.audio = audio if audio is not None else AudioSource(
            s.react_to, s.audio_source, s.output_device, s.input_device, s.vm_bus, s.sensitivity, log)
        self.vis = Visualizer(rng)
        kw = {"now_fn": clock_fn} if clock_fn else {}
        self.clock = ClockApp(s.clock_style, **kw)
        self.stats = PcStatsApp(stats_sampler, log=log)
        self.mixer = MixerApp(mixer_provider, log=log)
        self.device = device
        if self.device is None and use_midi:
            from .device import ApcDevice
            self.device = ApcDevice()
        self.use_midi = self.device is not None
        self.lister = lister or list_processes
        self.guard = DawGuard(s.step_aside_apps, self.lister, guard_interval)
        self.retry_interval = retry_interval

        self.mode = s.mode
        self.last_vis = s.mode if s.mode in VIS_MODES else "rainbow"
        self.paused = False
        self.shift = False
        self.mode_t = 0.0
        self.last_frame = blank_device()
        self.feats = Features()
        self.fader_raw: list = [None] * 9
        self.frames = 0
        self.errors = 0
        self.link = LINK_OFF if not self.use_midi else LINK_SEARCHING
        self.link_detail = ""
        self.aside_app = ""
        self.next_try = 0.0
        self.next_guard_apply = 0.0
        self.started_once = False
        self.pending: "queue.Queue[tuple]" = queue.Queue()   # GUI -> engine thread commands
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.vis.set_mode(self.last_vis)

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self.audio.start()
        if self.use_midi:
            self.guard.start()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="goblin-engine", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.guard.stop()
        if self._thread:
            self._thread.join(timeout=3)
        if self.device is not None:
            try:
                self.device.close()          # clears pads first
            except Exception:
                pass
        try:
            self.audio.stop()
        except Exception:
            pass
        try:
            self.stats.close()
        except Exception:
            pass
        try:
            from . import voicemeeter
            voicemeeter.close_shared()
        except Exception:
            pass

    def _run(self) -> None:
        nxt = time.monotonic()
        last = nxt
        while not self._stop.is_set():
            now = time.monotonic()
            self.tick(now - last, now)
            last = now
            nxt += 1.0 / FPS
            delay = nxt - time.monotonic()
            if delay < -0.25:
                nxt = time.monotonic()
            elif delay > 0:
                self._stop.wait(delay)

    # ------------------------------------------------------------ GUI-facing API (thread-safe: queued)
    def apply_settings(self, s: Settings | None = None) -> None:
        self.pending.put(("settings", s))

    def request_mode(self, name: str) -> None:
        self.pending.put(("mode", name))

    def retry_now(self) -> None:
        self.pending.put(("retry", None))

    take_back = retry_now

    def link_status(self) -> tuple[str, str, str]:
        """(state, whimsical line, plain line) for the GUI."""
        st = self.link
        if st == LINK_CONNECTED:
            return st, "The goblins found the grid!", "APC mini mk2 connected"
        if st == LINK_ASIDE:
            return (st, f"The goblins have stepped aside for {self.aside_app}.",
                    f"APC released so {self.aside_app} can use it")
        if st == LINK_ASIDE_MANUAL:
            return (st, "The music app is gone; the grid is free.",
                    "APC is released. Press 'Take the APC back' to use it again")
        if st == LINK_LOST_MANUAL:
            return st, "The goblins can't find the grid.", (self.link_detail or "APC not found") + \
                ". Press Retry"
        if st == LINK_SEARCHING:
            return (st, "The goblins are hunting for the grid...",
                    (self.link_detail or "APC not found") + ". Retrying every few seconds")
        return st, "Preview only.", "No APC support in this run"

    # ------------------------------------------------------------ one frame
    def tick(self, dt: float, now: float) -> None:
        dt = max(0.001, min(0.25, dt))
        try:
            self._drain_commands()
            self._link_step(now)
            self._drain_events(now)
            self._step_and_render(dt, now)
        except Exception as exc:
            self.errors += 1
            self.log(f"[engine] frame error: {exc!r}")
            self.last_frame = blank_device()
        self.frames += 1

    def _drain_commands(self) -> None:
        while True:
            try:
                kind, arg = self.pending.get_nowait()
            except queue.Empty:
                return
            if kind == "settings":
                self._apply(arg or self.settings)
            elif kind == "mode":
                self.set_mode(arg)
            elif kind == "retry":
                self.next_try = 0.0
                if self.link in (LINK_ASIDE_MANUAL, LINK_LOST_MANUAL):
                    self.link = LINK_SEARCHING

    def _apply(self, s: Settings) -> None:
        self.settings = s.sanitize()
        a = self.settings
        self.audio.configure(a.react_to, a.audio_source, a.output_device, a.input_device,
                             a.vm_bus, a.sensitivity)
        self.clock.style = a.clock_style
        self.guard.patterns = list(a.step_aside_apps)

    # ------------------------------------------------------------ modes
    def set_mode(self, name: str) -> None:
        if name not in ALL_MODES:
            return
        self.mode = name
        self.mode_t = None            # restart the rotation timer on the next frame
        if name in VIS_MODES:
            self.last_vis = name
            self.vis.set_mode(name)
        self.settings.mode = name
        self.paused = False

    def step_mode(self, delta: int) -> None:
        i = ALL_MODES.index(self.mode)
        self.set_mode(ALL_MODES[(i + delta) % len(ALL_MODES)])

    def _rotate(self) -> None:
        rot = [m for m in VIS_MODES if m in self.settings.rotation]
        if not rot:
            return
        if self.mode in rot:
            nxt = rot[(rot.index(self.mode) + 1) % len(rot)]
        else:
            later = [m for m in rot if VIS_MODES.index(m) > VIS_MODES.index(self.mode)]
            nxt = (later or rot)[0]
        self.set_mode(nxt)

    # ------------------------------------------------------------ APC link
    def _daw(self) -> str | None:
        if not self.settings.step_aside:
            return None
        return self.guard.running

    def _try_connect(self, now: float) -> bool:
        ok, msg = self.device.connect()
        self.link_detail = "" if ok else msg
        self.next_try = now + self.retry_interval
        if ok:
            self.link = LINK_CONNECTED
            self.aside_app = ""
            self.started_once = True
            self._shadow_reset()
            self.log("[link] APC connected")
        return ok

    def _shadow_reset(self) -> None:
        r = getattr(self.device, "renderer", None)
        if r is not None and hasattr(r, "shadow"):
            r.shadow.clear()

    def _release(self, link: str) -> None:
        try:
            self.device.close()
        except Exception:
            pass
        self.link = link

    def _link_step(self, now: float) -> None:
        if not self.use_midi:
            return
        s = self.settings
        daw = self._daw()
        if self.link == LINK_CONNECTED:
            if daw:
                self.aside_app = friendly(daw)
                self._release(LINK_ASIDE)
                self.log(f"[link] stepped aside for {self.aside_app}")
            elif now >= self.next_guard_apply:
                self.next_guard_apply = now + self.retry_interval
                gone = False
                try:
                    gone = not self.device.present()
                except Exception:
                    gone = True
                if gone:
                    self._release(LINK_SEARCHING if s.auto_reconnect else LINK_LOST_MANUAL)
                    self.link_detail = "APC disconnected"
                    self.next_try = now + self.retry_interval
            return
        # not connected
        if daw:
            if self.link != LINK_ASIDE:
                self.aside_app = friendly(daw)
                self.link = LINK_ASIDE
            return
        if self.link == LINK_ASIDE:                  # the music app just closed
            self.link = LINK_SEARCHING if s.auto_reconnect else LINK_ASIDE_MANUAL
            self.next_try = 0.0
            if not s.auto_reconnect:
                return
        if self.link in (LINK_ASIDE_MANUAL, LINK_LOST_MANUAL):
            return
        if self.link == LINK_SEARCHING and now >= self.next_try:
            if not self._try_connect(now) and not s.auto_reconnect:
                self.link = LINK_LOST_MANUAL

    # ------------------------------------------------------------ input
    def _drain_events(self, now: float) -> None:
        if not self.use_midi or self.device is None:
            return
        q = getattr(self.device, "events", None)
        while q is not None:
            try:
                ev = q.get_nowait()
            except queue.Empty:
                break
            self.handle_event(ev, now)

    def handle_event(self, ev: tuple, now: float = 0.0) -> None:
        kind = ev[0]
        if kind == "fader":
            _, idx, raw = ev
            if 0 <= idx < 9:
                self.fader_raw[idx] = raw
                if not self.mixer.sessions:
                    self.mixer.update(now, 0.0)
                self.mixer.on_fader(idx, raw / 127.0)
        elif kind == "faders":
            for i, v in enumerate(ev[1][:9]):
                self.fader_raw[i] = v
        elif kind == "pad":
            _, x, y, pressed = ev
            if pressed and self.shift:
                n = y * SIZE + x                     # pads row by row from the top-left
                if n < len(ALL_MODES):
                    self.set_mode(ALL_MODES[n])
        elif kind == "button":
            _, name, pressed = ev
            if name == "shift":
                self.shift = pressed
            elif pressed:
                self._on_scene(name)

    def _on_scene(self, name: str) -> None:
        if name == "scene1":
            self.step_mode(-1)
        elif name == "scene2":
            self.step_mode(+1)
        elif name == "scene3":
            self.settings.auto_rotate = not self.settings.auto_rotate
            self.mode_t = None
        elif name == "scene4":
            self.set_mode("clock")
        elif name == "scene5":
            self.set_mode("pc_stats")
        elif name == "scene6":
            self.set_mode("mixer")
        elif name == "scene7":
            self.set_mode(self.last_vis)
        elif name == "scene8":
            self.paused = not self.paused

    def button_lights(self) -> dict:
        lights = {f"track{i}": "off" for i in range(1, 9)}
        lights.update({f"scene{i}": "off" for i in range(1, 9)})
        if self.paused:
            lights["scene8"] = "blink"
            return lights
        i = ALL_MODES.index(self.mode)
        lights[f"track{i % 8 + 1}"] = "on" if i < 8 else "blink"
        if self.settings.auto_rotate:
            lights["scene3"] = "on"
        if self.mode == "clock":
            lights["scene4"] = "on"
        elif self.mode == "pc_stats":
            lights["scene5"] = "on"
        elif self.mode == "mixer":
            lights["scene6"] = "on"
        else:
            lights["scene7"] = "on"
        return lights

    # ------------------------------------------------------------ render
    def _step_and_render(self, dt: float, now: float) -> None:
        s = self.settings
        if self.mode_t is None or now < self.mode_t:
            self.mode_t = now
        if self.mode in VIS_MODES:
            if s.auto_rotate and not self.paused and now - self.mode_t >= s.rotate_s:
                self._rotate()
                self.mode_t = now
        # audio is always analysed (GUI shows its status; visualizers need it)
        try:
            self.feats = self.audio.poll(dt)
        except Exception:
            self.feats = Features()
        if self.mode in VIS_MODES:
            self.vis.step(self.feats, dt, now)
            cv = self.vis.render()
        elif self.mode == "clock":
            cv = self.clock.render()
        elif self.mode == "pc_stats":
            self.stats.update(now, dt)
            cv = self.stats.render()
        else:
            cv = self.mixer.render()
        if self.mode == "mixer":
            self.mixer.refresh_s = 1.5
            self.mixer.update(now, dt)
        elif self.link == LINK_CONNECTED:
            self.mixer.refresh_s = 5.0
            self.mixer.update(now, dt)          # keeps fader -> app mapping ready
        if self.paused:
            dev = blank_device()
        else:
            dev = to_device(cv, s.brightness)
        self.last_frame = dev
        if self.link == LINK_CONNECTED and self.device is not None:
            self.device.draw(dev)
            for name, state in self.button_lights().items():
                self.device.button(name, state)
