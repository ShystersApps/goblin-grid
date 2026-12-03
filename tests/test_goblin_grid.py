import json
import os
import random
import tempfile
import unittest

from goblin_grid import autostart, hardware as hw, procs
from goblin_grid.audio import (NBANDS, AudioSource, BeatDetector, Features, analyze_window, band_edges,
                               combine)
from goblin_grid.clock import ClockApp
from goblin_grid.device import parse_midi
from goblin_grid.engine import (LINK_ASIDE, LINK_ASIDE_MANUAL, LINK_CONNECTED, LINK_LOST_MANUAL,
                                LINK_SEARCHING, Engine)
from goblin_grid.mixer import MixerApp, Pickup
from goblin_grid.pcstats import PcStatsApp
from goblin_grid.renderer import LedRenderer
from goblin_grid.settings import ALL_MODES, DEFAULT_DAW_APPS, Settings, load, save
from goblin_grid.surface import Canvas, to_device
from goblin_grid.visualizer import VIS_MODES, Visualizer

from tests.fakes import FakeAudio, FakeDevice, FakeProvider, FakeSession, loud, silent


def run_vis(vis, feats_fn, seconds, t0=0.0, fps=30):
    t, dt, frames = t0, 1.0 / fps, []
    for _ in range(int(seconds * fps)):
        t += dt
        vis.step(feats_fn(t), dt, t)
        frames.append(to_device(vis.render()))
    return frames


class ModeTests(unittest.TestCase):
    def test_every_mode_renders_valid_frames_silent_and_loud(self):
        self.assertEqual(len(VIS_MODES), 9)
        for m in VIS_MODES:
            with self.subTest(mode=m):
                v = Visualizer(random.Random(1))
                v.set_mode(m)
                quiet = run_vis(v, lambda t: silent(), 1.0)
                self.assertTrue(v.render().is_valid())
                sig = run_vis(v, loud, 3.0, t0=1.0)
                self.assertTrue(v.render().is_valid())
                for fr in quiet + sig:
                    self.assertEqual(len(fr), 8)
                    for row in fr:
                        self.assertEqual(len(row), 8)
                        for px in row:
                            self.assertTrue(all(0 <= c <= 255 for c in px))
                # signal must change the picture
                self.assertTrue(any(f != quiet[-1] for f in sig), m)
                self.assertGreater(len({repr(f) for f in sig}), 3, m)

    def test_rainbow_unchanged_values(self):
        v = Visualizer(random.Random(1))
        v.set_mode("rainbow")
        run_vis(v, lambda t: loud(t, 0.8), 1.0)
        self.assertTrue(any(any(p) for r in to_device(v.render()) for p in r))

    def test_waterfall_scrolls_down_newest_on_top(self):
        v = Visualizer()
        v.set_mode("waterfall")
        from goblin_grid.audio import Features
        hot = Features([1.0] * 8, 1.0, -10.0, "capture")
        t = 0.0
        for _ in range(3):               # ~100 ms of hot
            t += 0.034
            v.step(hot, 0.034, t)
        for _ in range(12):              # then silence: the hot row must move down
            t += 0.034
            v.step(silent(), 0.034, t)
        rows = [sum(sum(p) for p in r) for r in to_device(v.render())]
        top_lit = next(i for i, s in enumerate(rows) if s > 0)
        self.assertGreater(top_lit, 0)
        self.assertEqual(rows[0], 0)

    def test_cauldron_makes_green_bubbles(self):
        v = Visualizer(random.Random(3))
        v.set_mode("cauldron")
        frames = run_vis(v, loud, 2.0)
        greens = sum(1 for f in frames for r in f for (r_, g, b) in r if g > 80 and g > 2 * r_)
        self.assertGreater(greens, 20)

    def test_scope_draws_a_line_in_every_column(self):
        v = Visualizer()
        v.set_mode("scope")
        run_vis(v, loud, 1.0)
        fr = to_device(v.render())
        for x in range(8):
            self.assertTrue(any(fr[y][x][1] > 30 for y in range(8)), f"column {x}")

    def test_hoard_piles_stack_and_decay(self):
        v = Visualizer(random.Random(2))
        v.set_mode("hoard")
        run_vis(v, lambda t: loud(t, 1.0), 4.0)
        self.assertGreater(sum(len(s) for s in v.stacks), 3)
        run_vis(v, lambda t: silent(), 22.0, t0=4.0)
        self.assertEqual(sum(len(s) for s in v.stacks), 0)

    def test_lightning_bolt_on_transient(self):
        v = Visualizer(random.Random(4))
        v.set_mode("lightning")
        run_vis(v, lambda t: silent(), 0.3)
        hit = Features([0.1] * 4 + [1.0] * 4, 0.9, -15.0, "capture")
        v.step(hit, 0.033, 1.0)
        self.assertTrue(v.bolts)

    def test_beat_detector(self):
        b = BeatDetector()
        self.assertEqual(b.feed([0.0] * 8, 0.0, 0.03), 0.0)
        self.assertGreater(b.feed([1.0, 1.0, 1.0] + [0.0] * 5, 0.1, 0.03), 0.0)

    def test_clock_and_stats(self):
        import time
        for style in ("digits", "binary", "ring"):
            c = ClockApp(style, now_fn=lambda: time.struct_time((2026, 1, 1, 13, 37, 42, 0, 1, 0)))
            self.assertTrue(c.render().is_valid())
            self.assertTrue(any(any(p) for r in to_device(c.render()) for p in r))

        class Sampler:
            def sample(self):
                return {"cpu": 50, "cores": 100, "gpu": None, "disk": 10, "down": 5e6, "up": 0}

            def close(self): pass
        s = PcStatsApp(Sampler(), mem_fn=lambda: (40.0, 20.0))
        for i in range(10):
            s.update(i * 0.6, 0.6)
        cv = s.render()
        self.assertTrue(cv.is_valid())
        self.assertGreater(sum(1 for y in range(8) if cv.get(1, y) != (0, 0, 0)), 6)   # busiest core bar high
        self.assertEqual(cv.get(4, 7), (0.4, 0.0, 0.0))                                  # GPU missing, honest


