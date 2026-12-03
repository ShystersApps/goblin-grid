"""Goblin-themed tkinter window. Every whimsical line has a plain line beside it."""
from __future__ import annotations

import os
import threading
import tkinter as tk
import webbrowser
from tkinter import ttk

from . import autostart
from .engine import (LINK_ASIDE_MANUAL, LINK_CONNECTED, LINK_LOST_MANUAL, LINK_OFF, LINK_SEARCHING)
from .settings import ALL_MODES, DEFAULT_DAW_APPS, Settings
from .settings import save as save_settings
from .visualizer import VIS_MODES

BG, PANEL, PANEL2 = "#14170f", "#1d2216", "#262d1c"
GREEN, LIME, GEM, GOLD = "#7bc043", "#b6f24a", "#8e44ad", "#e3b341"
TEXT, MUTED, BAD = "#dfe8cf", "#8d9879", "#e0654f"
FONT = "Segoe UI"

MODE_LABELS = {
    "ember_ice": "Ember & Ice", "tide": "Tide", "rainbow": "Rainbow", "fireworks": "Fireworks",
    "cauldron": "Cauldron", "waterfall": "Waterfall", "lightning": "Lightning", "scope": "Scope",
    "hoard": "Hoard", "clock": "Clock", "pc_stats": "PC Stats", "mixer": "Mixer",
}
WINDOWS_DEFAULT = "Windows default"
VM_PREFIX = "Voicemeeter bus "

# goblin head, 16 x 14 pixels: (x0, y0, x1, y1, colour)
GOBLIN_RECTS = [
    (3, 2, 12, 12, "#7bc043"), (4, 1, 11, 1, "#7bc043"), (0, 5, 2, 6, "#6aa838"),
    (13, 5, 15, 6, "#6aa838"), (1, 4, 2, 4, "#6aa838"), (13, 4, 14, 4, "#6aa838"),
    (2, 5, 3, 7, "#7bc043"), (12, 5, 13, 7, "#7bc043"),
    (7, 2, 8, 3, "#8e44ad"),
    (4, 5, 6, 7, "#e3b341"), (9, 5, 11, 7, "#e3b341"), (5, 6, 5, 7, "#14170f"), (10, 6, 10, 7, "#14170f"),
    (7, 8, 8, 9, "#5b8f2c"),
    (5, 10, 10, 10, "#14170f"), (5, 10, 5, 11, "#eaeadc"), (7, 10, 7, 11, "#eaeadc"), (10, 10, 10, 11, "#eaeadc"),
    (4, 12, 11, 12, "#5b8f2c"),
]


def asset_path(name: str) -> str:
    return os.path.join(os.path.dirname(__file__), "assets", name)


