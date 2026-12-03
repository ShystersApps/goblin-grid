"""Installer hand-off: the ShysApps installer's options page writes install-options.json next to settings.json.

The app applies it once (keyed by its "writtenAt" stamp) on the next start; after that the Settings window owns
"Start with Windows". Later edits to the file are ignored until the installer writes a new stamp.
"""
from __future__ import annotations

import json
import os

from . import autostart, settings as settings_mod

FILE_NAME = "install-options.json"


def apply(s: settings_mod.Settings, settings_path: str) -> bool:
    """Apply a fresh install-options.json to `s` (and the Run value). True when something was applied."""
    path = os.path.join(os.path.dirname(settings_path), FILE_NAME)
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    stamp = data.get("writtenAt")
    if not isinstance(stamp, str) or not stamp or stamp == s.applied_install_at:
        return False
    want = data.get("startWithWindows")
    if isinstance(want, bool):
        if want != autostart.is_enabled():
            autostart.set_enabled(want)
        s.start_with_windows = want
    s.applied_install_at = stamp
    settings_mod.save(s, settings_path)
    return True