class HardwareTests(unittest.TestCase):
    def test_true_rgb_sysex_bytes(self):
        self.assertEqual(hw.rgb_sysex(5, 5, (255, 128, 1)),
                         bytes([0xF0, 0x47, 0x7F, 0x4F, 0x24, 0x00, 0x08, 5, 5, 1, 127, 1, 0, 0, 1, 0xF7]))
        self.assertEqual(hw.pad_message(3, (0, 0, 0)), bytes([0x90, 3, 0]))
        self.assertEqual(hw.pad_message(3, (10, 0, 0))[:5], bytes([0xF0, 0x47, 0x7F, 0x4F, 0x24]))

    def test_pad_geometry(self):
        self.assertEqual(hw.pad_note(7, 0), 0)      # bottom-left
        self.assertEqual(hw.pad_note(0, 7), 63)     # top-right
        self.assertEqual(hw.note_to_pad(63), (0, 7))
        self.assertEqual(hw.find_ports(["APC mini mk2", "MIDIIN2 (APC mini mk2)"], ["APC mini mk2"]), (0, 0))
        self.assertIsNone(hw.find_ports(["Other"], ["Other"]))

    def test_renderer_only_sends_changes(self):
        sent = []

        class Out:
            def send(self, m): sent.append(m)
        r = LedRenderer(Out())
        dev = [[(0, 0, 0)] * 8 for _ in range(8)]
        dev[0][0] = (200, 10, 10)
        r.draw(dev)
        n = len(sent)
        r.draw(dev)
        self.assertEqual(len(sent), n)
        r.button("scene1", "on")
        self.assertEqual(sent[-1], bytes([0x90, 0x70, 1]))

    def test_parse_midi(self):
        self.assertEqual(parse_midi(bytes([0x90, 0, 127])), ("pad", 0, 7, True))
        self.assertEqual(parse_midi(bytes([0x80, 63, 0])), ("pad", 7, 0, False))
        self.assertEqual(parse_midi(bytes([0x90, 0x70, 127])), ("button", "scene1", True))
        self.assertEqual(parse_midi(bytes([0x90, 0x7A, 127])), ("button", "shift", True))
        self.assertEqual(parse_midi(bytes([0xB0, 49, 64])), ("fader", 1, 64))
        self.assertIsNone(parse_midi(bytes([0xB0, 10, 64])))