class GoblinGUI:
    def __init__(self, root: tk.Tk, engine, settings: Settings, save_path: str | None = None,
                 start_minimized: bool = False, scan_devices: bool = True):
        self.root, self.engine, self.s = root, engine, settings
        self.save_path = save_path
        self.save_enabled = True
        self._loading = True
        self._frame_cache = None
        self._after_ids: list = []
        self._dev_lists = None
        root.title("Goblin Grid")
        root.configure(bg=BG)
        root.minsize(720, 560)
        try:
            self._icon = tk.PhotoImage(file=asset_path("goblin_grid.png"))
            root.iconphoto(True, self._icon)
        except Exception:
            pass
        self._style()
        self._build()
        self._loading = False
        self._scan_thread = None
        if scan_devices:
            self.rescan_devices()
        self._schedule(100, self._poll_status)
        self._schedule(66, self._poll_preview)
        if start_minimized:
            root.iconify()

    # ------------------------------------------------------------ theme helpers
    def _style(self) -> None:
        st = ttk.Style(self.root)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure("TCombobox", fieldbackground=PANEL2, background=PANEL2, foreground=TEXT,
                     arrowcolor=LIME, bordercolor=GREEN, lightcolor=PANEL2, darkcolor=PANEL2)
        st.map("TCombobox", fieldbackground=[("readonly", PANEL2)], foreground=[("readonly", TEXT)],
               selectbackground=[("readonly", PANEL2)], selectforeground=[("readonly", TEXT)])
        st.configure("Goblin.Horizontal.TScale", background=PANEL, troughcolor=PANEL2)
        self.root.option_add("*TCombobox*Listbox.background", PANEL2)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", GREEN)
        self.root.option_add("*TCombobox*Listbox.selectForeground", BG)

    def _card(self, parent, whimsy: str, plain: str):
        f = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground="#33402a")
        f.pack(fill="x", pady=4)
        tk.Label(f, text=whimsy, bg=PANEL, fg=GOLD, font=(FONT, 11, "bold"), anchor="w").pack(
            fill="x", padx=10, pady=(6, 0))
        tk.Label(f, text=plain, bg=PANEL, fg=MUTED, font=(FONT, 9), anchor="w").pack(
            fill="x", padx=10, pady=(0, 4))
        body = tk.Frame(f, bg=PANEL)
        body.pack(fill="x", padx=10, pady=(0, 8))
        return body

    def _check(self, parent, text, var, cmd):
        return tk.Checkbutton(parent, text=text, variable=var, command=cmd, bg=PANEL, fg=TEXT,
                              selectcolor=PANEL2, activebackground=PANEL, activeforeground=LIME,
                              font=(FONT, 10), anchor="w", highlightthickness=0, bd=0)

    def _btn(self, parent, text, cmd, accent=GREEN):
        fg = TEXT if accent in (PANEL, PANEL2, BG) else BG    # readable on dark buttons too
        return tk.Button(parent, text=text, command=cmd, bg=accent, fg=fg, activebackground=LIME,
                         activeforeground=BG, relief="flat", font=(FONT, 10, "bold"), bd=0,
                         padx=10, pady=4, cursor="hand2")

    # ------------------------------------------------------------ build
    def _build(self) -> None:
        r = self.root
        head = tk.Frame(r, bg=BG)
        head.pack(fill="x", padx=14, pady=(10, 4))
        art = tk.Canvas(head, width=64, height=56, bg=BG, highlightthickness=0)
        art.pack(side="left")
        for x0, y0, x1, y1, c in GOBLIN_RECTS:
            art.create_rectangle(x0 * 4, y0 * 4, (x1 + 1) * 4, (y1 + 1) * 4, fill=c, outline=c)
        t = tk.Frame(head, bg=BG)
        t.pack(side="left", padx=12)
        tk.Label(t, text="Goblin Grid", bg=BG, fg=LIME, font=(FONT, 22, "bold")).pack(anchor="w")
        tk.Label(t, text="A goblin-run light show for the Akai APC mini mk2", bg=BG, fg=GOLD,
                 font=(FONT, 10, "bold")).pack(anchor="w")
        tk.Label(t, text="Turns the 8x8 pads into a music visualizer, clock, PC monitor and mixer.",
                 bg=BG, fg=MUTED, font=(FONT, 9)).pack(anchor="w")

        cols = tk.Frame(r, bg=BG)
        cols.pack(fill="both", expand=True, padx=14, pady=4)
        left = tk.Frame(cols, bg=BG)
        left.pack(side="left", fill="y", anchor="n")
        right = tk.Frame(cols, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))

        # ---- left: preview + modes
        body = self._card(left, "The goblins' crystal ball", "Live preview of the 8x8 pads (works without an APC)")
        self.preview = tk.Canvas(body, width=224, height=224, bg="#0b0d08", highlightthickness=1,
                                 highlightbackground=GREEN)
        self.preview.pack()
        self.cells = [[self.preview.create_rectangle(2 + x * 27, 2 + y * 27, 2 + x * 27 + 25, 2 + y * 27 + 25,
                                                     fill="#000000", outline="#12150d")
                       for x in range(8)] for y in range(8)]

        body = self._card(left, "Pick a spell", "Choose what the pads show (the highlighted one is active)")
        self.mode_btns = {}
        for i, m in enumerate(ALL_MODES):
            b = tk.Button(body, text=MODE_LABELS[m], width=10, relief="flat", bd=0, font=(FONT, 9, "bold"),
                          bg=PANEL2, fg=TEXT, activebackground=GREEN, activeforeground=BG, cursor="hand2",
                          command=lambda mm=m: self._pick_mode(mm))
            b.grid(row=i // 3, column=i % 3, padx=2, pady=2, sticky="ew")
            self.mode_btns[m] = b
        for c in range(3):
            body.grid_columnconfigure(c, weight=1)

        # ---- right: link
        body = self._card(right, "Is the grid awake?", "Connection to the APC mini mk2")
        self.link_whimsy = tk.Label(body, text="", bg=PANEL, fg=LIME, font=(FONT, 10, "bold"), anchor="w",
                                    wraplength=330, justify="left")
        self.link_whimsy.pack(fill="x")
        self.link_plain = tk.Label(body, text="", bg=PANEL, fg=MUTED, font=(FONT, 9), anchor="w",
                                   wraplength=330, justify="left")
        self.link_plain.pack(fill="x")
        self.retry_btn = self._btn(body, "Retry", self.engine.retry_now)
        self.retry_btn.pack(anchor="w", pady=(6, 0))
        self.var_step = tk.BooleanVar(value=self.s.step_aside)
        self.var_auto_conn = tk.BooleanVar(value=self.s.auto_reconnect)
        self._check(body, "Step aside for music apps (Ableton, FL Studio, ...)", self.var_step,
                    self._changed).pack(fill="x", pady=(6, 0))
        self._check(body, "Come back automatically when the music app closes", self.var_auto_conn,
                    self._changed).pack(fill="x")
        tk.Label(body, text="Music apps to step aside for (comma separated, * allowed):", bg=PANEL, fg=MUTED,
                 font=(FONT, 9), anchor="w").pack(fill="x", pady=(4, 0))
        self.apps_entry = tk.Entry(body, bg=PANEL2, fg=TEXT, insertbackground=LIME, relief="flat",
                                   font=(FONT, 9))
        self.apps_entry.insert(0, ", ".join(self.s.step_aside_apps))
        self.apps_entry.pack(fill="x", ipady=3)
        self.apps_entry.bind("<FocusOut>", lambda e: self._changed())
        self.apps_entry.bind("<Return>", lambda e: self._changed())

        # ---- audio
        body = self._card(right, "The goblins are listening...", "Audio the visualizers react to (capture only)")
        self.audio_plain = tk.Label(body, text="", bg=PANEL, fg=MUTED, font=(FONT, 9), anchor="w",
                                    wraplength=330, justify="left")
        self.audio_plain.pack(fill="x", pady=(0, 4))
        row = tk.Frame(body, bg=PANEL)
        row.pack(fill="x")
        tk.Label(row, text="React to:", bg=PANEL, fg=TEXT, font=(FONT, 10)).pack(side="left")
        self.var_react = tk.StringVar(value=self.s.react_to)
        for val, txt in (("outputs", "Outputs"), ("inputs", "Inputs"), ("both", "Both")):
            tk.Radiobutton(row, text=txt, value=val, variable=self.var_react, command=self._changed,
                           bg=PANEL, fg=TEXT, selectcolor=PANEL2, activebackground=PANEL,
                           activeforeground=LIME, font=(FONT, 10), highlightthickness=0).pack(side="left", padx=4)
        g = tk.Frame(body, bg=PANEL)
        g.pack(fill="x", pady=(4, 0))
        tk.Label(g, text="Output:", bg=PANEL, fg=TEXT, font=(FONT, 9), width=7, anchor="w").grid(row=0, column=0)
        tk.Label(g, text="Input:", bg=PANEL, fg=TEXT, font=(FONT, 9), width=7, anchor="w").grid(row=1, column=0)
        self.cb_out = ttk.Combobox(g, state="readonly", width=38, values=[WINDOWS_DEFAULT])
        self.cb_in = ttk.Combobox(g, state="readonly", width=38, values=[WINDOWS_DEFAULT])
        self.cb_out.grid(row=0, column=1, pady=1, sticky="ew")
        self.cb_in.grid(row=1, column=1, pady=1, sticky="ew")
        g.grid_columnconfigure(1, weight=1)
        self.cb_out.set(self._out_label())
        self.cb_in.set(self.s.input_device or WINDOWS_DEFAULT)
        self.cb_out.bind("<<ComboboxSelected>>", lambda e: self._changed())
        self.cb_in.bind("<<ComboboxSelected>>", lambda e: self._changed())
        self._btn(body, "Rescan devices", self.rescan_devices, PANEL2).pack(anchor="w", pady=(4, 0))
        self.var_sens = tk.DoubleVar(value=self.s.sensitivity)
        self.var_bright = tk.DoubleVar(value=self.s.brightness)
        self._slider(body, "Sensitivity", self.var_sens, 0.2, 3.0)
        self._slider(body, "Brightness", self.var_bright, 0.05, 1.0)

        # ---- rotation
        body = self._card(left, "The spell carousel", "Auto-rotate through visualizers")
        row = tk.Frame(body, bg=PANEL)
        row.pack(fill="x")
        self.var_auto = tk.BooleanVar(value=self.s.auto_rotate)
        self._check(row, "Auto-rotate every", self.var_auto, self._changed).pack(side="left")
        self.var_secs = tk.StringVar(value=str(int(self.s.rotate_s)))
        sp = tk.Spinbox(row, from_=3, to=600, width=4, textvariable=self.var_secs, command=self._changed,
                        bg=PANEL2, fg=TEXT, buttonbackground=PANEL2, insertbackground=LIME, relief="flat",
                        font=(FONT, 10))
        sp.pack(side="left", padx=4)
        sp.bind("<FocusOut>", lambda e: self._changed())
        sp.bind("<Return>", lambda e: self._changed())
        tk.Label(row, text="seconds", bg=PANEL, fg=TEXT, font=(FONT, 10)).pack(side="left")
        grid = tk.Frame(body, bg=PANEL)
        grid.pack(fill="x", pady=(4, 0))
        self.rot_vars = {}
        for i, m in enumerate(VIS_MODES):
            v = tk.BooleanVar(value=m in self.s.rotation)
            self.rot_vars[m] = v
            self._check(grid, MODE_LABELS[m], v, self._changed).grid(row=i // 3, column=i % 3, sticky="w")
        for c in range(3):
            grid.grid_columnconfigure(c, weight=1)

        # ---- windows
        body = self._card(left, "Wake with the PC", "Optional: start Goblin Grid when you sign in to Windows")
        self.var_boot = tk.BooleanVar(value=self.s.start_with_windows)
        self._check(body, "Start with Windows (starts minimized)", self.var_boot, self._changed).pack(fill="x")
        # Quiet footer: credit plus an optional tip link. No pop-ups, no nagging.
        foot = tk.Frame(left, bg=BG)
        foot.pack(fill="x", pady=(6, 0))
        tk.Label(foot, text="Free and open source, made by ShysApps.", bg=BG, fg=MUTED,
                 font=(FONT, 8)).pack(side="left")
        tip = tk.Label(foot, text="Tip the goblins a coffee", bg=BG, fg=MUTED, font=(FONT, 8, "underline"),
                       cursor="hand2")
        tip.pack(side="left", padx=(6, 0))
        tip.bind("<Button-1>", lambda e: webbrowser.open("https://buymeacoffee.com/shysapps"))
        tip.bind("<Enter>", lambda e: tip.config(fg=GOLD))
        tip.bind("<Leave>", lambda e: tip.config(fg=MUTED))

    def _slider(self, parent, label, var, lo, hi):
        row = tk.Frame(parent, bg=PANEL)
        row.pack(fill="x", pady=(4, 0))
        tk.Label(row, text=label, bg=PANEL, fg=TEXT, font=(FONT, 9), width=11, anchor="w").pack(side="left")
        sc = tk.Scale(row, from_=lo, to=hi, resolution=0.05, orient="horizontal", variable=var, bg=PANEL,
                      fg=TEXT, troughcolor=PANEL2, highlightthickness=0, activebackground=LIME, bd=0,
                      showvalue=True, length=200, command=lambda v: self._changed())
        sc.pack(side="left", fill="x", expand=True)

    # ------------------------------------------------------------ device lists
    def _out_label(self) -> str:
        if self.s.audio_source == "voicemeeter":
            return VM_PREFIX + self.s.vm_bus
        return self.s.output_device or WINDOWS_DEFAULT

    def rescan_devices(self) -> None:
        if self._scan_thread and self._scan_thread.is_alive():
            return

        def work():
            from . import audio, voicemeeter
            outs, ins = audio.list_loopback_devices(), audio.list_input_devices()
            vm = []
            if voicemeeter.dll_available():
                vm = [VM_PREFIX + b for b in audio.BUS_NAMES[:5]]
            self._dev_lists = (outs, ins, vm)

        self._scan_thread = threading.Thread(target=work, daemon=True)
        self._scan_thread.start()

    def _apply_dev_lists(self) -> None:
        if self._dev_lists is None:
            return
        outs, ins, vm = self._dev_lists
        self._dev_lists = None
        out_vals = [WINDOWS_DEFAULT] + outs + vm
        cur_out = self.cb_out.get()
        if cur_out and cur_out not in out_vals:
            out_vals.append(cur_out)          # keep a saved device visible even if unplugged
        self.cb_out.configure(values=out_vals)
        in_vals = [WINDOWS_DEFAULT] + ins
        cur_in = self.cb_in.get()
        if cur_in and cur_in not in in_vals:
            in_vals.append(cur_in)
        self.cb_in.configure(values=in_vals)

    # ------------------------------------------------------------ actions
    def _pick_mode(self, name: str) -> None:
        self.engine.request_mode(name)
        self.s.mode = name
        self._save()

    def _changed(self) -> None:
        if self._loading:
            return
        s = self.s
        s.step_aside = bool(self.var_step.get())
        s.auto_reconnect = bool(self.var_auto_conn.get())
        s.step_aside_apps = [p.strip() for p in self.apps_entry.get().split(",") if p.strip()] \
            or list(DEFAULT_DAW_APPS)
        s.react_to = self.var_react.get()
        out = self.cb_out.get()
        if out.startswith(VM_PREFIX):
            s.audio_source, s.vm_bus, s.output_device = "voicemeeter", out[len(VM_PREFIX):], ""
        else:
            s.audio_source = "windows"
            s.output_device = "" if out in ("", WINDOWS_DEFAULT) else out
        inp = self.cb_in.get()
        s.input_device = "" if inp in ("", WINDOWS_DEFAULT) else inp
        s.sensitivity = float(self.var_sens.get())
        s.brightness = float(self.var_bright.get())
        s.auto_rotate = bool(self.var_auto.get())
        try:
            s.rotate_s = float(self.var_secs.get())
        except ValueError:
            pass
        s.rotation = [m for m, v in self.rot_vars.items() if v.get()]
        want_boot = bool(self.var_boot.get())
        if want_boot != s.start_with_windows:
            s.start_with_windows = want_boot
            if not autostart.set_enabled(want_boot):
                s.start_with_windows = False
                self.var_boot.set(False)
        self.engine.apply_settings(s)
        self._save()

    def _save(self) -> None:
        if self.save_enabled:
            save_settings(self.s, self.save_path)

    # ------------------------------------------------------------ polling
    def _schedule(self, ms, fn) -> None:
        try:
            self._after_ids.append(self.root.after(ms, fn))
        except tk.TclError:
            pass

    def _poll_status(self) -> None:
        self._apply_dev_lists()
        state, whimsy, plain = self.engine.link_status()
        colour = LIME if state == LINK_CONNECTED else (BAD if state == LINK_LOST_MANUAL else GOLD)
        self.link_whimsy.configure(text=whimsy, fg=colour)
        self.link_plain.configure(text=plain)
        if state == LINK_ASIDE_MANUAL:
            self.retry_btn.configure(text="Take the APC back", state="normal")
        elif state == LINK_OFF:
            self.retry_btn.configure(text="Retry", state="disabled")
        else:
            self.retry_btn.configure(text="Retry", state="normal")
        self.audio_plain.configure(text=self.engine.audio.status)
        for m, b in self.mode_btns.items():
            on = (m == self.engine.mode) and not self.engine.paused
            b.configure(bg=GREEN if on else PANEL2, fg=BG if on else TEXT)
        self._schedule(250, self._poll_status)

    def _poll_preview(self) -> None:
        fr = self.engine.last_frame
        if fr is not self._frame_cache:
            self._frame_cache = fr
            for y in range(8):
                for x in range(8):
                    r, g, b = fr[y][x]
                    self.preview.itemconfigure(self.cells[y][x], fill="#%02x%02x%02x" % (r, g, b))
        self._schedule(66, self._poll_preview)

    def close(self) -> None:
        for i in self._after_ids:
            try:
                self.root.after_cancel(i)
            except Exception:
                pass
        self._save()
