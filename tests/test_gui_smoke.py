import tkinter as tk
import unittest

from goblin_grid.engine import Engine
from goblin_grid.gui import GoblinGUI
from goblin_grid.settings import Settings

from tests.fakes import FakeAudio, FakeProvider, loud


class GuiSmoke(unittest.TestCase):
    def test_window_builds_updates_and_closes(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"no display: {exc}")
        root.withdraw()
        s = Settings()
        eng = Engine(s, audio=FakeAudio(), use_midi=False, log=lambda *a: None, mixer_provider=FakeProvider(),
                     stats_sampler=type("S", (), {"sample": lambda self: {}, "close": lambda self: None})())
        eng.audio.feats = loud(0.3)
        gui = GoblinGUI(root, eng, s, save_path=None, scan_devices=False)
        gui.save_enabled = False
        for i in range(30):
            eng.tick(1 / 30, i / 30)
        root.update()
        gui._poll_status()
        gui._poll_preview()
        gui._changed()
        gui._pick_mode("hoard")
        eng.tick(1 / 30, 2.0)
        self.assertEqual(eng.mode, "hoard")
        self.assertIn("Preview", eng.link_status()[1])
        gui.close()
        root.update()
        root.destroy()


if __name__ == "__main__":
    unittest.main()