class SettingsTests(unittest.TestCase):
    def test_round_trip_and_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "sub", "settings.json")
            self.assertEqual(load(p), Settings().sanitize())            # missing
            s = Settings(mode="hoard", rotate_s=45, react_to="both", input_device="Mic", brightness=0.5,
                         auto_reconnect=False, step_aside_apps=["foo*.exe"])
            self.assertTrue(save(s, p))
            self.assertEqual(load(p), s.sanitize())
            with open(p, "w") as fh:
                fh.write("{ not json")
            self.assertEqual(load(p), Settings().sanitize())            # corrupt
            with open(p, "w") as fh:
                json.dump({"mode": "nope", "rotate_s": "x", "react_to": 5, "brightness": 9, "extra": 1}, fh)
            s = load(p)
            self.assertEqual((s.mode, s.rotate_s, s.react_to, s.brightness), ("rainbow", 20.0, "outputs", 1.0))

    def test_defaults_list_daws(self):
        self.assertIn("reaper.exe", DEFAULT_DAW_APPS)
        self.assertEqual(Settings().react_to, "outputs")


def make_engine(**kw):
    s = kw.pop("settings", None) or Settings(mode="rainbow", auto_rotate=False)
    dev = kw.pop("device", None) or FakeDevice()
    audio = FakeAudio()
    procs_list = kw.pop("procs", [])
    eng = Engine(s, audio=audio, device=dev, lister=lambda: list(procs_list), mixer_provider=FakeProvider(),
                 stats_sampler=type("S", (), {"sample": lambda self: {}, "close": lambda self: None})(),
                 rng=random.Random(0), retry_interval=3.0, log=lambda *a: None, **kw)
    return eng, dev, audio, procs_list


def drive(eng, seconds, t0=0.0, fps=30):
    t = t0
    for _ in range(int(seconds * fps)):
        t += 1.0 / fps
        eng.tick(1.0 / fps, t)
    return t


