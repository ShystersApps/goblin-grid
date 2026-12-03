"""Entry point: single instance, load settings, start the engine, show the window."""
from __future__ import annotations

import argparse
import ctypes
import os
import sys

from . import __version__, settings as settings_mod

MUTEX_NAME = "Local\\GoblinGrid.SingleInstance"
_mutex_handle = None


def acquire_single_instance() -> bool:
    """True when we are the only instance (named mutex)."""
    global _mutex_handle
    if os.environ.get("GOBLIN_GRID_ALLOW_SECOND") == "1":    # hidden: packaging smoke test beside a running copy
        return True
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    h = k32.CreateMutexW(None, False, MUTEX_NAME)
    if ctypes.get_last_error() == 183:      # ERROR_ALREADY_EXISTS
        return False
    _mutex_handle = h
    return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="goblin_grid", description="Goblin Grid for the Akai APC mini mk2")
    ap.add_argument("--minimized", action="store_true", help="start minimized")
    ap.add_argument("--version", action="store_true")
    args = ap.parse_args(argv)
    if args.version:
        print(f"Goblin Grid {__version__}")
        return 0
    import tkinter as tk
    from tkinter import messagebox
    if not acquire_single_instance():
        r = tk.Tk()
        r.withdraw()
        messagebox.showinfo("Goblin Grid", "Goblin Grid is already running.")
        r.destroy()
        return 0
    from .engine import Engine
    from .gui import GoblinGUI
    path = settings_mod.default_path()
    s = settings_mod.load(path)
    from . import installopts
    installopts.apply(s, path)
    engine = Engine(s)
    root = tk.Tk()
    gui = GoblinGUI(root, engine, s, path, start_minimized=args.minimized)
    engine.start()

    def on_close():
        gui.close()
        engine.stop()           # clears the pads and releases the APC
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
