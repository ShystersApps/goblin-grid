"""Settings: JSON in %APPDATA%\\Goblin Grid\\settings.json. Bad or missing file -> defaults."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields

from .clock import STYLES as CLOCK_STYLES
from .visualizer import VIS_MODES

APP_NAME = "Goblin Grid"
ALL_MODES = VIS_MODES + ("clock", "pc_stats", "mixer")

DEFAULT_DAW_APPS = [
    "Ableton Live*.exe", "FL64.exe", "FL.exe", "Bitwig Studio.exe", "reaper.exe",
    "Cubase*.exe", "StudioOne.exe", "Studio One.exe", "Reason*.exe", "Cakewalk.exe",
    "Traktor*.exe", "Serato DJ*.exe", "Resolume*.exe", "Mixxx.exe", "VirtualDJ*.exe",
]


def default_path() -> str:
    override = os.environ.get("GOBLIN_GRID_SETTINGS")     # hidden: tests and smoke runs use a scratch file
    if override:
        return override
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    return os.path.join(base, APP_NAME, "settings.json")


@dataclass
class Settings:
    mode: str = "rainbow"
    auto_rotate: bool = True
    rotate_s: float = 20.0
    rotation: list = field(default_factory=lambda: list(VIS_MODES))
    react_to: str = "outputs"          # outputs | inputs | both
    audio_source: str = "windows"      # outputs side: windows | voicemeeter
    output_device: str = ""            # "" = Windows default
    input_device: str = ""             # "" = Windows default recording device
    vm_bus: str = "A1"
    sensitivity: float = 1.0
    brightness: float = 0.85
    clock_style: str = "digits"
    start_with_windows: bool = False
    step_aside: bool = True            # yield the APC to music apps
    step_aside_apps: list = field(default_factory=lambda: list(DEFAULT_DAW_APPS))
    auto_reconnect: bool = True        # come back when the music app closes / port frees up
    applied_install_at: str = ""       # install-options.json "writtenAt" already applied (installer hand-off)

    def sanitize(self) -> "Settings":
        def num(v, lo, hi, d):
            try:
                return max(lo, min(hi, float(v)))
            except (TypeError, ValueError):
                return d
        if self.mode not in ALL_MODES:
            self.mode = "rainbow"
        self.auto_rotate = bool(self.auto_rotate)
        self.rotate_s = num(self.rotate_s, 3.0, 600.0, 20.0)
        rot = [m for m in (self.rotation if isinstance(self.rotation, list) else []) if m in VIS_MODES]
        self.rotation = rot or list(VIS_MODES)
        if self.react_to not in ("outputs", "inputs", "both"):
            self.react_to = "outputs"
        if self.audio_source not in ("windows", "voicemeeter"):
            self.audio_source = "windows"
        self.output_device = self.output_device if isinstance(self.output_device, str) else ""
        self.input_device = self.input_device if isinstance(self.input_device, str) else ""
        self.vm_bus = self.vm_bus if isinstance(self.vm_bus, str) and self.vm_bus else "A1"
        self.sensitivity = num(self.sensitivity, 0.2, 3.0, 1.0)
        self.brightness = num(self.brightness, 0.05, 1.0, 0.85)
        if self.clock_style not in CLOCK_STYLES:
            self.clock_style = "digits"
        self.start_with_windows = bool(self.start_with_windows)
        self.step_aside = bool(self.step_aside)
        self.auto_reconnect = bool(self.auto_reconnect)
        self.applied_install_at = self.applied_install_at if isinstance(self.applied_install_at, str) else ""
        apps = self.step_aside_apps if isinstance(self.step_aside_apps, list) else None
        self.step_aside_apps = [str(a).strip() for a in apps if str(a).strip()] \
            if apps is not None else list(DEFAULT_DAW_APPS)
        return self


def load(path: str | None = None) -> Settings:
    path = path or default_path()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            raise ValueError("not an object")
    except (OSError, ValueError):
        return Settings().sanitize()
    known = {f.name for f in fields(Settings)}
    return Settings(**{k: v for k, v in data.items() if k in known}).sanitize()


def save(s: Settings, path: str | None = None) -> bool:
    path = path or default_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(asdict(s), fh, indent=2)
        os.replace(tmp, path)
        return True
    except OSError:
        return False