class EngineTests(unittest.TestCase):
    def test_rotation_advances_through_chosen_modes(self):
        s = Settings(mode="ember_ice", auto_rotate=True, rotate_s=3.0, rotation=["ember_ice", "scope", "hoard"])
        eng, dev, audio, _ = make_engine(settings=s)
        audio.feats = loud(0.0)
        seen = [eng.mode]
        t = 0.0
        for _ in range(4 * 3 * 30 + 10):
            t += 1 / 30
            eng.tick(1 / 30, t)
            if eng.mode != seen[-1]:
                seen.append(eng.mode)
        self.assertEqual(seen[:5], ["ember_ice", "scope", "hoard", "ember_ice", "scope"])

    def test_no_rotation_while_clock_selected(self):
        s = Settings(mode="clock", auto_rotate=True, rotate_s=3.0)
        eng, *_ = make_engine(settings=s)
        drive(eng, 8)
        self.assertEqual(eng.mode, "clock")

    def test_scene_buttons_and_shift_pads(self):
        eng, dev, audio, _ = make_engine(settings=Settings(mode="rainbow", auto_rotate=False))
        press = lambda n: (eng.handle_event(("button", n, True)), eng.handle_event(("button", n, False)))
        i0 = ALL_MODES.index("rainbow")
        press("scene2"); self.assertEqual(eng.mode, ALL_MODES[i0 + 1])
        press("scene1"); self.assertEqual(eng.mode, "rainbow")
        press("scene4"); self.assertEqual(eng.mode, "clock")
        press("scene5"); self.assertEqual(eng.mode, "pc_stats")
        press("scene6"); self.assertEqual(eng.mode, "mixer")
        press("scene7"); self.assertEqual(eng.mode, "rainbow")
        press("scene3"); self.assertTrue(eng.settings.auto_rotate)
        press("scene8"); self.assertTrue(eng.paused)
        press("scene8"); self.assertFalse(eng.paused)
        # pad without shift does nothing; shift + pad row by row from the top-left
        eng.handle_event(("pad", 3, 0, True)); self.assertEqual(eng.mode, "rainbow")
        eng.handle_event(("button", "shift", True))
        eng.handle_event(("pad", 4, 0, True)); self.assertEqual(eng.mode, ALL_MODES[4])
        eng.handle_event(("pad", 1, 1, True)); self.assertEqual(eng.mode, ALL_MODES[9])   # row 1, col 1 = 9
        eng.handle_event(("button", "shift", False))

    def test_track_lights_show_mode_index(self):
        eng, *_ = make_engine()
        eng.set_mode("scope")
        self.assertEqual(eng.button_lights()["track8"], "on")
        eng.set_mode("hoard")
        self.assertEqual(eng.button_lights()["track1"], "blink")     # 9th mode
        eng.paused = True
        self.assertEqual(eng.button_lights()["scene8"], "blink")

    def test_frames_draw_when_connected_and_preview_without_apc(self):
        eng, dev, audio, _ = make_engine()
        audio.feats = loud(0.5)
        drive(eng, 1.0)
        self.assertEqual(eng.link, LINK_CONNECTED)
        self.assertGreater(dev.draws, 20)
        self.assertTrue(any(any(p) for r in eng.last_frame for p in r))
        eng2 = Engine(Settings(), audio=FakeAudio(), use_midi=False, log=lambda *a: None,
                      stats_sampler=type("S", (), {"sample": lambda s: {}, "close": lambda s: None})(),
                      mixer_provider=FakeProvider())
        eng2.audio.feats = loud(0.5)
        drive(eng2, 0.5)
        self.assertTrue(any(any(p) for r in eng2.last_frame for p in r))     # preview still works

    def test_faders_drive_mixer_in_any_mode(self):
        prov = FakeProvider([FakeSession("a#1", "chrome", 0.5, 0.2), FakeSession("b#2", "spotify", 0.1, 0.8)])
        eng = Engine(Settings(mode="rainbow"), audio=FakeAudio(), device=FakeDevice(), lister=lambda: [],
                     mixer_provider=prov, log=lambda *a: None,
                     stats_sampler=type("S", (), {"sample": lambda s: {}, "close": lambda s: None})())
        eng.tick(0.03, 0.1)
        eng.handle_event(("fader", 0, int(0.2 * 127)), 0.2)      # meets the current volume: grabs
        eng.handle_event(("fader", 0, 127), 0.3)
        self.assertAlmostEqual(prov.sessions[0].vol, 1.0, places=2)
        eng.handle_event(("fader", 8, 127), 0.4)                  # master: far from 0.3, not grabbed yet
        self.assertAlmostEqual(prov.master, 0.3)
        eng.handle_event(("fader", 8, int(0.3 * 127)), 0.5)
        eng.handle_event(("fader", 8, 10), 0.6)
        self.assertAlmostEqual(prov.master, 10 / 127, places=2)

    def test_audio_failure_does_not_kill_frames(self):
        eng, dev, audio, _ = make_engine()
        audio.poll = lambda dt: (_ for _ in ()).throw(RuntimeError("boom"))
        drive(eng, 0.5)
        self.assertGreater(eng.frames, 10)


class DawGuardTests(unittest.TestCase):
    def sync(self, eng):
        eng.guard.check_once()

    def test_yield_on_daw_start_and_resume_on_exit(self):
        eng, dev, audio, plist = make_engine(settings=Settings(mode="scope", auto_rotate=False))
        t = drive(eng, 0.5)
        self.assertEqual(eng.link, LINK_CONNECTED)
        plist.append("Ableton Live 12 Suite.exe")
        self.sync(eng)
        t = drive(eng, 0.2, t)
        self.assertEqual(eng.link, LINK_ASIDE)
        self.assertFalse(dev.connected)
        self.assertEqual(dev.close_calls, 1)
        state, whimsy, plain = eng.link_status()
        self.assertIn("stepped aside for Ableton Live", whimsy)
        self.assertIn("released so Ableton Live", plain)
        calls = dev.connect_calls
        t = drive(eng, 10, t)                                      # stays released while it runs
        self.assertEqual(dev.connect_calls, calls)
        plist.clear()
        self.sync(eng)
        t = drive(eng, 1.0, t)
        self.assertEqual(eng.link, LINK_CONNECTED)
        self.assertEqual(eng.mode, "scope")                       # resumed where it was
        self.assertTrue(dev.connected)

    def test_stays_released_when_auto_reconnect_off(self):
        s = Settings(mode="scope", auto_rotate=False, auto_reconnect=False)
        eng, dev, audio, plist = make_engine(settings=s)
        t = drive(eng, 0.3)
        plist.append("reaper.exe")
        self.sync(eng)
        t = drive(eng, 0.3, t)
        self.assertEqual(eng.link, LINK_ASIDE)
        plist.clear()
        self.sync(eng)
        t = drive(eng, 8, t)
        self.assertEqual(eng.link, LINK_ASIDE_MANUAL)
        self.assertFalse(dev.connected)
        self.assertIn("Take the APC back", eng.link_status()[2])
        eng.take_back()
        t = drive(eng, 0.3, t)
        self.assertEqual(eng.link, LINK_CONNECTED)

    def test_daw_running_at_start_never_opens_the_port(self):
        eng, dev, audio, plist = make_engine(procs=["FL64.exe"])
        self.sync(eng)
        drive(eng, 5)
        self.assertEqual(dev.connect_calls, 0)
        self.assertEqual(eng.link, LINK_ASIDE)

    def test_guard_can_be_disabled_and_list_edited(self):
        eng, dev, audio, plist = make_engine(procs=["mycustomdaw.exe"])
        self.sync(eng)
        drive(eng, 0.5)
        self.assertEqual(eng.link, LINK_CONNECTED)              # not in the list: ignored
        s = eng.settings
        s.step_aside_apps = ["mycustomdaw*.exe"]
        eng.apply_settings(s)
        drive(eng, 0.2, 1.0)
        self.sync(eng)
        drive(eng, 0.2, 2.0)
        self.assertEqual(eng.link, LINK_ASIDE)
        s.step_aside = False
        eng.apply_settings(s)
        drive(eng, 1.0, 3.0)
        self.assertEqual(eng.link, LINK_CONNECTED)              # guard off: take it back

    def test_retry_after_failed_open(self):
        dev = FakeDevice(fail_times=2)
        eng, dev, audio, _ = make_engine(device=dev)
        t = drive(eng, 0.5)
        self.assertEqual(eng.link, LINK_SEARCHING)
        self.assertEqual(dev.connect_calls, 1)
        self.assertIn("Retrying", eng.link_status()[2])
        t = drive(eng, 3.2, t)
        self.assertEqual(dev.connect_calls, 2)
        self.assertEqual(eng.link, LINK_SEARCHING)
        t = drive(eng, 3.2, t)
        self.assertEqual(eng.link, LINK_CONNECTED)

    def test_failed_open_with_auto_off_waits_for_button(self):
        dev = FakeDevice(fail_times=1)
        eng, dev, audio, _ = make_engine(device=dev, settings=Settings(auto_reconnect=False))
        t = drive(eng, 7)
        self.assertEqual(eng.link, LINK_LOST_MANUAL)
        self.assertEqual(dev.connect_calls, 1)
        eng.retry_now()
        drive(eng, 0.3, t)
        self.assertEqual(eng.link, LINK_CONNECTED)

    def test_unplugged_apc_is_noticed_and_regained(self):
        eng, dev, audio, _ = make_engine()
        t = drive(eng, 0.5)
        dev.plugged = False
        t = drive(eng, 4, t)
        self.assertEqual(eng.link, LINK_SEARCHING)
        dev.plugged = True
        t = drive(eng, 4, t)
        self.assertEqual(eng.link, LINK_CONNECTED)


class ProcsTests(unittest.TestCase):
    def test_match_and_friendly(self):
        names = ["explorer.exe", "Ableton Live 12 Suite.exe", "FL64.exe"]
        self.assertEqual(procs.match_running(DEFAULT_DAW_APPS, names), "ableton live 12 suite.exe")
        self.assertEqual(procs.match_running(["fl64.exe"], names), "fl64.exe")
        self.assertIsNone(procs.match_running(["reaper.exe"], names))
        self.assertIsNone(procs.match_running([""], names))
        self.assertEqual(procs.friendly("ableton live 12 suite.exe"), "Ableton Live 12 Suite")

    def test_real_process_list_works(self):
        self.assertTrue(any("python" in n.lower() for n in procs.list_processes()))

    def test_autostart_command(self):
        c = autostart.command()
        self.assertIn("--minimized", c)
        self.assertIn("run_goblin_grid.py", c)

    def test_install_options_applied_once(self):
        from unittest import mock
        from goblin_grid import installopts
        with tempfile.TemporaryDirectory() as d:
            sp = os.path.join(d, "settings.json")
            with open(os.path.join(d, "install-options.json"), "w", encoding="utf-8") as fh:
                json.dump({"startWithWindows": True, "writtenAt": "2026-12-03T10:00:00Z"}, fh)
            s = Settings()
            with mock.patch.object(autostart, "is_enabled", return_value=False), \
                    mock.patch.object(autostart, "set_enabled", return_value=True) as se:
                self.assertTrue(installopts.apply(s, sp))
                se.assert_called_once_with(True)
                self.assertTrue(s.start_with_windows)
                self.assertFalse(installopts.apply(s, sp))      # same stamp: not applied twice
                self.assertEqual(se.call_count, 1)
            self.assertEqual(load(sp).applied_install_at, "2026-12-03T10:00:00Z")

    def test_settings_env_override(self):
        from goblin_grid import settings as sm
        os.environ["GOBLIN_GRID_SETTINGS"] = "scratch.json"
        try:
            self.assertEqual(sm.default_path(), "scratch.json")
        finally:
            del os.environ["GOBLIN_GRID_SETTINGS"]


class MixerTests(unittest.TestCase):
    def test_slots_are_stable_and_meters_drawn(self):
        sess = [FakeSession(f"k{i}", f"app{i}", 0.5 if i < 3 else 0.0) for i in range(3)]
        prov = FakeProvider(sess)
        m = MixerApp(prov)
        m.update(0.0, 0.03)
        first = list(m.slots)
        prov.sessions.append(FakeSession("new", "newapp", 0.9))
        m.update(2.0, 0.03)
        self.assertEqual(m.slots[:3], first[:3])
        self.assertIn("new", m.slots)
        cv = m.render()
        self.assertTrue(cv.is_valid())
        self.assertNotEqual(cv.get(0, 7), (0, 0, 0))
        names = m.column_names()
        self.assertEqual(names[0], "app0")

    def test_more_than_eight_apps_keeps_active_ones(self):
        sess = [FakeSession(f"k{i}", f"a{i}", 0.4) for i in range(8)]
        prov = FakeProvider(sess)
        m = MixerApp(prov)
        m.update(0.0, 0.03)
        for s in sess:
            s.peak_value = 0.0
        prov.sessions.append(FakeSession("loud", "loud", 0.8))
        m.update(20.0, 0.03)                      # everyone silent for > 10 s, newcomer active
        self.assertIn("loud", m.slots)

    def test_pickup_soft_takeover(self):
        p = Pickup()
        self.assertFalse(p.feed(0.9, 0.2))
        self.assertFalse(p.feed(0.5, 0.2))
        self.assertTrue(p.feed(0.1, 0.2))        # crossed over
        self.assertTrue(p.feed(0.8, 0.2))

    def test_faders_set_app_and_master_volume(self):
        sess = [FakeSession("a", "chrome", 0.1, 0.5)]
        prov = FakeProvider(sess)
        m = MixerApp(prov)
        m.update(0.0, 0.03)
        m.on_fader(0, 0.1)
        self.assertEqual(sess[0].vol, 0.5)       # not picked up yet
        m.on_fader(0, 0.5)
        m.on_fader(0, 0.9)
        self.assertAlmostEqual(sess[0].vol, 0.9)
        m.on_fader(8, 0.31)
        m.on_fader(8, 0.7)
        self.assertAlmostEqual(prov.master, 0.7)


class AudioMixTests(unittest.TestCase):
    def setUp(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy not installed")
        self.np = np
        self.rate = 48000.0
        t = np.arange(2048) / self.rate
        self.music = (0.5 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)       # loud, bass
        self.mic = (0.004 * np.sin(2 * np.pi * 3000 * t)).astype(np.float32)      # very quiet, treble

    def band_of(self, hz):
        for i, (a, b) in enumerate(band_edges(self.rate)):
            if a * self.rate / 2048 <= hz < b * self.rate / 2048:
                return i
        return NBANDS - 1

    def test_combine_autogains_each_signal_separately(self):
        np = self.np
        _, _, plain, _ = analyze_window(np, self.music + self.mic, self.rate)
        bm, bt = self.band_of(200), self.band_of(3000)
        self.assertGreater(plain[bm] / plain[bt], 30)                  # raw sum: mic is buried
        mix = combine(np, {"out": self.music, "in": self.mic}, {}, 0.03)
        _, _, comb, _ = analyze_window(np, mix, self.rate)
        self.assertLess(comb[bm] / comb[bt], 5)                       # auto-gained: both visible

    def test_combine_ignores_absent_or_silent_sources(self):
        np = self.np
        self.assertIsNone(combine(np, {"out": None, "in": None}, {}, 0.03))
        zeros = np.zeros(2048, dtype=np.float32)
        self.assertIsNone(combine(np, {"out": zeros, "in": None}, {}, 0.03))
        only = combine(np, {"out": self.music, "in": None}, {}, 0.03)
        self.assertIsNotNone(only)

    def test_features_both_shows_quiet_mic_next_to_music(self):
        np = self.np
        src = AudioSource("both")
        src.np, src.rate = np, self.rate
        f = None
        for _ in range(30):
            f = src.features_from({"out": self.music, "in": self.mic}, 0.03)
        self.assertGreater(f.bands[self.band_of(200)], 0.3)
        self.assertGreater(f.bands[self.band_of(3000)], 0.3)
        self.assertEqual(len(f.wave), 32)
        mic_only = AudioSource("inputs")
        mic_only.np, mic_only.rate = np, self.rate
        for _ in range(30):
            f2 = mic_only.features_from({"in": self.mic}, 0.03)
        self.assertGreater(max(f2.bands), 0.3)                        # quiet mic alone still reacts

    def test_silence_gives_silent_features(self):
        np = self.np
        src = AudioSource("outputs")
        src.np, src.rate = np, self.rate
        f = src.features_from({"out": None}, 0.03)
        self.assertEqual(f.source, "silent")
        self.assertEqual(f.level, 0.0)

    def test_missing_numpy_or_pyaudio_is_a_status_not_a_crash(self):
        src = AudioSource("outputs")
        self.assertEqual(src.poll(0.03).source, "silent")             # not started: no numpy set
        self.assertIsInstance(src.status, str)


if __name__ == "__main__":
    unittest.main()
